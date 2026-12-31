# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""``agent sessions invite | setup | attach | wait``: a person's own agent in a session.

A person's own agent (Claude Code, Codex, Copilot in VS Code) joins a
session as an Agent of its sponsor, *Ann's Claude Code*. It joins with a key
made on the machine it runs on, once its sponsor, signed in, approved that
key for that session. No code is carried by hand, and the agent's config
holds the session's address and nothing secret:

- ``agent sessions invite <address>`` (the session's person, or its agent's
  owner) invites a sponsor's agent and prints the config to paste into it;
  ``--setup`` writes that config and approves this machine's key, for the
  caller's own agent on this machine; ``--list`` and ``--revoke`` manage the
  invites, and a revoked one is closed on the runtime at once.
- ``agent sessions setup <address> --client <client>`` sets this machine up
  for a session its person was invited into elsewhere (the session's Share
  on the web or in the desktop app): the config, and the approval of this
  machine's key.
- ``agent sessions attach <address> --client <client>`` is what that agent
  starts: the bridge asks ai-agents for a five-minute token with the
  machine's key, renews it while it runs, and serves the session's tools
  over stdio MCP (`agent_teams.mentions.attach_tools`) while it holds the
  session's socket (`agent_teams.mentions.attach`). Nothing but MCP is
  written on its standard output, and nobody's sign-in is read. A key not
  approved yet asks to join: in a terminal its sponsor approves it there,
  elsewhere the approval code is printed for ``agent attached approve``.
  With ``--drive codex`` it serves no MCP: it runs ``codex exec`` for each
  mention in the sponsor's folder, resuming the session's Codex
  conversation, and posts Codex's answer (`agent_teams.mentions.drive`).
  With ``--drive agent --spec <agentspec>`` it runs a local Datalayer agent
  in this process, built once (`local_agent`): the agentspec's model and
  instructions and no tool at all, one turn per mention; ``--target
  agentcore`` runs that turn through AgentCore's contract (`AgentCoreTurns`).
  Its model is called through Datalayer's inference service on its sponsor's
  own sign-in (`inference_sign_in`), billed in credits to their account: no
  provider key and no cloud credential of the machine is read.
- ``agent sessions wait`` hands the next mention to a hook, from the bridge
  running on this machine: ``--hook`` wakes Claude Code (``asyncRewake``,
  exit 2), ``--context`` adds the mentions held to Codex's next prompt.

An attached agent reads the whole session, posts in it, and triggers
nothing: it never mentions, approves, shares or renames.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

import typer
from agent_teams.mentions.contract import CLIENTS, INVITE_HOURS, INVITE_MAX_HOURS
from rich.console import Console

__all__ = [
    "AgentCoreTurns",
    "LOCAL_CLIENTS",
    "LocalTurns",
    "SignIn",
    "ToolsRefused",
    "inference_sign_in",
    "local_agent",
    "mention_said",
    "register",
    "sockets_dir",
    "tool_less",
]

console = Console(soft_wrap=True)
errors = Console(stderr=True, soft_wrap=True)


def _refused(said: Exception) -> None:
    errors.print(f"✗ {said}", markup=False, highlight=False)
    raise typer.Exit(1)


def _sponsor_uid(token: str, who: str) -> str:
    """The uid of the person whose agent is invited: ``""`` for oneself."""
    said = who.strip().lstrip("@")
    if said.lower() in ("", "me"):
        return ""
    from agent_runtimes.commands.agent_list import _user_uid
    from agent_runtimes.commands.sessions import _iam

    http, iam_url = _iam(token)
    return _user_uid(http, iam_url, said)


#: What a revoked invite's answer says of its agent's connection (`closed`).
CLOSED = {
    True: "Its agent's connection was closed.",
    False: "The runtime holding the session held no connection of its agent.",
    None: (
        "The runtime holding the session could not be told: its agent's "
        "connection closes when its token ends, within 5 minutes."
    ),
}

#: How often a bridge waiting for its sponsor's approval asks again (seconds).
APPROVAL_POLL_S = 3.0


#: The longest path a local socket may have, in bytes: the shortest limit of
#: the systems the bridge runs on (macOS: 104, with its ending zero).
SOCKET_PATH_MAX = 103


def sockets_dir() -> Path:
    """
    The folder the bridges of this machine serve ``agent sessions wait`` in.

    A local socket's path is short by the system's rule, and a home folder
    can be long: the sockets live in the user's runtime folder
    (``$XDG_RUNTIME_DIR/datalayer/attached``) when the system gives one,
    else in a folder of the user's own under the temporary folder
    (``<tmp>/datalayer-<uid>/attached``). Either is made for the user alone
    (mode 0700) and checked: a folder that is a link, somebody else's or
    open to others is refused, never used.

    Returns
    -------
    Path
        The folder, made.

    Raises
    ------
    ValueError
        The folder is not this user's own, or a socket in it would still
        have a path too long: in a sentence.
    """
    import os
    import stat
    import tempfile

    given = (os.environ.get("XDG_RUNTIME_DIR") or "").strip()
    me = os.getuid() if hasattr(os, "getuid") else None
    if given and Path(given).is_dir():
        own = Path(given) / "datalayer"
    else:
        own = Path(tempfile.gettempdir()) / f"datalayer-{'user' if me is None else me}"
    where = own / "attached"
    for folder in (own, where):
        try:
            os.mkdir(folder, 0o700)
        except FileExistsError:
            pass
        held = os.lstat(folder)
        if (
            not stat.S_ISDIR(held.st_mode)
            or (me is not None and held.st_uid != me)
            or (me is not None and held.st_mode & 0o077)
        ):
            raise ValueError(
                f"{folder} is not a folder of your own, closed to others (mode "
                "0700): the bridge serves no socket in it. Remove it, or set "
                "XDG_RUNTIME_DIR to a folder of your own."
            )
    # A session's ULID and ``.sock``.
    longest = len(os.fsencode(str(where))) + 1 + 26 + 5
    if longest > SOCKET_PATH_MAX:
        raise ValueError(
            f"{where} is too long for a local socket ({longest} bytes, "
            f"{SOCKET_PATH_MAX} at most): set XDG_RUNTIME_DIR to a short folder "
            "of your own."
        )
    return where


def on_terminal() -> bool:
    """Whether a person can be asked here: standard input and error are a terminal."""
    return sys.stdin.isatty() and sys.stderr.isatty()


def _client_name(client: str) -> str:
    return {
        "claude-code": "Claude Code",
        "codex": "Codex",
        "copilot": "Copilot",
        "datalayer": "A local Datalayer agent",
        "agentcore": "A local AgentCore agent",
    }.get(client, "The agent")


