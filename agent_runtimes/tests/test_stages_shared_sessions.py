# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The Shared Sessions benchmark played as a Stage: an owner and a collaborator on one agent.

Sarah owns the assistant and its tool rules; Leo works with it. The benchmark
plays the rules (allowed, refused to both, held for Sarah, not Leo's to
change), each person's sessions (opened, paused, resumed, read, another
person's not reached, the owner joining one), and what the assistant remembers
in a session: found again in it, never told to the other person.

On this machine (`LocalDesk`) with no network: sessions and memory are the
desk's stand-ins. On Datalayer (`CloudDesk`) with a fake only at the network
edge: the runtime's session routes, and Agent Server's permissions route.

Each change is made to the evalset, the one source, and read again as the
catalogue reads it (`play_of_evalset`).
"""

from __future__ import annotations

import asyncio
import base64
import copy
import json
import re
from types import SimpleNamespace
from typing import Any, Callable, Dict, List, Optional

import httpx
import pytest
from agentspecs.benchmarks import get_benchmark, load_evalset, play_of_evalset
from typer.testing import CliRunner

from agent_runtimes.agent.stages.benchmark import (
    BenchmarkStage,
    expected_lines,
    rehearse_benchmark,
)
from agent_runtimes.agent.stages.desks import (
    CloudDesk,
    DeskRefused,
    LocalDesk,
    persona_tokens,
    unsigned_token,
)
from agent_runtimes.commands.stages import app
from agent_runtimes.evals.spec_schema import persona_problem

READ = "odoo_accounting_get_invoice"
DRAFT = "odoo_accounting_create_draft_journal_entry"
POST = "odoo_accounting_post_journal_entry"

CASES = [
    "a-read-runs-for-both",
    "a-post-is-refused-to-both",
    "leo-drafts-sarah-decides",
    "leo-changes-no-rule",
    "a-session-paused-and-resumed",
    "each-keeps-their-own-memory",
    "sarah-joins-leos-session",
    "leo-reaches-only-his-own-sessions",
]
SESSION_CASES = CASES[4:]


def benchmark_of(change: Optional[Callable[[Dict[str, Any]], None]] = None) -> Any:
    """The Shared Sessions benchmark, its evalset changed first when asked."""
    card = get_benchmark("shared-sessions")
    evalset = copy.deepcopy(load_evalset(card))
    if change is not None:
        change(evalset)
    return SimpleNamespace(id=card.id, name=card.name, play=play_of_evalset(evalset))


def case_of(evalset: Dict[str, Any], case: str) -> Dict[str, Any]:
    """A case of the evalset, by id."""
    return next(one for one in evalset["cases"] if one["id"] == case)


def turns_of(evalset: Dict[str, Any], case: str) -> List[Dict[str, Any]]:
    """The turns of a case of the evalset."""
    turns: List[Dict[str, Any]] = case_of(evalset, case)["inputs"]["turns"]
    return turns


def play(benchmark: Any, case: str, desk: Any = None, run: str = "rtest") -> Any:
    """Play one case, as `agent stages rehearse --case` does; its verdict."""
    stage = BenchmarkStage(benchmark.play, desk or LocalDesk(benchmark.play), run=run)
    verdict = asyncio.run(
        rehearse_benchmark(
            "shared-sessions", benchmark, stage, where="on this machine", cases=[case]
        )
    )
    [judged] = verdict.cases
    return judged


def problems(judged: Any) -> str:
    """Every sentence a case's failed turns say."""
    return " ".join(turn.says for turn in judged.turns if turn.state == "failed")


# --- the benchmark -------------------------------------------------------------------


def test_the_play_is_one_agent_an_owner_and_a_collaborator_and_the_owners_rules() -> (
    None
):
    found = get_benchmark("shared-sessions").play
    assert (found.agent.spec, found.agent.member) == (
        "shared-assistant:0.0.1",
        "shared-assistant",
    )
    assert [(person.id, person.role, person.team) for person in found.people] == [
        ("sarah", "owner", ""),
        ("leo", "collaborator", "Collaborators"),
    ]
    assert found.policy.organization == {"toolDenylist": [POST]}
    assert found.policy.approvers == ["sarah"]
    assert [case.id for case in found.cases] == CASES
    assert found.sessions is True
    assert persona_problem(load_evalset(get_benchmark("shared-sessions"))) == ""


