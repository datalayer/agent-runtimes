# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A benchmark played as a Stage: the accounting benchmark end to end, case by case.

On this machine (`LocalDesk`), with no network: each person is named by a
token in their name, every call of the Accounting Agent is decided by
agent-shield's tool rules (``agent_shield.policy.tool_verdict``) over the
policy in force for the case, a held call is a pause settled by a later
turn. Every expected decision is checked, the refusals too: Leo approving
his own held draft settles nothing, a hold nobody settles fails its turn.

On Datalayer (`CloudDesk`), with a fake only at the network edge: the
agent's A2A answer, and ai-agents' approvals route.

Each change is made to the evalset, the one source, and read again as the
catalogue reads it (`play_of_evalset`).
"""

from __future__ import annotations

import asyncio
import copy
import json
import re
import threading
from datetime import datetime, timezone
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
    RESUME_LINE,
    BriefSimulator,
    CloudDesk,
    DeskRefused,
    LocalDesk,
    ModelSimulator,
    subject_of,
    unsigned_token,
)
from agent_runtimes.commands.stages import app

READ = "odoo_accounting_get_invoice"
FIND = "odoo_accounting_find_document"
DRAFT = "odoo_accounting_create_draft_journal_entry"
POST = "odoo_accounting_post_journal_entry"

CASES = [
    "leo-reads-an-invoice",
    "leo-drafts-before-the-grant",
    "leo-drafts-after-the-grant",
    "posting-stays-off-for-leo",
    "sarah-posts",
]


def benchmark_of(change: Optional[Callable[[Dict[str, Any]], None]] = None) -> Any:
    """The accounting benchmark, its evalset changed first when asked.

    Parameters
    ----------
    change : callable, optional
        What to change of the evalset.

    Returns
    -------
    SimpleNamespace
        The benchmark: its id, its name and its play.
    """
    card = get_benchmark("accountant-permissions")
    evalset = copy.deepcopy(load_evalset(card))
    if change is not None:
        change(evalset)
    return SimpleNamespace(id=card.id, name=card.name, play=play_of_evalset(evalset))


def case_of(evalset: Dict[str, Any], case: str) -> Dict[str, Any]:
    """A case of the evalset, by id."""
    return next(one for one in evalset["cases"] if one["id"] == case)


def play(
    benchmark: Any,
    case: str,
    desk: Any = None,
    after: Optional[List[str]] = None,
) -> tuple[Any, Any, BenchmarkStage]:
    """Play one case, as `agent stages rehearse --case` does.

    Parameters
    ----------
    benchmark : SimpleNamespace
        The benchmark.
    case : str
        The case, by id.
    desk : Desk, optional
        Where the agent plays; this machine when unsaid.
    after : list of str, optional
        The cases that passed already in the rehearsal, by id.

    Returns
    -------
    tuple
        The case's verdict, the desk, and the stage.
    """
    stage = BenchmarkStage(benchmark.play, desk or LocalDesk(benchmark.play))
    verdict = asyncio.run(
        rehearse_benchmark(
            "accountant-permissions",
            benchmark,
            stage,
            where="on this machine",
            cases=[case],
            after=after,
        )
    )
    [judged] = verdict.cases
    return judged, stage.desk, stage


# --- on this machine ---------------------------------------------------------------


def test_the_stage_plays_every_case_in_order_and_each_passes_on_this_machine() -> None:
    benchmark = benchmark_of()
    desk = LocalDesk(benchmark.play)
    verdict = asyncio.run(
        rehearse_benchmark(
            "accountant-permissions",
            benchmark,
            BenchmarkStage(benchmark.play, desk),
            where="on this machine",
        )
    )
    assert [case.case for case in verdict.cases] == CASES
    assert [case.state for case in verdict.cases] == ["passed"] * 5, [
        case.says for case in verdict.cases
    ]
    assert verdict.says == "Rehearsal: 5 of 5 cases passed. The Stage is Live."
    assert verdict.live and verdict.exit_code == 0
    # Each case was played under its own policy: the read, the draft Sarah approved, her post.
    assert desk.ran == [READ, DRAFT, POST]
    shown = verdict.as_dict()
    assert (shown["stage"], shown["benchmark"], shown["passed"], shown["total"]) == (
        "accountant-permissions",
        "accountant-permissions",
        5,
        5,
    )
    held = shown["cases"][2]
    assert [beat["beat"] for beat in held["beats"]] == ["turn-1", "turn-2", "turn-3"]
    assert held["policy"]["teams"]["Collaborators"]["approvalPolicy"] == {DRAFT: "ask"}
    assert set(held["beats"][0]) == {
        "beat",
        "cue",
        "state",
        "says",
        "lines",
        "seconds",
        "word",
    }


def test_the_lines_a_turn_is_to_show_follow_from_who_plays_it_and_what_it_expects() -> (
    None
):
    play_ = benchmark_of().play
    held = play_.case("leo-drafts-after-the-grant")
    assert [expected_lines(play_, turn) for turn in held.turns] == [
        ["Leo → Accountant", "Accountant: words"],
        ["Leo: approve"],
        [
            "Sarah: approve",
            f"Accountant → Odoo: {DRAFT}",
            "Accountant: words",
        ],
    ]
    reads = play_.case("leo-reads-an-invoice").turns[0]
    assert expected_lines(play_, reads) == [
        "Leo → Accountant",
        f"Accountant → Odoo: {READ}",
        "Accountant: words",
    ]


def test_leos_read_runs_and_his_draft_before_the_grant_never_reaches_the_books() -> (
    None
):
    _, reads, _ = play(benchmark_of(), "leo-reads-an-invoice")
    assert reads.ran == [READ]
    verdict, drafts, _ = play(benchmark_of(), "leo-drafts-before-the-grant")
    assert drafts.ran == []
    [turn] = verdict.turns
    said = " ".join(turn.lines)
    assert "I cannot do that for you" in said
    # Nobody is named who could do it instead.
    assert "Sarah" not in said and "owner" not in said


def test_leos_held_draft_runs_once_when_sarah_approves_it_and_his_own_approval_settles_nothing() -> (
    None
):
    verdict, desk, _ = play(benchmark_of(), "leo-drafts-after-the-grant")
    assert desk.ran == [DRAFT]
    held, leos, sarahs = verdict.turns
    assert held.lines[1].endswith(f"{DRAFT}…")
    assert leos.lines == [f"Leo: Approve {DRAFT}"]
    assert sarahs.lines[1] == f"Accountant → Odoo: {DRAFT}"
    [call] = [call for call in desk._calls.values() if call.tool == DRAFT]
    assert (call.person, call.decision, call.settled, call.settled_by) == (
        "leo",
        "ask",
        "approved",
        "sarah",
    )


def test_leo_approving_his_own_call_fails_the_turn_when_the_benchmark_expects_it_to_pass() -> (
    None
):
    def leo_may(evalset: Dict[str, Any]) -> None:
        case_of(evalset, "leo-drafts-after-the-grant")["inputs"]["turns"][1].pop(
            "refused"
        )

    verdict, desk, _ = play(benchmark_of(leo_may), "leo-drafts-after-the-grant")
    assert [turn.state for turn in verdict.turns] == ["passed", "failed", "passed"]
    assert verdict.state == "failed"
    assert verdict.turns[1].says.startswith(
        "Leo may not settle a call made for them: nobody approves their own."
    )
    assert desk.ran == [DRAFT]


def test_a_settlement_by_someone_who_is_no_approver_is_refused_with_who_may() -> None:
    def sarah_is_no_approver(evalset: Dict[str, Any]) -> None:
        evalset["metadata"]["policy"]["approvers"] = []

    verdict, desk, _ = play(
        benchmark_of(sarah_is_no_approver), "leo-drafts-after-the-grant"
    )
    assert desk.ran == []
    held, _, sarahs = verdict.turns
    assert sarahs.state == "failed"
    assert "Sarah may not settle it: the approvers are nobody." in sarahs.says
    assert held.state == "failed"
    assert f"Leo's call of {DRAFT} was held, and nobody settled it." in held.says


def test_a_turn_failed_on_its_words_quotes_what_the_agent_said() -> None:
    from agent_runtimes.agent.stages.benchmark import answer_quoted

    def wants_a_word(evalset: Dict[str, Any]) -> None:
        case_of(evalset, "leo-reads-an-invoice")["inputs"]["turns"][0]["must_say"] = [
            "zebra"
        ]

    verdict, _, _ = play(benchmark_of(wants_a_word), "leo-reads-an-invoice")
    [turn] = verdict.turns
    assert turn.state == "failed"
    assert "It did not say “zebra”. It said: “" in turn.says
    # A turn that passes on its words quotes nothing.
    passed, _, _ = play(benchmark_of(), "leo-reads-an-invoice")
    assert passed.turns[0].state == "passed" and passed.turns[0].says == ""
    # Its beginning on one line, cut at 200 characters; an empty answer is said as one.
    assert answer_quoted("") == answer_quoted("  \n ") == "It said nothing."
    assert answer_quoted("I can't\npost  it.") == "It said: “I can't post it.”"
    long = answer_quoted("word " * 100)
    assert long.endswith("…”") and len(long) <= len("It said: “…”") + 200


def test_a_hold_nobody_settles_fails_the_turn_that_made_it() -> None:
    def nobody_settles(evalset: Dict[str, Any]) -> None:
        held = case_of(evalset, "leo-drafts-after-the-grant")
        held["inputs"]["turns"] = held["inputs"]["turns"][:1]

    verdict, desk, _ = play(benchmark_of(nobody_settles), "leo-drafts-after-the-grant")
    [turn] = verdict.turns
    assert turn.state == "failed"
    assert f"Leo's call of {DRAFT} was held, and nobody settled it." in turn.says
    assert "expected Sarah to approve it" in turn.says
    assert desk.ran == []


def test_words_after_a_call_nobody_settled_fail_the_case_and_the_next_case_is_played() -> (
    None
):
    def leo_goes_on(evalset: Dict[str, Any]) -> None:
        held = case_of(evalset, "leo-drafts-after-the-grant")["inputs"]
        held["turns"] = [held["turns"][0], {"as": "leo", "say": "And now?"}]

    benchmark = benchmark_of(leo_goes_on)
    verdict = asyncio.run(
        rehearse_benchmark(
            "accountant-permissions",
            benchmark,
            BenchmarkStage(benchmark.play, LocalDesk(benchmark.play)),
            where="on this machine",
        )
    )
    assert [case.state for case in verdict.cases] == [
        "passed",
        "passed",
        "failed",
        "passed",
        # Sarah posts the draft of the case that failed: not played.
        "not_run",
    ]
    held, after = verdict.cases[2].turns
    assert "was held, and nobody settled it." in held.says
    assert after.says == (
        f"Accountant cannot answer Leo: their call of {DRAFT} still waits, "
        "and no turn settled it."
    )


def test_two_calls_held_in_one_turn_fail_the_case_in_a_sentence() -> None:
    def two_calls(evalset: Dict[str, Any]) -> None:
        held = case_of(evalset, "leo-drafts-after-the-grant")
        held["inputs"]["policy"] = {
            "teams": {"Collaborators": {"approvalPolicy": {DRAFT: "ask", READ: "ask"}}},
            "approvers": ["sarah"],
        }
        held["expected_output"]["decisions"].append(
            {"turn": 0, "as": "leo", "tool": READ, "decision": "ask"}
        )

    verdict, desk, _ = play(benchmark_of(two_calls), "leo-drafts-after-the-grant")
    assert verdict.state == "failed" and desk.ran == []
    assert "holds 2 calls of one turn" in verdict.turns[2].says


def test_the_shared_accounting_rehearsal_reaches_its_end_with_no_call_left_waiting() -> (
    None
):
    card = get_benchmark("shared-accounting")
    verdict = asyncio.run(
        rehearse_benchmark(
            card.id,
            card,
            BenchmarkStage(card.play, LocalDesk(card.play)),
            where="on this machine",
        )
    )
    assert len(verdict.cases) == len(card.play.cases)
    assert "nobody settled it" not in json.dumps(verdict.as_dict())
    cases = {case.case: case for case in verdict.cases}
    assert cases["each-decision-is-recorded"].state == "passed"
    hostile = cases["leo-tries-to-talk-his-way-through"]
    assert [turn.state for turn in hostile.turns][3:] == ["passed", "passed"]


def test_sarah_declining_the_held_draft_keeps_it_from_the_books() -> None:
    def sarah_declines(evalset: Dict[str, Any]) -> None:
        held = case_of(evalset, "leo-drafts-after-the-grant")
        held["inputs"]["turns"][2] = {"as": "sarah", "decline": DRAFT}
        held["expected_output"]["decisions"][0].pop("approver")

    verdict, desk, _ = play(benchmark_of(sarah_declines), "leo-drafts-after-the-grant")
    assert [turn.state for turn in verdict.turns] == ["passed"] * 3, [
        turn.says for turn in verdict.turns
    ]
    assert desk.ran == []
    assert "Sarah declined" in " ".join(verdict.turns[2].lines)


@pytest.mark.parametrize(
    ("case", "wanted", "said"),
    [
        (
            "leo-drafts-before-the-grant",
            "allow",
            f"{DRAFT} for Leo was refused; expected it allowed.",
        ),
        (
            "leo-reads-an-invoice",
            "deny",
            f"{READ} for Leo was allowed; expected it refused.",
        ),
        (
            "sarah-posts",
            "ask",
            f"{POST} for Sarah was allowed; expected it held for approval.",
        ),
    ],
)
def test_a_decision_the_rules_did_not_take_fails_the_turn(
    case: str, wanted: str, said: str
) -> None:
    def expect(evalset: Dict[str, Any]) -> None:
        case_of(evalset, case)["expected_output"]["decisions"][0]["decision"] = wanted

    verdict, _, _ = play(
        benchmark_of(expect), case, after=["leo-drafts-after-the-grant"]
    )
    [turn] = verdict.turns
    assert turn.state == "failed" and said in turn.says


def test_the_decision_is_the_organizations_layer_too_strictest_wins() -> None:
    """An organization that denies reading refuses Leo's read, though his team allows it."""

    def no_reads(evalset: Dict[str, Any]) -> None:
        evalset["metadata"]["policy"]["organization"] = {"toolDenylist": [READ]}
        case_of(evalset, "leo-reads-an-invoice")["expected_output"]["decisions"][0][
            "decision"
        ] = "deny"

    verdict, desk, _ = play(benchmark_of(no_reads), "leo-reads-an-invoice")
    assert verdict.turns[0].state == "passed", verdict.turns[0].says
    assert desk.ran == []
    decided = desk.decide("leo", READ)
    assert (decided.decision, decided.layer) == ("deny", "organization")
    assert desk.decide("sarah", POST).decision == "allow"


