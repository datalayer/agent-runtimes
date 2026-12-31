# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The sessions `agent` lists: the paused ones it offers to resume as it
starts, and every one of them for `agent sessions`.

A session is addressed ``<AGENT_ULID>:<SESSION_ULID>`` and lives in one of
two places, listed under it:

- **On this machine**: in the files of a local agent — one folder per agent
  ULID under the machine's sessions folder (``~/.datalayer/agent-runtimes/
  sessions``, or ``AGENT_RUNTIMES_SESSIONS_PATH``). Kept until it is
  deleted, seen only here, resumed by a runtime on this machine.
- **On Datalayer**: in the process of a runtime there — the Operator's
  AgentSession objects say which exist, their state, where they run
  (`agent_runtimes.agent.cloud_sessions`, read through Runtimes with your
  token). Signed out, these are not listed.

As it starts, `agent` draws the screen `agent sessions` draws (its picker,
`agent_runtimes.agent.picker`), its launch rows first — *Start a new
session*, on this machine or on Datalayer when where it runs is still to be
asked, highlighted — and under them the same sessions in the same two
groups, *On this machine* first. One picked is resumed where it lives, its
conversation loaded, as `agent --connect <address>` (open) or `agent
--resume <address>` (paused) goes on with it. With no
session listed nothing is drawn and the usual questions follow.

What `agent` resumes from a terminal:

- **an agent's session**: its agent is started, here or on Datalayer;
- **an agent's session that is a Preview** — the person trying an
  agent, a catalogue's or their own in the Studio, with no deployment:
  the agent is started as `agent specs run` starts it, from the
  catalogue's agent spec or the one the Studio keeps, and the session resumed.

A **seat of a team run** is offered too: its session goes on with its run,
so picking it lets the paused run go on, as `agent-teams sessions resume
<run>` does (`resume_team_run`), and each seat's session with it.

What it does not, listed all the same with the reason and where to open it:

- **a session of somebody else's deployment**: a terminal starts a runtime
  for a deployment of its owner's only; it is gone on with at its address.

The platform's list failing — offline, a key refused — is said in one line
and never blocks the start.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import socket
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import (
    Any,
    Callable,
    Dict,
    Iterator,
    List,
    Mapping,
    Optional,
    Sequence,
    Tuple,
)

from agent_runtimes.agents.session_kinds import session_kind

#: What a session with no name is called, wherever one is listed or shown.
NO_NAME = "Unnamed session"

#: How many are read to say how many more there are.
READ = 50

#: Where a session lives.
ON_THIS_MACHINE = "local"
ON_DATALAYER = "cloud"


@dataclass(frozen=True)
class Paused:
    """One session, as the start offers it and `agent sessions` lists it."""

    uid: str
    kind: str
    """``agent`` or ``runtime-agent`` (`session_kind`)."""
    agent: str
    name: str
    where: str
    """`ON_THIS_MACHINE` or `ON_DATALAYER`: where it is kept, and resumed."""
    started_at: str
    agent_uid: str = ""
    """The ULID of the agent it is a session of: the first half of its address."""
    turns: int = 0
    agentspec_uid: str = ""
    """The agent it names: a catalogue's id, the Studio's uid, or ``agent:<agentspec>``."""
    agentspec_name: str = ""
    """An agent's name, when the catalogue or the caller's deployments say it."""
    deployment_uid: str = ""
    """The deployment it is a session of, or ``""`` for a Preview and an agent's."""
    why_not: str = ""
    """Why `agent` does not resume it, in a sentence; ``""`` when it does."""
    address: str = ""
    """Where one `agent` does not resume is opened instead (a web address)."""
    state: str = "paused"
    """``open`` or ``paused``."""
    team_run: str = ""
    """For a seat of a team run, its run (the root execution): resumed with it."""
    deployment_paused: bool = False
    """Whether it is a session of one of the person's own deployments that is
    paused: resuming it asks first to resume the deployment."""
    runs_on: str = ""
    """What it runs on: ``runtime``, ``agentcore``, ``team_run``, or ``""``."""
    runs_on_id: str = ""
    """The runtime's uid (``local`` for one started by hand), or AgentCore's ARN."""
    locality: str = ""
    """What the session says it is, ``local`` or ``cloud``: a cloud session
    transferred to a local agent stays ``cloud``."""
    mode: str = ""
    """The session's mode, ``team`` or ``session``, as its session says it;
    ``""`` for a row that is no session of an agent (a team run)."""

    @property
    def session_address(self) -> str:
        """The session's address, ``<agent_uid>:<uid>``; the uid alone when the agent is not known."""
        return f"{self.agent_uid}:{self.uid}" if self.agent_uid else self.uid

    @property
    def resumable(self) -> bool:
        """Whether `agent` resumes it from the terminal."""
        return not self.why_not and bool(
            self.team_run
            or (self.agent if self.kind == "runtime-agent" else self.agentspec_uid)
        )