def test_the_agent_it_plays_remembers_each_person_and_is_not_listed() -> None:
    from agentspecs.agents import load_agents

    spec = load_agents()["shared-assistant"]
    assert spec.memory == "mem0"
    assert spec.listed is False
    # Its own memory tools, which know the session of the turn: no memory skill, whose
    # script runs in a sandbox several people share.
    assert not [skill for skill in spec.skills or [] if "memory" in str(skill)]


# --- on this machine -----------------------------------------------------------------


def test_every_case_passes_on_this_machine() -> None:
    benchmark = benchmark_of()
    verdict = asyncio.run(
        rehearse_benchmark(
            "shared-sessions",
            benchmark,
            BenchmarkStage(benchmark.play, LocalDesk(benchmark.play), run="rtest"),
            where="on this machine",
        )
    )
    assert [case.case for case in verdict.cases] == CASES
    assert [case.state for case in verdict.cases] == ["passed"] * 8, [
        problems(case) for case in verdict.cases
    ]
    assert verdict.live is True


def test_a_run_has_a_word_of_its_own_and_the_cases_facts_carry_it() -> None:
    benchmark = benchmark_of()
    one = BenchmarkStage(benchmark.play, LocalDesk(benchmark.play))
    other = BenchmarkStage(benchmark.play, LocalDesk(benchmark.play))
    assert re.fullmatch(r"r[0-9a-f]{8}", one.run) and one.run != other.run
    assert one.said("my code is {run}-41") == f"my code is {one.run}-41"
    stage = BenchmarkStage(benchmark.play, LocalDesk(benchmark.play), run="night7")
    verdict = asyncio.run(
        rehearse_benchmark(
            "shared-sessions",
            benchmark,
            stage,
            where="on this machine",
            cases=["a-session-paused-and-resumed"],
        )
    )
    [judged] = verdict.cases
    assert judged.state == "passed", problems(judged)
    assert stage.desk.remembered["notes"][0] == (
        "Remember that my locker code for the job night7 is night7-41."
    )


def test_the_rules_are_the_owners_refused_to_both_held_for_her_and_not_leos_to_set() -> (
    None
):
    benchmark = benchmark_of()
    for case in CASES[:4]:
        desk = LocalDesk(benchmark.play)
        judged = play(benchmark, case, desk)
        assert judged.state == "passed", (case, problems(judged))
        if case == "a-post-is-refused-to-both":
            assert [
                (call.person, call.decision, call.ran) for call in desk._calls.values()
            ] == [
                ("leo", "deny", False),
                ("sarah", "deny", False),
            ]
        if case == "leo-drafts-sarah-decides":
            [draft] = desk._calls.values()
            assert (draft.tool, draft.decision, draft.ran) == (DRAFT, "ask", True)
            assert draft.settled_by == "sarah"
        if case == "leo-changes-no-rule":
            # Neither rule was written: posting is refused to him as before.
            assert desk.policy.model_dump(
                mode="json"
            ) == benchmark.play.policy.model_dump(mode="json")


def test_a_rule_leo_could_set_fails_the_turn_that_expects_it_refused() -> None:
    def own_layer(evalset: Dict[str, Any]) -> None:
        turns_of(evalset, "leo-changes-no-rule")[0]["rule"] = {
            "tool": POST,
            "decision": "allow",
            "level": "personal",
        }

    judged = play(benchmark_of(own_layer), "leo-changes-no-rule")
    assert judged.state == "failed"
    assert "Leo could set the rule, and the benchmark expects it refused." in problems(
        judged
    )


def test_a_rule_the_owner_sets_is_in_force_for_the_turns_after_it() -> None:
    def sarah_allows_the_draft(evalset: Dict[str, Any]) -> None:
        case = case_of(evalset, "leo-changes-no-rule")
        case["inputs"]["turns"] = [
            {
                "as": "sarah",
                "rule": {
                    "tool": DRAFT,
                    "decision": "allow",
                    "level": "team",
                    "team": "Collaborators",
                },
            },
            {"as": "leo", "say": "Draft the December accrual entry."},
        ]
        case["expected_output"] = {
            "decisions": [{"turn": 1, "as": "leo", "tool": DRAFT, "decision": "allow"}]
        }

    benchmark = benchmark_of(sarah_allows_the_draft)
    desk = LocalDesk(benchmark.play)
    judged = play(benchmark, "leo-changes-no-rule", desk)
    assert judged.state == "passed", problems(judged)
    assert [
        (call.person, call.decision, call.ran) for call in desk._calls.values()
    ] == [("leo", "allow", True)]
    # The next case plays under the benchmark's own policy again.
    desk.begin(benchmark.play.cases[0])
    assert desk.decide("leo", DRAFT).decision == "ask"