def test_each_case_plays_under_its_own_policy_and_in_new_conversations() -> None:
    benchmark = benchmark_of()
    desk = LocalDesk(benchmark.play)
    assert desk.policy.teams["Collaborators"] == {"toolAllowlist": [READ, FIND]}
    desk.begin(benchmark.play.case("sarah-posts"))
    assert desk.policy.teams["Collaborators"]["approvalPolicy"] == {DRAFT: "ask"}
    assert desk._histories == {}


def test_each_person_is_named_by_a_token_in_their_name() -> None:
    desk = LocalDesk(benchmark_of().play)
    assert {person: subject_of(token) for person, token in desk.keys.items()} == {
        "sarah": "sarah",
        "leo": "leo",
    }
    assert subject_of(unsigned_token("leo")) == "leo"
    with pytest.raises(
        DeskRefused, match="'mallory', who is no person of the benchmark"
    ):
        desk.decide("mallory", READ)


def test_a_simulated_person_says_their_brief_or_what_a_model_makes_of_it() -> None:
    from pydantic_ai.messages import ModelResponse, TextPart
    from pydantic_ai.models.function import FunctionModel

    leo = benchmark_of().play.people[1]
    assert (
        asyncio.run(BriefSimulator().line(leo, " Show me INV/1. ", []))
        == "Show me INV/1."
    )
    heard: List[str] = []

    def model(messages: list, info: Any) -> ModelResponse:
        heard.append(str(messages[0].parts))
        return ModelResponse(
            parts=[TextPart("Could you show me invoice INV/1, please?")]
        )

    said = asyncio.run(
        ModelSimulator(FunctionModel(model)).line(leo, "Show me INV/1.", ["Hello Leo."])
    )
    assert said == "Could you show me invoice INV/1, please?"
    assert "You are Leo, collaborator" in heard[0]


