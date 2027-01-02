# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A harness as a Datalayer agent: ``ACPAgent(BaseAgent)`` on ``agent_shield.acp``.

A **harness** — Claude Code, Codex, any program speaking the Agent Client
Protocol — is launched in the runtime as a subprocess over stdio and driven
as the runtime drives its own agents: ``initialize`` launches it from its
spec and negotiates (protocol version 1, the client's ``fs`` and ``terminal``
capabilities on, answered here); ``stream`` opens or loads a session in the
workspace, prompts, and turns every ``session/update`` into the runtime's
``StreamEvent``s (the event table); ``cleanup`` cancels and ends the process.

The engine is the ``agent-shield`` package's, hosted and never copied:
this class **is** a :class:`agent_shield.acp.proxy.ShieldProxy`
whose outer face is a Datalayer agent instead of an ACP client — the same
inner client classes the harness's tool calls, decides them by the policies
(the agent's Rules, then the platform's default), answers ``fs/*`` and
``terminal/*`` against the workspace, counts the limits, and turns
``allow_always`` into a session rule. What agent-runtimes adds:

- the mapping of the package's neutral events onto ``StreamEvent``s;
- ``session/request_permission`` raised through the runtime's tool approvals
  (Waiting for you, ai-agents ``/ws``, ``GET /tool-approvals/{id}``), the
  person's answer handed back to the harness; a turn cancelled
  while it waits answers ``cancelled``;
- the Shield's audit written to the agent's record;
- ``session/load`` when the harness advertises it, the replay compared with
  the record; otherwise a start-over said in a sentence, never pretended.

A malformed update ends the turn with a sentence (the package's
:class:`~agent_shield.acp.normalize.MalformedUpdate`), as does an action a
policy leaves to the person. Nothing here falls back to pydantic-ai.
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import json
import logging
import os
import shutil
import sys
import time
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from acp import text_block
from acp.exceptions import RequestError
from acp.schema import (
    AllowedOutcome,
    DeniedOutcome,
    HttpHeader,
    HttpMcpServer,
    Implementation,
    InitializeResponse,
    McpServerStdio,
    PermissionOption,
    PromptResponse,
    RequestPermissionResponse,
    ToolCallUpdate,
)
from agent_shield.__version__ import __version__ as shield_version
from agent_shield.acp import SHIELD_CLIENT_CAPABILITIES, normalize
from agent_shield.acp.credential import fingerprint
from agent_shield.acp.events import (
    CommandsUpdated,
    Event,
    ModeChanged,
    PlanUpdated,
    SessionInfo,
    TextDelta,
    ThoughtDelta,
    ToolCallSaid,
    ToolCallUpdated,
    UserText,
)
from agent_shield.acp.proxy import REFUSED, SessionState, ShieldProxy
from agent_shield.audit import diff_summary, redacted_row
from agent_shield.config import harness_bin, harness_prefix
from agent_shield.guardrails.session_use import SessionUse
from agent_shield.policy import (
    Action,
    Decision,
    LoadedPolicy,
    PlatformDefault,
    Policy,
    Rule,
)
from agent_shield.register import EXECUTABLES
from agent_shield.rules.bridge import VERDICT_BEHAVIOUR
from agent_shield.saas import PolicyUnavailable
from agent_shield.tracing import observe, trace_headers, turn_span

from agent_runtimes._version import __version__
from agent_runtimes.guardrails.approved_calls import filed, own_names
from agent_runtimes.guardrails.common import InputBlockedError
from agent_runtimes.guardrails.credentials import redact
from agent_runtimes.guardrails.managed_policies import runtime_policies
from agent_runtimes.guardrails.new_input import (
    InputCheckCapability,
    as_given,
    check_asked,
)
from agent_runtimes.guardrails.session_rules import session_rules
from agent_runtimes.guardrails.session_use import session_uses
from agent_runtimes.guardrails.shield_authorizer import companies_of
from agent_runtimes.guardrails.shield_policy import (
    harness_refusal,
    policies_in_force,
    policies_of,
)
from agent_runtimes.guardrails.tool_approvals import (
    ToolApprovalManager,
    ToolApprovalRejectedError,
    ToolApprovalTimeoutError,
)
from agent_runtimes.mcp.datalayer_gateway import (
    TEAMS_SERVER_ID,
    gateway_query,
    gateway_url,
    in_team_turn,
)
from agent_runtimes.mcp.lent_stdio import carry, hold, lent_url, release
from agent_runtimes.otel.harness_spans import HarnessTurnSpans, traced_turn
from agent_runtimes.sessions.stopped import stopped_of, what_is_kept
from agent_runtimes.types import HarnessSpec

from .base import (
    AgentContext,
    AgentResponse,
    BaseAgent,
    StreamEvent,
    ToolCall,
    ToolDefinition,
    ToolResult,
)
from .harness_displays import display_meta_of
from .harness_skills import LentFiles, kept_said, lend_repository, write_lent_files
from .pydantic_ai_adapter import model_messages

logger = logging.getLogger(__name__)

#: What the runtime tells a harness it is.
RUNTIME_CLIENT_INFO = Implementation(
    name="agent-runtimes", title="Datalayer Agent Runtimes", version=__version__
)

#: Where a harness's workspace is: the runtime's own. The same
#: variable the runtime's codemode workspace reads; ``agent --harness`` sets it
#: to the directory it runs in.
WORKSPACE_VARIABLE = "AGENT_RUNTIMES_WORKSPACE_ROOT"

#: The kind the protocol state store keeps a harness's session under, so a
#: runtime restarted finds the session to load.
HARNESS_SESSION_KIND = "harness_session"

#: Said to the person as the harness's own message, as the proxy says it.
SHIELD_PREFIX = "[Shield] "

_TURN_ENDED = object()


class HarnessRefused(RuntimeError):
    """What stops a harness before or as it runs, said in a sentence."""


def _merged_meta(given: Mapping[str, Any], ours: Mapping[str, Any]) -> dict[str, Any]:
    """``given`` with ``ours`` laid over it, mapping by mapping: ours wins where both say."""
    merged = dict(given)
    for key, value in ours.items():
        held = merged.get(key)
        merged[key] = (
            _merged_meta(held, value)
            if isinstance(held, Mapping) and isinstance(value, Mapping)
            else value
        )
    return merged


def _load_with_meta(channel: Any, meta: Mapping[str, Any]) -> None:
    """A channel whose ``session/load`` carries ``meta``, as its ``session/new`` does.

    The Shield's channel sends ``session/load`` without ``_meta``: a harness
    that reads its asking from it (Claude Code's settings) would load a
    session that no longer asks.
    """
    from acp.meta import AGENT_METHODS
    from acp.schema import LoadSessionRequest, LoadSessionResponse

    async def load_session(
        session_id: str, cwd: str | Path, mcp_servers: Sequence[Any] = ()
    ) -> Any:
        capabilities = channel.agent_capabilities
        if capabilities is None or not capabilities.load_session:
            raise HarnessRefused(
                "the agent did not advertise loadSession, so a session cannot be loaded"
            )
        return await channel._request_model_from_dict(
            AGENT_METHODS["session_load"],
            LoadSessionRequest(
                cwd=str(cwd),
                mcp_servers=list(mcp_servers),
                session_id=session_id,
                field_meta=dict(meta),
            ),
            LoadSessionResponse,
        )

    channel.load_session = load_session


# -- launching -----------------------------------------------------------------------


#: Names the harness home in place of ``~/.datalayer`` (the runtime image's,
#: whose user has no home of its own).
HARNESS_HOME_VARIABLE = "AGENT_RUNTIMES_HARNESS_HOME"


def harness_home() -> Path:
    """Where ``agent harness setup`` installs adapters and a harness launches them from.

    Each adapter is in ``<home>/harnesses/<id>@<version>``, installed with
    ``npm install --prefix`` at the catalogue's pinned version. The home is
    ``$AGENT_RUNTIMES_HARNESS_HOME``, else ``~/.datalayer``, where the
    runtime keeps its other local state.
    """
    named = os.environ.get(HARNESS_HOME_VARIABLE, "").strip()
    return Path(named) if named else Path.home() / ".datalayer"


def launch_command(harness: HarnessSpec, *, home: Path | None = None) -> list[str]:
    """The command that launches ``harness`` here, resolved; a refusal when nothing can.

    An adapter the spec launches through ``npx -y <package>@<version>`` is
    never fetched at first run: it is looked for where
    ``agent harness setup <id>`` installs it
    (``~/.datalayer/harnesses/<id>@<version>/node_modules/.bin``, see
    :func:`harness_home`) and then on the PATH.

    Parameters
    ----------
    harness : HarnessSpec
        The catalogue's spec.
    home : Path, optional
        The harness home, for a test; :func:`harness_home` by default.

    Returns
    -------
    list[str]
        The executable's path and its arguments.
    """
    acp = harness.acp
    if acp is None:
        raise HarnessRefused(
            f"The harness {harness.id!r} names no launch command: an organization's "
            "own spec names it."
        )
    if acp.command != "npx":
        found = shutil.which(acp.command)
        if found is None:
            raise HarnessRefused(
                f"{harness.name} needs {acp.command!r} on the PATH, and it is not there."
            )
        return [found, *acp.args]
    package = next((arg for arg in acp.args if not arg.startswith("-")), None)
    if package is None:
        raise HarnessRefused(
            f"The harness {harness.id!r} launches npx with no package."
        )
    name, _, version = package.rpartition("@")
    if not name:
        name, version = package, harness.registered.version
    executable = EXECUTABLES.get(name, name.rpartition("/")[2])
    installed = harness_bin(
        harness_prefix(harness.id, version, home or harness_home()), executable
    )
    on_path = shutil.which(executable)
    rest = [arg for arg in acp.args if arg not in ("-y", package)]
    if installed.is_file():
        return [str(installed), *rest]
    if on_path is not None:
        return [on_path, *rest]
    raise HarnessRefused(
        f"{harness.name}'s adapter {name}@{version} is not installed: neither "
        f"{installed} (`agent harness setup {harness.id}`) nor "
        f"{executable!r} on the PATH."
    )


def harness_environment(
    harness: HarnessSpec, environment: Mapping[str, str] | None = None
) -> dict[str, str]:
    """What the harness's process is given: its spec's plain variables and its declared secrets, by name.

    Nothing else of the runtime's environment reaches it (the channel's
    trimmed set holds HOME and PATH). A declared secret absent from
    ``environment`` is a refusal in a sentence: the harness would start and
    fail at its first model call, after the session was opened.

    On Datalayer, a harness is given no key: its model calls go through
    ai-inference (``adapters.harness_inference``), through the relay on the pod's
    loopback, with a handle in the place of the token, which stays in this
    process, or it is refused in a sentence. Elsewhere it takes the person's
    own key from the environment, as its spec declares.
    """
    from agent_runtimes.adapters import harness_inference

    source = os.environ if environment is None else environment
    refused = harness_inference.refusal(harness, source)
    if refused:
        raise HarnessRefused(refused)
    given: dict[str, str] = dict(harness.acp.env) if harness.acp else {}
    route = harness_inference.route_of(harness.id, source)
    required = [] if route else [str(name) for name in harness.requires.secrets]
    missing = [name for name in required if not source.get(name)]
    if missing:
        raise HarnessRefused(
            f"{harness.name} needs {', '.join(missing)} in the environment "
            f"({harness.registered.credential}), and it is not set."
        )
    for name in required:
        given[name] = source[name]
    # A harness that would act before asking is made to ask the Shield for
    # every step (OpenCode allows its tools by default); a routed harness's
    # configuration below carries the same asking.
    asking = harness_inference.asking_config(harness.id)
    if asking:
        given[asking[0]] = asking[1]
    if route:
        given.update(harness_inference.fixed_environment(harness.id, route))
        given[route.base_url_variable] = harness_inference.base_url(route)
        given[route.token_variable] = harness_inference.relay_handle()
        if route.config_variable:
            given[route.config_variable] = harness_inference.inline_config(
                route, given[route.base_url_variable], given[route.token_variable]
            )
    installed = installed_bin(harness)
    if installed is not None:
        # An adapter installed in the harness home finds the program it
        # spawns beside itself: pi-acp runs `pi` from the PATH.
        given["PATH"] = os.pathsep.join(
            [
                str(installed),
                *(p for p in source.get("PATH", "").split(os.pathsep) if p),
            ]
        )
    return given


def installed_bin(harness: HarnessSpec, *, home: Path | None = None) -> Path | None:
    """The harness home's ``bin`` directory the harness launches from, or ``None``
    when it launches from the PATH, or cannot launch here.
    """
    try:
        command = launch_command(harness, home=home)
    except HarnessRefused:
        return None
    executable = Path(command[0])
    if harness.acp is None or harness.acp.command != "npx":
        return None
    prefix = harness_prefix(
        harness.id, harness.registered.version, home or harness_home()
    )
    return executable.parent if prefix in executable.parents else None


#: Where the pod's `datalayer-harnesses` sidecar listens, when the operator added one.
SIDECAR_VARIABLE = "AGENT_RUNTIMES_HARNESS_SIDECAR_URL"


def sidecar_url(environment: Mapping[str, str] | None = None) -> str | None:
    """The sidecar bridge's base URL (``ws://127.0.0.1:8788``), or ``None`` when the harness runs here.

    A value that is not a ``ws://`` or ``wss://`` URL is refused: the bridge
    is reached over the WebSocket channel and nothing else.
    """
    source = os.environ if environment is None else environment
    named = source.get(SIDECAR_VARIABLE, "").strip().rstrip("/")
    if not named:
        return None
    if not named.startswith(("ws://", "wss://")):
        raise HarnessRefused(
            f"{SIDECAR_VARIABLE}={named!r} is not a ws:// or wss:// URL, so the sidecar bridge cannot be reached."
        )
    return named


def harness_workspace(environment: Mapping[str, str] | None = None) -> Path:
    """The workspace a harness runs in: ``AGENT_RUNTIMES_WORKSPACE_ROOT``, a directory that exists."""
    source = os.environ if environment is None else environment
    named = source.get(WORKSPACE_VARIABLE, "")
    if not named:
        raise HarnessRefused(
            f"No workspace for the harness: set {WORKSPACE_VARIABLE} to the directory "
            "it works in (`agent --harness` sets it to the directory it runs in)."
        )
    workspace = Path(named).expanduser().resolve()
    if not workspace.is_dir():
        raise HarnessRefused(
            f"{WORKSPACE_VARIABLE}={named} is not a directory, so it cannot be the workspace."
        )
    return workspace


#: What a `_meta` key must say to be read as the vendor's own session id.
_SESSION_ID_WORDS = ("session", "thread", "conversation")


def native_session_id_of(harness: HarnessSpec, meta: Any) -> str | None:
    """The vendor's own session id from ``session/new``'s ``_meta``, when the
    harness's spec says the adapter exposes it (``acp.native_session: meta``);
    ``None`` — said absent, and logged — when the spec says so or the adapter
    gave none.
    """
    acp = harness.acp
    if acp is None or str(acp.native_session) != "meta":
        return None
    if isinstance(meta, Mapping):
        for key, value in meta.items():
            if (
                isinstance(value, str)
                and value.strip()
                and any(word in str(key).lower() for word in _SESSION_ID_WORDS)
            ):
                return value.strip()
    logger.warning(
        "%s's spec says its adapter exposes the vendor's session id in _meta, and it did not: the drill's claim drifted",
        harness.name,
    )
    return None


def own_and_since(
    history: Sequence[Mapping[str, Any]], spec_id: str
) -> tuple[list[Mapping[str, Any]], str]:
    """A conversation split for a swap back: the person's turns that
    are this agent's own (tagged ``agent``, or untagged — the agent's when it
    was the only one), and the turns since it was swapped away, as text.
    """
    own: list[Mapping[str, Any]] = []
    since: list[str] = []
    after_own = False
    for message in history:
        role = _role_of(message)
        agent = str(message.get("agent") or "")
        if role == "user" and (not agent or agent == spec_id) and not after_own:
            own.append(message)
            continue
        if role == "user" and agent and agent != spec_id:
            after_own = True
        if after_own and role in ("user", "assistant"):
            text = message.get("content")
            if isinstance(text, list):
                text = " ".join(
                    str(part.get("text") or "")
                    for part in text
                    if isinstance(part, Mapping)
                )
            since.append(
                f"{'The person' if role == 'user' else 'The other agent'}: {str(text or '').strip()}"
            )
    replayed = ""
    if since:
        replayed = (
            "While another agent had this conversation, this was said:\n"
            + "\n".join(since)
        )
    return own, replayed


def advertised_problems(harness: HarnessSpec, answer: InitializeResponse) -> list[str]:
    """What the harness's spec asked that the agent, at ``initialize``, did not advertise."""
    problems: list[str] = []
    capabilities = answer.agent_capabilities
    acp = harness.acp
    if (
        acp is not None
        and acp.load_session
        and not (capabilities and capabilities.load_session)
    ):
        problems.append(
            f"{harness.name} advertises no loadSession, which its spec says it answers."
        )
    return problems


# -- MCP, lent through the gateway ------------------------------------------


@dataclass(frozen=True)
class LentToolset:
    """A toolset of the Datalayer MCP gateway an agent connects, lent to its harness."""

    #: The connection's server id: what the harness sees the server named,
    #: and what the policy's ``mcp.allow`` lists.
    name: str
    #: The gateway toolset's URL (``…/mcp?only=earthdata``).
    url: str


#: What a harness spec's ``acp.mcp`` may say.
MCP_MODES = ("lend", "own", "none")


def lent_toolsets(harness: HarnessSpec, app: Any = None) -> list[LentToolset]:
    """
    The gateway toolsets ``app`` connects, as the harness is lent them; refused where its spec says.

    ``lend`` lends each connection that is a toolset of the gateway, with the
    execution credential at session time; ``own`` leaves the agent its native
    tools and lends none; ``none`` lends none and refuses an agent that
    connects any. A connection to a server that is not the gateway is refused:
    a harness is lent the gateway's toolsets only, never a server of its own,
    so the gateway's policy, approvals, custody and audit apply to every tool
    it calls.

    Parameters
    ----------
    harness : HarnessSpec
        The catalogue's spec.
    app : AgentSpec, optional
        The agent; none for an agent run outside one.

    Returns
    -------
    list[LentToolset]
        The toolsets, in the order the agent connects them, each once.
    """
    mode = harness.acp.mcp if harness.acp is not None else "none"
    if mode not in MCP_MODES:
        raise HarnessRefused(
            f"The harness {harness.id!r} says acp.mcp: {mode!r}, which is not one of "
            f"{', '.join(MCP_MODES)}."
        )
    connected: list[str] = []
    for connection in getattr(app, "mcp_servers", None) or []:
        server_id = str(getattr(connection, "server", "") or "").partition(":")[0]
        if server_id and server_id not in connected:
            connected.append(server_id)
    if mode == "none":
        if connected:
            raise HarnessRefused(
                f"{harness.name} is lent no MCP (its spec says acp.mcp: none), and the "
                f"agent connects {', '.join(connected)}: drop the connections, or "
                "run it on a harness that takes them."
            )
        return []
    if mode == "own":
        return []
    lent: list[LentToolset] = []
    for server_id in connected:
        query = gateway_query(server_id)
        if query is None:
            raise HarnessRefused(
                f"The connection {server_id!r} is not a toolset of the Datalayer MCP "
                "gateway: a harness is lent the gateway's toolsets only."
            )
        lent.append(
            LentToolset(
                name=server_id,
                url=f"{gateway_url()}?{query}" if query else gateway_url(),
            )
        )
    # The companies the agent works with as a personal agent:
    # each a gateway toolset of its protocol at that company
    # (``?only=pap&pap-company=<domain>``), reached with the execution credential
    # as any other — the harness calls pap_sign_in, pap_ask, pap_propose as tools
    # and never speaks PAP; custody, identity and the record are the gateway's.
    from agent_runtimes.agents import poppy_connections  # noqa: PLC0415

    for sid in poppy_connections.remember(app) if app is not None else []:
        if sid in {item.name for item in lent}:
            continue
        query = poppy_connections.gateway_query(sid)
        if query:
            lent.append(LentToolset(name=sid, url=f"{gateway_url()}?{query}"))
    return lent


# -- the audit, written to the record ----------------------------------------------------


#: The action a person is being asked about, as the Shield decided it.
_ASKED_ABOUT: contextvars.ContextVar[Action | None] = contextvars.ContextVar(
    "agent_runtimes_asked_about", default=None
)


def _asked(prompt: str) -> dict[str, str]:
    """What a person asks, as a transport says a message."""
    return {"role": "user", "content": prompt}


class RecordAudit:
    """The Shield's audit rows as the agent's record.

    The proxy writes one row per decision, action and answer, in the
    package's vocabulary (the record's, with ACP's kinds); here each becomes an
    entry of the record the session API, Activity and ``/agents/activity``
    read — a ``decision`` for what a policy or a limit decided, a
    ``tool_call`` for what was done (its kind, path or command, diff or
    terminal), an ``approval`` for what the person answered, a ``step`` for
    the session's and the turn's events and the plan — and the record keeps
    what its ``record.include`` names. A diff is kept whole only when the
    include names ``diffs``, a terminal's output only when it names
    ``terminals``; otherwise a hash and a size, a command and an exit. Every
    row is redacted at the row (``agent_shield.audit.redacted_row``) before
    it is kept here, logged, recorded, or counted over OTEL
    (``agent_shield.tracing.observe``). Without a recorder (``agent
    --harness`` outside an agent) the rows are logged and kept here
    for the terminal.
    """

    KEPT = 500

    #: The rows that are what was done, kept as ``tool_call`` entries.
    ACTIONS = ("tool_call", "fs_read", "fs_write", "terminal", "fetch")
    #: The rows that are the session's and the turn's events, kept as ``step`` entries.
    STEPS = ("session", "turn", "plan", "policy")

    def __init__(
        self,
        recorder: Any = None,
        runtime_session_of: Callable[[str], Optional[str]] = lambda _: None,
    ) -> None:
        """Keep the recorder, and how an ACP session maps to the runtime's."""
        self.recorder = recorder
        self.runtime_session_of = runtime_session_of
        self.rows: list[dict[str, Any]] = []
        #: Each call's title, from the row that said it, for the rows that do not (a completion, an exit).
        self._titles: dict[str, str] = {}

    def write(self, event: str, **fields: Any) -> dict[str, Any]:
        """Write one audit row: redacted, kept here, logged, recorded when a recorder is, counted."""
        call_id = str(fields.get("tool_call_id") or "")
        if call_id and fields.get("title"):
            self._titles[call_id] = str(fields["title"])
            if len(self._titles) > self.KEPT:
                for stale in list(self._titles)[: len(self._titles) - self.KEPT]:
                    self._titles.pop(stale, None)
        elif call_id and call_id in self._titles and not fields.get("title"):
            fields["title"] = self._titles[call_id]
        row = redacted_row(
            {"event": event, **{k: v for k, v in fields.items() if v is not None}}
        )
        self.rows.append(row)
        del self.rows[: -self.KEPT]
        logger.info(
            "shield %s: %s",
            event,
            row.get("sentence") or row.get("title") or row.get("what") or "",
        )
        observe(row)
        if self.recorder is None:
            return row
        session = self.runtime_session_of(str(row.get("session") or ""))
        if not session:
            return row
        from agent_runtimes.agents.record import _SESSION

        token = _SESSION.set(session)
        try:
            self._record(event, row)
        finally:
            _SESSION.reset(token)
        return row

    def _kept_whole(self, kind: str) -> bool:
        """Whether the record names ``diffs`` or ``terminals``: fail closed without a recorder that says."""
        kept = getattr(self.recorder, "kept", None)
        return bool(kept(kind)) if callable(kept) else False

    def _display_for_record(self, display: Any) -> Any:
        """A diff or a terminal as the record keeps it: whole when named, else its summary."""
        if not isinstance(display, dict):
            return display
        shown = display.get("display")
        if shown == "diff" and not self._kept_whole("diff"):
            summary = diff_summary(
                str(display.get("path") or ""),
                str(display.get("new_text") or ""),
                display.get("old_text"),
            )
            return {"display": "diff", "language": display.get("language"), **summary}
        if shown == "terminal" and not self._kept_whole("terminal"):
            output = display.get("output")
            return {
                "display": "terminal",
                "terminal_id": display.get("terminal_id"),
                "command": display.get("command"),
                "exit_code": display.get("exit_code"),
                "bytes": len(str(output).encode("utf-8"))
                if output is not None
                else None,
                "released": display.get("released"),
            }
        return display

    def _record(self, event: str, fields: dict[str, Any]) -> None:
        """Write the row as the record's entry of the matching kind."""
        recorder = self.recorder
        title = str(
            fields.get("title") or fields.get("command") or fields.get("name") or event
        )
        decision = fields.get("decision")
        by = fields.get("by")
        if event == "permission" and by == "person":
            recorder.answered(
                title,
                str(fields.get("sentence") or ""),
                "approved" if decision == "allow" else "declined",
                str(fields.get("chosen") or ""),
            )
            return
        if event == "refusal":
            recorder.add(
                "decision",
                str(fields.get("sentence") or ""),
                {
                    "tool": title,
                    "behaviour": VERDICT_BEHAVIOUR["deny"],
                    "because": "shield",
                    "classes": [],
                    "refused": str(fields.get("sentence") or ""),
                },
            )
            return
        if event == "limit":
            recorder.add(
                "decision",
                str(
                    fields.get("sentence") or f"{title}: {fields.get('limit')} reached"
                ),
                {
                    "tool": title,
                    "behaviour": VERDICT_BEHAVIOUR.get(
                        str(decision), VERDICT_BEHAVIOUR["deny"]
                    ),
                    "because": "limit",
                    "classes": [fields["class"]] if fields.get("class") else [],
                    **{
                        key: fields[key]
                        for key in ("limit", "threshold", "count", "kind")
                        if fields.get(key) is not None
                    },
                },
            )
            return
        if (
            decision in VERDICT_BEHAVIOUR
            and by in ("policy", "shield", None)
            and (fields.get("sentence") or event in ("mcp", "permission"))
        ):
            recorder.add(
                "decision",
                str(fields.get("sentence") or f"{title}: {decision}"),
                {
                    "tool": title,
                    "behaviour": VERDICT_BEHAVIOUR[decision],
                    "because": str(fields.get("decided_by") or event),
                    "classes": [fields["class"]] if fields.get("class") else [],
                    **{
                        key: fields[key]
                        for key in (
                            "kind",
                            "rule",
                            "scope",
                            "tool_call_id",
                            "status",
                            "path",
                            "command",
                            "url",
                            "chosen",
                            "server",
                        )
                        if fields.get(key) is not None
                    },
                },
            )
            return
        if event == "display":
            # The diff or the terminal a tool result carried, as the page
            # draws it: whole only when the record names it.
            recorder.add(
                "tool_call",
                f"{title}: shown",
                {
                    "tool": title,
                    "tool_call_id": fields.get("tool_call_id"),
                    "display": self._display_for_record(fields.get("display")),
                },
            )
            return
        if event in self.ACTIONS:
            what = str(fields.get("status") or fields.get("what") or "done")
            recorder.add(
                "tool_call",
                f"{title}: {what}",
                {
                    "tool": title,
                    **{
                        key: fields[key]
                        for key in (
                            "tool_call_id",
                            "kind",
                            "class",
                            "status",
                            "what",
                            "diff",
                            "bytes",
                            "terminal_id",
                            "exit_code",
                            "signal",
                            "cwd",
                            "path",
                            "command",
                            "url",
                            "by",
                        )
                        if fields.get(key) is not None
                    },
                },
            )
            return
        if event in self.STEPS:
            recorder.add(
                "step",
                f"{event}: {fields.get('what') or title}",
                {
                    "event": event,
                    **{
                        key: fields[key]
                        for key in (
                            "what",
                            "mode",
                            "stop_reason",
                            "blocks",
                            "steps",
                            "status",
                            "scopes",
                            "rule",
                            "sentence",
                            "by",
                        )
                        if fields.get(key) is not None
                    },
                },
            )


# -- the runtime's face, what the inner client sees as its "client" -----------------------


class _RuntimeFace:
    """What the harness asks of its client, answered by the runtime through the agent."""

    def __init__(self, agent: ACPAgent) -> None:
        """Hold the agent the harness's requests are answered through."""
        self.agent = agent
        # The proxy's inner client reaches `client._conn.send_request` for an
        # elicitation; the runtime answers it here.
        self._conn = self

    async def session_update(self, session_id: str, update: Any, **kwargs: Any) -> None:
        """Queue an update the inner client let through, as a neutral event."""
        self.agent._take(session_id, normalize(session_id, update))

    async def request_permission(
        self,
        options: list[PermissionOption],
        session_id: str,
        tool_call: ToolCallUpdate,
        **kwargs: Any,
    ) -> RequestPermissionResponse:
        """Raise a permission the policy said to ask about through the runtime's approvals."""
        return await self.agent._person_answers(session_id, tool_call, options)

    async def send_request(self, method: str, params: Mapping[str, Any]) -> Any:
        """Answer ``elicitation/create``; no other request is made of this face."""
        if method == "elicitation/create":
            return await self.agent._question(dict(params))
        raise RequestError.method_not_found(method)

    async def ext_method(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        """Refuse an extension method: the runtime offers the harness none."""
        raise RequestError.method_not_found(f"_{method}")

    async def ext_notification(self, method: str, params: dict[str, Any]) -> None:
        """Hear an extension notification and do nothing with it."""
        return None


# -- the agent ------------------------------------------------------------------------------


class ACPAgent(BaseAgent, ShieldProxy):
    """A harness, driven over ACP, as a Datalayer agent (see the module)."""

    #: Where the turns' GenAI spans are made; the process's, under the scope, when ``None``.
    genai_tracer_provider: Any = None

    def __init__(
        self,
        *,
        agent_id: str,
        harness: HarnessSpec,
        command: Sequence[str],
        workspace: Path,
        policies: Sequence[Policy] | None = None,
        environment: Mapping[str, str] | None = None,
        lent: Sequence[LentToolset] = (),
        credential: str = "",
        lent_files: LentFiles | None = None,
        approvals: ToolApprovalManager | None = None,
        recorder: Any = None,
        name: str = "",
        description: str = "",
        state_store: Any = None,
        policy_maker: Callable[[list[Policy]], list[Policy]] | None = None,
        connect_url: str | None = None,
        companies: Sequence[str] = (),
        spec_id: str = "",
        managed_receipts: bool = False,
        agentspec_uid: str = "",
    ) -> None:
        """Build the agent on a harness, its command resolved (or the sidecar's URL), its policies given.

        ``managed_receipts`` (a managed runtime): the proxy's receipts are
        signed by the pydantic-ai path's signer
        (:func:`agent_runtimes.guardrails.aarm.receipt_signer`), the key IAM
        keeps for the agent ``agentspec_uid`` names, carry that agent's id
        as IAM names it (:func:`agent_runtimes.guardrails.aarm.receipt_agent_id`)
        and go to the runtime's log, which the gateway is sent; no local key
        signs them. Otherwise the proxy's own local key, beside its log.
        """
        self._agent_id = agent_id
        #: The checks of what a person asks that the agent's spec turns on:
        #: put to each message before the harness is given it.
        self.input_checks: list[InputCheckCapability] = []
        self.managed_receipts = managed_receipts
        self._agentspec_uid = agentspec_uid
        #: The agentspec bound: what a session's harness row is kept under
        #: (per (session, agent)), the runtime's agent id when none.
        self.spec_id = spec_id or agent_id
        #: The runtime sessions whose harness session is being loaded: a
        #: swap waits for them.
        self.loading: set[str] = set()
        #: The turns since this agent was swapped away, by ACP session: replayed
        #: as text with the first prompt after a swap back.
        self._since: dict[str, str] = {}
        #: The harness's sessions whose first prompt still owes the agent's
        #: instructions: the folder's own instructions file was kept.
        self._preface_due: set[str] = set()
        self.harness = harness
        self._name = name or harness.name
        self._description = description or harness.description
        #: The gateway toolsets the agent connects, lent at each
        #: session with the run's credential; nothing without one.
        self.lent = list(lent)
        #: The caller's token, kept for a run that carries none of its own.
        self.credential = credential
        self._handles: list[str] = []
        #: The skills and instructions written for it, read-only to it.
        self.lent_files = lent_files or LentFiles()
        self.approvals = approvals
        self.recorder = recorder
        self.state_store = state_store
        self.advertised: InitializeResponse | None = None
        self._face = _RuntimeFace(self)
        self._queues: dict[str, asyncio.Queue[Any]] = {}
        self._acp_of: dict[str, str] = {}
        self._runtime_of: dict[str, str] = {}
        #: The session each runtime session's turns are recorded under
        #: (`_recorded_session`), ``""`` for a run of no session.
        self._recorded_of: dict[str, str] = {}
        self._titles: dict[str, str] = {}
        self._kinds: dict[str, str] = {}
        #: What each call said it runs, and the displays it carried so far:
        #: a terminal's reference arrives in progress, its output at the end.
        self._commands: dict[str, str] = {}
        self._shown: dict[str, list[dict[str, Any]]] = {}
        #: The command each terminal runs, learnt from the Shield's own row
        #: (which says its command) for the harness's row (which may not).
        self._terminal_commands: dict[str, str] = {}
        self._replayed: dict[str, int] = {}
        #: ACP session -> the authority its lent MCP carries (``_authority_of``).
        self._lent_authority: dict[str, str] = {}
        self._cancelled: dict[str, asyncio.Event] = {}
        self._failures: dict[str, str] = {}
        #: The approvals a run raises through: the transport's (A2A's
        #: ``input-required``, the ACP route's relay) when the run brings
        #: them, else the runtime's tool approvals.
        self._approvals_of: dict[str, Any] = {}
        loaded = [
            LoadedPolicy(policy=policy, origin=_origin_of(policy))
            for policy in (policies if policies is not None else policies_of(None))
        ]
        #: How the policies are made again when IAM's documents change:
        #: given the managed documents, the full set in force.
        self.policy_maker: Callable[[list[Policy]], list[Policy]] | None = policy_maker
        self._stop_listening: Callable[[], None] | None = None
        #: The skills and guards rules of its organization, teams and person,
        #: as documents of the policy (`harness_permissions`), and how they are
        #: read again at each session's start; none outside an agent.
        self.harness_permissions: Any = None
        self.permissions_reader: Callable[[], Any] | None = None
        self._permission_documents: list[Policy] = []
        # The authorizer and the subject: IAM's AuthZen
        # route with the run's credential, the deployment or the account the run
        # acts as; the lent tools of a company classed by agentspecs' table, the
        # companies named so that a fetch to one is refused.
        from agent_runtimes.guardrails import shield_authorizer  # noqa: PLC0415

        self.companies: list[str] = list(companies)
        # The authorizer reads the credential at each decision
        # (``_decision_credential``): the deployment's principal token the
        # runtime holds now, not the creator's key kept from the start.
        held = self._decision_credential()
        receipts: Any = None
        identity: Any = None
        if managed_receipts:
            from agent_shield.aarm import AgentIdentity  # noqa: PLC0415

            from agent_runtimes.guardrails.aarm import (  # noqa: PLC0415
                receipt_agent_id,
                receipt_log,
            )

            # The agent IAM signs for is the one the gateway verifies with.
            identity = AgentIdentity(
                id=receipt_agent_id(
                    agentspec_uid, held or credential, local=agent_id, managed=True
                ),
                role="native-agent",
            )
            receipts = receipt_log()
        ShieldProxy.__init__(
            self,
            list(command),
            policies=loaded,
            audit=RecordAudit(
                recorder,
                lambda acp: (
                    self._recorded_of.get(self._runtime_of.get(acp) or "") or None
                ),
            ),
            workspace=workspace,
            agent_env=dict(environment or {}),
            connect_url=connect_url,
            authorizer=shield_authorizer.runtime_authorizer(
                self._decision_credential if held else credential
            ),
            # The subject is this agent's own property, read when it is
            # needed (``subject``): built before the keeper hands the
            # principal token, it would otherwise stay the creator's account.
            subject=None,
            tool_class=shield_authorizer.lent_tool_class,
            companies=self.companies,
            receipts=receipts,
            agent=identity,
        )
        self._read_what_is_asked()

    @property
    def signer(self) -> Any:
        """The key each session's mediator signs with: IAM's on a managed runtime, else the proxy's local one.

        Read as each session opens. On a managed runtime IAM's key alone,
        as the pydantic-ai path signs
        (:func:`agent_runtimes.guardrails.aarm.receipt_signer`): IAM not
        answering, or not named, raises, and the session does not open.
        """
        if not self.managed_receipts:
            return ShieldProxy.signer.fget(self)
        from agent_runtimes.guardrails.aarm import receipt_signer

        return receipt_signer(
            self._decision_credential,
            agentspec_uid=self._agentspec_uid,
            managed=True,
        )

    @property
    def subject(self) -> Any:
        """Who the run acts as, read when it is needed: the deployment served, else the credential's account.

        The Shield copies it into each session as the session opens, and
        IAM answers only a token asking about itself. An agent built before
        the keeper hands the deployment's principal token — a kept
        agent loads its agent first — would otherwise ask as the creator's
        account while ``_decision_credential`` holds the principal token. The
        subject follows the credential, as the credential follows the keeper.
        """
        from agent_runtimes.guardrails import shield_authorizer  # noqa: PLC0415

        held = self._decision_credential()
        return shield_authorizer.runtime_subject(
            held,
            self._deployment_served() or shield_authorizer.deployment_of_token(held),
        )

    @subject.setter
    def subject(self, value: Any) -> None:
        """``ShieldProxy.__init__`` assigns what it is given; this agent reads its own."""
        return None

    def _deployment_served(self) -> str:
        """The deployment this agent serves, or ``""`` (a Preview, a test, no agent)."""
        from agent_runtimes.agents.principal import deployment_of
        from agent_runtimes.models.models import agentspec_instance_of

        return deployment_of(agentspec_instance_of(self._agent_id))

    def _decision_credential(self) -> str:
        """The credential the Shield's authorizer asks IAM with, read at each decision.

        The deployment's principal token the runtime holds now — renewed by
        its keeper while the deployment is kept on — else the run's own. A
        harness the keeper relaunched starts under the owner's minted key,
        which lives fifteen minutes. As ``_bearer_of`` does for
        the gateway, the token is read when it is needed.
        """
        from agent_runtimes.agents.principal import principal_token

        deployment = self._deployment_served()
        if deployment:
            held = principal_token(deployment)
            if held:
                return held
        return self.credential

    # -- the policies while running ---------------------------------------

    def _listen_for_policies(self) -> None:
        """Be told of IAM's changed documents, and of an outage, while this agent runs."""
        if self.policy_maker is None or self._stop_listening is not None:
            return
        policies = runtime_policies()
        if not policies.is_managed:
            return

        def changed(managed: list[Policy]) -> None:
            self.replace_policies(
                [
                    LoadedPolicy(policy=policy, origin=_origin_of(policy))
                    for policy in self.policy_maker(managed)  # type: ignore[misc]
                ]
            )

        self._stop_listening = policies.listen(changed, self.refuse_all)

    def _rules_from(self, runtime_session: str) -> Callable[[], Sequence[Rule]]:
        """The rules a person added to the runtime's session, read at every decision."""
        return lambda: session_rules().of(runtime_session)

    def _governed(self, session: SessionState, runtime_session: str) -> None:
        """The session decided with what this runtime keeps of it: a person's rules for it, and what it did.

        What the runtime's session did, whichever session of the harness it
        did it in: one opened in place of another goes on from it.
        """
        session.rules_from = self._rules_from(runtime_session)
        session.use_from = lambda: self._use_of(runtime_session)
        session.taken()

    def _use_of(self, runtime_session: str) -> SessionUse:
        """What this agent did in a session of the runtime."""
        return session_uses().of(runtime_session, self.agent_id)

    async def forget_session(self, runtime_session: str) -> None:
        """Let go of the harness's session for a session of the runtime that ended."""
        acp_session = self._acp_of.pop(runtime_session, None)
        if acp_session is None:
            return
        for held in (
            self._runtime_of,
            self._lent_authority,
            self._since,
            self._queues,
        ):
            held.pop(acp_session, None)
        session = self.sessions.pop(acp_session, None)
        if session is not None and session.terminals is not None:
            await session.terminals.release_all()

    def rules_in_force_of(self, runtime_session: str) -> dict[str, Any] | None:
        """What decides the runtime's session, or ``None`` when the harness holds no session for it."""
        acp_session = self._acp_of.get(runtime_session)
        if not acp_session or acp_session not in self.sessions:
            return None
        return self.rules_in_force(acp_session)

    # -- BaseAgent ---------------------------------------------------------------------

    @property
    def name(self) -> str:
        """The agent's name: the request's, else the harness's."""
        return self._name

    @property
    def description(self) -> str:
        """The agent's description: the request's, else the harness's."""
        return self._description

    @property
    def version(self) -> str:
        """The adapter's pinned version, as the register has it."""
        return self.harness.registered.version or "0"

    @property
    def agent_id(self) -> str:
        """The id the runtime registered the agent under."""
        return self._agent_id

    @property
    def workspace(self) -> Path:
        """The workspace the harness runs in."""
        assert self.pinned_workspace is not None
        return self.pinned_workspace.root

    def get_tools(self) -> list[ToolDefinition]:
        """No tools of its own: a harness's native tools are its own, the lent ones the gateway's."""
        # The harness's native tools are its own; the lent ones are the gateway's.
        return []

    @property
    def client(self) -> Any:
        """The face the inner client answers to: the runtime's, not an ACP client."""
        return self._face

    async def new_session(self, cwd: str, mcp_servers: list, **kwargs: Any) -> Any:
        """A session of the harness, held in the mode, and given the settings, that make it ask."""
        from agent_runtimes.adapters import harness_inference

        asking = harness_inference.session_meta(self.harness.id)
        if asking:
            # The asking wins over what a caller's `_meta` says of the same keys.
            kwargs = _merged_meta(kwargs, asking)
        answer = await ShieldProxy.new_session(self, cwd, mcp_servers, **kwargs)
        await self._hold_asking_mode(answer.session_id)
        return answer

    async def start_agent(self) -> Any:
        """Launch the harness, its Codex commands held for the Shield, its sessions loaded with their asking."""
        from agent_runtimes.adapters import harness_inference

        if self._channel is not None:
            return self._channel
        if self.harness.id == "codex":
            await self._open_gate()
        channel = await ShieldProxy.start_agent(self)
        asking = harness_inference.session_meta(self.harness.id)
        if asking:
            _load_with_meta(channel, asking)
        return channel

    async def stop_agent(self) -> None:
        """End the harness's process, and the gate its hook asks through."""
        await ShieldProxy.stop_agent(self)
        await self._close_gate()

    # -- the gate a harness's hook asks the Shield through -------------------------

    def _gate_paths(self) -> tuple[Path, Path, Path]:
        """The hook's script, its socket's directory and the socket: stable, so its trust is too."""
        import hashlib
        import tempfile

        from agent_shield.aarm.receipts import shield_home

        key = hashlib.sha256(
            f"{self.agent_id}\0{self.workspace}".encode("utf-8")
        ).hexdigest()[:16]
        # A socket's path is short (108 bytes): under the temporary directory,
        # in a directory of this user's alone.
        directory = Path(tempfile.gettempdir()) / f"dl-shield-{os.getuid()}" / key
        return shield_home() / "gate" / "codex-hook.cjs", directory, directory / "s"

    async def _open_gate(self) -> None:
        """Listen for Codex's hook, and give Codex the hook (fail closed when it cannot be).

        Codex runs the commands its sandbox contains without asking: its
        PreToolUse hook holds each one until the Shield has decided it
        (:data:`harness_inference.CODEX_HOOK`). Over the sidecar bridge the
        harness's environment is not this runtime's to give: the hook is not
        given, and the check after ``initialize`` refuses the harness.
        """
        from agent_runtimes.adapters import harness_inference

        if self.connect_url:
            return
        script, directory, socket_path = self._gate_paths()
        if len(str(socket_path)) > 100:
            raise HarnessRefused(
                f"{self.harness.name}'s commands cannot be held for the Shield: the "
                f"socket path {socket_path} is too long (set TMPDIR shorter)."
            )
        node = shutil.which("node", path=self.agent_env.get("PATH")) or shutil.which(
            "node"
        )
        if node is None:
            raise HarnessRefused(
                f"{self.harness.name}'s commands cannot be held for the Shield: its "
                "hook runs on node, which is not on the PATH."
            )
        for place in (directory.parent, directory):
            place.mkdir(exist_ok=True, mode=0o700)
            if place.stat().st_uid != os.getuid():
                raise HarnessRefused(
                    f"{self.harness.name}'s commands cannot be held for the Shield: "
                    f"{place} belongs to another user."
                )
            os.chmod(place, 0o700)
        script.parent.mkdir(parents=True, exist_ok=True)
        if (
            not script.is_file()
            or script.read_text(encoding="utf-8") != harness_inference.CODEX_HOOK
        ):
            script.write_text(harness_inference.CODEX_HOOK, encoding="utf-8")
        with contextlib.suppress(FileNotFoundError):
            socket_path.unlink()
        self._gate: Optional[asyncio.AbstractServer] = await asyncio.start_unix_server(
            self._answer_gate, path=str(socket_path)
        )
        os.chmod(socket_path, 0o600)
        import shlex

        command = shlex.join([node, str(script), str(socket_path)])
        self.agent_env[harness_inference.CODEX_CONFIG_VARIABLE] = json.dumps(
            {"hooks": harness_inference.codex_hooks(command)}
        )
        self._gate_command = command

    async def _close_gate(self) -> None:
        gate = getattr(self, "_gate", None)
        if gate is None:
            return
        self._gate = None
        gate.close()
        with contextlib.suppress(Exception):
            await gate.wait_closed()
        with contextlib.suppress(FileNotFoundError):
            self._gate_paths()[2].unlink()

    async def _answer_gate(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        """One command Codex's hook holds: decided as ACP's permission request, the answer said back."""
        try:
            line = await reader.readline()
            allowed, reason = await self.decide_hooked(json.loads(line or b"null"))
        except Exception as exc:  # noqa: BLE001 - any failure is a refusal
            allowed, reason = False, f"The Shield could not decide this step: {exc}"
        with contextlib.suppress(Exception):
            writer.write(
                (json.dumps({"allow": allowed, "reason": reason}) + "\n").encode()
            )
            await writer.drain()
            writer.close()

    async def decide_hooked(self, asked: Any) -> tuple[bool, str]:
        """Whether a step a harness's hook holds may run, and why not; decided before it runs.

        The same decision as the harness's own ``session/request_permission``
        (rules, the person's answer, the receipt): a step of a session the
        Shield did not open, or one it cannot read, is refused.
        """
        from acp.schema import PermissionOption

        from agent_runtimes.adapters import harness_inference

        if not isinstance(asked, Mapping):
            return False, "The Shield could not read this step, so it is refused."
        session_id = str(asked.get("session_id") or "")
        if session_id not in self.sessions:
            return False, (
                f"{self.harness.name} ran a step outside the sessions the Shield opened "
                f"({session_id or 'none named'}): refused."
            )
        options = [
            PermissionOption(option_id="allow", name="Allow", kind="allow_once"),
            PermissionOption(option_id="reject", name="Refuse", kind="reject_once"),
        ]
        tool_call = harness_inference.hooked_tool_call(asked)
        try:
            answer = await self.inner.request_permission(options, session_id, tool_call)
        except RequestError as refused:
            return False, str(refused)
        if getattr(answer.outcome, "option_id", None) == "allow":
            return True, ""
        decision = self.sessions[session_id].decisions.get(tool_call.tool_call_id)
        sentence = getattr(decision, "sentence", "") or ""
        return False, sentence or "The Shield refused this step."

    async def _trust_codex_hook(self) -> None:
        """Have Codex trust the hook it was given, and check it holds every command; else refuse.

        Codex runs a hook only once trusted (``_codex/hooks/list`` and
        ``_codex/hooks/trust``, codex-acp 2.2.2): one not listed — over the
        sidecar bridge, or a Codex that runs no hooks — refuses the harness.
        """
        command = getattr(self, "_gate_command", None)
        where = str(self.workspace)
        try:
            listed = await self._channel.request("_codex/hooks/list", {"cwd": where})
            hooks = [
                hook
                for hook in (listed or {}).get("hooks") or []
                if command is not None and command in json.dumps(hook)
            ]
            if not hooks:
                raise RuntimeError(
                    "its hook is not among the hooks Codex runs"
                    + (
                        " (over the sidecar bridge it cannot be given)"
                        if self.connect_url
                        else ""
                    )
                )
            asked = [
                {"key": hook["key"], "currentHash": hook["currentHash"]}
                for hook in hooks
            ]
            trusted = await self._channel.request(
                "_codex/hooks/trust", {"cwd": where, "hooks": asked}
            )
            if not (trusted or {}).get("trusted"):
                raise RuntimeError("Codex did not record its hook as trusted")
        except Exception as exc:  # noqa: BLE001 - fail closed
            raise HarnessRefused(
                f"{self.harness.name} is refused: the commands it runs without asking "
                f"cannot be held for the Shield ({exc})."
            ) from None

    async def load_session(
        self, cwd: str, mcp_servers: list, session_id: str, **kwargs: Any
    ) -> Any:
        """A session loaded again, held in the mode that makes it ask."""
        answer = await ShieldProxy.load_session(
            self, cwd, mcp_servers, session_id, **kwargs
        )
        await self._hold_asking_mode(session_id)
        return answer

    async def set_session_mode(
        self, mode_id: str, session_id: str, **kwargs: Any
    ) -> Any:
        """Change a session's mode; never out of the one that makes its harness ask."""
        from agent_runtimes.adapters import harness_inference

        asking = harness_inference.asking_mode(self.harness.id)
        if asking is not None and mode_id != asking:
            raise RequestError(
                REFUSED,
                f"{self.harness.name} stays in {asking}: in {mode_id} it would act "
                "before the Shield has decided.",
            )
        return await ShieldProxy.set_session_mode(self, mode_id, session_id, **kwargs)

    async def _hold_asking_mode(self, session_id: str) -> None:
        """Put a session in the mode that makes its harness ask, or refuse it: fail closed."""
        from agent_runtimes.adapters import harness_inference

        asking = harness_inference.asking_mode(self.harness.id)
        if asking is None:
            return
        try:
            await ShieldProxy.set_session_mode(self, asking, session_id)
        except Exception as exc:
            raise HarnessRefused(
                f"{self.harness.name} would not take the {asking} mode, so the Shield "
                f"could not decide its steps: {exc}"
            ) from None

    def _read_what_is_asked(self) -> None:
        """Permission requests read as the tool they are about, before the Shield decides."""
        from agent_runtimes.adapters import harness_inference

        asked = self.inner.request_permission

        async def request_permission(
            options: list[Any], session_id: str, tool_call: Any, **kwargs: Any
        ) -> Any:
            return await asked(
                options,
                session_id,
                harness_inference.asked_tool_call(self.harness.id, tool_call),
                **kwargs,
            )

        self.inner.request_permission = request_permission

    @property
    def started(self) -> bool:
        """Whether the harness's process is running."""
        return self._channel is not None

    def _routed(self) -> Any:
        """The route the harness's model calls take through ai-inference, or ``None``."""
        from agent_runtimes.adapters import harness_inference

        route = harness_inference.ROUTES.get(self.harness.id)
        if route is None or route.base_url_variable not in self.agent_env:
            return None
        return route

    async def _await_routed_token(self) -> float:
        """Wait, bounded, for the runtime's token when a routed harness has none yet.

        An always-on agent's first keep on a fresh runtime starts its harness
        as the companion is still giving the runtime its token: the start
        waits `INFERENCE_TOKEN_WAIT` for it rather than refusing. An expired
        token is not waited on — a new one is not coming.

        Returns
        -------
        float
            How long was waited, in seconds; 0 when nothing was.
        """
        from agent_runtimes.models import offered

        if self._routed() is None or offered.inference_token():
            return 0.0
        started = time.monotonic()
        await offered.await_inference_token()
        return time.monotonic() - started

    def _give_routed_token(self, waited: float = 0.0) -> None:
        """What a harness whose calls go through ai-inference is told as it starts.

        The relay's handle in the place of the token, which stays in this
        process (`routes.inference_relay`). A runtime with no token now, or an
        expired one, is a refusal in a sentence before the process is launched,
        saying how long was waited for it (`_await_routed_token`), when it was.
        """
        from agent_runtimes.adapters import harness_inference
        from agent_runtimes.models.offered import inference_token_refusal

        route = self._routed()
        if route is None:
            return
        refusal = inference_token_refusal()
        if refusal:
            after = f" (waited {waited:.0f}s for it)" if waited >= 1 else ""
            raise HarnessRefused(
                f"{self.harness.name} calls its model through ai-inference with this runtime's token: {refusal}{after}"
            )
        from agent_runtimes.models.models import (
            agentspec_instance_of,
            inference_usage_headers,
        )

        handle = harness_inference.relay_handle()
        self.agent_env[route.token_variable] = handle
        # Each call metered under the agent and deployment served, and
        # the engine this runtime runs on.
        headers = inference_usage_headers(agentspec_instance_of(self._agent_id))
        base_url = self.agent_env[route.base_url_variable]
        if route.config_variable:
            self.agent_env[route.config_variable] = harness_inference.inline_config(
                route, base_url, handle, headers=headers
            )
        if route.directory_variable:
            self.agent_env[route.directory_variable] = str(
                harness_inference.write_config_directory(
                    route, self.workspace, base_url, headers=headers
                )
            )
        if route.headers_variable and headers:
            self.agent_env[route.headers_variable] = harness_inference.custom_headers(
                headers
            )

    async def initialize(self) -> None:
        """Launch the harness and negotiate; refuse what its spec asked that it lacks."""
        if self.started:
            return
        self._give_routed_token(await self._await_routed_token())
        self._listen_for_policies()
        try:
            channel = await self.start_agent()
        except HarnessRefused:
            await self.stop_agent()
            raise
        except (OSError, RuntimeError) as exc:
            where = self.connect_url or (self.command[0] if self.command else "?")
            raise HarnessRefused(
                f"{self.harness.name} did not start ({where}): {exc}"
            ) from None
        try:
            answer = await channel.initialize(
                client_capabilities=SHIELD_CLIENT_CAPABILITIES,
                client_info=RUNTIME_CLIENT_INFO,
            )
        except Exception as exc:
            await self.stop_agent()
            raise HarnessRefused(
                f"{self.harness.name} did not answer initialize: {exc}"
            ) from None
        problems = advertised_problems(self.harness, answer)
        if problems:
            await self.stop_agent()
            raise HarnessRefused(" ".join(problems))
        if self.harness.id == "codex":
            try:
                await self._trust_codex_hook()
            except HarnessRefused:
                await self.stop_agent()
                raise
        self.advertised = answer
        agent = answer.agent_info
        logger.info(
            "Harness %s started: %s %s, shield %s, workspace %s",
            self.harness.id,
            agent.name if agent else self.command[0],
            agent.version if agent else "",
            shield_version,
            self.workspace,
        )

    async def cleanup(self) -> None:
        """Cancel every open turn and end the harness's process."""
        if self._channel is not None:
            for session_id in list(self.sessions):
                with contextlib.suppress(Exception):
                    await self._channel.cancel(session_id)
        for queue in self._queues.values():
            queue.put_nowait(_TURN_ENDED)
        await self.stop_agent()
        self.sessions.clear()
        self.advertised = None
        self._release_lent()
        if self._stop_listening is not None:
            self._stop_listening()
            self._stop_listening = None

    async def run(self, prompt: str, context: AgentContext) -> AgentResponse:
        """One turn, collected: the text, the tool calls and their results."""
        text: list[str] = []
        calls: list[ToolCall] = []
        results: list[ToolResult] = []
        metadata: dict[str, Any] = {}
        async for event in self.stream(prompt, context):
            if event.type == "text":
                text.append(str(event.data))
            elif event.type == "tool_call":
                data = event.data
                calls.append(
                    ToolCall(
                        id=str(data["id"]),
                        name=str(data["name"]),
                        arguments=dict(data.get("arguments") or {}),
                    )
                )
            elif event.type == "tool_result":
                data = event.data
                results.append(
                    ToolResult(
                        tool_call_id=str(data["id"]),
                        result=data.get("result"),
                        error=data.get("error"),
                    )
                )
            elif event.type == "done":
                metadata.update(event.data or {})
            elif event.type == "error":
                metadata["error"] = str(event.data)
        return AgentResponse(
            content="".join(text),
            tool_calls=calls,
            tool_results=results,
            metadata=metadata,
        )

    async def stream(
        self, prompt: str, context: AgentContext
    ) -> AsyncIterator[StreamEvent]:
        """Run one turn: the harness's updates as the runtime's events, then ``done``.

        Its GenAI spans written as they come: an ``invoke_agent`` span
        for the turn, an ``execute_tool`` span for each tool call. A message
        an input check stops is not handed to the harness, nor in a span.
        """
        blocked = None
        if self.input_checks:
            prompt, blocked = await self._checked(prompt, context)
        kept = (
            what_is_kept(stopped_of(blocked), model_messages([_asked(prompt)]))
            if blocked is not None
            else None
        )
        spans = HarnessTurnSpans(
            agent_id=self._agent_id,
            agent_name=self.name,
            harness=self.harness.id,
            session_id=context.session_id,
            tracer_provider=self.genai_tracer_provider,
        )
        async for event in traced_turn(
            self._stream_turn(prompt, context)
            if blocked is None or kept is None
            else self._stopped_turn(blocked, kept.asked, context),
            prompt if kept is None else kept.asked,
            spans,
        ):
            yield event

    async def _checked(
        self, prompt: str, context: AgentContext
    ) -> tuple[str, InputBlockedError | None]:
        """What is asked, as the harness is given it, and what an input check
        stopped of it, or of an earlier question that none read yet.
        """
        earlier = [
            message
            for message in context.conversation_history
            # What a tool gave is no person's words.
            if not isinstance(message, dict)
            or (
                isinstance(message.get("content"), str)
                and _role_of(message) in ("user", "assistant", "agent")
            )
        ]
        try:
            return (
                await check_asked(self.input_checks, prompt, model_messages(earlier)),
                None,
            )
        except InputBlockedError as blocked:
            return prompt, blocked

    async def _stopped_turn(
        self, blocked: InputBlockedError, asked: str, context: AgentContext
    ) -> AsyncIterator[StreamEvent]:
        """A turn the harness was not given: why, in the record and the stream."""
        recorded = self._recorded_session(context)
        if self.recorder is not None and recorded:
            self.recorder.start(recorded)
            self.recorder.ran(recorded)
            await self._record_end(recorded, asked, str(blocked), "stopped")
        yield StreamEvent(type="error", data=blocked)

    async def _stream_turn(
        self, prompt: str, context: AgentContext
    ) -> AsyncIterator[StreamEvent]:
        """Run one turn: the harness's updates as the runtime's events, then ``done``."""
        if not self.started:
            await self.initialize()
        runtime_session = context.session_id
        recorded = self._recorded_session(context)
        self._recorded_of[runtime_session] = recorded
        queue: asyncio.Queue[Any] = asyncio.Queue()
        said: list[str] = []
        status = "answered"
        #: Why the turn stopped, kept as its answer when it said nothing.
        refusal = ""
        acp_session = ""
        turn: asyncio.Task[PromptResponse] | None = None
        try:
            acp_session, opening = await self._session_for(context, queue)
            self._queues[acp_session] = queue
            self._cancelled[acp_session] = asyncio.Event()
            self._failures.pop(acp_session, None)
            self._approvals_of[acp_session] = (
                context.metadata.get("approvals") or self.approvals
            )
            if self.recorder is not None and recorded:
                self.recorder.start(recorded)
                self.recorder.ran(recorded)
            for event in opening:
                yield event
            turn = asyncio.create_task(
                self._traced_prompt(prompt, acp_session, runtime_session),
                name=f"harness.{self._agent_id}.{acp_session}",
            )
            turn.add_done_callback(lambda _: queue.put_nowait(_TURN_ENDED))
            while True:
                item = await queue.get()
                if item is _TURN_ENDED:
                    break
                for event in self._events_of(item, acp_session):
                    if event.type == "text":
                        said.append(str(event.data))
                    yield event
            answer = turn.result()
            failed = self._failures.pop(acp_session, None)
            ended: dict[str, Any] = {
                "stop_reason": answer.stop_reason,
                "session_id": acp_session,
            }
            if failed:
                ended["sentence"] = failed
                status = "stopped"
                refusal = failed
            yield StreamEvent(type="done", data=ended)
        except (asyncio.CancelledError, GeneratorExit):
            status = "gone"
            if acp_session:
                await self._cancel_turn(acp_session, turn)
            raise
        except RequestError as exc:
            status = "stopped"
            sentence = f"{self.harness.name} refused the turn: {_message_of(exc)}"
            refusal = sentence
            self._failures.pop(acp_session, None)
            yield StreamEvent(type="error", data=sentence)
        except HarnessRefused as refused:
            status = "stopped"
            refusal = str(refused)
            yield StreamEvent(type="error", data=str(refused))
        finally:
            self._queues.pop(acp_session, None)
            self._cancelled.pop(acp_session, None)
            self._approvals_of.pop(acp_session, None)
            if self.recorder is not None and recorded:
                await self._record_end(
                    recorded, prompt, "".join(said) or refusal, status
                )

    def _prompt_with_since(self, prompt: str, acp_session: str) -> str:
        """The prompt, the turns since a swap away replayed before it, once."""
        since = as_given(self.input_checks, self._since.pop(acp_session, ""))
        return f"{since}\n\n{prompt}" if since else prompt

    def _prompt_blocks(self, prompt: str, acp_session: str) -> list[Any]:
        """
        The blocks of a turn's prompt: the agent's instructions first, once per
        harness session, when the folder's own instructions file was kept;
        then the prompt with the turns since a swap.
        """
        blocks: list[Any] = []
        if acp_session in self._preface_due:
            self._preface_due.discard(acp_session)
            preface = self.lent_files.preface()
            if preface:
                blocks.append(text_block(preface))
        blocks.append(text_block(self._prompt_with_since(prompt, acp_session)))
        return blocks

    async def _traced_prompt(
        self, prompt: str, acp_session: str, runtime_session: str
    ) -> PromptResponse:
        """The turn as a span of the trace the face arrived on.

        A child of whatever is current — the A2A or AG-UI request's span,
        which carries the caller's ``traceparent`` — so one trace runs from
        the caller through this turn to the harness (handed the context in
        the prompt's ``_meta.traceparent``) and the lent gateway tools. The
        audit's rows are its events; nothing without OpenTelemetry.
        """
        with turn_span(
            acp_session,
            **{
                "shield.harness": self.harness.id,
                "shield.agent": self._agent_id,
                "shield.runtime_session": runtime_session,
            },
        ):
            # What reaches the gateway for it carries this turn's trace from now on.
            traceparent = trace_headers().get("traceparent")
            for handle in self._handles:
                with contextlib.suppress(ValueError):
                    carry(handle, traceparent)
            # The turn inside this span: `ShieldProxy.prompt` would open a second.
            return await ShieldProxy.run_turn(
                self, self._prompt_blocks(prompt, acp_session), acp_session
            )

    # -- sessions -----------------------------------------------------------------

    async def _session_for(
        self, context: AgentContext, queue: asyncio.Queue[Any]
    ) -> tuple[str, list[StreamEvent]]:
        """The harness's session for the runtime's: kept, loaded, or new and said so.

        A session opened (new or loaded) first reads the skills and guards
        rules again (`_permissions_at_start`): an always-on agent takes a
        changed rule at its next session, and what they change is said first.
        """
        known = self._acp_of.get(context.session_id)
        if (
            known
            and known in self.sessions
            and self._lent_authority.get(known) == self._authority_of(context)
        ):
            return known, []
        said = self._permissions_at_start()
        session, opening = await self._open_session_for(context, queue)
        return session, [*(_said(sentence) for sentence in said), *opening]

    def _permissions_at_start(self) -> list[str]:
        """The skills and guards rules read again as a session opens; what they change, in sentences.

        Fail closed: rules that cannot be read on a managed runtime, or a
        required guard the Shield cannot hold a harness to, refuse the session.
        A change is in force at once: the documents made of the rules are
        replaced, the others kept.
        """
        if self.permissions_reader is None:
            return []
        from agent_shield.guardrails.harness import SetAsideRefused
        from agent_shield.saas.permissions import PermissionsUnavailable

        try:
            # On a managed runtime, a withheld skill's folder back in the
            # workspace is set aside again, and an allowed one put back.
            fresh = self.permissions_reader()
        except (PermissionsUnavailable, SetAsideRefused) as unavailable:
            raise HarnessRefused(
                f"{self.harness.name} starts no session: {str(unavailable).rstrip('.')}."
            ) from None
        if fresh.refused:
            raise HarnessRefused(" ".join(fresh.refused))
        if fresh != self.harness_permissions:
            self.harness_permissions = fresh
            others = [
                policy
                for policy in self.policies
                if not any(policy is held for held in self._permission_documents)
            ]
            self.replace_policies(
                [
                    LoadedPolicy(policy=policy, origin=_origin_of(policy))
                    for policy in self.with_permissions(others)
                ]
            )
        return list(fresh.said)

    def with_permissions(self, policies: list[Policy]) -> list[Policy]:
        """The documents made of the skills and guards rules, before ``policies`` (`permitted_policies`)."""
        if self.harness_permissions is None:
            return policies
        made, permitted = permitted_policies(self.harness_permissions, policies)
        self._permission_documents = made
        return permitted

    async def _open_session_for(
        self, context: AgentContext, queue: asyncio.Queue[Any]
    ) -> tuple[str, list[StreamEvent]]:
        """The harness's session for the runtime's, opened: loaded, or new and said so."""
        runtime_session = context.session_id
        # Whose authority the session's lent MCP carries: a delegated
        # execution's credential, or the runtime's own. A turn under another
        # does not run on servers lent with the first.
        authority = self._authority_of(context)
        known = self._acp_of.get(runtime_session)
        if known and known in self.sessions:
            if self._lent_authority.get(known) == authority:
                return known, []
            servers = self._lent_servers(self._bearer_of(context), runtime_session)
            return await self._new_session(
                runtime_session,
                f"This turn carries another authority than {self.harness.name}'s session {known} was lent "
                "its tools with, so it starts a new session whose tools carry this turn's: the earlier "
                "turns of this conversation were not replayed to it.",
                servers,
                authority,
            )
        kept = known or await self._kept_session(runtime_session)
        # What a session of the harness that cannot be brought back is given
        # in its place: the conversation so far, as text, with its first prompt.
        given = GivenBack.of(context.conversation_history)
        # What the session is lent: the gateway's toolsets with the run's
        # credential, in the shape the harness takes.
        servers = self._lent_servers(self._bearer_of(context), runtime_session)
        if kept and self.loads_sessions:
            # The agent replays what it kept; the queue holds it for the comparison.
            self._queues[kept] = queue
            self._runtime_of[kept] = runtime_session
            self._replayed[kept] = 0
            self.loading.add(runtime_session)
            try:
                await self.load_session(str(self.workspace), servers, kept)
            except RequestError as exc:
                self.loading.discard(runtime_session)
                self.sessions.pop(kept, None)
                self._queues.pop(kept, None)
                return await self._new_session(
                    runtime_session,
                    f"{self.harness.name} could not load its session {kept} ({_message_of(exc)}): "
                    f"{_starts_again(given)}",
                    servers,
                    authority,
                    given=given,
                )
            try:
                await self._channel_drain(kept)
            finally:
                self.loading.discard(runtime_session)
            self._acp_of[runtime_session] = kept
            self._lent_authority[kept] = authority
            self._replayed.pop(kept, None)
            self._governed(self.sessions[kept], runtime_session)
            # What the agent replayed is for the comparison, never the new
            # turn's answer: counted, then let go.
            replayed = 0
            while not queue.empty():
                if isinstance(queue.get_nowait(), UserText):
                    replayed += 1
            # Compared with this agent's own spans of the record: a
            # session swapped away at turn 4 and back at turn 6 loads turns
            # 1–4; turns 5–6, another agent's, are replayed as text below.
            own, since = own_and_since(context.conversation_history, self.spec_id)
            turns = len(own)
            opening: list[StreamEvent] = []
            if replayed != turns:
                opening.append(
                    _said(
                        f"{self.harness.name} replayed {replayed} turn(s) of its session {kept}; "
                        f"the record holds {turns} of its own: they differ."
                    )
                )
            if since:
                self._since[kept] = since
            self._preface_due.add(kept)
            kept_line = kept_said(self.lent_files, self.harness, self.workspace)
            if kept_line:
                opening.insert(0, _said(kept_line))
            return kept, opening
        sentence = ""
        if kept and not self.loads_sessions:
            sentence = (
                f"{self.harness.name} advertises no loadSession, so its session {kept} cannot be loaded: "
                f"{_starts_again(given)}"
            )
        elif context.conversation_history:
            sentence = f"{self.harness.name}'s session is new: {_starts_again(given, new=True)}"
        return await self._new_session(
            runtime_session, sentence, servers, authority, given=given
        )

    async def _new_session(
        self,
        runtime_session: str,
        sentence: str,
        servers: list[Any],
        authority: str,
        *,
        given: "GivenBack | None" = None,
    ) -> tuple[str, list[StreamEvent]]:
        """Open a session in the workspace, keep its id, and say ``sentence``
        first when there is one. ``given`` is the conversation so far, as
        text: told to the harness before its first prompt, once.
        """
        answer = await self.new_session(str(self.workspace), servers)
        acp_session = answer.session_id
        if given is not None and given.text:
            self._since[acp_session] = given.text
        self._lent_authority[acp_session] = authority
        self._acp_of[runtime_session] = acp_session
        self._runtime_of[acp_session] = runtime_session
        self._governed(self.sessions[acp_session], runtime_session)
        native = native_session_id_of(self.harness, getattr(answer, "field_meta", None))
        await self._keep_session(runtime_session, acp_session, native)
        # The folder's own instructions file kept: said first, and the
        # agent's instructions owed to the harness with its first prompt.
        self._preface_due.add(acp_session)
        kept_line = kept_said(self.lent_files, self.harness, self.workspace)
        opening = [_said(kept_line)] if kept_line else []
        return acp_session, opening + ([_said(sentence)] if sentence else [])

    # -- what was written for it is read-only to it ------------------------------

    def decide(
        self, session: SessionState, action: Action, *, key: str | None = None
    ) -> Decision:
        """The policies' decision, after one of the runtime's: the lent files are not the agent's to write.

        A call that names a withheld skill in its arguments (a harness's skill
        tool) is decided as the reading of that skill's folder: the rule that
        withholds it refuses it, and the mediator writes its receipt.
        """
        held = self.harness_permissions
        if (
            held is not None
            and action.path is None
            and self.pinned_workspace is not None
        ):
            from agent_shield.guardrails.harness import SKILL_DIRS, skill_named

            skill = skill_named(action, held.withheld)
            if skill is not None:
                folder = self.harness.skills.dir or SKILL_DIRS[0]
                placed = self.pinned_workspace.place(f"{folder}/{skill}/SKILL.md")
                action = action.model_copy(
                    update={"path": placed.shown, "inside": placed.inside}
                )
        # A call may name several files, and is decided on one: none of them may be a lent one.
        named = dict.fromkeys([action.path, *session.paths_of(key)])
        written = next(
            (
                path
                for path in named
                if path
                and action.action_class in ("write", "delete")
                and self.pinned_workspace is not None
                and self.lent_files.protects(self.pinned_workspace.place(path).resolved)
            ),
            None,
        )
        if written is not None:
            return Decision(
                verdict="deny",
                sentence=(
                    f"{action.title}: leave it to me — {written} was written by "
                    "Datalayer from the agent (its skills and its instructions) "
                    "and is read-only to the agent; a skill of your own goes in a "
                    "folder of its own."
                ),
                scope="team",
                rule="lent files are read-only",
                decided_by="rule",
            )
        return ShieldProxy.decide(self, session, action, key=key)

    # -- MCP lent ----------------------------------------------------------------

    @property
    def lends_over_http(self) -> bool:
        """Whether the harness advertised ``mcpCapabilities.http``: lent as HTTP, else over the stdio shim."""
        capabilities = self.advertised.agent_capabilities if self.advertised else None
        mcp = capabilities.mcp_capabilities if capabilities else None
        return bool(mcp and mcp.http)

    def _bearer_of(self, context: AgentContext) -> str:
        """The credential this run reaches the gateway with.

        The execution's own, when the run was delegated with one (``_meta`` or
        ``metadata`` ``datalayer.credential``): the narrowest authority
        the run holds, so the lent MCP — and every sub-agent the harness
        spawns, which reaches MCP through the servers it was lent — is held
        to that execution's manifest at the gateway.
        Else a deployment's principal, else the run's, else the caller's.
        """
        from agent_runtimes.agents.principal import deployment_of, principal_token
        from agent_runtimes.context.delegation import DELEGATED_CREDENTIAL
        from agent_runtimes.models.models import agentspec_instance_of

        delegated = str(context.metadata.get(DELEGATED_CREDENTIAL) or "")
        if delegated:
            return delegated
        deployment = deployment_of(agentspec_instance_of(self._agent_id))
        if deployment:
            held = principal_token(deployment)
            if held:
                return held
        return str(context.metadata.get("user_token") or "") or self.credential

    @staticmethod
    def _authority_of(context: AgentContext) -> str:
        """
        Which authority a run's lent MCP carries.

        A delegated credential's fingerprint (the Shield's,
        ``agent_shield.acp.credential``), else the runtime's.
        """
        from agent_runtimes.context.delegation import DELEGATED_CREDENTIAL

        delegated = str(context.metadata.get(DELEGATED_CREDENTIAL) or "")
        authority = "delegated:" + fingerprint(delegated) if delegated else "runtime"
        # A turn of an agent team is lent the team tools besides: a session
        # opened outside one is not continued by it, nor the other way round.
        return authority + "+team" if in_team_turn() else authority

    def _team_tools(self) -> Any:
        """
        What signs the team tools for a turn of an agent team, or None.

        The agent's own sign-in (`mcp.auth.agent_key`), as an agent written
        in Python reaches them (`datalayer_gateway.team_toolset`): never a
        person's token nor the run's. None outside a team's turn, on a
        harness that takes no MCP server (``acp.mcp: none``), and on a
        runtime that runs no agent of the platform's.
        """
        if not in_team_turn() or (
            self.harness.acp is not None and self.harness.acp.mcp == "none"
        ):
            return None
        from agent_runtimes.mcp.auth.agent_key import (
            AgentKeyAuth,
            sign_in_of_this_runtime,
        )

        sign_in = sign_in_of_this_runtime()
        return AgentKeyAuth(sign_in) if sign_in is not None else None

    def _lent_servers(self, bearer: str, conversation: str = "") -> list[Any]:
        """The lent toolsets as ``session/new.mcpServers``, none of which holds the bearer.

        Each is an address on the pod's loopback (`mcp.lent_stdio`): as an HTTP
        server, or through the stdio shim. The bearer stays in this process,
        which on a deployment's runtime its own user cannot read: a harness's
        commands run as that user, and read whatever the harness holds.

        In a turn of an agent team the gateway's team tools are lent besides
        (`TEAMS_SERVER_ID`, ``…/mcp?only=teams``), whatever the agent
        connects: signed for each request with the agent's own key, which
        stays in this process as a bearer does, and said with the
        ``conversation`` the turn belongs to.
        """
        team = self._team_tools()
        if not self.lent and team is None:
            return []
        names = ", ".join(item.name for item in self.lent)
        if self.lent and not bearer:
            raise HarnessRefused(
                f"{self.harness.name} is lent {names}, and this run carries no credential "
                "to reach the gateway with: nothing is lent without one."
            )
        from agent_runtimes.agents.principal import _keep_from_this_user, deployment_of
        from agent_runtimes.models.models import agentspec_instance_of

        if deployment_of(agentspec_instance_of(self._agent_id)):
            _keep_from_this_user()
        held: list[tuple[str, str]] = [
            (item.name, hold(item.name, item.url, bearer)) for item in self.lent
        ]
        if team is not None:
            from agent_runtimes.mcp.held_calls import SESSION_HEADER

            held.append(
                (
                    TEAMS_SERVER_ID,
                    hold(
                        TEAMS_SERVER_ID,
                        f"{gateway_url()}?only=teams",
                        "",
                        auth=team,
                        headers=(
                            {SESSION_HEADER: conversation} if conversation else None
                        ),
                    ),
                )
            )
        servers: list[Any] = []
        for name, handle in held:
            self._handles.append(handle)
            if self.lends_over_http:
                # The trace the session opens on, to the gateway: a harness that
                # honours `_meta.traceparent` sends its own per turn; one that
                # does not sends this.
                servers.append(
                    HttpMcpServer(
                        type="http",
                        name=name,
                        url=lent_url(handle),
                        headers=[
                            HttpHeader(name=name, value=value)
                            for name, value in trace_headers().items()
                        ],
                    )
                )
            else:
                servers.append(
                    McpServerStdio(
                        name=name,
                        command=sys.executable,
                        args=[
                            "-m",
                            "agent_runtimes.mcp.lent_stdio",
                            "--lent",
                            lent_url(handle),
                        ],
                        env=[],
                    )
                )
        return servers

    def _release_lent(self) -> None:
        """Forget what was lent: its addresses answer nothing from now on."""
        for handle in self._handles:
            release(handle)
        self._handles.clear()

    @property
    def loads_sessions(self) -> bool:
        """Whether the harness advertised ``loadSession`` — and its spec's
        capabilities table says its session comes back (``resume`` not
        ``none``): a harness declared ``none`` starts over, said, whatever
        it advertises.
        """
        if self.harness.capabilities.resume == "none":
            return False
        capabilities = self.advertised.agent_capabilities if self.advertised else None
        return bool(capabilities and capabilities.load_session)

    async def _channel_drain(self, session_id: str) -> None:
        """Wait until every update received for the session was handled."""
        if self._channel is not None:
            await self._channel.drain(session_id)

    def row_key(self, runtime_session: str) -> str:
        """The harness row's key: per (session, agent) — ``<agentspec>:<uid>``."""
        return f"{self.spec_id}:{runtime_session}"

    async def harness_row(self, runtime_session: str) -> dict[str, Any] | None:
        """The harness's row for the runtime's session, as kept."""
        if self.state_store is None:
            return None
        return await self.state_store.get(
            HARNESS_SESSION_KIND, self.row_key(runtime_session)
        )

    async def _kept_session(self, runtime_session: str) -> str | None:
        """The harness's session kept for the runtime's, from the protocol state store."""
        record = await self.harness_row(runtime_session)
        return str(record.get("acp_session_id") or "") or None if record else None

    async def _keep_session(
        self,
        runtime_session: str,
        acp_session: str,
        native_session_id: str | None = None,
    ) -> None:
        """Keep the harness's session for the runtime's in the protocol state
        store: one row per (session, agent), never deleted on a swap;
        the vendor's own session id beside the ACP one when the adapter
        exposes it, said absent when it does not.
        """
        if self.state_store is None:
            return
        acp = self.harness.acp
        await self.state_store.put(
            HARNESS_SESSION_KIND,
            self.row_key(runtime_session),
            {
                "acp_session_id": acp_session,
                "harness": self.harness.id,
                "agent": self.spec_id,
                "workspace": str(self.workspace),
                "native_session": str(acp.native_session) if acp else "none",
                "native_session_id": native_session_id or None,
                "resume": self.harness.capabilities.resume,
            },
        )

    async def _cancel_turn(
        self, acp_session: str, turn: asyncio.Task[Any] | None
    ) -> None:
        """Cancel the turn: pending approvals answer ``cancelled``, the agent is told, the task ends."""
        cancelled = self._cancelled.get(acp_session)
        if cancelled is not None:
            cancelled.set()
        with contextlib.suppress(Exception):
            await self.cancel(acp_session)
        if turn is not None and not turn.done():
            with contextlib.suppress(Exception, asyncio.CancelledError):
                await asyncio.wait_for(turn, timeout=5.0)
        if turn is not None and not turn.done():
            turn.cancel()

    @staticmethod
    def _recorded_session(context: AgentContext) -> str:
        """The session a turn is recorded under: the run's session (the
        session API's, a ULID), else the context's when it is a session —
        a ULID, or one this runtime recorded — and ``""`` for a run of no
        session: a thread id a page or an ACP client made up (a UUID) is
        never a session, and ai-agents refuses a record keyed by one.
        """
        from agent_runtimes.agents.record import current_session, recorder_of
        from agent_runtimes.utils.ulid import is_ulid

        session = current_session()
        if session:
            return session
        said = str(context.session_id or "")
        return said if is_ulid(said) or recorder_of(said) is not None else ""

    async def _record_end(
        self, runtime_session: str, asked: str, answered: str, status: str
    ) -> None:
        """Keep the turn and the run's end in the record, and send it; never fails the run."""
        recorder = self.recorder
        from agent_runtimes.agents.record import _SESSION
        from agent_runtimes.guardrails.credentials import cut

        shown = cut(answered, 300)
        token = _SESSION.set(runtime_session)
        try:
            # A refused turn is a turn too: a session whose only turn was
            # refused has it to count, list and resume from.
            if status in ("answered", "stopped"):
                recorder.turned(
                    asked, answered if status == "answered" else f"Stopped: {answered}"
                )
            recorder.ended(
                status,
                shown if status == "answered" else f"Stopped: {shown}",
                {"length": len(answered), "harness": self.harness.id},
            )
            await recorder.flush(runtime_session)
        except Exception as error:  # noqa: BLE001 - a record is never worth a run
            logger.warning("The record of the harness's turn was not kept: %s", error)
        finally:
            _SESSION.reset(token)

    # -- what the inner client hands up ---------------------------------------------------

    def _take(self, session_id: str, event: Event) -> None:
        """An update the inner client let through (decided, classed), queued for the stream."""
        queue = self._queues.get(session_id)
        if queue is None:
            logger.debug(
                "update for session %s with no stream open: %s", session_id, event.event
            )
            return
        queue.put_nowait(event)

    async def fail_turn(self, session: SessionState, sentence: str) -> None:
        """End the turn with the sentence, kept for the ``done`` event."""
        self._failures[session.session_id] = sentence
        await ShieldProxy.fail_turn(self, session, sentence)

    def _terminal_output_of(
        self, session_id: str, output: Any, terminal_ids: Sequence[str]
    ) -> dict[str, Any] | None:
        """A terminal's output and exit: the harness's raw output when it reported them, else the Shield's own terminal's, kept after release."""
        if isinstance(output, dict) and ("output" in output or "exit" in output):
            return dict(output)
        session = self.sessions.get(session_id)
        terminals = getattr(session, "terminals", None) if session else None
        if terminals is None:
            return None
        for terminal_id in terminal_ids:
            try:
                run = terminals.get(terminal_id)
            except KeyError:
                continue
            return {
                "output": run.output.decode("utf-8", "replace"),
                "exit": run.exit_code,
                "released": True,
                "command": run.shown(),
            }
        return None

    def _events_of(self, event: Event, session_id: str) -> list[StreamEvent]:
        """Map one neutral event onto the runtime's ``StreamEvent``(s) (the event table)."""
        if isinstance(event, TextDelta):
            return [StreamEvent(type="text", data=event.text)]
        if isinstance(event, ThoughtDelta):
            return [StreamEvent(type="thought", data=event.text)]
        if isinstance(event, UserText):
            # A replay of what the person said (`session/load`): compared in
            # `_session_for`, never shown as the harness's words.
            return []
        if isinstance(event, ToolCallSaid):
            self._titles[event.tool_call_id] = event.title
            self._kinds[event.tool_call_id] = event.kind
            if isinstance(event.input, dict) and event.input.get("command"):
                self._commands[event.tool_call_id] = str(event.input["command"])
            if event.displays:
                self._shown[event.tool_call_id] = [
                    item.model_dump() for item in event.displays
                ]
            decision = (
                self.sessions[session_id].decisions.get(event.tool_call_id)
                if session_id in self.sessions
                else None
            )
            return [
                StreamEvent(
                    type="tool_call",
                    data={
                        "id": event.tool_call_id,
                        "name": event.title,
                        "arguments": event.input
                        if isinstance(event.input, dict)
                        else {"input": event.input},
                        "kind": event.kind,
                        "status": event.status,
                        "awaiting": "approval" if event.awaiting else None,
                        "locations": [item.model_dump() for item in event.locations],
                        "display": [item.model_dump() for item in event.displays],
                        **({"decision": decision.sentence} if decision else {}),
                    },
                )
            ]
        if isinstance(event, ToolCallUpdated):
            title = event.title or self._titles.get(
                event.tool_call_id, event.tool_call_id
            )
            displays = [item.model_dump() for item in event.displays]
            kind = event.kind or self._kinds.get(event.tool_call_id, "other")
            if displays:
                self._shown[event.tool_call_id] = displays
            own_command = self._commands.get(event.tool_call_id, "")
            terminal_ids = [
                str(item.get("terminal_id") or "")
                for item in displays
                if item.get("display") == "terminal"
            ]
            if own_command:
                for terminal_id in terminal_ids:
                    self._terminal_commands[terminal_id] = own_command
            if event.status in ("completed", "failed"):
                # The page's display of the result: the diff,
                # or the terminal with its output kept after release.
                shown = self._shown.pop(event.tool_call_id, displays)
                terminals = [
                    str(item.get("terminal_id") or "")
                    for item in shown
                    if item.get("display") == "terminal"
                ]
                meta = display_meta_of(
                    shown,
                    tool_call_id=event.tool_call_id,
                    command=own_command
                    or next(
                        (
                            self._terminal_commands[t]
                            for t in terminals
                            if t in self._terminal_commands
                        ),
                        "",
                    ),
                    output=self._terminal_output_of(
                        session_id, event.output, terminals
                    ),
                )
                if meta is not None:
                    self.audit.write(
                        "display",
                        session=session_id,
                        tool_call_id=event.tool_call_id,
                        title=title,
                        display=meta["reactor.ui/display"],
                    )
                return [
                    StreamEvent(
                        type="tool_result",
                        data={
                            "id": event.tool_call_id,
                            "name": title,
                            "result": event.output,
                            "kind": kind,
                            "status": event.status,
                            "display": displays,
                            **({"_meta": meta} if meta is not None else {}),
                            **(
                                {"error": self._failures.get(session_id) or "failed"}
                                if event.status == "failed"
                                else {}
                            ),
                        },
                    )
                ]
            # A terminal still running: its output so far rides
            # the row as the page's display, so the terminal card fills while
            # the command runs — the Shield pushes it whole at each change.
            running = (
                display_meta_of(
                    displays,
                    tool_call_id=event.tool_call_id,
                    command=own_command
                    or next(
                        (
                            self._terminal_commands[t]
                            for t in terminal_ids
                            if t in self._terminal_commands
                        ),
                        "",
                    ),
                    output={
                        "output": event.output.get("output") or "",
                        "exit": None,
                        "released": False,
                    },
                )
                if terminal_ids
                and isinstance(event.output, dict)
                and "output" in event.output
                else None
            )
            return [
                StreamEvent(
                    type="tool_call",
                    data={
                        "id": event.tool_call_id,
                        "name": title,
                        "arguments": event.input
                        if isinstance(event.input, dict)
                        else {},
                        "kind": kind,
                        "status": event.status or "in_progress",
                        "awaiting": None,
                        "display": displays,
                        **({"_meta": running} if running is not None else {}),
                    },
                )
            ]
        if isinstance(event, PlanUpdated):
            return [
                StreamEvent(
                    type="plan",
                    data={"steps": [step.model_dump() for step in event.steps]},
                )
            ]
        if isinstance(event, CommandsUpdated):
            return [
                StreamEvent(
                    type="commands", data=[item.model_dump() for item in event.commands]
                )
            ]
        if isinstance(event, ModeChanged):
            return [StreamEvent(type="mode", data={"mode_id": event.mode_id})]
        if isinstance(event, SessionInfo):
            return [StreamEvent(type="session_info", data=dict(event.info))]
        # The package's own events (permission, question, shield_action, turn_ended)
        # are never handed up by `normalize`: nothing is guessed into a row.
        raise RuntimeError(f"no StreamEvent for the harness event {event.event!r}")

    # -- permissions -------------------------------------------------------------

    async def ask_person(
        self,
        session: SessionState,
        action: Action,
        *args: Any,
        **kwargs: Any,
    ) -> RequestPermissionResponse:
        """Ask the person as the proxy does, the action decided at hand: what
        the approval notes of it (`_person_answers`).
        """
        token = _ASKED_ABOUT.set(action)
        try:
            return await super().ask_person(session, action, *args, **kwargs)
        finally:
            _ASKED_ABOUT.reset(token)

    async def _person_answers(
        self,
        session_id: str,
        tool_call: ToolCallUpdate,
        options: Sequence[PermissionOption],
    ) -> RequestPermissionResponse:
        """A request the policy said *ask me first* about: raised through the runtime's approvals."""
        session = self.sessions.get(session_id)
        decision = session.decisions.get(tool_call.tool_call_id) if session else None
        sentence = decision.sentence if decision else _content_text(tool_call)
        action = _ASKED_ABOUT.get()
        given = tool_call.raw_input if isinstance(tool_call.raw_input, dict) else {}
        title = tool_call.title or tool_call.tool_call_id
        self._take(
            session_id,
            ToolCallSaid(
                session_id=session_id,
                tool_call_id=tool_call.tool_call_id,
                title=title,
                kind=tool_call.kind or "other",
                status="pending",
                input={**own_names(given, ("sentence",)), "sentence": sentence},
                awaiting=True,
            ),
        )
        approvals = self._approvals_of.get(session_id, self.approvals)
        if approvals is None:
            await self.tell(
                session_id, f"{sentence}; nobody is here to ask, so it is not done."
            )
            return _refusing(options)
        cancelled = self._cancelled.get(session_id) or asyncio.Event()
        waiting = asyncio.ensure_future(
            approvals.request_and_wait(
                title,
                {
                    **filed(
                        given,
                        classes=()
                        if action is None or action.action_class is None
                        else (action.action_class, *action.also),
                        limit=None,
                        taken=("kind", "sentence", "options"),
                    ),
                    "kind": tool_call.kind,
                    "sentence": sentence,
                    # The agent's own options, for a transport that offers
                    # them as they are (A2A's approvalRequest, the ACP relay).
                    "options": [
                        {"option_id": o.option_id, "name": o.name, "kind": o.kind}
                        for o in options
                    ],
                },
                tool_call_id=f"{session_id}:{tool_call.tool_call_id}",
            )
        )
        stopped = asyncio.ensure_future(cancelled.wait())
        try:
            await asyncio.wait({waiting, stopped}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            stopped.cancel()
        if not waiting.done():
            waiting.cancel()
            with contextlib.suppress(BaseException):
                await waiting
            return RequestPermissionResponse(outcome=DeniedOutcome(outcome="cancelled"))
        try:
            result = waiting.result()
        except ToolApprovalRejectedError as refused:
            await self.tell(
                session_id,
                f"{title}: declined"
                + (f" — {refused.note}" if getattr(refused, "note", None) else ""),
            )
            return _refusing(options)
        except ToolApprovalTimeoutError:
            await self.tell(
                session_id, f"{title}: not answered in time, so it is not done."
            )
            return _refusing(options)
        # A transport that offered the agent's options as they are answers
        # with the one chosen.
        chosen = str(result.get("option_id") or "")
        if chosen:
            for option in options:
                if option.option_id == chosen:
                    return RequestPermissionResponse(
                        outcome=AllowedOutcome(outcome="selected", option_id=chosen)
                    )
        note = await self._note_of(result.get("uid"))
        # The page's approval has approve and reject; a person who writes
        # "always" in the note chooses the agent's allow_always, which the
        # proxy turns into a session rule.
        wanted = (
            ("allow_always", "allow_once")
            if "always" in note.lower()
            else ("allow_once", "allow_always")
        )
        option = _select(options, *wanted)
        if option is None:
            return _refusing(options)
        return RequestPermissionResponse(
            outcome=AllowedOutcome(outcome="selected", option_id=option.option_id)
        )

    @staticmethod
    async def _note_of(approval_id: Any) -> str:
        """The note the person wrote on the approval, or an empty string."""
        if not approval_id:
            return ""
        from agent_runtimes.routes.tool_approvals import _get_approval

        try:
            record = await _get_approval(str(approval_id))
        except Exception:  # noqa: BLE001 - a note is an extra, the answer stands
            return ""
        return str(record.note or "")

    async def _question(self, params: dict[str, Any]) -> dict[str, Any]:
        """``elicitation/create``: shown as a question; answering one from the page is not built."""
        session_id = str(params.get("sessionId") or "")
        message = str(params.get("message") or "")
        self._take(
            session_id,
            TextDelta(
                session_id=session_id,
                text=f"{SHIELD_PREFIX}{self.harness.name} asks: {message}",
            ),
        )
        await self.tell(
            session_id,
            "answering a harness's question is not built (elicitation): it was declined.",
        )
        return {"action": "decline"}


def permitted_policies(
    held: Any, policies: Sequence[Policy]
) -> tuple[list[Policy], list[Policy]]:
    """The documents made of the skills and guards rules (`HarnessPermissions`), and them before ``policies``.

    Each is read alone, and says nothing of what it does not rule on.
    """
    made = held.documents()
    return made, [*made, *policies]


def _message_of(exc: RequestError) -> str:
    """The message of a JSON-RPC error, without its code."""
    return str(exc.args[1]) if len(exc.args) > 1 else str(exc)


def _origin_of(policy: Policy) -> str:
    """Where a policy came from, for the audit."""
    if policy.scope == "team":
        return "the agent's Rules"
    return (
        "the platform's default"
        if isinstance(policy, PlatformDefault)
        else "the agent's own policy"
    )


def _role_of(message: Any) -> str:
    """The role of a message of the conversation, whatever its shape."""
    if isinstance(message, Mapping):
        return str(message.get("role") or "")
    return str(getattr(message, "role", "") or "")


#: How much of a conversation a harness is given back as text, in characters:
#: the latest messages that fit, the earlier ones said left out.
GIVEN_BACK_LIMIT = 60_000


@dataclass(frozen=True)
class GivenBack:
    """A conversation as the text a new session of a harness is given in the
    place of its own, lost: what the person and the agent said, in order.
    """

    text: str = ""
    """What the harness is told before its first prompt; ``""`` when nothing was said."""
    messages: int = 0
    """How many messages it holds."""
    left_out: int = 0
    """How many earlier ones did not fit (`GIVEN_BACK_LIMIT`)."""

    @classmethod
    def of(cls, history: Sequence[Any]) -> "GivenBack":
        """The conversation ``history`` holds, its words only."""
        lines: list[str] = []
        for message in history:
            role = _role_of(message)
            if role not in ("user", "assistant"):
                continue
            content = (
                message.get("content")
                if isinstance(message, Mapping)
                else getattr(message, "content", "")
            )
            if isinstance(content, list):
                content = " ".join(
                    str(part.get("text") or "")
                    for part in content
                    if isinstance(part, Mapping)
                )
            words = str(content or "").strip()
            if words:
                lines.append(
                    f"{'The person' if role == 'user' else 'The agent'}: {words}"
                )
        kept: list[str] = []
        size = 0
        for line in reversed(lines):
            if kept and size + len(line) > GIVEN_BACK_LIMIT:
                break
            kept.insert(0, redact(line)[-GIVEN_BACK_LIMIT:])
            size += len(line)
        if not kept:
            return cls()
        left_out = len(lines) - len(kept)
        head = (
            "This conversation went on before this session of yours began; "
            "you hold none of it but what follows, given back to you as text"
            + (
                f" (its {left_out} earliest message(s) left out for length)"
                if left_out
                else ""
            )
            + ":"
        )
        return cls(
            text=head + "\n" + "\n".join(kept) + "\n\nThe person goes on:",
            messages=len(kept),
            left_out=left_out,
        )


def _starts_again(given: GivenBack, *, new: bool = False) -> str:
    """How a new session of a harness begins, in a sentence: given the
    conversation so far as text, or starting over with nothing to give.
    ``new``: it had no session of its own to bring back.
    """
    if not given.text:
        return "it starts over."
    left = (
        f" (the {given.left_out} earliest left out for length)"
        if given.left_out
        else ""
    )
    return (
        f"it {'was' if new else 'starts a new one,'} given back the {given.messages} "
        f"earlier message(s) of this conversation as text{left}."
    )


def _said(sentence: str) -> StreamEvent:
    """A sentence said as the Shield's text."""
    return StreamEvent(type="text", data=f"{SHIELD_PREFIX}{sentence}")


def _content_text(tool_call: ToolCallUpdate) -> str:
    """The text a tool call's content carries, else its title."""
    for item in tool_call.content or []:
        content = getattr(item, "content", None)
        text = getattr(content, "text", None)
        if isinstance(text, str):
            return text
    return tool_call.title or tool_call.tool_call_id


def _select(
    options: Sequence[PermissionOption], *kinds: str
) -> PermissionOption | None:
    """The first option of one of ``kinds``, in that order of preference."""
    for kind in kinds:
        for option in options:
            if option.kind == kind:
                return option
    return None


def _refusing(options: Sequence[PermissionOption]) -> RequestPermissionResponse:
    """The answer that refuses: ``reject_once``, else ``reject_always``, else ``cancelled``."""
    option = _select(options, "reject_once", "reject_always")
    if option is None:
        return RequestPermissionResponse(outcome=DeniedOutcome(outcome="cancelled"))
    return RequestPermissionResponse(
        outcome=AllowedOutcome(outcome="selected", option_id=option.option_id)
    )


# -- building one from the catalogue --------------------------------------------------------


def harness_agent(
    agent_id: str,
    harness_id: str,
    *,
    app: Any = None,
    recorder: Any = None,
    approvals: ToolApprovalManager | None = None,
    credential: str = "",
    name: str = "",
    description: str = "",
    environment: Mapping[str, str] | None = None,
    workspace: Path | None = None,
    state_store: Any = None,
    organization_uid: str = "",
    read_organization: Any = None,
    spec_id: str = "",
    input_checks: Sequence[InputCheckCapability] = (),
) -> ACPAgent:
    """An agent on a harness, resolved through the ``harness`` registry: not yet started.

    The catalogue contributes its harnesses; a third party's package
    contributes its own; an ``org-…`` harness is the organization's own,
    read from IAM for ``organization_uid`` with ``credential``
    (``read_organization`` stands in for IAM in tests) and contributed for
    that organization alone, served only once the policies in force admit its
    reviewed command (``<id>@<digest>``). A harness of the register's listed
    tier is refused *listed, not drilled yet*. The contribution's
    adapter makes the agent: :func:`acp_harness_agent` for every ACP harness.

    Parameters
    ----------
    credential : str
        The caller's token, which a run that carries none of its own reaches
        the gateway with.
    input_checks : sequence of InputCheckCapability
        The checks of what a person asks that the agent's spec turns on.

    Raises
    ------
    HarnessRefused
        An unknown harness, one with no launch command, an adapter not
        installed, a declared secret missing, no workspace, a connection
        its spec's ``acp.mcp`` refuses, or input checks its adapter does not
        run — each in a sentence.
    """
    from agentspecs.harnesses import listed_refusal, offered_refusal

    from agent_runtimes.guardrails.organization_harnesses import (
        OrganizationHarnessRefused,
        admit_organization,
        is_organization_harness,
        read_organization_harnesses,
    )
    from agent_runtimes.plugins.host import accepted, session_platform
    from agent_runtimes.plugins.points import HARNESSES

    platform = session_platform()
    contributions = {c.id: c.value for c in accepted(platform, HARNESSES)}
    contribution = None
    if is_organization_harness(harness_id):
        if read_organization is None:
            from datalayer_core.utils.urls import DatalayerURLs

            iam_url = DatalayerURLs.from_environment().iam_url

            def read_organization(uid: str) -> Any:
                return read_organization_harnesses(
                    uid, iam_url=iam_url, token=credential or None
                )

        if not organization_uid:
            raise HarnessRefused(
                f"The harness {harness_id!r} is an organization's own, and this agent "
                "belongs to no organization: it is served only for its organization's agents."
            )
        try:
            admitted = admit_organization(platform, organization_uid, read_organization)
        except OrganizationHarnessRefused as unread:
            raise HarnessRefused(str(unread)) from None
        contribution = admitted.get(harness_id)
        if contribution is None:
            raise HarnessRefused(
                f"Organization {organization_uid} has no harness named {harness_id!r}."
            )
    else:
        contribution = contributions.get(harness_id)
    if contribution is None:
        listed = listed_refusal(harness_id)
        shared = sorted(
            c.spec.id
            for c in contributions.values()
            if not c.organization and c.spec.enabled
        )
        raise HarnessRefused(
            listed
            or f"There is no harness named {harness_id!r}: one of {', '.join(shared)}."
        )
    # A catalogue harness that is described and not offered is refused in its
    # own sentence (`unavailable_because`), never launched: the catalogue
    # offers four today (Claude Code, Codex, OpenCode, Gemini CLI).
    if not contribution.organization and not contribution.spec.enabled:
        raise HarnessRefused(
            offered_refusal(harness_id)
            or f"The harness {harness_id!r} is not offered by the shared catalogue."
        )
    agent = contribution.adapter(
        agent_id,
        contribution.spec,
        app=app,
        recorder=recorder,
        approvals=approvals,
        credential=credential,
        name=name,
        description=description,
        environment=environment,
        workspace=workspace,
        state_store=state_store,
        organization_uid=contribution.organization,
        spec_id=spec_id,
    )
    if input_checks:
        if not isinstance(agent, ACPAgent):
            raise HarnessRefused(
                f"The harness {harness_id!r} does not put what a person asks to "
                "the checks this agent's spec turns on, so it does not run it."
            )
        agent.input_checks = list(input_checks)
    return agent


def acp_harness_agent(
    agent_id: str,
    harness: HarnessSpec,
    *,
    app: Any = None,
    recorder: Any = None,
    approvals: ToolApprovalManager | None = None,
    credential: str = "",
    name: str = "",
    description: str = "",
    environment: Mapping[str, str] | None = None,
    workspace: Path | None = None,
    state_store: Any = None,
    organization_uid: str = "",
    spec_id: str = "",
) -> ACPAgent:
    """An ``ACPAgent`` on a harness spec: the adapter every ACP harness contribution names.

    The policies in force admit it — an organization's own by its
    reviewed command's digest — the agent's skills and instructions are
    written for it, and the sidecar bridge runs it when the
    pod has one.

    Raises
    ------
    HarnessRefused
        As :func:`harness_agent` says.
    """
    from agentspecs.harnesses import admission_id

    from agent_runtimes.adapters import harness_inference
    from agent_runtimes.guardrails.organization_harnesses import admission_refusal

    # Before anything is lent or cloned for it.
    not_offered = harness_inference.refusal(harness, environment)
    if not_offered:
        raise HarnessRefused(not_offered)
    admitted_as = admission_id(harness) if organization_uid else ""
    lent = lent_toolsets(harness, app)
    root = workspace or harness_workspace(environment)
    lent_names = [item.name for item in lent]
    if harness.acp is not None and harness.acp.mcp != "none":
        # The team tools, lent for a turn of an agent team alone: on the
        # agent's own allow-list, so that the Shield does not cut them. An
        # organization's allow-list that does not name them still does.
        lent_names.append(TEAMS_SERVER_ID)
    # The policies in force: IAM's documents for the account —
    # fail closed, in a sentence naming IAM, when none can be read —, the
    # agent's Rules, the platform's default; the harness admitted by them.
    from agent_shield.guardrails.harness import SetAsideRefused
    from agent_shield.saas.permissions import PermissionsUnavailable
    from agent_shield.saas.receipts import ReceiptGatewayUnconfigured

    from agent_runtimes.guardrails.aarm_gateway import managed_gateway, send_receipts
    from agent_runtimes.guardrails.agent_permissions import agent_permissions
    from agent_runtimes.guardrails.harness_permissions import rules_for_harness

    try:
        policies = policies_in_force(app, lent_names, token=credential or None)
        # The skills and guards rules of its organization, teams and person:
        # fail closed on a managed runtime, before anything is lent.
        permissions = agent_permissions()
    except (PolicyUnavailable, PermissionsUnavailable) as unavailable:
        raise HarnessRefused(
            f"The harness {harness.id!r} is refused: {str(unavailable).rstrip('.')}."
        ) from None
    refused = (
        admission_refusal(policies, admitted_as)
        if admitted_as
        else harness_refusal(policies, harness.id)
    )
    if refused is None and admitted_as:
        refused = harness_refusal(policies, admitted_as)
    if refused is not None:
        raise HarnessRefused(refused)
    # Where a managed runtime sends its receipts: said now, not at the first one.
    try:
        managed = managed_gateway() is not None
    except ReceiptGatewayUnconfigured as unconfigured:
        raise HarnessRefused(
            f"The harness {harness.id!r} is refused: {str(unconfigured).rstrip('.')}."
        ) from None
    # The repository the agent is lent, checked out as the workspace,
    # then its skills and instructions, in the harness's format, before it
    # starts.
    lent_repository = lend_repository(root, app)
    if lent_repository:
        logger.info("Harness %s lent %s", harness.id, lent_repository)
    # The rules as documents of the proxy's policy, with the skill folders
    # the workspace holds now: a required guard the Shield cannot hold it
    # to refuses it; a withheld skill is not written for it, and on a managed
    # runtime its folder already there is set aside before the harness starts.
    try:
        held = rules_for_harness(
            app,
            permissions,
            workspace=root,
            skills_dir=harness.skills.dir,
            managed=managed,
        )
    except SetAsideRefused as refusal:
        raise HarnessRefused(
            f"The harness {harness.id!r} is refused: {str(refusal).rstrip('.')}."
        ) from None
    if held.refused:
        raise HarnessRefused(" ".join(held.refused))
    lent_files = write_lent_files(root, harness, app, lent_names, held.withheld)
    made, policies = permitted_policies(held, policies)
    # The sidecar bridge: with the pod's `datalayer-harnesses`
    # container beside this one, the harness runs there, reached over the
    # WebSocket channel at `<url>/acp/<harness>`; the Shield here decides the
    # same. Without it, the adapter is launched in this container.
    sidecar = sidecar_url(environment)
    # On a managed runtime the proxy's receipts are signed by the key IAM
    # keeps for the agent, as the pydantic-ai path's are: the gateway keeps
    # only those. Said now, not at the first session; no local key stands in.
    from agent_runtimes.guardrails.aarm import ReceiptSigningUnavailable

    try:
        agent = ACPAgent(
            agent_id=agent_id,
            harness=harness,
            command=[] if sidecar else launch_command(harness),
            connect_url=f"{sidecar}/acp/{harness.id}" if sidecar else None,
            workspace=root,
            policies=policies,
            policy_maker=lambda managed: agent.with_permissions(
                policies_of(app, lent_names, managed=managed)
            ),
            environment=harness_environment(harness, environment),
            lent=lent,
            credential=credential,
            lent_files=lent_files,
            approvals=approvals,
            recorder=recorder,
            name=name,
            description=description,
            state_store=state_store,
            companies=companies_of(app) if app is not None else (),
            spec_id=spec_id,
            managed_receipts=managed,
            agentspec_uid=str(getattr(recorder, "agentspec_uid", "") or ""),
        )
        if managed:
            agent.signer  # noqa: B018 - IAM's key, read now
    except ReceiptSigningUnavailable as unavailable:
        raise HarnessRefused(
            f"The harness {harness.id!r} is refused: {str(unavailable).rstrip('.')}."
        ) from None
    agent.harness_permissions = held
    agent._permission_documents = made
    agent.permissions_reader = lambda: rules_for_harness(
        app,
        agent_permissions(),
        workspace=root,
        skills_dir=harness.skills.dir,
        managed=managed,
    )
    # Its receipts (the proxy writes them to the runtime's log) sent to the
    # gateway on a managed runtime, with the credential it decides with.
    send_receipts(agent._decision_credential)
    return agent


__all__ = [
    "HARNESS_HOME_VARIABLE",
    "HARNESS_SESSION_KIND",
    "MCP_MODES",
    "REFUSED",
    "RUNTIME_CLIENT_INFO",
    "SIDECAR_VARIABLE",
    "WORKSPACE_VARIABLE",
    "ACPAgent",
    "HarnessRefused",
    "LentFiles",
    "LentToolset",
    "RecordAudit",
    "acp_harness_agent",
    "advertised_problems",
    "harness_agent",
    "harness_environment",
    "harness_home",
    "harness_workspace",
    "launch_command",
    "lent_toolsets",
    "native_session_id_of",
    "own_and_since",
    "sidecar_url",
]