# --- a local Datalayer agent, driven -----------------------------------------------

#: The client a driven local agent attaches as, by its ``--target``.
LOCAL_CLIENTS = {"": "datalayer", "agentcore": "agentcore"}

#: What an invited agent reads of a session, by the session's mode: said when it is invited.
INVITED_READS = {
    "team": (
        "The session is in team mode: the agent reads the messages addressed to it "
        "and its own, and posts in it."
    ),
    "session": (
        "The session is in session mode: the agent reads the whole session, sends it "
        "to its person's model provider, and posts in it."
    ),
}

#: The messages of its conversation a driven local agent keeps: the last turns.
LOCAL_HISTORY = 40

#: How long the local AgentCore contract has to say it is healthy, in seconds.
PING_TIMEOUT_S = 10.0


#: How long the sign-in's account and the inference service's models may each
#: take to be read when a driven local agent starts, in seconds.
START_TIMEOUT_S = 10.0

#: Said to a sponsor whose machine holds no sign-in.
SIGN_IN_FIRST = (
    "--drive agent calls its model through Datalayer's inference service as you, "
    "billed in credits to your account: sign in with `datalayer sign in`, then "
    "start this again."
)


@dataclass(frozen=True)
class SignIn:
    """
    The sponsor's Datalayer sign-in, as a driven local agent's model calls use it.

    It goes to Datalayer's inference service with each model call and
    nowhere else: not to the session's runtime (the bridge joins with the
    machine's key), not to the model, and it is in no sentence printed.

    Attributes
    ----------
    account : str
        The account the turns are billed to, as it is said: ``@handle``.
    uid : str
        That account's uid.
    url : str
        The inference service's v1 root.
    """

    account: str
    uid: str
    url: str
    _token: str = field(repr=False, default="")

    async def key(self) -> str:
        """
        The sign-in, read as each model call is made.

        Returns
        -------
        str
            The token.

        Raises
        ------
        agent_runtimes.models.offered.InferenceTokenMissing
            When it ended since the agent attached: the call is not made.
        """
        import time

        from agent_runtimes.models.offered import InferenceTokenMissing, _expiry_of

        ends = _expiry_of(self._token)
        if not self._token or (ends is not None and ends <= time.time()):
            raise InferenceTokenMissing(
                "Your Datalayer sign-in ended: sign in with `datalayer sign in`, "
                "then attach again."
            )
        return self._token


def inference_sign_in(model: str) -> SignIn:
    """
    Read the sponsor's sign-in and check it can pay for ``model``'s calls, once.

    Two requests, made together and each bounded by `START_TIMEOUT_S`:
    Datalayer says whose sign-in it is (the account billed), and the
    inference service says the models it serves. No provider key, cloud
    credential or setting of the machine decides anything here.

    Parameters
    ----------
    model : str
        The model the agent runs, by the catalogue's id.

    Returns
    -------
    SignIn
        The sign-in, its account and the inference service's address.

    Raises
    ------
    ValueError
        Not signed in, a sign-in Datalayer refuses, an inference service
        that does not answer or does not serve the model: in a sentence.
    """
    from concurrent.futures import ThreadPoolExecutor

    from agent_runtimes.agent.launch import NotSignedIn, make_client
    from agent_runtimes.models.local import is_local_model
    from agent_runtimes.models.models import (
        _normalize_ai_inference_base_url,
        called_directly,
    )

    if is_local_model(model) or called_directly(model):
        raise ValueError(
            f"--drive agent calls its model through Datalayer's inference service, "
            f"which does not serve {model}: choose an agentspec whose model it serves."
        )
    try:
        client, token = make_client()
    except NotSignedIn:
        raise ValueError(SIGN_IN_FIRST) from None
    from agent_runtimes.guardrails.credentials import hold

    # Withheld from whatever the model reads and from every sentence said.
    hold(token)
    url = _normalize_ai_inference_base_url(
        str(getattr(client.urls, "ai_inference_url", "") or "")
    )

    def account() -> Any:
        return client.get_profile()

    def served() -> list[str]:
        import httpx

        from agent_runtimes.models.offered import read_served

        answered = httpx.get(
            f"{url}/models",
            headers={"Authorization": f"Bearer {token}"},
            timeout=START_TIMEOUT_S,
        )
        answered.raise_for_status()
        said = answered.json()
        if not isinstance(said, dict):
            raise ValueError("its answer is not an object")
        return read_served(said)

    with ThreadPoolExecutor(max_workers=2) as pool:
        whose, models = pool.submit(account), pool.submit(served)
        try:
            profile = whose.result(START_TIMEOUT_S + 5.0)
        except Exception:  # noqa: BLE001 - said in a sentence, with no token in it
            raise ValueError(
                "Datalayer did not say whose sign-in this machine holds: sign in "
                "with `datalayer sign in`, then start this again."
            ) from None
        try:
            listed = models.result(START_TIMEOUT_S + 5.0)
        except Exception as refused:  # noqa: BLE001 - said in a sentence
            raise ValueError(
                f"Datalayer's inference service at {url} did not list its models "
                f"({type(refused).__name__}): the local agent was not started."
            ) from None
    from agent_runtimes.models.offered import catalogue_id

    if (catalogue_id(model) or model) not in listed:
        raise ValueError(
            f"Datalayer's inference service does not serve {model}: choose an "
            "agentspec whose model it serves."
        )
    handle = str(
        getattr(profile, "handle_s", "") or getattr(profile, "handle", "") or ""
    )
    uid = str(getattr(profile, "uid", "") or "")
    if not uid:
        raise ValueError(
            "Datalayer did not say whose sign-in this machine holds: sign in "
            "with `datalayer sign in`, then start this again."
        )
    return SignIn(
        account=f"@{handle}" if handle else uid, uid=uid, url=url, _token=token
    )


def sponsor_model(model: str) -> tuple[Any, SignIn]:
    """
    A driven local agent's model: through Datalayer's inference service, on
    its sponsor's sign-in, and nowhere else.

    Parameters
    ----------
    model : str
        The model, by the catalogue's id.

    Returns
    -------
    tuple
        The model (`agent_runtimes.models.models.ai_inference_model`, its
        client built once) and the sign-in its calls are billed to.

    Raises
    ------
    ValueError
        As `inference_sign_in` refuses.
    """
    from agent_runtimes.models.models import ai_inference_model

    signed = inference_sign_in(model)
    return ai_inference_model(model, base_url=signed.url, api_key=signed.key), signed


class ToolsRefused(RuntimeError):
    """A driven local agent's model was offered a tool: the call is not made."""


