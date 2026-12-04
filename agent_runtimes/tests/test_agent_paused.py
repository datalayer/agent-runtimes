# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The paused sessions `agent` lists, and how each is resumed.

The rows from a local agent's files on this machine and a stubbed answer of
the Operator's; each resumed where the session lives; nothing drawn when
nobody is at the terminal; the platform's list failing said in a line and
not fatal. The screen itself: test_agent_start_screen.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import pytest

from agent_runtimes.agent import paused
from agent_runtimes.agent.paused import (
    Paused,
    paused_line,
    paused_sessions,
    resume_plan,
)
from agent_runtimes.sessions import LOCAL, SessionsCapability, local_store
from agent_runtimes.sessions.agents import kept_agent_uid
from agent_runtimes.tests.test_app_sessions import UIDS, uid

NOW = datetime(2026, 11, 11, 12, 0, tzinfo=timezone.utc)


def _kept(root: Path, name: str, agentspec_uid: str, state: str) -> None:
    """A session in a local agent's files, as a runtime on this machine keeps it."""
    spec = agentspec_uid.removeprefix("agent:")
    agent_uid = kept_agent_uid(spec, root)
    sessions = SessionsCapability(
        agent_uid,
        store=local_store(agent_uid, root),
        locality=LOCAL,
        agent_spec_id=spec,
    )
    asyncio.run(
        sessions.open(scope="local", title=f"Title of {name}", session_uid=uid(name))
    )
    asyncio.run(
        sessions.set_details(
            uid(name),
            state=state,
            turns=1,
            agent=spec,
            kind="runtime-agent",
            instance={"agentspec_uid": agentspec_uid},
            runs_on={"kind": "runtime", "uid": "local"},
        )
    )


def named(rows: List[Paused]) -> Dict[str, Paused]:
    """The rows by the names the test gave their uids."""
    names = {value: key for key, value in UIDS.items()}
    return {names.get(row.uid, row.uid): row for row in rows}


NAMES = {"decide": "Decide"}
#: The agent the cloud sessions are of, on Datalayer.
CLOUD_AGENT = uid("cloud-agent")


def _cloud(token: str) -> Dict[str, Any]:
    assert token == "the-token"
    return {
        "deployments": [
            {
                "uid": "dep-1",
                "agentspec_uid": "app-1",
                "agentspec_name": "Exchange Desk",
                "slug": "exchange-desk",
                "target": "hosted",
            }
        ],
        "sessions": _cloud_sessions(),
    }


def _cloud_sessions() -> List[Dict[str, Any]]:
    return [
        {
            "uid": uid("cloud-agent-1"),
            "agent_uid": CLOUD_AGENT,
            "agentspec_uid": "agent:marketer",
            "state": "paused",
            "agent": "marketer",
            "title": "The autumn campaign",
            "runs_on": {"kind": "runtime", "uid": "01m6gfaf"},
            "started_at": "2026-11-11T11:00:00+00:00",
            "turns": 4,
        },
        {
            "uid": uid("cloud-app-1"),
            "agent_uid": CLOUD_AGENT,
            "agentspec_uid": "app-1",
            "deployment_uid": "dep-1",
            "state": "paused",
            "agent": "crawler",
            "title": "Hi",
            "runs_on": {"kind": "runtime", "uid": "01m6gfag"},
            "started_at": "2026-11-11T09:00:00+00:00",
        },
        {
            "uid": uid("others-app-1"),
            "agent_uid": CLOUD_AGENT,
            "agentspec_uid": "app-9",
            "deployment_uid": "dep-of-somebody-else",
            "state": "paused",
            "agent": "crawler",
            "title": "Shared with me",
            "started_at": "2026-11-11T06:00:00+00:00",
        },
        {
            "uid": uid("preview-1"),
            "agent_uid": CLOUD_AGENT,
            "agentspec_uid": "decide",
            "state": "paused",
            "agent": "decide",
            "title": "Reply with one word.",
            "started_at": "2026-11-11T08:00:00+00:00",
        },
        {
            "uid": uid("seat-1"),
            "agent_uid": CLOUD_AGENT,
            "agentspec_uid": "team-coding-agents",
            "state": "paused",
            "agent": "coder",
            "title": "Fix it",
            "runs_on": {"kind": "team_run", "execution_id": "exec_400b", "seat": "c"},
            "started_at": "2026-11-11T07:00:00+00:00",
        },
        {
            "uid": uid("own-machine-1"),
            "agent_uid": CLOUD_AGENT,
            "agentspec_uid": "agent:conversationalist",
            "state": "paused",
            "agent": "conversationalist",
            "title": "Kept on Datalayer, ran here",
            "runs_on": {"kind": "runtime", "uid": "local"},
            "started_at": "2026-11-11T10:00:00+00:00",
        },
        {
            "uid": uid("open-1"),
            "agent_uid": CLOUD_AGENT,
            "agentspec_uid": "agent:x",
            "state": "open",
            "agent": "x",
        },
    ]


