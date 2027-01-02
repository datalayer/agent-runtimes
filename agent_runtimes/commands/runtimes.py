# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Agent runtimes on Datalayer: `agent runtimes …`.

``create``, ``ls``, ``get``, ``say``, ``pause``, ``resume``, ``rm``,
``update``, ``inspect`` and ``health`` drive an agent's runtime
end to end without a person at the keyboard: every input is a flag or an
argument, a missing one is a one-sentence refusal (never a prompt), and
``--json`` prints the answer as data. Progress goes to standard error, the
answers to standard output; every refusal is a sentence and the command exits 1.

What each calls, through Runtimes (which proxies the Operator):

- ``create``: ``POST /api/runtimes/v1/agents`` makes the agent with its
  launch choices (`AgentClient.create_agent`), then ``POST
  /api/runtimes/v1/runtimes`` (`AgentClient.create_runtime`, the body
  ``{environment: {name}, given_name, credits_limit, agent_spec_id, agent_uid}``);
  ``--wait`` reads ``GET /api/runtimes/v1/runtimes/{uid}`` until the phase is
  ``running``, then the runtime's own ``GET /api/v1/runtime-agents`` for its
  agent's ULID.
- ``ls``: ``GET /api/runtimes/v1/runtimes`` — each with its ``phase``, ``kind``,
  whether it is ``always_on`` (the runtime of an always-on agent,
  as the Operator says it: an attribute, never a kind), ``agent_spec_id`` and
  how many ``sessions`` are on it.
- ``get``: ``GET /api/runtimes/v1/runtimes/{uid}`` — its ``agents`` (ULIDs) and
  ``sessions`` as the Operator answers them (how many; whose is nobody's to
  know but theirs), and your own sessions on it from
  ``GET /api/runtimes/v1/sessions``, by address.
- ``pause``: ``POST /api/runtimes/v1/runtimes/{uid}/pause`` ``{mode, why?}``,
  202; ``--wait`` reads the phase until ``paused`` (a pause that did not go
  through puts the runtime back to ``running`` and says why in
  ``pause.failed``, surfaced in a sentence).
- ``resume``: ``POST /api/runtimes/v1/runtimes/{uid}/resume``, 202;
  ``--wait`` reads the phase until ``running`` (``pause.failed`` the same way,
  the runtime left ``paused``). A light resume assigns a new pod, which runs
  under a uid of its own: the paused uid stays its handle (``get``,
  ``pause``, ``rm`` take it) and every session keeps its address, but the
  runtime lists under the new uid, said as it is (`MOVED`).
- ``say``: the runtime's own session API under its agent's ULID — ``POST
  /api/v1/agents/{agent_uid}/sessions`` ``{opener}`` opens a session with its
  first turn, ``POST …/sessions/{session_uid}/messages`` ``{text}`` is the next
  turn of one (`RuntimePlace.say`).
- ``rm``: ``DELETE /api/runtimes/v1/runtimes/{uid}``, running or paused:
  the only real end. Every stop is a pause; a delete ends each open session
  with its export first, so its conversation is kept as ended history
  (readable, never resumed), then removes the runtime.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from typing import Any, Dict, List, Mapping, Optional, Sequence

import requests
import typer
from datalayer_core.utils.date import timestamp_to_local_date
from datalayer_core.utils.network import fetch
from datalayer_core.utils.urls import DatalayerURLs
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from agent_runtimes.client import AgentClient

#: Said of a runtime resumed on a new pod, which runs under a uid of its own.
MOVED = (
    "a resume runs it on a new pod with a uid of its own; the uid it was paused "
    "under still names it, and every session kept its address."
)

#: The environment a runtime is created in when none is named.
DEFAULT_ENVIRONMENT = "ai-agents-env"
#: How long a runtime is reserved for when nothing else is said, in minutes.
DEFAULT_MINUTES = 30
#: How long `--wait` waits for a create or a pause, and for a resume, in seconds.
WAIT_SECONDS = 300.0
RESUME_WAIT_SECONDS = 600.0
#: How often the phase is read while waiting.
POLL_SECONDS = 2.0

#: The phases the Operator says (`clouder: architecture/sessions`).
PHASES = (
    "pending",
    "starting",
    "running",
    "pausing",
    "paused",
    "resuming",
    "stopping",
    "ended",
)
#: The phases a runtime passes through on its way somewhere.
IN_TRANSITION = ("pending", "starting", "pausing", "resuming")

app = typer.Typer(
    name="runtimes",
    help="Agent runtimes on Datalayer: create, drive, pause, resume and delete them.",
    invoke_without_command=True,
    pretty_exceptions_show_locals=False,
)

console = Console(soft_wrap=True)
errors = Console(stderr=True, soft_wrap=True)


class RuntimesRefused(RuntimeError):
    """What was refused, in a sentence."""


class RuntimeNotThere(RuntimesRefused):
    """Runtimes answered that it has no runtime under the uid asked (404)."""


@app.callback()
def runtimes_callback(ctx: typer.Context) -> None:
    """Agent runtimes on Datalayer: create, list, drive, pause, resume and delete them."""
    if ctx.invoked_subcommand is None:
        typer.echo(ctx.get_help())


# --- what the commands reach ----------------------------------------------------------

_clients: Dict[str, Any] = {"datalayer": None, "runtime": None}


def use_clients(datalayer: Any = None, runtime: Any = None) -> None:
    """What the commands reach, for a test: ``datalayer`` stands for the
    `AgentClient` (its ``runtimes`` API and ``create_runtime``), ``runtime``
    for an ``httpx`` client reaching the runtime's own routes; ``None`` puts
    the network back.
    """
    _clients["datalayer"] = datalayer
    _clients["runtime"] = runtime


#: The waits of `--wait`, a test's to shorten.
_sleep = time.sleep


def _make_client(
    token: Optional[str] = None,
    iam_url: Optional[str] = None,
    runtimes_url: Optional[str] = None,
) -> AgentClient:
    if _clients["datalayer"] is not None:
        return _clients["datalayer"]
    urls = DatalayerURLs.from_environment(iam_url=iam_url, runtimes_url=runtimes_url)
    return AgentClient(urls=urls, api_key=token)


def _token_of(client: Any) -> str:
    try:
        return str(client._get_api_key() or "").strip()
    except Exception:  # noqa: BLE001 - a client without credentials
        return ""


def _bearer(client: Any) -> Dict[str, str]:
    token = _token_of(client)
    return {"Authorization": f"Bearer {token}"} if token else {}


def _say(line: str) -> None:
    """A line of progress, on standard error."""
    errors.print(line, markup=False, highlight=False)


def _refuse(refused: Any) -> None:
    errors.print(f"✗ {refused}", markup=False, highlight=False)
    raise typer.Exit(1)


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=1, ensure_ascii=False))


_API_KEY = typer.Option(
    None, "--api-key", help="API key (Bearer token for API requests)."
)
_IAM_URL = typer.Option(None, "--iam-url", help="Datalayer IAM server URL")
_RUNTIMES_URL = typer.Option(
    None, "--runtimes-url", help="Datalayer Runtimes server URL"
)