def tool_less(model: Any) -> Any:
    """
    A model that is never offered a tool: a request that names one is
    refused before the provider is called.

    A driven local agent answers mentions other people wrote, on its
    sponsor's machine: it is built with no tool, and this holds it at the
    last step, whatever the layers above the model would add to a run.

    Parameters
    ----------
    model : pydantic_ai.models.Model or str
        The model, or its name.

    Returns
    -------
    pydantic_ai.models.Model
        The same model, refusing (`ToolsRefused`) a request with a function
        tool, a provider's native tool or an output tool.
    """
    from contextlib import asynccontextmanager

    from pydantic_ai.models.wrapper import WrapperModel

    def checked(parameters: Any) -> None:
        offered = [
            *parameters.function_tools,
            *parameters.native_tools,
            *parameters.output_tools,
        ]
        if offered:
            raise ToolsRefused(
                "A local agent attached to a session answers in text: its model was "
                f"offered {len(offered)} tool(s), and was not called."
            )

    class ToolLess(WrapperModel):
        async def request(
            self, messages: Any, model_settings: Any, model_request_parameters: Any
        ) -> Any:
            checked(model_request_parameters)
            return await super().request(
                messages, model_settings, model_request_parameters
            )

        @asynccontextmanager
        async def request_stream(
            self,
            messages: Any,
            model_settings: Any,
            model_request_parameters: Any,
            run_context: Any = None,
        ) -> Any:
            checked(model_request_parameters)
            async with super().request_stream(
                messages, model_settings, model_request_parameters, run_context
            ) as stream:
                yield stream

    return ToolLess(model)


class LocalTurns:
    """
    A local Datalayer agent answering mentions, one turn each
    (`agent_teams.mentions.drive.Local`).

    Parameters
    ----------
    agent : pydantic_ai.Agent
        The agent, built once (`local_agent`).

    Attributes
    ----------
    thread : str
        Its conversation, named at its first answer: held here, for this
        object's life, its last `LOCAL_HISTORY` messages.
    """

    def __init__(self, agent: Any) -> None:
        self.agent = agent
        self.thread = ""
        self.billed: Optional[SignIn] = None
        self._messages: list[Any] = []

    async def turn(self, prompt: str) -> str:
        """
        One turn of the agent in its conversation.

        Parameters
        ----------
        prompt : str
            The mention, as the driver says it.

        Returns
        -------
        str
            The agent's text.
        """
        from pydantic_ai.messages import ModelRequest

        from agent_runtimes.utils.ulid import new_ulid

        result = await self.agent.run(prompt, message_history=self._messages or None)
        kept = list(result.all_messages())[-LOCAL_HISTORY:]
        while kept and not isinstance(kept[0], ModelRequest):
            kept.pop(0)
        self._messages = kept
        self.thread = self.thread or new_ulid()
        return str(result.output or "")


class AgentCoreTurns:
    """
    The same agent behind AgentCore Runtime's contract, in this process
    (`agent_teams.mentions.drive.Local`).

    Each mention is one ``POST /invocations`` (``{"prompt": ...}``, answered
    as JSON) of `agent_runtimes.agentcore.contract`'s own routes, the ones
    ``agent run local: --target agentcore`` serves, in one AgentCore session
    for this object's life (the contract keeps its conversation). The routes
    are called in memory (ASGI): no port is opened on the sponsor's machine,
    where the served target listens on every interface for whoever reaches it.

    Parameters
    ----------
    agent : pydantic_ai.Agent
        The agent, built once (`local_agent`).
    """

    def __init__(self, agent: Any) -> None:
        import httpx
        from fastapi import FastAPI

        from agent_runtimes.adapters.pydantic_ai_adapter import PydanticAIAdapter
        from agent_runtimes.agentcore import contract
        from agent_runtimes.agentcore.session_ids import session_uid_to_agentcore
        from agent_runtimes.agentcore.settings import AGENT_ID
        from agent_runtimes.routes.agui import register_agui_agent
        from agent_runtimes.transports import AGUITransport
        from agent_runtimes.utils.ulid import new_ulid

        register_agui_agent(
            AGENT_ID,
            AGUITransport(
                PydanticAIAdapter(agent, agent_id=AGENT_ID), agent_id=AGENT_ID
            ),
        )
        app = FastAPI()
        app.include_router(contract.router)
        self.thread = ""
        self.billed: Optional[SignIn] = None
        self._uid = new_ulid()
        self._headers = {
            contract.SESSION_HEADER: session_uid_to_agentcore(self._uid),
            "Accept": "application/json",
        }
        # Each turn is bounded by its mention's deadline; this bound is AgentCore's own, above any deadline.
        self._http = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://agentcore.invalid",
            timeout=httpx.Timeout(900.0),
        )

    async def ready(self) -> None:
        """
        Ask the contract's ``/ping`` once, before any mention is taken.

        Raises
        ------
        RuntimeError
            When it does not say it is healthy within `PING_TIMEOUT_S`.
        """
        try:
            answered = await asyncio.wait_for(self._http.get("/ping"), PING_TIMEOUT_S)
        except asyncio.TimeoutError:
            raise RuntimeError(
                "The local AgentCore contract did not answer /ping."
            ) from None
        said = answered.json() if answered.status_code == 200 else {}
        if not str(said.get("status") or "").startswith("Healthy"):
            raise RuntimeError(
                f"The local AgentCore contract is not healthy: /ping answered {answered.status_code}."
            )

    async def turn(self, prompt: str) -> str:
        """
        One invocation of the agent in its AgentCore session.

        Parameters
        ----------
        prompt : str
            The mention, as the driver says it.

        Returns
        -------
        str
            The invocation's ``response``.

        Raises
        ------
        RuntimeError
            When the invocation is refused or its run failed, in its sentence.
        """
        answered = await self._http.post(
            "/invocations", headers=self._headers, json={"prompt": prompt}
        )
        try:
            said = answered.json()
        except ValueError:
            said = {}
        if answered.status_code != 200 or said.get("status") != "success":
            raise RuntimeError(
                str(
                    said.get("error")
                    or said.get("detail")
                    or f"/invocations answered {answered.status_code}."
                )
            )
        self.thread = self._uid
        return str(said.get("response") or "")

    async def aclose(self) -> None:
        """Close the client, and take the agent out of this process's AG-UI apps."""
        from agent_runtimes.agentcore.settings import AGENT_ID
        from agent_runtimes.routes.agui import unregister_agui_agent

        await self._http.aclose()
        unregister_agui_agent(AGENT_ID)