@pytest.fixture()
def files(tmp_path: Path) -> Path:
    root = tmp_path / "sessions"
    _kept(root, "local-paused-1", "agent:conversationalist", "paused")
    _kept(root, "local-open-1", "agent:conversationalist", "open")
    return root


def test_the_rows_from_this_machine_and_from_datalayer(files: Path) -> None:
    said: List[str] = []
    rows = paused_sessions(
        token="the-token", root=files, asker=_cloud, say=said.append, names=NAMES
    )
    assert said == []
    by_uid = named(rows)
    # Paused ones only: an open one is not offered.
    assert set(by_uid) == {
        "local-paused-1",
        "cloud-agent-1",
        "cloud-app-1",
        "own-machine-1",
        "preview-1",
        "seat-1",
        "others-app-1",
    }
    assert by_uid["local-paused-1"] == Paused(
        uid=uid("local-paused-1"),
        kind="runtime-agent",
        agent="conversationalist",
        title="Title of local-paused-1",
        where="local",
        started_at=by_uid["local-paused-1"].started_at,
        agent_uid=kept_agent_uid("conversationalist", files),
        turns=1,
        agentspec_uid="agent:conversationalist",
        runs_on="runtime",
        runs_on_id="local",
        locality="local",
    )
    assert by_uid["local-paused-1"].session_address == (
        f"{kept_agent_uid('conversationalist', files)}:{uid('local-paused-1')}"
    )
    assert (by_uid["cloud-agent-1"].where, by_uid["cloud-agent-1"].locality) == (
        "cloud",
        "cloud",
    )
    assert (
        by_uid["cloud-agent-1"].session_address
        == f"{CLOUD_AGENT}:{uid('cloud-agent-1')}"
    )
    # Held on Datalayer, whatever ran it last: it lives on Datalayer.
    assert by_uid["own-machine-1"].where == "cloud"
    assert by_uid["cloud-agent-1"].resumable
    # A Preview of an agent — a catalogue's, with no deployment — is
    # resumed from the terminal, named as its agent.
    preview = by_uid["preview-1"]
    assert (preview.kind, preview.resumable, preview.agentspec_name, preview.where) == (
        "agent",
        True,
        "Decide",
        "cloud",
    )
    # A session of one of the person's own deployments is resumed from the
    # terminal too, on Datalayer, where it lives; its address is kept.
    deployed = by_uid["cloud-app-1"]
    assert (
        deployed.kind,
        deployed.resumable,
        deployed.agentspec_name,
        deployed.where,
    ) == (
        "agent",
        True,
        "Exchange Desk",
        "cloud",
    )
    assert deployed.deployment_uid == "dep-1"
    assert (
        deployed.address
        == f"https://datalayer.ai/agents/exchange-desk?thread={uid('cloud-app-1')}"
    )
    # Somebody else's deployment is not: it says why.
    others = by_uid["others-app-1"]
    assert (others.resumable, others.why_not) == (False, paused.DEPLOYMENT_WHY_NOT)
    # A seat of a team run is resumed with its run, which `agent` lets go on.
    seat = by_uid["seat-1"]
    assert (seat.resumable, seat.why_not, seat.team_run, seat.address) == (
        True,
        "",
        "exec_400b",
        "https://datalayer.ai/executions/exec_400b",
    )
    # Newest first.
    started = [row.started_at for row in rows]
    assert started == sorted(started, reverse=True)