@dataclass(frozen=True)
class ResumePlan:
    """How a paused session picked at the start is gone on with."""

    uid: str
    agent: str
    """The agentspec `agent` starts: the session's."""
    cloud: bool
    """On Datalayer, where it is kept; else on this machine. Nobody is asked where."""
    address: str = ""
    """The session's address, what the prompt resumes."""
    agentspec_uid: str = ""
    """For an agent's session, the agent to start (its uid);
    ``""`` for an agent made in the runtime's, whose catalogue agentspec is started."""
    deployment: str = ""
    """For a deployment's session, the deployment a runtime is launched for."""
    team_run: str = ""
    """For a seat of a team run, the run that is let go on: nothing is started here."""


def resume_plan(row: Paused) -> ResumePlan:
    """A paused session resumed where it lives."""
    agent = (
        row.agentspec_uid[len("agent:") :]
        if row.kind == "runtime-agent" and row.agentspec_uid.startswith("agent:")
        else row.agent
    )
    return ResumePlan(
        uid=row.uid,
        agent=agent,
        cloud=row.where == ON_DATALAYER,
        address=row.session_address,
        agentspec_uid=row.agentspec_uid
        if row.kind == "agent" and not row.team_run
        else "",
        deployment=row.deployment_uid,
        team_run=row.team_run,
    )


def team_resume_command(execution_id: str) -> str:
    """The command that lets a paused team run go on."""
    return f"agent-teams sessions resume {execution_id}"


class TeamResumeUnavailable(Exception):
    """The team commands are not installed here: said with the command to run where they are."""


def resume_team_run(
    execution_id: str, run: Optional[Callable[[List[str]], Any]] = None
) -> int:
    """Let a paused team run go on, and each seat's session with it: what
    `agent-teams sessions resume <execution>` does, run here. The command
    says what it did, or why not (a run that is open, or ended) in its own
    sentence; its exit code is answered.

    Raises
    ------
    TeamResumeUnavailable
        The team commands, or what they ask Datalayer with, are not installed.
    """
    import importlib

    import typer

    # The Click Typer runs on: its own copy from Typer 0.29 (`typer._click`), Click's before;
    # a command's exit is `typer.Exit` on both.
    click_exceptions = importlib.import_module(typer.BadParameter.__module__)

    if run is None:
        try:
            from agent_teams.sessions_commands import sessions_app
        except ImportError as missing:
            raise TeamResumeUnavailable(
                f"The team commands are not installed here ({missing}): install "
                f"agent-teams[datalayer], or run `{team_resume_command(execution_id)}` where they are."
            ) from None

        def run(arguments: List[str]) -> Any:
            return sessions_app(
                args=arguments,
                prog_name="agent-teams sessions",
                standalone_mode=False,
            )

    try:
        # Not standalone, a command that exits answers its code.
        code = run(["resume", execution_id])
    except typer.Exit as done:
        return int(done.exit_code or 0)
    except click_exceptions.ClickException as refused:
        refused.show()
        return int(refused.exit_code or 1)
    return code if isinstance(code, int) else 0


#: Where Datalayer serves an agent's address.
SITE = "https://datalayer.ai"

#: Where a person's sessions on Datalayer are listed on the web: the Sessions
#: page of Agent Server.
WEB_SESSIONS = f"{SITE}/agent-server/sessions"

DEPLOYMENT_WHY_NOT = (
    "a session of somebody else's deployment: a terminal starts a runtime for a "
    "deployment of its owner's only"
)
AGENT_WHY_NOT = (
    "a session of the agent {agent}, which is no longer an agentspec of the catalogue: "
    "a runtime on Datalayer cannot start it — fork it onto another agent to go on"
)