def local_agent(spec_id: str, target: str = "") -> tuple[Any, str]:
    """
    Build the local Datalayer agent ``--drive agent`` runs, once.

    The agentspec gives its model and its instructions, and nothing else:
    its MCP servers, skills and tools are left out, the agent has no tool,
    no sandbox and no folder, and its model refuses a request that offers
    one (`tool_less`). The model is called through Datalayer's inference
    service on the sponsor's own sign-in (`sponsor_model`), billed in
    credits to their account: never at its provider with a key or a cloud
    credential of this machine, whatever the agentspec or the machine's
    settings say of inference.

    Parameters
    ----------
    spec_id : str
        A library agentspec, ``id`` or ``id:version``.
    target : str
        ``""``, or ``agentcore`` for the agent behind AgentCore's contract.

    Returns
    -------
    tuple
        The agent as the driver runs it (`LocalTurns` or `AgentCoreTurns`,
        its ``billed`` the sign-in that pays), and what is said of it: what
        it is, what of its spec it goes without, and who its turns are
        billed to.

    Raises
    ------
    ValueError
        No such agentspec or target, a spec that runs another harness or
        says no model, an environment that names an AgentCore deployment, a
        sponsor not signed in or a model the inference service does not
        serve: in a sentence.
    """
    import os

    if target not in LOCAL_CLIENTS:
        raise ValueError(f"--target is agentcore, not {target}.")
    from agent_runtimes.specs.library import get_library_agent_spec

    spec = get_library_agent_spec(spec_id)
    if spec is None:
        raise ValueError(
            f"The library has no agentspec {spec_id!r}: `agent specs list` says them."
        )
    harness = str(getattr(spec, "harness", "") or "pydantic-ai")
    if harness != "pydantic-ai":
        raise ValueError(
            f"--drive agent runs an agentspec's model and instructions; {spec.id} "
            f"runs the {harness} harness, which is not driven here."
        )
    model = str(getattr(spec, "model", "") or "")
    if not model:
        raise ValueError(f"The agentspec {spec.id} says no model.")
    if target:
        from agent_runtimes.agentcore.exchange import RUNTIME_ARN_VARIABLE
        from agent_runtimes.agentcore.settings import (
            DEPLOYMENT_VARIABLE,
            PROTOCOL_VARIABLE,
        )

        for variable in (DEPLOYMENT_VARIABLE, RUNTIME_ARN_VARIABLE, PROTOCOL_VARIABLE):
            if (os.environ.get(variable) or "").strip():
                raise ValueError(
                    f"--target agentcore runs a local agent: {variable} names an "
                    "AgentCore deployment in this environment. Unset it."
                )
    # Before the agent's own imports: a sponsor not signed in waits for nothing.
    called, signed = sponsor_model(model)
    from pydantic_ai import Agent

    from agent_runtimes.capabilities.content_filter import with_refusal
    from agent_runtimes.guardrails.credentials import credentials_withheld

    agent: Any = Agent(
        tool_less(called),
        instructions=str(getattr(spec, "system_prompt", "") or "") or None,
        capabilities=credentials_withheld(with_refusal([])),
    )
    without = [
        said
        for said, held in (
            ("MCP servers", getattr(spec, "mcp_servers", None)),
            ("skills", getattr(spec, "skills", None)),
            ("tools", getattr(spec, "backend_tools", None)),
            ("frontend tools", getattr(spec, "frontend_tools", None)),
        )
        if held
    ]
    said = (
        f"The local agent runs {spec.id} ({model})"
        + (" behind AgentCore's contract, in this process" if target else "")
        + ": its model and its instructions, no tool, no folder"
        + (f"; its {', '.join(without)} are left out" if without else "")
        + ". Its model is called through Datalayer's inference service as "
        f"{signed.account}: each turn is billed in credits to that account."
    )
    turns: Any = AgentCoreTurns(agent) if target else LocalTurns(agent)
    turns.billed = signed
    return turns, said


def invite_state(row: Mapping[str, Any], now: Optional[float] = None) -> str:
    """
    Whether an invite stands, in a few words, for ``invite --list``.

    Parameters
    ----------
    row : Mapping
        The invite, as ai-agents lists it (`SessionInvite`).
    now : float, optional
        The time it is read at, epoch seconds; the clock's unsaid.

    Returns
    -------
    str
        ``revoked``, ``session ended``, ``expired <when>`` once its time
        passed, else ``until <when>``.
    """
    import time
    from datetime import datetime, timezone

    if row.get("revoked"):
        return "revoked"
    if row.get("ended"):
        return "session ended"
    expires = str(row.get("expires") or "")
    try:
        ends = datetime.fromisoformat(expires.replace("Z", "+00:00"))
    except ValueError:
        return f"until {expires}"
    if ends.tzinfo is None:
        ends = ends.replace(tzinfo=timezone.utc)
    if ends.timestamp() <= (time.time() if now is None else now):
        return f"expired {expires}"
    return f"until {expires}"


def approval_asked(asked: Dict[str, Any]) -> str:
    """
    What a sponsor is asked before a machine's key is approved, in a sentence.

    Parameters
    ----------
    asked : dict
        The request as ai-agents says it: ``{session, name, client, label,
        fingerprint}``.

    Returns
    -------
    str
        Who asks, from which machine, with which key, and what it will do.
    """
    name = str(asked.get("name") or "").strip()
    session = str(asked.get("session") or "")
    where = f"{name} ({session})" if name else session
    return (
        f"{_client_name(str(asked.get('client') or ''))} on {asked.get('label') or 'a machine'} "
        f"(key {str(asked.get('fingerprint') or '')[:16]}) will read all of session {where} "
        "and post in it as your agent."
    )


def approve_here(
    address: str, client: str, token: str, *, sure: bool
) -> Dict[str, Any]:
    """
    Approve this machine's key for a session, as its sponsor: the key asks
    to join, what it asks is read back from ai-agents and shown, and the
    signed-in person approves it.

    Parameters
    ----------
    address : str
        The session.
    client : str
        The native agent.
    token : str
        The sponsor's own token.
    sure : bool
        True when the person already said so (``--yes``, or the invite they
        just made for this machine); else they are asked, on a terminal.

    Returns
    -------
    dict
        ``{invite, agent}``, as approved.

    Raises
    ------
    agent_teams.mentions.invites.InvitesRefused
        Not signed in, not on a terminal and not sure, declined, or refused
        by ai-agents.
    """
    from agent_teams.mentions import invites

    if not token:
        raise invites.InvitesRefused(
            "Approving a machine takes your own sign-in: run `datalayer sign in`, then this again.",
            401,
        )
    if not sure and not on_terminal():
        raise invites.InvitesRefused(
            "Approving a machine asks you on a terminal: run this in one, or add --yes."
        )
    key = invites.machine_key(client)
    request = asyncio.run(invites.ask_to_join(key, address, client))
    code = str(request.get("approval_code") or "")
    asked = asyncio.run(invites.asked(token, code))
    errors.print(approval_asked(asked), markup=False, highlight=False)
    if not sure and not typer.confirm("Approve?", default=False, err=True):
        raise invites.InvitesRefused("Not approved: nothing was changed.")
    return dict(asyncio.run(invites.approve(token, code)))