def _json_option(what: str) -> Any:
    return typer.Option(False, "--json", help=f"Print {what} as JSON.")


# --- a runtime, as Runtimes answers it --------------------------------------------------


def record_of(client: Any, uid: str) -> Dict[str, Any]:
    """One runtime as Runtimes answers it (``GET /api/runtimes/v1/runtimes/{uid}``).

    Raises
    ------
    RuntimesRefused
        When it is not the caller's, or Runtimes did not answer;
        `RuntimeNotThere` when Runtimes has no runtime under that uid.
    """
    answer = client.runtimes.get(uid)
    if not isinstance(answer, Mapping) or not answer.get("success", True):
        message = (
            (answer or {}).get("message") if isinstance(answer, Mapping) else answer
        )
        refusal = RuntimeNotThere if "HTTP 404" in str(message) else RuntimesRefused
        raise refusal(f"Runtime {uid} could not be read: {message or 'no answer'}.")
    record = answer.get("runtime")
    if not isinstance(record, Mapping):
        raise RuntimesRefused(
            f"Runtime {uid} could not be read: Runtimes answered no runtime."
        )
    return dict(record)


def phase_of(record: Mapping[str, Any]) -> str:
    """The runtime's phase, lowercase (`PHASES`); ``unknown`` when it says none."""
    return str(record.get("phase") or "").strip().lower() or "unknown"


def environment_of(record: Mapping[str, Any]) -> str:
    environment = record.get("environment")
    if isinstance(environment, Mapping):
        return str(environment.get("name") or "")
    return str(environment or "")


def agents_of(record: Mapping[str, Any]) -> List[Dict[str, str]]:
    """The agents the Operator recorded on it: ``agent_uid``, ``agent_spec_id``, ``id``."""
    listed = []
    for agent in record.get("agents") or []:
        if not isinstance(agent, Mapping):
            continue
        listed.append(
            {
                "agent_uid": str(agent.get("agentUid") or agent.get("agent_uid") or ""),
                "agent_spec_id": str(
                    agent.get("agentSpecId") or agent.get("agent_spec_id") or ""
                ),
                "id": str(agent.get("id") or ""),
            }
        )
    return listed


def sessions_count_of(record: Mapping[str, Any]) -> int:
    """How many sessions are on it: the Operator answers a count."""
    sessions = record.get("sessions")
    if isinstance(sessions, (list, tuple)):
        return len(sessions)
    try:
        return int(sessions or 0)
    except (TypeError, ValueError):
        return 0


def refusal_of(message: str) -> str:
    """What Runtimes said in refusing, as its ``detail`` says it when the
    client's message carries the body; the message itself otherwise.
    """
    found = re.search(r'"detail":\s*"((?:[^"\\]|\\.)*)"', message)
    said = json.loads(f'"{found.group(1)}"') if found else message
    said = said.strip() or "no answer"
    return said if said.endswith(".") else f"{said}."


def pause_of(record: Mapping[str, Any]) -> Dict[str, Any]:
    """The record of its pause, while pausing, paused or resuming: ``mode``,
    ``at``, ``by``, ``why``, ``failed`` (why a pause or a resume did not go through).
    """
    pause = record.get("pause")
    return dict(pause) if isinstance(pause, Mapping) else {}


def row_of(record: Mapping[str, Any]) -> Dict[str, Any]:
    """A runtime as `ls` and `get` say it: no token, no ingress secret."""
    return {
        "uid": str(record.get("uid") or record.get("runtime_name") or ""),
        "name": str(record.get("given_name") or ""),
        "phase": phase_of(record),
        "kind": str(record.get("kind") or ""),
        # Always on, as the Operator says it: an attribute of the agent, never a kind.
        "always_on": record.get("always_on") is True,
        # Why it does not run yet: its keeper's words while an always-on agent waits
        # (its spend limit for today, a back-off), the scheduler's for a pod with no node.
        "waiting": str(record.get("waiting") or ""),
        "agent_spec_id": str(record.get("agent_spec_id") or ""),
        "environment": environment_of(record),
        "sessions": sessions_count_of(record),
        "agents": agents_of(record),
        "expired_at": record.get("expired_at") or "",
        # No expiry at all: the platform's own launches (`unmetered`), never culled for time.
        "unmetered": record.get("unmetered") is True,
    }


def phase_said(row: Mapping[str, Any]) -> str:
    """The phase as a person reads it: an always-on agent's runtime held by
    its keeper is ``waiting``, where its object says ``pending``.
    """
    if row["phase"] == "pending" and row["always_on"] and row["waiting"]:
        return "waiting"
    return str(row["phase"])


def _markdown_table(names: Sequence[str], rows: Sequence[Sequence[str]]) -> List[str]:
    """A markdown table, aligned, nothing cut: readable in a terminal, greppable piped."""
    widths = [
        max(len(name), 3, *(len(str(row[index])) for row in rows))
        for index, name in enumerate(names)
    ]

    def line(cells: Sequence[str]) -> str:
        return (
            "| "
            + " | ".join(str(cell).ljust(widths[i]) for i, cell in enumerate(cells))
            + " |"
        )

    return [
        line(names),
        "| " + " | ".join("-" * w for w in widths) + " |",
        *(line(row) for row in rows),
    ]


def _expires(expired_at: Any, unmetered: bool = False) -> str:
    """When a runtime's reservation ends: ``never`` for an unmetered one
    alone; ``(unsaid)`` for one that says no end yet — the record of a
    runtime with no pod running (starting, paused) carries none.
    """
    if unmetered:
        return "never"
    if not expired_at:
        return "(unsaid)"
    try:
        return timestamp_to_local_date(expired_at)
    except Exception:  # noqa: BLE001 - said as it came
        return str(expired_at)