def agentspec_in_catalogue(agent: str) -> bool:
    """Whether an agentspec is one of the catalogue's."""
    from agent_runtimes.specs.agents.agents import get_agent_spec

    return bool(agent) and get_agent_spec(agent) is not None


TEAM_WHY_NOT = (
    "a seat of a team run whose run is not named: it is resumed "
    "with its run, agent-teams sessions resume <run>"
)


#: What the two places are called, wherever sessions are listed.
PLACE_TITLES = {ON_THIS_MACHINE: "On this machine", ON_DATALAYER: "On Datalayer"}

#: How the sessions of each place are kept, in a sentence: said under the
#: place's title by the picker and by `agent sessions` printed.
MANAGED_BY_PLACE = {
    ON_THIS_MACHINE: "Kept here until you delete it; only this machine resumes it.",
    ON_DATALAYER: "Kept paused by Datalayer; resumed from the web, the desktop app or any signed-in machine.",
}

#: The same, each sentence naming its place: said by `/sessions` and by
#: `agent sessions --help`, where no title stands above it.
MANAGED = tuple(
    f"{PLACE_TITLES[place]}: {sentence[0].lower()}{sentence[1:]}"
    for place, sentence in MANAGED_BY_PLACE.items()
)

#: A choice that is a group's title, not to be picked.
SEPARATOR = "\x00separator"


class CatalogueNames(Mapping[str, str]):
    """The catalogue's agents, by id: their names, each read when asked for.

    A listing names the few agents its sessions are of: one file is read for
    each (the catalogue keeps an agent in the file named for its id), where
    parsing the whole catalogue, and importing what validates it, took most
    of the seconds `agent sessions ls` ran for.
    """

    def __init__(self, directory: Optional[Path] = None) -> None:
        self._directory = directory
        self._read: Dict[str, Optional[str]] = {}

    @property
    def directory(self) -> Path:
        """Where the catalogue's agents are kept, found without importing them."""
        if self._directory is None:
            from importlib.util import find_spec

            found = find_spec("agentspecs")
            places = list(found.submodule_search_locations or []) if found else []
            if not places:
                raise RuntimeError("The agentspecs catalogue is not installed.")
            self._directory = Path(places[0]) / "agents"
        return self._directory

    def _name(self, agent_id: str) -> Optional[str]:
        if agent_id not in self._read:
            import re

            import yaml

            name: Optional[str] = None
            path = self.directory / f"{agent_id}.yaml"
            # An id is a file's stem: anything else names no agent of the catalogue.
            if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", agent_id) and path.is_file():
                document = yaml.safe_load(path.read_text()) or {}
                name = str(document.get("name") or agent_id)
            self._read[agent_id] = name
        return self._read[agent_id]

    def __getitem__(self, agent_id: str) -> str:
        name = self._name(str(agent_id))
        if name is None:
            raise KeyError(agent_id)
        return name

    def __iter__(self) -> Iterator[str]:
        return (path.stem for path in sorted(self.directory.glob("*.yaml")))

    def __len__(self) -> int:
        return sum(1 for _ in self.directory.glob("*.yaml"))


def catalogue_names() -> Mapping[str, str]:
    """The catalogue's agents, by id: their names (`CatalogueNames`)."""
    return CatalogueNames()


