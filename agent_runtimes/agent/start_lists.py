# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""What `agent` lists as it starts on Datalayer: your agents, each with its sessions.

A tree, read from what the web lists:

- **Agents**: your own agents (`agent ls`: the Operator's Agent objects you
  own, never a demo), running, paused, draft or failed: what the Studio's
  agents page lists. An agent's line says its state and where it runs:
  personal, a team or an organization, who the agent runs as and is billed
  to (its ``launch.billing_entity``). It is a heading, never picked.
- **Sessions**, under their agent: the open and paused sessions the Operator
  holds for you (`cloud_sessions.live_sessions`, what the home's Sessions
  lists) and, for each agent of yours that is published (a deployment that
  is not a preview), your collaborators' open and paused sessions with it,
  read only (``GET /api/ai-agents/v1/agents/sessions?agentspec_uid=…&
  everyone=true``, the owner's listing). A session a test opened is left
  out, as the web leaves it out. Your sessions with an agent that is not
  yours hang under that agent's name, *shared with you*.
- **New session**, the last line under an agent, then **New agent**, the
  last lines of the tree.

Picked, an open session is opened and a paused one resumed; *New session*
under a running agent starts one (an always-on agent's at its address, as
`agent connect` talks to it), under a paused one after resuming it. What a
terminal does not open is listed all the same, greyed, with why: a
collaborator's session (read on the web), a failed agent. A draft has never
run: *Launch it* under it launches it on Datalayer, from this terminal.

An agent with more than `SESSIONS_PER_AGENT` sessions lists its newest,
then a line saying how many are not shown (picked, it opens them all in the
sessions picker, `agent --resume`).

A list that cannot be read is a refusal in one sentence (`CloudRefused`):
the start never goes on with half of what is yours.
"""

from __future__ import annotations

import asyncio
import shutil
import textwrap
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from agent_runtimes.agent.paused import NO_NAME, WEB_SESSIONS, _ago
from agent_runtimes.agent.session_table import cut

#: The question the start asks.
START_QUESTION = (
    "Your agents on Datalayer and their sessions: go on with a session, "
    "start a new one, or launch a new agent."
)

#: The group of a state, as the Studio lists an agent: starting and resuming
#: are running, pausing is paused.
STATE_OF_PHASE = {
    "starting": "running",
    "running": "running",
    "resuming": "running",
    "pausing": "paused",
    "paused": "paused",
    "draft": "draft",
    "failed": "failed",
}

#: The order agents are listed in, by state: as the Studio's agents page.
STATE_ORDER = ("running", "paused", "draft", "failed")

#: The mark of a state, before its word.
MARKS = {
    "open": "●",
    "running": "●",
    "paused": "◐",
    "draft": "○",
    "failed": "✗",
}

#: How many of your published agents' collaborators' sessions are read, and
#: how many sessions of each: as many as the home reads.
OWNED_ASKED = 8
EVERYONE_LIMIT = 20

#: What a row a terminal does not open says, short, in its last column.
READ_ONLY = "read only"
NO_RUNTIME_WHY = "no runtime left"
ALWAYS_ON_WHY = "always-on: open it on the web"

#: What picking a running agent does.
NEW_SESSION = "start a new session"

#: The line under an agent that starts a new session with it, and what it
#: adds for a paused agent.
NEW_SESSION_ROW = "New session"
RESUMES_AGENT = "resumes the agent"

#: The line under a draft that launches it.
LAUNCH_DRAFT_ROW = "Launch it"

#: The line that launches a new agent.
NEW_AGENT_ROW = "New agent"

#: Said beside an agent that is not yours, whose sessions of yours are listed.
NOT_YOURS = "shared with you"

SEPARATOR_DOT = "·"

#: How many sessions are listed under one agent; more are cut to the newest,
#: with a line for the others.
SESSIONS_PER_AGENT = 5

#: How the tree is drawn (prompt_toolkit styles).
DIM = "fg:#808080"
NEW_STYLE = "fg:ansicyan bold"
STATE_STYLES = {
    "open": "fg:ansigreen",
    "running": "fg:ansigreen",
    "paused": "fg:ansiyellow",
    "draft": DIM,
    "failed": "fg:ansired",
}

#: The question's style: questionary marks a line that is not picked with
#: ``- ``, hidden here so the tree's lines start at one column.
TREE_STYLE = [("disabled", "hidden"), ("pointer", "fg:ansicyan bold")]

#: The value of the row that stands for the sessions not shown.
MORE_SESSIONS = "sessions:more"

#: Said under the lists, for the greyed rows shown.
READ_ONLY_SAID = (
    "Read only: a collaborator's session with one of your agents, read on the web "
    f"at {WEB_SESSIONS}."
)


@dataclass(frozen=True)
class StartSession:
    """An open or paused session, as the start lists it."""

    address: str
    uid: str
    agent_uid: str
    state: str
    """``open`` or ``paused``."""
    name: str
    agent: str
    """Its agent's name."""
    moment: str
    """When it last moved (ISO 8601): its last activity, else when it started."""
    yours: bool
    held_by: str
    """The uid of the person whose session it is."""
    runs_as: str
    """Where its agent runs, in words: ``personal``, ``team <handle>``, ``organization <handle>``."""
    runtime: str = ""
    """The runtime it runs on (lowercase uid), ``""`` when it names none."""
    runs_on: str = ""
    """``runtime``, ``agentcore``, ``team_run``, or ``""``."""


@dataclass(frozen=True)
class StartAgent:
    """One of your agents, as the start lists it."""

    uid: str
    name: str
    state: str
    """``running``, ``paused``, ``draft`` or ``failed`` (`STATE_OF_PHASE`)."""
    phase: str
    """The Operator's phase: ``starting``, ``pausing``… are said as they are."""
    runs_as: str
    runtime: str = ""
    """Its runtime (lowercase uid), ``""`` when it has none."""
    reason: str = ""
    """The Operator's reason, for a failed agent or one paused with no runtime."""
    address: str = ""
    """Its agent address (``https://<slug>.agent.<domain>``) when it is
    deployed and answers there, ``""`` otherwise: where an always-on agent's
    new session is started."""


@dataclass(frozen=True)
class StartLists:
    """Your sessions and your agents, read before the start's question."""

    sessions: List[StartSession]
    agents: List[StartAgent]
    phases: Dict[str, str] = field(default_factory=dict)
    """The phase of each runtime, by its lowercase uid, as its Agent says it."""


class GoOnWith(Exception):
    """
    A pick `agent` goes on with as ``agent <arguments>``.

    The arguments are ``--connect <address>`` (an open session, or an agent
    whose runtime the start does not reach itself), ``--resume <address>`` (a
    paused session), ``connect <agent address>`` (a
    new session on an always-on agent, at its address) or ``--resume`` alone
    (the sessions picker, for the sessions the start does not show).
    """

    def __init__(self, arguments: List[str]) -> None:
        super().__init__(" ".join(arguments))
        self.arguments = arguments


# --- words ------------------------------------------------------------------------


def runs_as_said(entity: Mapping[str, Any], me: str = "") -> str:
    """Where an agent runs, in a few words: ``personal``, ``team <handle>``,
    ``organization <handle>``; a person's other than yours names its handle.
    """
    kind = str(entity.get("type") or "")
    uid = str(entity.get("uid") or "")
    handle = str(entity.get("handle") or "") or uid[:8].lower()
    if kind == "user":
        if not uid or not me or uid == me:
            return "personal"
        return f"personal, @{handle}"
    if kind == "team":
        return f"team {handle}"
    if kind == "organization":
        return f"organization {handle}"
    return "—"


def whose_said(row: StartSession) -> str:
    """Whose a session is: ``you``, or a short handle of the person (never the whole uid)."""
    if row.yours:
        return "you"
    return f"@{row.held_by[:8].lower()}" if row.held_by else "someone"


def age_said(moment: str, now: Optional[datetime] = None) -> str:
    """How old, short: ``5m``, ``3h``, ``2d``, ``now``."""
    said = _ago(moment, now)
    if not said:
        return ""
    if said == "just now":
        return "now"
    count, unit = said.split()[:2]
    return f"{count}{unit[0]}"


# --- reading ----------------------------------------------------------------------


def _moment(value: Any) -> str:
    """A moment as the rows say it (ISO 8601): an epoch in seconds is turned into one."""
    if value in (None, ""):
        return ""
    try:
        return datetime.fromtimestamp(float(value), tz=timezone.utc).isoformat()
    except (TypeError, ValueError):
        return str(value)


def _runtime_of(agent: Mapping[str, Any]) -> str:
    """The runtime an Agent holds (lowercase uid): the one in its own phase first."""
    held = [one for one in agent.get("runtimes") or [] if isinstance(one, Mapping)]
    phase = str(agent.get("phase") or "")
    held.sort(key=lambda one: str(one.get("phase") or "") != phase)
    for one in held:
        uid = str(one.get("object") or "")
        uid = uid.removeprefix("runtime-") if uid.startswith("runtime-") else ""
        uid = uid or str(one.get("runtime_uid") or "")
        if uid:
            return uid.lower()
    return ""


def phases_of(agents: Sequence[Mapping[str, Any]]) -> Dict[str, str]:
    """The phase of each runtime, by its lowercase uid, as the Agents holding them say it."""
    phases: Dict[str, str] = {}
    for agent in agents:
        for held in agent.get("runtimes") or []:
            uid = str(held.get("object") or "").removeprefix("runtime-").lower()
            if uid and not uid.startswith("deployment-"):
                phases[uid] = str(held.get("phase") or agent.get("phase") or "")
    return phases


def _agent_name(session: Mapping[str, Any], agent: Optional[Mapping[str, Any]]) -> str:
    """A session's agent's name: its Agent's, else its agentspec's in the catalogue."""
    if agent and agent.get("name"):
        return str(agent["name"])
    spec = str(session.get("agent") or "")
    if spec:
        from agent_runtimes.agent.launch import agentspec_name

        return agentspec_name(spec)
    return "An agent"


def start_lists_of(
    agents: Sequence[Mapping[str, Any]],
    own: Sequence[Mapping[str, Any]],
    collaborators: Sequence[Mapping[str, Any]] = (),
    me: str = "",
    addresses: Optional[Mapping[str, str]] = None,
) -> StartLists:
    """The start's two lists, from what was read: ``agents`` every Agent the
    Operator lists for you (yours and those shared with you, to say where a
    session's agent runs), ``own`` your sessions (`cloud_sessions.as_listed`'s
    shape), ``collaborators`` the owner's listing's rows of your published
    agents, ``me`` your uid, ``addresses`` your deployed agents' addresses
    by their uppercase uid (`collaborators_sessions`).
    """
    from agent_runtimes.commands.agent_list import own_agents

    by_uid = {str(a.get("uid") or "").upper(): a for a in agents if a.get("uid")}
    by_runtime: Dict[str, Mapping[str, Any]] = {}
    for agent in agents:
        for held in agent.get("runtimes") or []:
            uid = str(held.get("object") or "").removeprefix("runtime-").lower()
            for key in (uid, str(held.get("runtime_uid") or "").lower()):
                if key:
                    by_runtime.setdefault(key, agent)

    def row_of(session: Mapping[str, Any], yours: bool, held_by: str) -> StartSession:
        runs_on = session.get("runs_on") or {}
        runtime = (
            str(runs_on.get("uid") or "").lower()
            if runs_on.get("kind") == "runtime"
            else ""
        )
        agent = by_uid.get(str(session.get("agent_uid") or "").upper()) or (
            by_runtime.get(runtime) if runtime else None
        )
        entity = ((agent or {}).get("launch") or {}).get("billing_entity") or {}
        uid = str(session.get("uid") or session.get("session_uid") or "")
        agent_uid = str(session.get("agent_uid") or "")
        return StartSession(
            address=str(session.get("address") or "")
            or (f"{agent_uid}:{uid}" if agent_uid else uid),
            uid=uid,
            agent_uid=agent_uid,
            state=str(session.get("state") or ""),
            name=" ".join(str(session.get("name") or "").split()),
            agent=_agent_name(session, agent),
            moment=_moment(session.get("last_activity_at"))
            or _moment(session.get("started_at")),
            yours=yours,
            held_by=held_by,
            runs_as=runs_as_said(entity, me) if entity else "—",
            runtime=runtime,
            runs_on=str(runs_on.get("kind") or ""),
        )

    def listed(session: Mapping[str, Any]) -> bool:
        return (
            session.get("state") in ("open", "paused")
            and session.get("purpose") != "test"
        )

    seen: Dict[str, StartSession] = {}
    for session in own:
        if not listed(session):
            continue
        # Who opened it: a visitor's session on one of your agents is not yours.
        opener = str(session.get("opened_by") or "")
        yours = not opener or not me or opener == me
        row = row_of(session, yours, me if yours else opener)
        seen.setdefault(row.uid.upper(), row)
    for session in collaborators:
        if not listed(session) or session.get("yours"):
            continue
        row = row_of(session, False, str(session.get("owner_uid") or ""))
        seen.setdefault(row.uid.upper(), row)
    sessions = sorted(seen.values(), key=lambda row: row.moment, reverse=True)

    rows: List[StartAgent] = []
    for agent in own_agents([dict(a) for a in agents]):
        phase = str(agent.get("phase") or "")
        entity = (agent.get("launch") or {}).get("billing_entity") or {}
        rows.append(
            StartAgent(
                uid=str(agent.get("uid") or ""),
                name=str(agent.get("name") or "") or "An agent",
                state=STATE_OF_PHASE.get(phase, phase),
                phase=phase,
                runs_as=runs_as_said(entity, me) if entity else "—",
                runtime=_runtime_of(agent),
                reason=" ".join(str(agent.get("reason") or "").split()),
                address=(addresses or {}).get(str(agent.get("uid") or "").upper(), ""),
            )
        )
    order = {state: index for index, state in enumerate(STATE_ORDER)}
    rows.sort(key=lambda row: (order.get(row.state, len(order)), row.name.lower()))
    return StartLists(sessions, rows, phases_of(agents))


def _ai_agents_url() -> str:
    from agent_runtimes.agent import cloud_sessions
    from agent_runtimes.agent.launch import CloudRefused

    try:
        return cloud_sessions._ai_agents_url()
    except cloud_sessions.CloudSessionsRefused:
        raise CloudRefused(
            "Your collaborators' sessions cannot be read: no ai-agents service is "
            "configured (DATALAYER_AI_AGENTS_URL)."
        ) from None


def _detail(response: Any) -> str:
    try:
        said = (response.json() or {}).get("detail")
    except ValueError:
        said = None
    return str(said or response.text or response.status_code)[:200]


async def collaborators_sessions(
    token: str,
) -> Tuple[List[Dict[str, Any]], Dict[str, str]]:
    """Your collaborators' open and paused sessions with your published
    agents: for each of your deployments that is not a preview (at most
    `OWNED_ASKED` agents), the owner's listing of its agent's sessions, the
    rows that are not yours. An agent the listing says is not yours (its
    403) is passed over, as the web passes it over.

    With them, read from the same deployments, the agent address of each
    hosted one that answers there, by its agent's uppercase uid: where a new
    session on an always-on agent is started.

    Raises
    ------
    CloudRefused
        Your deployments, or one agent's sessions, could not be read.
    """
    import httpx

    from agent_runtimes.agent import cloud_sessions
    from agent_runtimes.agent.launch import CloudRefused
    from agent_runtimes.agents.hosted import addresses_of

    base = f"{_ai_agents_url()}/api/ai-agents/v1/agents"
    headers = {"Authorization": f"Bearer {token}"}
    try:
        async with httpx.AsyncClient(
            timeout=10.0, transport=cloud_sessions._TRANSPORT
        ) as http:
            response = await http.get(f"{base}/deployments", headers=headers)
            if response.status_code >= 300:
                raise CloudRefused(
                    f"Your deployments could not be read to list your collaborators' "
                    f"sessions ({response.status_code}): {_detail(response)}"
                )
            published: List[str] = []
            addresses: Dict[str, str] = {}
            for deployment in (response.json() or {}).get("deployments") or []:
                slug = str(deployment.get("slug") or "")
                agent_uid = str(deployment.get("agent_uid") or "").upper()
                if (
                    deployment.get("target") == "hosted"
                    and slug
                    and agent_uid
                    and deployment.get("addresses")
                ):
                    addresses.setdefault(agent_uid, addresses_of(slug)["agent"])
                spec = str(deployment.get("agentspec_uid") or "")
                if (
                    spec
                    and deployment.get("target") != "preview"
                    and spec not in published
                ):
                    published.append(spec)
            published = published[:OWNED_ASKED]

            async def everyone(spec: str) -> List[Dict[str, Any]]:
                answer = await http.get(
                    f"{base}/sessions",
                    params={
                        "agentspec_uid": spec,
                        "everyone": "true",
                        "limit": str(EVERYONE_LIMIT),
                    },
                    headers=headers,
                )
                if answer.status_code == 403:
                    return []
                if answer.status_code >= 300:
                    raise CloudRefused(
                        f"Your collaborators' sessions with {spec} could not be read "
                        f"({answer.status_code}): {_detail(answer)}"
                    )
                return [
                    dict(one)
                    for one in (answer.json() or {}).get("sessions") or []
                    if not one.get("yours")
                ]

            pages = await asyncio.gather(*(everyone(spec) for spec in published))
    except httpx.HTTPError as error:
        raise CloudRefused(
            f"Your collaborators' sessions could not be read from {base}: {error}"
        ) from None
    return [row for page in pages for row in page], addresses


def read_start_lists(client: Any, token: str) -> StartLists:
    """Your sessions and your agents on Datalayer, each list read whole.

    Raises
    ------
    CloudRefused
        A list could not be read, in its sentence: nothing is listed without it.
    """
    from agent_runtimes.agent.cloud_sessions import CloudSessionsRefused, live_sessions
    from agent_runtimes.agent.launch import CloudRefused
    from agent_runtimes.client.agent_client import AgentRefusedError
    from agent_runtimes.commands.agent_list import own_agents

    try:
        agents = client.list_agents()
    except AgentRefusedError as refused:
        raise CloudRefused(
            f"Your agents on Datalayer could not be listed: {refused.reason}"
        ) from None
    except Exception as error:  # noqa: BLE001 - said in its sentence, nothing listed
        raise CloudRefused(
            f"Your agents on Datalayer could not be listed: {error}"
        ) from None
    try:
        own = asyncio.run(live_sessions(token))
    except CloudSessionsRefused as refused:
        raise CloudRefused(str(refused)) from None
    mine = own_agents(agents)
    me = next(
        (str(a["owner_uid"]) for a in mine if a.get("owner_uid")),
        next((str(s["owner_uid"]) for s in own if s.get("owner_uid")), ""),
    )
    collaborators, addresses = (
        asyncio.run(collaborators_sessions(token)) if mine else ([], {})
    )
    return start_lists_of(agents, own, collaborators, me, addresses)


# --- the question -----------------------------------------------------------------


def _reachable(running: Sequence[Any]) -> Dict[str, Any]:
    """
    Index the agent runtimes a terminal reaches by lowercase uid.

    Never a deployment's, which serves that agent's own address only.
    """
    from agent_runtimes.agent.launch import is_agent_runtime

    return {
        str(r.runtime_name).lower(): r
        for r in running
        if is_agent_runtime(r)
        and not getattr(r, "deployment_uid", "")
        and not getattr(r, "agentspec_uid", "")
    }


def _listed_runtimes(running: Sequence[Any]) -> Dict[str, Any]:
    return {str(r.runtime_name).lower(): r for r in running}


def session_action(row: StartSession) -> Tuple[str, str]:
    """What picking a session does, in a word, and why it cannot be picked (``""`` when it can)."""
    if not row.yours:
        return "", READ_ONLY
    return ("open" if row.state == "open" else "resume"), ""


def agent_action(row: StartAgent, running: Sequence[Any]) -> Tuple[str, str]:
    """What picking an agent does, in words, and why it cannot be picked (``""`` when it can)."""
    listed = _listed_runtimes(running)
    if row.state == "draft":
        return "launch it", ""
    if row.state == "failed":
        return "", f"failed: {row.reason}" if row.reason else "failed"
    if row.phase in ("starting", "resuming", "pausing"):
        return "", f"{row.phase}: wait a moment"
    if row.state == "paused":
        if not row.runtime:
            return "", row.reason or NO_RUNTIME_WHY
        return "resume it", ""
    if row.state == "running":
        held = listed.get(row.runtime)
        if (
            held is not None
            and row.runtime not in _reachable(running)
            and not row.address
        ):
            # Always-on with no agent address: its sessions are the web's.
            return "", ALWAYS_ON_WHY
        return NEW_SESSION, ""
    return "", row.phase or "not reached"


def shown_sessions(sessions: Sequence[StartSession]) -> List[StartSession]:
    """The sessions listed under one agent: all of them up to
    `SESSIONS_PER_AGENT`, else the newest `SESSIONS_PER_AGENT - 1`, the row
    for the others taking the last place.
    """
    if len(sessions) <= SESSIONS_PER_AGENT:
        return list(sessions)
    return list(sessions[: SESSIONS_PER_AGENT - 1])


def more_sessions_said(hidden: int) -> str:
    """The row for the sessions an agent does not show."""
    plural = "" if hidden == 1 else "s"
    return f"… {hidden} more session{plural}: all of them in the sessions picker"


@dataclass(frozen=True)
class TreeRow:
    """One line of the start's tree: an agent, or what hangs under it.

    ``value`` is what picking it answers, ``""`` for a line that is drawn
    and never picked (an agent's own line, a session a terminal does not
    open, a sentence). ``tokens`` are its text in pieces, each with how it
    is drawn (a prompt_toolkit style).
    """

    kind: str
    """``agent``, ``session``, ``new``, ``more`` or ``note``."""
    value: str
    tokens: Tuple[Tuple[str, str], ...]

    @property
    def text(self) -> str:
        """The line as plain text."""
        return "".join(piece for _, piece in self.tokens)


def _branch(last: bool) -> str:
    return "└─ " if last else "├─ "


def start_choices_of(
    lists: StartLists,
    running: Sequence[Any],
    *,
    default: Optional[str] = None,
    width: Optional[int] = None,
    now: Optional[datetime] = None,
) -> Tuple[List[TreeRow], Dict[str, Tuple[str, Any]]]:
    """The start's tree, and what each pickable line of it is.

    Each agent of yours is a line, never picked itself, with its state and
    where it runs; under it its sessions, newest first (an open one is
    opened, a paused one resumed), then *New session* when a terminal can
    start one there, else why it cannot, greyed. Sessions with an agent
    that is not yours (one shared with you) hang under that agent's name.
    Last, *New agent*.
    """
    from agent_runtimes.agent.launch import LAUNCH_DEFAULT, LAUNCH_NEW

    columns = width or shutil.get_terminal_size((100, 24)).columns
    # questionary's gutter (3), the two columns every line starts with, one spare.
    room = max(60, columns - 6)
    picks: Dict[str, Tuple[str, Any]] = {}

    # Each agent's sessions, in the order they are listed (newest first).
    by_agent: Dict[str, List[StartSession]] = {}
    for session in lists.sessions:
        by_agent.setdefault(session.agent_uid, []).append(session)
    own = {row.uid for row in lists.agents}
    # Two agents of one name are told apart by the end of their uid.
    names = Counter(row.name for row in lists.agents)

    # (kind, value, mark style, left pieces, meta): laid out once every
    # line is known, so the right-hand column starts at one place.
    Draft = Tuple[str, str, List[Tuple[str, str]], str]
    drafts: List[Draft] = []

    def sessions_under(sessions: Sequence[StartSession], closes: bool) -> None:
        shown = shown_sessions(sessions)
        hidden = len(sessions) - len(shown)
        for index, row in enumerate(shown):
            last = closes and not hidden and index == len(shown) - 1
            why = session_action(row)[1]
            value = "" if why else f"session:{row.address}"
            meta = f"{row.state} · {age_said(row.moment, now)}"
            if not row.yours:
                meta += f" · {whose_said(row)}, {why}"
            name = row.name or NO_NAME
            drafts.append(
                (
                    "session",
                    value,
                    [
                        (DIM, _branch(last)),
                        (
                            DIM if why else STATE_STYLES.get(row.state, DIM),
                            f"{MARKS.get(row.state, '·')} ",
                        ),
                        (DIM if why else "", name),
                    ],
                    meta,
                )
            )
            if value:
                picks[value] = ("session", row)
        if hidden:
            drafts.append(
                (
                    "more",
                    MORE_SESSIONS,
                    [(DIM, _branch(closes)), ("", more_sessions_said(hidden))],
                    "",
                )
            )

    for agent_row in lists.agents:
        action, why = agent_action(agent_row, running)
        name = (
            f"{agent_row.name} ·{agent_row.uid[-5:]}"
            if names[agent_row.name] > 1
            else agent_row.name
        )
        word = (
            agent_row.phase
            if agent_row.phase
            and agent_row.phase != agent_row.state
            and agent_row.phase in STATE_OF_PHASE
            else agent_row.state
        )
        drafts.append(
            (
                "agent",
                "",
                [
                    (
                        STATE_STYLES.get(agent_row.state, DIM),
                        f"{MARKS.get(agent_row.state, '·')} ",
                    ),
                    ("bold", name),
                ],
                f"{word} · {agent_row.runs_as}",
            )
        )
        sessions_under(by_agent.get(agent_row.uid, []), closes=False)
        if why:
            drafts.append(("note", "", [(DIM, _branch(True)), (DIM, why)], ""))
        else:
            value = f"agent:{agent_row.uid}"
            said = LAUNCH_DRAFT_ROW if agent_row.state == "draft" else NEW_SESSION_ROW
            if agent_row.state == "paused":
                said += f" {SEPARATOR_DOT} {RESUMES_AGENT}"
            drafts.append(
                ("new", value, [(DIM, _branch(True)), (NEW_STYLE, f"+ {said}")], "")
            )
            picks[value] = ("agent", agent_row)

    # Sessions with an agent that is not one of yours: under its name.
    for agent_uid, sessions in by_agent.items():
        if agent_uid in own:
            continue
        drafts.append(
            (
                "agent",
                "",
                [(DIM, "· "), ("bold", sessions[0].agent or "An agent")],
                f"{NOT_YOURS} · {sessions[0].runs_as}",
            )
        )
        sessions_under(sessions, closes=True)

    if not lists.agents:
        drafts.append(("note", "", [(DIM, "No agent of yours on Datalayer yet.")], ""))
    # A line left empty sets the launches apart from the agents.
    drafts.append(("note", "", [("", "")], ""))
    if default:
        drafts.append(
            (
                "new",
                LAUNCH_DEFAULT,
                [(NEW_STYLE, f"+ {NEW_AGENT_ROW} {SEPARATOR_DOT} default ({default})")],
                "",
            )
        )
    drafts.append(("new", LAUNCH_NEW, [(NEW_STYLE, f"+ {NEW_AGENT_ROW}")], ""))

    # The right-hand column: as wide as its widest text, up to 40; the left
    # takes what is left, no wider than its own widest line.
    lefts = [sum(len(piece) for _, piece in left) for _, _, left, _ in drafts]
    meta_width = min(40, max([len(meta) for *_, meta in drafts] + [0]))
    with_meta = [n for n, (*_, meta) in zip(lefts, drafts) if meta]
    left_width = max(20, min(max(with_meta + [0]), room - meta_width - 2))

    rows: List[TreeRow] = []
    for kind, value, left, meta in drafts:
        available = left_width if meta else room
        pieces: List[Tuple[str, str]] = []
        used = 0
        for style, piece in left:
            piece = cut(piece, max(0, available - used))
            if piece:
                pieces.append((style, piece))
                used += len(piece)
        if meta:
            pieces.append(("", " " * (left_width - used + 2)))
            pieces.append((DIM, cut(meta, meta_width)))
        rows.append(TreeRow(kind, value, tuple(pieces)))

    notes: List[str] = []
    if any(not row.yours for row in lists.sessions):
        notes.append(READ_ONLY_SAID)
    for sentence in notes:
        rows += [
            TreeRow("note", "", ((DIM, line),))
            for line in textwrap.wrap(sentence, room, break_on_hyphens=False)
        ]
    return rows, picks


def tree_question(question: str, rows: Sequence[TreeRow], default: str) -> Any:
    """The questionary question of the start's tree.

    A line that is picked is a choice drawn from its pieces; one that is not
    is a disabled choice, which the arrow keys pass over, its ``- `` mark
    hidden so every line starts at one column. Once a line is picked the tree
    stays on the screen, the line marked (`_kept_on_screen`).
    """
    import questionary

    choices = [
        questionary.Choice(
            title=[("", "  "), *row.tokens] if row.value else list(row.tokens),
            value=row.value or f"\x00line:{index}",
            disabled=None if row.value else True,
        )
        for index, row in enumerate(rows)
    ]
    return _kept_on_screen(
        questionary.select(
            question,
            choices=choices,
            default=default,
            style=questionary.Style(TREE_STYLE),
        )
    )


def _kept_on_screen(question: Any) -> Any:
    """The question, its list left on the screen once a line is picked.

    questionary removes the list with the answer and writes the line picked
    after the question: here the list stays as it was, its pointer on the
    line picked, and the question stays as it was asked.
    """
    from prompt_toolkit.filters import Always
    from prompt_toolkit.key_binding import KeyBindings, merge_key_bindings
    from prompt_toolkit.layout.containers import ConditionalContainer, Window
    from questionary.prompts.common import InquirerControl

    application = question.application
    listed = next(
        part
        for part in application.layout.container.get_children()
        if isinstance(part, ConditionalContainer)
        and isinstance(part.content, Window)
        and isinstance(part.content.content, InquirerControl)
    )
    listed.filter = Always()
    lines = listed.content.content
    enter = KeyBindings()

    @enter.add("enter", eager=True)
    def _(event: Any) -> None:
        event.app.exit(result=lines.get_pointed_at().value)

    application.key_bindings = merge_key_bindings([application.key_bindings, enter])
    return question


def _ask_tree(question: str, rows: Sequence[TreeRow], default: str) -> Optional[str]:
    from agent_runtimes.agent.launch import _asked

    return _asked(lambda: tree_question(question, rows, default))


def choose_at_start(
    lists: StartLists,
    running: Sequence[Any],
    *,
    can_ask: bool,
    ask: Optional[Any] = None,
    default: Optional[str] = None,
) -> Any:
    """The start's question on Datalayer: a session or an agent of yours, or a launch.

    Returns
    -------
    Any
        A session on a runtime the terminal reaches (`SessionPick`), an agent's
        runtime (a paused one is resumed by the caller), a draft to launch
        (`DraftPick`), `LAUNCH_DEFAULT`,
        `LAUNCH_NEW`, or None when nothing was asked: no session, no agent and
        no default, or nobody to ask.

    Raises
    ------
    GoOnWith
        A session or an agent the terminal goes on with as ``agent
        --connect`` (open) or ``agent --resume`` (paused) does: its runtime
        is not one the start reaches itself (a deployment's, AgentCore, a
        team run, a runtime gone); a running always-on agent,
        as ``agent connect <its address>`` (a new session there); the row
        for the sessions not shown, as ``agent --resume`` alone (the
        sessions picker).
    KeyboardInterrupt
        The person left.
    """
    from agent_runtimes.agent import launch

    if not can_ask or not (lists.sessions or lists.agents or default):
        return None
    rows, picks = start_choices_of(lists, running, default=default)
    first = next((row.value for row in rows if row.value), launch.LAUNCH_NEW)
    answer = (ask or _ask_tree)(START_QUESTION, rows, first)
    if answer is None:
        raise KeyboardInterrupt
    if answer in (launch.LAUNCH_DEFAULT, launch.LAUNCH_NEW):
        return answer
    if answer == MORE_SESSIONS:
        # Every session, in the sessions picker: `agent --resume` alone.
        raise GoOnWith(["--resume"])
    kind, row = picks[answer]
    reachable = _reachable(running)
    if kind == "session":
        runtime = reachable.get(row.runtime) if row.runs_on == "runtime" else None
        if runtime is None:
            from agent_runtimes.agent.paused import go_on_flag

            raise GoOnWith([go_on_flag(row.state), row.address])
        return launch.SessionPick(
            runtime_name=str(runtime.runtime_name),
            session_uid=row.uid,
            agent_uid=row.agent_uid or row.address.partition(":")[0],
            state=row.state,
        )
    if row.state == "draft":
        return launch.DraftPick(agent_uid=row.uid, name=row.name)
    runtime = reachable.get(row.runtime)
    if runtime is None and row.address:
        # Always-on: a new session at its address, as `agent connect` holds it.
        raise GoOnWith(["connect", row.address])
    if runtime is None:
        # A new session on it where it runs: `agent --connect <agent-ulid>`.
        raise GoOnWith(["--connect", row.uid])
    return runtime


__all__ = [
    "ALWAYS_ON_WHY",
    "GoOnWith",
    "MORE_SESSIONS",
    "NEW_SESSION",
    "READ_ONLY",
    "READ_ONLY_SAID",
    "NEW_AGENT_ROW",
    "NEW_SESSION_ROW",
    "SESSIONS_PER_AGENT",
    "TreeRow",
    "START_QUESTION",
    "STATE_OF_PHASE",
    "StartAgent",
    "StartLists",
    "StartSession",
    "agent_action",
    "choose_at_start",
    "collaborators_sessions",
    "phases_of",
    "read_start_lists",
    "runs_as_said",
    "session_action",
    "start_choices_of",
    "more_sessions_said",
    "shown_sessions",
    "start_lists_of",
    "tree_question",
    "whose_said",
]