def wait_for_phase(
    client: Any,
    uid: str,
    wanted: str,
    *,
    undone: str = "",
    timeout: float = WAIT_SECONDS,
    say: Any = _say,
    said: str = "",
    accepted: bool = False,
) -> Dict[str, Any]:
    """Read the runtime's phase until it is ``wanted``, a sentence per change.

    ``undone`` is the phase a failed transition falls back to (``running``
    for a pause, ``paused`` for a resume): seen with ``pause.failed`` set,
    the transition did not go through and its reason is the refusal. A
    runtime that is ``stopping`` or ``ended`` meanwhile is a refusal too.
    ``said`` is the phase already said to the person (a 202's), not repeated.

    ``accepted`` says Runtimes just took a transition of this runtime: it is
    there. A resume moves it to a new pod, and for a moment Runtimes answers
    no runtime under the uid asked (its object names the new pod before the
    pod is listed): such a read is read again, not taken for the runtime gone.

    Raises
    ------
    RuntimesRefused
        The transition failed, the runtime ended, or ``timeout`` seconds passed.
    """
    started = time.monotonic()
    last = said
    while True:
        try:
            record = record_of(client, uid)
        except RuntimeNotThere:
            if not accepted:
                raise
            if time.monotonic() - started >= timeout:
                raise RuntimesRefused(
                    f"Runtime {uid} was not read for {int(timeout)} s after it was "
                    f"{last or 'asked'}: Runtimes answers no runtime under that uid. "
                    "`agent runtimes ls` lists it under the uid it runs as now."
                ) from None
            _sleep(POLL_SECONDS)
            continue
        phase = phase_of(record)
        if phase != last:
            say(f"Runtime {uid} is {phase}.")
            last = phase
        if phase == wanted:
            return record
        failed = str(pause_of(record).get("failed") or "")
        if failed and phase not in IN_TRANSITION and (not undone or phase == undone):
            raise RuntimesRefused(
                f"Runtime {uid} is {phase}: it did not go through. {failed}"
            )
        if phase in ("stopping", "ended"):
            raise RuntimesRefused(
                f"Runtime {uid} is {phase}: nothing more to wait for."
            )
        if time.monotonic() - started >= timeout:
            raise RuntimesRefused(
                f"Runtime {uid} is still {phase} after {int(timeout)} s: "
                f"`agent runtimes get {uid}` reads it again."
            )
        _sleep(POLL_SECONDS)


# --- the runtime's own routes --------------------------------------------------------------


def runtime_base(record: Mapping[str, Any]) -> str:
    """Where the runtime's own routes are (its agent-runtimes server), from its ingress."""
    from agent_runtimes.client.agent_client import build_agent_runtimes_base_url

    ingress = str(record.get("ingress") or "").strip()
    if not ingress:
        raise RuntimesRefused(
            f"Runtime {row_of(record)['uid']} has no address while it is {phase_of(record)}."
        )
    return build_agent_runtimes_base_url(ingress).rstrip("/")


def runtime_agents(base: str, headers: Mapping[str, str]) -> List[Dict[str, Any]]:
    """The agents the runtime serves, each with its ULID (``GET /api/v1/runtime-agents``)."""
    from agent_runtimes.sessions.remote import AgentNotFound, agents_at

    try:
        return agents_at(base, headers=headers, client=_clients["runtime"])
    except AgentNotFound as missing:
        raise RuntimesRefused(str(missing)) from None


def agent_uid_on(
    record: Mapping[str, Any],
    base: str,
    headers: Mapping[str, str],
    wanted: str = "",
) -> str:
    """The ULID of the agent a turn goes to on the runtime: ``wanted`` (a
    ULID, or the id the runtime serves the agent under), else the one agent
    with sessions the runtime serves, else the one made from the runtime's
    agentspec; several left is a refusal naming them.
    """
    from agent_runtimes.sessions.remote import agent_uid_of_listing
    from agent_runtimes.utils.ulid import is_ulid

    wanted = str(wanted or "").strip()
    if wanted and is_ulid(wanted.upper()):
        return wanted.upper()
    listed = runtime_agents(base, headers)
    uid = row_of(record)["uid"]
    if wanted:
        found = agent_uid_of_listing(listed, wanted)
        if not found:
            raise RuntimesRefused(
                f"Runtime {uid} serves no agent {wanted!r} with sessions: "
                f"{', '.join(str(a.get('id')) for a in listed) or 'none'}."
            )
        return found
    with_sessions = [agent for agent in listed if agent.get("agent_uid")]
    if not with_sessions:
        raise RuntimesRefused(f"Runtime {uid} serves no agent with sessions yet.")
    if len(with_sessions) > 1:
        spec = str(record.get("agent_spec_id") or "")
        of_spec = [a for a in with_sessions if spec and a.get("agent_spec_id") == spec]
        if len(of_spec) == 1:
            with_sessions = of_spec
    if len(with_sessions) > 1:
        raise RuntimesRefused(
            f"Runtime {uid} serves {len(with_sessions)} agents: --agent <ULID> names one of "
            + ", ".join(f"{a.get('id')} ({a.get('agent_uid')})" for a in with_sessions)
            + "."
        )
    return str(with_sessions[0]["agent_uid"])


def _own_sessions_on(token: str, uid: str) -> List[Dict[str, Any]]:
    """The caller's sessions on the runtime, as the Operator lists them
    (``GET /api/runtimes/v1/sessions``), each by its address, a paused one
    with why it is (``why``: its person's pause, its runtime's, or a resume
    of its runtime that gave its conversation back and could not open it
    again); none when Datalayer could not be asked, said on standard error.
    """
    from agent_runtimes.agent.cloud_sessions import (
        CloudSessionsRefused,
        as_listed,
        operator_sessions,
    )

    try:
        answers = asyncio.run(operator_sessions(token))
    except CloudSessionsRefused as refused:
        _say(str(refused))
        return []
    mine = []
    for answer in answers:
        placement = answer.get("placement") or {}
        on = str(answer.get("runtime_uid") or placement.get("runtimeUid") or "")
        if on and on.lower() == uid.lower():
            listed = as_listed(answer)
            why = str(answer.get("ended_reason") or "").strip()
            mine.append(
                {**listed, "why": why}
                if listed["state"] == "paused" and why
                else listed
            )
    return mine


# --- the commands ----------------------------------------------------------------------------


@app.command(name="ls")
def ls(
    as_json: bool = _json_option("the runtimes"),
    token: Optional[str] = _API_KEY,
    iam_url: Optional[str] = _IAM_URL,
    runtimes_url: Optional[str] = _RUNTIMES_URL,
    local: bool = typer.Option(
        False,
        "--local",
        help="List the agents of a server on this machine (--host, --port) instead.",
    ),
    host: str = typer.Option(
        "127.0.0.1",
        "--host",
        envvar="AGENT_RUNTIMES_HOST",
        help="With --local: the server's host.",
    ),
    port: int = typer.Option(
        8000,
        "--port",
        envvar="AGENT_RUNTIMES_PORT",
        help="With --local: the server's port.",
    ),
) -> None:
    """Your runtimes on Datalayer: phase, kind, always on, agentspec, sessions.

    The phase is the Operator's (pending, starting, running, pausing, paused,
    resuming, stopping), the sessions how many are on the runtime. Always on
    (yes) is a column of its own: the runtime of an always-on agent,
    set on its Deploy tab with a budget, whose kind is agent like any other. With
    ``--local``, the agents running on a server on this machine instead.
    """
    if local:
        from agent_runtimes.commands.list_agents import (
            ListAgentsError,
            OutputFormat,
            list_agents_from_server,
        )

        try:
            list_agents_from_server(
                host=host,
                port=port,
                output=OutputFormat.json if as_json else OutputFormat.table,
            )
        except ListAgentsError as error:
            _refuse(str(error))
        return
    try:
        client = _make_client(token=token, iam_url=iam_url, runtimes_url=runtimes_url)
        answer = client.runtimes.list()
        if not isinstance(answer, Mapping) or not answer.get("success", True):
            raise RuntimesRefused(
                f"Your runtimes could not be listed: {(answer or {}).get('message') or 'no answer'}."
            )
        rows = [
            row_of(record)
            for record in answer.get("runtimes") or []
            if isinstance(record, Mapping)
        ]
    except RuntimesRefused as refused:
        _refuse(refused)
        return
    except Exception as exc:  # noqa: BLE001 - said in a sentence
        _refuse(f"Your runtimes could not be listed: {exc}")
        return
    if as_json:
        _print_json({"runtimes": rows})
        return
    if not rows:
        console.print("No runtime of yours runs on Datalayer.", markup=False)
        return
    names = (
        "UID",
        "Name",
        "Phase",
        "Kind",
        "Always on",
        "Agentspec",
        "Sessions",
        "Environment",
        "Expires",
    )
    cells = [
        (
            row["uid"],
            row["name"],
            phase_said(row),
            row["kind"],
            "yes" if row["always_on"] else "",
            row["agent_spec_id"],
            str(row["sessions"]),
            row["environment"],
            _expires(row["expired_at"], row["unmetered"]),
        )
        for row in rows
    ]
    for line in _markdown_table(names, cells):
        console.print(line, markup=False, highlight=False)


