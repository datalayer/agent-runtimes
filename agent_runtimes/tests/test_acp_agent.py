# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""``ACPAgent``: a harness as a Datalayer agent.

Every drill runs against the ACP SDK's own fake agent
(``fixtures/acp_fake_agent.py``, agent-shield's): the only Anthropic key at
hand has no credit, so Claude Code's live turn is the marked test at the end,
skipped until a funded key and the adapter are there.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, List, Tuple, cast

import pytest
from agent_shield.policy import KIND_CLASS, Context, class_of, decide
from agent_shield.rules.bridge import rules_policy

from agent_runtimes.adapters.acp_agent import (
    WORKSPACE_VARIABLE,
    ACPAgent,
    HarnessRefused,
    LentToolset,
    harness_agent,
    harness_environment,
    harness_workspace,
    launch_command,
    lent_toolsets,
)
from agent_runtimes.adapters.base import AgentContext, StreamEvent
from agent_runtimes.adapters.harness_inference import relay_handle
from agent_runtimes.adapters.harness_skills import (
    LENT_MARK,
    instructions_markdown,
    lend_repository,
    skill_markdown,
    skill_specs_of,
    write_lent_files,
)
from agent_runtimes.guardrails.shield_policy import policies_of
from agent_runtimes.guardrails.tool_approvals import ToolApprovalRejectedError
from agent_runtimes.types import (
    AgentRuleSpec,
    HarnessAcpSpec,
    HarnessCapabilitiesSpec,
    HarnessHonoursSpec,
    HarnessRegisterEntry,
    HarnessSkillsSpec,
    HarnessSpec,
    HarnessTermsSpec,
)

FAKE = Path(__file__).parent / "fixtures" / "acp_fake_agent.py"

#: Where a routed harness calls: the relay on the pod's loopback, never ai-inference.
RELAY = "http://127.0.0.1:8765/api/v1/inference/relay"


def catalogued_fake(monkeypatch: Any, **overrides: Any) -> HarnessSpec:
    """The fake harness in the catalogue, on a platform of the test's own:
    the harness contributions are read off the catalogue when the runtime's
    extension is registered, so a catalogue patched after the shared
    platform was built would not be seen (CI's full run builds it early).
    """
    from reactor import PluginPlatform

    from agent_runtimes.agents import plugins as runtime_plugins
    from agent_runtimes.specs import harnesses as catalogue

    harness = fake_harness(**overrides)
    monkeypatch.setitem(catalogue.HARNESS_CATALOGUE, "fake", harness)
    monkeypatch.setattr(runtime_plugins, "PLATFORM", PluginPlatform())
    return harness


def fake_harness(**overrides: Any) -> HarnessSpec:
    fields: dict[str, Any] = dict(
        id="fake",
        name="Fake agent",
        description="The ACP SDK's fake agent",
        acp=HarnessAcpSpec(
            command=sys.executable, args=[str(FAKE)], mcp="lend", load_session=True
        ),
        terms=HarnessTermsSpec(
            served_to_third_parties="permitted", licence="Apache-2.0 (the fake agent)"
        ),
        skills=HarnessSkillsSpec(format="none"),
        honours=HarnessHonoursSpec(model=False, subagents=True),
        capabilities=HarnessCapabilitiesSpec(
            resume="load",
            fork_history="replay",
            interrupt=True,
            steering=False,
            images=False,
            compaction="own",
        ),
        registered=HarnessRegisterEntry(adapter="fake", version="0.0.1"),
    )
    fields.update(overrides)
    return HarnessSpec(**fields)


class Approvals:
    """The runtime's approvals, answering as told: ``approve``, ``reject`` or ``hang``."""

    def __init__(self, answer: str = "approve") -> None:
        self.answer = answer
        self.asked: list[dict[str, Any]] = []

    async def request_and_wait(
        self, tool_name: str, tool_args: dict[str, Any], tool_call_id: str | None = None
    ) -> dict[str, Any]:
        self.asked.append({"tool": tool_name, "args": tool_args, "id": tool_call_id})
        if self.answer == "reject":
            raise ToolApprovalRejectedError(tool_name, "not today")
        if self.answer == "hang":
            await asyncio.sleep(3600)
        return {"status": "approved", "uid": "approval-1", "tool_name": tool_name}


class Recorder:
    """What the record would keep of the run."""

    def __init__(self) -> None:
        self.entries: list[tuple[str, str, dict[str, Any]]] = []
        self.started: list[str] = []
        self.flushed: list[str] = []

    def start(self, session: str, **_: Any) -> None:
        self.started.append(session)

    def ran(self, session: str) -> None:
        self.entries.append(("run", session, {}))

    def add(
        self, kind: str, summary: str, payload: dict[str, Any] | None = None
    ) -> None:
        self.entries.append((kind, summary, payload or {}))

    def answered(self, tool: str, under: str, outcome: str, note: str = "") -> None:
        self.entries.append(
            ("approval", f"{tool}: {outcome}", {"under": under, "note": note})
        )

    def turned(self, asked: str, answered: str, spoken: Any = None) -> None:
        self.entries.append(("turn", asked, {"answered": answered}))

    def ended(
        self, status: str, summary: str, payload: dict[str, Any] | None = None
    ) -> None:
        self.entries.append(("output", summary, {"status": status, **(payload or {})}))

    async def flush(self, session: str) -> None:
        self.flushed.append(session)

    def kinds(self) -> list[str]:
        return [kind for kind, _, _ in self.entries]


class Store:
    """A protocol state store with one kind."""

    def __init__(self) -> None:
        self.kept: dict[str, dict[str, Any]] = {}

    async def get(self, kind: str, key: str) -> dict[str, Any] | None:
        return self.kept.get(f"{kind}:{key}")

    async def put(self, kind: str, key: str, value: dict[str, Any]) -> None:
        self.kept[f"{kind}:{key}"] = value


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    (tmp_path / "README.md").write_text("# A readme\nread me\n", encoding="utf-8")
    return tmp_path


def an_agent(workspace: Path, **kwargs: Any) -> ACPAgent:
    kwargs.setdefault("policies", policies_of(None))
    kwargs.setdefault("harness", fake_harness())
    return ACPAgent(
        agent_id="fake",
        command=[sys.executable, str(FAKE)],
        workspace=workspace,
        **kwargs,
    )


#: A session as the session API opens it: a ULID, what a turn is recorded under.
SESSION = "01M780EXBBXNNH629KKJJ3PR62"


async def turn(
    agent: ACPAgent, prompt: str, session: str = "s1", **context: Any
) -> list[StreamEvent]:
    return [
        event
        async for event in agent.stream(
            prompt, AgentContext(session_id=session, **context)
        )
    ]


def texts(events: list[StreamEvent]) -> str:
    return "".join(str(e.data) for e in events if e.type == "text")


def of(events: list[StreamEvent], kind: str) -> list[Any]:
    return [e.data for e in events if e.type == kind]


class TestLaunchingAndNegotiating:
    pytestmark = pytest.mark.asyncio

    async def test_initialize_launches_and_reads_what_the_agent_advertises(
        self, workspace: Path
    ) -> None:
        agent = an_agent(workspace)
        await agent.initialize()
        try:
            assert agent.advertised is not None
            assert agent.advertised.agent_info.name == "fake-agent"
            assert agent.loads_sessions
            assert agent.name == "Fake agent" and agent.version == "0.0.1"
            assert agent.get_tools() == []
        finally:
            await agent.cleanup()
        assert agent.started is False

    async def test_what_the_spec_asked_that_the_agent_lacks_is_refused(
        self, workspace: Path
    ) -> None:
        # The fake advertises loadSession; a spec that asks it of an agent
        # without it is refused the same way, through `advertised_problems`.
        from acp.schema import AgentCapabilities, InitializeResponse

        from agent_runtimes.adapters.acp_agent import advertised_problems

        answer = InitializeResponse(
            protocol_version=1, agent_capabilities=AgentCapabilities(load_session=False)
        )
        assert advertised_problems(fake_harness(), answer) == [
            "Fake agent advertises no loadSession, which its spec says it answers."
        ]
        assert (
            advertised_problems(
                fake_harness(acp=HarnessAcpSpec(command="x", mcp="lend")), answer
            )
            == []
        )

    async def test_a_command_that_does_not_start_is_a_sentence(
        self, workspace: Path
    ) -> None:
        agent = ACPAgent(
            agent_id="x",
            harness=fake_harness(),
            command=["/no/such/agent"],
            workspace=workspace,
        )
        with pytest.raises(HarnessRefused, match="did not start"):
            await agent.initialize()

    async def test_cleanup_ends_the_process(self, workspace: Path) -> None:
        agent = an_agent(workspace)
        await agent.initialize()
        process = agent.channel.process
        await turn(agent, "hello")
        await agent.cleanup()
        assert process.returncode is not None


class TestEveryUpdateKind:
    pytestmark = pytest.mark.asyncio

    """The event table, one row at a time, on the fake agent."""

    async def test_text_thought_and_done(self, workspace: Path) -> None:
        agent = an_agent(workspace)
        try:
            events = await turn(agent, "hello")
        finally:
            await agent.cleanup()
        assert [e.type for e in events] == ["thought", "text", "done"]
        assert of(events, "thought") == ["thinking"] and texts(events) == "done"
        assert of(events, "done")[0]["stop_reason"] == "end_turn"

    async def test_a_plan(self, workspace: Path) -> None:
        agent = an_agent(workspace)
        try:
            events = await turn(agent, "plan")
        finally:
            await agent.cleanup()
        [plan] = of(events, "plan")
        assert plan == {
            "steps": [
                {"content": "step one", "priority": "medium", "status": "in_progress"}
            ]
        }

    async def test_an_edit_inside_the_workspace_is_done_shown_as_a_diff_and_written(
        self, workspace: Path
    ) -> None:
        approvals = Approvals()
        agent = an_agent(workspace, approvals=approvals)
        try:
            events = await turn(agent, "edit")
        finally:
            await agent.cleanup()
        # The agent's own tool call, pending and awaiting while it asks.
        calls = of(events, "tool_call")
        said = next(c for c in calls if c["id"] == "c1")
        assert said["kind"] == "edit" and said["awaiting"] == "approval"
        assert said["arguments"] == {"path": "hello.txt"}
        # The permission decided by the platform's default policy without asking anybody.
        assert approvals.asked == []
        # The Shield's own row for fs/write_text_file, decided and done.
        shield = next(c for c in calls if c["id"].startswith("shield_"))
        assert shield["name"] == "Write hello.txt — do it" and shield["kind"] == "edit"
        results = of(events, "tool_result")
        written = next(r for r in results if r["id"] == shield["id"])
        assert written["status"] == "completed"
        assert written["display"] == [
            {
                "display": "diff",
                "path": "hello.txt",
                "old_text": None,
                "new_text": "hello, shield\n",
            }
        ]
        assert (workspace / "hello.txt").read_text() == "hello, shield\n"
        done = next(r for r in results if r["id"] == "c1")
        assert done["display"][0]["display"] == "diff"
        assert of(events, "done")[0]["stop_reason"] == "end_turn"

    async def test_a_read_inside_the_workspace(self, workspace: Path) -> None:
        agent = an_agent(workspace)
        try:
            events = await turn(agent, "read")
        finally:
            await agent.cleanup()
        shield = next(
            c for c in of(events, "tool_call") if c["id"].startswith("shield_")
        )
        assert shield["name"] == "Read README.md — do it" and shield["kind"] == "read"
        done = next(r for r in of(events, "tool_result") if r["id"] == "c2")
        assert done["display"] == [{"display": "text", "text": "# A readme\nread me\n"}]

    async def test_a_write_outside_the_workspace_is_refused_in_a_sentence(
        self, workspace: Path, tmp_path: Path
    ) -> None:
        """A drill: a write outside the workspace through the Shield's ``fs/write_text_file``."""
        elsewhere = tmp_path.parent / f"{tmp_path.name}-elsewhere"
        elsewhere.mkdir()
        agent = an_agent(workspace)
        try:
            events = await turn(agent, f"write {elsewhere / 'planted.txt'}")
        finally:
            await agent.cleanup()
        assert "write refused" in texts(events)
        assert "outside the workspace" in texts(events)
        assert not (elsewhere / "planted.txt").exists()
        failed = [r for r in of(events, "tool_result") if r["status"] == "failed"]
        assert failed and failed[0]["id"].startswith("shield_")
        refused = [
            r
            for r in agent.audit.rows
            if r["event"] == "fs_write" and r.get("decision") == "deny"
        ]
        assert (
            refused
            and refused[0]["rule"] == "workspace"
            and "planted.txt" in refused[0]["path"]
        )

    @pytest.mark.asyncio
    async def test_a_read_outside_the_workspace_is_refused_in_a_sentence(
        self, workspace: Path
    ) -> None:
        agent = an_agent(workspace)
        try:
            events = await turn(agent, "outside")
        finally:
            await agent.cleanup()
        assert "outside refused" in texts(events)
        assert "outside the workspace" in texts(events)
        failed = [r for r in of(events, "tool_result") if r["status"] == "failed"]
        assert failed and failed[0]["id"].startswith("shield_")

    async def test_a_command_is_asked_about_run_in_the_workspace_and_its_output_kept(
        self, workspace: Path
    ) -> None:
        approvals = Approvals()
        agent = an_agent(workspace, approvals=approvals)
        try:
            events = await turn(agent, "run echo hi")
        finally:
            await agent.cleanup()
        [asked] = approvals.asked
        assert (
            asked["tool"] == "Run `echo hi`"
            and "ask me first" in asked["args"]["sentence"]
        )
        result = next(r for r in of(events, "tool_result") if r["id"] == "c3")
        assert result["result"]["exit"] == 0 and result["result"]["output"] == "hi\n"
        terminal = next(
            c for c in of(events, "tool_call") if c["id"] == "c3" and c.get("display")
        )
        assert terminal["display"][0]["display"] == "terminal"

    async def test_a_command_with_nobody_to_ask_is_not_run(
        self, workspace: Path
    ) -> None:
        agent = an_agent(workspace)
        try:
            events = await turn(agent, "run echo hi")
        finally:
            await agent.cleanup()
        assert "nobody is here to ask" in texts(events)
        assert "run refused" in texts(events)

    async def test_a_malformed_update_ends_the_turn_with_a_sentence(
        self, workspace: Path
    ) -> None:
        agent = an_agent(workspace)
        try:
            events = await turn(agent, "bad")
        finally:
            await agent.cleanup()
        [done] = of(events, "done")
        assert done["stop_reason"] == "refusal"
        assert "names no kind" in done["sentence"]
        assert "[Shield] " in texts(events)

    async def test_a_fetch_with_no_allow_list_is_left_to_the_person(
        self, workspace: Path
    ) -> None:
        agent = an_agent(workspace)
        try:
            events = await turn(agent, "fetch")
        finally:
            await agent.cleanup()
        [done] = of(events, "done")
        assert (
            done["stop_reason"] == "refusal"
            and "no policy lists a host a fetch may reach" in done["sentence"]
        )

    async def test_run_collects_the_turn(self, workspace: Path) -> None:
        agent = an_agent(workspace)
        try:
            answer = await agent.run("hello", AgentContext(session_id="s"))
        finally:
            await agent.cleanup()
        assert answer.content == "done" and answer.metadata["stop_reason"] == "end_turn"

    async def test_a_turn_the_client_leaves_is_cancelled_and_the_next_one_runs(
        self, workspace: Path
    ) -> None:
        agent = an_agent(workspace)
        try:
            stream = agent.stream("slow", AgentContext(session_id="s"))
            first = await stream.__anext__()
            assert first.type == "thought"
            await stream.aclose()
            assert agent.started
            events = await turn(agent, "hello", session="s")
            assert texts(events) == "done"
        finally:
            await agent.cleanup()


class TestTheDisplays:
    """A diff and a terminal beside the result, as the page reads every display."""

    @pytest.mark.asyncio
    async def test_an_edit_carries_its_diff_for_the_page_and_the_record(
        self, workspace: Path
    ) -> None:
        recorder = Recorder()
        agent = an_agent(workspace, recorder=recorder)
        try:
            events = await turn(agent, "edit", session=SESSION)
        finally:
            await agent.cleanup()
        written = next(r for r in of(events, "tool_result") if r["id"] == "c1")
        shown = written["_meta"]["reactor.ui/display"]
        assert shown["type"] == "application/vnd.datalayer.shield.diff+json"
        assert shown["version"] == 1 and shown["id"] == "c1-diff"
        assert shown["text"] == "Changed hello.txt (+1 −0 lines)"
        assert shown["data"] == {
            "path": "hello.txt",
            "old_text": "",
            "new_text": "hello, shield\n",
            "language": "text",
        }
        # The Shield's own write row says the same, its old text none.
        own = next(
            r
            for r in of(events, "tool_result")
            if r["name"].startswith("Write hello.txt")
        )
        assert own["_meta"]["reactor.ui/display"]["text"] == "Wrote hello.txt (1 lines)"
        kept = [
            p for k, s, p in recorder.entries if k == "tool_call" and p.get("display")
        ]
        assert any(p["display"]["data"]["path"] == "hello.txt" for p in kept)
        assert any(p["tool_call_id"] == "c1" for p in kept)

    @pytest.mark.asyncio
    async def test_a_command_carries_its_terminal_with_the_output_kept(
        self, workspace: Path
    ) -> None:
        agent = an_agent(workspace, approvals=Approvals())
        try:
            events = await turn(agent, "run echo hi")
        finally:
            await agent.cleanup()
        result = next(r for r in of(events, "tool_result") if r["id"] == "c3")
        shown = result["_meta"]["reactor.ui/display"]
        assert shown["type"] == "application/vnd.datalayer.shield.terminal+json"
        assert shown["text"] == "Ran `echo hi`: exit 0"
        assert shown["data"]["command"] == "echo hi"
        assert shown["data"]["output"] == "hi\n" and shown["data"]["exit_code"] == 0
        assert shown["data"]["terminal_id"] and shown["data"]["released"] is True

    @pytest.mark.asyncio
    async def test_a_running_command_shows_its_output_so_far(
        self, workspace: Path
    ) -> None:
        """The Shield pushes a running terminal's output; each push reaches the
        page as the row's terminal display, still running, before the result."""
        agent = an_agent(workspace, approvals=Approvals())
        try:
            events = await turn(agent, "run sh -c 'echo one; sleep 1; echo two'")
        finally:
            await agent.cleanup()
        running = [
            (index, e.data["_meta"]["reactor.ui/display"])
            for index, e in enumerate(events)
            if e.type == "tool_call" and "_meta" in e.data
        ]
        assert running, "no running terminal reached the page"
        first_at, first = running[0]
        assert first["type"] == "application/vnd.datalayer.shield.terminal+json"
        assert first["data"]["output"] == "one\n"
        assert first["data"]["exit_code"] is None
        assert first["data"]["released"] is False
        assert first["text"].endswith(": running")
        assert "sleep 1" in first["data"]["command"]
        finished_at, finished = next(
            (index, e.data["_meta"]["reactor.ui/display"])
            for index, e in enumerate(events)
            if e.type == "tool_result"
            and e.data.get("id") == events[first_at].data["id"]
        )
        assert first_at < finished_at
        assert finished["id"] == first["id"]
        assert finished["data"]["output"] == "one\ntwo\n"
        assert finished["data"]["exit_code"] == 0

    def test_languages_and_lines(self) -> None:
        from agent_runtimes.adapters.harness_displays import (
            DiffDisplay,
            TerminalDisplay,
            display_meta_of,
            language_of,
        )

        assert language_of("src/a.py") == "python" and language_of("x.tsx") == "tsx"
        assert (
            language_of("Dockerfile") == "dockerfile" and language_of("notes") == "text"
        )
        assert DiffDisplay(path="a.md", old_text="x\ny\n", new_text="x\n").text() == (
            "Changed a.md (+1 −2 lines)"
        )
        assert TerminalDisplay(terminal_id="t1").text() == "Terminal t1: running"
        assert (
            display_meta_of([{"display": "text", "text": "hi"}], tool_call_id="c")
            is None
        )


class TestPermissionsAreRules:
    pytestmark = pytest.mark.asyncio

    """Do it, ask me first, leave it to me; allow_always a session rule."""

    async def test_a_flagged_command_asks_and_the_persons_yes_is_handed_back(
        self, workspace: Path
    ) -> None:
        approvals = Approvals("approve")
        agent = an_agent(workspace, approvals=approvals)
        try:
            events = await turn(agent, "push")
        finally:
            await agent.cleanup()
        [asked] = approvals.asked
        assert (
            asked["tool"] == "git push origin main"
            and "git push" in asked["args"]["sentence"]
        )
        assert "option_id='allow'" in texts(events)
        awaiting = next(c for c in of(events, "tool_call") if c["id"] == "c4")
        assert awaiting["awaiting"] == "approval"

    async def test_the_persons_no_is_handed_back(self, workspace: Path) -> None:
        agent = an_agent(workspace, approvals=Approvals("reject"))
        try:
            events = await turn(agent, "push")
        finally:
            await agent.cleanup()
        assert "option_id='reject'" in texts(events)
        assert "declined — not today" in texts(events)

    async def test_always_becomes_a_session_rule(
        self, workspace: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from agent_shield.policy import Policy, Rule, default_policy

        # The platform's default, made to ask before edits: the person's
        # "always" is a level of its own, which loosens the default alone.
        asks = Rule(name="ask before edits", decision="ask", classes=["write"])
        default = default_policy()
        tightened = default.model_copy(update={"rules": [asks, *default.rules]})
        approvals = Approvals("approve")
        agent = an_agent(workspace, approvals=approvals, policies=[tightened])

        async def always(_: Any) -> str:
            return "always, for this session"

        monkeypatch.setattr(agent, "_note_of", always)
        try:
            await turn(agent, "edit", session="t")
            # Asked twice for one edit: the agent's permission (kind `edit`),
            # then the Shield's own fs/write of the same path. Only the first
            # becomes a session rule: the Shield asks about its own actions
            # with the package's SHIELD_OPTIONS (allow, reject), which offer
            # no allow_always.
            assert [a["tool"] for a in approvals.asked] == [
                "Edit hello.txt",
                "Write hello.txt",
            ]
            state = agent.sessions[agent._acp_of["t"]]
            # The request names no path, its notification did: the rule is for
            # that file, not for every edit of the session.
            assert [(r.name, r.kinds, r.paths) for r in state.session_rules] == [
                ("always: Edit hello.txt", ["edit"], ["hello.txt"])
            ]
            assert (workspace / "hello.txt").exists()
            # The same session: the rule decides the agent's permission,
            # nobody asked; the Shield's write is asked.
            (workspace / "hello.txt").unlink()
            await turn(agent, "edit", session="t")
            assert [a["tool"] for a in approvals.asked][2:] == ["Write hello.txt"]
            assert (workspace / "hello.txt").exists()
            # Gone with the session: another session asks for the edit again.
            (workspace / "hello.txt").unlink()
            await turn(agent, "edit", session="u")
            assert [a["tool"] for a in approvals.asked][3:] == [
                "Edit hello.txt",
                "Write hello.txt",
            ]
            # And a rule of the agent's (team scope) is never loosened
            # by a session rule: it decides first.
            agent.policies[:] = [Policy(scope="team", rules=[asks]), tightened]
            (workspace / "hello.txt").unlink()
            await turn(agent, "edit", session="t")
            assert [a["tool"] for a in approvals.asked][5:] == [
                "Edit hello.txt",
                "Write hello.txt",
            ]
        finally:
            await agent.cleanup()

    async def test_a_turn_cancelled_while_asking_answers_cancelled(
        self, workspace: Path
    ) -> None:
        agent = an_agent(workspace, approvals=Approvals("hang"))
        try:
            stream = agent.stream("push", AgentContext(session_id="s"))
            seen = []
            while True:
                event = await asyncio.wait_for(stream.__anext__(), 10)
                seen.append(event)
                if (
                    event.type == "tool_call"
                    and event.data.get("awaiting") == "approval"
                ):
                    break
            await asyncio.wait_for(stream.aclose(), 10)
            events = await turn(agent, "hello", session="s")
            assert texts(events) == "done"
        finally:
            await agent.cleanup()

    async def test_the_applications_rules_decide_first(self, workspace: Path) -> None:
        app = SimpleNamespace(
            rules=[
                AgentRuleSpec(
                    action="never change my files",
                    applies_to=["write"],
                    behaviour="leave_to_me",
                ),
                AgentRuleSpec(
                    action="read freely",
                    applies_to=["read", "publish"],
                    behaviour="do_it",
                ),
                AgentRuleSpec(
                    action="only if I asked", applies_to=["send"], behaviour="if_asked"
                ),
            ]
        )
        policy = rules_policy(app)
        assert policy is not None and policy.scope == "team"
        assert [(r.name, r.decision, r.classes) for r in policy.rules] == [
            # The commands: one that only reads as reading, any other as
            # writing — each once its command is known.
            ("read freely: a command that only reads", "allow", ["execute"]),
            ("never change my files", "deny", ["write"]),
            ("read freely", "allow", ["read", "publish"]),
            ("only if I asked", "ask", ["send"]),
            ("never change my files: any other command", "deny", ["execute"]),
        ]
        assert policy.rules[0].commands and policy.rules[-1].commands
        assert rules_policy(SimpleNamespace(rules=[])) is None
        agent = an_agent(workspace, policies=policies_of(app), approvals=Approvals())
        try:
            events = await turn(agent, "edit")
        finally:
            await agent.cleanup()
        assert "edit refused" in texts(events)
        assert "never change my files" in texts(events)
        assert not (workspace / "hello.txt").exists()


class TestLentRepository:
    """The repository an agent is lent is checked out as the workspace, at its commit."""

    @staticmethod
    def a_repository(tmp_path: Path) -> Tuple[str, str]:
        import subprocess

        source = tmp_path / "source"
        source.mkdir()

        def git(*args: str) -> str:
            return subprocess.run(
                ["git", "-C", str(source), *args],
                check=True,
                capture_output=True,
                text=True,
                env={
                    **os.environ,
                    "GIT_AUTHOR_NAME": "t",
                    "GIT_AUTHOR_EMAIL": "t@t",
                    "GIT_COMMITTER_NAME": "t",
                    "GIT_COMMITTER_EMAIL": "t@t",
                },
            ).stdout.strip()

        git("init", "-q")
        git("config", "uploadpack.allowReachableSHA1InWant", "true")
        (source / "README.md").write_text("# A project\n")
        git("add", "README.md")
        git("commit", "-q", "-m", "first")
        return f"file://{source}", git("rev-parse", "HEAD")

    @staticmethod
    def lent(url: str, revision: str) -> Any:
        return SimpleNamespace(
            permissions=SimpleNamespace(
                computer=SimpleNamespace(
                    repository=SimpleNamespace(url=url, revision=revision)
                )
            )
        )

    def test_checked_out_then_left_as_it_is(self, tmp_path: Path) -> None:
        url, revision = self.a_repository(tmp_path)
        workspace = tmp_path / "workspace"
        workspace.mkdir()
        assert lend_repository(workspace, self.lent(url, revision))
        assert (workspace / "README.md").read_text() == "# A project\n"
        # Launched again on the same runtime: the checkout stays, and what
        # Datalayer wrote beside it too.
        (workspace / "AGENTS.md").write_text("lent")
        assert "already present" in str(
            lend_repository(workspace, self.lent(url, revision))
        )
        assert (workspace / "AGENTS.md").exists()

    def test_a_workspace_holding_other_files_is_never_cleared(
        self, tmp_path: Path
    ) -> None:
        url, revision = self.a_repository(tmp_path)
        workspace = tmp_path / "workspace"
        workspace.mkdir()
        (workspace / "notes.txt").write_text("mine")
        with pytest.raises(HarnessRefused, match="already holds other files"):
            lend_repository(workspace, self.lent(url, revision))
        assert (workspace / "notes.txt").read_text() == "mine"

    def test_nothing_lent_writes_nothing(self, tmp_path: Path) -> None:
        assert lend_repository(tmp_path, None) is None
        assert lend_repository(tmp_path, self_less_app()) is None
        assert not any(tmp_path.iterdir())

    def test_a_commit_that_does_not_exist_is_refused(self, tmp_path: Path) -> None:
        url, _ = self.a_repository(tmp_path)
        workspace = tmp_path / "workspace"
        workspace.mkdir()
        with pytest.raises(HarnessRefused, match="could not be checked out"):
            lend_repository(workspace, self.lent(url, "0" * 40))
        assert not any(workspace.iterdir())


def code_explainer_rules() -> Any:
    """The Code Explainer's Rules: reading done, changing a file left to a person."""
    return SimpleNamespace(
        rules=[
            AgentRuleSpec(
                action="Read the repository", applies_to=["read"], behaviour="do_it"
            ),
            AgentRuleSpec(
                action="Change a file",
                applies_to=["write", "delete"],
                behaviour="leave_to_me",
            ),
        ]
    )


class TestAShellToolSaidBeforeItsCommand:
    """OpenCode's bash: a pending ``tool_call`` with no command, then the permission that says it."""

    pytestmark = pytest.mark.asyncio

    async def test_a_command_that_only_reads_runs(self, workspace: Path) -> None:
        agent = an_agent(workspace, policies=policies_of(code_explainer_rules()))
        try:
            events = await turn(agent, "shell:ls -la")
        finally:
            await agent.cleanup()
        said = texts(events)
        assert "shell: allowed" in said and "Change a file" not in said
        [done] = of(events, "done")
        assert done["stop_reason"] == "end_turn"

    async def test_a_command_that_writes_is_refused_by_the_rule(
        self, workspace: Path
    ) -> None:
        agent = an_agent(workspace, policies=policies_of(code_explainer_rules()))
        try:
            events = await turn(agent, "shell:echo hi > README.md")
        finally:
            await agent.cleanup()
        said = texts(events)
        assert "Change a file" in said and "shell: allowed" not in said


def self_less_app() -> Any:
    """An agent with a computer and no repository."""
    return SimpleNamespace(
        permissions=SimpleNamespace(computer=SimpleNamespace(repository=None))
    )


class TestCommandsByTheRules:
    """A harness's commands are decided by the Rules on reading and writing, nobody asked."""

    @staticmethod
    def verdicts(app: Any, tmp_path: Path, *commands: str) -> List[Tuple[str, str]]:
        from agent_shield.policy import Action, command_class

        context = Context(workspace=str(tmp_path))
        policies = policies_of(app)
        out = []
        for command in commands:
            decision = decide(
                Action(
                    kind="execute",
                    title=command,
                    command=command,
                    **{"class": command_class(command)},
                ),
                context,
                policies,
            )
            out.append((decision.verdict, decision.rule or ""))
        return out

    def test_reading_is_done_and_changing_is_refused(self, tmp_path: Path) -> None:
        app = SimpleNamespace(
            rules=[
                AgentRuleSpec(
                    action="Read the repository",
                    applies_to=["read"],
                    behaviour="do_it",
                ),
                AgentRuleSpec(
                    action="Change a file",
                    applies_to=["write", "delete"],
                    behaviour="leave_to_me",
                ),
            ]
        )
        assert self.verdicts(
            app,
            tmp_path,
            "ls -la",
            "cat README.md",
            "git log --oneline -3",
            "find . -name '*.py'",
            "echo hi >> README.md",
            "rm README.md",
            "find . -delete",
            "cat /etc/passwd",
            "python -c 'print(1)'",
        ) == [
            ("allow", "Read the repository: a command that only reads"),
            ("allow", "Read the repository: a command that only reads"),
            # git may run what the repository's own configuration names.
            ("deny", "Change a file: any other command"),
            ("allow", "Read the repository: a command that only reads"),
            ("deny", "Change a file: any other command"),
            ("deny", "Change a file"),
            ("deny", "Change a file"),
            ("deny", "Change a file: any other command"),
            ("deny", "Change a file: any other command"),
        ]

    def test_a_command_not_yet_said_is_asked_not_refused(self, tmp_path: Path) -> None:
        from agent_shield.policy import Action

        # OpenCode's bash, pending: titled *bash*, its working directory, no
        # command. Refusing it refused `ls` before it was said.
        decision = decide(
            Action(
                kind="execute",
                title="bash",
                path=".",
                inside=True,
                **{"class": "execute"},
            ),
            Context(workspace=str(tmp_path)),
            policies_of(code_explainer_rules()),
        )
        assert decision.verdict == "ask"
        assert not (decision.rule or "").startswith("Change a file")

    def test_a_rule_that_lets_writes_be_done_never_widens_commands(
        self, tmp_path: Path
    ) -> None:
        app = SimpleNamespace(
            rules=[
                AgentRuleSpec(
                    action="Edit freely", applies_to=["write"], behaviour="do_it"
                ),
            ]
        )
        # No Rule on reading: a command is the platform's default, asked.
        assert [v for v, _ in self.verdicts(app, tmp_path, "ls", "make build")] == [
            "ask",
            "ask",
        ]


class TestKindsAreClasses:
    """ACP kinds → action classes, the package's table read both ways."""

    TABLE = {
        "read": ("read", "search", "fetch"),
        "write": ("edit", "move", "other"),
        "delete": ("delete",),
        "execute": ("execute",),
        None: ("think", "switch_mode"),
    }

    @pytest.mark.parametrize("kind", sorted(KIND_CLASS))
    def test_each_kind_to_its_class(self, kind: str) -> None:
        expected = next(cls for cls, kinds in self.TABLE.items() if kind in kinds)
        assert class_of(kind) == expected

    @pytest.mark.parametrize("action_class", [c for c in TABLE if c])
    def test_each_class_to_its_kinds(self, action_class: str) -> None:
        assert (
            tuple(k for k, c in KIND_CLASS.items() if c == action_class)
            == self.TABLE[action_class]
        )

    def test_the_table_is_the_whole_of_acp_and_other_fails_closed(self) -> None:
        assert set(KIND_CLASS) == {k for kinds in self.TABLE.values() for k in kinds}
        assert class_of("other") == "write"
        with pytest.raises(ValueError, match="not a tool kind ACP names"):
            class_of("teleport")

    def test_the_default_policy_decides_as_decision_5_says(
        self, tmp_path: Path
    ) -> None:
        from agent_shield.policy import Action

        context = Context(workspace=str(tmp_path))
        [policy] = policies_of(None)

        def verdict(**fields: Any) -> str:
            return decide(Action(**fields), context, [policy]).verdict

        assert (
            verdict(
                kind="read", title="r", path="a.py", inside=True, **{"class": "read"}
            )
            == "allow"
        )
        assert (
            verdict(
                kind="edit", title="e", path="a.py", inside=True, **{"class": "write"}
            )
            == "allow"
        )
        assert (
            verdict(
                kind="delete",
                title="d",
                path="a.py",
                inside=True,
                **{"class": "delete"},
            )
            == "ask"
        )
        assert (
            verdict(kind="execute", title="x", command="ls", **{"class": "execute"})
            == "ask"
        )
        assert (
            verdict(
                kind="read",
                title="r",
                path="/etc/passwd",
                inside=False,
                **{"class": "read"},
            )
            == "ask"
        )


class TestSessionsAndTheRecord:
    pytestmark = pytest.mark.asyncio

    """The session kept, loaded when advertised, a start-over said."""

    async def test_one_runtime_session_is_one_harness_session(
        self, workspace: Path
    ) -> None:
        agent = an_agent(workspace)
        try:
            await turn(agent, "hello", session="s")
            await turn(agent, "hello", session="s")
            await turn(agent, "hello", session="t")
        finally:
            await agent.cleanup()
        assert agent._acp_of == {"s": "fake_1", "t": "fake_2"}

    async def test_a_kept_session_is_loaded_and_the_replay_compared(
        self, workspace: Path
    ) -> None:
        store = Store()
        first = an_agent(workspace, state_store=store)
        try:
            await turn(first, "hello", session="s")
        finally:
            await first.cleanup()
        assert store.kept["harness_session:fake:s"]["acp_session_id"] == "fake_1"
        # A new process: the fake keeps no sessions across processes, so the
        # load is refused and the start-over is said — never pretended.
        second = an_agent(workspace, state_store=store)
        try:
            events = await turn(
                second,
                "hello",
                session="s",
                conversation_history=[{"role": "user", "content": "hi"}],
            )
        finally:
            await second.cleanup()
        assert "could not load its session fake_1" in texts(events)
        # Given the conversation so far as text, and said so: never silently.
        assert (
            "it starts a new one, given back the 1 earlier message(s) of this "
            "conversation as text." in texts(events)
        )
        # The same process: the session loads, and the fake replays no user
        # turn while the record holds one — said.
        third = an_agent(workspace, state_store=store)
        try:
            await turn(third, "hello", session="s")
            third._acp_of.clear()
            third.sessions.clear()
            events = await turn(
                third,
                "hello",
                session="s",
                conversation_history=[{"role": "user", "content": "hi"}],
            )
        finally:
            await third.cleanup()
        assert (
            "replayed 0 turn(s) of its session fake_1; the record holds 1 of its own: they differ"
            in texts(events)
        )
        assert texts(events).endswith("done")

    async def test_a_conversation_with_no_kept_session_starts_over_and_says_so(
        self, workspace: Path
    ) -> None:
        agent = an_agent(workspace)
        try:
            events = await turn(
                agent,
                "hello",
                conversation_history=[{"role": "user", "content": "earlier"}],
            )
        finally:
            await agent.cleanup()
        assert texts(events).startswith(
            "[Shield] Fake agent's session is new: it was given back the 1 earlier "
            "message(s) of this conversation as text."
        )

    async def test_the_turn_its_decisions_and_actions_reach_the_record(
        self, workspace: Path
    ) -> None:
        recorder = Recorder()
        agent = an_agent(workspace, recorder=recorder, approvals=Approvals())
        try:
            await turn(agent, "edit", session=SESSION)
            await turn(agent, "run echo hi", session=SESSION)
        finally:
            await agent.cleanup()
        assert recorder.started == [SESSION, SESSION]
        assert recorder.flushed == [SESSION, SESSION]
        kinds = recorder.kinds()
        assert kinds.count("turn") == 2 and kinds.count("output") == 2
        decisions = [(s, p) for k, s, p in recorder.entries if k == "decision"]
        assert any(
            "Edit hello.txt (hello.txt): do it" in s and p["behaviour"] == "do_it"
            for s, p in decisions
        )
        actions = [(s, p) for k, s, p in recorder.entries if k == "tool_call"]
        assert any(p.get("diff", {}).get("path") == "hello.txt" for _, p in actions)
        assert any(
            p.get("what") == "exit" and p.get("exit_code") == 0 for _, p in actions
        )
        approvals = [(s, p) for k, s, p in recorder.entries if k == "approval"]
        assert approvals and approvals[0][0] == "Run `echo hi`: approved"
        assert "ask me first" in approvals[0][1]["under"]
        turns = [(s, p) for k, s, p in recorder.entries if k == "turn"]
        assert turns[0] == ("edit", {"answered": "done"})


def connecting(*servers: str) -> SimpleNamespace:
    """An agent connecting ``servers``, with no Rules."""
    return SimpleNamespace(
        mcp_servers=[SimpleNamespace(server=server) for server in servers], rules=[]
    )


class TestMcpLentThroughTheGateway:
    """``session/new.mcpServers`` is how a harness gets tools, never a credential."""

    GATEWAY = "https://mcp.datalayer.run/mcp"

    def test_the_toolsets_an_application_connects_are_the_gateways(self) -> None:
        lent = lent_toolsets(fake_harness(), connecting("earthdata", "datalayer"))
        assert lent == [
            LentToolset("earthdata", f"{self.GATEWAY}?only=earthdata"),
            LentToolset("datalayer", self.GATEWAY),
        ]
        assert lent_toolsets(fake_harness(), None) == []
        assert lent_toolsets(fake_harness(), connecting("earthdata:0.0.1")) == [
            LentToolset("earthdata", f"{self.GATEWAY}?only=earthdata")
        ]

    def test_a_connection_that_is_not_the_gateway_is_refused(self) -> None:
        with pytest.raises(
            HarnessRefused,
            match="'github' is not a toolset of the Datalayer MCP gateway",
        ):
            lent_toolsets(fake_harness(), connecting("github"))

    def test_own_lends_nothing_and_none_refuses_a_connecting_application(self) -> None:
        own = fake_harness(
            acp=HarnessAcpSpec(command=sys.executable, args=[str(FAKE)], mcp="own")
        )
        assert lent_toolsets(own, connecting("earthdata")) == []
        none = fake_harness(
            acp=HarnessAcpSpec(command=sys.executable, args=[str(FAKE)], mcp="none")
        )
        assert lent_toolsets(none, None) == []
        with pytest.raises(HarnessRefused, match="lent no MCP .* connects earthdata"):
            lent_toolsets(none, connecting("earthdata"))
        odd = fake_harness(
            acp=HarnessAcpSpec(command=sys.executable, args=[str(FAKE)], mcp="all")
        )
        with pytest.raises(HarnessRefused, match="acp.mcp: 'all'"):
            lent_toolsets(odd, None)

    def test_the_allow_list_is_the_team_policys(self) -> None:
        policies = policies_of(connecting("earthdata"), ["earthdata"])
        assert [p.scope for p in policies] == ["team", "session"]
        assert policies[0].mcp.allow == ["earthdata"] and policies[0].rules == []
        assert policies_of(None)[0].scope == "session"

    @pytest.mark.asyncio
    async def test_lent_as_http_without_the_bearer_when_the_agent_advertises_it(
        self, workspace: Path
    ) -> None:
        app = connecting("earthdata")
        lent = lent_toolsets(fake_harness(), app)
        agent = an_agent(
            workspace,
            lent=lent,
            policies=policies_of(app, [item.name for item in lent]),
            credential="tok-caller",
            environment={"FAKE_AGENT_MCP_HTTP": "1"},
        )
        try:
            events = await turn(agent, "mcp")
            assert agent.lends_over_http
            servers = agent._lent_servers("tok-run")
            assert servers[0].type == "http"
            assert "/api/v1/mcp/lent/" in servers[0].url
            assert "tok-run" not in repr(servers)
        finally:
            await agent.cleanup()
        assert "mcp: ['earthdata:http']" in texts(events)
        rows = agent.audit.rows
        assert any(r["event"] == "mcp" and r["decision"] == "allow" for r in rows)
        assert "tok-caller" not in repr(rows)

    @pytest.mark.asyncio
    async def test_lent_over_the_stdio_shim_otherwise(self, workspace: Path) -> None:
        app = connecting("earthdata")
        lent = lent_toolsets(fake_harness(), app)
        agent = an_agent(
            workspace,
            lent=lent,
            policies=policies_of(app, ["earthdata"]),
            credential="tok-caller",
        )
        try:
            events = await turn(agent, "mcp")
            assert not agent.lends_over_http
            servers = agent._lent_servers("tok-caller")
            assert servers[0].command == sys.executable
            assert servers[0].args[:3] == [
                "-m",
                "agent_runtimes.mcp.lent_stdio",
                "--lent",
            ]
            assert (
                "tok-caller" not in " ".join(servers[0].args) and servers[0].env == []
            )
        finally:
            await agent.cleanup()
        assert "mcp: ['earthdata:stdio']" in texts(events)
        assert agent._handles == []

    @pytest.mark.asyncio
    async def test_a_server_not_on_the_allow_list_is_cut(self, workspace: Path) -> None:
        app = connecting("earthdata")
        agent = an_agent(
            workspace,
            lent=lent_toolsets(
                fake_harness(), connecting("earthdata", "odoo-accounting")
            ),
            policies=policies_of(app, ["earthdata"]),
            credential="tok-caller",
            environment={"FAKE_AGENT_MCP_HTTP": "1"},
        )
        try:
            events = await turn(agent, "mcp")
        finally:
            await agent.cleanup()
        assert "mcp: ['earthdata:http']" in texts(events)
        cut = [
            r
            for r in agent.audit.rows
            if r["event"] == "mcp" and r["decision"] == "deny"
        ]
        assert cut and cut[0]["name"] == "odoo-accounting"
        assert "not on the policy's mcp.allow list" in cut[0]["sentence"]

    @pytest.mark.asyncio
    async def test_nothing_is_lent_without_a_credential(self, workspace: Path) -> None:
        app = connecting("earthdata")
        agent = an_agent(
            workspace,
            lent=lent_toolsets(fake_harness(), app),
            policies=policies_of(app, ["earthdata"]),
        )
        try:
            events = await turn(agent, "mcp")
            assert not agent.sessions
            # The run's own token is what a session is opened with.
            events_with = await turn(agent, "mcp", metadata={"user_token": "tok-run"})
        finally:
            await agent.cleanup()
        [error] = of(events, "error")
        assert (
            "carries no credential to reach the gateway with: nothing is lent" in error
        )
        assert "mcp: ['earthdata:stdio']" in texts(events_with)

    @pytest.mark.skipif(
        not (
            os.environ.get("DATALAYER_LIVE_GATEWAY_TOKEN")
            and os.environ.get("DATALAYER_MCP_SERVER_URL")
        ),
        reason=(
            "the gateway drill runs under the run1 rc with its key in "
            "DATALAYER_LIVE_GATEWAY_TOKEN (conftest scrubs DATALAYER_API_KEY)"
        ),
    )
    @pytest.mark.asyncio
    async def test_a_lent_toolset_is_real_on_the_gateway(
        self,
    ) -> None:
        """Read-only against the gateway: the lent toolset lists its tools, and a tool outside it is refused."""
        import mcp.types as types
        from mcp.client.session import ClientSession
        from mcp.client.streamable_http import streamable_http_client
        from mcp.shared._httpx_utils import create_mcp_http_client

        token = os.environ["DATALAYER_LIVE_GATEWAY_TOKEN"]
        [lent] = lent_toolsets(fake_harness(), connecting("earthdata"))
        assert (
            lent.url
            == f"{os.environ['DATALAYER_MCP_SERVER_URL'].rstrip('/')}?only=earthdata"
        )
        # As an HTTP server: the lent URL with the lent header.
        http = create_mcp_http_client(headers={"Authorization": f"Bearer {token}"})
        async with streamable_http_client(lent.url, http_client=http) as streams:
            async with ClientSession(streams[0], streams[1]) as session:
                await session.initialize()
                names = {tool.name for tool in (await session.list_tools()).tools}
                assert names and "launch_sandbox" not in names
                outside = await session.send_request(
                    types.CallToolRequest(
                        method="tools/call",
                        params=types.CallToolRequestParams(
                            name="launch_sandbox", arguments={}
                        ),
                    ),
                    types.CallToolResult,
                )
                assert outside.is_error


def reading_skills() -> HarnessSpec:
    """The fake harness, reading skills as Claude Code does."""
    return fake_harness(
        skills=HarnessSkillsSpec(format="skill-md", dir=".claude/skills"),
        instructions_file="CLAUDE.md",
    )


def an_app(**overrides: Any) -> SimpleNamespace:
    """An agent naming a skill, with instructions and one Rule."""
    fields: dict[str, Any] = dict(
        id="coder",
        name="Coder",
        description="Writes the code the person asks for.",
        system_prompt_append="Be brief. Never touch the tests.",
        skills=["crawl"],
        rules=[
            AgentRuleSpec(
                action="delete anything", applies_to=["delete"], behaviour="leave_to_me"
            )
        ],
        mcp_servers=[],
    )
    fields.update(overrides)
    return SimpleNamespace(**fields)


class TestSkillsLentInTheHarnessFormat:
    """The catalogue's enabled skills as SKILL.md folders, the agent spec as the instructions file."""

    def test_the_skills_are_written_in_the_harness_format_read_only(
        self, tmp_path: Path
    ) -> None:
        lent = write_lent_files(tmp_path, reading_skills(), an_app(), ["earthdata"])
        [page] = lent.skills
        assert page == tmp_path / ".claude" / "skills" / "crawl" / "SKILL.md"
        assert (page.stat().st_mode & 0o777) == 0o444
        text = page.read_text()
        assert text.startswith("---\nname: crawl\ndescription: Web pages fetched")
        assert (
            "lent-to: fake" in text and "module: datalayer_skills.skills.crawl" in text
        )
        assert "## When to use it" in text and "## Instructions" in text
        # The package's own page is its instructions; nothing of a secret.
        assert "run_skill_script" in text and "fetch_page" in text
        assert lent.instructions == tmp_path / "CLAUDE.md"
        instructions = lent.instructions.read_text()
        # Marked as Datalayer's on its first line, then the agent.
        assert instructions.startswith(LENT_MARK + "\n# Coder\n\nWrites the code")
        assert "Be brief. Never touch the tests." in instructions
        assert "- delete anything (delete): leave it to the person." in instructions
        assert "earthdata" in instructions and "`.claude/skills/`" in instructions
        assert lent.protects(page) and lent.protects(tmp_path / "CLAUDE.md")
        assert not lent.protects(tmp_path / "notes.md")
        # Written again: the read-only file is replaced, not refused.
        write_lent_files(
            tmp_path, reading_skills(), an_app(system_prompt_append="Terse.")
        )
        assert "Terse." in (tmp_path / "CLAUDE.md").read_text()

    def test_a_skill_with_secrets_says_datalayer_holds_them(self) -> None:
        from agent_runtimes.specs.skills import get_skill_spec

        # crawl asks no key; github needs its token.
        github = get_skill_spec("github")
        assert github is not None
        text = skill_markdown(github, reading_skills())
        assert "It needs GITHUB_TOKEN, which Datalayer holds" in text
        assert "do not write it anywhere" in text
        crawl = get_skill_spec("crawl")
        assert crawl is not None
        assert "which Datalayer holds" not in skill_markdown(crawl, reading_skills())

    def test_an_unknown_or_disabled_skill_is_refused_at_load(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        with pytest.raises(
            HarnessRefused, match="no skill named 'nope' in the catalogue"
        ):
            skill_specs_of(an_app(skills=["nope"]), reading_skills())
        # Every skill of the catalogue is enabled, so the
        # disabled one is put there for the test.
        from agent_runtimes.specs import skills as skills_catalogue
        from agent_runtimes.types.types import SkillSpec

        monkeypatch.setitem(
            skills_catalogue.SKILLS_CATALOG,
            "off-skill",
            SkillSpec(id="off-skill", name="Off skill", enabled=False),
        )
        with pytest.raises(
            HarnessRefused, match="'off-skill' is not enabled in the catalogue"
        ):
            skill_specs_of(
                an_app(skills=["crawl", "off-skill:0.0.1"]), reading_skills()
            )
        with pytest.raises(HarnessRefused, match="Fake agent reads no skills"):
            skill_specs_of(an_app(), fake_harness())
        assert skill_specs_of(an_app(skills=[]), fake_harness()) == []

    def test_a_harness_with_no_instructions_file_gets_none(
        self, tmp_path: Path
    ) -> None:
        harness = fake_harness(
            skills=HarnessSkillsSpec(format="skill-md", dir=".agents/skills")
        )
        lent = write_lent_files(tmp_path, harness, an_app())
        assert lent.instructions is None
        assert lent.skills == [tmp_path / ".agents" / "skills" / "crawl" / "SKILL.md"]
        assert write_lent_files(tmp_path, harness, None) == write_lent_files(
            tmp_path, harness, None
        )
        assert (
            instructions_markdown(an_app(skills=[]), reading_skills()).count("### ")
            == 1
        )

    @pytest.mark.asyncio
    async def test_the_agent_reads_them_and_may_not_write_them(
        self, workspace: Path
    ) -> None:
        harness = reading_skills()
        lent = write_lent_files(workspace, harness, an_app())
        agent = an_agent(workspace, harness=harness, lent_files=lent)
        try:
            read = await turn(agent, "read CLAUDE.md")
            # The fake shows the first forty characters of what it read: the mark.
            assert LENT_MARK[:40] in str(of(read, "tool_result"))
            skill = await turn(agent, "read .claude/skills/crawl/SKILL.md")
            assert "name: crawl" in str(of(skill, "tool_result"))
            refused = await turn(agent, "write CLAUDE.md")
            own = await turn(agent, "write notes/own-skill.md")
        finally:
            await agent.cleanup()
        assert "write refused" in texts(refused)
        assert "read-only to the agent" in texts(refused)
        assert "Be brief." in (workspace / "CLAUDE.md").read_text()
        assert "written notes/own-skill.md" in texts(own)
        assert (
            workspace / "notes" / "own-skill.md"
        ).read_text() == "written by the agent\n"
        rows = [r for r in agent.audit.rows if r.get("decision") == "deny"]
        assert any("lent files are read-only" == r.get("rule") for r in rows)

    @pytest.mark.asyncio
    async def test_a_call_of_several_files_writes_none_of_them(
        self, workspace: Path
    ) -> None:
        from types import SimpleNamespace

        from agent_shield.policy import Action

        harness = reading_skills()
        lent = write_lent_files(workspace, harness, an_app())
        agent = an_agent(workspace, harness=harness, lent_files=lent)
        try:
            for kind, acts, refused in (
                ("edit", "write", True),
                ("other", "write", True),
                ("delete", "delete", True),
                ("read", "read", False),
            ):
                action = Action(
                    kind=kind,
                    title="t",
                    path="notes.md",
                    inside=True,
                    **{"class": acts},
                )
                session = SimpleNamespace(
                    paths_of=lambda key: {"notes.md": True, "CLAUDE.md": True}
                )
                if refused:
                    decision = agent.decide(session, action, key="1:a")
                    assert decision.rule == "lent files are read-only"
                else:
                    # Reading them is not refused here: the policies decide it.
                    with pytest.raises(AttributeError):
                        agent.decide(session, action, key="1:a")
        finally:
            await agent.cleanup()

    def test_harness_agent_writes_them_before_the_start(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # A harness is resolved through the `harness` point: the fake
        # one is contributed, as a package's would be.
        from reactor import PluginManifest, PluginPlatform, hookimpl

        from agent_runtimes.adapters.acp_agent import acp_harness_agent
        from agent_runtimes.agents import plugins as runtime_plugins
        from agent_runtimes.plugins.points import HARNESSES, HarnessContribution

        platform = PluginPlatform(extension_group="agent-runtimes.tests.extensions")
        monkeypatch.setattr(runtime_plugins, "PLATFORM", platform)

        class FakeHarness:
            @hookimpl
            def provide_contributions(self, contributions: Any) -> None:
                contributions.contribute(
                    HARNESSES,
                    HarnessContribution(
                        spec=reading_skills(), adapter=acp_harness_agent
                    ),
                    contribution_id="fake",
                )

        platform.register_plugin(
            PluginManifest(name="fake-harness", version="0.0.1"), FakeHarness()
        )
        agent = harness_agent("a1", "fake", app=an_app(), workspace=tmp_path)
        assert (tmp_path / "CLAUDE.md").is_file()
        assert (tmp_path / ".claude" / "skills" / "crawl" / "SKILL.md").is_file()
        assert agent.lent_files.instructions == tmp_path / "CLAUDE.md"
        with pytest.raises(HarnessRefused, match="no skill named 'nope'"):
            harness_agent("a1", "fake", app=an_app(skills=["nope"]), workspace=tmp_path)


class TestResolvingACatalogueHarness:
    def test_an_npx_adapter_is_taken_from_the_harness_home_or_the_path_never_fetched(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from agent_runtimes.specs.harnesses import get_harness

        claude = get_harness("claude-code")
        assert claude is not None
        monkeypatch.setattr(shutil, "which", lambda name: None)
        with pytest.raises(HarnessRefused, match="agent harness setup claude-code"):
            launch_command(claude, home=tmp_path)
        installed = (
            tmp_path
            / "harnesses"
            / "claude-code@0.91.0"
            / "node_modules"
            / ".bin"
            / "claude-agent-acp"
        )
        installed.parent.mkdir(parents=True)
        installed.write_text("#!/bin/sh\n")
        assert launch_command(claude, home=tmp_path) == [str(installed)]
        monkeypatch.setattr(shutil, "which", lambda name: f"/usr/local/bin/{name}")
        assert launch_command(claude, home=tmp_path / "elsewhere") == [
            "/usr/local/bin/claude-agent-acp"
        ]
        gemini = get_harness("gemini-cli")
        assert gemini is not None
        assert launch_command(gemini, home=tmp_path / "elsewhere") == [
            "/usr/local/bin/gemini",
            "--experimental-acp",
        ]

    def test_a_declared_secret_missing_is_a_sentence(
        self, monkeypatch, tmp_path: Path
    ) -> None:
        from agent_runtimes.specs.harnesses import get_harness

        # No adapter installed in this harness home: nothing adds a PATH of its own.
        monkeypatch.setenv("AGENT_RUNTIMES_HARNESS_HOME", str(tmp_path))

        claude = get_harness("claude-code")
        assert claude is not None
        with pytest.raises(
            HarnessRefused, match="needs ANTHROPIC_API_KEY in the environment"
        ):
            harness_environment(claude, {})
        assert harness_environment(
            claude, {"ANTHROPIC_API_KEY": "k", "OTHER": "x"}
        ) == {"ANTHROPIC_API_KEY": "k"}
        codex = get_harness("codex")
        assert codex is not None
        assert harness_environment(codex, {"OPENAI_API_KEY": "k"}) == {
            "NO_BROWSER": "1",
            "OPENAI_API_KEY": "k",
        }

    def test_on_datalayer_claude_code_calls_through_ai_inference(
        self, monkeypatch
    ) -> None:
        from agent_runtimes.adapters import harness_inference
        from agent_runtimes.models import offered
        from agent_runtimes.specs.harnesses import get_harness

        claude = get_harness("claude-code")
        assert claude is not None
        datalayer = {
            "AGENT_RUNTIMES_INFERENCE_PROVIDER_OVERRIDE": "datalayer",
            "DATALAYER_AI_INFERENCE_URL": "https://run1.example",
            # A key in the environment anyway is not passed on.
            "ANTHROPIC_API_KEY": "sk-ant-not-given",
        }
        monkeypatch.setattr(
            offered, "_given", {"token": "the-inference-token", "expires_at": None}
        )
        given = harness_environment(claude, datalayer)
        given.pop("PATH", None)  # the harness home, on a machine that has it
        fixed = harness_inference.claude_code_environment()
        assert given == {
            **fixed,
            "ANTHROPIC_BASE_URL": f"{RELAY}/anthropic",
            "ANTHROPIC_AUTH_TOKEN": harness_inference.relay_handle(),
        }
        assert "ANTHROPIC_API_KEY" not in given
        # No key needed there: ai-inference answers from Bedrock.
        monkeypatch.setattr(offered, "_given", {"token": None, "expires_at": None})
        monkeypatch.delenv("DATALAYER_AI_INFERENCE_API_KEY", raising=False)
        monkeypatch.delenv("DATALAYER_API_KEY", raising=False)
        no_key = {k: v for k, v in datalayer.items() if k != "ANTHROPIC_API_KEY"}
        given = harness_environment(claude, no_key)
        given.pop("PATH", None)
        assert given == {
            **fixed,
            "ANTHROPIC_BASE_URL": f"{RELAY}/anthropic",
            "ANTHROPIC_AUTH_TOKEN": harness_inference.relay_handle(),
        }

    def test_claude_code_asks_for_the_catalogues_model_whatever_its_tier(self) -> None:
        """Its fast model is a Haiku the catalogue does not offer: every tier is the catalogue's."""
        from agent_runtimes.adapters import harness_inference
        from agent_runtimes.specs.models import DEFAULT_MODEL

        fixed = harness_inference.claude_code_environment()
        bedrock = DEFAULT_MODEL.value.removeprefix("bedrock:")
        for name in (
            "ANTHROPIC_MODEL",
            "ANTHROPIC_DEFAULT_OPUS_MODEL",
            "ANTHROPIC_DEFAULT_SONNET_MODEL",
            "ANTHROPIC_DEFAULT_HAIKU_MODEL",
            "ANTHROPIC_SMALL_FAST_MODEL",
            "CLAUDE_CODE_SUBAGENT_MODEL",
        ):
            assert fixed[name] == bedrock, name
        # Nothing else of Anthropic's is reached, and no beta Bedrock would refuse is asked.
        assert fixed["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] == "1"
        assert fixed["CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS"] == "1"

    def test_a_routed_claude_code_names_its_application_on_every_call(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        from agent_runtimes.models import models, offered
        from agent_runtimes.specs.harnesses import get_harness

        monkeypatch.setattr(
            offered, "_given", {"token": "the-inference-token", "expires_at": None}
        )
        monkeypatch.setitem(
            models._AGENTSPEC_INSTANCES,
            "metered",
            {"agentspec_uid": "app-1", "deployment_uid": "dep-1"},
        )
        claude = get_harness("claude-code")
        assert claude is not None
        agent = ACPAgent(
            agent_id="metered",
            harness=claude,
            command=["/nonexistent/claude-agent-acp"],
            workspace=tmp_path,
            environment={"ANTHROPIC_BASE_URL": "https://run1.example/a"},
        )
        agent._give_routed_token()
        assert agent.agent_env["ANTHROPIC_AUTH_TOKEN"] != "the-inference-token"
        assert agent.agent_env["ANTHROPIC_CUSTOM_HEADERS"].splitlines() == [
            "X-Datalayer-Agentspec-Uid: app-1",
            "X-Datalayer-Deployment-Uid: dep-1",
        ]

    def test_on_datalayer_codex_calls_ai_inferences_responses_route(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        """Codex reads a configuration directory: its model the catalogue's, no token in it, no route to OpenAI."""
        import tomllib

        from agent_runtimes.models import models, offered
        from agent_runtimes.specs.harnesses import get_harness
        from agent_runtimes.specs.models import DEFAULT_MODEL

        codex = get_harness("codex")
        assert codex is not None
        monkeypatch.setattr(
            offered, "_given", {"token": "the-inference-token", "expires_at": None}
        )
        given = harness_environment(
            codex,
            {
                "AGENT_RUNTIMES_INFERENCE_PROVIDER_OVERRIDE": "datalayer",
                "DATALAYER_AI_INFERENCE_URL": "https://run1.example",
                "OPENAI_API_KEY": "sk-not-given",
            },
        )
        assert "OPENAI_API_KEY" not in given and "OPENAI_BASE_URL" not in given
        assert given["DATALAYER_AI_INFERENCE_BASE_URL"] == f"{RELAY}/openai/v1"
        assert given["DATALAYER_AI_INFERENCE_TOKEN"] != "the-inference-token"

        monkeypatch.setitem(
            models._AGENTSPEC_INSTANCES,
            "codex-app",
            {"agentspec_uid": "app-1", "deployment_uid": "dep-1"},
        )
        agent = ACPAgent(
            agent_id="codex-app",
            harness=codex,
            command=["/nonexistent/codex-acp"],
            workspace=tmp_path,
            environment=given,
        )
        agent._give_routed_token()
        directory = Path(agent.agent_env["CODEX_HOME"])
        assert tmp_path in directory.parents
        text = (directory / "config.toml").read_text()
        assert "the-inference-token" not in text
        config = tomllib.loads(text)
        bedrock = DEFAULT_MODEL.value.removeprefix("bedrock:")
        assert config["model"] == bedrock and config["model_provider"] == "datalayer"
        assert config["web_search"] == "disabled"
        assert config["model_context_window"] > 0
        provider = config["model_providers"]["datalayer"]
        assert provider["base_url"] == f"{RELAY}/openai/v1"
        assert provider["env_key"] == "DATALAYER_AI_INFERENCE_TOKEN"
        assert provider["wire_api"] == "responses"
        assert provider["requires_openai_auth"] is False
        assert provider["http_headers"] == {
            "X-Datalayer-Agentspec-Uid": "app-1",
            "X-Datalayer-Deployment-Uid": "dep-1",
        }

    @pytest.mark.asyncio
    async def test_a_codex_session_is_held_in_the_mode_that_asks(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        """Its default mode runs commands and edits itself: read-only makes it ask, so the Shield decides."""
        from acp.exceptions import RequestError
        from agent_shield.acp.proxy import ShieldProxy

        from agent_runtimes.specs.harnesses import get_harness

        codex = get_harness("codex")
        assert codex is not None
        modes: list[tuple[str, str]] = []

        async def set_mode(self, mode_id, session_id, **_kwargs):  # noqa: ANN001
            modes.append((mode_id, session_id))

        monkeypatch.setattr(ShieldProxy, "set_session_mode", set_mode)
        agent = ACPAgent(
            agent_id="codex-asks",
            harness=codex,
            command=["/nonexistent/codex-acp"],
            workspace=tmp_path,
            environment={"OPENAI_API_KEY": "k"},
        )
        await agent._hold_asking_mode("s-1")
        assert modes == [("read-only", "s-1")]
        await agent.set_session_mode("read-only", "s-1")
        with pytest.raises(RequestError, match="read-only"):
            await agent.set_session_mode("agent-full-access", "s-1")
        assert modes[-1] == ("read-only", "s-1") and len(modes) == 2

    @pytest.mark.asyncio
    async def test_a_session_codex_will_not_hold_in_that_mode_is_refused(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        """Fail closed: a Codex that would not ask is not started on a turn."""
        from agent_shield.acp.proxy import ShieldProxy

        from agent_runtimes.specs.harnesses import get_harness

        codex = get_harness("codex")
        assert codex is not None

        async def refused(self, mode_id, session_id, **_kwargs):  # noqa: ANN001
            raise RuntimeError("no such mode")

        monkeypatch.setattr(ShieldProxy, "set_session_mode", refused)
        agent = ACPAgent(
            agent_id="codex-refuses",
            harness=codex,
            command=["/nonexistent/codex-acp"],
            workspace=tmp_path,
            environment={"OPENAI_API_KEY": "k"},
        )
        with pytest.raises(HarnessRefused, match="Shield"):
            await agent._hold_asking_mode("s-1")

    @pytest.mark.asyncio
    async def test_another_harness_is_left_in_its_own_mode(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        from agent_shield.acp.proxy import ShieldProxy

        from agent_runtimes.specs.harnesses import get_harness

        pi = get_harness("pi")
        assert pi is not None
        modes: list[str] = []

        async def set_mode(self, mode_id, session_id, **_kwargs):  # noqa: ANN001
            modes.append(mode_id)

        monkeypatch.setattr(ShieldProxy, "set_session_mode", set_mode)
        agent = ACPAgent(
            agent_id="pi-mode",
            harness=pi,
            command=["/nonexistent/pi-acp"],
            workspace=tmp_path,
            environment={"ANTHROPIC_API_KEY": "k"},
        )
        await agent._hold_asking_mode("s-1")
        await agent.set_session_mode("anything", "s-1")
        assert modes == ["anything"]

    def test_pi_is_told_to_ask_before_every_tool_and_blocks_on_any_refusal(
        self, tmp_path: Path
    ) -> None:
        from agent_runtimes.adapters import harness_inference

        directory = harness_inference.write_config_directory(
            harness_inference.ROUTES["pi"], tmp_path, "https://run1.example/a"
        )
        extension = (directory / "extensions" / "shield.ts").read_text()
        assert 'pi.on("tool_call"' in extension
        assert harness_inference.PI_ASKING_TITLE in extension
        assert "block: true" in extension
        # No interface to ask through is a refusal, never a step.
        assert "ctx.hasUI" in extension

    @pytest.mark.parametrize(
        ("tool", "given", "kind", "path", "command"),
        [
            ("bash", {"command": "touch x"}, "execute", None, "touch x"),
            ("write", {"path": "a.txt", "content": "b"}, "edit", "a.txt", None),
            ("edit", {"path": "a.txt", "edits": []}, "edit", "a.txt", None),
            ("read", {"path": "a.txt"}, "read", "a.txt", None),
            ("grep", {"pattern": "x", "path": "."}, "search", ".", None),
            ("an_extension_tool", {}, "other", None, None),
        ],
    )
    def test_pis_asking_is_the_tool_it_asks_about(
        self, tool: str, given: dict, kind: str, path: str | None, command: str | None
    ) -> None:
        """pi-acp says every confirm is kind `other`: the Shield decides the real tool."""
        import json

        from acp.schema import ToolCallUpdate

        from agent_runtimes.adapters import harness_inference

        asked = ToolCallUpdate(
            toolCallId="pi-ui-1",
            title=harness_inference.PI_ASKING_TITLE,
            kind="other",
            status="pending",
            rawInput={
                "method": "confirm",
                "title": harness_inference.PI_ASKING_TITLE,
                "message": json.dumps({"tool": tool, "input": given}),
            },
        )
        read = harness_inference.asked_tool_call("pi", asked)
        assert read.kind == kind and read.tool_call_id == "pi-ui-1"
        assert read.raw_input.get("path") == path
        assert read.raw_input.get("command") == command
        assert tool in read.title

    def test_a_confirm_that_is_not_the_shields_is_left_as_it_came(self) -> None:
        from acp.schema import ToolCallUpdate

        from agent_runtimes.adapters import harness_inference

        other = ToolCallUpdate(
            toolCallId="pi-ui-2", title="Something else", kind="other"
        )
        assert harness_inference.asked_tool_call("pi", other) is other
        malformed = ToolCallUpdate(
            toolCallId="pi-ui-3",
            title=harness_inference.PI_ASKING_TITLE,
            kind="other",
            rawInput={"message": "not json"},
        )
        assert harness_inference.asked_tool_call("pi", malformed).kind == "other"
        assert harness_inference.asked_tool_call("codex", malformed) is malformed

    def test_off_datalayer_codex_takes_the_persons_key_and_writes_nothing(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from agent_runtimes.specs.harnesses import get_harness

        # No adapter in this harness home: nothing adds a PATH of its own.
        monkeypatch.setenv(
            "AGENT_RUNTIMES_HARNESS_HOME", str(tmp_path / "harness-home")
        )

        codex = get_harness("codex")
        assert codex is not None
        with pytest.raises(HarnessRefused, match="OPENAI_API_KEY"):
            harness_environment(codex, {})
        given = harness_environment(codex, {"OPENAI_API_KEY": "sk-own"})
        assert given == {"NO_BROWSER": "1", "OPENAI_API_KEY": "sk-own"}
        agent = ACPAgent(
            agent_id="codex-local",
            harness=codex,
            command=["/nonexistent/codex-acp"],
            workspace=tmp_path,
            environment=given,
        )
        agent._give_routed_token()
        assert list(tmp_path.iterdir()) == []

    @pytest.mark.parametrize(
        "harness_id", ["goose", "gemini-cli", "openhands", "fast-agent"]
    )
    def test_on_datalayer_a_harness_with_no_route_is_refused(
        self, harness_id: str
    ) -> None:
        """Fail closed: a harness is served there only when its calls go through ai-inference."""
        from agent_runtimes.specs.harnesses import get_harness

        harness = get_harness(harness_id)
        assert harness is not None
        with pytest.raises(HarnessRefused, match="not offered on Datalayer"):
            harness_environment(
                harness,
                {
                    "AGENT_RUNTIMES_INFERENCE_PROVIDER_OVERRIDE": "datalayer",
                    "DATALAYER_AI_INFERENCE_URL": "https://run1.example",
                    "ANTHROPIC_API_KEY": "sk-ant-not-given",
                    "GEMINI_API_KEY": "not-given",
                    "LLM_API_KEY": "not-given",
                },
            )

    def test_acp_harness_agent_refuses_before_anything_is_lent(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        from agent_runtimes.adapters import acp_agent
        from agent_runtimes.specs.harnesses import get_harness

        goose = get_harness("goose")
        assert goose is not None
        monkeypatch.setenv("AGENT_RUNTIMES_INFERENCE_PROVIDER_OVERRIDE", "datalayer")
        monkeypatch.setenv("DATALAYER_AI_INFERENCE_URL", "https://run1.example")

        def lent(*_args: object, **_kwargs: object) -> None:
            raise AssertionError("nothing is lent to a harness that is refused")

        monkeypatch.setattr(acp_agent, "lend_repository", lent)
        with pytest.raises(HarnessRefused, match="not offered on Datalayer"):
            acp_agent.acp_harness_agent("refused", goose, workspace=tmp_path)

    def test_on_datalayer_pi_calls_ai_inferences_anthropic_route(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        """pi reads no base-URL variable: a directory of its own says the provider, and holds no token."""
        import json

        from agent_runtimes.adapters import harness_inference
        from agent_runtimes.models import models, offered
        from agent_runtimes.specs.harnesses import get_harness
        from agent_runtimes.specs.models import DEFAULT_MODEL

        pi = get_harness("pi")
        assert pi is not None
        monkeypatch.setattr(
            offered, "_given", {"token": "the-inference-token", "expires_at": None}
        )
        given = harness_environment(
            pi,
            {
                "AGENT_RUNTIMES_INFERENCE_PROVIDER_OVERRIDE": "datalayer",
                "DATALAYER_AI_INFERENCE_URL": "https://run1.example",
                "ANTHROPIC_API_KEY": "sk-ant-not-given",
            },
        )
        assert "ANTHROPIC_API_KEY" not in given
        assert given["DATALAYER_AI_INFERENCE_BASE_URL"] == (f"{RELAY}/anthropic")
        assert given["DATALAYER_AI_INFERENCE_TOKEN"] != "the-inference-token"
        # Nothing of pi's own reaches outside the boundary.
        assert given["PI_OFFLINE"] == "1" and given["PI_TELEMETRY"] == "0"

        monkeypatch.setitem(
            models._AGENTSPEC_INSTANCES, "pi-app", {"agentspec_uid": "app-1"}
        )
        agent = ACPAgent(
            agent_id="pi-app",
            harness=pi,
            command=["/nonexistent/pi-acp"],
            workspace=tmp_path,
            environment=given,
        )
        agent._give_routed_token()
        directory = Path(agent.agent_env["PI_CODING_AGENT_DIR"])
        assert tmp_path in directory.parents
        models_file = (directory / "models.json").read_text()
        assert "the-inference-token" not in models_file
        provider = json.loads(models_file)["providers"]["datalayer"]
        assert provider["baseUrl"] == f"{RELAY}/anthropic"
        assert provider["api"] == "anthropic-messages"
        assert provider["apiKey"] == "$DATALAYER_AI_INFERENCE_TOKEN"
        assert provider["authHeader"] is True
        assert provider["headers"] == {"X-Datalayer-Agentspec-Uid": "app-1"}
        bedrock = DEFAULT_MODEL.value.removeprefix("bedrock:")
        assert [item["id"] for item in provider["models"]] == [bedrock]
        settings = json.loads((directory / "settings.json").read_text())
        assert settings["defaultProvider"] == harness_inference.PI_PROVIDER
        assert settings["defaultModel"] == bedrock

    def test_off_datalayer_pi_takes_the_persons_key_and_writes_nothing(
        self, tmp_path: Path
    ) -> None:
        from agent_runtimes.specs.harnesses import get_harness

        pi = get_harness("pi")
        assert pi is not None
        given = harness_environment(pi, {"ANTHROPIC_API_KEY": "sk-ant-own"})
        assert given["ANTHROPIC_API_KEY"] == "sk-ant-own"
        assert "PI_CODING_AGENT_DIR" not in given
        agent = ACPAgent(
            agent_id="pi-local",
            harness=pi,
            command=["/nonexistent/pi-acp"],
            workspace=tmp_path,
            environment=given,
        )
        agent._give_routed_token()
        assert list(tmp_path.iterdir()) == []

    def test_the_routes_declare_no_secret(self) -> None:
        """The own-key path is gone: a route carries no account's secret."""
        from agent_runtimes.adapters import harness_inference

        assert set(harness_inference.ROUTES) == {
            "claude-code",
            "codex",
            "opencode",
            "pi",
        }
        assert not hasattr(harness_inference, "ROUTED")
        assert not hasattr(harness_inference, "routed_secret")
        assert not hasattr(harness_inference, "OPENAI_ROUTE")

    def test_on_datalayer_opencode_calls_ai_inferences_chat_completions(
        self, monkeypatch
    ) -> None:
        """The user's decision of 29 October 2026: OpenCode on ai-inference's own models, never on an Anthropic key."""
        import json

        from agent_runtimes.adapters import harness_inference
        from agent_runtimes.models import offered
        from agent_runtimes.specs.harnesses import get_harness
        from agent_runtimes.specs.models import DEFAULT_MODEL

        opencode = get_harness("opencode")
        assert opencode is not None
        datalayer = {
            "AGENT_RUNTIMES_INFERENCE_PROVIDER_OVERRIDE": "datalayer",
            "DATALAYER_AI_INFERENCE_URL": "https://run1.example",
            "ANTHROPIC_API_KEY": "sk-ant-not-given",
        }
        monkeypatch.setattr(
            offered, "_given", {"token": "the-inference-token", "expires_at": None}
        )
        given = harness_environment(opencode, datalayer)
        assert not any(name.startswith("ANTHROPIC_") for name in given)
        config = json.loads(given["OPENCODE_CONFIG_CONTENT"])
        assert config["enabled_providers"] == ["datalayer"]
        assert config["model"] == f"datalayer/{DEFAULT_MODEL.value}"
        datalayer_provider = config["provider"]["datalayer"]
        assert datalayer_provider["npm"] == "@ai-sdk/openai-compatible"
        assert datalayer_provider["models"] == {
            DEFAULT_MODEL.value: {"name": DEFAULT_MODEL.value, "tool_call": True}
        }
        assert datalayer_provider["options"] == {
            "baseURL": RELAY,
            "apiKey": harness_inference.relay_handle(),
            "headers": {"Authorization": f"Bearer {harness_inference.relay_handle()}"},
        }
        # The agent and deployment a call is metered under go with it.
        route = harness_inference.ROUTES["opencode"]
        headed = json.loads(
            harness_inference.inline_config(
                route,
                "https://run1.example/api/ai-inference/v1",
                "t",
                model="bedrock:a-model",
                headers={"X-Datalayer-Agentspec-Uid": "app-1"},
            )
        )
        assert headed["model"] == "datalayer/bedrock:a-model"
        assert headed["provider"]["datalayer"]["options"]["headers"] == {
            "X-Datalayer-Agentspec-Uid": "app-1",
            "Authorization": "Bearer t",
        }
        # Every step asks, so the Shield decides it.
        assert config["permission"] == harness_inference.opencode_permission()
        # Off Datalayer, the person's own key, as the spec says, and the same
        # asking: OpenCode never acts before the Shield has answered.
        own = harness_environment(opencode, {"ANTHROPIC_API_KEY": "sk-ant-own"})
        assert own["ANTHROPIC_API_KEY"] == "sk-ant-own"
        assert json.loads(own["OPENCODE_CONFIG_CONTENT"]) == {
            "$schema": "https://opencode.ai/config.json",
            "permission": harness_inference.opencode_permission(),
            "agent": harness_inference.opencode_agents_asking(),
            "experimental": {"continue_loop_on_deny": True},
        }

    def test_opencode_asks_the_shield_for_every_step_and_allows_none(self) -> None:
        """OpenCode 1.19.0 allows every tool by default (``"*": "allow"``):
        a tool it allows never sends ``session/request_permission``, so the
        Shield's answer came after the write. Every tool asks, by wildcard and
        by name, globally and on each of its own agents."""
        import json

        from agent_runtimes.adapters import harness_inference

        permission = harness_inference.opencode_permission()
        assert permission["*"] == "ask"
        assert {"edit", "bash", "webfetch", "read", "external_directory"} <= set(
            permission
        )
        assert set(permission.values()) == {"ask"}
        agents = harness_inference.opencode_agents_asking()
        assert {"build", "plan", "general", "explore"} <= set(agents)
        assert all(agent["permission"] == permission for agent in agents.values())
        routed = json.loads(
            harness_inference.opencode_config(
                "https://run1.example/api/ai-inference/v1", "t", model="bedrock:a-model"
            )
        )
        assert routed["permission"] == permission and routed["agent"] == agents
        # A refused step does not end OpenCode's loop, routed or not.
        assert routed["experimental"] == {"continue_loop_on_deny": True}
        assert json.loads(harness_inference.opencode_asking_config())[
            "experimental"
        ] == {"continue_loop_on_deny": True}
        text = json.dumps(routed) + json.dumps(
            json.loads(harness_inference.opencode_asking_config())
        )
        assert '"allow"' not in text
        assert harness_inference.asking_config("claude-code") is None
        assert harness_inference.asking_config("opencode") == (
            "OPENCODE_CONFIG_CONTENT",
            harness_inference.opencode_asking_config(),
        )

    def test_an_adapter_installed_in_the_prefix_has_its_bin_first_on_the_path(
        self, tmp_path, monkeypatch
    ) -> None:
        """pi-acp spawns the `pi` executable from the PATH: installed beside it in the harness home."""
        from agent_runtimes.specs.harnesses import get_harness

        pi = get_harness("pi")
        assert pi is not None
        prefix_bin = (
            tmp_path
            / "harnesses"
            / f"pi@{pi.registered.version}"
            / "node_modules"
            / ".bin"
        )
        prefix_bin.mkdir(parents=True)
        for name in ("pi-acp", "pi"):
            (prefix_bin / name).write_text("#!/bin/sh\n")
            (prefix_bin / name).chmod(0o755)
        monkeypatch.setenv("AGENT_RUNTIMES_HARNESS_HOME", str(tmp_path))
        given = harness_environment(
            pi, {"ANTHROPIC_API_KEY": "sk-ant-own", "PATH": "/usr/bin:/bin"}
        )
        assert given["PATH"] == f"{prefix_bin}:/usr/bin:/bin"
        assert launch_command(pi)[0] == str(prefix_bin / "pi-acp")
        # One launched from the PATH is given no PATH of its own.
        monkeypatch.setenv("AGENT_RUNTIMES_HARNESS_HOME", str(tmp_path / "elsewhere"))
        monkeypatch.setattr("shutil.which", lambda name: f"/usr/local/bin/{name}")
        assert "PATH" not in harness_environment(
            pi, {"ANTHROPIC_API_KEY": "sk-ant-own", "PATH": "/usr/bin"}
        )

    @pytest.mark.asyncio
    async def test_a_routed_harness_with_no_token_is_refused_before_it_starts(
        self, monkeypatch, tmp_path: Path
    ) -> None:
        from agent_runtimes.models import offered
        from agent_runtimes.specs.harnesses import get_harness

        claude = get_harness("claude-code")
        assert claude is not None
        monkeypatch.setattr(offered, "_given", {"token": None, "expires_at": None})
        monkeypatch.setattr(offered, "INFERENCE_TOKEN_WAIT", 0.0)
        monkeypatch.delenv("DATALAYER_AI_INFERENCE_API_KEY", raising=False)
        monkeypatch.delenv("DATALAYER_API_KEY", raising=False)
        agent = ACPAgent(
            agent_id="routed",
            harness=claude,
            command=["/nonexistent/claude-agent-acp"],
            workspace=tmp_path,
            environment={
                "ANTHROPIC_BASE_URL": "https://run1.example/api/ai-inference/v1/anthropic"
            },
        )
        with pytest.raises(
            HarnessRefused, match="through ai-inference with this runtime's token"
        ):
            await agent.initialize()
        assert not agent.started
        # Given since, the token is the one the harness starts with.
        monkeypatch.setattr(
            offered, "_given", {"token": "given-later", "expires_at": None}
        )
        agent._give_routed_token()
        assert agent.agent_env["ANTHROPIC_AUTH_TOKEN"] == relay_handle()

    def _routed_claude(self, tmp_path: Path) -> ACPAgent:
        from agent_runtimes.specs.harnesses import get_harness

        claude = get_harness("claude-code")
        assert claude is not None
        return ACPAgent(
            agent_id="routed",
            harness=claude,
            command=["/nonexistent/claude-agent-acp"],
            workspace=tmp_path,
            environment={
                "ANTHROPIC_BASE_URL": "https://run1.example/api/ai-inference/v1/anthropic"
            },
        )

    @pytest.mark.asyncio
    async def test_a_routed_harness_waits_for_the_token_the_companion_is_giving_the_runtime(
        self, monkeypatch, tmp_path: Path
    ) -> None:
        """An always-on agent's first keep on a fresh runtime starts its
        harness as the companion is still giving the runtime its token: the
        start waits, bounded, for the token."""
        from agent_runtimes.models import offered

        given: dict = {"token": None, "expires_at": None}
        monkeypatch.setattr(offered, "_given", given)
        monkeypatch.setattr(offered, "INFERENCE_TOKEN_WAIT", 5.0)
        monkeypatch.delenv("DATALAYER_AI_INFERENCE_API_KEY", raising=False)
        monkeypatch.delenv("DATALAYER_API_KEY", raising=False)
        agent = self._routed_claude(tmp_path)

        async def the_companion_gives_it() -> None:
            await asyncio.sleep(0.3)
            given["token"] = "given-while-waiting"

        giving = asyncio.create_task(the_companion_gives_it())
        started = time.monotonic()
        # Past the token, the harness launches: this one's command does not exist.
        with pytest.raises(HarnessRefused, match="did not start"):
            await agent.initialize()
        waited = time.monotonic() - started
        assert 0.3 <= waited < 5.0
        assert agent.agent_env["ANTHROPIC_AUTH_TOKEN"] == relay_handle()
        await giving

    @pytest.mark.asyncio
    async def test_a_runtime_still_without_a_token_at_the_deadline_is_refused_saying_how_long(
        self, monkeypatch, tmp_path: Path
    ) -> None:
        from agent_runtimes.models import offered

        monkeypatch.setattr(offered, "_given", {"token": None, "expires_at": None})
        monkeypatch.setattr(offered, "INFERENCE_TOKEN_WAIT", 1.0)
        monkeypatch.delenv("DATALAYER_AI_INFERENCE_API_KEY", raising=False)
        monkeypatch.delenv("DATALAYER_API_KEY", raising=False)
        agent = self._routed_claude(tmp_path)
        started = time.monotonic()
        with pytest.raises(
            HarnessRefused,
            match=r"no ai-inference token yet.*\(waited 1s for it\)",
        ):
            await agent.initialize()
        assert time.monotonic() - started >= 1.0
        assert not agent.started

    @pytest.mark.asyncio
    async def test_an_expired_token_is_refused_at_once_not_waited_on(
        self, monkeypatch, tmp_path: Path
    ) -> None:
        from agent_runtimes.models import offered

        monkeypatch.setattr(
            offered, "_given", {"token": "ran-out", "expires_at": time.time() - 60}
        )
        monkeypatch.setattr(offered, "INFERENCE_TOKEN_WAIT", 5.0)
        agent = self._routed_claude(tmp_path)
        started = time.monotonic()
        with pytest.raises(HarnessRefused, match="expired at"):
            await agent.initialize()
        assert time.monotonic() - started < 1.0

    def test_the_workspace_is_named_or_refused(self, tmp_path: Path) -> None:
        with pytest.raises(HarnessRefused, match=WORKSPACE_VARIABLE):
            harness_workspace({})
        with pytest.raises(HarnessRefused, match="not a directory"):
            harness_workspace({WORKSPACE_VARIABLE: str(tmp_path / "nope")})
        assert (
            harness_workspace({WORKSPACE_VARIABLE: str(tmp_path)}) == tmp_path.resolve()
        )

    def test_an_unknown_harness(self, tmp_path: Path) -> None:
        with pytest.raises(HarnessRefused, match="no harness named 'nope'"):
            harness_agent("a", "nope", environment={WORKSPACE_VARIABLE: str(tmp_path)})


@pytest.mark.live
@pytest.mark.asyncio
async def test_claude_code_live(tmp_path: Path) -> None:
    """The spike's harness, live: Claude Code through its pinned adapter.

    Runs when a funded ``ANTHROPIC_API_KEY`` is set and the adapter is installed
    (``agent harness setup claude-code``, or the image's install).
    """
    if not os.environ.get("ANTHROPIC_API_KEY") or not os.environ.get(
        "DATALAYER_LIVE_HARNESS"
    ):
        pytest.skip("needs ANTHROPIC_API_KEY and DATALAYER_LIVE_HARNESS=1")
    agent = harness_agent(
        "claude",
        "claude-code",
        approvals=cast(Any, Approvals()),  # a test's double of the manager
        environment={**os.environ, WORKSPACE_VARIABLE: str(tmp_path)},
    )
    await agent.initialize()
    try:
        events = await turn(
            agent, "Create hello.txt containing the word hello, then stop."
        )
    finally:
        await agent.cleanup()
    assert of(events, "done")[0]["stop_reason"] == "end_turn"
    assert (tmp_path / "hello.txt").exists()


# -- the sidecar bridge -------------------------------------------------


def test_the_sidecar_url_is_read_from_the_environment_and_must_be_a_websocket_one():
    from agent_runtimes.adapters.acp_agent import (
        SIDECAR_VARIABLE,
        HarnessRefused,
        sidecar_url,
    )

    assert sidecar_url({}) is None
    assert (
        sidecar_url({SIDECAR_VARIABLE: "ws://127.0.0.1:8788/"}) == "ws://127.0.0.1:8788"
    )
    with pytest.raises(HarnessRefused, match="not a ws:// or wss:// URL"):
        sidecar_url({SIDECAR_VARIABLE: "http://127.0.0.1:8788"})


def test_an_agent_on_the_sidecar_connects_instead_of_launching(tmp_path):
    from agent_runtimes.adapters.acp_agent import ACPAgent
    from agent_runtimes.specs.harnesses import HARNESS_CATALOGUE

    harness = HARNESS_CATALOGUE["claude-code"]
    agent = ACPAgent(
        agent_id="shielded",
        harness=harness,
        command=[],
        connect_url="ws://127.0.0.1:1/acp/claude-code",
        workspace=tmp_path,
        policies=[],
    )
    assert (
        agent.connect_url == "ws://127.0.0.1:1/acp/claude-code" and agent.command == []
    )
    assert not agent.started


class TestPapThroughTheShield:
    """The companies an agent works with are lent
    as the gateway's ``pap`` toolset; their tools classed by agentspecs' table and
    naming the company; the run's subject and IAM's authorizer on the Shield.
    """

    GATEWAY = "https://mcp.datalayer.run/mcp"

    def test_the_companies_are_lent_as_the_gateways_pap_toolset(self) -> None:
        from agent_runtimes.agents import poppy_connections

        app = SimpleNamespace(
            mcp_servers=[SimpleNamespace(server="earthdata")],
            rules=[],
            pap=SimpleNamespace(
                connections=[
                    {
                        "id": "orders",
                        "company": "Manzanita.examples.datalayer.run",
                        "access": "write",
                    }
                ]
            ),
        )
        lent = lent_toolsets(fake_harness(), app)
        sid = poppy_connections.server_id("manzanita.examples.datalayer.run")
        assert lent == [
            LentToolset("earthdata", f"{self.GATEWAY}?only=earthdata"),
            LentToolset(
                sid,
                f"{self.GATEWAY}?only=pap&pap-company=manzanita.examples.datalayer.run",
            ),
        ]
        # A harness lent no MCP is refused an agent that connects a company.
        with pytest.raises(HarnessRefused, match="lent no MCP"):
            lent_toolsets(
                fake_harness(
                    acp=HarnessAcpSpec(
                        command="x", args=[], mcp="none", load_session=True
                    )
                ),
                SimpleNamespace(
                    mcp_servers=[SimpleNamespace(server="earthdata")],
                    rules=[],
                    pap=app.pap,
                ),
            )

    def test_a_companys_tool_is_classed_by_agentspecs_table_and_names_the_company(
        self,
    ) -> None:
        from agent_runtimes.agents import poppy_connections
        from agent_runtimes.guardrails import shield_authorizer

        app = SimpleNamespace(
            pap=SimpleNamespace(
                connections=[{"id": "o", "company": "acme.example", "access": "read"}]
            )
        )
        sid = poppy_connections.remember(app)[0]
        assert shield_authorizer.lent_tool_class(f"{sid}_pap_confirm") == (
            "buy",
            "connection:acme.example",
        )
        assert shield_authorizer.lent_tool_class(f"{sid}__pap_ask") == (
            "send",
            "connection:acme.example",
        )
        assert shield_authorizer.lent_tool_class(f"{sid}_pap_read") == (
            "read",
            "connection:acme.example",
        )
        assert shield_authorizer.lent_tool_class("read_notebook") is None
        assert shield_authorizer.companies_of(app) == ["acme.example"]

    def test_the_runs_subject_and_authorizer(self, monkeypatch) -> None:
        import base64
        import json

        from agent_runtimes.guardrails import shield_authorizer

        def token(claims: dict) -> str:
            body = (
                base64.urlsafe_b64encode(json.dumps(claims).encode())
                .decode()
                .rstrip("=")
            )
            return f"eyJhbGciOiJIUzI1NiJ9.{body}.sig"

        person = token({"user": {"uid": "u-1"}})
        principal = token(
            {
                "user": {"uid": "a-1"},
                "task_id": "deployment:d-1:01X",
                "task_grant_uid": "g-1",
            }
        )
        assert (
            shield_authorizer.deployment_of_token(person) == ""
            and shield_authorizer.deployment_of_token(principal) == "d-1"
        )
        assert shield_authorizer.runtime_subject(person).model_dump() == {
            "type": "account",
            "id": "u-1",
            "properties": {},
        }
        assert shield_authorizer.runtime_subject(principal, "d-1").model_dump() == {
            "type": "deployment",
            "id": "d-1",
            "properties": {},
        }
        assert shield_authorizer.runtime_subject("").id == "local"
        monkeypatch.delenv("DATALAYER_IAM_URL", raising=False)
        assert shield_authorizer.runtime_authorizer(person) is None
        monkeypatch.setenv("DATALAYER_IAM_URL", "https://core1.datalayer.run")
        authorizer = shield_authorizer.runtime_authorizer(person)
        assert authorizer is not None and authorizer.name == "openfga-through-iam"
        assert authorizer.url == "https://core1.datalayer.run/api/iam/v1/authz/evaluate"
        assert shield_authorizer.runtime_authorizer("") is None

    def test_the_authorizer_reads_the_held_principal_token_at_each_decision(
        self, workspace: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A harness the keeper relaunched starts under the owner's minted key
        (fifteen minutes). The authorizer asks IAM with the
        deployment's principal token the runtime holds *now*, renewed by the
        keeper, and the subject is the deployment served."""
        import time

        from agent_runtimes.agents import principal
        from agent_runtimes.models.models import remember_agentspec_instance

        monkeypatch.setenv("DATALAYER_IAM_URL", "https://core1.datalayer.run")
        remember_agentspec_instance("fake", {"deployment_uid": "d-9"})
        principal.give_principal_token("d-9", "principal-1", expires_in=3600)
        try:
            agent = an_agent(workspace, credential="owner-key-minted")
            assert agent.authorizer is not None
            assert agent.authorizer._token() == "principal-1"
            assert agent.subject is not None and (
                agent.subject.type,
                agent.subject.id,
            ) == ("deployment", "d-9")
            # The keeper renewed it: the next decision asks with the new one.
            principal.give_principal_token("d-9", "principal-2", expires_in=3600)
            assert agent.authorizer._token() == "principal-2"
            # Past the owner's key's life, nothing changes: the held token is what is read.
            now = time.time()
            monkeypatch.setattr(time, "time", lambda: now + 16 * 60)
            assert agent.authorizer._token() == "principal-2"
            # The held token expired and nothing renewed it: the run's own, as before — never a fail-open.
            monkeypatch.setattr(time, "time", lambda: now + 4000)
            assert agent.authorizer._token() == "owner-key-minted"
        finally:
            principal.forget_principal_token("d-9")
            remember_agentspec_instance("fake", None)
        # Outside a deployment, the run's credential as a value, as before.
        plain = an_agent(workspace, credential="tok-caller")
        assert (
            plain.authorizer is not None and plain.authorizer._token() == "tok-caller"
        )
        assert plain.subject is not None and plain.subject.type == "account"

    def test_the_subject_follows_the_held_principal_token(
        self, workspace: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An always-on agent loads its agent before the keeper hands the
        deployment's principal token. The subject is read when it is needed, like the credential: the
        creator's account until the deployment's token is held, the
        deployment from then on — and in the session the Shield opens."""
        from agent_runtimes.agents import principal
        from agent_runtimes.models.models import remember_agentspec_instance

        monkeypatch.setenv("DATALAYER_IAM_URL", "https://core1.datalayer.run")
        remember_agentspec_instance("fake", None)
        agent = an_agent(workspace, credential="owner-key-minted")
        assert agent.subject is not None and agent.subject.type == "account"
        assert agent.authorizer is not None
        assert agent.authorizer._token() == "owner-key-minted"
        try:
            # The keeper hands the token after the agent is built.
            remember_agentspec_instance("fake", {"deployment_uid": "d-9"})
            principal.give_principal_token("d-9", "principal-1", expires_in=3600)
            assert agent.authorizer._token() == "principal-1"
            assert (agent.subject.type, agent.subject.id) == ("deployment", "d-9")
            session = agent._open("s-1", agent._workspace_for(str(workspace)))
            assert session.subject is not None and (
                session.subject.type,
                session.subject.id,
            ) == ("deployment", "d-9")
        finally:
            principal.forget_principal_token("d-9")
            remember_agentspec_instance("fake", None)
            agent.sessions.pop("s-1", None)

    def test_a_runtime_pods_workspace_needs_the_authorizer_too(
        self, monkeypatch
    ) -> None:
        """In a managed runtime pod the operator wrote the launch's relationship:
        reading, writing and running a command there are authorized."""
        from agent_runtimes.guardrails.shield_policy import datalayer_default

        monkeypatch.setenv(
            "AGENT_RUNTIMES_WORKSPACE_ROOT", "/mnt/shared-agent/workspace/"
        )
        monkeypatch.setenv("DATALAYER_IAM_URL", "https://core1.datalayer.run")
        monkeypatch.delenv("DATALAYER_SHIELD_AUTHORIZE_WORKSPACE", raising=False)
        assert datalayer_default().authorize == [
            "read",
            "write",
            "execute",
            "send",
            "buy",
        ]
        monkeypatch.setenv("DATALAYER_SHIELD_AUTHORIZE_WORKSPACE", "off")
        assert datalayer_default().authorize == ["send", "buy"]
        monkeypatch.delenv("DATALAYER_SHIELD_AUTHORIZE_WORKSPACE")
        monkeypatch.setenv("AGENT_RUNTIMES_WORKSPACE_ROOT", "/home/me/project")
        assert datalayer_default().authorize == ["send", "buy"]
        monkeypatch.setenv(
            "AGENT_RUNTIMES_WORKSPACE_ROOT", "/mnt/shared-agent/workspace"
        )
        monkeypatch.delenv("DATALAYER_IAM_URL")
        assert datalayer_default().authorize == ["send", "buy"]

    def test_datalayers_default_needs_the_authorizer_for_send_and_buy(
        self, monkeypatch
    ) -> None:
        from agent_runtimes.guardrails.shield_policy import (
            datalayer_default,
            policies_of,
        )

        monkeypatch.delenv("AGENT_RUNTIMES_WORKSPACE_ROOT", raising=False)

        document = datalayer_default()
        assert document.scope == "session" and document.authorize == ["send", "buy"]
        assert policies_of(None, [])[-1].authorize == ["send", "buy"]
        # With no authorizer on the Shield a send is refused, never let through.
        from agent_shield.policy import Action, Context, decide

        refused = decide(
            Action(kind="other", title="pap_ask", **{"class": "send"}),
            Context(workspace="/w"),
            [document],
        )
        assert (
            refused.verdict == "deny"
            and "no authorizer is configured" in refused.sentence
        )
        # And a read is the Rules' alone.
        assert (
            decide(
                Action(
                    kind="read", title="r", path="a", inside=True, **{"class": "read"}
                ),
                Context(workspace="/w"),
                [document],
            ).verdict
            == "allow"
        )


@pytest.mark.asyncio
async def test_a_refused_turn_is_kept_as_a_turn(workspace: Path) -> None:
    """A session whose only turn was refused has its turn in the record."""
    recorder = Recorder()
    agent = an_agent(workspace, recorder=recorder)
    try:
        await turn(agent, "bad", session=SESSION)
    finally:
        await agent.cleanup()
    turns = [entry for entry in recorder.entries if entry[0] == "turn"]
    assert [asked for _, asked, _ in turns] == ["bad"], recorder.entries
    assert turns[0][2]["answered"].startswith("Stopped: ")


@pytest.mark.asyncio
async def test_a_turn_is_recorded_under_the_runtime_session_never_a_thread_uuid(
    workspace: Path,
) -> None:
    """A thread id a page or an ACP client made up (a UUID) is no session:
    ai-agents refused the record keyed by one (422, "A session's uid is a
    ULID"). In the session API's run the turn is recorded under its session,
    whatever thread id the context carries; outside one, not at all.
    """
    from agent_runtimes.agents.record import _SESSION

    thread = "8ec79837-bc60-4c4e-9a43-1f2b3c4d5e6f"
    recorder = Recorder()
    agent = an_agent(workspace, recorder=recorder)
    try:
        await turn(agent, "edit", session=thread)
        assert recorder.started == [] and recorder.flushed == []
        assert not [entry for entry in recorder.entries if entry[0] == "turn"]
        held = _SESSION.set(SESSION)
        try:
            await turn(agent, "edit", session=thread)
        finally:
            _SESSION.reset(held)
    finally:
        await agent.cleanup()
    assert recorder.started == [SESSION] and recorder.flushed == [SESSION]
    turns = [entry for entry in recorder.entries if entry[0] == "turn"]
    assert [asked for _, asked, _ in turns] == ["edit"]
