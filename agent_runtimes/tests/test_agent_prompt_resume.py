# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""``agent --resume <address> --prompt …`` (paused), ``agent --connect <address>
--prompt …`` (open) and ``agent --continue --prompt …``: the lines go on with
the session named, where it lives, its agent started; what ``--prompt`` cannot
go on with is refused in one sentence, and so is each flag on the other's
sessions.
"""

from __future__ import annotations

import asyncio
from typing import Any, List

import pytest
from typer.testing import CliRunner

from agent_runtimes.agent.paused import ON_DATALAYER, ON_THIS_MACHINE, Paused
from agent_runtimes.chat import cli
from agent_runtimes.commands import sessions as sessions_command
from agent_runtimes.tests.test_app_sessions import uid

#: The agents the sessions are of: one on Datalayer, one of this machine.
CLOUD_AGENT, LOCAL_AGENT = uid("cloud-agent"), uid("local-agent")
CLOUD, LOCAL, APP = uid("cloud-session"), uid("local-session"), uid("app-session")


def _row(session_uid: str, **fields: Any) -> Paused:
    said: dict = {
        "uid": session_uid,
        "agent_uid": CLOUD_AGENT,
        "kind": "runtime-agent",
        "agent": "default",
        "name": "A conversation",
        "where": ON_DATALAYER,
        "started_at": "2026-11-11T09:00:00+00:00",
        "agentspec_uid": "agent:assistant",
        "state": "paused",
    }
    said.update(fields)
    return Paused(**said)


ROWS = [
    _row(CLOUD, runs_on="runtime", runs_on_id="01m945rxt0ar1atr527d99fjdy"),
    _row(
        LOCAL,
        agent_uid=LOCAL_AGENT,
        where=ON_THIS_MACHINE,
        agentspec_uid="agent:marketer",
        started_at="2026-11-10T09:00:00+00:00",
    ),
    _row(APP, kind="agent", agentspec_uid="app-1", agent="desk"),
]


@pytest.fixture
def called(monkeypatch: pytest.MonkeyPatch) -> List[tuple]:
    """``run_prompts`` recorded, and the person's sessions those above."""
    recorded: List[tuple] = []

    def run_prompts(prompts: List[str], **options: Any) -> int:
        recorded.append((prompts, options))
        return 0

    monkeypatch.setattr(cli, "run_prompts", run_prompts)
    monkeypatch.setattr(sessions_command, "_token", lambda: "the-token")
    monkeypatch.setattr(sessions_command, "every_session", lambda token: list(ROWS))
    monkeypatch.setattr(sessions_command, "_deployments_of", lambda token, uid: [])
    monkeypatch.setattr(
        sessions_command,
        "sessions_named",
        lambda token, named: [
            row for row in ROWS if named in (row.uid, row.session_address)
        ],
    )
    monkeypatch.setattr(
        sessions_command, "shared_session_named", lambda token, address: None
    )
    return recorded


def test_resume_with_prompt_goes_on_with_the_session_where_it_lives(
    called: List[tuple],
) -> None:
    result = CliRunner().invoke(
        cli.app, ["--resume", f"{CLOUD_AGENT}:{CLOUD}", "--prompt", "Which word?"]
    )
    assert result.exit_code == 0, result.output
    prompts, options = called[0]
    assert prompts == ["Which word?"]
    assert options["resume"] == CLOUD
    # On Datalayer, where it ran, with its agentspec: nobody is asked.
    assert options["cloud"] and not options["local"]
    assert options["agent_id"] == "assistant"


def test_continue_with_prompt_takes_the_most_recent_where_it_lives(
    called: List[tuple],
) -> None:
    result = CliRunner().invoke(cli.app, ["--continue", "--local", "--prompt", "Go on"])
    assert result.exit_code == 0, result.output
    _, options = called[0]
    assert options["resume"] == LOCAL
    assert options["local"] and not options["cloud"]
    assert options["agent_id"] == "marketer"

    called.clear()
    result = CliRunner().invoke(cli.app, ["-c", "--prompt", "Go on"])
    assert result.exit_code == 0, result.output
    assert called[0][1]["resume"] == CLOUD