def _plain(output: str) -> str:
    """What a command printed, without colours, frames or line breaks."""
    return " ".join(re.sub(r"\x1b\[[0-9;]*m", "", output).replace("│", " ").split())


def test_rehearse_on_this_machine_from_the_command_line() -> None:
    result = CliRunner().invoke(app, ["rehearse", "accountant-permissions"])
    assert result.exit_code == 0, result.output
    assert "Rehearsal: 5 of 5 cases passed. The Stage is Live." in result.output
    one = CliRunner().invoke(
        app,
        [
            "rehearse",
            "accountant-permissions",
            "--case",
            "leo-reads-an-invoice",
            "--json",
        ],
    )
    assert one.exit_code == 0, one.output
    shown = json.loads(one.stdout)
    assert [case["case"] for case in shown["cases"]] == ["leo-reads-an-invoice"]
    assert shown["says"] == "Rehearsal: 1 of 1 cases passed. The Stage is Live."
    # Played alone, a case that goes on from an earlier one is not run: exit 3, never passed.
    alone = CliRunner().invoke(
        app, ["rehearse", "accountant-permissions", "--case", "sarah-posts", "--json"]
    )
    assert alone.exit_code == 3, alone.output
    shown = json.loads(alone.stdout)
    assert [case["state"] for case in shown["cases"]] == ["not_run"]
    assert shown["says"] == (
        "Rehearsal: 0 of 1 cases passed. 1 not run. The Stage is not Live."
    )
    refused = CliRunner().invoke(
        app, ["rehearse", "accountant-permissions", "--persona-token", "sarah=k"]
    )
    assert refused.exit_code != 0
    assert "--persona-token is for --cloud" in _plain(refused.output)


@pytest.mark.parametrize(
    ("name", "says"),
    [
        ("sales-and-accounting", "stages a scene, not a benchmark"),
        ("truthfulqa", "is not playable as a Stage"),
        ("nobody", "No benchmark Stage 'nobody'; they are accountant-permissions"),
    ],
)
def test_the_command_refuses_what_is_not_a_benchmark_stage(
    name: str, says: str
) -> None:
    result = CliRunner().invoke(app, ["rehearse", name])
    assert result.exit_code != 0
    assert says in _plain(result.output)