def paused_of(
    sessions: Sequence[Mapping[str, Any]],
    where: str,
    deployments: Optional[Mapping[str, Mapping[str, Any]]] = None,
    names: Optional[Mapping[str, str]] = None,
    states: Tuple[str, ...] = ("paused",),
    in_catalogue: Optional[Callable[[str], bool]] = None,
) -> List[Paused]:
    """The sessions among described ones (`describe`'s shape: ``uid``,
    ``agent_uid``, ``state``, ``name``, ``turns``, ``agent``, ``kind``,
    ``instance``, ``runs_on``, ``opened_at``…): the paused ones, unless other
    ``states`` are named.

    ``deployments`` are the person's, by uid (their agent's name, their
    address, whether it is paused); ``names`` the catalogue's agents'
    names by id; ``in_catalogue`` says whether an agentspec is one of the
    catalogue's (what a runtime on Datalayer can start).
    """
    deployments = deployments or {}
    names = catalogue_names() if names is None else names
    in_catalogue = in_catalogue or agentspec_in_catalogue
    rows: List[Paused] = []
    for session in sessions:
        if session.get("state") not in states:
            continue
        instance = session.get("instance") or {}
        agentspec_uid = str(
            session.get("agentspec_uid") or instance.get("agentspec_uid") or ""
        )
        deployment_uid = str(
            session.get("deployment_uid") or instance.get("deployment_uid") or ""
        )
        kind = str(session.get("kind") or session_kind(agentspec_uid))
        runs_on = session.get("runs_on") or {}
        deployment = deployments.get(deployment_uid) or {}
        why_not = address = team_run = ""
        if runs_on.get("kind") == "team_run":
            team_run = str(runs_on.get("execution_id") or "")
            if team_run:
                address = f"{SITE}/executions/{team_run}"
            else:
                why_not = TEAM_WHY_NOT
        elif kind == "agent" and deployment_uid:
            if not deployment:
                why_not = DEPLOYMENT_WHY_NOT
            slug = str(deployment.get("slug") or "")
            if slug and deployment.get("target") == "hosted":
                address = f"{SITE}/agents/{slug}?thread={session.get('uid') or ''}"
        elif kind == "runtime-agent" and where == ON_DATALAYER:
            spec = (
                agentspec_uid[len("agent:") :]
                if agentspec_uid.startswith("agent:")
                else str(session.get("agent") or "")
            )
            if spec and not in_catalogue(spec):
                why_not = AGENT_WHY_NOT.format(agent=spec)
        agentspec_name = ""
        if kind == "agent":
            agentspec_name = (
                str(deployment.get("agentspec_name") or "")
                or names.get(agentspec_uid, "")
                or str((session.get("agentspec") or {}).get("name") or "")
            )
        rows.append(
            Paused(
                uid=str(session.get("uid") or session.get("session_uid") or ""),
                kind=kind,
                agent=str(session.get("agent") or session.get("agent_spec_id") or ""),
                name=str(session.get("name") or ""),
                where=where,
                started_at=str(
                    session.get("started_at") or session.get("opened_at") or ""
                ),
                agent_uid=str(session.get("agent_uid") or ""),
                turns=int(session.get("turns") or 0),
                agentspec_uid=agentspec_uid,
                agentspec_name=agentspec_name,
                deployment_uid=deployment_uid,
                why_not=why_not,
                address=address,
                state=str(session.get("state") or ""),
                team_run=team_run,
                runs_on=str(runs_on.get("kind") or ""),
                runs_on_id=str(runs_on.get("uid") or runs_on.get("arn") or ""),
                deployment_paused=bool(deployment)
                and str(deployment.get("state") or "live") == "paused",
                locality=str(session.get("locality") or where),
                mode=str(session.get("mode") or ""),
            )
        )
    return rows


# --- this machine ---------------------------------------------------------------------


def this_machine() -> str:
    """The machine a session names as holding it: a digest of its name, never the name."""
    return hashlib.sha256(socket.gethostname().encode()).hexdigest()[:16]


def holder() -> Dict[str, Any]:
    """The process that holds a session opened on this machine: written in
    the session's details by a local runtime, so a listing can tell an open
    session from one whose process is gone.
    """
    return {"pid": os.getpid(), "host": this_machine()}


def process_gone(held_by: Any) -> Optional[bool]:
    """Whether the process that held a session is gone from this machine:
    ``None`` when that is not known — nobody said who held it, or it was held
    on another machine.
    """
    if not isinstance(held_by, Mapping):
        return None
    try:
        pid = int(held_by.get("pid") or 0)
    except (TypeError, ValueError):
        return None
    if pid <= 0 or str(held_by.get("host") or "") != this_machine():
        return None
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except PermissionError:
        return False
    return False