def test_what_prompt_cannot_go_on_with_is_refused_in_a_sentence(
    called: List[tuple],
) -> None:
    runner = CliRunner()
    alone = runner.invoke(cli.app, ["--resume", "", "--prompt", "Hi"])
    assert alone.exit_code == 2
    assert "needs the session: <agent-ulid>:<session-ulid>" in alone.output

    app = runner.invoke(cli.app, ["--resume", f"{CLOUD_AGENT}:{APP}", "--prompt", "Hi"])
    assert app.exit_code == 2
    said = " ".join(app.output.split())
    assert "a deployed agent's session" in said
    assert (
        f"resume it with `agent --resume {CLOUD_AGENT}:{APP}` without --prompt" in said
    )
    # How a person does post in it is named.
    assert f"`agent sessions join {CLOUD_AGENT}:{APP} --say" in said
    assert "an agent's session only" not in said

    nowhere = f"{CLOUD_AGENT}:{uid('no-such')}"
    missing = runner.invoke(cli.app, ["--resume", nowhere, "--prompt", "Hi"])
    assert missing.exit_code == 1
    assert f"There is no session {nowhere}" in missing.output

    elsewhere = runner.invoke(
        cli.app,
        ["--resume", f"{LOCAL_AGENT}:{LOCAL}", "--runtime", "rt-1", "--prompt", "Hi"],
    )
    assert elsewhere.exit_code == 2
    assert "lives on this machine" in elsewhere.output

    # A message as an argument is a new conversation: said, not run fresh.
    query = runner.invoke(
        cli.app, ["--resume", f"{CLOUD_AGENT}:{CLOUD}", "Which word?"]
    )
    assert query.exit_code == 2
    assert "give it with --prompt" in query.output
    assert called == []