@app.command(name="create")
def create(
    agent: Optional[str] = typer.Option(
        None,
        "--agent",
        "-a",
        help="The agentspec the runtime's agent is made from; your default agentspec unsaid (`agent specs get-default`).",
    ),
    name: Optional[str] = typer.Option(
        None, "--name", help="The name of the runtime and of its agent."
    ),
    environment: str = typer.Option(
        DEFAULT_ENVIRONMENT, "--env", "-e", help="The environment it runs in."
    ),
    minutes: int = typer.Option(
        DEFAULT_MINUTES, "--minutes", "-m", min=1, help="How long it is reserved for."
    ),
    wait: bool = typer.Option(
        False,
        "--wait",
        help="Wait until it runs and its agent is made; the agent's ULID is answered.",
    ),
    timeout: float = typer.Option(
        WAIT_SECONDS,
        "--timeout",
        help="How many seconds --wait waits before giving up.",
    ),
    as_json: bool = _json_option("the runtime"),
    token: Optional[str] = _API_KEY,
    iam_url: Optional[str] = _IAM_URL,
    runtimes_url: Optional[str] = _RUNTIMES_URL,
) -> None:
    """Create a runtime on Datalayer for an agent, asking nothing.

    The agent is made first with its launch choices (billed to the account
    the CLI bills, at most what the reservation costs, on Datalayer), then
    its runtime is launched for it. Its uid and phase are answered, and with
    --wait its agent's ULID once it runs.
    """
    from agent_runtimes.agent.launch import (
        CloudRefused,
        default_agentspec,
        draft_left,
        make_agent,
    )

    agent_id = str(agent or "").strip()
    if not agent_id:
        agent_id = default_agentspec()
        _say(
            f"The runtime's agent is {agent_id}, your default agentspec; -a <agentspec> names another."
        )
    try:
        client = _make_client(token=token, iam_url=iam_url, runtimes_url=runtimes_url)
        try:
            max_credits = client.launch_credits(environment, minutes)
            made = make_agent(
                client, agent_id, max_credits=max_credits, given_name=name
            )
        except ValueError as refused:
            raise RuntimesRefused(f"Datalayer refused the runtime: {refused}") from None
        except CloudRefused as refused:
            raise RuntimesRefused(str(refused)) from None
        _say(
            f"Agent {made} made; creating its runtime for {agent_id} on {environment}, "
            f"reserved {minutes} min…"
        )
        try:
            created = client.create_runtime(
                name=name,
                environment=environment,
                time_reservation=minutes,
                agent_spec_id=agent_id,
                agent_uid=made,
            )
        except (RuntimeError, ValueError) as refused:
            raise RuntimesRefused(
                f"Datalayer refused the runtime: {refused} {draft_left(client, made)}"
            ) from None
        uid = str(
            getattr(created, "uid", "") or getattr(created, "runtime_name", "") or ""
        )
        if not uid:
            raise RuntimesRefused("Datalayer created a runtime but named no uid.")
        agent_uid = ""
        if wait:
            record = wait_for_phase(client, uid, "running", timeout=timeout)
            base = runtime_base(record)
            headers = _bearer(client)
            started = time.monotonic()
            while True:
                try:
                    agent_uid = agent_uid_on(record, base, headers)
                    break
                except RuntimesRefused as not_yet:
                    if time.monotonic() - started >= timeout:
                        raise RuntimesRefused(
                            f"Runtime {uid} runs but its agent is not up after {int(timeout)} s: {not_yet}"
                        ) from None
                    _sleep(POLL_SECONDS)
        else:
            try:
                record = record_of(client, uid)
            except RuntimesRefused as unread:
                _say(str(unread))
                record = {"uid": uid, "given_name": getattr(created, "name", "") or ""}
    except RuntimesRefused as refused:
        _refuse(refused)
        return
    row = row_of(record)
    row.update(
        {
            "uid": uid,
            "runtime_name": str(getattr(created, "runtime_name", "") or uid),
            "agent_spec_id": row["agent_spec_id"] or agent_id,
            "environment": row["environment"] or environment,
            "minutes": minutes,
            "agent_uid": agent_uid,
            "agent": made,
        }
    )
    if as_json:
        _print_json(row)
        return
    console.print(
        f"Runtime {uid} ({row['phase']}) runs {row['agent_spec_id']} on {row['environment']}, "
        f"reserved {minutes} min.",
        markup=False,
    )
    if agent_uid:
        console.print(f"Agent {agent_uid}.", markup=False)
    _say(
        f'Talk to it: agent runtimes say {uid} "…"  Pause: agent runtimes pause {uid} --wait'
    )