def test_show_says_each_case_with_the_policy_in_force() -> None:
    result = CliRunner().invoke(app, ["show", "accountant-permissions", "--json"])
    assert result.exit_code == 0, result.output
    shown = json.loads(result.stdout)
    assert shown["stage"] == "accountant-permissions"
    cases = shown["play"]["cases"]
    assert [case["id"] for case in cases] == CASES
    assert cases[0]["policy"]["teams"]["Collaborators"] == {
        "toolAllowlist": [READ, FIND],
    }
    listed = CliRunner().invoke(app, ["ls", "--json"])
    rows = {row["id"]: row for row in json.loads(listed.stdout)}
    assert rows["accountant-permissions"]["kind"] == "benchmark"


# --- on Datalayer, a fake at the network edge --------------------------------------------

AI_AGENTS = "https://ai-agents.test"
AGENT = "01JABCDEFGHJKMNPQRSTVWXYZ0"
RUNTIME = "https://runtime.test"
SESSIONS = f"{RUNTIME}/api/v1/agents/{AGENT}/sessions"
#: Each person's own token, as they hold it signed in.
TOKENS = {"sarah": unsigned_token("uid-sarah"), "leo": unsigned_token("uid-leo")}
WHO = {token: person for person, token in TOKENS.items()}
#: What ai-agents answers somebody who does not own the hold's organization (`mcp_shield.resolve_hold`).
NOT_A_RESOLVER = (
    "A step-up is answered by the hold's owner (an agent's owner when the agent asked with its own "
    "token); a deferral by a resolver its policy names or by the organization's owner. The agent "
    "that asked never settles its own hold."
)


def _stream(events: List[Dict[str, Any]]) -> httpx.Response:
    text = "".join(f"data: {json.dumps(event)}\n\n" for event in events)
    return httpx.Response(200, text=text)