def test_a_line_says_kind_agent_title_where_and_when() -> None:
    row = Paused(
        uid="u",
        kind="runtime-agent",
        agent="marketer",
        title="The autumn campaign",
        where="cloud",
        started_at="2026-11-11T09:00:00+00:00",
    )
    assert paused_line(row, NOW) == (
        "Agent session · marketer · “The autumn campaign” · u · started 3 hours ago"
    )
    here = Paused(
        "u",
        "agent",
        "crawler",
        "",
        "local",
        "",
        agentspec_uid="app-1",
        agentspec_name="Exchange Desk",
    )
    # An agent's session is named by its agent's name, not its agentspec.
    assert paused_line(here, NOW) == (
        "Agent session · Exchange Desk · “(no title)” · u"
    )


def test_not_signed_in_lists_this_machines_only(files: Path) -> None:
    def never(token: str) -> Dict[str, Any]:
        raise AssertionError("Nobody signed in: Datalayer is not asked.")

    rows = paused_sessions(token="", root=files, asker=never, say=lambda line: None)
    assert [row.uid for row in rows] == [uid("local-paused-1")]


def test_datalayer_failing_is_said_in_a_line_and_not_fatal(
    files: Path,
) -> None:
    def offline(token: str) -> Dict[str, Any]:
        raise OSError("Name or service not known")

    said: List[str] = []
    rows = paused_sessions(
        token="the-token", root=files, asker=offline, say=said.append
    )
    assert [row.uid for row in rows] == [uid("local-paused-1")]
    assert said == [
        "Your sessions on Datalayer could not be listed (Name or service not known): going on without them."
    ]


def test_each_session_is_resumed_where_it_lives(files: Path) -> None:
    rows = paused_sessions(
        token="the-token", root=files, asker=_cloud, say=lambda _: None, names=NAMES
    )
    by_uid = named(rows)

    # A seat of a team run: its run is what is resumed.
    plan = resume_plan(by_uid["seat-1"])
    assert (plan.team_run, plan.agentspec_uid, plan.uid) == (
        "exec_400b",
        "",
        uid("seat-1"),
    )

    # A deployment's session is resumed on a runtime launched for it.
    plan = resume_plan(by_uid["cloud-app-1"])
    assert (plan.agentspec_uid, plan.deployment, plan.cloud) == ("app-1", "dep-1", True)

    # An agent's Preview is resumed by starting its agent.
    plan = resume_plan(by_uid["preview-1"])
    assert (plan.uid, plan.agentspec_uid, plan.cloud) == (
        uid("preview-1"),
        "decide",
        True,
    )
    assert plan.deployment == ""

    # A cloud one is resumed on Datalayer, a local one on this machine,
    # each with its agent, nobody asked where.
    plan = resume_plan(by_uid["cloud-agent-1"])
    assert (plan.uid, plan.agent, plan.cloud, plan.address) == (
        uid("cloud-agent-1"),
        "marketer",
        True,
        f"{CLOUD_AGENT}:{uid('cloud-agent-1')}",
    )
    assert plan.agentspec_uid == ""
    plan = resume_plan(by_uid["local-paused-1"])
    # Kept in its agent's files: resumed on this machine, signed in or not.
    assert (plan.agent, plan.cloud, plan.address) == (
        "conversationalist",
        False,
        by_uid["local-paused-1"].session_address,
    )
    assert resume_plan(by_uid["own-machine-1"]).cloud is True