@app.command(name="get")
def get(
    uid: Optional[str] = typer.Argument(None, help="The runtime's uid."),
    as_json: bool = _json_option("the runtime"),
    token: Optional[str] = _API_KEY,
    iam_url: Optional[str] = _IAM_URL,
    runtimes_url: Optional[str] = _RUNTIMES_URL,
) -> None:
    """One runtime: its phase, its agents' ULIDs, the sessions on it.

    Also its kind, agentspec and environment, your own sessions on it by
    address, and the record of its pause when it is in one.
    """
    if not uid:
        _refuse(
            "Name the runtime: agent runtimes get <uid> (`agent runtimes ls` lists them)."
        )
        return
    try:
        client = _make_client(token=token, iam_url=iam_url, runtimes_url=runtimes_url)
        record = record_of(client, uid)
    except RuntimesRefused as refused:
        _refuse(refused)
        return
    row = row_of(record)
    row["pause"] = pause_of(record)
    row["your_sessions"] = _own_sessions_on(_token_of(client), row["uid"])
    # Asked by the uid it was paused under: it runs as another since its resume.
    moved = bool(row["uid"]) and row["uid"].lower() != uid.lower()
    if moved:
        row["resumed_from"] = uid
    if as_json:
        _print_json(row)
        return
    lines = [
        f"uid          {row['uid']}"
        + (f"  (resumed from {uid}, which still names it)" if moved else ""),
        f"name         {row['name'] or '(none)'}",
        f"phase        {phase_said(row)}"
        + (f": {row['waiting']}" if row["waiting"] else ""),
        f"kind         {row['kind'] or '(unsaid)'}",
        f"always on    {'yes' if row['always_on'] else 'no'}",
        f"agentspec    {row['agent_spec_id'] or '(none)'}",
        f"environment  {row['environment'] or '(unsaid)'}",
        f"expires      {_expires(row['expired_at'], row['unmetered'])}",
    ]
    if row["agents"]:
        for agent in row["agents"]:
            lines.append(
                f"agent        {agent['agent_uid'] or '(no ULID)'}"
                + (f"  {agent['agent_spec_id']}" if agent["agent_spec_id"] else "")
                + (f"  as {agent['id']}" if agent["id"] else "")
            )
    else:
        lines.append(
            "agents       none recorded yet (an agent is recorded once a session opens on it)"
        )
    lines.append(f"sessions     {row['sessions']} on the runtime")
    for session in row["your_sessions"]:
        turns = int(session.get("turns") or 0)
        lines.append(
            f"             {session.get('address')}  {session.get('state')}  "
            f"{turns} turn{'s' if turns != 1 else ''}"
            + (f"  — {session['name']}" if session.get("name") else "")
        )
        if session.get("why"):
            # Why it is paused: a session its runtime's resume could not open
            # again says so here, never left looking as if it ran.
            lines.append(f"               paused: {session['why']}")
    pause = row["pause"]
    if pause:
        said = ", ".join(
            f"{key} {pause[key]}"
            for key in ("mode", "by", "at", "why", "failed")
            if pause.get(key)
        )
        lines.append(f"pause        {said or 'recorded'}")
    for line in lines:
        console.print(line, markup=False, highlight=False)


def _transition(
    verb: str,
    uid: Optional[str],
    *,
    body: Dict[str, Any],
    wanted: str,
    undone: str,
    wait: bool,
    timeout: float,
    as_json: bool,
    token: Optional[str],
    iam_url: Optional[str],
    runtimes_url: Optional[str],
) -> None:
    """A pause or a resume: asked of Runtimes, 202, then waited for when asked."""
    if not uid:
        _refuse(
            f"Name the runtime: agent runtimes {verb} <uid> (`agent runtimes ls` lists them)."
        )
        return
    try:
        client = _make_client(token=token, iam_url=iam_url, runtimes_url=runtimes_url)
        # The client logs what was refused; the refusal below says it once.
        said_by_client = logging.getLogger("agent_runtimes.runtimes.client")
        level = said_by_client.level
        said_by_client.setLevel(logging.CRITICAL)
        try:
            # A runtime's uid is its name on the cluster, lowercase; it may be typed uppercase.
            answer = getattr(client.runtimes, verb)(uid.lower(), **body)
        finally:
            said_by_client.setLevel(level)
        if not isinstance(answer, Mapping) or not answer.get("success", True):
            raise RuntimesRefused(
                f"Runtime {uid} was not {verb}d: {refusal_of(str((answer or {}).get('message') or ''))}"
            )
        phase = str(
            answer.get("phase") or ("pausing" if verb == "pause" else "resuming")
        )
        _say(f"Runtime {uid} is {phase}.")
        record: Dict[str, Any] = {}
        if wait:
            record = wait_for_phase(
                client,
                uid,
                wanted,
                undone=undone,
                timeout=timeout,
                said=phase,
                accepted=True,
            )
            phase = phase_of(record)
    except RuntimesRefused as refused:
        _refuse(refused)
        return
    # A light resume runs on a new pod, which has a uid of its own: the uid
    # asked stays its handle (`get`, `pause`, `rm` take it), and the
    # sessions keep their addresses, but the runtime lists under the new one.
    now = row_of(record)["uid"] if record else ""
    moved = bool(now) and now.lower() != uid.lower()
    if as_json:
        _print_json(
            {
                "uid": now if moved else uid,
                **({"resumed_from": uid} if moved else {}),
                "phase": phase,
                **({"mode": body["mode"]} if "mode" in body else {}),
                "message": str(answer.get("message") or ""),
                "pause": pause_of(record) if record else {},
            }
        )
        return
    if moved:
        console.print(
            f"Runtime {uid} is {phase}, as runtime {now}: {MOVED}", markup=False
        )
        return
    console.print(f"Runtime {uid} is {phase}.", markup=False)
    if verb == "resume" and not wait:
        console.print(
            f"A light resume runs it on a new pod, under a uid of its own: `agent runtimes get {uid}` says it once it runs.",
            markup=False,
        )


@app.command(name="pause")
def pause(
    uid: Optional[str] = typer.Argument(None, help="The runtime's uid."),
    criu: bool = typer.Option(
        False, "--criu", help="A CRIU checkpoint of the pod (mode criu); light unsaid."
    ),
    why: str = typer.Option("", "--why", help="Why, recorded with the pause."),
    wait: bool = typer.Option(
        False, "--wait", help="Wait until it is paused, a sentence per phase change."
    ),
    timeout: float = typer.Option(
        WAIT_SECONDS,
        "--timeout",
        help="How many seconds --wait waits before giving up.",
    ),
    as_json: bool = _json_option("the answer"),
    token: Optional[str] = _API_KEY,
    iam_url: Optional[str] = _IAM_URL,
    runtimes_url: Optional[str] = _RUNTIMES_URL,
) -> None:
    """Pause a runtime: every session on it paused, its pod removed, the uid kept.

    To pause one session and leave its agent running, with its other
    sessions: `agent sessions pause <address>`. The platform keeps its sessions' conversations while it has no pod; it
    is listed paused under the same uid until it is resumed or deleted.
    Every stop is a pause: leaving `agent`, the reservation running out,
    idleness and spent credits pause it too.
    """
    body: Dict[str, Any] = {"mode": "criu" if criu else "light"}
    if why:
        body["why"] = why
    _transition(
        "pause",
        uid,
        body=body,
        wanted="paused",
        undone="running",
        wait=wait,
        timeout=timeout,
        as_json=as_json,
        token=token,
        iam_url=iam_url,
        runtimes_url=runtimes_url,
    )


@app.command(name="resume")
def resume(
    uid: Optional[str] = typer.Argument(None, help="The paused runtime's uid."),
    wait: bool = typer.Option(
        False, "--wait", help="Wait until it runs again, a sentence per phase change."
    ),
    timeout: float = typer.Option(
        RESUME_WAIT_SECONDS,
        "--timeout",
        help="How many seconds --wait waits before giving up.",
    ),
    as_json: bool = _json_option("the answer"),
    token: Optional[str] = _API_KEY,
    iam_url: Optional[str] = _IAM_URL,
    runtimes_url: Optional[str] = _RUNTIMES_URL,
) -> None:
    """Resume a paused runtime, every session address kept, each session as it was.

    A new pod is assigned, its agents made again with their ULIDs and their
    conversations given back. The new pod runs under a uid of its own, said
    once it runs (--wait): the paused uid still names the runtime.
    """
    _transition(
        "resume",
        uid,
        body={},
        wanted="running",
        undone="paused",
        wait=wait,
        timeout=timeout,
        as_json=as_json,
        token=token,
        iam_url=iam_url,
        runtimes_url=runtimes_url,
    )