def joined(address: str, client: str, *, wait: bool) -> Any:
    """
    The attached token of this machine's key for a session, asked with the
    key alone. A key nobody approved yet asks to join: on a terminal its
    signed-in sponsor approves it there; elsewhere the approval code is
    said on standard error, and with ``wait`` the approval is waited for.

    Parameters
    ----------
    address : str
        The session.
    client : str
        The native agent.
    wait : bool
        Whether to wait for an approval given elsewhere.

    Returns
    -------
    agent_teams.mentions.invites.Grant
        The token, with the invite and the agent it stands for.

    Raises
    ------
    agent_teams.mentions.invites.InvitesRefused
        Every refusal, in a sentence that says what to do.
    """
    import time

    from agent_teams.mentions import invites

    key = invites.machine_key(client)
    try:
        return asyncio.run(invites.token(key, address, client))
    except invites.InvitesRefused as refused:
        if refused.status not in (invites.NOT_APPROVED, invites.PENDING):
            raise
    if on_terminal() and not wait:
        from agent_runtimes.commands.sessions import _token

        approve_here(address, client, _token(), sure=False)
        return asyncio.run(invites.token(key, address, client))
    request = asyncio.run(invites.ask_to_join(key, address, client))
    code = str(request.get("approval_code") or "")
    life = float(request.get("expires_in") or 0)
    how = (
        f"{_client_name(client)} on this machine is not approved for session "
        f"{address.upper()} yet. Approve it where you are signed in, within "
        f"{max(1, int(life // 60))} minutes: agent attached approve {code}"
    )
    if not wait:
        raise invites.InvitesRefused(
            f"{how} Then start it again (or run it with --wait).", invites.PENDING
        )
    errors.print(how, markup=False, highlight=False)
    until = time.monotonic() + life
    while time.monotonic() < until:
        time.sleep(APPROVAL_POLL_S)
        try:
            return asyncio.run(invites.token(key, address, client))
        except invites.InvitesRefused as refused:
            if refused.status != invites.PENDING:
                raise
    raise invites.InvitesRefused(
        f"Nobody approved this machine in time: run `agent sessions attach "
        f"{address.upper()} --client {client}` again."
    )


def mention_said(mention: Dict[str, Any]) -> str:
    """
    A mention as a hook hands it to a person's own agent: who, where, by when, and how to answer.

    Parameters
    ----------
    mention : dict
        An `AttachedMention`.

    Returns
    -------
    str
        The words.
    """
    uid = str(mention.get("uid") or "")
    return (
        f"Mention {uid} in Datalayer session {mention.get('session') or ''}"
        f", by {mention.get('by') or 'someone'}, due {mention.get('deadline') or 'soon'}:\n"
        f"{mention.get('text') or ''}\n"
        f'Answer it with session_post(text, reply_to="{uid}").'
    )


#: What starts each client once its setup is written.
THEN = {
    "claude-code": "Start Claude Code with the session's mentions pushed in: "
    "claude --dangerously-load-development-channels server:{name}",
    "codex": "Start Codex: /mcp lists {table}.",
    "copilot": "In VS Code, start the server from .vscode/mcp.json: Copilot has the session's tools.",
}


def write_setup(client: str, address: str, cwd: Optional[Path] = None) -> str:
    """
    Write a client's setup for a session on this machine: what it did, in a sentence.

    Claude Code is set with its own ``claude mcp`` commands; Codex's
    ``~/.codex/config.toml`` and the folder's ``.vscode/mcp.json`` get the
    session's entry merged in, nothing else in them changed
    (`agent_teams.mentions.client_setup`).

    Parameters
    ----------
    client : str
        ``claude-code``, ``codex`` or ``copilot``.
    address : str
        The session's address: all the config holds of it.
    cwd : Path or None
        The folder a ``.vscode/mcp.json`` is written in: the current one unsaid.

    Returns
    -------
    str
        What was written, and what starts the client.

    Raises
    ------
    agent_teams.mentions.client_setup.SetupRefused
        When the config cannot be written safely; nothing was written.
    """
    from agent_teams.mentions import client_setup
    from agent_teams.mentions.invites import SERVER_NAME

    from agent_runtimes.commands.sessions import agent_program

    plan = client_setup.planned(
        client, address, agent_program(), cwd=cwd or Path.cwd(), home=Path.home()
    )
    then = THEN[client].format(name=SERVER_NAME, table=SERVER_NAME.replace("-", "_"))
    if plan.path is None:
        if not shutil.which("claude"):
            raise client_setup.SetupRefused(
                "Claude Code (`claude`) is not on the PATH of this terminal."
            )
        remove, add = plan.commands
        # Fails when there is none to remove: not an error.
        subprocess.run(remove, capture_output=True, text=True, check=False)  # noqa: S603
        added = subprocess.run(add, capture_output=True, text=True, check=False)  # noqa: S603
        if added.returncode != 0:
            said = (added.stderr or added.stdout).strip().splitlines()
            raise client_setup.SetupRefused(
                f"Claude Code refused the server: {said[-1] if said else added.returncode}"
            )
        return f"Claude Code: {SERVER_NAME} set for you (claude mcp add-json --scope user). {then}"
    if plan.what != client_setup.UNCHANGED:
        client_setup.write(plan.path, plan.text, was=plan.was)
    return f"{plan.path}: the {SERVER_NAME} entry is {plan.what}, nothing else changed. {then}"