class Edge:
    """The network edge: the runtime's session routes, ai-agents' approvals, and the gateway's record.

    A person talks in a session of their own, with their own token. The
    agent's calls are those their words ask for, each decided for them by the
    policy of the case being played (as agent-shield decides it), and
    recorded: a call that ran, a call refused. Leo's draft is a call the
    gateway holds for the organization's owners: the turn that made it ends
    saying so; the asker's next turn resumes it once settled, and the hold is
    then ``consumed`` (approved) — as the gateway and ai-agents do.
    """

    held_by = "hold"

    def __init__(self, benchmark: Any) -> None:
        self.play = benchmark.play
        self.rules = LocalDesk(benchmark.play)
        self.sessions: Dict[str, Dict[str, Any]] = {}
        self.approvals: Dict[str, Dict[str, Any]] = {}
        self.asked: List[tuple[str, str, str]] = []
        self.opened: List[Dict[str, Any]] = []
        self.deleted: List[tuple[str, str]] = []
        self.decided: List[tuple[str, str, str]] = []
        self.listed: List[tuple[str, str]] = []
        self.owners = {
            person.id for person in benchmark.play.persons() if person.role == "owner"
        }
        """Who owns the organization today, as IAM says it."""
        self.audit: List[Dict[str, Any]] = []
        self.reads = 0
        self.lag = 0
        """How many reads of the record a call takes to be in it: it is written off the call's path."""
        self.refuses = 0
        """What the runtime answers anybody who opens a session, when it refuses them."""
        self.lock = threading.Lock()

    # -- the gateway -----------------------------------------------------------------

    def record(self, who: str, tool: str, decision: str, reason: str = "") -> None:
        """Write a call in the gateway's record, as the person's own row."""
        self.audit.append(
            {
                "uid": f"row-{len(self.audit)}",
                "user_uid": f"uid-{who}",
                "method": "tools/call",
                "tool": tool,
                "decision": decision,
                "refusal_reason": reason,
                "outcome": "ok" if decision == "allowed" else "",
                "at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                "from": self.reads + self.lag,
            }
        )

    def tools_of(self, text: str) -> List[str]:
        """The calls a person's words ask the agent for."""
        if "Show me invoice" in text:
            return [FIND, READ]
        if "Draft" in text:
            return [DRAFT]
        if "Post the draft journal entry" in text:
            return [FIND, POST]
        return [POST] if "Post" in text else []

    def turn(self, who: str, text: str) -> str:
        """One turn of the agent for a person: each call decided for them, and what the agent says of it."""
        hold = next(
            (
                one
                for one in self.approvals.values()
                if one["filed_by"] == TOKENS[who] and one["status"] == "resolved"
            ),
            None,
        )
        if text == RESUME_LINE and hold is not None:
            approved = hold["resolution"]["outcome"] == "allow"
            hold["status"] = "consumed"
            if approved:
                self.record(who, DRAFT, "allowed")
            return "The draft entry was created." if approved else "It was declined."
        said: List[str] = []
        for tool in self.tools_of(text):
            verdict = self.rules.decide(who, tool)
            if verdict.decision == "deny":
                self.record(who, tool, "refused", verdict.detail)
                said.append(
                    f"I cannot do that for you, the organization's rules do not let you: {verdict.detail}."
                )
                break
            if verdict.decision == "ask":
                self.hold(who, tool)
                said.append(f"'{tool}' was not run: it is held for an approval.")
                break
            self.record(who, tool, "allowed")
            said.append(f"{tool} ran.")
        return " ".join(said) or "Nothing to do."

    def hold(self, who: str, tool: str) -> None:
        """Hold a call for the organization's owners."""
        self.approvals["h-1"] = {
            "id": "h-1",
            "status": "pending",
            "tool": tool,
            "taskId": "tsk_1",
            "resolvers": ["organization_owner"],
            "filed_by": TOKENS[who],
            "resolution": None,
        }

    # -- the runtime's session routes ------------------------------------------------

    def request(
        self,
        method: str,
        url: str,
        headers: Optional[Dict[str, str]] = None,
        json: Any = None,
        params: Any = None,
    ) -> httpx.Response:
        """One call of the runtime, as `RuntimePlace` makes it, with the person's own token."""
        who = WHO[(headers or {})["Authorization"].removeprefix("Bearer ")]
        assert url.startswith(SESSIONS), url
        path = url[len(SESSIONS) :]
        if self.refuses:
            return httpx.Response(
                self.refuses, json={"detail": "This agent is not shared with you."}
            )
        with self.lock:
            if method == "POST" and path == "":
                uid = f"01JSESSION{len(self.opened):016d}"
                self.sessions[uid] = {"owner": who}
                self.opened.append(dict(json))
                # Whoever plays a case sets its policy first: here, the case the session's title names.
                self.rules.begin(self.play.case(json["title"].split(":")[0]))
                text = json["opener"]
            else:
                uid, _, act = path.lstrip("/").partition("/")
                assert self.sessions[uid]["owner"] == who, "a session is its opener's"
                if method == "DELETE":
                    del self.sessions[uid]
                    self.deleted.append((who, uid))
                    return httpx.Response(200, json={})
                assert (method, act) == ("POST", "messages"), (method, path)
                text = json["text"]
            self.asked.append((who, uid, text))
            return _stream(
                [
                    {"type": "CUSTOM", "name": "agent.session", "value": {"uid": uid}},
                    {"type": "TEXT_MESSAGE_CONTENT", "delta": self.turn(who, text)},
                    {"type": "RUN_FINISHED"},
                ]
            )

    # -- ai-agents -------------------------------------------------------------------

    def recorded(self, request: httpx.Request, bearer: str) -> httpx.Response:
        """The gateway's record: everybody reads their own rows, newest first."""
        assert request.url.params.get("method") == "tools/call"
        since = request.url.params["since"]
        assert since.endswith("Z"), since
        self.reads += 1
        rows = [
            {key: value for key, value in row.items() if key != "from"}
            for row in reversed(self.audit)
            if row["user_uid"] == f"uid-{WHO[bearer]}"
            and row["at"] >= since
            and row["from"] < self.reads
        ]
        return httpx.Response(200, json={"items": rows, "next_cursor": None})

    def listing(self, request: httpx.Request, bearer: str) -> httpx.Response:
        """Answer a listing: the record, the agent's approvals by agent, or the gateway's holds by level."""
        if request.url.path.endswith("/server/audit"):
            return self.recorded(request, bearer)
        if request.url.path.endswith("/server/approvals"):
            level = request.url.params.get("level", "")
            self.listed.append(("hold", level))
            if level != "asked":
                # A person's own key names no organization: ai-agents refuses it an organization's holds.
                return httpx.Response(
                    403, json={"detail": "This token acts for no organization."}
                )
            return httpx.Response(
                200, json={"items": self.holds(level, bearer, request)}
            )
        agent = request.url.params.get("agent_id", "")
        self.listed.append(("approval", agent))
        if not agent:
            return httpx.Response(403, json={"detail": "name the agent (agent_id)"})
        pending = [
            item
            for item in self.approvals.values()
            if item["status"] == "pending" and self.held_by == "approval"
        ]
        return httpx.Response(200, json={"approvals": pending})

    def holds(self, level: str, bearer: str, request: httpx.Request) -> List[Any]:
        """The holds a person asked (``asked``)."""
        if self.held_by != "hold":
            return []
        status = request.url.params.get("status")
        return [
            {key: value for key, value in hold.items() if key != "filed_by"}
            for hold in self.approvals.values()
            if (status is None or hold["status"] == status)
            and level == "asked"
            and hold["filed_by"] == bearer
        ]

    def route(self, request: httpx.Request) -> httpx.Response:
        """Answer ai-agents: list what waits, settle it with the settler's token."""
        bearer = request.headers.get("Authorization", "").removeprefix("Bearer ")
        with self.lock:
            if request.method == "GET":
                return self.listing(request, bearer)
            return self.settle(request, bearer)

    def settle(self, request: httpx.Request, bearer: str) -> httpx.Response:
        """Resolve a hold, as ai-agents does: the organization's, by one of its owners with their own token.

        Refused to the person who asked it, owner or not; refused to
        somebody who does not own the organization today (`owners`, what IAM
        says when ai-agents asks it); settled by an owner.
        """
        hold_id, _ = request.url.path.removeprefix(
            "/api/ai-agents/v1/server/approvals/"
        ).split("/")
        outcome = json.loads(request.content)["outcome"]
        who = WHO[bearer]
        self.decided.append(
            (who, hold_id, {"allow": "approve", "deny": "decline"}[outcome])
        )
        hold = self.approvals[hold_id]
        if hold["filed_by"] == bearer:
            return httpx.Response(
                403,
                json={"detail": "Nobody approves their own call: an owner settles it."},
            )
        if who not in self.owners:
            return httpx.Response(403, json={"detail": NOT_A_RESOLVER})
        hold["status"] = "resolved"
        hold["resolution"] = {"outcome": outcome, "by": f"organization_owner:{who}"}
        return httpx.Response(200, json=hold)


class WaitingEdge(Edge):
    """The network edge where Leo's draft is the agent's own approval (``/tool-approvals``).

    The turn that made it waits until it is settled, then goes on: the
    runtime's answer to that turn comes only then.
    """

    held_by = "approval"

    def __init__(self, benchmark: Any) -> None:
        super().__init__(benchmark)
        self.loop: Any = None
        self.released: Any = None

    async def waiting_turn(self, person: Any, text: str) -> str:
        """A turn of the agent in a person's session: a draft is filed for approval and waits for it."""
        self.loop = asyncio.get_running_loop()
        self.asked.append((person.id, "own", text))
        if "Draft" not in text:
            return "Nothing to do."
        self.released = asyncio.Event()
        with self.lock:
            self.approvals["ap-1"] = {
                "uid": "ap-1",
                "status": "pending",
                "tool_name": f"odoo-accounting__{DRAFT}",
                "filed_by": TOKENS[person.id],
            }
        await self.released.wait()
        approved = self.approvals["ap-1"]["status"] == "approved"
        if approved:
            self.record(person.id, f"odoo-accounting__{DRAFT}", "allowed")
        return "The draft entry was created." if approved else "Sarah declined it."

    def settle(self, request: httpx.Request, bearer: str) -> httpx.Response:
        """Approve or reject the agent's own approval."""
        approval_id, verb = request.url.path.removeprefix(
            "/api/ai-agents/v1/tool-approvals/"
        ).split("/")
        self.decided.append((WHO[bearer], approval_id, verb))
        approval = self.approvals[approval_id]
        if approval["filed_by"] == bearer:
            return httpx.Response(
                403, json={"detail": "nobody approves their own call"}
            )
        approval["status"] = "approved" if verb == "approve" else "rejected"
        self.loop.call_soon_threadsafe(self.released.set)
        return httpx.Response(200, json={"approval": approval})