@app.command(name="say")
def say(
    uid: Optional[str] = typer.Argument(None, help="The runtime's uid."),
    line: Optional[str] = typer.Argument(None, help="What to say to its agent."),
    session: str = typer.Option(
        "",
        "--session",
        help="The session it is the next turn of (its ULID, or its address); a new session opens unsaid.",
    ),
    agent: str = typer.Option(
        "",
        "--agent",
        help="The agent, by its ULID or the id the runtime serves it under; the runtime's one agent unsaid.",
    ),
    name: str = typer.Option("", "--name", help="The new session's name."),
    timeout: float = typer.Option(
        600.0, "--timeout", help="How many seconds to wait for the answer."
    ),
    as_json: bool = _json_option("the turn"),
    token: Optional[str] = _API_KEY,
    iam_url: Optional[str] = _IAM_URL,
    runtimes_url: Optional[str] = _RUNTIMES_URL,
) -> None:
    """One turn with the agent of a running runtime, the answer printed.

    Without --session a new session opens on the line and its address is
    said; with it, the line is that session's next turn.
    """
    from agent_runtimes.sessions.addresses import NotAnAddress, parse_address
    from agent_runtimes.sessions.places import RuntimePlace
    from agent_runtimes.sessions.refused import SessionsRefused
    from agent_runtimes.utils.ulid import is_ulid

    if not uid:
        _refuse('Name the runtime and the line: agent runtimes say <uid> "<line>".')
        return
    if not (line or "").strip():
        _refuse(f'Say something: agent runtimes say {uid} "<line>".')
        return
    try:
        client = _make_client(token=token, iam_url=iam_url, runtimes_url=runtimes_url)
        record = record_of(client, uid)
        phase = phase_of(record)
        if phase != "running":
            if phase == "paused":
                raise RuntimesRefused(
                    f"Runtime {uid} is paused: `agent runtimes resume {uid} --wait` first."
                )
            if phase in IN_TRANSITION:
                raise RuntimesRefused(
                    f"Runtime {uid} is {phase}: `agent runtimes get {uid}` until it runs."
                )
            raise RuntimesRefused(f"Runtime {uid} is {phase}: nothing answers on it.")
        base = runtime_base(record)
        headers = _bearer(client)
        session_uid = ""
        if session:
            try:
                if ":" in session:
                    address = parse_address(session)
                    agent = agent or address.agent_uid
                    if agent.upper() != address.agent_uid:
                        raise RuntimesRefused(
                            f"Session {session} is not a session of agent {agent.upper()}."
                        )
                    session_uid = address.session_uid
                elif is_ulid(session.upper()):
                    session_uid = session.upper()
                else:
                    raise RuntimesRefused(
                        f"--session names a session by its ULID or its address, not {session!r}."
                    )
            except NotAnAddress as wrong:
                raise RuntimesRefused(str(wrong)) from None
        agent_uid = agent_uid_on(record, base, headers, agent)
        place = RuntimePlace(
            base=base, agent_uid=agent_uid, headers=headers, client=_clients["runtime"]
        )
        try:
            said = asyncio.run(
                place.say(
                    line or "", session_uid=session_uid, name=name, timeout=timeout
                )
            )
        except SessionsRefused as refused:
            raise RuntimesRefused(refused.reason) from None
    except RuntimesRefused as refused:
        _refuse(refused)
        return
    said = {"runtime": uid, "agent_uid": agent_uid, **said}
    if as_json:
        _print_json(said)
        if said["status"] in ("failed", "refused"):
            raise typer.Exit(1)
        return
    _say(f"Session {said['address']}" + ("." if session_uid else " opened."))
    if said["answer"]:
        console.print(said["answer"], markup=False, highlight=False)
    if said["status"] == "waiting":
        _say(said["failure_cause"])
    elif said["status"] in ("failed", "refused"):
        _refuse(said["failure_cause"] or "The turn failed.")


@app.command(name="rm")
def rm(
    uid: Optional[str] = typer.Argument(
        None, help="The runtime's uid, running or paused."
    ),
    as_json: bool = _json_option("the answer"),
    token: Optional[str] = _API_KEY,
    iam_url: Optional[str] = _IAM_URL,
    runtimes_url: Optional[str] = _RUNTIMES_URL,
) -> None:
    """Remove a runtime, running or paused: the only real end.

    Each open session ends first, its conversation kept as ended history
    (readable 30 days, never resumed), then the runtime is removed. To keep
    going later, pause it instead: agent runtimes pause.
    """
    if not uid:
        _refuse(
            "Name the runtime: agent runtimes rm <uid> (`agent runtimes ls` lists them)."
        )
        return
    try:
        client = _make_client(token=token, iam_url=iam_url, runtimes_url=runtimes_url)
        answer = client.runtimes.stop(uid)
        if not isinstance(answer, Mapping) or not answer.get("success", False):
            raise RuntimesRefused(
                f"Runtime {uid} was not deleted: {(answer or {}).get('message') or 'no answer'}."
            )
    except RuntimesRefused as refused:
        _refuse(refused)
        return
    if as_json:
        _print_json({"uid": uid, "deleted": True})
        return
    console.print(
        f"Deleted runtime {uid}: its conversations are kept as ended history "
        "(readable, never resumed).",
        markup=False,
    )


@app.command(name="update")
def update(
    uid: Optional[str] = typer.Argument(None, help="The runtime's uid."),
    capability: List[str] = typer.Option(
        [],
        "--capability",
        help="Capability to apply (repeatable). Replaces existing capabilities.",
    ),
    as_json: bool = _json_option("the answer"),
    token: Optional[str] = _API_KEY,
    iam_url: Optional[str] = _IAM_URL,
    runtimes_url: Optional[str] = _RUNTIMES_URL,
) -> None:
    """Update a runtime's capabilities."""
    if not uid:
        _refuse("Name the runtime: agent runtimes update <uid> --capability <c>.")
        return
    try:
        client = _make_client(token=token, iam_url=iam_url, runtimes_url=runtimes_url)
        if not client.update_runtime(uid, list(capability)):
            raise RuntimesRefused(f"Runtime {uid} was not updated.")
    except RuntimesRefused as refused:
        _refuse(refused)
        return
    except Exception as exc:  # noqa: BLE001 - said in a sentence
        _refuse(f"Runtime {uid} was not updated: {exc}")
        return
    if as_json:
        _print_json({"uid": uid, "capabilities": list(capability)})
        return
    console.print(
        f"Runtime {uid} updated"
        + (f": {', '.join(capability)}." if capability else "."),
        markup=False,
    )


# --- inspect and health: a runtime's sandbox, read through its ingress -----------------------