def test_a_run_nobody_is_at_asks_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    """`agents` piped: the sessions printed, no launch row, nothing started."""
    from agent_runtimes.agent import launch
    from agent_runtimes.commands import agents, sessions

    monkeypatch.setattr(launch, "interactive", lambda: False)
    drawn: List[Any] = []
    monkeypatch.setattr(
        sessions,
        "run_picker",
        lambda *args, **kwargs: drawn.append((args, kwargs)),
    )
    started: List[Any] = []
    agents.pick_or_start(run=started.append)
    assert drawn == [((False, False), {})] and started == []


def test_a_picked_session_is_resumed_before_the_first_prompt() -> None:
    """The prompt runs `/resume <uid>` as it starts, when one was picked."""
    from pathlib import Path as P

    from agent_runtimes.chat import cli, tux

    source = P(tux.__file__).read_text()
    assert 'await self.run_line(f"/resume {self.resume_at_start}")' in source
    assert "tux.resume_at_start = resume" in source
    wiring = P(cli.__file__).read_text()
    assert "resume=resume_uid," in wiring
    # `agent` alone draws no picker: the sessions are `agents`'.
    assert "_offer_paused" not in wiring


def test_the_application_of_a_session_is_read_to_start_it_again() -> None:
    from agent_runtimes.commands.agentspecs import ResumeRefused, resumed_application

    catalogue = {
        "decide": {"id": "decide", "name": "Decide", "kind": "chat"},
        "coded": {"id": "coded", "name": "Coded", "code": {"file": "app.py"}},
    }
    # A catalogue's agent, by its id: recorded under its id.
    assert resumed_application("decide", catalogue) == (catalogue["decide"], "")
    with pytest.raises(ResumeRefused, match="written in Python"):
        resumed_application("coded", catalogue)

    class Item:
        name = "Notes"
        version = 3

        def __init__(self, model: Dict[str, Any]) -> None:
            self.model = model

    class Studio:
        def __init__(self, model: Dict[str, Any]) -> None:
            self.model = model

        def item(self, uid: str) -> Any:
            assert uid == "01M4APP"
            return Item(self.model)

    from agent_runtimes.agents.store import AGENTSPEC_ITEM_FORMAT

    spec = {"schema": "agent/v1", "id": "notes", "name": "Notes", "kind": "chat"}
    # One the person keeps in the Studio: recorded under the Studio's uid.
    document, uid = resumed_application(
        "01M4APP", catalogue, Studio({"format": AGENTSPEC_ITEM_FORMAT, "spec": spec})
    )
    assert (document, uid) == (spec, "01M4APP")
    with pytest.raises(ResumeRefused, match="older form"):
        resumed_application("01M4APP", catalogue, Studio({"format": "old"}))


def test_an_application_picked_is_started_and_resumed() -> None:
    """The start hands an agent's session to what starts its agent."""
    from pathlib import Path as P

    from agent_runtimes.chat import cli
    from agent_runtimes.commands import agentspecs as apps

    wiring = P(cli.__file__).read_text()
    assert "if plan.agentspec_uid:" in wiring
    assert "resume_agent_session(" in wiring
    source = P(apps.__file__).read_text()
    assert (
        "configure_on(base_url, document, agentspec_uid=studio_uid or None)" in source
    )
    assert "resume=session_uid," in source
    assert "session_agui_url(base_url, agent_name)" in source
    assert "deployment_uid=plan.deployment," in wiring