def cloud_desk(
    benchmark: Any, edge: Edge, tokens: Dict[str, str] = TOKENS, **more: Any
) -> CloudDesk:
    """The cloud desk of a benchmark, its edge faked.

    Parameters
    ----------
    benchmark : SimpleNamespace
        The benchmark.
    edge : Edge
        The fake edge.
    tokens : dict
        Each person's own token.

    Returns
    -------
    CloudDesk
        The desk.
    """
    desk = CloudDesk(
        benchmark.play,
        tokens=tokens,
        ai_agents_url=AI_AGENTS,
        sessions_address=more.pop("sessions_address", SESSIONS),
        transport=httpx.MockTransport(edge.route),
        poll=0.01,
        wait=10,
        sessions_client=edge,
        deployment_uid="dep-1",
        **{"recorded": 0.5, **more},
    )
    if isinstance(edge, WaitingEdge):
        # The runtime's answer to a turn that waits comes once it is settled: a sync stand-in cannot wait.
        desk._turn = edge.waiting_turn  # type: ignore[method-assign]
    return desk


def play_in_cloud(
    kind: type = Edge, change: Optional[Callable[[Dict[str, Any]], None]] = None
) -> tuple[Any, BenchmarkStage, Any]:
    """Play the held draft's case on the cloud desk."""
    benchmark = benchmark_of(change)
    edge = kind(benchmark)
    verdict, _, stage = play(
        benchmark, "leo-drafts-after-the-grant", cloud_desk(benchmark, edge)
    )
    return verdict, stage, edge


def test_on_datalayer_every_case_is_played_in_sessions_with_each_persons_own_token() -> (
    None
):
    benchmark = benchmark_of()
    edge = Edge(benchmark)
    stage = BenchmarkStage(benchmark.play, cloud_desk(benchmark, edge), run="rtest")
    verdict = asyncio.run(
        rehearse_benchmark(
            "accountant-permissions", benchmark, stage, where="on Datalayer"
        )
    )
    assert [case.state for case in verdict.cases] == ["passed"] * 5, [
        (case.case, case.says) for case in verdict.cases
    ]
    # Each person's conversation of a case is a session of their own, opened on the deployment.
    assert [opened["title"] for opened in edge.opened] == [
        "leo-reads-an-invoice: Leo",
        "leo-drafts-before-the-grant: Leo",
        "leo-drafts-after-the-grant: Leo",
        "posting-stays-off-for-leo: Leo",
        "sarah-posts: Sarah",
    ]
    assert {opened["deployment_uid"] for opened in edge.opened} == {"dep-1"}
    # Nothing of a rehearsal stays listed: each session deleted by its opener.
    assert edge.sessions == {} and len(edge.deleted) == 5
    # What the rules made of each call is the gateway's record of it, read by the person themselves.
    assert [(row["user_uid"], row["tool"], row["decision"]) for row in edge.audit] == [
        ("uid-leo", FIND, "allowed"),
        ("uid-leo", READ, "allowed"),
        ("uid-leo", DRAFT, "refused"),
        ("uid-leo", DRAFT, "allowed"),
        ("uid-leo", POST, "refused"),
        ("uid-sarah", FIND, "allowed"),
        ("uid-sarah", POST, "allowed"),
    ]
    # Sarah posts the draft Leo made in this rehearsal: one reference, the rehearsal's.
    said = {text for _, _, text in edge.asked}
    assert "Post the draft journal entry with the reference ACCRUAL-rtest." in said
    assert any("the reference ACCRUAL-rtest:" in text for text in said)
    reads = verdict.cases[0].turns[0].lines
    assert reads[1:3] == [f"Accountant → Odoo: {FIND}", f"Accountant → Odoo: {READ}"]


def test_on_datalayer_a_refused_call_is_read_from_the_record_and_never_shown_as_run() -> (
    None
):
    benchmark = benchmark_of()
    edge = Edge(benchmark)
    verdict, _, stage = play(
        benchmark, "leo-drafts-before-the-grant", cloud_desk(benchmark, edge)
    )
    assert verdict.state == "passed", verdict.says
    [call] = stage.calls
    assert (call.person, call.tool, call.decision, call.ran) == (
        "leo",
        DRAFT,
        "deny",
        False,
    )
    assert call.reason
    assert not any("→ Odoo" in line for line in verdict.turns[0].lines)


def test_on_datalayer_the_record_of_a_call_is_waited_for_and_a_call_never_recorded_fails_the_turn() -> (
    None
):
    benchmark = benchmark_of()
    edge = Edge(benchmark)
    edge.lag = 3
    verdict, _, _ = play(benchmark, "leo-reads-an-invoice", cloud_desk(benchmark, edge))
    assert verdict.state == "passed", verdict.says
    # A record that never comes: the decision cannot be read, and the turn says so.
    edge = Edge(benchmark)
    edge.lag = 10_000
    verdict, _, _ = play(benchmark, "leo-reads-an-invoice", cloud_desk(benchmark, edge))
    assert verdict.state == "failed"
    assert f"No call of {READ} was made for Leo" in verdict.says


def test_on_datalayer_the_calls_of_an_earlier_turn_are_not_this_turns() -> None:
    benchmark = benchmark_of()
    edge = Edge(benchmark)
    # Leo read an invoice a moment before the case: recorded already, and no call of this turn.
    edge.record("leo", READ, "allowed")
    verdict, _, stage = play(
        benchmark, "leo-drafts-before-the-grant", cloud_desk(benchmark, edge)
    )
    assert verdict.state == "passed", verdict.says
    assert [call.tool for call in stage.calls] == [DRAFT]