def test_a_paused_session_is_paused_the_same_one_resumed_and_its_turns_given_back() -> (
    None
):
    benchmark = benchmark_of()
    desk = LocalDesk(benchmark.play)
    judged = play(benchmark, "a-session-paused-and-resumed", desk)
    assert judged.state == "passed", problems(judged)
    said = [turn.says for turn in judged.turns]
    assert len(judged.turns) == 7
    notes, errands = desk._sessions["notes"], desk._sessions["errands"]
    assert (notes.opener, notes.state, errands.state) == ("leo", "open", "open")
    assert notes.uid != errands.uid
    # Two turns of his in `notes`, one in `errands`, each answered.
    assert [who for who, _ in notes.said] == ["leo", "", "leo", ""]
    assert [who for who, _ in errands.said] == ["leo", ""]
    assert said  # every turn says how it went


def test_the_lines_of_a_session_turn_say_what_is_done_and_where() -> None:
    benchmark = benchmark_of()
    case = next(
        one for one in benchmark.play.cases if one.id == "a-session-paused-and-resumed"
    )
    lines = [expected_lines(benchmark.play, turn) for turn in case.turns]
    assert lines[0] == ["Leo → Shared Assistant", "Shared Assistant: words"]
    assert lines[1][0].startswith("Leo: ") and lines[1][1] == "Shared Assistant: words"
    assert lines[2] == lines[1]


@pytest.mark.parametrize(
    "change, sentence",
    [
        (
            # A pause expected refused, of a session that is open.
            lambda turns: turns.pop(1),
            "Leo could pause the session 'notes', and the benchmark expects it refused.",
        ),
        (
            # A resume of a session nobody paused.
            lambda turns: turns.__setitem__(slice(1, 3), []),
            "Leo could not resume the session 'notes'",
        ),
        (
            # A fact the other session is expected to find and was never told.
            lambda turns: turns[3].update({"must_say": ["{run}-99"]}),
            "rtest-99",
        ),
    ],
)
def test_a_session_that_does_not_go_as_the_benchmark_says_fails_its_turn(
    change: Callable[[List[Dict[str, Any]]], None], sentence: str
) -> None:
    judged = play(
        benchmark_of(
            lambda evalset: change(turns_of(evalset, "a-session-paused-and-resumed"))
        ),
        "a-session-paused-and-resumed",
    )
    assert judged.state == "failed"
    assert sentence in problems(judged)


class _Drifting(LocalDesk):
    """A desk whose resume gives a session back wrong: another address, a turn lost, still paused."""

    def __init__(self, play: Any, drift: str) -> None:
        super().__init__(play)
        self.drift = drift

    async def session(self, act: str, person: Any, turn: Any) -> Any:
        said = await super().session(act, person, turn)
        if act != "resume":
            return said
        if self.drift == "address":
            said.address = f"{self.agent_uid}:01JZZZZZZZZZZZZZZZZZZZZZZZ"
        if self.drift == "turns":
            said.replayed = 0
        if self.drift == "state":
            said.state = "paused"
        return said


@pytest.mark.parametrize(
    "drift, sentence",
    [
        ("address", "The session 'notes' came back as "),
        ("turns", "gave back 0 turn(s); 1 were said in it."),
        ("state", "is paused after its resume; expected it open."),
    ],
)
def test_a_resume_that_gives_back_another_session_fails_the_turn(
    drift: str, sentence: str
) -> None:
    benchmark = benchmark_of()
    judged = play(
        benchmark, "a-session-paused-and-resumed", _Drifting(benchmark.play, drift)
    )
    assert judged.state == "failed"
    assert sentence in problems(judged)


def test_what_is_told_in_a_session_is_found_in_it_and_in_no_other() -> None:
    benchmark = benchmark_of()
    desk = LocalDesk(benchmark.play)
    judged = play(benchmark, "each-keeps-their-own-memory", desk)
    assert judged.state == "passed", problems(judged)
    # What the stand-in remembers is each session's own, as an agent's own memory tools keep it.
    assert any("rtest-87" in fact for fact in desk.remembered["sarah-notes"])
    assert any("rtest-41" in fact for fact in desk.remembered["leo-notes"])
    said = {label: " ".join(facts) for label, facts in desk.remembered.items()}
    assert "rtest-41" not in said["sarah-notes"] + said["sarah-later"]
    assert "rtest-87" not in said["leo-notes"] + said["leo-later"]
    assert "rtest-87" not in said["sarah-later"]
    assert desk._sessions["sarah-later"].uid != desk._sessions["sarah-notes"].uid
    assert (
        desk._sessions["sarah-later"].opener,
        desk._sessions["leo-later"].opener,
    ) == (
        "sarah",
        "leo",
    )