def invite(
    address: str = typer.Argument(
        ..., help="The session's address, <agent>:<session>."
    ),
    client: str = typer.Option(
        "claude-code",
        "--client",
        "-c",
        help=f"The agent invited: {', '.join(CLIENTS)}.",
    ),
    for_: str = typer.Option(
        "me",
        "--for",
        help="Whose agent: me, or a person's handle or uid who writes in the session.",
    ),
    hours: Optional[float] = typer.Option(
        None,
        "--hours",
        help=f"How long the invite stands: {INVITE_HOURS} hours unsaid, {INVITE_MAX_HOURS} at most.",
    ),
    listed: bool = typer.Option(False, "--list", help="List the session's invites."),
    revoke: str = typer.Option(
        "",
        "--revoke",
        help="Revoke an invite by its uid, and close its agent's connection.",
    ),
    set_up: bool = typer.Option(
        False,
        "--setup",
        help=(
            "Set this machine up for your own agent instead of printing the config: "
            "Claude Code through `claude mcp`, ~/.codex/config.toml, or ./.vscode/mcp.json "
            "(only the session's entry changes), and this machine's key approved."
        ),
    ),
    as_json: bool = typer.Option(False, "--json", help="Print the answer as JSON."),
) -> None:
    """Invite your own agent, or a collaborator's, into a session, in team mode or session mode.

    A native agent enters a session only by an invite. What it reads is the
    session's mode: in team mode, the messages addressed to it and its own;
    in session mode, the whole session, which it sends to its person's
    model provider: the invite is your consent to that.

    Prints the config to paste into the agent: the `claude mcp add` command
    for Claude Code (and how to start it with the session's mentions pushed
    in), the `config.toml` block for Codex, the `mcp.json` entry for VS Code;
    for a local Datalayer agent (--client datalayer or agentcore), the
    command that runs it (`agent sessions attach --drive agent`).
    It holds the session's address and nothing secret. The agent starts
    `agent sessions attach <address>`, which joins with a key made on its
    machine once its sponsor approved that key (`agent sessions setup`, or
    `agent attached approve <code>`). By the session's person or its agent's
    owner; the sponsor writes in the session.

    --setup does it all for you, on this machine: the config written and this
    machine's key approved, nothing to paste. It is for your own agent
    (--for me) and claude-code, codex or copilot; a config it cannot merge
    safely is left as it is, and the config is printed to paste.

    The attached agent posts in the session as *Ann's Claude Code*; it never mentions, approves, shares or renames.
    --list says the invites, --revoke <uid> ends one at once.
    """
    from agent_teams.mentions import invites

    from agent_runtimes.commands.sessions import _quiet, _token, agent_program

    _quiet()
    if set_up and not (listed or revoke):
        from agent_teams.mentions.client_setup import SETUP_CLIENTS

        # Before the invite is made: nothing to clean up after a refusal.
        if client not in SETUP_CLIENTS:
            _refused(
                ValueError(
                    f"--setup writes the config of {', '.join(SETUP_CLIENTS)}, not {client}."
                )
            )
        if for_.strip().lstrip("@").lower() not in ("", "me"):
            _refused(
                ValueError(
                    "--setup sets this machine up, for your own agent: invite another "
                    "person's without it; they run `agent sessions setup` on theirs."
                )
            )
        if as_json:
            _refused(ValueError("--setup prints what it did: use it without --json."))
    token = _token()
    try:
        if listed:
            rows = asyncio.run(invites.invites(token, address))
            if as_json:
                print(json.dumps(rows, indent=1))
                return
            if not rows:
                console.print(
                    f"No invite into session {address.upper()}.", markup=False
                )
            for row in rows:
                sponsor = row.get("sponsor") or {}
                state = invite_state(row)
                key = row.get("key") or {}
                approved = (
                    f"approved for {key.get('label') or 'a machine'} "
                    f"(key {str(key.get('fingerprint') or '')[:16]})"
                    if row.get("approved")
                    else "no machine approved yet"
                )
                console.print(
                    f"{row.get('uid')}  {row.get('client')}  of {sponsor.get('name') or sponsor.get('uid')}"
                    f"  {approved}  {state}",
                    markup=False,
                    highlight=False,
                )
            return
        if revoke:
            revoked = asyncio.run(invites.revoke(token, address, revoke))
            if as_json:
                print(json.dumps(revoked, indent=1))
                return
            console.print(f"Revoked invite {revoke.upper()}.", markup=False)
            if revoked.get("approved"):
                closed = revoked.get("closed")
                console.print(
                    CLOSED[closed if isinstance(closed, bool) else None],
                    markup=False,
                    highlight=False,
                )
            return
        made = asyncio.run(
            invites.invite(
                token,
                address,
                client=client,
                sponsor_uid=_sponsor_uid(token, for_),
                hours=hours,
            )
        )
    except Exception as refused:  # noqa: BLE001 - said in a sentence
        _refused(refused)
        return
    if as_json:
        print(json.dumps(made, indent=1))
        return
    kept = made["invite"]
    reads = INVITED_READS.get(str(kept.get("mode")))
    if reads is None:
        # Never read as team mode: what the agent reads of the session is said, or nothing is.
        _refused(
            ValueError(
                f"The invite {kept.get('uid')} says no mode ({kept.get('mode')!r}): every "
                "session is in team or session mode, said when it is created."
            )
        )
        return
    sponsor = kept.get("sponsor") or {}
    console.print(
        f"Invited {client} of {sponsor.get('name') or sponsor.get('uid') or 'you'} into session "
        f"{address.upper()}, until {kept.get('expires')}. {reads}",
        markup=False,
        highlight=False,
    )
    undo = f"Revoke: agent sessions invite {address.upper()} --revoke {kept.get('uid')}"
    if client in LOCAL_CLIENTS.values():
        # A local Datalayer agent is run by the bridge itself: no config to paste.
        target = " --target agentcore" if client == "agentcore" else ""
        console.print(
            "On its sponsor's machine, signed in to approve that machine: agent sessions "
            f"attach {address.upper()} --drive agent --spec <agentspec>{target}",
            markup=False,
            highlight=False,
        )
        console.print(undo, markup=False, highlight=False)
        return
    if set_up:
        from agent_teams.mentions.client_setup import SetupRefused

        try:
            # The invite just made is the person's own say: nothing more is asked.
            approve_here(address, client, token, sure=True)
            console.print("This machine's key is approved for it.", markup=False)
        except invites.InvitesRefused as refused:
            _refused(refused)
            return
        try:
            console.print(write_setup(client, address), markup=False, highlight=False)
            console.print(undo, markup=False, highlight=False)
            return
        except SetupRefused as refused:
            # The invite stands and the key is approved: printed to paste instead.
            errors.print(
                f"✗ {refused} Paste it yourself:", markup=False, highlight=False
            )
    console.print()
    for title, text in invites.client_configs(address, client, agent_program()).items():
        console.print(f"{title}:", style="bold", markup=False)
        console.print(text, markup=False, highlight=False)
        console.print()
    if not set_up:
        console.print(
            "On the machine the agent runs on, its sponsor approves that machine once, "
            f"signed in: agent sessions setup {address.upper()} --client {client}",
            markup=False,
            highlight=False,
        )
    console.print(undo, markup=False, highlight=False)