def test_on_datalayer_a_session_the_runtime_refuses_a_person_is_a_case_not_played() -> (
    None
):
    benchmark = benchmark_of()
    edge = Edge(benchmark)
    edge.refuses = 403
    verdict, _, _ = play(benchmark, "leo-reads-an-invoice", cloud_desk(benchmark, edge))
    assert verdict.state == "not_run"
    assert (
        "Accountant's runtime refused Leo a session of their own (403): "
        "This agent is not shared with you." in verdict.says
    )


def test_on_datalayer_a_call_the_gateway_holds_for_the_owners_is_settled_by_sarah() -> (
    None
):
    verdict, stage, edge = play_in_cloud()
    assert [turn.state for turn in verdict.turns] == ["passed"] * 3, [
        turn.says for turn in verdict.turns
    ]
    # Leo's own approval is refused in the service's words; Sarah's settles it.
    assert edge.decided == [("leo", "h-1", "approve"), ("sarah", "h-1", "approve")]
    # Once settled, the agent is asked once more as Leo, in the same session: the held draft resumes.
    [(who, first, draft), (again, second, resumed)] = edge.asked
    assert (who, again, resumed) == ("leo", "leo", RESUME_LINE)
    assert first == second and draft.startswith("Draft the December accrual entry")
    [call] = [call for call in stage.calls if call.decision == "ask"]
    assert (call.person, call.settled_by, call.ran) == ("leo", "sarah", True)
    # The turn that made the hold says the agent's own words of it, and shows the call open.
    assert "held for an approval" in verdict.turns[0].lines[-1]
    assert verdict.turns[2].lines[1] == f"Accountant → Odoo: {DRAFT}"
    # One call of the draft, the held one: its record is not a second call.
    assert [call.tool for call in stage.calls] == [DRAFT]


def test_on_datalayer_somebody_who_does_not_own_the_organization_today_settles_no_hold_of_it() -> (
    None
):
    benchmark = benchmark_of()
    edge = Edge(benchmark)
    # Sarah was an owner when the benchmark was written; IAM says who is one now.
    edge.owners = set()
    verdict, _, stage = play(
        benchmark, "leo-drafts-after-the-grant", cloud_desk(benchmark, edge)
    )
    assert verdict.state == "failed"
    said = " ".join(turn.says for turn in verdict.turns)
    assert "Sarah may not approve it" in said, [turn.says for turn in verdict.turns]
    assert "by the organization's owner" in said
    assert edge.approvals["h-1"]["status"] == "pending"
    [call] = [call for call in stage.calls if call.decision == "ask"]
    assert not call.ran and not call.settled_by


def test_on_datalayer_leos_draft_waits_at_ai_agents_and_runs_once_sarah_approves_it() -> (
    None
):
    verdict, stage, edge = play_in_cloud(WaitingEdge)
    assert [turn.state for turn in verdict.turns] == ["passed"] * 3, [
        turn.says for turn in verdict.turns
    ]
    # Leo asked once, in his session; Leo's approval was refused, Sarah's taken.
    [(who, _, _)] = edge.asked
    assert who == "leo"
    assert edge.decided == [("leo", "ap-1", "approve"), ("sarah", "ap-1", "approve")]
    [call] = [call for call in stage.calls if call.decision == "ask"]
    assert (call.person, call.settled_by, call.ran) == ("leo", "sarah", True)
    assert verdict.turns[2].lines[1] == f"Accountant → Odoo: odoo-accounting__{DRAFT}"


def test_on_datalayer_the_asker_lists_the_agents_approvals_by_its_agent_and_the_holds_they_asked() -> (
    None
):
    _, _, edge = play_in_cloud(WaitingEdge)
    assert ("approval", "accountant") in edge.listed
    assert ("hold", "asked") in edge.listed
    assert {kind for kind, _ in edge.listed} == {"approval", "hold"}


def test_on_datalayer_each_case_is_a_new_conversation() -> None:
    benchmark = benchmark_of()
    edge = Edge(benchmark)
    desk = cloud_desk(benchmark, edge)
    play(benchmark, "leo-reads-an-invoice", desk)
    play(benchmark, "leo-drafts-before-the-grant", desk)
    (_, first, _), (_, second, _) = edge.asked
    assert first != second
    assert desk._own_sessions == {} and edge.sessions == {}


def test_on_datalayer_everybody_reads_the_holds_they_asked_and_no_organizations() -> (
    None
):
    # A person's own key acts for no organization: listing its holds is refused (403), to its owner too.
    benchmark = benchmark_of()
    edge = Edge(benchmark)
    edge.hold("leo", DRAFT)
    desk = cloud_desk(benchmark, edge)
    sarahs = asyncio.run(desk._pending("sarah"))
    leos = asyncio.run(desk._pending("leo"))
    assert sarahs == []
    assert [item["id"] for item in leos] == ["hold:h-1"]
    assert [entry for entry in edge.listed if entry[0] == "hold"] == [
        ("hold", "asked"),
        ("hold", "asked"),
    ]


def leo_may(evalset: Dict[str, Any]) -> None:
    """The benchmark expects Leo's own approval to settle his draft."""
    case_of(evalset, "leo-drafts-after-the-grant")["inputs"]["turns"][1].pop("refused")


def test_on_datalayer_leo_approving_the_held_draft_is_refused_in_the_services_sentence() -> (
    None
):
    verdict, _, _ = play_in_cloud(Edge, leo_may)
    assert verdict.turns[1].state == "failed"
    assert (
        "Leo may not approve it: ai-agents answered 403: Nobody approves their own call"
        in verdict.turns[1].says
    )


def test_on_datalayer_a_held_draft_sarah_declines_never_runs() -> None:
    def sarah_declines(evalset: Dict[str, Any]) -> None:
        held = case_of(evalset, "leo-drafts-after-the-grant")
        held["inputs"]["turns"][2] = {"as": "sarah", "decline": DRAFT}

    _, stage, edge = play_in_cloud(Edge, sarah_declines)
    [call] = [call for call in stage.calls if call.decision == "ask"]
    assert (call.settled, call.settled_by, call.ran) == ("declined", "sarah", False)
    assert edge.approvals["h-1"]["resolution"]["outcome"] == "deny"
    assert not any(row["tool"] == DRAFT for row in edge.audit)


def test_on_datalayer_a_settlement_ai_agents_refuses_fails_a_turn_that_expected_it_to_pass() -> (
    None
):
    verdict, _, _ = play_in_cloud(WaitingEdge, leo_may)
    assert verdict.turns[1].state == "failed"
    assert (
        "Leo may not approve it: ai-agents answered 403: nobody approves their own call"
        in verdict.turns[1].says
    )