def test_the_session_is_resumed_before_the_lines_and_a_refusal_stops_them(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``run_prompts`` runs ``/resume <uid>`` first; refused, no line runs."""
    from agent_runtimes.agent import session as agent_session
    from agent_runtimes.chat.commands import resume as resume_command

    class Process:
        def is_alive(self) -> bool:
            return False

    monkeypatch.setattr(
        cli, "_start_agent_runtime_server", lambda agent_id, **kwargs: (Process(), 9)
    )
    monkeypatch.setattr(cli, "_wait_for_server", lambda host, port, timeout: True)
    monkeypatch.setattr(
        agent_session,
        "conversation_url",
        lambda server, agent, **signed: f"{server}/api/v1/agents/agents/{agent}/ag-ui/",
    )
    ran: List[str] = []

    def refused(tux: Any, method: str, path: str, **kwargs: Any) -> Any:
        raise RuntimeError(f"No session {LOCAL_AGENT}:{LOCAL} is kept here.")

    async def run_line(self: Any, line: str) -> bool:
        ran.append(line)
        self.last_error = None
        if line.startswith("/resume"):
            await resume_command.execute(self, line.split(" ", 1)[1])
        return self.last_error is None

    from agent_runtimes.chat.tux import CliTux

    monkeypatch.setattr(resume_command, "ask", refused)
    monkeypatch.setattr(resume_command, "session_of", lambda tux: None)
    monkeypatch.setattr(CliTux, "run_line", run_line)
    # On this machine: `agent` alone is Datalayer, and signed out it stops before any line.
    code = cli.run_prompts(
        ["Which word?"], agent_id="marketer", local=True, resume=LOCAL
    )
    assert code == 1
    assert ran == [f"/resume {LOCAL}"]

    ran.clear()
    monkeypatch.setattr(
        resume_command, "execute", lambda tux, argv: asyncio.sleep(0, result=None)
    )
    assert (
        cli.run_prompts(["Which word?"], agent_id="marketer", local=True, resume=LOCAL)
        == 0
    )
    assert ran == [f"/resume {LOCAL}", "Which word?"]


def test_connect_takes_an_agent_s_ulid_for_a_new_session_on_it(
    called: List[tuple], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`agent --connect <agent-ulid>`: a new session on that agent, where it runs;
    `<agent-ulid>:<session-ulid>` goes on with that session."""
    from agent_runtimes.sessions import agents as local_agents

    runner = CliRunner()
    # Running on Datalayer: reached on the runtime one of its open sessions runs on.
    monkeypatch.setattr(
        sessions_command,
        "every_session",
        lambda token: [_row(CLOUD, state="open", runs_on="runtime", runs_on_id="rt-1")],
    )
    monkeypatch.setattr(cli, "_joined_runtime", lambda row: "rt-1")
    result = runner.invoke(cli.app, ["--connect", CLOUD_AGENT, "--prompt", "Go on"])
    assert result.exit_code == 0, result.output
    options = called[-1][1]
    assert options["runtime"] == "rt-1" and options["resume"] is None
    assert options["cloud"] and not options["local"]

    # Paused: resumed with one of its sessions, which the refusal names.
    monkeypatch.setattr(sessions_command, "every_session", lambda token: list(ROWS))
    paused = runner.invoke(cli.app, ["--connect", CLOUD_AGENT, "--prompt", "x"])
    assert paused.exit_code == 1
    assert f"`agent --resume {CLOUD_AGENT}:{CLOUD}` brings it back" in paused.output

    # Of this machine: started here, a new session on it.
    monkeypatch.setattr(
        local_agents, "local_agent_uids", lambda: {"marketer": LOCAL_AGENT}
    )
    here = runner.invoke(cli.app, ["--connect", LOCAL_AGENT, "--prompt", "Hi"])
    assert here.exit_code == 0, here.output
    options = called[-1][1]
    assert options["agent_id"] == "marketer" and options["local"]
    assert options["resume"] is None

    missing = runner.invoke(cli.app, ["--connect", "01nonexistent", "--prompt", "x"])
    assert missing.exit_code == 1
    assert "There is no agent 01NONEXISTENT" in missing.output
    # A session's ULID alone names no agent: the address is asked for.
    assert "<agent-ulid>:<session-ulid>" in missing.output

    # Deployed, not always-on, and no runtime runs it: said with what starts it.
    monkeypatch.setattr(cli, "_runtime_of_agent", lambda uid: "")
    monkeypatch.setattr(
        sessions_command,
        "_deployments_of",
        lambda token, uid: [{"agent_uid": uid, "state": "live", "slug": "notes"}],
    )
    deployed = runner.invoke(cli.app, ["--connect", "01deployed", "--prompt", "x"])
    assert deployed.exit_code == 1
    said = " ".join(deployed.output.split())
    assert "Agent 01DEPLOYED is deployed and not always-on" in said
    assert "`agent specs deploy 01DEPLOYED --always-on`" in said
    assert "There is no agent" not in said


def test_connect_with_prompt_reattaches_to_the_runtime_the_session_is_open_on(
    called: List[tuple], monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the runtime running and the session open, ``agent --connect <a>:<s>
    -q …`` launched a new runtime and agent, whose answer was "No session …
    is kept here": the lines now go on there, its agent left as it is."""
    from agent_runtimes.agent import launch

    open_row = _row(CLOUD, state="open", runs_on="runtime", runs_on_id="rt-1")
    monkeypatch.setattr(
        sessions_command, "sessions_named", lambda token, named: [open_row]
    )
    monkeypatch.setattr(launch, "running_runtimes", lambda client=None: ["rt-1"])
    result = CliRunner().invoke(
        cli.app, ["--connect", f"{CLOUD_AGENT}:{CLOUD}", "-q", "Which word?"]
    )
    assert result.exit_code == 0, result.output
    _, options = called[-1]
    assert options["runtime"] == "rt-1" and options["resume"] == CLOUD
    assert options["agent_id"] is None
    assert options["cloud"] and not options["local"]


def test_resume_with_prompt_resumes_the_runtime_a_session_paused_with(
    called: List[tuple], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Paused with its runtime, which Datalayer still lists: that runtime is
    named (`launch_cloud` resumes it first); gone, a new runtime is launched."""
    from agent_runtimes.agent import launch

    monkeypatch.setattr(
        launch, "running_runtimes", lambda client=None: ["01m945rxt0ar1atr527d99fjdy"]
    )
    runner = CliRunner()
    result = runner.invoke(
        cli.app, ["--resume", f"{CLOUD_AGENT}:{CLOUD}", "-q", "Which word?"]
    )
    assert result.exit_code == 0, result.output
    options = called[-1][1]
    assert options["runtime"] == "01m945rxt0ar1atr527d99fjdy"
    assert options["agent_id"] is None and options["resume"] == CLOUD

    monkeypatch.setattr(launch, "running_runtimes", lambda client=None: [])
    result = runner.invoke(
        cli.app, ["--resume", f"{CLOUD_AGENT}:{CLOUD}", "-q", "Which word?"]
    )
    assert result.exit_code == 0, result.output
    options = called[-1][1]
    assert options["runtime"] is None and options["agent_id"] == "assistant"


def test_each_flag_refuses_the_other_s_sessions_in_a_sentence(
    called: List[tuple], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--resume` brings back a paused session only: on an open one, or on an
    agent, it names `agent --connect …`; `--connect` on a paused one names
    `agent --resume …`. Exit 2, nothing run, decided from the row in hand."""
    runner = CliRunner()
    open_row = _row(CLOUD, state="open", runs_on="runtime", runs_on_id="rt-1")
    named: List[str] = []

    def sessions_named(token: str, uid: str) -> List[Paused]:
        named.append(uid)
        return [open_row]

    monkeypatch.setattr(sessions_command, "sessions_named", sessions_named)
    address = f"{CLOUD_AGENT}:{CLOUD}"
    for argv in (["--prompt", "Hi"], []):
        opened = runner.invoke(cli.app, ["--resume", address, *argv])
        assert opened.exit_code == 2, opened.output
        assert (
            f"Session {address} is open: `agent --connect {address}`" in opened.output
        )
    # One read of the session, no listing of runtimes, before the refusal.
    assert named == [address, address]

    agent = runner.invoke(cli.app, ["--resume", CLOUD_AGENT, "--prompt", "Hi"])
    assert agent.exit_code == 2
    assert f"`agent --connect {CLOUD_AGENT}` opens a new session" in agent.output

    monkeypatch.setattr(
        sessions_command, "sessions_named", lambda token, uid: [_row(CLOUD)]
    )
    paused = runner.invoke(cli.app, ["--connect", address, "--prompt", "Hi"])
    assert paused.exit_code == 2
    assert f"Session {address} is paused: `agent --resume {address}`" in paused.output

    both = runner.invoke(cli.app, ["--connect", address, "--resume", address])
    assert both.exit_code == 2
    assert "give one" in both.output
    assert called == []


def test_the_runtime_a_paused_session_paused_with() -> None:
    from agent_runtimes.agent.paused import paused_runtime

    listed = lambda: ["rt-1"]  # noqa: E731
    on_rt = {"runs_on": "runtime", "runs_on_id": "rt-1"}
    assert paused_runtime(_row(CLOUD, **on_rt), listed) == "rt-1"
    # Not listed any more: resumed on a new runtime.
    assert paused_runtime(_row(CLOUD, **on_rt), lambda: []) == ""
    # Open (joined instead), of this machine, a team run's seat, AgentCore's.
    assert paused_runtime(_row(CLOUD, state="open", **on_rt), listed) == ""
    assert paused_runtime(_row(CLOUD, where=ON_THIS_MACHINE, **on_rt), listed) == ""
    assert paused_runtime(_row(CLOUD, team_run="run-1", **on_rt), listed) == ""
    assert (
        paused_runtime(_row(CLOUD, runs_on="agentcore", runs_on_id="rt-1"), listed)
        == ""
    )
    assert (
        paused_runtime(_row(CLOUD, runs_on="runtime", runs_on_id="local"), listed) == ""
    )


def test_connect_finds_an_agent_with_no_session_on_its_runtime(
    called: List[tuple], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The exit of a runtime left before its first message says `agent --connect
    <agent-ulid>`: with no session to find it by, the agent is found on the
    runtime the Operator records it on."""
    from agent_runtimes.agent import launch

    monkeypatch.setattr(sessions_command, "every_session", lambda token: [])
    monkeypatch.setattr(launch, "runtime_of_agent", lambda agent_uid: "rt-1")
    result = CliRunner().invoke(cli.app, ["--connect", CLOUD_AGENT, "-q", "Hi"])
    assert result.exit_code == 0, result.output
    options = called[-1][1]
    assert options["runtime"] == "rt-1" and options["cloud"]

    def down(agent_uid: str) -> str:
        raise launch.CloudRefused("Datalayer did not list your runtimes: timed out")

    monkeypatch.setattr(launch, "runtime_of_agent", down)
    refused = CliRunner().invoke(cli.app, ["--connect", CLOUD_AGENT, "-q", "Hi"])
    assert refused.exit_code == 1
    assert "could not be listed to find agent" in refused.output


def test_a_listing_that_fails_launches_no_runtime_for_a_paused_session(
    called: List[tuple], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A timeout listing the runtimes is not their absence: said, and nothing
    launched, where it launched another billable runtime."""
    from agent_runtimes.agent import launch

    def down(client: Any = None) -> list:
        raise launch.CloudRefused("Datalayer did not list your runtimes: timed out")

    monkeypatch.setattr(launch, "running_runtimes", down)
    result = CliRunner().invoke(
        cli.app, ["--resume", f"{CLOUD_AGENT}:{CLOUD}", "-q", "Which word?"]
    )
    assert result.exit_code == 1
    assert "could not be listed to resume it" in result.output
    assert called == []


#: Another person's session, shared with the account signed in here (a team of its).
SHARED_AGENT, SHARED = uid("shared-agent"), uid("shared-session")


def test_resume_of_a_session_shared_with_the_account_joins_it(
    called: List[tuple], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The web app offers `agent --resume <address>` to the person signed in
    there; a terminal signed in as another account the session is shared
    with (an organization's user) found nothing — the Operator answers its
    owner's sessions only — and said "There is no session". It joins it.
    """
    address = f"{SHARED_AGENT}:{SHARED}"
    asked: List[str] = []

    def shared(token: str, named: str) -> Any:
        asked.append(named)
        return {"address": address, "state": "open", "shared": True}

    monkeypatch.setattr(sessions_command, "shared_session_named", shared)
    execs: List[List[str]] = []

    def execvp(program: str, arguments: List[str]) -> None:
        execs.append(arguments)
        raise SystemExit(0)

    monkeypatch.setattr(cli.os, "execvp", execvp)
    monkeypatch.setattr(sessions_command, "agent_program", lambda: "agent")
    with pytest.raises(SystemExit):
        cli._session_named(address.lower(), False, None, local=False, cloud=False)
    assert asked == [address.lower()]
    assert execs == [["agent", "sessions", "join", address]]

    # --prompt goes on with one's own sessions only: the join is said.
    result = CliRunner().invoke(cli.app, ["--resume", address, "--prompt", "Hi"])
    assert result.exit_code == 2
    assert f"`agent sessions join {address} --say <message>`" in result.output
    assert called == []


def test_shared_session_named_reads_the_agents_shared_sessions_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One bounded GET, of the agent the address names; a bare uid names no agent."""
    from agent_runtimes.agent import cloud_sessions

    asked: List[str] = []

    async def shared_sessions(token: str, agent_uid: str = "") -> List[dict]:
        asked.append(agent_uid)
        return [
            {"address": f"{SHARED_AGENT}:{uid('another')}"},
            {"agent_uid": SHARED_AGENT.lower(), "uid": SHARED.lower()},
        ]

    monkeypatch.setattr(cloud_sessions, "shared_sessions", shared_sessions)
    found = sessions_command.shared_session_named(
        "the-token", f"{SHARED_AGENT}:{SHARED}".lower()
    )
    assert found is not None and found["uid"] == SHARED.lower()
    assert asked == [SHARED_AGENT]
    assert sessions_command.shared_session_named("the-token", SHARED) is None
    assert sessions_command.shared_session_named("", f"{SHARED_AGENT}:{SHARED}") is None
    assert asked == [SHARED_AGENT]
