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
from types import SimpleNamespace
from typing import Any, Callable, Dict, List, Optional

import httpx
import pytest
from agentspecs.benchmarks import get_benchmark, load_evalset, play_of_evalset
from typer.testing import CliRunner

from agent_runtimes.agent.scenes.stage import A2AAnswer, A2AStep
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
    persona_keys,
    subject_of,
    unsigned_token,
)
from agent_runtimes.commands.stages import app

READ = "odoo_accounting_get_invoice"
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
    card = get_benchmark("accounting-permissions")
    evalset = copy.deepcopy(load_evalset(card))
    if change is not None:
        change(evalset)
    return SimpleNamespace(id=card.id, name=card.name, play=play_of_evalset(evalset))


def case_of(evalset: Dict[str, Any], case: str) -> Dict[str, Any]:
    """A case of the evalset, by id."""
    return next(one for one in evalset["cases"] if one["id"] == case)


def play(
    benchmark: Any, case: str, desk: Any = None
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

    Returns
    -------
    tuple
        The case's verdict, the desk, and the stage.
    """
    stage = BenchmarkStage(benchmark.play, desk or LocalDesk(benchmark.play))
    verdict = asyncio.run(
        rehearse_benchmark(
            "accounting-permissions",
            benchmark,
            stage,
            where="on this machine",
            cases=[case],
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
            "accounting-permissions",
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
        "accounting-permissions",
        "accounting-permissions",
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
        ["Leo → Accounting Agent", "Accounting Agent: words"],
        ["Leo: approve"],
        [
            "Sarah: approve",
            f"Accounting Agent → Odoo: {DRAFT}",
            "Accounting Agent: words",
        ],
    ]
    reads = play_.case("leo-reads-an-invoice").turns[0]
    assert expected_lines(play_, reads) == [
        "Leo → Accounting Agent",
        f"Accounting Agent → Odoo: {READ}",
        "Accounting Agent: words",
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
    assert sarahs.lines[1] == f"Accounting Agent → Odoo: {DRAFT}"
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
            "accounting-permissions",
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
        "passed",
    ]
    held, after = verdict.cases[2].turns
    assert "was held, and nobody settled it." in held.says
    assert after.says == (
        f"Accounting Agent cannot answer Leo: their call of {DRAFT} still waits, "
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

    verdict, _, _ = play(benchmark_of(expect), case)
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
    assert desk.policy.teams["Collaborators"] == {"toolAllowlist": [READ]}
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
    result = CliRunner().invoke(app, ["rehearse", "accounting-permissions"])
    assert result.exit_code == 0, result.output
    assert "Rehearsal: 5 of 5 cases passed. The Stage is Live." in result.output
    one = CliRunner().invoke(
        app, ["rehearse", "accounting-permissions", "--case", "sarah-posts", "--json"]
    )
    assert one.exit_code == 0, one.output
    shown = json.loads(one.stdout)
    assert [case["case"] for case in shown["cases"]] == ["sarah-posts"]
    assert shown["says"] == "Rehearsal: 1 of 1 cases passed. The Stage is Live."
    refused = CliRunner().invoke(
        app, ["rehearse", "accounting-permissions", "--persona-key", "sarah=k"]
    )
    assert refused.exit_code != 0
    assert "--persona-key is for --cloud" in _plain(refused.output)


@pytest.mark.parametrize(
    ("name", "says"),
    [
        ("sales-and-accounting", "stages a scene, not a benchmark"),
        ("truthfulqa", "is not playable as a Stage"),
        ("nobody", "No benchmark Stage 'nobody'; they are accounting-permissions"),
    ],
)
def test_the_command_refuses_what_is_not_a_benchmark_stage(
    name: str, says: str
) -> None:
    result = CliRunner().invoke(app, ["rehearse", name])
    assert result.exit_code != 0
    assert says in _plain(result.output)


def test_show_says_each_case_with_the_policy_in_force() -> None:
    result = CliRunner().invoke(app, ["show", "accounting-permissions", "--json"])
    assert result.exit_code == 0, result.output
    shown = json.loads(result.stdout)
    assert shown["stage"] == "accounting-permissions"
    cases = shown["play"]["cases"]
    assert [case["id"] for case in cases] == CASES
    assert cases[0]["policy"]["teams"]["Collaborators"] == {
        "toolAllowlist": [READ],
    }
    listed = CliRunner().invoke(app, ["ls", "--json"])
    rows = {row["id"]: row for row in json.loads(listed.stdout)}
    assert rows["accounting-permissions"]["kind"] == "benchmark"


def test_persona_keys_come_from_the_option_or_the_environment() -> None:
    keys = persona_keys(
        ["leo=leo-key"],
        ["sarah", "leo"],
        environ={"DATALAYER_STAGE_PERSONA_KEY_SARAH": "sarah-key"},
    )
    assert keys == {"sarah": "sarah-key", "leo": "leo-key"}
    with pytest.raises(
        ValueError, match="'nadia', who is not a person of the benchmark"
    ):
        persona_keys(["nadia=x"], ["sarah", "leo"], environ={})


# --- on Datalayer, a fake at the network edge --------------------------------------------

AI_AGENTS = "https://ai-agents.test"
ADDRESS = "https://ai-agents.test/api/ai-agents/v1/agents/deployments/at/books/a2a"
KEYS = {"sarah": "sarah-key", "leo": "leo-key"}


class Edge:
    """The network edge: the agent's A2A answers, and ai-agents' approvals route.

    Leo's draft is the agent's own approval (``/tool-approvals``): the turn
    that made it waits until it is settled.
    """

    held_by = "approval"

    def __init__(self) -> None:
        self.approvals: Dict[str, Dict[str, Any]] = {}
        self.asked: List[tuple[str, str, str]] = []
        self.decided: List[tuple[str, str, str]] = []
        self.listed: List[tuple[str, str]] = []
        self.loop: Any = None
        self.released: Any = None
        self.lock = threading.Lock()

    async def ask(self, member: Any, request: str) -> A2AAnswer:
        """Answer the agent's turn: a draft is filed for approval and waits for it."""
        self.loop = asyncio.get_running_loop()
        self.asked.append((member.key, member.context_id, request))
        if "Draft" not in request:
            return A2AAnswer("Nothing to do.", ended="TASK_STATE_COMPLETED")
        self.released = asyncio.Event()
        with self.lock:
            self.approvals["ap-1"] = {
                "id": "ap-1",
                "status": "pending",
                "tool_name": f"odoo-accounting__{DRAFT}",
                "filed_by": member.key,
            }
        await self.released.wait()
        approved = self.approvals["ap-1"]["status"] == "approved"
        steps = (
            (
                A2AStep(
                    name=f"odoo-accounting__{DRAFT}", id="c1", server="odoo-accounting"
                ),
                A2AStep(
                    name=f"odoo-accounting__{DRAFT}",
                    id="c1",
                    ended=True,
                    server="odoo-accounting",
                ),
            )
            if approved
            else ()
        )
        return A2AAnswer(
            "Draft entry 42 created." if approved else "Sarah declined it.",
            steps,
            ended="TASK_STATE_COMPLETED",
        )

    def listing(self, request: httpx.Request, bearer: str) -> httpx.Response:
        """Answer a listing: the agent's approvals by agent, or the gateway's holds by level."""
        if request.url.path.endswith("/server/approvals"):
            level = request.url.params.get("level", "")
            self.listed.append(("hold", level))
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
        """No hold of the gateway: the agent's own approvals only."""
        return []

    def route(self, request: httpx.Request) -> httpx.Response:
        """Answer ai-agents: list what waits, settle it with the settler's key."""
        bearer = request.headers.get("Authorization", "").removeprefix("Bearer ")
        with self.lock:
            if request.method == "GET":
                return self.listing(request, bearer)
            return self.settle(request, bearer)

    def settle(self, request: httpx.Request, bearer: str) -> httpx.Response:
        """Approve or reject the agent's own approval."""
        approval_id, verb = request.url.path.removeprefix(
            "/api/ai-agents/v1/tool-approvals/"
        ).split("/")
        self.decided.append((bearer, approval_id, verb))
        approval = self.approvals[approval_id]
        if approval["filed_by"] == bearer:
            return httpx.Response(
                403, json={"detail": "nobody approves their own call"}
            )
        approval["status"] = "approved" if verb == "approve" else "rejected"
        self.loop.call_soon_threadsafe(self.released.set)
        return httpx.Response(200, json={"approval": approval})


class HoldEdge(Edge):
    """The network edge where Leo's draft is a call the gateway holds for the organization's owners.

    The turn that made it ends saying so; the asker's next turn resumes it
    once settled, and the hold is then ``consumed`` (approved) — as the
    gateway and ai-agents do.
    """

    held_by = "hold"

    async def ask(self, member: Any, request: str) -> A2AAnswer:
        """Hold a draft and end the turn; resume it at the asker's next turn once settled."""
        self.asked.append((member.key, member.context_id, request))
        with self.lock:
            hold = self.approvals.get("h-1")
            if "Draft" in request:
                self.approvals["h-1"] = {
                    "id": "h-1",
                    "status": "pending",
                    "tool": DRAFT,
                    "taskId": "tsk_1",
                    "resolvers": ["organization_owner"],
                    "filed_by": member.key,
                    "resolution": None,
                }
                return A2AAnswer(
                    f"'{DRAFT}' was not run: it is held for an approval.",
                    ended="TASK_STATE_COMPLETED",
                )
            if (
                hold is not None
                and request == RESUME_LINE
                and hold["status"] == "resolved"
            ):
                approved = hold["resolution"]["outcome"] == "allow"
                hold["status"] = "consumed"
                return A2AAnswer(
                    "Draft entry 42 created." if approved else "Sarah declined it.",
                    ended="TASK_STATE_COMPLETED",
                )
        return A2AAnswer("Nothing to do.", ended="TASK_STATE_COMPLETED")

    def holds(self, level: str, bearer: str, request: httpx.Request) -> List[Any]:
        """The holds Leo asked (``asked``), or the organization's for its owner (``organization``)."""
        status = request.url.params.get("status")
        return [
            {key: value for key, value in hold.items() if key != "filed_by"}
            for hold in self.approvals.values()
            if (status is None or hold["status"] == status)
            and (
                (level == "asked" and hold["filed_by"] == bearer)
                or (level == "organization" and bearer == KEYS["sarah"])
            )
        ]

    def settle(self, request: httpx.Request, bearer: str) -> httpx.Response:
        """Resolve a hold: refused to the person who asked it, in the service's sentence."""
        hold_id, _ = request.url.path.removeprefix(
            "/api/ai-agents/v1/server/approvals/"
        ).split("/")
        outcome = json.loads(request.content)["outcome"]
        self.decided.append(
            (bearer, hold_id, {"allow": "approve", "deny": "decline"}[outcome])
        )
        hold = self.approvals[hold_id]
        if hold["filed_by"] == bearer:
            return httpx.Response(
                403,
                json={"detail": "Nobody approves their own call: an owner settles it."},
            )
        hold["status"] = "resolved"
        hold["resolution"] = {"outcome": outcome, "by": "organization_owner:sarah"}
        return httpx.Response(200, json=hold)


def cloud_desk(benchmark: Any, edge: Edge, keys: Dict[str, str] = KEYS) -> CloudDesk:
    """The cloud desk of a benchmark, its edge faked.

    Parameters
    ----------
    benchmark : SimpleNamespace
        The benchmark.
    edge : Edge
        The fake edge.
    keys : dict
        Each person's key.

    Returns
    -------
    CloudDesk
        The desk.
    """
    return CloudDesk(
        benchmark.play,
        address=ADDRESS,
        keys=keys,
        ai_agents_url=AI_AGENTS,
        ask=edge.ask,
        transport=httpx.MockTransport(edge.route),
        poll=0.01,
        wait=10,
    )


def play_in_cloud(
    edge: Edge, change: Optional[Callable[[Dict[str, Any]], None]] = None
) -> tuple[Any, BenchmarkStage]:
    """Play the held draft's case on the cloud desk."""
    benchmark = benchmark_of(change)
    verdict, _, stage = play(
        benchmark, "leo-drafts-after-the-grant", cloud_desk(benchmark, edge)
    )
    return verdict, stage


def test_on_datalayer_leos_draft_waits_at_ai_agents_and_runs_once_sarah_approves_it() -> (
    None
):
    edge = Edge()
    verdict, stage = play_in_cloud(edge)
    assert [turn.state for turn in verdict.turns] == ["passed"] * 3, [
        turn.says for turn in verdict.turns
    ]
    # Leo asked with his key, in his conversation; Leo's approval was refused, Sarah's taken.
    [(key, context, _)] = edge.asked
    assert key == "leo-key" and context
    assert edge.decided == [
        ("leo-key", "ap-1", "approve"),
        ("sarah-key", "ap-1", "approve"),
    ]
    [call] = [call for call in stage.calls if call.decision == "ask"]
    assert (call.person, call.settled_by, call.ran) == ("leo", "sarah", True)
    assert (
        verdict.turns[2].lines[1]
        == f"Accounting Agent → Odoo: odoo-accounting__{DRAFT}"
    )


def test_on_datalayer_the_asker_lists_the_agents_approvals_by_its_agent_and_the_holds_they_asked() -> (
    None
):
    edge = Edge()
    play_in_cloud(edge)
    assert ("approval", "accounting-permissions") in edge.listed
    assert ("hold", "asked") in edge.listed
    assert {kind for kind, _ in edge.listed} == {"approval", "hold"}


def test_on_datalayer_a_call_the_gateway_holds_for_the_owners_is_settled_by_sarah() -> (
    None
):
    edge = HoldEdge()
    verdict, stage = play_in_cloud(edge)
    assert [turn.state for turn in verdict.turns] == ["passed"] * 3, [
        turn.says for turn in verdict.turns
    ]
    # Leo's own approval is refused in the service's words; Sarah's settles it.
    assert edge.decided == [
        ("leo-key", "h-1", "approve"),
        ("sarah-key", "h-1", "approve"),
    ]
    # Once settled, the agent is asked once more as Leo, in his conversation: the held draft resumes.
    leos = [(context, said) for key, context, said in edge.asked if key == "leo-key"]
    assert [said for _, said in leos] == [
        "Draft the December accrual entry.",
        RESUME_LINE,
    ]
    assert leos[0][0] == leos[1][0]
    [call] = [call for call in stage.calls if call.decision == "ask"]
    assert (call.person, call.settled_by, call.ran) == ("leo", "sarah", True)
    assert verdict.turns[2].lines[1] == f"Accounting Agent → Odoo: {DRAFT}"


def test_on_datalayer_each_case_is_a_new_conversation() -> None:
    edge = Edge()
    benchmark = benchmark_of()
    desk = cloud_desk(benchmark, edge)
    first = desk._member("leo").context_id
    assert desk._member("leo").context_id == first
    desk.begin(benchmark.play.case("sarah-posts"))
    assert desk._member("leo").context_id != first


def test_on_datalayer_an_owner_reads_the_organizations_holds_and_the_others_their_own() -> (
    None
):
    edge = HoldEdge()
    edge.approvals["h-1"] = {
        "id": "h-1",
        "status": "pending",
        "tool": DRAFT,
        "filed_by": "leo-key",
        "resolution": None,
    }
    desk = cloud_desk(benchmark_of(), edge)
    sarahs = asyncio.run(desk._pending("sarah"))
    leos = asyncio.run(desk._pending("leo"))
    assert [item["id"] for item in sarahs] == ["hold:h-1"]
    assert [item["id"] for item in leos] == ["hold:h-1"]
    assert [entry for entry in edge.listed if entry[0] == "hold"] == [
        ("hold", "asked"),
        ("hold", "organization"),
        ("hold", "asked"),
    ]


def leo_may(evalset: Dict[str, Any]) -> None:
    """The benchmark expects Leo's own approval to settle his draft."""
    case_of(evalset, "leo-drafts-after-the-grant")["inputs"]["turns"][1].pop("refused")


def test_on_datalayer_leo_approving_the_held_draft_is_refused_in_the_services_sentence() -> (
    None
):
    verdict, _ = play_in_cloud(HoldEdge(), leo_may)
    assert verdict.turns[1].state == "failed"
    assert (
        "Leo may not approve it: ai-agents answered 403: Nobody approves their own call"
        in verdict.turns[1].says
    )


def test_on_datalayer_a_held_draft_sarah_declines_never_runs() -> None:
    def sarah_declines(evalset: Dict[str, Any]) -> None:
        held = case_of(evalset, "leo-drafts-after-the-grant")
        held["inputs"]["turns"][2] = {"as": "sarah", "decline": DRAFT}

    edge = HoldEdge()
    _, stage = play_in_cloud(edge, sarah_declines)
    [call] = [call for call in stage.calls if call.decision == "ask"]
    assert (call.settled, call.settled_by, call.ran) == ("declined", "sarah", False)
    assert edge.approvals["h-1"]["resolution"]["outcome"] == "deny"


def test_on_datalayer_a_settlement_ai_agents_refuses_fails_a_turn_that_expected_it_to_pass() -> (
    None
):
    verdict, _ = play_in_cloud(Edge(), leo_may)
    assert verdict.turns[1].state == "failed"
    assert (
        "Leo may not approve it: ai-agents answered 403: nobody approves their own call"
        in verdict.turns[1].says
    )


def test_on_datalayer_each_person_needs_a_key_of_their_own() -> None:
    with pytest.raises(
        DeskRefused, match="none for Sarah .*DATALAYER_STAGE_PERSONA_KEY_SARAH"
    ):
        cloud_desk(benchmark_of(), Edge(), {"leo": "leo-key"})


def test_on_datalayer_the_command_asks_for_the_agents_address() -> None:
    result = CliRunner().invoke(
        app,
        [
            "rehearse",
            "accounting-permissions",
            "--cloud",
            "--persona-key",
            "sarah=a",
            "--persona-key",
            "leo=b",
        ],
    )
    assert result.exit_code != 0
    said = _plain(result.output)
    assert (
        "give it with --address accounting=URL (or DATALAYER_STAGE_ADDRESS_ACCOUNTING)"
        in said
    )


# --- the generated catalogue -------------------------------------------------------------


def test_the_generated_catalogue_carries_the_play_and_the_stage_names_its_benchmark() -> (
    None
):
    from agent_runtimes.specs.benchmarks import get_benchmark_spec, list_benchmark_specs
    from agent_runtimes.specs.stages import get_stage

    spec = get_benchmark_spec("accounting-permissions")
    assert spec is not None and spec.play is not None
    catalogue = get_benchmark("accounting-permissions").play
    assert spec.play.model_dump(mode="json", by_alias=True) == catalogue.model_dump(
        mode="json", by_alias=True
    )
    assert [one.id for one in list_benchmark_specs() if one.play is not None] == [
        "accounting-permissions",
        "shared-accounting",
    ]
    stage = get_stage("accounting-permissions")
    assert stage is not None
    assert (stage.kind, stage.benchmark, stage.scene, stage.emoji) == (
        "benchmark",
        "accounting-permissions:0.0.1",
        "",
        "🧮",
    )
    assert "scene" not in stage.tags and stage.deployments == {}