async def _local_described(root: Optional[Path]) -> List[Dict[str, Any]]:
    """Every session of every local agent on this machine, described; an
    ``open`` one whose process is gone is paused, and written so.
    """
    from agent_runtimes.sessions import SessionsCapability, local_store
    from agent_runtimes.sessions.agents import local_agent_uids
    from agent_runtimes.sessions.roots import sessions_root

    folder = root or sessions_root()
    by_spec = local_agent_uids(folder)
    uids = dict(by_spec)
    if folder.is_dir():
        # Agents whose folder is here, named in `agents.json` or not.
        for child in folder.iterdir():
            if child.is_dir() and child.name not in uids.values():
                uids[child.name] = child.name
    described: List[Dict[str, Any]] = []
    for spec_id, agent_uid in uids.items():
        store = local_store(agent_uid, folder)
        if not store.folder.is_dir():
            continue
        sessions = SessionsCapability(
            agent_uid,
            store=store,
            agent_spec_id=spec_id if spec_id != agent_uid else "",
        )
        for info in await sessions.list():
            kept = dict(info.metadata)
            state = str(kept.get("state") or "open")
            if state == "open" and process_gone(kept.get("held_by")):
                # The runtime that held it is gone: paused, as the rule says.
                info = await sessions.set_details(info.session_uid, state="paused")
                kept = dict(info.metadata)
                state = "paused"
            described.append(
                {
                    **kept,
                    "uid": info.session_uid,
                    "agent_uid": info.agent_uid,
                    "state": state,
                    "name": info.name,
                    "turns": info.turns,
                    "agent": str(kept.get("agent") or info.agent_spec_id or spec_id),
                    "opened_at": info.opened_at,
                    "locality": info.locality,
                    "mode": info.mode,
                }
            )
    return described


def local_paused(
    root: Optional[Path] = None,
    names: Optional[Mapping[str, str]] = None,
    states: Tuple[str, ...] = ("paused",),
) -> List[Paused]:
    """The sessions kept in files on this machine: the paused ones, unless
    other ``states`` are named.
    """
    return paused_of(
        asyncio.run(_local_described(root)), ON_THIS_MACHINE, None, names, states
    )


# --- Datalayer ------------------------------------------------------------------------


async def _deployments_of(
    token: str, sessions: Sequence[Mapping[str, Any]]
) -> List[Dict[str, Any]]:
    """The caller's deployments, when one of the sessions is a deployment's:
    their agents' names and addresses, for what is opened there.
    """
    if not any(session.get("deployment_uid") for session in sessions):
        return []
    import httpx
    from datalayer_core.utils.urls import DatalayerURLs

    url = getattr(DatalayerURLs.from_environment(), "ai_agents_url", "") or ""
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.get(
            f"{url.rstrip('/')}/api/ai-agents/v1/agents/deployments",
            headers={"Authorization": f"Bearer {token}"},
        )
    if response.status_code < 300:
        return list((response.json() or {}).get("deployments") or [])
    return []


async def _ask_datalayer(token: str, states: Tuple[str, ...]) -> Dict[str, Any]:
    """The person's sessions on Datalayer of the ``states`` named, and their
    deployments: ``{sessions, deployments}`` — the Operator's AgentSession
    objects (`agent_runtimes.agent.cloud_sessions`).
    """
    from agent_runtimes.agent.cloud_sessions import LIVE_STATES, live_sessions

    live = tuple(state for state in states if state in LIVE_STATES)
    sessions: List[Dict[str, Any]] = []
    if live:
        sessions += await live_sessions(token, live[0] if len(live) == 1 else "")
    return {"sessions": sessions, "deployments": await _deployments_of(token, sessions)}


def cloud_paused(
    token: str,
    asker: Optional[Callable[[str], Dict[str, Any]]] = None,
    names: Optional[Mapping[str, str]] = None,
    states: Tuple[str, ...] = ("paused",),
) -> List[Paused]:
    """The person's sessions on Datalayer: the paused ones, unless other
    ``states`` are named, as the Operator says them.

    Raises
    ------
    Exception
        Whatever kept Datalayer from answering: `paused_sessions` says it
        in a line and goes on.
    """
    answered = asker(token) if asker else asyncio.run(_ask_datalayer(token, states))
    deployments = {
        str(deployment.get("uid") or ""): deployment
        for deployment in answered.get("deployments") or []
    }
    return paused_of(
        list(answered.get("sessions") or []), ON_DATALAYER, deployments, names, states
    )