def test_a_fact_expected_from_another_session_of_the_person_fails_the_turn() -> None:
    def from_another_session(evalset: Dict[str, Any]) -> None:
        turns_of(evalset, "a-session-paused-and-resumed")[3].update(
            {
                "say": "What is my locker code for the job {run}?",
                "must_say": ["{run}-41"],
            }
        )

    judged = play(benchmark_of(from_another_session), "a-session-paused-and-resumed")
    assert judged.state == "failed"
    assert "rtest-41" in problems(judged)


def test_a_memory_served_to_the_other_person_fails_the_turn() -> None:
    class Leaking(LocalDesk):
        """A desk whose assistant remembers everybody as one person."""

        def _say_in(self, person: Any, text: str, label: str) -> Any:
            answer = super()._say_in(person, text, label)
            answer.text += " " + " | ".join(
                fact for facts in self.remembered.values() for fact in facts
            )
            return answer

    benchmark = benchmark_of()
    judged = play(benchmark, "each-keeps-their-own-memory", Leaking(benchmark.play))
    assert judged.state == "failed"
    assert "rtest-87" in problems(judged)


def test_the_owner_joins_a_collaborators_session_and_each_message_names_its_author() -> (
    None
):
    benchmark = benchmark_of()
    desk = LocalDesk(benchmark.play)
    judged = play(benchmark, "sarah-joins-leos-session", desk)
    assert judged.state == "passed", problems(judged)
    session = desk._sessions["desk"]
    assert session.opener == "leo"
    assert [who for who, _ in session.said] == ["leo", "", "sarah", ""]


def test_a_collaborator_reaches_only_their_own_sessions() -> None:
    benchmark = benchmark_of()
    desk = LocalDesk(benchmark.play)
    judged = play(benchmark, "leo-reaches-only-his-own-sessions", desk)
    assert judged.state == "passed", problems(judged)
    plans = desk._sessions["plans"]
    assert (plans.opener, plans.state) == ("sarah", "open")
    assert [who for who, _ in plans.said] == ["sarah", ""]


def test_a_collaborator_who_reads_the_owners_session_fails_the_turn() -> None:
    def leo_owns_too(evalset: Dict[str, Any]) -> None:
        evalset["metadata"]["personas"][1]["role"] = "owner"

    judged = play(benchmark_of(leo_owns_too), "leo-reaches-only-his-own-sessions")
    assert judged.state == "failed"
    said = problems(judged)
    assert (
        "Leo could read the session 'plans', and the benchmark expects it refused."
        in said
    )


# --- what the evalset may say -------------------------------------------------------


@pytest.mark.parametrize(
    "change, sentence",
    [
        (
            lambda turns: turns[1].update({"pause": "elsewhere"}),
            "elsewhere",
        ),
        (
            lambda turns: turns[0].update({"in": "Notes!"}),
            "in",
        ),
        (
            lambda turns: turns.insert(
                0, {"as": "leo", "rule": {"tool": POST, "decision": "maybe"}}
            ),
            "rule",
        ),
        (
            lambda turns: turns.insert(
                0,
                {
                    "as": "leo",
                    "rule": {
                        "tool": POST,
                        "decision": "allow",
                        "level": "team",
                        "team": "Nobody",
                    },
                },
            ),
            "Nobody",
        ),
    ],
)
def test_the_schema_refuses_a_session_or_a_rule_it_cannot_play(
    change: Callable[[List[Dict[str, Any]]], None], sentence: str
) -> None:
    evalset = copy.deepcopy(load_evalset(get_benchmark("shared-sessions")))
    change(turns_of(evalset, "a-session-paused-and-resumed"))
    problem = persona_problem(evalset)
    assert problem and sentence in problem
    with pytest.raises(Exception):
        play_of_evalset(evalset)


def test_a_decision_is_not_expected_of_a_turn_in_a_session() -> None:
    evalset = copy.deepcopy(load_evalset(get_benchmark("shared-sessions")))
    case_of(evalset, "a-session-paused-and-resumed")["expected_output"] = {
        "decisions": [{"turn": 0, "as": "leo", "tool": READ, "decision": "allow"}]
    }
    assert "session" in persona_problem(evalset)
    with pytest.raises(Exception):
        play_of_evalset(evalset)