def _resolve_billing_entity_details(
    *,
    client: AgentClient,
    billing_entity_uid: str,
) -> dict[str, str]:
    """Resolve account metadata from IAM whoami/memberships payloads.

    When no explicit billing entity UID is provided by the runtime payload,
    fall back to the authenticated user profile from whoami.
    """

    resolved_token = str(client._get_api_key() or "").strip()
    if not resolved_token:
        return {"uid": billing_entity_uid} if billing_entity_uid else {}

    iam_base = str(client.urls.iam_url).rstrip("/")
    headers = {"Authorization": f"Bearer {resolved_token}"}

    try:
        whoami_response = requests.get(
            f"{iam_base}/api/iam/v1/whoami",
            headers=headers,
            timeout=10,
        )
    except Exception:
        whoami_response = None

    if whoami_response is not None and whoami_response.status_code == 200:
        payload = whoami_response.json()
        profile = payload.get("profile") or {}
        profile_uid = str(profile.get("uid") or "").strip()
        if profile_uid and (
            not billing_entity_uid or profile_uid == billing_entity_uid
        ):
            full_name = str(profile.get("name") or "").strip()
            if not full_name:
                first_name = str(profile.get("first_name") or "").strip()
                last_name = str(profile.get("last_name") or "").strip()
                full_name = " ".join(p for p in [first_name, last_name] if p)
            return {
                "uid": profile_uid,
                "handle": str(profile.get("handle") or "").strip(),
                "type": str(profile.get("type") or "user").strip() or "user",
                "name": full_name,
                "description": str(profile.get("description") or "").strip(),
            }

    try:
        memberships_response = requests.get(
            f"{iam_base}/api/iam/v1/memberships",
            headers=headers,
            timeout=10,
        )
    except Exception:
        memberships_response = None

    if memberships_response is not None and memberships_response.status_code == 200:
        memberships_payload = memberships_response.json()
        memberships = memberships_payload.get("memberships") or []
        for membership in memberships:
            uid = str((membership or {}).get("uid") or "").strip()
            if uid == billing_entity_uid:
                return {
                    "uid": billing_entity_uid,
                    "handle": str((membership or {}).get("handle") or "").strip(),
                    "type": str((membership or {}).get("type") or "").strip(),
                    "name": str((membership or {}).get("name") or "").strip(),
                    "description": str(
                        (membership or {}).get("description") or ""
                    ).strip(),
                }

    return {"uid": billing_entity_uid} if billing_entity_uid else {}


def _resolve_agentspec_label(runtime_payload: dict[str, Any]) -> str:
    """Best-effort extraction of agentspec identifier from runtime payload."""
    candidates = [
        runtime_payload.get("agent_spec_id"),
        runtime_payload.get("agentspec_id"),
        runtime_payload.get("agentSpecId"),
    ]
    for candidate in candidates:
        value = str(candidate or "").strip()
        if value:
            return value
    return "n/a"


def _billing_uid_label(
    *,
    billing_uid: str,
    authenticated_uid: str,
    rich: bool = False,
) -> str:
    """Human label for billing UID in text/raw outputs."""
    if billing_uid and authenticated_uid and billing_uid == authenticated_uid:
        return "[bold green]me[/bold green]" if rich else "me"
    return billing_uid or "n/a"


def _print_runtime_summary_panel(
    *,
    title: str,
    identifier: str,
    agentspec: str,
    url: str,
) -> None:
    """Render a compact runtime summary panel."""
    lines = [
        f"Identifier: {identifier}",
        f"Agentspec: {agentspec}",
        f"URL: {url}",
    ]
    console.print(
        Panel(
            "\n".join(lines),
            title=title,
            border_style="green",
        )
    )