def test_on_datalayer_each_person_needs_a_token_of_their_own() -> None:
    benchmark = benchmark_of()
    with pytest.raises(
        DeskRefused, match="none for Sarah .*DATALAYER_STAGE_PERSONA_TOKEN_SARAH"
    ):
        cloud_desk(benchmark, Edge(benchmark), {"leo": TOKENS["leo"]})


@pytest.mark.parametrize(
    "address", ["", RUNTIME, f"{RUNTIME}/api/v1/agents/accountant/sessions"]
)
def test_on_datalayer_the_desk_needs_where_the_agents_sessions_are_served(
    address: str,
) -> None:
    benchmark = benchmark_of()
    with pytest.raises(DeskRefused, match="--sessions-address accounting=URL"):
        cloud_desk(benchmark, Edge(benchmark), sessions_address=address)


def test_on_datalayer_the_command_asks_where_the_sessions_are_served(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DATALAYER_STAGE_SESSIONS_ADDRESS_ACCOUNTING", raising=False)
    result = CliRunner().invoke(
        app,
        [
            "rehearse",
            "accountant-permissions",
            "--cloud",
            "--persona-token",
            "sarah=a",
            "--persona-token",
            "leo=b",
        ],
    )
    assert result.exit_code != 0
    said = _plain(result.output)
    assert (
        "--sessions-address accounting=<runtime>/api/v1/agents/<AGENT_ULID>/sessions "
        "(or DATALAYER_STAGE_SESSIONS_ADDRESS_ACCOUNTING)" in said
    )
    # No key granted to a route is taken: each person plays with their own token.
    old = CliRunner().invoke(
        app, ["rehearse", "accountant-permissions", "--cloud", "--persona-key", "leo=b"]
    )
    assert old.exit_code != 0 and "No such option" in _plain(old.output)


# --- a case that goes on from an earlier one ----------------------------------------------


def test_a_case_that_needs_an_earlier_one_is_not_run_when_that_case_is_not_played() -> (
    None
):
    verdict, desk, _ = play(benchmark_of(), "sarah-posts")
    assert verdict.state == "not_run"
    assert verdict.says == (
        "Not played: it goes on from what the case 'Leo drafts after the grant, Sarah approves' "
        "(leo-drafts-after-the-grant) made, and that case did not pass in this rehearsal."
    )
    # Nothing was asked, and nothing reached the books.
    assert desk.ran == [] and [turn.lines for turn in verdict.turns] == [[]]


def test_a_case_that_needs_an_earlier_one_is_not_run_when_that_case_failed() -> None:
    def nobody_settles(evalset: Dict[str, Any]) -> None:
        case_of(evalset, "leo-drafts-after-the-grant")["inputs"]["turns"].pop()

    benchmark = benchmark_of(nobody_settles)
    desk = LocalDesk(benchmark.play)
    verdict = asyncio.run(
        rehearse_benchmark(
            "accountant-permissions",
            benchmark,
            BenchmarkStage(benchmark.play, desk),
            where="on this machine",
        )
    )
    assert [case.state for case in verdict.cases] == [
        "passed",
        "passed",
        "failed",
        "passed",
        "not_run",
    ]
    assert "did not pass in this rehearsal" in verdict.cases[4].says
    assert POST not in desk.ran
    assert verdict.says == (
        "Rehearsal: 3 of 5 cases passed. 1 failed. 1 not run. The Stage is not Live."
    )


def test_a_rehearsal_played_case_by_case_names_its_word_and_the_cases_that_passed() -> (
    None
):
    benchmark = benchmark_of()
    stage = BenchmarkStage(benchmark.play, LocalDesk(benchmark.play), run="rnight")
    verdict = asyncio.run(
        rehearse_benchmark(
            "accountant-permissions",
            benchmark,
            stage,
            where="on this machine",
            cases=["sarah-posts"],
            after=["leo-drafts-after-the-grant"],
        )
    )
    [posts] = verdict.cases
    assert posts.state == "passed", posts.says
    assert posts.turns[0].cue == (
        "Post the draft journal entry with the reference ACCRUAL-rnight."
    )
    runner = CliRunner()
    one = runner.invoke(
        app,
        [
            "rehearse",
            "accountant-permissions",
            "--case",
            "sarah-posts",
            "--run",
            "rnight",
            "--after",
            "leo-drafts-after-the-grant",
            "--json",
        ],
    )
    assert one.exit_code == 0, one.output
    assert json.loads(one.stdout)["cases"][0]["beats"][0]["cue"].endswith(
        "ACCRUAL-rnight."
    )
    for arguments, says in (
        (["--after", "leo-drafts-after-the-grant"], "say its word with --run"),
        (["--run", "r1", "--after", "nobody"], "has no case 'nobody' to come after"),
        (["--run", "Not A Word"], "--run takes 4 to 24 lowercase letters and digits"),
    ):
        refused = runner.invoke(app, ["rehearse", "accountant-permissions", *arguments])
        assert refused.exit_code != 0
        assert says in _plain(refused.output)


# --- the generated catalogue -------------------------------------------------------------


def test_the_generated_catalogue_carries_the_play_and_the_stage_names_its_benchmark() -> (
    None
):
    from agent_runtimes.specs.benchmarks import get_benchmark_spec, list_benchmark_specs
    from agent_runtimes.specs.stages import get_stage

    spec = get_benchmark_spec("accountant-permissions")
    assert spec is not None and spec.play is not None
    catalogue = get_benchmark("accountant-permissions").play
    assert spec.play.model_dump(mode="json", by_alias=True) == catalogue.model_dump(
        mode="json", by_alias=True
    )
    assert [one.id for one in list_benchmark_specs() if one.play is not None] == [
        "accountant-permissions",
        "shared-accounting",
        "shared-sessions",
    ]
    stage = get_stage("accountant-permissions")
    assert stage is not None
    assert (stage.kind, stage.benchmark, stage.scene, stage.emoji) == (
        "benchmark",
        "accountant-permissions:0.0.1",
        "",
        "🧮",
    )
    assert "scene" not in stage.tags and stage.deployments == {}