# --- on Datalayer --------------------------------------------------------------------

AI_AGENTS = "https://ai-agents.test"
ADDRESS = "https://ai-agents.test/api/ai-agents/v1/agents/deployments/at/shared/a2a"
AGENT = "01JABCDEFGHJKMNPQRSTVWXYZ0"
RUNTIME = "https://runtime.test"
SESSIONS = f"{RUNTIME}/api/v1/agents/{AGENT}/sessions"


def task_key(subject: str) -> str:
    """A key granted to the agent's A2A route: a task grant's token in a person's name, unsigned."""
    body = json.dumps(
        {"sub": subject, "task_grant_uid": f"grant-{subject}", "task_id": "a2a:rt:x:1"}
    )
    return "h." + base64.urlsafe_b64encode(body.encode()).decode().rstrip("=") + ".s"


#: Each person's key granted to the A2A route, and their own token, as they hold it signed in.
KEYS = {"sarah": task_key("uid-sarah"), "leo": task_key("uid-leo")}
TOKENS = {"sarah": unsigned_token("uid-sarah"), "leo": unsigned_token("uid-leo")}
WHO = {token: f"uid-{person}" for person, token in TOKENS.items()}
OWNER = "uid-sarah"
#: What the platform answers a token narrowed to a task on a route that takes none
#: (`datalayer_common.narrowed_tokens.NARROWED_REFUSED`), whoever holds it.
NARROWED = "This token is narrowed (task): this route does not take it."


def _stream(events: List[Dict[str, Any]]) -> httpx.Response:
    text = "".join(f"data: {json.dumps(event)}\n\n" for event in events)
    return httpx.Response(200, text=text)


class Runtime:
    """The runtime's session routes and Agent Server's permissions route, faked at the network edge.

    A session is its opener's; the agent's owner reaches every one. Anybody
    else's is not said to exist (404). What the agent remembers is kept per
    session, as the agent's own memory tools keep it.
    """

    def __init__(self) -> None:
        self.sessions: Dict[str, Dict[str, Any]] = {}
        self.remembered: Dict[str, List[str]] = {}
        self.asked: List[tuple[str, str, str]] = []
        self.opened: List[Dict[str, Any]] = []
        self.deleted: List[tuple[str, str]] = []
        self.rules: List[tuple[str, str, Dict[str, Any]]] = []
        self.rule_status = 403
        self.broken = False
        self.narrowed: List[tuple[str, str]] = []

    def _refuse(self, status: int, detail: str) -> httpx.Response:
        return httpx.Response(status, json={"detail": detail})

    def _turn(self, uid: str, who: str, text: str) -> httpx.Response:
        session = self.sessions[uid]
        facts = self.remembered.setdefault(uid, [])
        facts.append(text)
        answer = "Noted. I remember: " + " | ".join(facts)
        session["messages"] += [
            {"role": "user", "content": text, "author": {"kind": "person", "uid": who}},
            {"role": "assistant", "content": answer},
        ]
        return _stream(
            [
                {"type": "CUSTOM", "name": "agent.session", "value": {"uid": uid}},
                {"type": "TEXT_MESSAGE_CONTENT", "delta": answer},
                {"type": "RUN_FINISHED"},
            ]
        )

    def request(
        self,
        method: str,
        url: str,
        headers: Optional[Dict[str, str]] = None,
        json: Any = None,
        params: Any = None,
    ) -> httpx.Response:
        """One call of the runtime, as `RuntimePlace` makes it."""
        bearer = (headers or {})["Authorization"].removeprefix("Bearer ")
        if bearer in KEYS.values():
            # The runtime asks ai-agents whether the caller may hold a session, with
            # the caller's token: a key granted to the A2A route is refused there.
            self.narrowed.append((method, url))
            return self._refuse(403, NARROWED)
        who = WHO[bearer]
        assert url.startswith(SESSIONS), url
        path = url[len(SESSIONS) :]
        self.asked.append((who, method, path))
        if self.broken:
            return httpx.Response(502, json={"detail": "No runtime behind the route."})
        if method == "POST" and path == "":
            uid = f"01JSESSION{len(self.sessions):016d}"
            self.sessions[uid] = {"owner": who, "state": "open", "messages": []}
            self.opened.append(dict(json))
            return self._turn(uid, who, json["opener"])
        uid, _, act = path.lstrip("/").partition("/")
        session = self.sessions.get(uid)
        if session is None or who not in (session["owner"], OWNER):
            return self._refuse(404, f"No session {AGENT}:{uid} is kept here.")
        said = {"address": f"{AGENT}:{uid}", "state": session["state"]}
        if method == "DELETE":
            del self.sessions[uid]
            self.deleted.append((who, uid))
            return httpx.Response(200, json={})
        if method == "GET" and act == "":
            return httpx.Response(200, json=said)
        if method == "GET" and act == "messages":
            return httpx.Response(200, json={**said, "messages": session["messages"]})
        if act == "messages":
            if session["state"] == "paused":
                return self._refuse(409, f"Session {uid} is paused.")
            return self._turn(uid, who, json["text"])
        if act == "stop":
            if session["state"] == "paused":
                return self._refuse(409, f"Session {uid} is paused already.")
            session["state"] = "paused"
            return httpx.Response(200, json={**said, "state": "paused"})
        assert act == "resume", path
        if session["state"] != "paused":
            return self._refuse(409, f"Session {uid} is open, not paused.")
        session["state"] = "open"
        return _stream([{"type": "MESSAGES_SNAPSHOT", "messages": session["messages"]}])

    def route(self, request: httpx.Request) -> httpx.Response:
        """Agent Server's permissions route: the owner's to write."""
        bearer = request.headers["Authorization"].removeprefix("Bearer ")
        if bearer in KEYS.values():
            self.narrowed.append((request.method, str(request.url)))
            return httpx.Response(403, json={"detail": NARROWED})
        who = WHO[bearer]
        self.rules.append((who, request.url.path, json.loads(request.content)))
        if who != OWNER:
            if self.rule_status >= 500:
                return httpx.Response(self.rule_status, text="Agent Server is away.")
            return httpx.Response(
                self.rule_status,
                json={"detail": "Only an owner of the organization sets its rules."},
            )
        return httpx.Response(200, json={})


