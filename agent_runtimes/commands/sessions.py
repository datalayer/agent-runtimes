# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Sessions: `agent sessions …`.

With nothing else, `agent sessions` is `agent sessions ls`. `agent --resume`
alone is the picker (`pick_or_start`): your sessions in two groups, **On
this machine** and **On Datalayer**, one to choose and resume where it
lives, export, delete, fork or start over (`agent_runtimes.agent.picker`),
or a new session to start; without a terminal, the same two groups printed.

A session is addressed ``<AGENT_ULID>:<SESSION_ULID>``. One on this machine
is in the files of its agent (`LocalPlace`), acted on here with no runtime;
one on Datalayer is its runtime's while it runs (its routes, reached through
the runtime; `RuntimePlace`) and the platform's while it is paused (the
Operator's AgentSession objects, read through Runtimes with your token). The
verbs: ``ls``, ``show``, ``messages``, ``join``, ``new``, ``rename``,
``pause``, ``resume``, ``rm``, ``fork``, ``export``, ``import``. ``pause``
pauses one session on the runtime that runs it (its conversation given to
its agent's memory first): the agent, and its other sessions, run on;
``agent runtimes pause`` is the agent's own pause, every session with it.
The agent's owner lists every
person's sessions of it (``ls --everyone``), reads them (``messages``) and
posts in an open one as themselves (``join``); a paused or ended session is
read as Datalayer keeps it (ai-agents), each message with who wrote it. A
session is shared with the agent's collaborators (``share``), to read
(``view``) or to read and write in (``execute``); whoever it is shared with
lists it (``ls --shared``), reads it and, at ``execute``, joins it. ``--server <url>`` names a runtime to act on
directly (a local server, or one on Datalayer at its address).

Progress goes to standard error, the answers to standard output, as
``agent --prompt`` does; every refusal is a sentence, and the command exits
1 on it.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import threading
from pathlib import Path
from typing import (
    TYPE_CHECKING,
    Any,
    Callable,
    Dict,
    List,
    Mapping,
    Optional,
    Sequence,
    Tuple,
)

import typer
from rich.console import Console

if TYPE_CHECKING:
    from agent_teams.mentions.contract import Mentionable

app = typer.Typer(
    name="sessions",
    help=(
        "Your agent sessions, on this machine and on Datalayer, by address.\n\n"
        "With nothing else: `ls`, your sessions newest first, each by its address "
        "(`agent --resume` alone opens the picker; `agent --connect <agent>:<session>` "
        "goes on with an open one, `agent --resume <agent>:<session>` with a paused one). "
        "Else: ls, show, messages, join, share, board, wakeups, request, new, rename, pause, resume, rm, fork, export, import, each by a session's "
        "address <agent>:<session>."
    ),
    invoke_without_command=True,
    pretty_exceptions_show_locals=False,
)
console = Console(soft_wrap=True)
errors = Console(stderr=True, soft_wrap=True)


class SessionsRefused(RuntimeError):
    """What was refused, in a sentence."""


class RuntimeNotRunning(SessionsRefused):
    """A runtime of yours that is not running: it has no address to reach."""


class RuntimeGone(SessionsRefused):
    """A session's runtime that Datalayer has no more: nothing to resume."""


class SessionNotLive(SessionsRefused):
    """A session the Operator holds no more (ended, or never yours): no runtime answers for it."""


def _server_option() -> Any:
    return typer.Option(
        None,
        "--server",
        "-s",
        help="A runtime to act on directly, by its address (AGENT_RUNTIMES_URL when set).",
    )


def _agent_option() -> Any:
    return typer.Option(
        "",
        "--agent",
        help=(
            "The agent of yours another person's session is of, by its uid or name "
            "(looked for among your agents unsaid)."
        ),
    )


_clients: Dict[str, Any] = {"make": None}


def use_client(make: Any) -> None:
    """What reaches a runtime — ``(server) -> client`` with ``request(method, url, **kw)`` — for a test; ``None`` for httpx."""
    _clients["make"] = make


def _exit(refused: Exception) -> None:
    """Print a refusal's sentence as it was said, on standard error, and exit 1."""
    from rich.text import Text

    # A sentence is text, whatever brackets it holds: only the mark is styled.
    errors.print(Text.assemble(("✗", "red"), f" {refused}"), highlight=False)
    raise typer.Exit(1)


def _token() -> str:
    """The person's Datalayer token, or ``""`` signed out."""
    from agent_runtimes.agent.launch import make_client

    try:
        _, token = make_client()
    except Exception:  # noqa: BLE001 - signed out: the sessions of this machine only
        return ""
    return str(token or "")


# --- places -----------------------------------------------------------------------


def _headers(token: str) -> Dict[str, str]:
    if token:
        return {"Authorization": f"Bearer {token}"}
    from agent_runtimes.chat.runtime_auth import runtime_headers

    return runtime_headers()


def runtime_place(server: str, agent_uid: str, token: str) -> Any:
    """An agent's sessions on a runtime, through its routes."""
    from agent_runtimes.sessions.places import RuntimePlace

    base = (server or os.environ.get("AGENT_RUNTIMES_URL") or "").rstrip("/")
    if _clients["make"] is not None:
        return RuntimePlace(
            base="", agent_uid=agent_uid, client=_clients["make"](base), where="local"
        )
    if not base:
        raise SessionsRefused(
            "No runtime is named: say --server <url>, or set AGENT_RUNTIMES_URL."
        )
    where = "local" if "127.0.0.1" in base or "localhost" in base else "cloud"
    return RuntimePlace(
        base=base,
        agent_uid=agent_uid,
        headers=_headers(token),
        where=where,
        # Known for an agent shared with the caller, whom the runtime does not tell it.
        deployment_uid=_SHARED_DEPLOYMENTS.get(base, ""),
    )


def local_agent(agent: str) -> Tuple[str, str]:
    """The local agent ``agent`` names — an agentspec id, or an agent ULID of
    this machine — as ``(agent_spec_id, agent_uid)``.

    Raises
    ------
    SessionsRefused
        When no local agent is that.
    """
    from agent_runtimes.sessions.agents import kept_agent_uid, local_agent_uids
    from agent_runtimes.utils.ulid import is_ulid

    known = local_agent_uids()
    wanted = str(agent or "").strip()
    if is_ulid(wanted.upper()):
        for spec_id, agent_uid in known.items():
            if agent_uid == wanted.upper():
                return spec_id, agent_uid
        raise SessionsRefused(
            f"No agent {wanted.upper()} is on this machine: `agent sessions ls --local` lists those that are."
        )
    if not wanted:
        raise SessionsRefused("Name the agent: an agentspec id, or an agent's ULID.")
    return wanted, known.get(wanted) or kept_agent_uid(wanted)


def local_place(agent: str) -> Any:
    """The local place of the agent ``agent`` names (an agentspec id, or an agent ULID)."""
    from agent_runtimes.sessions.places import LocalPlace

    spec_id, agent_uid = local_agent(agent)
    return LocalPlace(agent_uid, agent_spec_id=spec_id)


def _runtime_of_cloud_session(
    token: str, session_uid: str
) -> Tuple[str, Dict[str, Any]]:
    """The runtime a cloud session runs on, as the Operator says it, and the session."""
    from agent_runtimes.agent.cloud_sessions import CloudSessionsRefused, live_session

    try:
        found = asyncio.run(live_session(token, session_uid))
    except CloudSessionsRefused as refused:
        raise SessionsRefused(str(refused)) from None
    if found is None:
        raise SessionNotLive(
            f"No session {session_uid} of yours is on Datalayer: `agent sessions ls --cloud` lists them."
        )
    runs_on = found.get("runs_on") or {}
    return str(runs_on.get("uid") or ""), found


def _says_404(said: str) -> bool:
    """Whether what the runtimes client said of a read is Runtimes' 404."""
    return "status=404" in said or "HTTP 404" in said


def _gone(runtime_uid: str) -> str:
    return (
        f"Runtime {runtime_uid} is not running now: Datalayer has no runtime "
        "of that uid any more."
    )


def _deployments_of(token: str, agent_uid: str) -> List[Dict[str, Any]]:
    """Your deployments of an agent, as ai-agents says them; none when they
    are not read. One read, asked only once something was refused.
    """
    from agent_runtimes.client.agent_client import AgentClient
    from agent_runtimes.commands.agent_list import _hosted_by

    try:
        records = _hosted_by(AgentClient(api_key=token)).records()
    except Exception:  # noqa: BLE001 - unknown is said as unknown
        return []
    return [
        deployment
        for deployment in records
        if str(deployment.get("agent_uid") or "").upper() == agent_uid.upper()
    ]


def _not_running_said(deployment: Mapping[str, Any]) -> str:
    """What a deployment's always-on record says when it does not run
    (``waiting: It has spent 100 of its 100 credits for today``), else ``""``.
    """
    record = deployment.get("always_on_record") or {}
    state = str(record.get("state") or "").strip()
    why = " ".join(str(record.get("why") or "").split()).rstrip(".")
    if state and state != "running":
        return f"{state}: {why}" if why else state
    return ""


def _why_not_running(token: str, agent_uid: str) -> str:
    """Why an agent of yours does not run now, as its always-on record says
    it (``waiting: It has spent 100 of its 100 credits for today``), or
    ``""`` when it is not known: read from your deployments, once, when a
    session's runtime was not reached.
    """
    for deployment in _deployments_of(token, agent_uid):
        said = _not_running_said(deployment)
        if said:
            return said
    return ""


def deployed_not_running(token: str, agent_uid: str) -> str:
    """What to say of an agent of yours that is deployed and that no runtime
    runs, with the command that starts it; ``""`` for an agent that is not
    deployed, or signed out. Read from your deployments, once, when an agent
    was not found running.

    A deployment that is not always-on has no runtime of its own: nothing in
    a terminal starts it but keeping it always-on.
    """
    if not token:
        return ""
    uid = agent_uid.upper()
    for deployment in _deployments_of(token, uid):
        if deployment.get("state") == "paused":
            return (
                f"Agent {uid} is deployed and paused: `agent specs deploy {uid}` "
                "resumes it."
            )
        said = _not_running_said(deployment)
        if said and said != "off":
            return (
                f"Agent {uid} is always-on and does not run now ({said}): "
                f"`agent get {uid}` says its state."
            )
        return (
            f"Agent {uid} is deployed and not always-on: no runtime runs it now. "
            f"`agent specs deploy {uid} --always-on` keeps it on a runtime of its "
            "own, within its spend limit; then open a session on it."
        )
    return ""


def deployed_slug(token: str, agent_uid: str) -> str:
    """The slug of a deployed agent of yours that a runtime runs now, which its
    address names; ``""`` for an agent that is not deployed, or not running
    (`deployed_not_running` says why). One read.
    """
    for deployment in _deployments_of(token, agent_uid):
        record = deployment.get("always_on_record") or {}
        if deployment.get("state") == "live" and record.get("state") == "running":
            return str(deployment.get("slug") or "")
    return ""


def _runtime_base_of(token: str, runtime_uid: str) -> str:
    """Where a runtime on Datalayer serves its own routes, read from Runtimes
    (``GET /api/runtimes/v1/runtimes/{uid}``, its ingress) with the person's token.

    Raises
    ------
    RuntimeNotRunning
        It has no address (not running).
    RuntimeGone
        Runtimes has no such runtime (it answered 404): said in a sentence,
        without the answer's body.
    SessionsRefused
        When Runtimes does not answer it.
    """
    import logging

    from agent_runtimes.client.agent_client import (
        AgentClient,
        build_agent_runtimes_base_url,
    )

    # The client logs what it could not read; the refusal below says it once.
    said_by_client = logging.getLogger("agent_runtimes.runtimes.client")
    level = said_by_client.level
    said_by_client.setLevel(logging.CRITICAL)
    try:
        answer = AgentClient(api_key=token).runtimes.get(runtime_uid)
    except Exception as error:  # noqa: BLE001 - said in a sentence
        if _says_404(str(error)):
            raise RuntimeGone(_gone(runtime_uid)) from None
        raise SessionsRefused(
            f"Runtime {runtime_uid} could not be read: {error}"
        ) from None
    finally:
        said_by_client.setLevel(level)
    if not answer.get("success", True) or not isinstance(answer.get("runtime"), dict):
        if _says_404(str(answer.get("message") or "")):
            raise RuntimeGone(_gone(runtime_uid))
        raise SessionsRefused(
            f"Runtime {runtime_uid} could not be read: {answer.get('message') or 'no answer'}."
        )
    record = answer["runtime"]
    ingress = str(record.get("ingress") or "").strip()
    if not ingress:
        raise RuntimeNotRunning(
            f"Runtime {runtime_uid} has no address while it is {record.get('phase') or 'not running'}: "
            f"`agent runtimes resume {runtime_uid} --wait` brings it back."
        )
    return build_agent_runtimes_base_url(ingress).rstrip("/")


def _session_runtime_base(
    token: str, runtime_uid: str, found: Dict[str, Any], address: str
) -> str:
    """Where the runtime that holds a cloud session of yours is reached: your
    runtime at its own address; an agent shared with you, whose runtime is
    its owner's, at the agent's address (https://<slug>.agent.datalayer.ai),
    as `agent ask` reaches it — open or paused, the runtime holds it.

    Raises
    ------
    RuntimeNotRunning
        Your runtime, not running.
    SessionsRefused
        Not your runtime, and no agent shared with you serves it: said
        without naming that runtime, which is not yours to resume.
    """
    from agent_runtimes.agent.paused import WEB_SESSIONS

    try:
        return _runtime_base_of(token, runtime_uid)
    except RuntimeNotRunning:
        raise
    except SessionsRefused:
        # Its runtime is gone (the agent relaunched or redeployed onto another):
        # a runtime of yours that runs the same agent holds it now, as the web's
        # Resume finds it; else the address of an agent shared with you.
        deployment_uid = str(found.get("deployment_uid") or "")
        base = _running_runtime_of_agent(
            token, address.partition(":")[0], deployment_uid
        ) or _shared_address_of(token, deployment_uid)
        if not base:
            raise SessionsRefused(
                f"Session {address} is {found.get('state') or 'kept'} on Datalayer, on a runtime "
                "that is not yours, and no agent shared with you serves it now: "
                f"read it on its page at {WEB_SESSIONS}."
            ) from None
        return base


def place_of_address(
    address: str, *, server: Optional[str] = None, token: str = "", cloud: bool = False
) -> Any:
    """The place a session address is acted on: a runtime named with
    ``--server``; else the local agent's files when the agent is one of this
    machine's (unless ``cloud`` says the address is Datalayer's); else, signed
    in, the runtime that runs it on Datalayer, reached at its own address with
    your token.

    Raises
    ------
    SessionsRefused
        For an address that is none, an agent nowhere, a paused cloud session
        (resumed first, or acted on from its web page).
    """
    from agent_runtimes.agent.paused import WEB_SESSIONS
    from agent_runtimes.sessions.addresses import NotAnAddress, parse_address
    from agent_runtimes.sessions.agents import local_agent_uids

    try:
        parsed = parse_address(address)
    except NotAnAddress as wrong:
        raise SessionsRefused(str(wrong)) from None
    if _on_a_runtime(server):
        return runtime_place(server or "", parsed.agent_uid, token)
    if not cloud and parsed.agent_uid in set(local_agent_uids().values()):
        return local_place(parsed.agent_uid)
    if not token:
        raise SessionsRefused(
            f"Agent {parsed.agent_uid} is not on this machine, and you are not signed in: "
            "`datalayer sign in` reaches your sessions on Datalayer."
        )
    runtime_uid, found = _runtime_of_cloud_session(token, parsed.session_uid)
    if not runtime_uid:
        raise SessionsRefused(
            f"Session {address} is paused on Datalayer, with no runtime holding it: "
            f"`agent --resume {address}` resumes it, or act on it on its page at {WEB_SESSIONS}."
        )
    try:
        # Open or paused, the runtime that holds it answers for it.
        base = _session_runtime_base(token, runtime_uid, found, address)
    except RuntimeNotRunning:
        if found.get("state") == "open":
            raise
        raise SessionsRefused(
            f"Session {address} is paused on Datalayer, with no runtime running it: resume its runtime "
            f"(`agent runtimes resume {runtime_uid} --wait`, or `agent --resume {address}`) "
            f"and act on it there, or on its page at {WEB_SESSIONS}."
        ) from None
    return runtime_place(base, parsed.agent_uid, token)


def _running_runtime_of_agent(token: str, agent_uid: str, deployment_uid: str) -> str:
    """Where a running runtime of yours that runs the agent ``agent_uid`` for
    the deployment ``deployment_uid`` (``""``: a runtime of no deployment)
    serves its routes, or ``""`` when none of yours does (or they cannot be
    listed): ``GET /api/runtimes/v1/runtimes``, the first with an address.
    """
    import logging

    from agent_runtimes.client.agent_client import (
        AgentClient,
        build_agent_runtimes_base_url,
    )

    wanted = agent_uid.strip().upper()
    if not wanted:
        return ""
    said_by_client = logging.getLogger("agent_runtimes.runtimes.client")
    level = said_by_client.level
    said_by_client.setLevel(logging.CRITICAL)
    try:
        answer = AgentClient(api_key=token).runtimes.list()
    except Exception:  # noqa: BLE001 - none found is what is said
        return ""
    finally:
        said_by_client.setLevel(level)
    if not isinstance(answer, dict) or not answer.get("success", True):
        return ""
    for record in answer.get("runtimes") or []:
        if not isinstance(record, dict):
            continue
        ingress = str(record.get("ingress") or "").strip()
        if (
            ingress
            and str(record.get("agent_uid") or "").upper() == wanted
            and str(record.get("deployment_uid") or "") == deployment_uid
        ):
            return build_agent_runtimes_base_url(ingress).rstrip("/")
    return ""


def _shared_runtime_base(token: str, slug: str, address: str) -> str:
    """Where somebody a session is shared with reaches its agent for it: the
    runtime ai-agents names for that session (``GET …/deployments/at/{slug}
    ?session=<address>``, as the agent's page asks), so an agent deployed
    without its four addresses is reached all the same. The address
    (https://<slug>.agent.datalayer.ai) when ai-agents names no runtime (a
    collaborator who only reads it).

    Raises
    ------
    SessionsRefused
        ai-agents refused them, in its sentence.
    """
    import httpx

    from agent_runtimes.agent.cloud_sessions import (
        _TRANSPORT,
        CloudSessionsRefused,
        _ai_agents_url,
    )
    from agent_runtimes.agents.hosted import addresses_of

    try:
        with httpx.Client(
            headers={"Authorization": f"Bearer {token}"},
            timeout=20.0,
            transport=_TRANSPORT,
        ) as http:
            answered = http.get(
                f"{_ai_agents_url()}/api/ai-agents/v1/agents/deployments/at/{slug}",
                params={"session": address},
            )
    except (CloudSessionsRefused, httpx.HTTPError):
        return addresses_of(slug)["agent"]
    try:
        body = answered.json() if answered.content else {}
    except ValueError:
        body = {}
    body = body if isinstance(body, dict) else {}
    if answered.status_code >= 300:
        raise SessionsRefused(
            str(body.get("detail") or "")
            or f"Session {address} cannot be reached ({answered.status_code})."
        )
    url = str((body.get("runtime") or {}).get("url") or "")
    return url.rstrip("/") if url else addresses_of(slug)["agent"]


def _shared_address_of(token: str, deployment_uid: str) -> str:
    """The address of an agent shared with you that serves the deployment
    ``deployment_uid`` (https://<slug>.agent.datalayer.ai), or ``""`` when
    none of those shared with you does.
    """
    import httpx

    from agent_runtimes.agent.cloud_sessions import (
        _TRANSPORT,
        CloudSessionsRefused,
        _ai_agents_url,
    )
    from agent_runtimes.agents.hosted import (
        HostedRefused,
        addresses_of,
        shared_slug_of,
    )

    if not deployment_uid:
        return ""
    try:
        with httpx.Client(
            headers={"Authorization": f"Bearer {token}"},
            timeout=20.0,
            transport=_TRANSPORT,
        ) as http:
            slug = shared_slug_of(http, _ai_agents_url(), deployment_uid)
    except (HostedRefused, CloudSessionsRefused, httpx.HTTPError):
        return ""
    return addresses_of(slug)["agent"] if slug else ""


def kept_cloud_session(
    address: str, *, server: Optional[str] = None, token: str = "", cloud: bool = False
) -> Optional[Dict[str, Any]]:
    """A session on Datalayer that no runtime runs now (paused with its
    runtime), as the Operator keeps it: its address, state, name, turns,
    the runtime it is paused under, and how to resume it (``resume``). What
    `agent sessions show` reads of it: nothing is acted on, so nothing has
    to run. ``None`` when the address is read at a place instead (a runtime
    named with ``--server``, this machine's files, an open cloud session, or
    signed out), as `place_of_address` decides it.

    Raises
    ------
    SessionsRefused
        For an address that is none, or a session Datalayer has none of.
    """
    from agent_runtimes.sessions.addresses import NotAnAddress, parse_address
    from agent_runtimes.sessions.agents import local_agent_uids

    try:
        parsed = parse_address(address)
    except NotAnAddress as wrong:
        raise SessionsRefused(str(wrong)) from None
    if _on_a_runtime(server) or not token:
        return None
    if not cloud and parsed.agent_uid in set(local_agent_uids().values()):
        return None
    runtime_uid, found = _runtime_of_cloud_session(token, parsed.session_uid)
    if runtime_uid and found.get("state") == "open":
        return None
    if not runtime_uid:
        return {
            **found,
            "opened_at": found.get("started_at"),
            "resume": _go_on(str(found.get("state") or ""), address),
        }
    try:
        # A runtime holds it, open or paused: it is read there.
        _session_runtime_base(token, runtime_uid, found, address)
    except RuntimeNotRunning:
        return {
            **found,
            "opened_at": found.get("started_at"),
            "resume": f"agent runtimes resume {runtime_uid} --wait",
        }
    except SessionsRefused:
        # Another person's runtime, which you do not resume: nothing to name.
        return {**found, "opened_at": found.get("started_at")}
    return None


def _place_of_row(row: Any, token: str) -> Any:
    """The place a listed session is acted on."""
    return place_of_address(row.session_address, token=token)


def _on_a_runtime(server: Optional[str]) -> bool:
    """Whether the verbs act on a runtime (named, in the environment, or a test's client)."""
    return bool(
        server or os.environ.get("AGENT_RUNTIMES_URL") or _clients["make"] is not None
    )


def runtime_agent_uid(server: Optional[str], agent: str, token: str) -> str:
    """The ULID of an agent on a runtime, given its ULID or its agentspec id
    (asked of the runtime's ``GET /api/v1/runtime-agents``).

    Raises
    ------
    SessionsRefused
        When the runtime serves no such agent, or does not answer.
    """
    from agent_runtimes.sessions.remote import (
        AgentNotFound,
        agent_uid_at,
        agent_uid_of_listing,
    )
    from agent_runtimes.utils.ulid import is_ulid

    if not agent:
        raise SessionsRefused("Name the agent: --agent <ulid|agentspec>.")
    if is_ulid(agent.upper()):
        return agent.upper()
    base = (server or os.environ.get("AGENT_RUNTIMES_URL") or "").rstrip("/")
    try:
        if _clients["make"] is not None:
            listing = (
                _clients["make"](base).request("GET", "/api/v1/runtime-agents").json()
            )
            found = agent_uid_of_listing(listing.get("agents"), agent)
            if not found:
                raise AgentNotFound(
                    f"The runtime serves no agent {agent!r} with sessions."
                )
            return found
        return agent_uid_at(base, agent, headers=_headers(token))
    except AgentNotFound as missing:
        raise SessionsRefused(str(missing)) from None


def _run(coro: Any) -> Any:
    from agent_runtimes.sessions.refused import SessionsRefused as Refused

    try:
        return asyncio.run(coro)
    except Refused as refused:
        raise SessionsRefused(refused.reason) from None


#: Whether a line to the approvals that could not be opened is said (a test says nothing of it).
HOLDS_UNHEARD_SAID = True


def hold_line(entry: Any) -> str:
    """What `agent sessions join --say` says of a call that came to wait in the session, with what decides it."""
    tool = entry.tool or "A call"
    if entry.settles:
        return f"{tool} waits on your approval: agent approvals approve {entry.uid}"
    return f"{tool} waits on {entry.waits_on}: agent approvals show {entry.uid}"


async def say_hearing_holds(
    place: Any, text: str, session_uid: str, token: Optional[str]
) -> Dict[str, Any]:
    """Post one line (`Place.say`) and, on a cloud runtime, say each call
    that comes to wait in the session while the turn runs.

    The calls are heard on the person's live line to ai-agents, pushed (the
    one `agent approvals watch` follows), opened beside the post and closed
    with it: a turn that holds a call says so at once on standard error,
    where the person otherwise reads nothing until the turn ends. A local
    session has no such line. A line that cannot be opened is said once and
    the post goes on.
    """
    from agent_runtimes.sessions.places import RuntimePlace

    posted = asyncio.create_task(place.say(text, session_uid=session_uid))
    if not isinstance(place, RuntimePlace):
        return dict(await posted)
    from agent_runtimes.commands import tool_approvals

    said: set[str] = set()

    def emit(event: str, what: Any, became: Any) -> None:
        if event != "waiting" or what.uid in said:
            return
        if what.session not in (session_uid, place.address_of(session_uid)):
            return
        said.add(what.uid)
        errors.print(hold_line(what), markup=False, highlight=False)
        errors.file.flush()

    stop = asyncio.Event()
    feed = None
    heard: Optional["asyncio.Task[None]"] = None
    try:
        client, feed = holds_line(token)
        heard = asyncio.create_task(tool_approvals.watch(client, feed, emit, stop=stop))
    except tool_approvals.ApprovalsError as unheard:
        if HOLDS_UNHEARD_SAID:
            errors.print(
                f"Calls that come to wait are not said here ({unheard}): `agent approvals ls` lists them.",
                markup=False,
                highlight=False,
            )
    try:
        return dict(await posted)
    finally:
        stop.set()
        if heard is not None:
            heard.cancel()
            await asyncio.gather(heard, return_exceptions=True)
        if feed is not None:
            await feed.close()


def holds_line(token: Optional[str]) -> Tuple[Any, Any]:
    """The person's approvals at ai-agents and their live line to them, not yet opened."""
    from agent_runtimes.commands import tool_approvals
    from agent_runtimes.commands.approvals_feed import ApprovalsFeed

    client = tool_approvals._client(token, None)
    return client, ApprovalsFeed(client.base_url, client.token)


def _cloud(coro: Any) -> Any:
    """Run a read of Datalayer's sessions (`agent_runtimes.agent.cloud_sessions`), its refusal said."""
    from agent_runtimes.agent.cloud_sessions import CloudSessionsRefused

    try:
        return asyncio.run(coro)
    except CloudSessionsRefused as refused:
        raise SessionsRefused(str(refused)) from None


# --- everyone's sessions, the kept ones, a joined one ------------------------------


def _owned_agents(token: str) -> List[Dict[str, Any]]:
    """Your agents on Datalayer, as `agent ls` reads them (the Operator's, yours alone).

    Raises
    ------
    SessionsRefused
        When they cannot be listed.
    """
    from agent_runtimes.client.agent_client import AgentClient
    from agent_runtimes.commands.agent_list import own_agents

    try:
        return own_agents(AgentClient(api_key=token).list_agents())
    except Exception as error:  # noqa: BLE001 - said in a sentence
        reason = getattr(error, "reason", "") or str(error)
        raise SessionsRefused(
            f"Your agents on Datalayer could not be listed: {reason}"
        ) from None


def agentspec_uid_of(agent: str, token: str) -> str:
    """The agent everyone's sessions are listed of, as Datalayer records it:
    one of your agents by its uid or its name (`agent ls`), as itself when
    it says a kind (``agent:<agentspec>``), else a runtime's own agent by its
    agentspec id (``agent:<agentspec>``).

    Raises
    ------
    SessionsRefused
        For no agent named, or your agents not listed.
    """
    from agent_runtimes.agents.session_kinds import agentspec_uid_of_runtime_agent
    from agent_runtimes.utils.ulid import is_ulid

    said = str(agent or "").strip()
    if not said:
        raise SessionsRefused(
            "Everyone's sessions are one agent's: name it with --agent <uid|name>."
        )
    if is_ulid(said.upper()):
        return said.upper()
    if ":" in said:
        return said
    for one in _owned_agents(token):
        if str(one.get("name") or "") == said and one.get("uid"):
            return str(one["uid"]).upper()
    return agentspec_uid_of_runtime_agent(said)


def _said_of(face: Any, uid: Any) -> str:
    """Somebody ai-agents named (`face`), as a chat says them; their uid when nobody knows them."""
    from agent_runtimes.chat.session_commands import face_said

    return face_said(face) if isinstance(face, dict) else str(uid or "")


class NamedPrincipals:
    """Who a sharing answer names, as its ``names`` (ai-agents: one IAM request and one read of
    Solr) says them: `name_of` as `People.name_of` is asked, the people the caller knows else.
    """

    def __init__(self, names: Mapping[str, Any], people: Any = None) -> None:
        self.names = dict(names or {})
        self.people = people

    def name_of(self, kind: str, uid: str) -> str:
        face = self.names.get(uid)
        if isinstance(face, dict) and (face.get("name") or face.get("handle")):
            from agent_runtimes.chat.session_commands import face_said

            return face_said(face, kind)
        return self.people.name_of(kind, uid) if self.people is not None else uid


def whose_row(row: Dict[str, Any], agent_uid: str = "") -> Dict[str, Any]:
    """A row of everyone's sessions as `ls --everyone` says it: its address,
    whose it is (``owner_uid``, ``yours``), whether you join it (another
    person's open one; the runtime says it of those it holds), its state,
    mode, turns and name.
    """
    yours = bool(row.get("yours"))
    state = str(row.get("state") or "")
    uid = str(row.get("session_uid") or row.get("uid") or "")
    return {
        "address": str(row.get("address") or (f"{agent_uid}:{uid}" if uid else "")),
        "owner_uid": str(row.get("owner_uid") or ""),
        "yours": yours,
        "joinable": state != "ended"
        and bool(
            row["joinable"] if "joinable" in row else not yours and state == "open"
        ),
        "state": state,
        "mode": str(row.get("mode") or ""),
        "turns": int(row.get("turns") or 0),
        "name": str(row.get("name") or ""),
        "runs_on": dict(row.get("runs_on") or {}),
        **(
            {
                "shared": True,
                "shared_by_uid": str(row.get("shared_by_uid") or ""),
                "shared_by": _said_of(row.get("shared_by"), row.get("shared_by_uid")),
                "owner": _said_of(row.get("owner"), row.get("owner_uid")),
                "shared_level": str(row.get("shared_level") or ""),
            }
            if row.get("shared")
            else {}
        ),
    }


#: What each level a session is shared at lets somebody do, in a word.
SHARED_LEVELS = {"view": "read", "execute": "read and write"}

#: Said to somebody a session is shared with to read, who would post in it.
SHARED_TO_READ = (
    "Session {address} is shared with you to read: you post nothing in it. "
    "Its person or the agent's owner shares it with you to write in "
    "(`agent sessions share {address} --user <you> --level execute`)."
)


def level_said(level: Any) -> str:
    """A level a session is shared at, in words: ``read`` or ``read and write``."""
    return SHARED_LEVELS.get(str(level or ""), "(unsaid)")


def shared_rows(agent: str = "") -> List[Dict[str, Any]]:
    """The sessions other people shared with you on Datalayer, each with
    whose it is, who shared it and what you do in it (``shared_level``);
    one agent's with ``agent`` (its ULID).

    Raises
    ------
    SessionsRefused
        Signed out, or ai-agents does not answer.
    """
    from agent_runtimes.agent.cloud_sessions import shared_sessions
    from agent_runtimes.utils.ulid import is_ulid

    token = _token()
    if not token:
        raise SessionsRefused(
            "The sessions shared with you on Datalayer are read signed in: `datalayer sign in`."
        )
    if agent and not is_ulid(agent.upper()):
        raise SessionsRefused(
            "The sessions shared with you are narrowed to one agent by its ULID: --agent <ULID>."
        )
    return [whose_row(row) for row in _cloud(shared_sessions(token, agent.upper()))]


def everyones_rows(agent: str, server: Optional[str]) -> List[Dict[str, Any]]:
    """Every person's sessions of an agent you own: from the runtime
    ``--server`` names (``GET …/sessions?everyone=true``), else as Datalayer
    lists them (ai-agents, open, paused and ended).

    Raises
    ------
    SessionsRefused
        Not the agent's owner (the server's sentence), signed out, or no answer.
    """
    from agent_runtimes.agent.cloud_sessions import everyones_sessions
    from agent_runtimes.sessions.refused import SessionsRefused as Refused

    if not agent:
        raise SessionsRefused(
            "Everyone's sessions are one agent's: name it with --agent <uid|name>."
        )
    token = _token()
    mine = f"`agent sessions ls --agent {agent}` lists yours."
    if _on_a_runtime(server):
        agent_uid = runtime_agent_uid(server, agent, token)
        try:
            rows = asyncio.run(
                runtime_place(server or "", agent_uid, token).list(everyone=True)
            )
        except Refused as refused:
            if refused.status == 403:
                raise SessionsRefused(f"{refused.reason} {mine}") from None
            raise SessionsRefused(refused.reason) from None
        return [whose_row(row, agent_uid) for row in rows]
    if not token:
        raise SessionsRefused(
            "Everyone's sessions on Datalayer are read signed in: `datalayer sign in`."
        )
    try:
        rows = _cloud(everyones_sessions(token, agentspec_uid_of(agent, token)))
    except SessionsRefused as refused:
        if "owner" in str(refused):
            raise SessionsRefused(f"{refused} {mine}") from None
        raise
    return [whose_row(row) for row in rows]


def print_whose_table(rows: List[Dict[str, Any]]) -> None:
    """Print everyone's sessions as a markdown table: address, whose, state, joinable, turns, name;
    of those shared with you, who shared each and what you do in it.
    """
    from agent_runtimes.commands.runtimes import _markdown_table

    shared = any(row.get("shared") for row in rows)
    cells = [
        (
            row["address"],
            "you"
            if row["yours"]
            else row.get("owner") or row["owner_uid"] or "(unsaid)",
            *(
                (
                    row.get("shared_by") or row.get("shared_by_uid") or "(unsaid)",
                    level_said(row.get("shared_level")),
                )
                if shared
                else ()
            ),
            row["state"],
            row["mode"],
            "yes" if row["joinable"] else "",
            str(row["turns"]),
            row["name"],
        )
        for row in rows
    ]
    names = (
        "Address",
        "Whose",
        *(("Shared by", "You") if shared else ()),
        "State",
        "Mode",
        "Joinable",
        "Turns",
        "Name",
    )
    for line in _markdown_table(names, cells):
        console.print(line, markup=False, highlight=False)


def ended_rows(agent: str) -> List[Dict[str, Any]]:
    """Your ended sessions on Datalayer, whose conversations are kept, in
    the shape the listings read; one agent's with ``agent`` (its ULID or
    its agentspec id).

    Raises
    ------
    SessionsRefused
        Signed out, or ai-agents does not answer.
    """
    from agent_runtimes.agent.cloud_sessions import ended_sessions
    from agent_runtimes.utils.ulid import is_ulid

    token = _token()
    if not token:
        raise SessionsRefused(
            "Your ended sessions on Datalayer are read signed in: `datalayer sign in`."
        )
    by_uid = agent.upper() if agent and is_ulid(agent.upper()) else ""
    rows = _cloud(ended_sessions(token, by_uid))
    return [
        {
            "address": str(row.get("address") or ""),
            "uid": str(row.get("session_uid") or row.get("uid") or ""),
            "agent_uid": str(row.get("agent_uid") or ""),
            "locality": "cloud",
            "state": "ended",
            "agent": str(row.get("agent_spec_id") or row.get("agent") or ""),
            "turns": int(row.get("turns") or 0),
            "name": str(row.get("name") or ""),
            "mode": str(row.get("mode") or ""),
            "started_at": str(row.get("ended_at") or ""),
            "ended_at": str(row.get("ended_at") or ""),
            "why": str(row.get("why") or ""),
            "runs_on": {},
            "where": "cloud",
        }
        for row in rows
        if not agent
        or by_uid
        or agent in (row.get("agent_spec_id"), row.get("agentspec_uid"))
    ]


def others_session(
    token: str, address: str, agent: str = ""
) -> Optional[Dict[str, Any]]:
    """Another person's session you may read and post in, as its listing
    says it: one of an agent you own (everyone's listing of the agent
    ``agent`` names, else looked for among your agents on Datalayer), else
    one shared with you. ``None`` when it is neither.

    Raises
    ------
    SessionsRefused
        For the agent named, when its listing is refused (not yours).
    """
    from agent_runtimes.agent.cloud_sessions import (
        everyones_sessions,
        shared_sessions,
    )
    from agent_runtimes.sessions.addresses import parse_address

    parsed = parse_address(address)
    specs = (
        [agentspec_uid_of(agent, token)]
        if agent
        else [str(one["uid"]).upper() for one in _owned_agents(token) if one.get("uid")]
    )
    for spec in specs:
        try:
            rows = _cloud(everyones_sessions(token, spec, agent_uid=parsed.agent_uid))
        except SessionsRefused:
            if agent:
                raise
            continue
        for row in rows:
            if str(row.get("address") or "").upper() == str(parsed).upper():
                return row
    if agent:
        return None
    try:
        shared = _cloud(shared_sessions(token, parsed.agent_uid))
    except SessionsRefused:
        return None
    for row in shared:
        if str(row.get("address") or "").upper() == str(parsed).upper():
            return row
    return None


def reached_session(
    address: str,
    *,
    server: Optional[str] = None,
    token: str = "",
    cloud: bool = False,
    agent: str = "",
    live: bool = False,
) -> Tuple[Any, Optional[Dict[str, Any]]]:
    """Where a session is read: ``(place, None)`` at a place (a runtime, or
    this machine's files), as `place_of_address` finds it, else, signed in
    on Datalayer, ``(None, kept)`` with the conversation Datalayer keeps of
    it (paused with its runtime, or ended; another person's for the agent's
    owner, read only), or ``(place, None)`` at the runtime that holds another
    person's open or paused session of an agent you own. ``live`` looks for
    the runtime first (to post in it), the kept conversation after.

    Raises
    ------
    SessionsRefused
        For an address that is none, or a session found nowhere.
    """
    from agent_runtimes.agent.cloud_sessions import kept_conversation
    from agent_runtimes.sessions.addresses import NotAnAddress, parse_address

    try:
        parsed = parse_address(address)
    except NotAnAddress as wrong:
        raise SessionsRefused(str(wrong)) from None
    try:
        return place_of_address(address, server=server, token=token, cloud=cloud), None
    except SessionsRefused as refused:
        if _on_a_runtime(server) or not token:
            raise
        why = refused
    not_running: List[SessionsRefused] = []

    def kept() -> Tuple[Any, Optional[Dict[str, Any]]]:
        conversation = _cloud(kept_conversation(token, str(parsed)))
        return (None, conversation) if conversation is not None else (None, None)

    def running() -> Tuple[Any, Optional[Dict[str, Any]]]:
        row = others_session(token, str(parsed), agent)
        runs_on = (row or {}).get("runs_on") or {}
        # Open or paused, the runtime that holds it answers for it.
        if (
            row
            and row.get("state") in ("open", "paused")
            and runs_on.get("kind") == "runtime"
        ):
            slug = str(row.get("agent_slug") or "")
            if row.get("shared") and slug:
                # Somebody it is shared with is told where its agent runs for
                # that session, whether or not it answers at its addresses.
                base = _shared_runtime_base(token, slug, str(parsed))
            else:
                try:
                    base = _runtime_base_of(token, str(runs_on.get("uid") or ""))
                except (RuntimeNotRunning, RuntimeGone):
                    # Said in a sentence when Datalayer keeps nothing of it to read.
                    reason = _why_not_running(token, parsed.agent_uid)
                    not_running.append(
                        SessionsRefused(
                            f"The agent of session {parsed} is not running now"
                            + (f" ({reason})" if reason else "")
                            + ": nothing is posted in it until it runs again "
                            f"(`agent get {parsed.agent_uid}` says its state)."
                        )
                    )
                    return None, None
            return runtime_place(base, parsed.agent_uid, token), None
        return None, None

    for step in (running, kept) if live else (kept, running):
        place, conversation = step()
        if place is not None or conversation is not None:
            return place, conversation
    raise not_running[0] if not_running else why


def said_text(content: Any) -> str:
    """The words of a message's content: a string, or its text parts."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            part if isinstance(part, str) else str(part.get("text") or "")
            for part in content
            if isinstance(part, (str, dict))
        )
    return ""


#: The parts of a kept message that are a tool's call, and those that are
#: what it answered (a retry prompt is a call's error).
_TOOL_CALL_PARTS = ("tool-call", "builtin-tool-call")
_TOOL_RETURN_PARTS = ("tool-return", "builtin-tool-return", "retry-prompt")


def said_turns(messages: Sequence[Any], *, tools: bool = False) -> List[Dict[str, Any]]:
    """A conversation's turns as ``{role, author, text}``: the person's
    messages with who wrote them (``author``, ``None`` when unsaid) and the
    agent's words. Read from AG-UI messages (a runtime's ``…/messages``,
    ``author`` on each) or from an export (``metadata.author`` on each request).

    With ``tools``, each tool call is a turn of its own where it was made:
    ``{role: "tool", name, args, result, failed}``, its ``result`` what the
    tool answered (``None`` while it has not) and ``failed`` whether that
    was an error. Only an export says them: AG-UI messages are the words.
    """
    from agent_teams.mentions.contract import agent_said_by

    turns: List[Dict[str, Any]] = []
    calls: Dict[str, Dict[str, Any]] = {}

    def called(part: Mapping[str, Any]) -> None:
        call = {
            "role": "tool",
            "author": None,
            "name": str(part.get("tool_name") or "tool"),
            "args": part.get("args"),
            "result": None,
            "failed": False,
        }
        calls[str(part.get("tool_call_id") or "")] = call
        turns.append(call)

    def answered(part: Mapping[str, Any]) -> None:
        call = calls.get(str(part.get("tool_call_id") or ""))
        if call is None:
            return
        call["result"] = part.get("content")
        call["failed"] = part.get("part_kind") == "retry-prompt" or str(
            part.get("outcome") or "success"
        ) not in ("success", "")

    for message in messages or []:
        if not isinstance(message, dict):
            continue
        role = message.get("role")
        kind = message.get("kind")
        parts = [part for part in message.get("parts") or [] if isinstance(part, dict)]
        if role in ("user", "assistant"):
            text = said_text(message.get("content"))
            author = message.get("author")
            # The agent's own words have no author; another agent's, posted
            # into the session, have theirs (`agent_teams.mentions.contract.AgentAuthor`).
            if role != "user" and not agent_said_by(author):
                author = None
        elif kind == "request":
            if tools:
                for part in parts:
                    if part.get("part_kind") in _TOOL_RETURN_PARTS:
                        answered(part)
            prompts = [part for part in parts if part.get("part_kind") == "user-prompt"]
            if not prompts:
                continue
            role, author = "user", (message.get("metadata") or {}).get("author")
            text = "\n".join(said_text(part.get("content")) for part in prompts)
        elif kind == "response" and not (message.get("metadata") or {}).get("shows"):
            role, author = "assistant", None
            text = "".join(
                str(part.get("content") or "")
                for part in parts
                if part.get("part_kind") == "text"
            )
        else:
            continue
        if text.strip():
            turns.append({"role": role, "author": author, "text": text})
        if tools and kind == "response":
            for part in parts:
                if part.get("part_kind") in _TOOL_CALL_PARTS:
                    called(part)
                elif part.get("part_kind") in _TOOL_RETURN_PARTS:
                    answered(part)
    return turns


def author_said(author: Any) -> str:
    """Who wrote a message: their emoji when they chose one, their name and
    uid; or that it is unsaid.
    """
    if not isinstance(author, dict) or not author.get("uid"):
        return "(author unsaid)"
    if author.get("kind") == "channel":
        from agent_runtimes.sessions.channels import said_by

        return said_by(author)
    name = str(author.get("name") or author.get("handle") or "")
    uid = str(author["uid"])
    who = f"{name} ({uid})" if name and name != uid else uid
    from agent_runtimes.sessions.said import through_said

    emoji = str(author.get("emoji") or "").strip()
    return f"{emoji} {who}{through_said(author)}".strip()


def follow_said(
    base: str,
    token: str,
    session_uid: str,
    seen: Optional[Dict[str, Any]] = None,
    roster: Optional[Any] = None,
    agent_uid: str = "",
) -> threading.Thread:
    """Print what the others in a session say, as they say it, until the
    command ends: a thread of its own reading the session's ui socket
    (`sessions.said.listen`), each line as `sessions.said.said_line` writes
    it; the reader's own turns left out. Why it stopped is said once.

    Parameters
    ----------
    base : str
        The runtime's address.
    token : str
        The bearer the session's routes take.
    session_uid : str
        The session's ULID.
    seen : dict, optional
        Where who is in the session now is kept, under ``people``
        (`sessions.presence`), as the socket tells it: who came or left is
        printed in a quiet line.
    roster : SessionRoster, optional
        Who is in the session, people and agents (`chat.welcome`): printed
        once, as the socket first says who is connected; an agent at work
        on a mention is said in a quiet line.
    agent_uid : str, optional
        The session's own agent: with it, what the members of its agent
        team post in a session of the platform's is printed as it is posted
        (`sessions.said.posts_of`).

    Returns
    -------
    threading.Thread
        The thread, a daemon, started.
    """
    from agent_teams.mentions.contract import WORKING_OP

    from agent_runtimes.sessions.presence import PRESENCE_KEY, presence_changes
    from agent_runtimes.sessions.said import (
        SaidRefused,
        listen,
        posts_of,
        said_line,
        uid_of_token,
        working_line,
    )

    me = uid_of_token(token)
    kept: Dict[str, Any] = seen if seen is not None else {}

    async def follow() -> None:
        headed = roster is None
        async for body in listen(
            base,
            token,
            session_uid,
            channel="cli",
            posts=posts_of(base, token, agent_uid, session_uid),
        ):
            if roster is not None:
                roster.heard(body)
            if WORKING_OP in body:
                working = None if body.get("replayed") else working_line(body)
                if working:
                    console.print(working, style="dim", markup=False, highlight=False)
                continue
            if PRESENCE_KEY in body:
                people = list(body[PRESENCE_KEY])
                if not headed and roster is not None:
                    # Who is in the session, once, at the head of the chat.
                    headed = True
                    roster.say(console)
                elif not body.get("replayed"):
                    for change in presence_changes(
                        kept.get("people") or [], people, me
                    ):
                        console.print(
                            change, style="dim", markup=False, highlight=False
                        )
                kept["people"] = people
                continue
            line = said_line(body, me)
            if line:
                console.print(line, markup=False, highlight=False)

    def run() -> None:
        try:
            asyncio.run(follow())
        except SaidRefused as refused:
            console.print(str(refused), markup=False, highlight=False)

    thread = threading.Thread(target=run, name=f"said-{session_uid}", daemon=True)
    thread.start()
    return thread


#: How long `agent sessions join --say` waits for a first word of an agent
#: its message names, none of them at work, before it says so and ends.
MENTION_QUIET_S = 20.0


def hear_said(
    base: str, token: str, session_uid: str, agent_uid: str = ""
) -> Tuple[Any, threading.Event]:
    """Read a session's ui socket in a thread of its own (`sessions.said.listen`),
    each body put on a queue as it comes; a refusal of the socket is put on
    it too (`SaidRefused`), and ends the reading. With the session's own
    agent (``agent_uid``), what the members of its agent team post in a
    session of the platform's comes on the same queue (`sessions.said.posts_of`).

    Returns
    -------
    tuple
        The queue, and an event set once the socket is welcomed (or refused):
        what is posted after it is heard.
    """
    import queue

    from agent_runtimes.sessions.said import SaidRefused, listen, posts_of

    heard: Any = queue.Queue()
    ready = threading.Event()

    async def opened(_send: Any) -> None:
        ready.set()

    async def follow() -> None:
        async for body in listen(
            base,
            token,
            session_uid,
            channel="cli",
            opened=opened,
            posts=posts_of(base, token, agent_uid, session_uid),
        ):
            ready.set()
            heard.put(body)

    def run() -> None:
        try:
            asyncio.run(follow())
        except SaidRefused as refused:
            heard.put(refused)
        finally:
            ready.set()

    threading.Thread(target=run, name=f"heard-{session_uid}", daemon=True).start()
    return heard, ready


def _waits_line(body: Any, followed: Any) -> Tuple[str, str]:
    """Who a named agent's turn waits for, as the session's socket tells it.

    A message sent to a member is a task of the MCP server (``team_ask``),
    told on the session's socket as it changes (the ``mcp_task`` op, with
    the member it was sent ``to``): one that waits for somebody says who.

    Returns
    -------
    tuple of str
        The member's uid and the line to print; two empty strings for a body
        that says no such thing of an agent still waited for, and for what
        the socket replays of before (an earlier message's task).
    """
    task = body.get("mcp_task") if isinstance(body, Mapping) else None
    if not isinstance(task, Mapping) or body.get("replayed"):
        return "", ""
    uid = str(task.get("to") or "").upper()
    waits_for = " ".join(str(task.get("waits_for") or "").split())
    if uid not in followed.waited or not (
        waits_for or task.get("status") == "input_required"
    ):
        return "", ""
    from agent_runtimes.commands.session_board import task_line

    return uid, task_line(
        {"task": "input_required", "waits_for": waits_for},
        f"@{followed.waited[uid]}",
    )


def await_mentions(
    heard: Any,
    followed: Any,
    address: str,
    *,
    quiet_s: float = MENTION_QUIET_S,
    limit_s: Optional[float] = None,
) -> int:
    """Print what becomes of the agents a posted message names, until each
    answered or was refused (`sessions.said.MentionsFollowed`): an agent at
    work in a quiet line, its answer, and why one was not run, as the
    session's socket tells the poster. One no word comes of in ``quiet_s``,
    none at work, is said on standard error; nothing waits past a mention's
    deadline.

    A turn that stopped on an approval is not waited for silently: the
    message's task, told on the same socket, says who has to answer
    (`_waits_line`), printed once for each agent. Nothing is read at the MCP
    server for it.

    Returns
    -------
    int
        How many times the poster was told an agent was not run
        (`sessions.said.not_run`).
    """
    import queue
    import time

    from agent_teams.mentions.contract import MENTION_DEADLINE_S

    from agent_runtimes.sessions.said import not_run

    refused = 0

    limit = float(MENTION_DEADLINE_S if limit_s is None else limit_s)
    started = last = time.monotonic()
    # The agents whose turn was said to wait for a person: said once each.
    waiting: Dict[str, str] = {}

    while not followed.settled:
        try:
            body = heard.get(timeout=0.2)
        except queue.Empty:
            now = time.monotonic()
            if now - started > limit or (
                not followed.working
                and now - last > quiet_s
                and not (set(waiting) & set(followed.waited))
            ):
                break
            continue
        if isinstance(body, Exception):
            errors.print(str(body), markup=False, highlight=False)
            break
        uid, waits = _waits_line(body, followed)
        if uid and uid not in waiting:
            waiting[uid] = waits
            last = time.monotonic()
            console.print(waits, markup=False, highlight=False)
        refused += not_run(body)
        line, quiet = followed.heard(body)
        if line:
            last = time.monotonic()
            console.print(
                line, style="dim" if quiet else None, markup=False, highlight=False
            )
    for uid, name in followed.waited.items():
        if uid in waiting:
            # Said already: it waits for a person, and answers once they did.
            continue
        errors.print(
            f"No word of @{name} yet: `agent sessions messages {address}` reads what it posts.",
            markup=False,
            highlight=False,
        )
    return refused


#: How long `agent sessions join --say` waits, after the agent's answer, for
#: why a name on no list was not run: the runtime tells it at once.
UNLISTED_QUIET_S = 1.5

#: Said once a --say is posted, of an ``@word`` on no list of who may be
#: named that the session refused nothing of: the session's own agent, or nobody.
NAMES_NO_OTHER = (
    "@{name} names no other agent you may message in this session now: "
    "the message was sent as written."
)


def unlisted_names(text: str, agents: Sequence[Mapping[str, Any]]) -> List[str]:
    """The names a text says with an ``@`` that are on no list of who may be
    mentioned: an attached agent that is away is one, and its poster is told
    at once, on the session's socket, that it was not run. The session's
    own agent is none: named, it answers the message as it does any
    (``agents.own``, `chat.mentions.Mentionables`).
    """
    from agent_teams.mentions.names import mention_key, named_in

    listed = {mention_key(str(agent.get("mention") or "")) for agent in agents}
    listed |= set(getattr(agents, "own", ()))
    return [name for name in named_in(text) if name not in listed]


#: Said of a ``--say`` that names a native agent invited that has not
#: joined: nothing is posted, and why no message reaches it is the server's.
INVITED_NOT_SENT = "@{name} was invited and has not joined: {why} Nothing was posted."
INVITED_NO_REASON = "no message reaches it yet."


def invited_names(text: str, agents: Sequence[Mapping[str, Any]]) -> List[str]:
    """Why a text is not posted: one sentence per name it says with an ``@``
    that is a native agent invited and not joined (``agents.invited``,
    `chat.mentions.Mentionables`), with the server's reason. Empty when it
    names none: read from what was already read, nothing asked.
    """
    from agent_teams.mentions.names import named_in

    invited: Mapping[str, str] = getattr(agents, "invited", None) or {}
    return [
        INVITED_NOT_SENT.format(name=name, why=invited[name] or INVITED_NO_REASON)
        for name in named_in(text)
        if name in invited
    ]


def told_refusals(heard: Any, me: str, *, quiet_s: float = UNLISTED_QUIET_S) -> int:
    """Print why a name on no list was not run (`unlisted_names`): the
    sentences told to the poster alone on the session's socket, heard since
    the post. Waits ``quiet_s`` for one at most, and says nothing else of
    what the socket yields.

    Returns
    -------
    int
        How many times the poster was told an agent was not run
        (`sessions.said.not_run`).
    """
    import queue
    import time

    from agent_teams.mentions.contract import ONLY_FOR

    from agent_runtimes.sessions.said import not_run, said_line

    refused = 0
    last = time.monotonic()
    while time.monotonic() - last <= quiet_s:
        try:
            body = heard.get(timeout=0.1)
        except queue.Empty:
            continue
        if isinstance(body, Exception):
            errors.print(str(body), markup=False, highlight=False)
            return refused
        if not (isinstance(body, Mapping) and body.get(ONLY_FOR)):
            continue
        refused += not_run(body)
        line = said_line(dict(body), me)
        if line:
            last = time.monotonic()
            console.print(line, markup=False, highlight=False)
    return refused


def turn_lines(turns: Sequence[Dict[str, Any]]) -> List[str]:
    """Each turn as its writer and its words, the lines after its first
    indented; another agent's as ``🔬 Researcher (agent) › …``.
    """
    from agent_runtimes.sessions.said import AGENT_MARK, agent_lead

    lines: List[str] = []
    for turn in turns:
        first, *rest = str(turn["text"]).splitlines() or [""]
        agent = agent_lead(turn["author"]) if turn.get("author") else ""
        if agent:
            lines.append(f"{agent} {AGENT_MARK} {first}")
        else:
            who = author_said(turn["author"]) if turn["role"] == "user" else "agent"
            lines.append(f"{who}: {first}")
        lines += [f"    {line}" for line in rest]
    return lines


def thread_of(
    address: str, place: Any, kept: Optional[Dict[str, Any]]
) -> Dict[str, Any]:
    """A reached session's conversation: its address, whose it is, whether
    you join it or read it only, and its messages, from where it was reached.
    """
    from agent_runtimes.sessions.places import RuntimePlace

    session_uid = address.rpartition(":")[2]

    def shared(said: Mapping[str, Any]) -> Dict[str, Any]:
        # Shared with you: who shared it, and what you do in it.
        if not said.get("shared"):
            return {}
        return {
            "shared": True,
            "shared_by_uid": str(said.get("shared_by_uid") or ""),
            "shared_level": str(said.get("shared_level") or ""),
        }

    if kept is not None:
        return {
            "address": str(kept.get("address") or address),
            "state": str(kept.get("kind") or kept.get("state") or ""),
            "owner_uid": str(kept.get("owner_uid") or ""),
            "joinable": False,
            "messages": list(kept.get("messages") or []),
            **shared(kept),
        }
    if isinstance(place, RuntimePlace):
        said = _run(place.messages(session_uid))
        return {
            "address": str(said.get("address") or address),
            "state": str(said["state"]),
            "owner_uid": str(said.get("owner_uid") or ""),
            "joinable": bool(said.get("joinable")),
            "messages": list(said.get("messages") or []),
            **shared(said),
        }
    exported = _run(place.export(session_uid))
    return {
        "address": str(exported.get("address") or address),
        "state": str((exported.get("details") or {}).get("state") or ""),
        "owner_uid": "",
        "joinable": False,
        "messages": list(exported.get("messages") or []),
    }


def _read_only(session: Dict[str, Any]) -> bool:
    """A paused or ended session no runtime holds: its conversation is read, not joined."""
    return str(session.get("state") or "") in ("paused", "ended")


def print_thread(thread: Dict[str, Any]) -> None:
    """A session's conversation as `messages` and `join` print it: a line
    saying the session and whose it is, then each turn with who wrote it.
    """
    whose = f"{thread['owner_uid']}'s" if thread.get("owner_uid") else "yours"
    head = "  ".join(
        part
        for part in (
            str(thread["address"]),
            str(thread.get("state") or ""),
            whose,
            "joinable" if thread.get("joinable") else "",
            "read only" if _read_only(thread) else "",
            f"shared with you to {level_said(thread.get('shared_level'))}"
            if thread.get("shared")
            else "",
        )
        if part
    )
    console.print(head, markup=False, highlight=False)
    turns = said_turns(thread["messages"])
    if not turns:
        console.print("No message yet.", markup=False)
    for line in turn_lines(turns):
        console.print(line, markup=False, highlight=False)


def session_of_kept(kept: Dict[str, Any]) -> Dict[str, Any]:
    """A session no runtime holds, as `show` says it, from the conversation Datalayer keeps."""
    details = kept.get("details") or {}
    return {
        "address": kept.get("address"),
        "uid": kept.get("session_uid"),
        "locality": "cloud",
        "name": kept.get("name") or details.get("name") or "",
        "mode": kept.get("mode") or details.get("mode"),
        "state": kept.get("kind") or kept.get("state"),
        "turn": "idle",
        "held": False,
        "agent": kept.get("agent_spec_id") or details.get("agent_spec_id"),
        "scope": details.get("scope"),
        "turns": kept.get("turns"),
        "usage": kept.get("usage") or {},
        "runs_on": None,
        "forked_from": details.get("forked_from"),
        "opened_at": details.get("opened_at"),
        "last_activity_at": kept.get("at") or details.get("last_activity_at"),
        "owner_uid": kept.get("owner_uid") or "",
        "why": kept.get("why") or "",
        **(
            {
                "shared": True,
                "shared_by_uid": str(kept.get("shared_by_uid") or ""),
                "shared_level": str(kept.get("shared_level") or ""),
            }
            if kept.get("shared")
            else {}
        ),
    }


# --- what is printed -------------------------------------------------------------


def session_line(session: Dict[str, Any]) -> str:
    """One session as `/sessions` prints it."""
    turns = int(session.get("turns") or 0)
    runs_on = session.get("runs_on") or {}
    where = (
        f"on runtime {runs_on.get('uid')}"
        if runs_on and runs_on.get("kind") == "runtime"
        else f"on run {runs_on.get('execution_id')}"
        if runs_on and runs_on.get("kind") == "team_run"
        else "not running"
    )
    name = str(session.get("name") or "")
    forked = session.get("forked_from")
    return "  ".join(
        part
        for part in (
            str(session.get("address") or session.get("uid") or ""),
            f"{session.get('locality', ''):<5}",
            f"{session.get('state', ''):<6}",
            f"{session['mode']} mode" if session.get("mode") else "",
            str(session.get("agent") or session.get("agent_spec_id") or ""),
            f"{turns} turn{'s' if turns != 1 else ''}",
            where,
            f"forked from {forked}" if forked else "",
            f"— {name}" if name else "",
        )
        if part
    )


def print_sessions_table(sessions: List[Dict[str, Any]], out: Any = None) -> None:
    """Print sessions as a markdown table on standard output, those of one
    agent together: in a terminal, cut to its width — the name with an
    ellipsis, a row one line, an agent said on its first row; piped, with
    nothing cut and every cell said.
    """
    from agent_runtimes.agent.session_table import (
        cells_of_session,
        ditto_agents,
        grouped_by_agent,
        table_lines,
    )

    out = out or console
    rows = [
        cells_of_session(session, number)
        for number, session in enumerate(grouped_by_agent(sessions), start=1)
    ]
    if out.is_terminal:
        rows = ditto_agents(rows)
    for line in table_lines(rows, out.width if out.is_terminal else None):
        out.print(
            line,
            markup=False,
            highlight=False,
            no_wrap=True,
            overflow="ignore",
            crop=False,
        )


def show_lines(session: Dict[str, Any]) -> List[str]:
    """A session, field by field, as `agent sessions show` prints it."""
    usage = session.get("usage") or {}
    lines = [
        f"address    {session.get('address') or session.get('uid')}",
        f"locality   {session.get('locality')}",
        f"name       {session.get('name') or '(none)'}",
        f"mode       {session.get('mode')}",
        f"state      {session.get('state')}  turn {session.get('turn', 'idle')}  held {'yes' if session.get('held') else 'no'}",
        f"agent      {session.get('agent') or session.get('agent_spec_id')}"
        + (f"  harness {session['harness']}" if session.get("harness") else ""),
        f"scope      {session.get('scope')}",
        f"turns      {session.get('turns')}",
        f"usage      {usage.get('input_tokens', 0)} in, {usage.get('output_tokens', 0)} out, {usage.get('requests', 0)} requests",
        f"runs on    {json.dumps(session.get('runs_on')) if session.get('runs_on') else 'nothing'}",
        f"forked     {session.get('forked_from') or 'no'}",
        f"opened     {session.get('opened_at')}",
        f"active     {session.get('last_activity_at')}",
        # Memory belongs to the session it was made in: listed by its address.
        f"memory     agent memory ls --session {session.get('address') or session.get('uid')}",
    ]
    row = session.get("harness_session")
    if row:
        lines.append(
            f"harness    session {row.get('acp_session_id')} of {row.get('harness')}, "
            f"vendor id {row.get('native_session_id') or 'absent (' + str(row.get('native_session')) + ')'}"
        )
    return lines


# --- the picker: every session, in its two places -------------------------------


def every_session(token: str, **stubs: Any) -> List[Any]:
    """Every session of the person, newest first: those on this machine and,
    signed in, those on Datalayer.
    """
    from agent_runtimes.agent.paused import STATES, paused_sessions

    return paused_sessions(
        token=token,
        states=STATES,
        say=lambda line: errors.print(line, markup=False),
        **stubs,
    )


def sessions_named(token: str, named: str) -> List[Any]:
    """The sessions one address (or uid) names, on this machine and, signed
    in, on Datalayer: what `agent --connect <address>` and `agent --resume
    <address>` go on with.

    Raises
    ------
    SessionsRefused
        The Operator did not answer, in its sentence.
    """
    from agent_runtimes.agent.cloud_sessions import CloudSessionsRefused
    from agent_runtimes.agent.paused import session_named

    try:
        return session_named(token, named)
    except CloudSessionsRefused as refused:
        raise SessionsRefused(str(refused)) from None


def shared_session_named(token: str, address: str) -> Optional[Dict[str, Any]]:
    """Another person's session an address names that was shared with the
    caller, as ai-agents lists those of its agent (one bounded GET,
    ``?shared=only&agent_uid=…``), or ``None``: what `agent --connect` joins
    when the address is not the caller's own (the web app offers the
    command to whoever is signed in there, not to the account signed in
    here; `agent --connect` and `agent --resume` join it alike). A bare
    session uid names no agent and is never looked for.

    Raises
    ------
    SessionsRefused
        ai-agents did not answer, in its sentence.
    """
    from agent_runtimes.agent.cloud_sessions import (
        CloudSessionsRefused,
        shared_sessions,
    )

    agent_uid, _, session_uid = address.strip().upper().rpartition(":")
    if not token or not agent_uid or not session_uid:
        return None
    try:
        rows = _run(shared_sessions(token, agent_uid))
    except CloudSessionsRefused as refused:
        raise SessionsRefused(str(refused)) from None
    wanted = f"{agent_uid}:{session_uid}"
    for row in rows:
        said = str(row.get("address") or "").upper() or (
            f"{str(row.get('agent_uid') or '').upper()}:"
            f"{str(row.get('uid') or row.get('session_uid') or '').upper()}"
        )
        if said == wanted:
            return row
    return None


def listed_sessions(token: str, **stubs: Any) -> List[Any]:
    """The sessions the picker lists: those that run and those that can be
    gone on with (`agent_runtimes.agent.paused.is_listed`), newest first.
    """
    from agent_runtimes.agent.paused import LISTED_STATES, listed, paused_sessions

    return listed(
        paused_sessions(
            token=token,
            states=LISTED_STATES,
            say=lambda line: errors.print(line, markup=False),
            **stubs,
        )
    )


def _go_on(state: str, address: str) -> str:
    """`agent --connect <address>` for an open session, `agent --resume
    <address>` for a paused one (`agent.paused.go_on_command`).
    """
    from agent_runtimes.agent.paused import go_on_command

    return go_on_command(state, address)


def paused_said(refused: SessionsRefused, address: str, token: str) -> SessionsRefused:
    """What to say of a session its runtime does not hold: when Datalayer
    lists it paused (its agent's runtime was stopped and started again, and
    holds it no more), that it is paused and what resumes it; the refusal
    itself otherwise. One read, made only once the runtime refused.
    """
    if "is kept here" not in str(refused) or not token:
        return refused
    try:
        rows = sessions_named(token, address)
    except SessionsRefused:
        return refused
    if any(row.state == "paused" for row in rows):
        return SessionsRefused(
            f"Session {address} is paused: `agent sessions resume {address}` "
            "holds it again on its agent's runtime, then join it."
        )
    return refused


def _next_command(session: Mapping[str, Any]) -> str:
    """What goes on with a session just opened or imported: on Datalayer, a
    person posts in it as themselves (`agent sessions join`), which is how a
    deployed agent's session is gone on with (`agent --connect <address>
    --prompt` goes on with a session `agent` started itself only); on this
    machine, `agent --connect` or `agent --resume` (`_go_on`).
    """
    address = str(session.get("address") or "")
    state = str(session.get("state") or "open")
    if str(session.get("locality") or "") == "cloud" and state == "open":
        return f'agent sessions join {address} --say "…" (alone, in a terminal, it asks for each message)'
    return _go_on(state, address)


def resume_command(row: Any) -> List[str]:
    """What goes on with a session where it lives: ``--connect`` for an open
    one, ``--resume`` for a paused one, read from the row (`go_on_flag`).
    """
    from agent_runtimes.agent.paused import go_on_flag

    return [go_on_flag(row.state), row.session_address]


def start_over_command(row: Any) -> List[str]:
    """What opens a new session of the same agent, where this one lives."""
    from agent_runtimes.agent.paused import ON_DATALAYER

    place = "--cloud" if row.where == ON_DATALAYER else "--local"
    if row.kind == "runtime-agent":
        return ["-a", row.agent, place]
    return ["specs", "run", row.agentspec_uid] + (
        ["--cloud"] if place == "--cloud" else []
    )


def agent_program() -> str:
    """The `agent` program: beside the one running (`agent`, `a`,
    `agent-runtimes` are installed together), else the one on the PATH.
    """
    import shutil

    running = Path(sys.argv[0]) if sys.argv and sys.argv[0] else Path("agent")
    beside = running.with_name("agent.exe" if running.suffix == ".exe" else "agent")
    if beside.is_file():
        return str(beside)
    return shutil.which("agent") or "agent"


def _run_loop(
    arguments: List[str], welcomed: bool = False, offered: bool = False
) -> None:
    """Go on as `agent <arguments>`: this process becomes it.

    The command is said as it is typed in a shell. What is already on the
    screen is told to the `agent` gone on with, which says only what is new:
    ``welcomed``, the welcome (the start of `agent` drew it before its
    question; ``--welcomed``), and ``offered``, the credits and the models
    under it (``--offered``), not read again where they are not needed.
    """
    console.print(" ".join(["agent", *arguments]), markup=False, style="dim")
    program = agent_program()
    said = (["--welcomed"] if welcomed else []) + (["--offered"] if offered else [])
    os.execvp(program, [program, *arguments, *said])


def export_to_file(row: Any, token: str, folder: Optional[Path] = None) -> str:
    """A session's conversation written as JSON in the folder, from where it is kept."""
    exported = _run(_place_of_row(row, token).export(row.uid))
    out = (
        folder or Path.cwd()
    ) / f"{row.session_address.replace(':', '-')}.session.json"
    out.write_text(json.dumps(exported, indent=1), encoding="utf-8")
    return f"Exported {row.session_address}: {len(exported.get('messages') or [])} messages → {out}."


def delete_session(
    address: str,
    token: str,
    export_to: Optional[Path] = None,
    server: Optional[str] = None,
) -> str:
    """A session deleted for good where it is kept: at the runtime named with
    ``--server``, in this machine's files, else on Datalayer, whether or not a
    runtime holds it there (`cloud_sessions.delete_session`, one request).
    With a file named, its conversation is written there first: one that
    cannot be read, or written, deletes nothing.

    Raises
    ------
    SessionsRefused
        For an address that is none, no such session of yours, a conversation
        to export that is kept nowhere, or a refusal in its sentence.
    """
    from agent_runtimes.agent import cloud_sessions
    from agent_runtimes.sessions.addresses import NotAnAddress, parse_address
    from agent_runtimes.sessions.agents import local_agent_uids

    try:
        parsed = parse_address(address)
    except NotAnAddress as wrong:
        raise SessionsRefused(str(wrong)) from None
    at_a_place = _on_a_runtime(server) or parsed.agent_uid in set(
        local_agent_uids().values()
    )
    if at_a_place or not token:
        # Signed out, an address of no agent of this machine is refused here.
        place = place_of_address(address, server=server, token=token)
        exported = _run(place.export(parsed.session_uid)) if export_to else {}
    else:
        place = None
        exported = _cloud_conversation(str(parsed), token) if export_to else {}
    said = f"Deleted {address}: nothing of it is kept."
    if export_to is not None:
        try:
            export_to.write_text(json.dumps(exported, indent=1), encoding="utf-8")
        except OSError as unwritten:
            raise SessionsRefused(
                f"Session {address} was not deleted: its conversation could not be written to {export_to} ({unwritten})."
            ) from None
        said += f" Its conversation ({len(exported.get('messages') or [])} messages) is in {export_to}."
    if place is not None:
        _run(place.delete(parsed.session_uid))
    else:
        _cloud(cloud_sessions.delete_session(token, str(parsed)))
    return said


def _cloud_conversation(address: str, token: str) -> Dict[str, Any]:
    """The conversation of a session of yours on Datalayer: from the runtime
    that holds it, else as the platform keeps it.

    Raises
    ------
    SessionsRefused
        When neither has one.
    """
    from agent_runtimes.agent.cloud_sessions import kept_conversation

    try:
        place = place_of_address(address, token=token, cloud=True)
        return dict(_run(place.export(address.rpartition(":")[2])))
    except SessionNotLive:
        why = ""
    except SessionsRefused as refused:
        why = f" ({refused})"
    kept = _cloud(kept_conversation(token, address))
    # The agent's owner reads another person's conversation, and deletes none.
    if kept is None or kept.get("joinable"):
        raise SessionsRefused(
            f"Session {address} was not deleted: no conversation of yours is kept there to export{why}. "
            "Without `--export`, `agent sessions rm` deletes the session."
        )
    return {key: value for key, value in kept.items() if key != "success"}


async def _held_at(
    place: Any, session_uid: str, server: Optional[str]
) -> Optional[Dict[str, Any]]:
    """A session as ``place`` answers it, or ``None`` when that is the runtime
    Datalayer says runs it (none was named) and it does not hold it (404).
    """
    from agent_runtimes.sessions.refused import SessionsRefused as Refused

    try:
        return dict(await place.get(session_uid))
    except Refused as refused:
        if (
            refused.status == 404
            and place.where == "cloud"
            and not _on_a_runtime(server)
        ):
            return None
        raise


def _listed_not_held(address: str, token: str) -> Dict[str, Any]:
    """A session Datalayer lists and its agent's runtime does not hold (it was
    started again since), as the Operator keeps it: one read.

    Raises
    ------
    SessionsRefused
        When the Operator has none of yours by that address.
    """
    _, found = _runtime_of_cloud_session(token, address.rpartition(":")[2])
    if str(found.get("address") or "").upper() != address.upper():
        raise SessionNotLive(f"No session {address} is kept here.")
    return {
        **found,
        "opened_at": found.get("started_at"),
        "why": "its agent's runtime was started again since and does not hold it",
        # With no turn there is nothing to give back.
        **(
            {"resume": f"agent sessions resume {address}"} if found.get("turns") else {}
        ),
    }


#: The answers `delete_across` takes for each session.
DELETE_KEEP, DELETE_YES, DELETE_STOP = "keep", "delete", "stop"


def delete_across(
    rows: List[Any],
    token: str,
    ask: Any,
    say: Any,
    delete: Any = None,
) -> Tuple[int, int]:
    """Go through every session, asking of each whether to delete it.

    ``ask(row)`` answers ``DELETE_YES``, ``DELETE_KEEP`` or ``DELETE_STOP``
    (nothing more is asked); a refused delete is said and the walk goes on.
    Returns how many were deleted and how many kept.
    """
    delete = delete or (lambda address, token: delete_session(address, token))
    deleted = kept = 0
    for row in rows:
        answer = ask(row)
        if answer == DELETE_STOP:
            break
        if answer != DELETE_YES:
            kept += 1
            continue
        try:
            say(delete(row.session_address, token))
            deleted += 1
        except SessionsRefused as refused:
            say(f"Not deleted: {refused}")
            kept += 1
    return deleted, kept


def _confirm(question: str) -> bool:
    import questionary

    return bool(questionary.confirm(question, default=False).ask())


def perform(action: str, row: Any, token: str) -> str:
    """Do to a session what the picker was asked, and say what was done."""
    from agent_runtimes.agent.paused import ON_THIS_MACHINE

    if action == "export":
        return export_to_file(row, token)
    if action == "end" or action == "delete":
        place = "this machine" if row.where == ON_THIS_MACHINE else "Datalayer"
        if not _confirm(
            f"Delete session {row.session_address} from {place}, for good? Nothing of it stays."
        ):
            return "Not deleted."
        return delete_session(row.session_address, token)
    if action == "fork":
        forked = _run(_place_of_row(row, token).fork(row.uid))
        return (
            f"Forked as {forked.get('address')}: "
            f"`{_go_on(str(forked.get('state') or 'open'), str(forked.get('address')))}` goes on from it."
        )
    raise SessionsRefused(f"There is no action {action!r}.")


def _quiet() -> None:
    """A reader's window: the requests behind an answer are not printed over it."""
    import logging

    logging.getLogger().setLevel(logging.ERROR)
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.ERROR)


def run_picker(
    as_json: bool = False,
    everything: bool = False,
    launch: Sequence[Tuple[str, str]] = (),
    highlighted: str = "",
) -> Optional[Tuple[str, Any]]:
    """The sessions screen, for `agent sessions`, `agent --resume` and the
    start of `agent`: the picker in a terminal, the two groups printed
    otherwise — each a markdown table.

    ``launch``, from the start of `agent`: its launch rows ``(id, label)``,
    drawn above the sessions, ``highlighted`` (an id) the one Enter picks.
    Then what was chosen is answered, nothing run: ``(id, None)`` for a
    launch row, ``("resume", session)`` for a session, which `agent` goes
    on with as `agent --connect <address>` (open) or `agent --resume
    <address>` (paused) does, with its own flags; ``None`` when the person
    left. With no session listed, the highlighted launch row is answered at
    once, unasked. Without ``launch``, Enter goes on as that command and
    this process becomes it.
    """
    from agent_runtimes.agent.launch import interactive
    from agent_runtimes.agent.picker import (
        Launch,
        Picker,
        listing_json,
        listing_lines,
        pick,
    )

    _quiet()
    token = _token()
    rows_above = tuple(Launch(key, label) for key, label in launch)
    said = ""
    while True:
        rows = every_session(token) if everything else listed_sessions(token)
        if rows_above and not rows:
            return highlighted or rows_above[0].id, None
        if as_json:
            print(json.dumps(listing_json(rows, signed_in=bool(token)), indent=1))
            return None
        if not interactive():
            for line in listing_lines(rows, signed_in=bool(token)):
                print(line)
            return None
        picker = Picker(rows, launch=rows_above, signed_in=bool(token), said=said)
        picker.index = next(
            (index for index, row in enumerate(rows_above) if row.id == highlighted), 0
        )
        chosen = pick(picker)
        if chosen is None:
            return None
        action, row = chosen
        if row is None:
            return action, None
        if action == "resume":
            if rows_above:
                return action, row
            _run_loop(resume_command(row))
        if action == "start_over":
            _run_loop(start_over_command(row))
        try:
            said = perform(action, row, token)
        except SessionsRefused as refused:
            said = str(refused)


def pick_or_start(
    as_json: bool = False,
    everything: bool = False,
    run: Optional[Callable[[List[str]], Any]] = None,
) -> None:
    """The picker of `agent --resume` alone: a session to join, or a new one to start.

    In a terminal, the launch rows come first (`start_choices`): on
    Datalayer with the default agentspec, highlighted, then on this machine;
    signed out, this machine's only. What is chosen goes on as `agent`
    (``run``, by default this process becoming it): ``--connect <address>``
    for an open session, ``--resume <address>`` for a paused one, nothing
    for a new one on Datalayer, ``--local`` for one here. With no session
    listed, the highlighted launch row starts at once.
    Without a terminal, or ``as_json``, the sessions are printed, nothing
    started.
    """
    from agent_runtimes.agent.launch import LOCAL, interactive, start_choices

    go_on = run or _run_loop
    if as_json or not interactive():
        run_picker(as_json, everything)
        return
    launch, highlighted = start_choices(cloud_offered=bool(_token()))
    chosen = run_picker(as_json, everything, launch=launch, highlighted=highlighted)
    if chosen is None:
        return
    picked, session = chosen
    if session is not None:
        go_on(resume_command(session))
        return
    go_on(["--local"] if picked == LOCAL else [])


@app.callback()
def sessions(
    ctx: typer.Context,
    as_json: bool = typer.Option(
        False, "--json", help="With nothing else: print them as JSON."
    ),
) -> None:
    """Your sessions. With nothing else: `agent sessions ls` (the user, 5 December 2026).

    The picker is `agent --resume` alone. The verbs below act
    on a session by its address.
    """
    if ctx.invoked_subcommand is None:
        ls(
            local=False,
            cloud=False,
            agent="",
            everyone=False,
            shared=False,
            ended=False,
            as_json=as_json,
            server=None,
        )


# --- the verbs ---------------------------------------------------------------------


def _listed_rows(
    local: bool, cloud: bool, agent: str, server: Optional[str]
) -> List[Dict[str, Any]]:
    """What `ls` lists, as sessions are described."""
    if _on_a_runtime(server):
        # A runtime's own sessions, of the agent named (an agentspec id or a ULID).
        if not agent:
            raise SessionsRefused(
                "With --server, name the agent: --agent <ulid|agentspec>."
            )
        agent_uid = runtime_agent_uid(server, agent, _token())
        return _run(runtime_place(server or "", agent_uid, _token()).list())
    token = "" if local else _token()
    rows = every_session(token)
    if cloud:
        rows = [row for row in rows if row.where == "cloud"]
    if local:
        rows = [row for row in rows if row.where == "local"]
    if agent:
        wanted = agent.upper()
        rows = [
            row
            for row in rows
            if row.agent_uid == wanted
            or agent
            in (row.agent, row.agentspec_uid, row.agentspec_uid[len("agent:") :])
        ]
    return [
        {
            "address": row.session_address,
            "uid": row.uid,
            "agent_uid": row.agent_uid,
            "locality": row.locality or row.where,
            "state": row.state,
            "kind": row.kind,
            "agent": row.agent,
            "turns": row.turns,
            "name": row.name,
            "mode": row.mode,
            "started_at": row.started_at,
            "opened_at": row.started_at,
            "runs_on": {"kind": row.runs_on, "uid": row.runs_on_id}
            if row.runs_on
            else {},
            "where": row.where,
        }
        for row in rows
    ]


@app.command(name="ls")
def ls(
    local: bool = typer.Option(False, "--local", help="This machine's sessions alone."),
    cloud: bool = typer.Option(
        False, "--cloud", help="Your sessions on Datalayer alone."
    ),
    agent: str = typer.Option(
        "",
        "--agent",
        help="One agent's, by its ULID or its agentspec id; with --everyone, one of your agents by its uid or name.",
    ),
    everyone: bool = typer.Option(
        False,
        "--everyone",
        help="Every person's sessions of the agent --agent names, which you own: whose each is, and whether you join it.",
    ),
    shared: bool = typer.Option(
        False,
        "--shared",
        help="The sessions other people shared with you on Datalayer: whose each is, who shared it, and whether you read it or write in it too.",
    ),
    ended: bool = typer.Option(
        False,
        "--ended",
        help="Your ended sessions on Datalayer, whose conversations are kept (with --everyone or --shared, theirs).",
    ),
    as_json: bool = typer.Option(False, "--json", help="Print them as JSON."),
    server: Optional[str] = _server_option(),
) -> None:
    """List your sessions grouped by agent, newest first, each by its address.

    Local ones from this machine's files, cloud ones as Datalayer says them
    (signed in). With --everyone, every person's sessions of an agent you
    own, each with whose it is (its owner_uid), its state and whether you
    join it (`agent sessions join <address>`); anybody else is refused. With
    --shared, the sessions other people shared with you, each with what you
    do in it: read it (`agent sessions messages <address>`), or read it and
    write in it as yourself (`agent sessions join <address>`). With
    --ended, the ended ones, read with `agent sessions messages <address>`.
    """
    _quiet()
    try:
        if everyone and shared:
            raise SessionsRefused(
                "--everyone lists an agent you own, --shared what others shared with you: say one."
            )
        if everyone or shared:
            rows = shared_rows(agent) if shared else everyones_rows(agent, server)
            if ended:
                rows = [row for row in rows if row["state"] == "ended"]
            if as_json:
                print(json.dumps({"sessions": rows}, indent=1))
                return
            if not rows:
                console.print(
                    "No session is shared with you."
                    if shared
                    else f"No session of {agent} yet.",
                    markup=False,
                )
                return
            print_whose_table(rows)
            return
        listed = (
            ended_rows(agent) if ended else _listed_rows(local, cloud, agent, server)
        )
    except SessionsRefused as refused:
        _exit(refused)
        return
    from agent_runtimes.agent.session_table import grouped_by_agent

    listed = grouped_by_agent(listed)
    if as_json:
        print(json.dumps({"sessions": listed}, indent=1))
        return
    if not listed:
        console.print(
            "No session" + (f" of {agent}" if agent else "") + " to go on with.",
            markup=False,
        )
        return
    print_sessions_table(listed)
    if any("local" in str(row.get("locality") or "") for row in listed):
        # Kept in this machine's files under no account: said, so that nobody
        # signed in here takes them for sessions of their account.
        console.print(LOCAL_ARE_THE_MACHINES, markup=False, highlight=False)


#: Said under a listing that holds sessions of this machine.
LOCAL_ARE_THE_MACHINES = (
    "The local ones are this machine's, whoever is signed in: they are kept in its "
    "files, under no account. --cloud lists your account's alone."
)


@app.command(name="info")
def info(
    address: str = typer.Argument(
        ..., help="The session's address, <agent>:<session>."
    ),
    as_json: bool = typer.Option(
        False, "--json", help="Print the session's information as JSON."
    ),
) -> None:
    """A session's information on Datalayer, as the chat's /info draws it.

    One request at ai-agents, open, paused or ended: its name, agent and
    the account it runs as, state and what you are to it, when it was opened
    and last active and for how long, turns, tokens and credits, its runtime,
    and its people — its person, whom it is shared with and at what level,
    and the agent's collaborators for whoever says its sharing.
    """
    from agent_runtimes.agent.cloud_sessions import CloudSessionsRefused, session_info
    from agent_runtimes.chat.session_commands import info_panel

    _quiet()
    token = _token()
    if not token:
        _exit(SessionsRefused("Sign in first: `datalayer sign in`."))
        return
    try:
        said = _run(session_info(token, address))
    except CloudSessionsRefused as refused:
        _exit(SessionsRefused(str(refused)))
        return
    if as_json:
        console.print_json(json.dumps(said, default=str))
        return
    console.print(info_panel(said))


@app.command(name="show")
def show(
    address: str = typer.Argument("", help="The session's address, <agent>:<session>."),
    cloud: bool = typer.Option(
        False,
        "--cloud",
        help=(
            "A session on Datalayer, whatever this machine holds: read from the runtime that runs it, "
            "or, paused with its runtime, as Datalayer keeps it."
        ),
    ),
    agent: str = _agent_option(),
    as_json: bool = typer.Option(False, "--json", help="Print the session as JSON."),
    server: Optional[str] = _server_option(),
) -> None:
    """Show a session: its address, where it is, name, state, agent, turns and usage.

    A session paused on Datalayer is shown as it is kept, with the command
    that resumes its runtime: reading it starts nothing. An ended one, and
    another person's of an agent you own, as Datalayer keeps it.
    """
    _quiet()
    if not address:
        _exit(
            SessionsRefused("Name the session: agent sessions show <agent>:<session>.")
        )
        return
    token = _token()
    try:
        try:
            session = kept_cloud_session(
                address, server=server, token=token, cloud=cloud
            )
        except SessionsRefused:
            # Not one of yours the Operator holds: ended, or another person's.
            session = None
        if session is None:
            place, kept = reached_session(
                address, server=server, token=token, cloud=cloud, agent=agent
            )
            session = (
                session_of_kept(kept)
                if kept is not None
                else _run(_held_at(place, address.rpartition(":")[2], server))
                or _listed_not_held(address, token)
            )
    except SessionsRefused as refused:
        _exit(refused)
        return
    if as_json:
        print(json.dumps(session, indent=1))
        return
    for line in show_lines(session):
        console.print(line, markup=False)
    if session.get("owner_uid"):
        console.print(
            f"whose      {session['owner_uid']}"
            + ("  joinable" if session.get("joinable") else "")
            + ("  read only" if _read_only(session) else ""),
            markup=False,
        )
    if session.get("shared"):
        console.print(
            f"shared     by {session.get('shared_by_uid') or '(unsaid)'}, "
            f"to {level_said(session.get('shared_level'))}",
            markup=False,
        )
    if session.get("why"):
        console.print(f"why        {session['why']}", markup=False)
    if session.get("resume"):
        console.print(f"resume     {session['resume']}", markup=False)


@app.command(name="new")
def new(
    agent: str = typer.Argument(
        ..., help="The agent: an agentspec id, or an agent's ULID."
    ),
    name: str = typer.Option("", "--name", help="Its name."),
    mode: str = typer.Option(
        "team",
        "--mode",
        help=(
            "Its mode, fixed for its life: team (each agent keeps its own "
            "session; agents work together by messages) or session (one shared "
            "session every agent in it reads whole)."
        ),
    ),
    server: Optional[str] = _server_option(),
) -> None:
    """Open a new session of an agent, in team mode or in session mode.

    The mode is said here and never changed: `agent sessions fork
    <address> --mode <other>` makes a session in the other mode from the
    conversation so far.

    In this machine's files for a local agent (nothing runs until
    `agent --connect <address>`), on the runtime ``--server`` names, or,
    signed in, on the running runtime of yours that runs the agent of
    that ULID on Datalayer.
    """
    _quiet()
    try:
        mode = _mode_said(mode)
        if not _on_a_runtime(server):
            server = _cloud_runtime_of(agent) or None
        if _on_a_runtime(server):
            agent_uid = runtime_agent_uid(server, agent, _token())
            opened = _run(
                runtime_place(server or "", agent_uid, _token()).open(
                    name=name, mode=mode
                )
            )
        else:
            opened = _run(local_place(agent).open(name=name, mode=mode))
    except SessionsRefused as refused:
        _exit(refused)
        return
    console.print(
        f"Opened {opened.get('address')} ({opened.get('locality')}, {opened['mode']} mode). "
        f"Go on with it: {_next_command(opened)}",
        markup=False,
    )


def _mode_said(mode: str) -> str:
    """The mode `--mode` says, checked before anything is asked of a runtime."""
    from agent_teams.mentions.contract import MODES

    if mode not in MODES:
        raise SessionsRefused(
            f"A session's mode is {' or '.join(MODES)}, not {mode!r}: --mode "
            f"{'|'.join(MODES)}."
        )
    return mode


def _cloud_runtime_of(agent: str) -> str:
    """Where a running runtime of yours runs the agent of the ULID ``agent``
    on Datalayer, of any deployment; ``""`` for an agentspec id, an agent of
    this machine, signed out, or none running it.

    Raises
    ------
    SessionsRefused
        A ULID of neither this machine nor a running runtime of yours.
    """
    from agent_runtimes.sessions.agents import local_agent_uids
    from agent_runtimes.utils.ulid import is_ulid

    uid = agent.strip().upper()
    if not is_ulid(uid) or uid in set(local_agent_uids().values()):
        return ""
    token = _token()
    if not token:
        return ""
    from agent_runtimes.client.agent_client import (
        AgentClient,
        build_agent_runtimes_base_url,
    )

    try:
        answer = AgentClient(api_key=token).runtimes.list()
    except Exception:  # noqa: BLE001 - said as none running it
        answer = {}
    records = answer.get("runtimes") if isinstance(answer, dict) else None
    # Its deployment's runtime first: only a session there has collaborators to share with.
    ordered = sorted(
        (r for r in records or [] if isinstance(r, dict)),
        key=lambda r: not r.get("deployment_uid"),
    )
    for record in ordered:
        ingress = str(record.get("ingress") or "").strip()
        if ingress and str(record.get("agent_uid") or "").upper() == uid:
            return build_agent_runtimes_base_url(ingress).rstrip("/")
    deployed = deployed_not_running(token, uid)
    if deployed:
        raise SessionsRefused(deployed)
    # Not yours: one shared with you is reached where its owner runs it.
    shared, _ = shared_agent_base(token, uid)
    if shared:
        return shared
    raise SessionsRefused(
        f"Agent {uid} is neither on this machine, nor run by a running runtime of yours, "
        "nor shared with you: `agent ls` lists your agents and those shared with you, "
        "`agent runtimes resume <uid> --wait` runs a paused one of yours."
    )


#: The deployment served at each runtime address learned for an agent shared
#: with the caller (`shared_agent_base`): what a session opened there names.
_SHARED_DEPLOYMENTS: Dict[str, str] = {}


def shared_agent_base(token: str, agent_uid: str) -> Tuple[str, str]:
    """Where an agent shared with you is reached for a session of yours: the
    runtime its owner runs it on, as ai-agents names it to whoever may talk
    to it now (the *Shared with you* list for its address, then ``GET
    …/deployments/at/{slug}``, what the agent's page asks), and its slug;
    both ``""`` when no agent of that ULID is shared with you. Two reads, made only once the
    agent was found neither on this machine nor among your runtimes.

    Raises
    ------
    SessionsRefused
        It is shared with you and cannot be talked to now (paused, not
        running, its limit spent), in ai-agents' sentence.
    """
    import httpx

    from agent_runtimes.agent.cloud_sessions import (
        _TRANSPORT,
        CloudSessionsRefused,
        _ai_agents_url,
    )

    wanted = agent_uid.upper()
    try:
        at = f"{_ai_agents_url()}/api/ai-agents/v1/agents/deployments"
        with httpx.Client(
            headers={"Authorization": f"Bearer {token}"},
            timeout=20.0,
            transport=_TRANSPORT,
        ) as http:
            listed = http.get(f"{at}/shared")
            shared = (
                (listed.json() or {}).get("shared") or []
                if listed.status_code < 300
                else []
            )
            found = next(
                (
                    one
                    for one in shared
                    if isinstance(one, dict)
                    and str(one.get("agent_uid") or "").upper() == wanted
                    and one.get("slug")
                ),
                None,
            )
            if found is None:
                return "", ""
            answered = http.get(f"{at}/at/{found['slug']}")
    except (CloudSessionsRefused, httpx.HTTPError) as unread:
        raise SessionsRefused(
            f"The agents shared with you could not be read ({str(unread) or type(unread).__name__})."
        ) from None
    try:
        body = answered.json() if answered.content else {}
    except ValueError:
        body = {}
    body = body if isinstance(body, dict) else {}
    name = str(found.get("agentspec_name") or wanted)
    opens = body.get("session") or {}
    url = str((body.get("runtime") or {}).get("url") or "").rstrip("/")
    if answered.status_code >= 300 or not opens.get("opens") or not url:
        raise SessionsRefused(
            str(body.get("detail") or opens.get("reason") or "")
            or f"{name} is shared with you and is not running now: its owner starts it."
        )
    _SHARED_DEPLOYMENTS[url] = str(found.get("uid") or "")
    return url, str(found["slug"])


@app.command(name="rename")
def rename(
    address: str = typer.Argument(..., help="The session's address."),
    name: str = typer.Argument(..., help="Its name; '' takes it back."),
    server: Optional[str] = _server_option(),
) -> None:
    """Rename a session: at most 200 characters.

    On the runtime that holds it; one no runtime holds (ended) where
    Datalayer keeps it, as its person.
    """
    _quiet()
    try:
        token = _token()
        try:
            place = place_of_address(address, server=server, token=token)
        except SessionNotLive:
            # No runtime holds it (ended): renamed where Datalayer keeps it. A
            # live one another runtime refuses keeps that runtime's sentence.
            if _on_a_runtime(server) or not token:
                raise
            from agent_runtimes.agent.cloud_sessions import rename_ended_session

            renamed = _cloud(rename_ended_session(token, address.upper(), name))
        else:
            renamed = _run(place.rename(address.rpartition(":")[2], name))
    except SessionsRefused as refused:
        _exit(refused)
        return
    from agent_runtimes.agent.paused import NO_NAME

    console.print(
        f"Renamed {renamed.get('address')}: {renamed.get('name') or NO_NAME}",
        markup=False,
    )


#: Why a session is not paused with CRIU, in a sentence.
NO_CRIU_FOR_A_SESSION = (
    "A CRIU checkpoint is of a whole runtime, never of one session in it: "
    "`agent sessions pause <address>` pauses the session and its agent runs on; "
    "`agent runtimes pause <uid> --criu` checkpoints the agent with every session."
)


@app.command(name="pause")
def pause(
    address: str = typer.Argument(..., help="The session's address."),
    criu: bool = typer.Option(
        False,
        "--criu",
        help="Refused: a CRIU checkpoint is a runtime's (`agent runtimes pause <uid> --criu`).",
    ),
    as_json: bool = typer.Option(
        False, "--json", help="Print the paused session as JSON."
    ),
    server: Optional[str] = _server_option(),
) -> None:
    """Pause one session: its agent runs on, with its other sessions.

    What runs in it is cancelled, and its conversation is given to its
    agent's memory when the agent has one; it is listed paused until
    `agent sessions resume <address>`. To pause the agent itself, with
    every session on it: `agent runtimes pause <uid>`.
    """
    _quiet()
    if criu:
        _exit(SessionsRefused(NO_CRIU_FOR_A_SESSION))
        return
    from agent_runtimes.chat.commands.pause import remembered_line
    from agent_runtimes.sessions.addresses import parse_address

    try:
        place = place_of_address(address, server=server, token=_token())
        # The address as it is written (ULIDs uppercase), however it was typed.
        paused = _run(place.pause(parse_address(address).session_uid))
    except SessionsRefused as refused:
        _exit(refused)
        return
    if as_json:
        # The session as its runtime answers it, `state: paused`, with what
        # its memory was given (`remembered`).
        print(json.dumps(paused, indent=1))
        return
    turns = int(paused.get("turns") or 0)
    console.print(
        f"Paused {paused.get('address') or address} ({turns} turn{'s' if turns != 1 else ''}): "
        "its agent runs on, with its other sessions. "
        f"Go on with it: agent sessions resume {paused.get('address') or address}",
        markup=False,
    )
    said = remembered_line(paused.get("remembered") or {})
    if said:
        console.print(said, markup=False)


async def _resumed_where_kept(
    place: Any, session_uid: str, address: str, token: str, server: Optional[str]
) -> Dict[str, Any]:
    """Resume a session at ``place``; on Datalayer, one the runtime does not
    keep (its runtime relaunched or redeployed, the agent running on
    another) is imported there first from the conversation ai-agents keeps
    of it, then resumed: one read and one write more, only then.
    """
    from agent_runtimes.agent.cloud_sessions import (
        CloudSessionsRefused,
        kept_conversation,
    )
    from agent_runtimes.sessions.places import RuntimePlace
    from agent_runtimes.sessions.refused import SessionsRefused as Refused

    try:
        return dict(await place.resume(session_uid))
    except Refused as refused:
        if (
            refused.status != 404
            or not token
            or _on_a_runtime(server)
            or not isinstance(place, RuntimePlace)
        ):
            raise
        try:
            kept = await kept_conversation(token, address.upper())
        except CloudSessionsRefused as unread:
            raise Refused(502, str(unread)) from None
        if kept is None:
            raise
        if kept.get("kind") == "ended":
            raise Refused(
                409, f"Session {address} has ended: it is read, never resumed."
            ) from None
    await place.import_(session_uid, kept)
    return dict(await place.resume(session_uid))


@app.command(name="resume")
def resume(
    address: str = typer.Argument(..., help="The paused session's address."),
    as_json: bool = typer.Option(
        False, "--json", help="Print the resumed session as JSON."
    ),
    server: Optional[str] = _server_option(),
) -> None:
    """Resume a paused session on the agent that holds it, its conversation given back.

    The agent must run: a session paused with its agent (`agent runtimes
    pause`) comes back with `agent runtimes resume <uid>`.
    """
    _quiet()
    from agent_runtimes.sessions.addresses import parse_address

    try:
        token = _token()
        place = place_of_address(address, server=server, token=token)
        resumed = _run(
            _resumed_where_kept(
                place, parse_address(address).session_uid, address, token, server
            )
        )
    except SessionsRefused as refused:
        _exit(refused)
        return
    if as_json:
        # The session as its runtime answers it, `state: open`, with the
        # turns its resume gave back (`replayed`).
        print(json.dumps(resumed, indent=1))
        return
    replayed = int(resumed.get("replayed") or 0)
    console.print(
        f"Resumed {resumed.get('address') or address} ({resumed.get('state') or 'open'}): "
        f"{replayed} turn{'s' if replayed != 1 else ''} given back. "
        f"Go on with it: agent --connect {resumed.get('address') or address}",
        markup=False,
    )


@app.command(name="rm")
def rm(
    address: str = typer.Argument(
        "",
        help="The session's address. Without one, every session is gone through, each asked of in turn.",
    ),
    export_to: Optional[Path] = typer.Option(
        None, "--export", help="Write its conversation to this file first."
    ),
    yes: bool = typer.Option(
        False, "--yes", "-y", help="Do not ask (one named session only)."
    ),
    server: Optional[str] = _server_option(),
) -> None:
    """Remove a session for good, where it is kept: on this machine, or on Datalayer.

    A session on Datalayer is removed whether or not a runtime holds it; none is started.
    Nothing of it stays: `--export <file>` keeps its conversation in a file first.
    """
    _quiet()
    if not address:
        if yes:
            _exit(
                SessionsRefused(
                    "Name the session to delete without asking: `--yes` deletes one session, never all."
                )
            )
            return
        _delete_each()
        return
    try:
        if not yes and not _confirm(
            f"Delete session {address} for good? Nothing of it stays."
        ):
            console.print("Not deleted.")
            return
        console.print(
            delete_session(address, _token(), export_to, server), markup=False
        )
    except SessionsRefused as refused:
        _exit(refused)


def _delete_each() -> None:
    """`agent sessions rm` with no address: every session, asked of in turn."""
    import questionary

    from agent_runtimes.agent.paused import ON_THIS_MACHINE, paused_line

    token = _token()
    rows = every_session(token)
    if not rows:
        console.print("You have no session to delete.")
        return
    console.print(
        f"{len(rows)} session{'s' if len(rows) != 1 else ''}, newest first: for each, delete it, keep it, or stop.",
        markup=False,
    )

    def ask(row: Any) -> str:
        place = "this machine" if row.where == ON_THIS_MACHINE else "Datalayer"
        answer = questionary.select(
            f"{paused_line(row)} — {row.state}, on {place}",
            choices=[
                questionary.Choice("Keep it", DELETE_KEEP),
                questionary.Choice("Delete it for good", DELETE_YES),
                questionary.Choice("Stop", DELETE_STOP),
            ],
            default=DELETE_KEEP,
        ).ask()
        return answer or DELETE_STOP

    deleted, kept = delete_across(
        rows, token, ask, lambda line: console.print(line, markup=False)
    )
    console.print(f"Deleted {deleted}, kept {kept}.", markup=False)


def end_session(address: str, token: str) -> str:
    """End one session on Datalayer, as its person or the agent's owner
    (``POST …/sessions/{address}/end``): its conversation kept as ended,
    the invites still standing into it revoked. What is said of it.

    Raises
    ------
    SessionsRefused
        Signed out, no such session of yours, ended already, or refused, in
        ai-agents' sentence.
    """
    import httpx

    from agent_runtimes.agent.cloud_sessions import (
        _TRANSPORT,
        CloudSessionsRefused,
        _ai_agents_url,
    )
    from agent_runtimes.sessions.addresses import NotAnAddress, parse_address

    try:
        said = str(parse_address(address)).upper()
    except NotAnAddress as wrong:
        raise SessionsRefused(str(wrong)) from None
    if not token:
        raise SessionsRefused(
            "Sign in to end a session on Datalayer: `datalayer login`."
        )
    try:
        with httpx.Client(
            headers={"Authorization": f"Bearer {token}"},
            timeout=30.0,
            transport=_TRANSPORT,
        ) as http:
            answered = http.post(
                f"{_ai_agents_url()}/api/ai-agents/v1/agents/sessions/{said}/end"
            )
    except CloudSessionsRefused as refused:
        raise SessionsRefused(str(refused)) from None
    except httpx.HTTPError as error:
        raise SessionsRefused(
            f"Session {said} was not ended: Datalayer could not be reached ({type(error).__name__})."
        ) from None
    try:
        body = answered.json() if answered.content else {}
    except ValueError:
        body = {}
    body = body if isinstance(body, dict) else {}
    if answered.status_code >= 300:
        raise SessionsRefused(
            str(body.get("detail") or "")
            or f"Session {said} was not ended ({answered.status_code})."
        )
    by = " as the agent's owner" if body.get("by") == "agent_owner" else ""
    return (
        f"Ended {said}{by}: its conversation is kept, read only "
        f"(`agent sessions show {said}`), and its invites are revoked."
    )


@app.command(name="end")
def end(
    address: str = typer.Argument(..., help="The session's address."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Do not ask."),
) -> None:
    """End one session on Datalayer, open or paused, for good.

    Its person or the agent's owner ends it: nobody posts in it again, its
    conversation is kept read only, and the invites into it are revoked.
    `agent sessions rm` deletes it instead.
    """
    _quiet()
    try:
        if not yes and not _confirm(
            f"End session {address}? Nobody posts in it again; its conversation is kept."
        ):
            console.print("Not ended.")
            return
        console.print(end_session(address, _token()), markup=False)
    except SessionsRefused as refused:
        _exit(refused)


@app.command(name="fork")
def fork(
    address: str = typer.Argument(..., help="The session's address."),
    at: Optional[int] = typer.Option(
        None, "--at", help="How many of its messages the fork keeps; all unsaid."
    ),
    name: str = typer.Option("", "--name", help="The fork's name."),
    mode: str = typer.Option(
        "",
        "--mode",
        help="The fork's mode, team or session; its source's when not said.",
    ),
    server: Optional[str] = _server_option(),
) -> None:
    """Fork a session: a new session of the same agent sharing its history up to a message.

    A session's mode is fixed: `--mode` makes the fork in the other mode,
    from the conversation so far.
    """
    _quiet()
    try:
        mode = _mode_said(mode) if mode else ""
        place = place_of_address(address, server=server, token=_token())
        forked = _run(
            place.fork(address.rpartition(":")[2], at=at, name=name, mode=mode)
        )
    except SessionsRefused as refused:
        _exit(refused)
        return
    console.print(
        f"Forked as {forked.get('address')} ({forked['mode']} mode, {forked.get('turns')} turn{'s' if forked.get('turns') != 1 else ''}). "
        f"Go on from it: {_go_on(str(forked.get('state') or 'open'), str(forked.get('address')))}",
        markup=False,
    )


@app.command(name="export")
def export(
    address: str = typer.Argument(..., help="The session's address."),
    to: Optional[Path] = typer.Option(
        None, "--to", help="The file; <agent>-<session>.session.json beside you unsaid."
    ),
    agent: str = _agent_option(),
    server: Optional[str] = _server_option(),
) -> None:
    """Export a session's conversation as JSON: its address, details, messages and usage.

    A paused or ended session on Datalayer, and another person's of an agent
    you own, as Datalayer keeps it: each of the person's messages with who
    wrote it (metadata.author).
    """
    _quiet()
    try:
        place, kept = reached_session(
            address, server=server, token=_token(), agent=agent
        )
        exported = (
            {key: value for key, value in kept.items() if key != "success"}
            if kept is not None
            else _run(place.export(address.rpartition(":")[2]))
        )
    except SessionsRefused as refused:
        _exit(refused)
        return
    path = to or Path(f"{address.replace(':', '-')}.session.json")
    path.write_text(json.dumps(exported, indent=1), encoding="utf-8")
    console.print(
        f"Exported {exported.get('address')}: {len(exported.get('messages') or [])} messages → {path}.",
        markup=False,
    )


@app.command(name="messages")
def messages(
    address: str = typer.Argument(
        ..., help="The session's address, <agent>:<session>."
    ),
    cloud: bool = typer.Option(
        False, "--cloud", help="A session on Datalayer, whatever this machine holds."
    ),
    agent: str = _agent_option(),
    as_json: bool = typer.Option(
        False, "--json", help="Print its messages and turns as JSON."
    ),
    server: Optional[str] = _server_option(),
) -> None:
    """Read a session's messages, each of the person's with who wrote it.

    From the runtime that runs it; a paused or ended one as Datalayer keeps
    it. The agent's owner reads every person's session of it.
    """
    _quiet()
    try:
        place, kept = reached_session(
            address, server=server, token=_token(), cloud=cloud, agent=agent
        )
        thread = thread_of(address, place, kept)
    except SessionsRefused as refused:
        _exit(refused)
        return
    if as_json:
        print(json.dumps({**thread, "turns": said_turns(thread["messages"])}, indent=1))
        return
    print_thread(thread)


@app.command(name="who")
def who(
    address: str = typer.Argument(
        ..., help="The session's address, <agent>:<session>."
    ),
    cloud: bool = typer.Option(
        False, "--cloud", help="A session on Datalayer, whatever this machine holds."
    ),
    agent: str = _agent_option(),
    as_json: bool = typer.Option(
        False, "--json", help="Print who is connected as JSON."
    ),
    server: Optional[str] = _server_option(),
) -> None:
    """Who is connected to a session now: role, channels and since when.

    Each person once, their role (Owner or Collaborator), the channels they
    are connected from (web, cli, slack…) and since when.

    Read from the runtime that runs it, by whoever reads the session: its
    person, the agent's owner, the people it is shared with. A session no
    runtime runs (paused, ended) has nobody connected.
    """
    from agent_runtimes.sessions.places import RuntimePlace
    from agent_runtimes.sessions.presence import connected_line

    _quiet()
    try:
        place, kept = reached_session(
            address,
            server=server,
            token=_token(),
            cloud=cloud,
            agent=agent,
            live=True,
        )
        said: Dict[str, Any] = (
            _run(place.presence(address.rpartition(":")[2]))
            if kept is None and isinstance(place, RuntimePlace)
            else {
                "address": address.upper(),
                "held": False,
                "connected": 0,
                "people": [],
            }
        )
    except SessionsRefused as refused:
        _exit(refused)
        return
    if as_json:
        print(json.dumps(said, indent=1))
        return
    people = list(said.get("people") or [])
    where = f"Session {str(said.get('address') or address).upper()}"
    if not people:
        console.print(
            f"Nobody is connected to {where[0].lower()}{where[1:]}"
            + ("." if said.get("held") else ": no runtime runs it."),
            markup=False,
        )
        return
    console.print(
        f"Connected to {where[0].lower()}{where[1:]} ({len(people)})", markup=False
    )
    for person in people:
        console.print(f"  {connected_line(person)}", markup=False, highlight=False)


@app.command(name="join")
def join(
    address: str = typer.Argument(
        ..., help="The session's address, <agent>:<session>."
    ),
    say: List[str] = typer.Option(
        [],
        "--say",
        help="A message to post in it as yourself; said again for more, each its own turn.",
    ),
    in_my_name: bool = typer.Option(
        False,
        "--in-my-name",
        help="Let this session's agent act in your name for 90 days, in what it reaches "
        "for who uses it, before you post (ended in Settings, In your name, or with "
        "`agent permissions in-my-name end`).",
    ),
    agent: str = _agent_option(),
    server: Optional[str] = _server_option(),
) -> None:
    """Join a session of an agent you own, or one shared with you: read it, then post in it.

    You post as yourself, in a session of an agent you own or one shared
    with you to write in; one shared with you to read is printed, and
    nothing is posted in it. Prints its conversation so far, each message with who wrote it, then
    posts each --say in turn and prints the agent's answer. A --say that
    names other agents (`@name`) then prints what becomes of each, as the
    session tells it: a quiet line while it works, its answer, or why it
    was not run; it ends once each answered or was refused, and says on
    standard error which one no word came of. Exits 1 when a named agent
    was not run, once every --say is posted. In a terminal
    with no --say, asks for each message until an empty line, and prints
    what the others in the session say as they say it — each person's
    message led by their emoji (else their handle) — and the agent's answers
    to them. A paused or ended session is read only: `agent sessions
    messages <address>`. At that prompt, `/collaborators`, `/who`,
    `/channels` and `/policy` show the agent's owner and collaborators and
    who the session is shared with, who is connected to it now and from
    where, its channels and the policy in force (`/policy all` lists the
    denied tools too), and post nothing. Who
    comes and leaves is said in a quiet line.

    Under the conversation, who is in the session (people and agents, ●
    there now, ○ gone) and the agents `@` completes, read once. Another
    agent's message prints as `🔬 Researcher (agent) › …`, and a quiet line
    says it is at work while it answers.

    A deployed agent reaches some servers in the name of whoever talks to it
    (``as: user``), and only for a person who let it act in their name: your
    turn goes without them until you do, said on standard error after its
    answer. --in-my-name lets it, once, before your first post.
    """
    from agent_teams.mentions.names import mentions_of, named_in

    from agent_runtimes.agent.launch import interactive
    from agent_runtimes.commands.policy_view import session_command
    from agent_runtimes.sessions.places import RuntimePlace

    _quiet()
    token = _token()
    try:
        place, kept = reached_session(
            address, server=server, token=token, agent=agent, live=True
        )
        # Whom `@` mentions there, read beside its conversation (`chat.mentions`).
        mentionable = (
            _mentionable_later(place, address.rpartition(":")[2])
            if (not say or any(named_in(text) for text in say))
            and kept is None
            and isinstance(place, RuntimePlace)
            else None
        )
        thread = thread_of(address, place, kept)
    except SessionsRefused as refused:
        _exit(paused_said(refused, address, token))
        return
    print_thread(thread)
    if kept is not None or not isinstance(place, RuntimePlace):
        if say:
            _exit(
                SessionsRefused(
                    f"Session {address} is {thread.get('state') or 'not running'} with no runtime "
                    "running it: it is read, not joined."
                    if kept is not None
                    else f"Session {address} is on this machine: go on with it with "
                    f"`{_go_on(str(thread.get('state') or ''), address)}`."
                )
            )
        return
    if thread["state"] != "open":
        if say:
            _exit(
                SessionsRefused(
                    f"Session {address} is {thread['state']}: it is read, not joined."
                )
            )
        return
    if thread.get("shared") and thread.get("shared_level") != "execute":
        to_read = SessionsRefused(SHARED_TO_READ.format(address=address))
        if say:
            _exit(to_read)
        console.print(str(to_read), markup=False, highlight=False)
        return

    # Said from the terminal: the others see it in its presence, and the
    # agent's hint names this command (`acting.goes_without_instruction`).
    from agent_runtimes.sessions.presence import CHANNEL_HEADER

    place.headers = {**place.headers, CHANNEL_HEADER: "cli"}

    # A --say that names agents: what becomes of each (at work, its answer,
    # why it was not run) is heard on the session's socket, connected before
    # the post so nothing of it is missed.
    session_uid = address.rpartition(":")[2]
    named: List[List[Any]] = [[] for _ in say]
    # A name on no list (an attached agent that is away): why it was not run
    # is told on the same socket, at once.
    unlisted: List[List[str]] = [[] for _ in say]
    # Whether who may be named was read: only then is a name said to be no member's.
    listed = False
    own = address.partition(":")[0]
    if say and mentionable is not None:
        read = _mentionable_read(mentionable)
        listed = read is not None
        agents = read or []
        # A native agent invited that has not joined: refused here, with the
        # server's reason, before anything is posted.
        not_joined = [line for text in say for line in invited_names(text, agents)]
        if not_joined:
            _exit(SessionsRefused("\n".join(not_joined)))
        named = [mentions_of(text, agents, own=own) for text in say]
        unlisted = [unlisted_names(text, agents) for text in say]
    heard = None
    if any(named) or any(unlisted):
        heard, ready = hear_said(place.base, token, session_uid, own)
        ready.wait(5)

    def post(text: str, mentioned: Sequence[Any] = (), away: Sequence[str] = ()) -> int:
        # How many times the poster was told an agent they named was not run.
        refused = 0
        answered = _run(say_hearing_holds(place, text, session_uid, token))
        if answered["status"] == "refused":
            raise SessionsRefused(answered["failure_cause"])
        if answered["status"] == "failed":
            raise SessionsRefused(
                f"The turn failed: {answered['failure_cause'] or 'unsaid'}."
            )
        if not answered.get("for_others"):
            # For other agents alone, the session's own agent says nothing:
            # what becomes of each one named is printed below.
            console.print(f"agent: {answered['answer']}", markup=False, highlight=False)
        if mentioned and heard is not None:
            from agent_runtimes.sessions.said import MentionsFollowed, uid_of_token

            refused = await_mentions(
                heard, MentionsFollowed(mentioned, uid_of_token(token)), address
            )
        elif away and heard is not None:
            from agent_runtimes.sessions.said import uid_of_token

            refused = told_refusals(heard, uid_of_token(token))
        if not refused:
            # A name on no list that the session said nothing of: one line.
            # One it refused was said why above, in the session's own
            # sentence, and is not said a second time in other words.
            for name in away if listed else ():
                if name != own.lower():
                    errors.print(
                        NAMES_NO_OTHER.format(name=name), markup=False, highlight=False
                    )
        if answered.get("goes_without"):
            # The turn's stream said it: the runtime left them out of this turn.
            from agent_runtimes.commands.ask import _without

            errors.print(
                _without("The agent", list(answered["goes_without"])),
                markup=False,
                highlight=False,
            )
        if answered["status"] == "waiting":
            console.print(
                "The agent asks something: answer it with --say.", markup=False
            )
        return refused

    try:
        if in_my_name:
            let_act_in_session(place, address.rpartition(":")[2], token)
        not_run = sum(
            [post(text, named[at], unlisted[at]) for at, text in enumerate(say)]
        )
        if not_run:
            # Each --say was posted; a script reads that a named agent was not run.
            raise typer.Exit(1)
        # Who is in the session now, as its socket last told it (`/who`).
        seen: Dict[str, Any] = {}
        ask = None
        if not say and interactive():
            from agent_runtimes.chat.mentions import MentionCompleter, mention_prompt
            from agent_runtimes.chat.welcome import SessionRoster
            from agent_runtimes.sessions.said import uid_of_token

            # Who is in it: who wrote so far, then who the socket says.
            roster = SessionRoster(uid_of_token(token))
            for turn in said_turns(thread["messages"]):
                roster.saw(turn.get("author"))
            agents = _mentionable_of(mentionable)
            roster.mentionable = agents
            ask = mention_prompt(MentionCompleter(agents))
            # What the others say, printed as they say it.
            follow_said(
                place.base,
                token,
                address.rpartition(":")[2],
                seen,
                roster,
                address.partition(":")[0],
            )
        while ask is not None:
            text = ask("you: ")
            if not text.strip():
                break
            # A line of the session's own (/collaborators, /channels, /policy)
            # is answered here, never posted.
            if session_command(
                console, text, address, token, present=lambda: seen.get("people")
            ):
                continue
            post(text)
    except SessionsRefused as refused:
        _exit(refused)


def _mentionable_later(place: Any, session_uid: str) -> Any:
    """Read whom ``@`` mentions in a session on a runtime, in a thread of
    its own, while the rest of the join is read (`chat.mentions`).

    Parameters
    ----------
    place : RuntimePlace
        The runtime that holds the session.
    session_uid : str
        The session's ULID.

    Returns
    -------
    concurrent.futures.Future
        The agents, or `MentionsRefused`.
    """
    from concurrent.futures import ThreadPoolExecutor

    from agent_runtimes.chat.mentions import mentionable_url, read_mentionable

    pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="mentionable")
    future = pool.submit(
        read_mentionable, mentionable_url(place.url, session_uid), place.headers
    )
    pool.shutdown(wait=False)
    return future


def _mentionable_read(future: Any) -> Optional[List["Mentionable"]]:
    """The agents a `_mentionable_later` read; None when they were not read,
    why said once on standard error.
    """
    from agent_runtimes.chat.mentions import MentionsRefused

    if future is None:
        return None
    try:
        read: List["Mentionable"] = future.result()
        return read
    except MentionsRefused as refused:
        errors.print(str(refused), markup=False, highlight=False)
        return None


def _mentionable_of(future: Any) -> List["Mentionable"]:
    """The agents a `_mentionable_later` read, else none, why said on standard error."""
    return _mentionable_read(future) or []


def let_act_in_session(place: Any, session_uid: str, token: str) -> None:
    """Let the agent of a session on a runtime act in the caller's name
    (`hosted.let_act`, what `agent ask --in-my-name` does): the deployment
    and its principal are what the runtime says the session acts as.

    Raises
    ------
    SessionsRefused
        Signed out; a session of no deployment (a Preview, an agent run as
        such: it already acts as the person); or IAM's refusal, in its sentence.
    """
    import httpx

    from agent_runtimes.agents.hosted import AtAddress, HostedRefused, let_act

    if not token:
        raise SessionsRefused(
            "--in-my-name needs you signed in on Datalayer (`datalayer sign in`): "
            "nothing was posted."
        )
    said = _run(place.get(session_uid))
    acts_as = said.get("acts_as") or {}
    deployment_uid = str(acts_as.get("deployment_uid") or "")
    principal_uid = str(acts_as.get("uid") or "")
    if acts_as.get("kind") != "principal" or not deployment_uid or not principal_uid:
        raise SessionsRefused(
            "--in-my-name is for a session of a deployed agent: this one is not, "
            "nothing was posted."
        )
    http, iam_url = _iam(token)
    try:
        let_act(
            http,
            iam_url,
            AtAddress(
                slug="",
                name=str((said.get("agentspec") or {}).get("name") or "The agent"),
                agent_uid=place.agent_uid,
                deployment_uid=deployment_uid,
                principal_uid=principal_uid,
                version=int((said.get("instance") or {}).get("version") or 0),
                owner=not said.get("joinable"),
            ),
        )
    except (HostedRefused, httpx.HTTPError) as refused:
        raise SessionsRefused(
            f"The agent was not let act in your name, nothing was posted: {refused}"
        ) from None


def _iam(token: str) -> Tuple[Any, str]:
    """An HTTP client signed as the person, and IAM's address: what names the
    people, teams and organizations a session is shared with, and where they
    let an agent act in their name; a test's to replace.
    """
    import httpx
    from datalayer_core.utils.urls import DatalayerURLs

    return (
        httpx.Client(timeout=20.0, headers={"Authorization": f"Bearer {token}"}),
        str(DatalayerURLs.from_environment().iam_url or ""),
    )


def _shared_principal(
    http: Any,
    iam_url: str,
    people: Any,
    kind: str,
    who: str,
    kept: Mapping[str, Any],
    remove: bool,
) -> str:
    """The uid of who a session is shared with, or no more with: one of the
    agent's collaborators by the uid its listing says, else a person by
    their handle, a team or an organization of yours by its handle.
    """
    from agent_runtimes.commands.agent_list import _principal

    said = who.strip().lstrip("@")
    for one in kept.get("collaborators") or []:
        if one.get("kind") == kind and str(one.get("uid") or "") == said:
            return said
    return _principal(http, iam_url, people, kind, who, kept, remove)


def collaborators_say(kept: Mapping[str, Any], people: Any = None) -> str:
    """Who a session may be shared with, on one line: the agent's
    collaborators, each with the most a session gives them.
    """
    if kept.get("everyone"):
        return "anybody on Datalayer (the agent is open to everyone)"
    named = [
        f"{one.get('kind')} "
        f"{people.name_of(str(one.get('kind')), str(one.get('uid'))) if people else one.get('uid')} "
        f"(up to {one.get('level')})"
        for one in kept.get("collaborators") or []
    ]
    return ", ".join(named) or (
        "nobody: the agent's owner first shares the agent (`agent share <agent> --user <who>`)"
    )


@app.command(name="share")
def share(
    address: str = typer.Argument(
        ..., help="The session's address, <agent>:<session>."
    ),
    team: List[str] = typer.Option(
        [],
        "--team",
        "-t",
        help="A team among the agent's collaborators, by uid or handle. Repeatable.",
    ),
    organization: List[str] = typer.Option(
        [],
        "--organization",
        "-o",
        help="An organization among the agent's collaborators, by uid or handle. Repeatable.",
    ),
    user: List[str] = typer.Option(
        [],
        "--user",
        "-u",
        help="A person among the agent's collaborators, by uid or handle. Repeatable.",
    ),
    level: str = typer.Option(
        "execute",
        "--level",
        "-l",
        help="What they may do: view (read it) or execute (read it and write in it).",
    ),
    remove: bool = typer.Option(
        False, "--remove", help="Share it with them no more, at any level."
    ),
    show: bool = typer.Option(
        False, "--show", help="Show who it is shared with, and change nothing."
    ),
    as_json: bool = typer.Option(
        False, "--json", help="Print who it is shared with as JSON."
    ),
) -> None:
    """Share a session with a team, an organization or a person.

    Yours to say for a session you opened, and the agent's owner's for any
    session of the agent. A session is shared within the agent's
    collaborators — whom the agent's owner names with `agent share` — and
    at no more than the agent gives each: somebody who only sees the agent
    reads its sessions. Naming nobody shows who it is shared with and who
    it may be shared with. Each is at one level: naming them again moves
    them. They list it with `agent sessions ls --shared`, read it with
    `agent sessions messages`, and write in it with `agent sessions join`.
    """
    from agent_runtimes.agent.cloud_sessions import session_sharing
    from agent_runtimes.agents.hosted import (
        HostedRefused,
        read_people,
        shared_with,
        sharing_says,
    )

    _quiet()
    asked = [("team", t) for t in team]
    asked += [("organization", o) for o in organization]
    asked += [("user", u) for u in user]
    try:
        if level not in SHARED_LEVELS:
            raise SessionsRefused(f"--level is view or execute, not {level!r}.")
        if show and (asked or remove):
            raise SessionsRefused("--show changes nothing: say it alone.")
        if remove and not asked:
            raise SessionsRefused(
                "Say who it is shared with no more: --team, --organization or --user."
            )
        token = _token()
        if not token:
            raise SessionsRefused(
                "A session on Datalayer is shared signed in: `datalayer sign in`."
            )
        kept = _cloud(session_sharing(token, address))
        http, iam_url = _iam(token)
        try:
            people = read_people(http, iam_url)
            if asked:
                named = [
                    (
                        kind,
                        _shared_principal(
                            http, iam_url, people, kind, who, kept, remove
                        ),
                    )
                    for kind, who in asked
                ]
                said = shared_with(kept["sharing"], level, named, remove=remove)
                kept = _cloud(session_sharing(token, address, said))
        except HostedRefused as refused:
            raise SessionsRefused(str(refused)) from None
    except SessionsRefused as refused:
        _exit(refused)
        return
    sharing = kept.get("sharing") or {}
    if as_json:
        print(
            json.dumps(
                {
                    "address": address.upper(),
                    "audience": kept.get("audience"),
                    "shared_by_uid": kept.get("shared_by_uid"),
                    "sharing": sharing,
                    "collaborators": kept.get("collaborators") or [],
                    "everyone": bool(kept.get("everyone")),
                },
                indent=1,
            )
        )
        return
    principals_named = NamedPrincipals(kept.get("names") or {}, people)
    console.print(
        f"Session {address.upper()} is shared with: {sharing_says(sharing, principals_named)}.",
        markup=False,
        highlight=False,
    )
    console.print(
        (
            "Its person and the agent's owner say whom it is shared with, not you."
            if kept.get("may_share") is False
            else f"It may be shared with: {collaborators_say(kept, principals_named)}."
        ),
        markup=False,
        highlight=False,
    )


@app.command(name="import")
def import_(
    agent: str = typer.Argument(
        ..., help="The agent to import onto: an agentspec id, or an agent's ULID."
    ),
    file: Path = typer.Argument(
        ..., help="A .session.json file, as `export` writes it."
    ),
    replace: bool = typer.Option(
        False, "--replace", help="Write over a session kept under the same uid."
    ),
    server: Optional[str] = _server_option(),
) -> None:
    """Import a session's conversation onto an agent, under its own session uid.

    Into this machine's files, onto the runtime ``--server`` names, or,
    signed in, onto the running runtime that runs the agent of that ULID on
    Datalayer.
    """
    _quiet()
    if not file.is_file():
        _exit(SessionsRefused(f"There is no file {file}."))
        return
    try:
        exported = json.loads(file.read_text(encoding="utf-8"))
    except ValueError as wrong:
        _exit(SessionsRefused(f"{file} is not JSON: {wrong}"))
        return
    if not isinstance(exported, dict) or not exported.get("session_uid"):
        _exit(
            SessionsRefused(
                f"{file} is not a session's export: it names no session_uid."
            )
        )
        return
    session_uid = str(exported["session_uid"])
    try:
        if not _on_a_runtime(server):
            # An agent's ULID that is not this machine's: the runtime that runs it on Datalayer.
            server = _cloud_runtime_of(agent) or None
        if _on_a_runtime(server):
            place = runtime_place(
                server or "", runtime_agent_uid(server, agent, _token()), _token()
            )
        else:
            place = local_place(agent)
        imported = _run(place.import_(session_uid, exported, replace=replace))
    except SessionsRefused as refused:
        _exit(refused)
        return
    console.print(
        f"Imported as {imported.get('address')} ({imported.get('turns')} turn{'s' if imported.get('turns') != 1 else ''}, "
        f"{imported.get('locality')}). "
        f"Go on with it: {_next_command(imported)}",
        markup=False,
    )


# A session's channels: `agent sessions channels …`, a module of its own.
from agent_runtimes.commands.session_channels import (  # noqa: E402
    app as _channels_app,
)

app.add_typer(_channels_app)

# A session's board and its wake-ups: `agent sessions board …`, `agent sessions wakeups …`.
from agent_runtimes.commands.session_board import app as _board_app  # noqa: E402
from agent_runtimes.commands.session_wakeups import app as _wakeups_app  # noqa: E402

app.add_typer(_board_app)
app.add_typer(_wakeups_app)


@app.command(name="request")
def request_state(
    address: str = typer.Argument(
        ..., help="The session's address, <agent>:<session>."
    ),
    request: str = typer.Argument(
        ..., help="The message sent to an agent, by its request id."
    ),
) -> None:
    """Say the state of a message sent to an agent in a session, in one line.

    One call of the MCP server (`team_request_status`). A turn that stopped
    on an approval says so, and who has to answer (its task is
    `input_required`): its time to answer does not run meanwhile.
    """
    from agent_runtimes.commands.session_board import request_statuses, task_line

    try:
        [status] = request_statuses(address, [{"request_id": request}])
    except SessionsRefused as refused:
        _exit(refused)
        return
    console.print(task_line(status), markup=False, highlight=False)
    if status.get("state") == "refused" or status.get("task") in (
        "failed",
        "cancelled",
    ):
        raise typer.Exit(1)


@app.command(name="stop")
def stop(
    address: str = typer.Argument(
        ..., help="The session's address, <agent>:<session>."
    ),
    wake_ups: bool = typer.Option(
        False,
        "--wake-ups",
        help="End the wake-ups pending in the session too.",
    ),
) -> None:
    """Stop the chains running in a session of an agent team, on purpose.

    One call of the MCP server (`team_stop`), as yourself: anybody who
    writes in the session stops its chains. A message not started yet is
    refused; a turn that is running finishes, and asks nobody further. A
    new message stops nothing. With --wake-ups, the wake-ups pending in the
    session are ended with them.
    """
    from agent_runtimes.commands.session_board import first_of, with_team

    async def go(client: Any) -> Dict[str, Any]:
        return first_of(
            await client.call("team_stop", session=address, wake_ups=wake_ups)
        )

    try:
        answered = with_team(go)
    except SessionsRefused as refused:
        _exit(refused)
        return
    console.print(stop_line(answered, wake_ups), markup=False, highlight=False)


def stop_line(answered: Mapping[str, Any], wake_ups: bool = False) -> str:
    """Say what ``team_stop`` answered in a line: the chains stopped, and
    the wake-ups ended when they were asked for.
    """
    stopped = int(answered.get("stopped") or 0)
    said = (
        f"Stopped {stopped} chain{'s' if stopped != 1 else ''}: a turn that is "
        "running finishes, and asks nobody further."
        if stopped
        else "No chain was running in this session."
    )
    if wake_ups:
        ended = int(answered.get("wake_ups") or 0)
        said += (
            f" Ended {ended} wake-up{'s' if ended != 1 else ''}."
            if ended
            else " No wake-up was pending."
        )
    return said


# Your own agent in a session: `agent sessions invite | attach | wait`.
from agent_runtimes.commands.session_attach import register as _attach  # noqa: E402

_attach(app)


__all__ = [
    "SessionsRefused",
    "app",
    "everyones_rows",
    "shared_rows",
    "reached_session",
    "said_turns",
    "delete_session",
    "listed_sessions",
    "local_place",
    "place_of_address",
    "print_sessions_table",
    "runtime_place",
    "session_line",
    "show_lines",
    "use_client",
]


if __name__ == "__main__":  # pragma: no cover
    sys.exit(app())