@app.command(name="inspect")
def inspect_agent_runtime(
    agent: Optional[str] = typer.Option(
        None,
        "--agent",
        "-a",
        help="Agent identifier (pod name, uid, or given name). Defaults to first running runtime.",
    ),
    token: Optional[str] = typer.Option(
        None,
        "--api-key",
        help="API key (Bearer token for API requests).",
    ),
    iam_url: Optional[str] = typer.Option(
        None,
        "--iam-url",
        help="Datalayer IAM server URL",
    ),
    runtimes_url: Optional[str] = typer.Option(
        None,
        "--runtimes-url",
        help="Datalayer Runtimes server URL",
    ),
) -> None:
    """Inspect an agent runtime and list available code sandboxes."""
    try:
        client = _make_client(token=token, iam_url=iam_url, runtimes_url=runtimes_url)
        runtimes = client.list_runtimes()
        if not runtimes:
            console.print("[yellow]No running runtimes found.[/yellow]")
            raise typer.Exit(1)

        selected = None
        if agent:
            for candidate in runtimes:
                if agent in {candidate.runtime_name, candidate.uid, candidate.name}:
                    selected = candidate
                    break
            if selected is None:
                console.print(f"[red]Agent '{agent}' not found.[/red]")
                raise typer.Exit(1)
        else:
            selected = runtimes[0]

        runtime_name = selected.runtime_name or ""
        runtime_response = client.runtimes.get(runtime_name)
        runtime_payload = runtime_response.get("runtime") or {}
        ownership_payload = runtime_payload.get("ownership") or {}

        refreshed = client.get_runtime(runtime_name)
        endpoint = str(refreshed.ingress or "").rstrip("/")
        runtime_token = str(refreshed.jupyter_token or client._get_api_key() or "")
        if not endpoint:
            console.print("[red]Runtime has no ingress endpoint.[/red]")
            raise typer.Exit(1)

        billing_entity_uid = str(
            runtime_payload.get("billing_entity_uid")
            or ownership_payload.get("billing_entity_uid")
            or ""
        ).strip()
        billing_entity_handle = str(
            runtime_payload.get("billing_entity_handle")
            or ownership_payload.get("billing_entity_handle")
            or ""
        ).strip()
        billing_entity_kind = str(
            runtime_payload.get("billing_entity_kind")
            or ownership_payload.get("billing_entity_kind")
            or runtime_payload.get("billing_entity_type")
            or ownership_payload.get("billing_entity_type")
            or ""
        ).strip()

        account_details = _resolve_billing_entity_details(
            client=client,
            billing_entity_uid=billing_entity_uid,
        )
        authenticated_uid = str(
            _resolve_billing_entity_details(
                client=client,
                billing_entity_uid="",
            ).get("uid")
            or ""
        ).strip()
        billing_entity_uid = str(
            account_details.get("uid") or billing_entity_uid or ""
        ).strip()
        display_billing_uid = _billing_uid_label(
            billing_uid=billing_entity_uid,
            authenticated_uid=authenticated_uid,
            rich=True,
        )
        resolved_handle = str(
            account_details.get("handle") or billing_entity_handle or ""
        ).strip()
        resolved_kind = str(
            account_details.get("type") or billing_entity_kind or ""
        ).strip()
        resolved_name = str(account_details.get("name") or "").strip()
        resolved_description = str(account_details.get("description") or "").strip()

        kernel_endpoints = [f"{endpoint}/api/kernels"]
        if "/jupyter/server/" in endpoint:
            host_prefix, remainder = endpoint.split("/jupyter/server/", 1)
            path_parts = [part for part in remainder.split("/") if part]
            if path_parts:
                pool = path_parts[0]
                kernel_endpoints.append(
                    f"{host_prefix}/jupyter/server/{pool}/api/kernels"
                )
            kernel_endpoints.append(f"{host_prefix}/jupyter/api/kernels")
        kernel_endpoints.append(f"{endpoint}/jupyter/api/kernels")

        # Deduplicate while preserving order.
        deduped_kernel_endpoints: list[str] = []
        seen_endpoints: set[str] = set()
        for kernel_url in kernel_endpoints:
            if kernel_url not in seen_endpoints:
                seen_endpoints.add(kernel_url)
                deduped_kernel_endpoints.append(kernel_url)
        kernel_endpoints = deduped_kernel_endpoints

        kernels: list[Any] = []
        kernel_endpoint_used = ""
        kernel_lookup_error = ""
        for kernel_url in kernel_endpoints:
            try:
                response = fetch(kernel_url, token=runtime_token, timeout=15)
                payload = response.json() if response.content else []
                if isinstance(payload, list):
                    kernels = payload
                else:
                    kernels = []
                kernel_endpoint_used = kernel_url
                kernel_lookup_error = ""
                break
            except Exception as exc:
                kernel_lookup_error = str(exc)

        if not isinstance(kernels, list):
            kernels = []

        _print_runtime_summary_panel(
            title="Agent Runtime Inspection",
            identifier=str(
                refreshed.runtime_name or refreshed.uid or refreshed.name or ""
            ),
            agentspec=_resolve_agentspec_label(runtime_payload),
            url=endpoint,
        )

        summary = Table(title="Agent Runtime Inspection")
        summary.add_column("Field", style="cyan")
        summary.add_column("Value")
        summary.add_row("Runtime", str(refreshed.name or runtime_name))
        summary.add_row("Pod", str(runtime_name))
        summary.add_row("UID", str(refreshed.uid or ""))
        summary.add_row("Ingress", endpoint)
        summary.add_row("Billing Entity UID", display_billing_uid)
        if kernel_endpoint_used:
            summary.add_row("Kernels", str(len(kernels)))
            summary.add_row("Kernel API", kernel_endpoint_used)
        else:
            summary.add_row("Kernels", "unavailable")
            summary.add_row("Kernel API", "not exposed via ingress")
        console.print(summary)

        account_table = Table(title="Billing Entity")
        account_table.add_column("Field", style="cyan")
        account_table.add_column("Value")
        account_table.add_row("UID", display_billing_uid)
        account_table.add_row("Handle", resolved_handle or "n/a")
        account_table.add_row("Type", resolved_kind or "n/a")
        account_table.add_row("Name", resolved_name or "n/a")
        account_table.add_row("Description", resolved_description or "n/a")
        console.print(account_table)

        code_sandboxes_table = Table(title="Available Code Sandboxes")
        code_sandboxes_table.add_column("ID", style="green")
        code_sandboxes_table.add_column("Name")
        code_sandboxes_table.add_column("State")
        code_sandboxes_table.add_column("Connections")
        code_sandboxes_table.add_column("Last Activity")

        for kernel in kernels:
            code_sandboxes_table.add_row(
                str((kernel or {}).get("id") or ""),
                str((kernel or {}).get("name") or ""),
                str((kernel or {}).get("execution_state") or ""),
                str((kernel or {}).get("connections") or "0"),
                str((kernel or {}).get("last_activity") or ""),
            )

        if kernels:
            console.print(code_sandboxes_table)
        else:
            if kernel_lookup_error:
                console.print(
                    "[yellow]Kernel list unavailable (all probed endpoints failed).[/yellow]"
                )
                console.print("[dim]Probed endpoints:[/dim]")
                for kernel_url in kernel_endpoints:
                    console.print(f"[dim]- {kernel_url}[/dim]")
                console.print(f"[dim]Last error: {kernel_lookup_error}[/dim]")
            else:
                console.print("[yellow]No kernels returned by runtime API.[/yellow]")
    except typer.Exit:
        raise
    except Exception as exc:
        console.print(f"[red]Error inspecting agent runtime: {exc}[/red]")
        raise typer.Exit(1)


@app.command(name="health")
def health_agent_runtime(
    agent: Optional[str] = typer.Option(
        None,
        "--agent",
        "-a",
        help="Agent identifier (pod name, uid, or given name). Defaults to first running runtime.",
    ),
    token: Optional[str] = typer.Option(
        None,
        "--api-key",
        help="API key (Bearer token for API requests).",
    ),
    iam_url: Optional[str] = typer.Option(
        None,
        "--iam-url",
        help="Datalayer IAM server URL",
    ),
    runtimes_url: Optional[str] = typer.Option(
        None,
        "--runtimes-url",
        help="Datalayer Runtimes server URL",
    ),
) -> None:
    """Check agent runtime health by executing a probe on the sandbox."""
    try:
        client = _make_client(
            token=token,
            iam_url=iam_url,
            runtimes_url=runtimes_url,
        )
        runtimes = client.list_runtimes()
        if not runtimes:
            console.print("[yellow]No running runtimes found.[/yellow]")
            raise typer.Exit(1)

        selected = None
        if agent:
            for candidate in runtimes:
                if agent in {candidate.runtime_name, candidate.uid, candidate.name}:
                    selected = candidate
                    break
            if selected is None:
                console.print(f"[red]Agent '{agent}' not found.[/red]")
                raise typer.Exit(1)
        else:
            selected = runtimes[0]

        runtime_name = selected.runtime_name or selected.uid or selected.name or ""
        refreshed = client.get_runtime(runtime_name)
        health = client.check_runtime_health(
            runtime_name,
            api_key=token,
        )

        health_status = "alive" if bool(health.get("success")) else "unreachable"
        detail = str(health.get("message") or "health probe failed")
        probe_mode = str(health.get("probe_mode") or "n/a")

        table = Table(title="Agent Runtime Health")
        table.add_column("Field", style="cyan")
        table.add_column("Value")
        table.add_row("Runtime", str(refreshed.name or runtime_name))
        table.add_row("Pod", str(runtime_name))
        table.add_row("UID", str(refreshed.uid or ""))
        table.add_row("Ingress", str(refreshed.ingress or "n/a"))
        table.add_row("Probe", probe_mode)
        table.add_row("Status", health_status)
        table.add_row("Detail", detail)
        console.print(table)

        stdout_tail = str(health.get("stdout_tail") or "").strip()
        if stdout_tail:
            console.print(f"[dim]Probe stdout: {stdout_tail}[/dim]")

        if health_status != "alive":
            raise typer.Exit(1)
    except typer.Exit:
        raise
    except Exception as exc:
        console.print(f"[red]Error checking agent runtime health: {exc}[/red]")
        raise typer.Exit(1)