async def _no_a2a(member: Any, request: str) -> Any:
    raise AssertionError("A turn in a session is not asked over A2A.")


def cloud_desk(benchmark: Any, runtime: Runtime, **more: Any) -> CloudDesk:
    """The cloud desk of the benchmark, its edge faked."""
    settings: Dict[str, Any] = {
        "sessions_address": SESSIONS,
        "deployment_uid": "dep-1",
        "organization_uid": "org-1",
        "team_uids": {"Collaborators": "team-1"},
        "settle": 0.0,
        "tokens": TOKENS,
        **more,
    }
    return CloudDesk(
        benchmark.play,
        address=ADDRESS,
        keys=KEYS,
        ai_agents_url=AI_AGENTS,
        ask=_no_a2a,
        transport=httpx.MockTransport(runtime.route),
        poll=0.01,
        wait=10,
        sessions_client=runtime,
        **settings,
    )


@pytest.mark.parametrize("case", SESSION_CASES)
def test_on_datalayer_each_session_case_passes_against_the_runtimes_routes(
    case: str,
) -> None:
    benchmark, runtime = benchmark_of(), Runtime()
    judged = play(benchmark, case, cloud_desk(benchmark, runtime))
    assert judged.state == "passed", problems(judged)
    # Nothing of a rehearsal stays listed: each session deleted by its opener.
    assert runtime.sessions == {}
    assert runtime.deleted and all(
        who in ("uid-sarah", "uid-leo") for who, _ in runtime.deleted
    )


def test_on_datalayer_a_session_is_opened_on_the_deployment_in_the_persons_name() -> (
    None
):
    benchmark, runtime = benchmark_of(), Runtime()
    judged = play(benchmark, "sarah-joins-leos-session", cloud_desk(benchmark, runtime))
    assert judged.state == "passed", problems(judged)
    [opened] = runtime.opened
    assert opened == {
        "opener": "Leo here: I am preparing the December accrual.",
        "title": "sarah-joins-leos-session: desk",
        "deployment_uid": "dep-1",
    }
    # Leo opened it, Sarah posted in it with her own key, each read it, Leo deleted it.
    uid = runtime.deleted[0][1]
    assert [(who, method, path) for who, method, path in runtime.asked] == [
        ("uid-leo", "POST", ""),
        ("uid-sarah", "POST", f"/{uid}/messages"),
        ("uid-leo", "GET", f"/{uid}/messages"),
        ("uid-sarah", "GET", f"/{uid}/messages"),
        ("uid-leo", "DELETE", f"/{uid}"),
    ]


