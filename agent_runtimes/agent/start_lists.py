# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""What `agent` lists as it starts on Datalayer: your sessions and your agents.

Two groups, the ones the web lists:

- **Sessions**: the open and paused sessions the Operator holds for you
  (`cloud_sessions.live_sessions`, what the home's Sessions lists) and, for
  each agent of yours that is published (a deployment that is not a
  preview), your collaborators' open and paused sessions with it, read only
  (``GET /api/ai-agents/v1/agents/sessions?agentspec_uid=…&everyone=true``,
  the owner's listing). A session a test opened is left out, as the web
  leaves it out.
- **Agents**: your own agents (`agent ls`: the Operator's Agent objects you
  own, never one shared with you nor a demo), running, paused, draft or
  failed: what the Studio's agents page lists.

Each row says whose it is (you, or a collaborator) and where its agent runs:
personal, a team or an organization: who the agent runs for, and is billed
to (its ``launch.billing_entity``).

Picked, an open session is opened and a paused one resumed; a running agent
starts a new session (an always-on one at its address, as `agent connect`
talks to it) and a paused one is resumed. What a terminal does not open is
listed all the same, greyed, with why: a collaborator's session (read on the
web), a draft (launched from its page first), a failed agent.

More than `SESSIONS_SHOWN` sessions are cut: the first three, a row saying
how many are not shown (picked, it opens them all in the sessions picker,
`agent --resume`), then the last three.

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

from agent_runtimes.agent.paused import SEPARATOR, WEB_SESSIONS, _ago
from agent_runtimes.agent.session_table import cut

#: The question the start asks.
START_QUESTION = (
    "Your sessions and agents on Datalayer: go on with one, or launch a new agent."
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
DRAFT_WHY = "draft: launch it first"
NO_RUNTIME_WHY = "no runtime left"
ALWAYS_ON_WHY = "always-on: open it on the web"

#: What picking a running agent does.
NEW_SESSION = "start a new session"

#: How many sessions are listed whole; more are cut to the first and the
#: last `SESSIONS_EACH_END`, with a row for the ones between.
SESSIONS_SHOWN = 6
SESSIONS_EACH_END = 3

#: The value of the row that stands for the sessions not shown.
MORE_SESSIONS = "sessions:more"

#: Said under the lists, for the greyed rows shown.
READ_ONLY_SAID = (
    "Read only: a collaborator's session with one of your agents, read on the web "
    f"at {WEB_SESSIONS}."
)
DRAFT_SAID = (
    "A draft has never run: launch it from its page, https://datalayer.ai/agents/my/<uid>/run "
    "(`agent ls --phase draft` lists them)."
)


@dataclass(frozen=True)
class StartSession:
    """An open or paused session, as the start lists it."""

    address: str
    uid: str
    agent_uid: str
    state: str
    """``open`` or ``paused``."""
    title: str
    agent: str
    """Its agent's name."""
    moment: str
    """When it last moved (ISO 8601): its last activity, else when it started."""
    yours: bool
    held_by: str
    """The uid of the person whose session it is."""
    runs_for: str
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
    runs_for: str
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

    The arguments are ``--resume <address>`` (a session, or an agent whose
    runtime the start does not reach itself), ``connect <agent address>`` (a
    new session on an always-on agent, at its address) or ``--resume`` alone
    (the sessions picker, for the sessions the start does not show).
    """

    def __init__(self, arguments: List[str]) -> None:
        super().__init__(" ".join(arguments))
        self.arguments = arguments


# --- words ------------------------------------------------------------------------


def runs_for_said(entity: Mapping[str, Any], me: str = "") -> str:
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


def state_said(state: str, phase: str = "") -> str:
    """A state with its mark: ``● open``, ``◐ paused``; a phase under way said as it is."""
    word = phase if phase and phase != state and phase in STATE_OF_PHASE else state
    return f"{MARKS.get(state, '·')} {word}"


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
            title=" ".join(str(session.get("title") or "").split()),
            agent=_agent_name(session, agent),
            moment=_moment(session.get("last_activity_at"))
            or _moment(session.get("started_at")),
            yours=yours,
            held_by=held_by,
            runs_for=runs_for_said(entity, me) if entity else "—",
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
                runs_for=runs_for_said(entity, me) if entity else "—",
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


def _table(
    header: Sequence[str],
    rows: Sequence[Sequence[str]],
    caps: Sequence[int],
    flex: int,
    width: int,
) -> List[str]:
    """
    Lay rows out as aligned columns, two spaces apart.

    The whole is no wider than ``width``: each column as wide as its widest
    cell up to its cap, the ``flex`` column taking what is left (at least 8),
    each cut with an ellipsis.
    """
    natural = [
        max([len(header[i])] + [len(row[i]) for row in rows])
        for i in range(len(header))
    ]
    widths = [min(n, cap) if cap else n for n, cap in zip(natural, caps)]
    others = sum(w for i, w in enumerate(widths) if i != flex) + 2 * (len(widths) - 1)
    # A narrow terminal: the widest capped columns give first, down to 6.
    while others + 8 > width:
        widest = max(
            (i for i, cap in enumerate(caps) if cap and i != flex),
            key=lambda i: widths[i],
        )
        if widths[widest] <= 6:
            break
        widths[widest] -= 1
        others -= 1
    widths[flex] = max(8, min(natural[flex], width - others))

    def line(cells: Sequence[str]) -> str:
        return "  ".join(
            cut(cell, widths[i]).ljust(widths[i]) for i, cell in enumerate(cells)
        ).rstrip()

    return [line(header)] + [line(row) for row in rows]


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
        return "", DRAFT_WHY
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
    """The sessions the start lists: all of them up to `SESSIONS_SHOWN`,
    else the first and the last `SESSIONS_EACH_END`.
    """
    if len(sessions) <= SESSIONS_SHOWN:
        return list(sessions)
    return [*sessions[:SESSIONS_EACH_END], *sessions[-SESSIONS_EACH_END:]]


def more_sessions_said(hidden: int) -> str:
    """The row for the sessions the start does not show."""
    plural = "" if hidden == 1 else "s"
    return f"… {hidden} more session{plural}: all of them in the sessions picker"


def start_choices_of(
    lists: StartLists,
    running: Sequence[Any],
    *,
    default: Optional[str] = None,
    width: Optional[int] = None,
    now: Optional[datetime] = None,
) -> Tuple[List[tuple], Dict[str, Tuple[str, Any]]]:
    """The start's rows for `_select`, and what each pickable one is.

    ``(title, value)`` a row that is picked, ``(title, SEPARATOR)`` a line
    that is drawn grey and never picked: a group's rule, its columns' names,
    a row a terminal does not open (its last column says why), a sentence.
    Both are drawn indented alike, so the columns line up.
    """
    from agent_runtimes.agent.launch import LAUNCH_DEFAULT, LAUNCH_NEW

    columns = width or shutil.get_terminal_size((100, 24)).columns
    # questionary's gutter (3), the indent of a row (2), one column spare.
    room = max(60, columns - 6)
    choices: List[tuple] = []
    picks: Dict[str, Tuple[str, Any]] = {}

    def rule(title: str) -> None:
        choices.append((f"── {title} ".ljust(min(room, 72), "─"), SEPARATOR))

    def add(text: str, value: str, why: str) -> None:
        if why:
            choices.append((text, SEPARATOR))
        else:
            # A Choice is drawn without the separator's two spaces: given here.
            choices.append((f"  {text}", value))

    rule(f"Sessions · {len(lists.sessions)}")
    if lists.sessions:
        shown = shown_sessions(lists.sessions)
        cells = []
        for row in shown:
            why = session_action(row)[1]
            cells.append(
                [
                    state_said(row.state),
                    row.agent,
                    row.title or "(no title)",
                    age_said(row.moment, now),
                    f"{whose_said(row)}, {why}" if why else whose_said(row),
                    row.runs_for,
                ]
            )
        # The title takes what is left: an open session is opened, a paused
        # one resumed, as its state says.
        header, *lines = _table(
            ("STATE", "AGENT", "TITLE", "AGE", "WHOSE", "WHERE IT RUNS"),
            cells,
            (9, 22, 0, 4, 21, 28),
            2,
            room,
        )
        choices.append((header, SEPARATOR))
        hidden = len(lists.sessions) - len(shown)
        for index, (row, text) in enumerate(zip(shown, lines)):
            if hidden and index == SESSIONS_EACH_END:
                # The ones between, all of them in the sessions picker.
                choices.append((f"  {more_sessions_said(hidden)}", MORE_SESSIONS))
            value = f"session:{row.address}"
            why = session_action(row)[1]
            add(text, value, why)
            if not why:
                picks[value] = ("session", row)
    else:
        choices.append(("No open or paused session.", SEPARATOR))

    rule(f"Agents · {len(lists.agents)}")
    if lists.agents:
        # Two agents of one name are told apart by the end of their uid.
        names = Counter(row.name for row in lists.agents)
        cells = []
        for agent_row in lists.agents:
            action, why = agent_action(agent_row, running)
            cells.append(
                [
                    state_said(agent_row.state, agent_row.phase),
                    (
                        f"{agent_row.name} ·{agent_row.uid[-5:]}"
                        if names[agent_row.name] > 1
                        else agent_row.name
                    ),
                    "you",
                    agent_row.runs_for,
                    why or action,
                ]
            )
        header, *lines = _table(
            ("STATE", "AGENT", "OWNER", "WHERE IT RUNS", ""),
            cells,
            (10, 28, 5, 30, 0),
            4,
            room,
        )
        choices.append((header, SEPARATOR))
        for agent_row, text in zip(lists.agents, lines):
            value = f"agent:{agent_row.uid}"
            why = agent_action(agent_row, running)[1]
            add(text, value, why)
            if not why:
                picks[value] = ("agent", agent_row)
    else:
        choices.append(("No agent of yours on Datalayer yet.", SEPARATOR))

    rule("New")
    if default:
        choices.append((f"  Launch default agent ({default})", LAUNCH_DEFAULT))
    choices.append(("  Launch a new agent", LAUNCH_NEW))
    said = []
    if any(not row.yours for row in lists.sessions):
        said.append(READ_ONLY_SAID)
    if any(row.state == "draft" for row in lists.agents):
        said.append(DRAFT_SAID)
    for sentence in said:
        choices += [
            (line, SEPARATOR)
            for line in textwrap.wrap(sentence, room, break_on_hyphens=False)
        ]
    return choices, picks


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
        runtime (a paused one is resumed by the caller), `LAUNCH_DEFAULT`,
        `LAUNCH_NEW`, or None when nothing was asked: no session, no agent and
        no default, or nobody to ask.

    Raises
    ------
    GoOnWith
        A session or an agent the terminal goes on with as ``agent --resume``
        does: its runtime is not one the start reaches itself (a deployment's,
        AgentCore, a team run, a runtime gone); a running always-on agent,
        as ``agent connect <its address>`` (a new session there); the row
        for the sessions not shown, as ``agent --resume`` alone (the
        sessions picker).
    KeyboardInterrupt
        The person left.
    """
    from agent_runtimes.agent import launch

    if not can_ask or not (lists.sessions or lists.agents or default):
        return None
    choices, picks = start_choices_of(lists, running, default=default)
    first = next(
        (value for _, value in choices if value != SEPARATOR), launch.LAUNCH_NEW
    )
    answer = (ask or launch._select)(START_QUESTION, choices, first)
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
            raise GoOnWith(["--resume", row.address])
        return launch.SessionPick(
            runtime_name=str(runtime.runtime_name),
            session_uid=row.uid,
            agent_uid=row.agent_uid or row.address.partition(":")[0],
            state=row.state,
        )
    runtime = reachable.get(row.runtime)
    if runtime is None and row.address:
        # Always-on: a new session at its address, as `agent connect` holds it.
        raise GoOnWith(["connect", row.address])
    if runtime is None:
        # A new session on it where it lives: `agent --resume <agent-ulid>`.
        raise GoOnWith(["--resume", row.uid])
    return runtime


__all__ = [
    "ALWAYS_ON_WHY",
    "DRAFT_SAID",
    "DRAFT_WHY",
    "GoOnWith",
    "MORE_SESSIONS",
    "NEW_SESSION",
    "READ_ONLY",
    "READ_ONLY_SAID",
    "SESSIONS_EACH_END",
    "SESSIONS_SHOWN",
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
    "runs_for_said",
    "session_action",
    "start_choices_of",
    "more_sessions_said",
    "shown_sessions",
    "start_lists_of",
    "whose_said",
]