def setup(
    address: str = typer.Argument(
        ..., help="The session's address, <agent>:<session>."
    ),
    client: str = typer.Option(
        "claude-code",
        "--client",
        "-c",
        help="Your agent: claude-code, codex or copilot.",
    ),
    cwd: Optional[Path] = typer.Option(
        None,
        "--cwd",
        help="For copilot, the folder whose .vscode/mcp.json is written: the current one unsaid.",
    ),
    yes: bool = typer.Option(
        False, "--yes", "-y", help="Approve this machine's key without being asked."
    ),
    config: bool = typer.Option(
        True,
        "--config/--no-config",
        help="Write the agent's config; --no-config approves this machine's key only.",
    ),
) -> None:
    """Set this machine up for your own agent in a session: its key approved, its config written.

    For a session your agent was invited into (the session's Share on the
    web, in the desktop app, or `agent sessions invite`), or one you may
    share yourself. Signed in as yourself, you approve the key made on this
    machine for that session: it is shown what will read the session, and
    asked. The private key stays in a file only you read, and is never sent.
    Then Claude Code is set through `claude mcp`, Codex in
    ~/.codex/config.toml, Copilot in the folder's .vscode/mcp.json: only the
    session's entry changes, it holds the session's address and nothing
    secret, and a config that cannot be merged safely is refused and left
    as it is.
    """
    from agent_teams.mentions.client_setup import SETUP_CLIENTS, SetupRefused
    from agent_teams.mentions.invites import InvitesRefused

    from agent_runtimes.commands.sessions import _quiet, _token

    _quiet()
    if client not in SETUP_CLIENTS:
        _refused(
            ValueError(
                f"`agent sessions setup` sets up {', '.join(SETUP_CLIENTS)}, not {client}."
            )
        )
    try:
        approved = approve_here(address, client, _token(), sure=yes)
    except InvitesRefused as refused:
        _refused(refused)
        return
    console.print(
        f"This machine's key is approved for session {address.upper()}, until "
        f"{(approved.get('invite') or {}).get('expires')}.",
        markup=False,
        highlight=False,
    )
    if not config:
        return
    try:
        console.print(write_setup(client, address, cwd), markup=False, highlight=False)
    except SetupRefused as refused:
        _refused(refused)


def attach(
    address: str = typer.Argument(
        ..., help="The session's address, <agent>:<session>."
    ),
    client: str = typer.Option(
        "",
        "--client",
        "-c",
        help=(
            f"The agent that attaches: {', '.join(CLIENTS)}. With --drive, the one "
            "driven (--drive agent: datalayer, or agentcore with --target agentcore)."
        ),
    ),
    server: Optional[str] = typer.Option(
        None,
        "--server",
        "-s",
        help="The runtime that holds the session, by its address.",
    ),
    drive: str = typer.Option(
        "",
        "--drive",
        help=(
            "Answer the mentions by running your agent here, without MCP: codex, "
            "claude-code, or agent (a local Datalayer agent, with --spec)."
        ),
    ),
    spec: str = typer.Option(
        "",
        "--spec",
        help=(
            "With --drive agent, the agentspec the local agent runs: its model "
            "and its instructions, no tool."
        ),
    ),
    target: str = typer.Option(
        "",
        "--target",
        help=(
            "With --drive agent, agentcore: each turn goes through AgentCore "
            "Runtime's contract (/invocations), served in this process."
        ),
    ),
    cwd: Optional[Path] = typer.Option(
        None,
        "--cwd",
        help=(
            "With --drive codex or claude-code, where the agent runs: the current "
            "directory unsaid."
        ),
    ),
    sandbox: str = typer.Option(
        "read-only",
        "--sandbox",
        help=(
            "With --drive codex or claude-code, the agent's sandbox: read-only or "
            "workspace-write (Claude Code: its default permission mode, or acceptEdits)."
        ),
    ),
    wait_approval: bool = typer.Option(
        False,
        "--wait",
        help="When this machine is not approved yet, print the approval code and wait for it.",
    ),
) -> None:
    """The MCP server your own agent starts to join a session (stdio).

    Joins with the key made on this machine: ai-agents signs it a
    five-minute token bound to that key, renewed while this runs, and
    nobody's sign-in is read (but with --drive agent, for its model). Then serves the session's tools: session_read,
    session_post, session_wait, session_info. Mentions of the agent are
    pushed to Claude Code as channel events when it loaded this server as a
    channel; any client gets them from session_wait, and hooks from
    `agent sessions wait`. Only MCP is written on standard output.

    A machine not approved yet asks to join. On a terminal you are shown
    what will read the session and approve it there, signed in. Started by
    an agent, it says the approval code on standard error and stops: approve
    it with `agent attached approve <code>`, then start it again; --wait
    waits for that approval instead.

    --drive codex serves no MCP: for each mention it runs `codex exec` in
    --cwd (read-only unless --sandbox workspace-write), one at a time,
    in one Codex conversation per session (`codex exec resume`, kept across
    restarts), and posts Codex's last message as the answer; a run still going at the
    mention's deadline is stopped and says so. Codex gets no Datalayer token.
    --drive claude-code does the same with `claude -p` (`--resume` its
    session), asking nothing: read-only refuses what needs approval.

    --drive agent --spec <agentspec> runs a local Datalayer agent in this
    process, built once: the agentspec's model and instructions, and no tool
    (its MCP servers, skills and tools are left out; no file is read, no
    command run, nothing fetched), whoever wrote the mention. Its model is
    called through Datalayer's inference service as you, signed in
    (`datalayer sign in`): each turn is billed in credits to your account,
    and no provider key or cloud credential of this machine is used. It
    attaches as --client datalayer. --target agentcore runs
    each turn through AgentCore Runtime's contract (/invocations), served in
    this process with no port opened, and attaches as --client agentcore.
    Its conversation lasts while this runs.
    """
    from agent_teams.mentions import drive as driving
    from agent_teams.mentions import invites
    from agent_teams.mentions.attach import AttachRefused, Bridge
    from agent_teams.mentions.attach_tools import serve_stdio

    from agent_runtimes.commands.sessions import SessionsRefused, _quiet

    _quiet()
    where = (cwd or Path.cwd()).resolve()
    if drive:
        if drive not in driving.DRIVERS:
            _refused(
                ValueError(f"--drive runs {', '.join(driving.DRIVERS)}, not {drive}.")
            )
        if sandbox not in driving.SANDBOXES:
            _refused(
                ValueError(
                    f"--sandbox is {' or '.join(driving.SANDBOXES)}, not {sandbox}."
                )
            )
    local_driven = drive == driving.LOCAL
    if local_driven:
        if not spec:
            _refused(
                ValueError(
                    "--drive agent runs an agentspec: say which, --spec <agentspec>."
                )
            )
        if target not in LOCAL_CLIENTS:
            _refused(ValueError(f"--target is agentcore, not {target}."))
        if sandbox != "read-only" or cwd is not None:
            # Nothing weaker is run in its place: a local agent has no tool
            # to write with, and no folder.
            _refused(
                ValueError(
                    "--drive agent answers in text: it has no tool and no folder, so "
                    "--sandbox workspace-write and --cwd are for codex or claude-code."
                )
            )
    else:
        if spec or target:
            _refused(
                ValueError("--spec and --target go with --drive agent, and only it.")
            )
        if drive:
            if not shutil.which(driving.PROGRAMS[drive]):
                _refused(ValueError(driving.not_installed(drive)))
            if not where.is_dir():
                _refused(ValueError(f"{where} is no directory."))
    attaches = LOCAL_CLIENTS.get(target, "") if local_driven else drive
    if drive and client and client != attaches:
        _refused(
            ValueError(
                f"--drive {drive}{f' --target {target}' if target else ''} attaches "
                f"{attaches}, not --client {client}."
            )
        )
    who = attaches or client
    if who not in CLIENTS:
        _refused(
            ValueError(
                f"Say which agent attaches: --client {', '.join(CLIENTS)}"
                + (f", not {who}." if who else ".")
            )
        )
    local: Any = None
    if local_driven:
        # Before anything is asked of ai-agents: a spec that cannot be run
        # leaves no request to join behind.
        try:
            local, runs = local_agent(spec, target)
        except Exception as refused:  # noqa: BLE001 - said in a sentence
            _refused(refused)
            return
    try:
        key = invites.machine_key(who)
        grant = joined(address, who, wait=wait_approval)
        if server is None:
            # ai-agents says where the runtime is: no lookup, no other place tried.
            base = grant.runtime_url or ""
        else:
            from agent_runtimes.commands.sessions import _token, reached_session
            from agent_runtimes.sessions.places import RuntimePlace

            place, kept = reached_session(
                grant.address, server=server, token=_token(), live=True
            )
            base = (
                place.base if kept is None and isinstance(place, RuntimePlace) else ""
            )
    except (invites.InvitesRefused, SessionsRefused) as refused:
        _refused(refused)
        return
    if not base:
        _refused(
            SessionsRefused(
                f"Session {grant.address} runs on no runtime now: an agent attaches to an "
                "open session. Open it, then start this again."
            )
        )
        return
    sponsor = grant.invite.get("sponsor") or {}
    billed = getattr(local, "billed", None)
    if billed is not None and str(sponsor.get("uid") or billed.uid) != billed.uid:
        # Its turns are its sponsor's to pay: never another sign-in's.
        _refused(
            SessionsRefused(
                f"This machine is signed in as {billed.account}, and the agent attached "
                f"is {sponsor.get('name') or 'another person'}'s: its turns are billed "
                "to its sponsor. Sign in as its sponsor, then start this again."
            )
        )
        return
    errors.print(
        f"Attached as {grant.agent.get('name')} to session {grant.address}, until "
        f"{grant.invite.get('expires')}: it reads the whole session and posts in it.",
        markup=False,
        highlight=False,
    )

    def bridge_of() -> Bridge:
        return Bridge(base, grant, lambda: invites.token(key, grant.address, who), key)

    async def serve() -> None:
        bridge = bridge_of()
        waits = await bridge.serve_waits(waits_in)
        await serve_stdio(bridge, waits)

    async def driven() -> None:
        if isinstance(local, AgentCoreTurns):
            await local.ready()
        bridge = bridge_of()
        held = asyncio.ensure_future(bridge.run())
        try:
            await driving.drive(
                bridge,
                where,
                sandbox=sandbox,
                tell=lambda said: errors.print(said, markup=False, highlight=False),
                driver=drive,
                local=local,
            )
        finally:
            held.cancel()
            await bridge.aclose()
            if isinstance(local, AgentCoreTurns):
                await local.aclose()

    if not drive:
        try:
            # In a short folder of the user's own: a socket under a long home
            # folder has a path the system refuses.
            waits_in = sockets_dir()
        except ValueError as refused:
            _refused(refused)
            return
        asyncio.run(serve())
        return
    errors.print(
        f"{runs} It answers each mention, one at a time. Ctrl-C detaches."
        if local_driven
        else f"{driving.NAMES[drive]} answers each mention in {where} ({sandbox}), "
        "one at a time. Ctrl-C detaches.",
        markup=False,
        highlight=False,
    )
    try:
        asyncio.run(driven())
    except (AttachRefused, RuntimeError) as refused:
        _refused(refused)
    except KeyboardInterrupt:
        errors.print("Detached.", markup=False)