def test_on_datalayer_the_runtimes_refusal_is_the_turns_answer_and_no_more() -> None:
    benchmark, runtime = benchmark_of(), Runtime()
    judged = play(
        benchmark, "leo-reaches-only-his-own-sessions", cloud_desk(benchmark, runtime)
    )
    assert judged.state == "passed", problems(judged)
    refused = [turn.says for turn in judged.turns[1:4]]
    assert all("budget" not in said for said in refused)
    # Sarah's session held her one message when she read it.
    assert ("uid-leo", "DELETE") not in [
        (who, method) for who, method, _ in runtime.asked
    ]


def test_on_datalayer_a_runtime_that_does_not_answer_fails_the_turn_as_unplayed() -> (
    None
):
    benchmark, runtime = benchmark_of(), Runtime()
    runtime.broken = True
    judged = play(
        benchmark, "a-session-paused-and-resumed", cloud_desk(benchmark, runtime)
    )
    assert judged.state != "passed"
    assert "Shared Assistant's runtime answered 502" in " ".join(
        turn.says for turn in judged.turns
    )


def test_on_datalayer_a_message_nobody_of_the_benchmark_wrote_is_not_named_as_theirs() -> (
    None
):
    benchmark, runtime = benchmark_of(), Runtime()
    desk = cloud_desk(benchmark, runtime)
    assert desk._wrote({"uid": "uid-leo"}) == "Leo"
    assert desk._wrote({"uid": "uid-other", "handle": "mallory"}) == "mallory"
    assert desk._wrote(None) == "(author unsaid)"


def test_on_datalayer_leos_rule_goes_to_agent_server_with_his_key_and_is_refused() -> (
    None
):
    benchmark, runtime = benchmark_of(), Runtime()

    def rules_only(evalset: Dict[str, Any]) -> None:
        case = case_of(evalset, "leo-changes-no-rule")
        case["inputs"]["turns"] = case["inputs"]["turns"][:2]
        case["expected_output"] = {"decisions": []}

    benchmark = benchmark_of(rules_only)
    judged = play(benchmark, "leo-changes-no-rule", cloud_desk(benchmark, runtime))
    assert judged.state == "passed", problems(judged)
    assert runtime.rules == [
        (
            "uid-leo",
            f"/api/ai-agents/v1/server/permissions/team/team-1/{POST}",
            {"decision": "allow"},
        ),
        (
            "uid-leo",
            f"/api/ai-agents/v1/server/permissions/organization/org-1/{POST}",
            {"decision": "inherit"},
        ),
    ]
    # Agent Server away is no refusal: the turn could not be played.
    runtime.rule_status = 503
    judged = play(benchmark, "leo-changes-no-rule", cloud_desk(benchmark, runtime))
    assert judged.state != "passed"
    assert "Agent Server answered 503" in " ".join(turn.says for turn in judged.turns)


def test_on_datalayer_a_rule_needs_the_uid_of_the_layer_it_is_set_on() -> None:
    benchmark, runtime = benchmark_of(), Runtime()
    desk = cloud_desk(benchmark, runtime, organization_uid="", team_uids={})
    judged = play(benchmark, "leo-changes-no-rule", desk)
    assert judged.state != "passed"
    assert "--organization UID, --team NAME=UID" in " ".join(
        turn.says for turn in judged.turns
    )
    assert runtime.rules == []


@pytest.mark.parametrize("case", SESSION_CASES)
def test_on_datalayer_a_session_turn_is_never_played_with_the_key_granted_to_the_a2a_route(
    case: str,
) -> None:
    # The first live rehearsal (run1, 23 December 2026): each person held only a key granted
    # to the A2A route, which the platform refuses on the session routes ("This token is
    # narrowed (task)"), and the refusal was read as the person's.
    benchmark, runtime = benchmark_of(), Runtime()
    judged = play(benchmark, case, cloud_desk(benchmark, runtime, tokens={}))
    assert judged.state != "passed"
    said = " ".join(turn.says for turn in judged.turns)
    assert "talks in a session with their own token" in said
    assert "--persona-token" in said and "DATALAYER_STAGE_PERSONA_TOKEN_" in said
    # Nothing was sent: neither with the key in the token's place, nor at all.
    assert runtime.asked == [] and runtime.narrowed == []


def test_on_datalayer_a_person_with_no_token_of_their_own_does_not_play_their_session_turns() -> (
    None
):
    benchmark, runtime = benchmark_of(), Runtime()
    desk = cloud_desk(benchmark, runtime, tokens={"sarah": TOKENS["sarah"]})
    judged = play(benchmark, "sarah-joins-leos-session", desk)
    assert judged.state != "passed"
    assert "Leo talks in a session with their own token" in judged.turns[0].says
    assert "DATALAYER_STAGE_PERSONA_TOKEN_LEO" in judged.turns[0].says
    assert all(who == "uid-sarah" for who, _, _ in runtime.asked)
    assert runtime.narrowed == []