def test_an_application_kept_on_datalayer_is_configured_under_its_uid(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Its sessions are recorded, and resumed, under the uid Datalayer knows it by."""
    import httpx

    from agent_runtimes.commands.agentspecs import configure_on
    from agent_runtimes.routes.agentspecs import ConfigureAppRequest

    sent: List[Dict[str, Any]] = []

    class Answer:
        status_code = 200

        def json(self) -> Dict[str, Any]:
            return {"setup": []}

    def post(url: str, json: Dict[str, Any], timeout: float) -> Answer:
        sent.append({"url": url, **json})
        return Answer()

    monkeypatch.setattr(httpx, "post", post)
    configure_on("http://runtime", {"id": "notes"}, agentspec_uid="01M4APP")
    configure_on("http://runtime", {"id": "decide"})
    assert sent[0] == {
        "url": "http://runtime/api/v1/agents/configure",
        "agentspec": {"id": "notes"},
        "agentspec_uid": "01M4APP",
    }
    assert "agentspec_uid" not in sent[1]
    assert (
        ConfigureAppRequest(agentspec={}, agentspec_uid="01M4APP").agentspec_uid
        == "01M4APP"
    )
    assert ConfigureAppRequest(agentspec={}).agentspec_uid is None


def test_a_deployment_of_the_persons_is_read_to_start_its_agent_again() -> None:
    from agent_runtimes.agents.deployments import Deployment
    from agent_runtimes.agents.store import AGENTSPEC_ITEM_FORMAT
    from agent_runtimes.commands.agentspecs import ResumeRefused, deployed_application

    spec = {"schema": "agent/v1", "id": "notes", "name": "Notes", "kind": "chat"}

    class Item:
        name = "Notes"

        def __init__(self, version: int) -> None:
            self.version = version
            self.model = {"format": AGENTSPEC_ITEM_FORMAT, "spec": spec}

    class Studio:
        def __init__(self, kept: int) -> None:
            self.kept = kept

        def list(self) -> List[Deployment]:
            return [
                Deployment(
                    uid="dep-1", agentspec_uid="01M4APP", version=3, slug="notes"
                )
            ]

        def item(self, uid: str) -> Any:
            assert uid == "01M4APP"
            return Item(self.kept)

    # The instance its page gives a runtime: the runtime acts as its principal.
    assert deployed_application("dep-1", Studio(3)) == (
        spec,
        {"agentspec_uid": "01M4APP", "deployment_uid": "dep-1", "version": 3},
    )
    with pytest.raises(ResumeRefused, match="not one of yours"):
        deployed_application("dep-of-somebody-else", Studio(3))
    with pytest.raises(
        ResumeRefused, match="runs version 3 and the Studio keeps version 4"
    ):
        deployed_application("dep-1", Studio(4))


def test_a_seat_whose_run_is_not_named_is_drawn_with_why() -> None:
    rows = paused.paused_of(
        [
            {
                "uid": uid("seat-2"),
                "agentspec_uid": "team-coding-agents",
                "state": "paused",
                "agent": "coder",
                "runs_on": {"kind": "team_run", "seat": "c"},
                "started_at": "2026-11-11T07:00:00+00:00",
            }
        ],
        paused.ON_DATALAYER,
        None,
        {},
    )
    assert (rows[0].resumable, rows[0].team_run, rows[0].why_not) == (
        False,
        "",
        paused.TEAM_WHY_NOT,
    )
    assert "agent-teams sessions resume <run>" in paused.TEAM_WHY_NOT


def test_a_team_run_is_resumed_with_the_team_command() -> None:
    import typer

    asked: List[List[str]] = []
    assert paused.team_resume_command("exec_400b") == (
        "agent-teams sessions resume exec_400b"
    )
    # The command is run with the run's id, and its exit code answered.
    assert paused.resume_team_run("exec_400b", run=asked.append) == 0
    assert asked == [["resume", "exec_400b"]]

    # A refusal — a run that is open, or ended — is the command's own
    # sentence and exit code.
    def refused(arguments: List[str]) -> None:
        raise typer.Exit(1)

    assert paused.resume_team_run("exec_400b", run=refused) == 1
    # Run in process, a command that exits answers its code.
    assert paused.resume_team_run("exec_400b", run=lambda arguments: 1) == 1


def test_the_team_command_is_the_real_one() -> None:
    # `agent-teams sessions resume <execution>` exists where the team
    # commands are installed: the group `agent` runs has that verb.
    sessions_commands = pytest.importorskip("agent_teams.sessions_commands")
    names = {
        command.name or command.callback.__name__
        for command in sessions_commands.sessions_app.registered_commands
    }
    assert "resume" in names