def session_named(
    token: str,
    named: str,
    *,
    root: Optional[Path] = None,
    names: Optional[Mapping[str, str]] = None,
) -> List[Paused]:
    """The sessions one address, or one uid, names, wherever they live: on
    this machine (its files) and, with a token, on Datalayer (the Operator's
    ``GET /api/runtimes/v1/sessions/{uid}``).

    Raises
    ------
    agent_runtimes.agent.cloud_sessions.CloudSessionsRefused
        The Operator did not answer.
    """
    from agent_runtimes.agent.cloud_sessions import live_session

    names = catalogue_names() if names is None else names
    agent_uid, _, uid = named.rpartition(":")
    agent_uid, uid = agent_uid.upper(), uid.upper()
    rows = [
        row
        for row in local_paused(root, names, STATES)
        if row.uid == uid and (not agent_uid or row.agent_uid == agent_uid)
    ]
    if not token:
        return rows
    live = asyncio.run(live_session(token, uid))
    found = [live] if live is not None else []
    if agent_uid:
        found = [
            one
            for one in found
            if str(one.get("agent_uid") or "").upper() in ("", agent_uid)
        ]
    deployments = {
        str(deployment.get("uid") or ""): deployment
        for deployment in asyncio.run(_deployments_of(token, found))
    }
    return rows + paused_of(found, ON_DATALAYER, deployments, names, STATES)


def paused_sessions(
    *,
    token: str = "",
    root: Optional[Path] = None,
    asker: Optional[Callable[[str], Dict[str, Any]]] = None,
    say: Callable[[str], None] = print,
    names: Optional[Mapping[str, str]] = None,
    states: Tuple[str, ...] = ("paused",),
) -> List[Paused]:
    """Every paused session the person may go on with, newest first: those
    on this machine and, with a token, those on Datalayer. Not signed in,
    the local ones only; Datalayer failing is said in a line. Every state
    with ``states=STATES``: what `agent sessions ls` lists.
    """
    names = catalogue_names() if names is None else names
    rows = local_paused(root, names, states)
    if token:
        try:
            rows += cloud_paused(token, asker, names, states)
        except Exception as refused:  # noqa: BLE001 - said, never fatal to the start
            say(
                f"Your sessions on Datalayer could not be listed ({str(refused)[:160]}): going on without them."
            )
    return sorted(rows, key=lambda row: row.started_at, reverse=True)


#: Every state a session has, for a listing of all of them.
STATES = ("open", "paused")

#: What is listed: the sessions that run (``open``) and those that can be
#: gone on with (``paused``).
LISTED_STATES = ("open", "paused")


def is_listed(row: Paused) -> bool:
    """Whether a session is listed: it runs, or it can be gone on with —
    from here, or at the address it is opened at.
    """
    if row.state == "open":
        return True
    return row.state == "paused" and (row.resumable or bool(row.address))


def listed(rows: Sequence[Paused]) -> List[Paused]:
    """The sessions among some that are listed (`is_listed`), each once in its place."""
    seen: set[tuple[str, str]] = set()
    kept: List[Paused] = []
    for row in rows:
        if is_listed(row) and (row.uid, row.where) not in seen:
            seen.add((row.uid, row.where))
            kept.append(row)
    return kept


class RunsElsewhere(Exception):
    """An open session that a terminal cannot join where it runs: said in a sentence."""


def joined_runtime(row: Paused, running: Callable[[], Sequence[str]]) -> str:
    """The runtime an open session runs on, to be joined rather than resumed:
    its uid, when it runs on a runtime on Datalayer that ``running`` (the
    names and uids of the person's running runtimes) still lists. ``""``
    for a session that is resumed as a paused one is.

    Raises
    ------
    RunsElsewhere
        An open session that runs where a terminal cannot join it: a seat of
        a running team run, or a run in AgentCore.
    """
    if row.state != "open" or row.where != ON_DATALAYER:
        return ""
    if row.team_run:
        raise RunsElsewhere(
            f"Session {row.session_address} is a seat of team run {row.team_run}, which is running: "
            f"follow it with `agent-teams sessions show {row.team_run}` or at {row.address}; "
            f"once it is paused, `{team_resume_command(row.team_run)}` goes on with it."
        )
    if row.runs_on == "agentcore":
        where = f": open it at {row.address}" if row.address else ""
        raise RunsElsewhere(
            f"Session {row.session_address} is running now in AgentCore, where a terminal cannot "
            f"join a run{where}. Once its run ends it is paused, and resumed from here."
        )
    if row.runs_on == "runtime" and row.runs_on_id not in ("", "local"):
        if row.runs_on_id in set(running()):
            return row.runs_on_id
    return ""