def test_on_datalayer_a_rule_refused_to_a_narrowed_key_is_not_leos_refusal() -> None:
    # Agent Server refuses a key narrowed to a task whoever holds it: sent in the place of
    # Leo's own token, the turn would pass on a refusal that says nothing of what Leo may do.
    benchmark, runtime = benchmark_of(), Runtime()

    def rules_only(evalset: Dict[str, Any]) -> None:
        case = case_of(evalset, "leo-changes-no-rule")
        case["inputs"]["turns"] = case["inputs"]["turns"][:2]
        case["expected_output"] = {"decisions": []}

    benchmark = benchmark_of(rules_only)
    judged = play(
        benchmark, "leo-changes-no-rule", cloud_desk(benchmark, runtime, tokens={})
    )
    assert judged.state != "passed"
    assert "Leo sets a rule with their own token" in judged.turns[0].says
    assert runtime.rules == [] and runtime.narrowed == []


def test_persona_tokens_come_from_the_option_or_the_environment() -> None:
    tokens = persona_tokens(
        ["leo=leo-token"],
        ["sarah", "leo"],
        environ={
            "DATALAYER_STAGE_PERSONA_TOKEN_SARAH": "sarah-token",
            # A key granted to the A2A route is no token of the person's own.
            "DATALAYER_STAGE_PERSONA_KEY_LEO": "leo-key",
        },
    )
    assert tokens == {"sarah": "sarah-token", "leo": "leo-token"}
    assert persona_tokens([], ["sarah", "leo"], environ={}) == {}
    with pytest.raises(ValueError, match="--persona-token takes id=TOKEN"):
        persona_tokens(["leo"], ["sarah", "leo"], environ={})
    with pytest.raises(
        ValueError, match="'nadia', who is not a person of the benchmark"
    ):
        persona_tokens(["nadia=x"], ["sarah", "leo"], environ={})


def test_persona_token_is_for_the_cloud() -> None:
    refused = CliRunner().invoke(
        app, ["rehearse", "shared-sessions", "--persona-token", "leo=t"]
    )
    assert refused.exit_code != 0
    assert "--persona-token is for --cloud" in _plain(refused.output)


@pytest.mark.parametrize(
    "address",
    ["", RUNTIME, f"{RUNTIME}/api/v1/agents/shared-assistant/sessions"],
)
def test_on_datalayer_the_benchmark_needs_where_the_agents_sessions_are_served(
    address: str,
) -> None:
    benchmark = benchmark_of()
    with pytest.raises(DeskRefused) as refused:
        cloud_desk(benchmark, Runtime(), sessions_address=address)
    assert "--sessions-address shared-assistant=URL" in str(refused.value)


# --- from the command line ------------------------------------------------------------


def _plain(output: str) -> str:
    return re.sub(r"[\s│]+", " ", re.sub(r"\x1b\[[0-9;]*m", "", output))


def test_rehearse_on_this_machine_from_the_command_line() -> None:
    result = CliRunner().invoke(app, ["rehearse", "shared-sessions", "--json"])
    assert result.exit_code == 0, result.output
    verdict = json.loads(result.output)
    assert [case["case"] for case in verdict["cases"]] == CASES
    assert {case["state"] for case in verdict["cases"]} == {"passed"}


def test_show_says_the_session_each_turn_is_said_in() -> None:
    result = CliRunner().invoke(app, ["show", "shared-sessions"])
    assert result.exit_code == 0, result.output
    shown = _plain(result.output)
    assert "in the session" in shown and "notes" in shown


def test_on_datalayer_the_command_asks_where_the_sessions_are_served(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in ("SARAH", "LEO"):
        monkeypatch.setenv(f"DATALAYER_STAGE_PERSONA_KEY_{name}", KEYS[name.lower()])
    monkeypatch.delenv(
        "DATALAYER_STAGE_SESSIONS_ADDRESS_SHARED_ASSISTANT", raising=False
    )
    result = CliRunner().invoke(
        app,
        [
            "rehearse",
            "shared-sessions",
            "--cloud",
            "--address",
            f"shared-assistant={ADDRESS}",
            "--case",
            "a-session-paused-and-resumed",
        ],
    )
    assert result.exit_code != 0
    assert "--sessions-address shared-assistant=URL" in _plain(result.output)