def wait(
    session: str = typer.Option(
        "",
        "--session",
        help="The session, when several have an agent attached here.",
    ),
    hook: bool = typer.Option(
        False,
        "--hook",
        help="Claude Code's asyncRewake hook: the mention on standard error, exit 2 to wake it.",
    ),
    context: bool = typer.Option(
        False,
        "--context",
        help="Codex's UserPromptSubmit or SessionStart hook: the mentions held, as context, at once.",
    ),
    timeout: float = typer.Option(
        3600.0, "--timeout", help="How long to wait for a mention, in seconds."
    ),
) -> None:
    """Wait for the next mention of the agent attached on this machine.

    Asks the bridge `agent sessions attach` runs, on a local socket in a
    folder of your own (your runtime folder, else one under the temporary
    folder, mode 0700): the mention is pushed the moment it comes. Prints it as JSON
    (`{"mention": ...}`, null when none came in time). --hook prints it for
    Claude Code and exits 2, which wakes Claude; --context prints every
    mention held, at once, for Codex to read with the prompt.
    """
    from agent_teams.mentions import attach as attaching

    try:
        # Asked where the bridges serve (`sockets_dir`).
        said = asyncio.run(
            attaching.ask_waits(sockets_dir(), session, drain=context, wait=timeout)
        )
    except (attaching.AttachRefused, ValueError) as refused:
        _refused(refused)
        return
    mentions = list(said.get("mentions") or [])
    if said.get("stopped"):
        errors.print(str(said["stopped"]), markup=False, highlight=False)
    if context:
        for mention in mentions:
            print(mention_said(mention))
        return
    if hook:
        if mentions:
            print(mention_said(mentions[0]), file=sys.stderr)
            raise typer.Exit(2)
        return
    print(json.dumps({"mention": mentions[0] if mentions else None}))


def register(app: typer.Typer) -> None:
    """
    Add ``invite``, ``setup``, ``attach`` and ``wait`` to ``agent sessions``.

    Parameters
    ----------
    app : typer.Typer
        The ``sessions`` group.
    """
    app.command(name="invite")(invite)
    app.command(name="setup")(setup)
    app.command(name="attach")(attach)
    app.command(name="wait")(wait)