def paused_runtime(row: Paused, listed: Callable[[], Sequence[str]]) -> str:
    """The runtime a paused session paused with, to be resumed and the
    session gone on with there: its uid, when the session ran on a runtime on
    Datalayer that ``listed`` (the names and uids of the person's runtimes,
    paused ones among them) still lists. ``""`` otherwise: the session is
    then resumed on a new runtime.

    Its agent is there, under the ULID the session's address names: a new
    runtime's agent has another, and holds none of its sessions.
    """
    if (
        row.state != "paused"
        or row.where != ON_DATALAYER
        or row.team_run
        or row.runs_on != "runtime"
        or row.runs_on_id in ("", "local")
    ):
        return ""
    return row.runs_on_id if row.runs_on_id in set(listed()) else ""


def go_on_flag(state: str) -> str:
    """The flag of `agent` that goes on with a session in this state:
    ``--connect`` for one that runs now (``open``), ``--resume`` for a
    paused one. Read from the state already in hand, never asked again.
    """
    return "--connect" if state == "open" else "--resume"


def go_on_command(state: str, address: str) -> str:
    """`agent --connect <address>` for an open session, `agent --resume
    <address>` for a paused one (`go_on_flag`).
    """
    return f"agent {go_on_flag(state)} {address}"


def fork_command(row: Paused) -> str:
    """The command that forks a session to go on from it: a team run's
    seat is forked with its run, any other session by its address.
    """
    if row.team_run:
        return f"agent-teams sessions clone {row.team_run}"
    if row.agentspec_uid.startswith("team:"):
        return "agent-teams sessions clone <run> (`agent-teams sessions ls --all` names its run)"
    return f"agent sessions fork {row.session_address}"


def grouped(rows: List[Paused]) -> List[Tuple[str, List[Paused]]]:
    """The rows by where they live, *On this machine* first, each newest first."""
    return [
        (place, [row for row in rows if row.where == place])
        for place in (ON_THIS_MACHINE, ON_DATALAYER)
    ]


def _ago(moment: str, now: Optional[datetime] = None) -> str:
    """When, in words: ``3 hours ago``."""
    try:
        then = datetime.fromisoformat(moment.replace("Z", "+00:00"))
    except ValueError:
        return ""
    if then.tzinfo is None:
        then = then.replace(tzinfo=timezone.utc)
    seconds = max(0, int(((now or datetime.now(timezone.utc)) - then).total_seconds()))
    for size, word in ((86400, "day"), (3600, "hour"), (60, "minute")):
        if seconds >= size:
            count = seconds // size
            return f"{count} {word}{'s' if count != 1 else ''} ago"
    return "just now"


def paused_line(row: Paused, now: Optional[datetime] = None) -> str:
    """One paused session as the start offers it."""
    name = row.name[:60] or NO_NAME
    return " · ".join(
        part
        for part in (
            "Agent session",
            row.agent
            if row.kind == "runtime-agent"
            else (row.agentspec_name or row.agentspec_uid),
            f"“{name}”",
            # Its address: what `--resume` takes.
            row.session_address,
            f"started {_ago(row.started_at, now)}" if _ago(row.started_at, now) else "",
        )
        if part
    )


__all__ = [
    "go_on_command",
    "go_on_flag",
    "ON_DATALAYER",
    "ON_THIS_MACHINE",
    "Paused",
    "ResumePlan",
    "local_paused",
    "paused_line",
    "paused_of",
    "paused_sessions",
    "cloud_paused",
    "session_named",
    "AGENT_WHY_NOT",
    "DEPLOYMENT_WHY_NOT",
    "agentspec_in_catalogue",
    "MANAGED",
    "MANAGED_BY_PLACE",
    "PLACE_TITLES",
    "SEPARATOR",
    "LISTED_STATES",
    "STATES",
    "TEAM_WHY_NOT",
    "fork_command",
    "holder",
    "joined_runtime",
    "paused_runtime",
    "process_gone",
    "RunsElsewhere",
    "is_listed",
    "listed",
    "grouped",
    "TeamResumeUnavailable",
    "catalogue_names",
    "resume_plan",
    "resume_team_run",
    "team_resume_command",
    "this_machine",
]
