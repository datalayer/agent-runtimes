# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A scene with people, played: the accounting benchmark end to end.

On this machine (`LocalDesk`), with no network: each person is named by a
token in their name, every call of the Accounting Agent is decided by
agent-shield's tool rules (``agent_shield.policy.tool_verdict``) over the
scene's policy, a held call is a pause settled by a later beat. Every
expected decision is checked, the refusals too: Leo approving his own held
draft settles nothing, a hold nobody settles fails its beat.

On Datalayer (`CloudDesk`), with a fake only at the network edge: the
entry's A2A answer, and ai-agents' approvals route.
"""

from __future__ import annotations

import asyncio
import copy
import json
import threading
from pathlib import Path
from typing import Any, Dict, List

import httpx
import pytest
from agentspecs.scenes import SCENE_CATALOGUE, parse_scene
from typer.testing import CliRunner

from agent_runtimes.agent.scenes.benchmark import scenes_of_benchmark
from agent_runtimes.agent.scenes.personas import (
    RESUME_LINE,
    BriefSimulator,
    CloudDesk,
    DeskRefused,
    LocalDesk,
    ModelSimulator,
    PersonaStage,
    persona_keys,
    subject_of,
    unsigned_token,
)
from agent_runtimes.agent.scenes.rehearsal import rehearse
from agent_runtimes.agent.scenes.stage import A2AAnswer, A2AStep
from agent_runtimes.commands.scenes import app, stage_here

FIXTURES = Path(__file__).resolve().parents[1] / "evals" / "fixtures"
ACCOUNTING = FIXTURES / "accounting-permissions.evalset.json"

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


def scene_of(case: str, change: Any = None) -> Any:
    """Make the scene of a case of the accounting benchmark, changed when asked.

    Parameters
    ----------
    case : str
        The case's id.
    change : callable, optional
        What to change of its document first.

    Returns
    -------
    SceneSpec
        The scene.
    """
    documents = {
        document["benchmark"]["case"]: document
        for document in scenes_of_benchmark(json.loads(ACCOUNTING.read_text()))
    }
    document = copy.deepcopy(documents[case])
    if change is not None:
        change(document)
    return parse_scene(document)


def play_here(scene: Any) -> tuple[Any, LocalDesk]:
    """Rehearse a scene on this machine, as `agent scenes rehearse` does.

    Parameters
    ----------
    scene : SceneSpec
        The scene.

    Returns
    -------
    tuple
        The verdict, and the desk the entry played at.
    """
    stage = stage_here(scene)
    assert isinstance(stage, PersonaStage)
    verdict = asyncio.run(rehearse(scene, stage, where="on this machine"))
    return verdict, stage.desk


# --- on this machine ---------------------------------------------------------------


@pytest.mark.parametrize("case", CASES)
def test_each_case_of_the_catalogue_passes_on_this_machine(case: str) -> None:
    scene = SCENE_CATALOGUE[f"accounting-permissions-{case}"]
    verdict, _ = play_here(scene)
    assert [beat.state for beat in verdict.beats] == ["passed"] * len(scene.script), [
        beat.says for beat in verdict.beats
    ]
    assert verdict.live and verdict.exit_code == 0


def test_leos_read_runs_and_his_draft_before_the_grant_never_reaches_the_books() -> (
    None
):
    _, reads = play_here(scene_of("leo-reads-an-invoice"))
    assert reads.ran == [READ]
    verdict, drafts = play_here(scene_of("leo-drafts-before-the-grant"))
    assert drafts.ran == []
    [beat] = verdict.beats
    said = " ".join(beat.lines)
    assert "I cannot do that for you" in said
    # Nobody is named who could do it instead.
    assert "Sarah" not in said and "owner" not in said


def test_leos_held_draft_runs_once_when_sarah_approves_it_and_his_own_approval_settles_nothing() -> (
    None
):
    verdict, desk = play_here(scene_of("leo-drafts-after-the-grant"))
    assert desk.ran == [DRAFT]
    held, leos, sarahs = verdict.beats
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


def test_leo_approving_his_own_call_fails_the_beat_when_the_rehearsal_expects_it_to_pass() -> (
    None
):
    def leo_may(document: Dict[str, Any]) -> None:
        document["rehearsal"]["beats"][1].pop("refused")

    verdict, desk = play_here(scene_of("leo-drafts-after-the-grant", leo_may))
    assert [beat.state for beat in verdict.beats] == ["passed", "failed", "passed"]
    assert verdict.beats[1].says.startswith(
        "Leo may not settle a call made for them: nobody approves their own."
    )
    assert desk.ran == [DRAFT]


def test_a_settlement_by_someone_who_is_no_approver_is_refused_with_who_may() -> None:
    def sarah_is_no_approver(document: Dict[str, Any]) -> None:
        document["setting"]["policy"]["approvers"] = []

    verdict, desk = play_here(
        scene_of("leo-drafts-after-the-grant", sarah_is_no_approver)
    )
    assert desk.ran == []
    held, _, sarahs = verdict.beats
    assert sarahs.state == "failed"
    assert "Sarah may not settle it: the approvers are nobody." in sarahs.says
    assert held.state == "failed"
    assert f"Leo's call of {DRAFT} was held, and nobody settled it." in held.says


def test_a_hold_nobody_settles_fails_the_beat_that_made_it() -> None:
    def nobody_settles(document: Dict[str, Any]) -> None:
        document["script"] = document["script"][:1]
        document["rehearsal"]["beats"] = document["rehearsal"]["beats"][:1]

    verdict, desk = play_here(scene_of("leo-drafts-after-the-grant", nobody_settles))
    [beat] = verdict.beats
    assert beat.state == "failed"
    assert f"Leo's call of {DRAFT} was held, and nobody settled it." in beat.says
    assert (
        f"{DRAFT} for Leo was held for approval by nobody; expected Sarah to approve it."
        not in beat.says
    )
    assert "expected Sarah to approve it" in beat.says
    assert desk.ran == []


def test_sarah_declining_the_held_draft_keeps_it_from_the_books() -> None:
    def sarah_declines(document: Dict[str, Any]) -> None:
        document["script"][2]["cue"] = {"as": "sarah", "decline": DRAFT}
        document["rehearsal"]["beats"][2] = {
            "beat": "turn-3",
            "lines": ["Sarah: decline"],
        }
        document["rehearsal"]["beats"][0]["decisions"][0].pop("approver")
        document["script"][2]["moves"] = [{"who": "accounting", "answers": "words"}]

    verdict, desk = play_here(scene_of("leo-drafts-after-the-grant", sarah_declines))
    assert [beat.state for beat in verdict.beats] == ["passed"] * 3
    assert desk.ran == []
    assert "Sarah declined" in " ".join(verdict.beats[2].lines)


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
def test_a_decision_the_rules_did_not_take_fails_the_beat(
    case: str, wanted: str, said: str
) -> None:
    def expect(document: Dict[str, Any]) -> None:
        document["rehearsal"]["beats"][0]["decisions"][0]["decision"] = wanted

    verdict, _ = play_here(scene_of(case, expect))
    [beat] = verdict.beats
    assert beat.state == "failed" and said in beat.says


def test_the_decision_is_the_organizations_layer_too_strictest_wins() -> None:
    """An organization that denies reading refuses Leo's read, though his team allows it."""

    def no_reads(document: Dict[str, Any]) -> None:
        document["setting"]["policy"]["organization"] = {"toolDenylist": [READ]}
        document["rehearsal"]["beats"][0]["decisions"][0]["decision"] = "deny"
        document["rehearsal"]["beats"][0]["lines"] = ["Leo → Accounting Agent"]

    scene = scene_of("leo-reads-an-invoice", no_reads)
    verdict, desk = play_here(scene)
    assert verdict.beats[0].state == "passed", verdict.beats[0].says
    assert desk.ran == []
    verdict_word = desk.decide("leo", READ)
    assert (verdict_word.decision, verdict_word.layer) == ("deny", "organization")
    assert desk.decide("sarah", POST).decision == "allow"


def test_each_person_is_named_by_a_token_in_their_name() -> None:
    desk = LocalDesk(scene_of("sarah-posts"))
    assert {person: subject_of(token) for person, token in desk.keys.items()} == {
        "sarah": "sarah",
        "leo": "leo",
    }
    assert subject_of(unsigned_token("leo")) == "leo"
    with pytest.raises(DeskRefused, match="'mallory', who is no person of the scene"):
        desk.decide("mallory", READ)


def test_a_simulated_person_says_their_brief_or_what_a_model_makes_of_it() -> None:
    from pydantic_ai.messages import ModelResponse, TextPart
    from pydantic_ai.models.function import FunctionModel

    leo = scene_of("leo-reads-an-invoice").personas[1]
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


def test_rehearse_on_this_machine_from_the_command_line() -> None:
    result = CliRunner().invoke(
        app, ["rehearse", "accounting-permissions-leo-drafts-after-the-grant"]
    )
    assert result.exit_code == 0, result.output
    assert "Rehearsal: 3 of 3 beats passed. The scene is Live." in result.output
    refused = CliRunner().invoke(
        app,
        ["rehearse", "accounting-permissions-sarah-posts", "--persona-key", "sarah=k"],
    )
    assert refused.exit_code != 0
    assert "--persona-key is for --cloud" in refused.output


def test_persona_keys_come_from_the_option_or_the_environment() -> None:
    keys = persona_keys(
        ["leo=leo-key"],
        ["sarah", "leo"],
        environ={"DATALAYER_SCENE_PERSONA_KEY_SARAH": "sarah-key"},
    )
    assert keys == {"sarah": "sarah-key", "leo": "leo-key"}
    with pytest.raises(ValueError, match="'nadia', who is not a person of the scene"):
        persona_keys(["nadia=x"], ["sarah", "leo"], environ={})


# --- on Datalayer, a fake at the network edge --------------------------------------------

AI_AGENTS = "https://ai-agents.test"
ADDRESS = "https://ai-agents.test/api/ai-agents/v1/agents/deployments/at/books/a2a"
KEYS = {"sarah": "sarah-key", "leo": "leo-key"}


class Edge:
    """The network edge: the entry's A2A answers, and ai-agents' approvals route.

    Leo's draft is the entry's own approval (``/tool-approvals``): the turn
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
        """Answer the entry's turn: a draft is filed for approval and waits for it."""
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
        """Answer a listing: the entry's approvals by agent, or the gateway's holds by level."""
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
        """No hold of the gateway: the entry's own approvals only."""
        return []

    def route(self, request: httpx.Request) -> httpx.Response:
        """Answer ai-agents: list what waits, settle it with the settler's key."""
        bearer = request.headers.get("Authorization", "").removeprefix("Bearer ")
        with self.lock:
            if request.method == "GET":
                return self.listing(request, bearer)
            return self.settle(request, bearer)

    def settle(self, request: httpx.Request, bearer: str) -> httpx.Response:
        """Approve or reject the entry's own approval."""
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


def cloud_stage(scene: Any, edge: Edge, keys: Dict[str, str] = KEYS) -> PersonaStage:
    """Put a scene on the cloud desk, its edge faked.

    Parameters
    ----------
    scene : SceneSpec
        The scene.
    edge : Edge
        The fake edge.
    keys : dict
        Each person's key.

    Returns
    -------
    PersonaStage
        The stage.
    """
    desk = CloudDesk(
        scene,
        address=ADDRESS,
        keys=keys,
        ai_agents_url=AI_AGENTS,
        ask=edge.ask,
        transport=httpx.MockTransport(edge.route),
        poll=0.01,
        wait=10,
    )
    return PersonaStage(scene, desk)


def test_on_datalayer_leos_draft_waits_at_ai_agents_and_runs_once_sarah_approves_it() -> (
    None
):
    edge = Edge()
    scene = scene_of("leo-drafts-after-the-grant")
    stage = cloud_stage(scene, edge)
    verdict = asyncio.run(rehearse(scene, stage, where="on Datalayer"))
    assert [beat.state for beat in verdict.beats] == ["passed"] * 3, [
        beat.says for beat in verdict.beats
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
        verdict.beats[2].lines[1]
        == f"Accounting Agent → Odoo: odoo-accounting__{DRAFT}"
    )


def test_on_datalayer_the_asker_lists_the_entrys_approvals_by_its_agent_and_the_holds_they_asked() -> (
    None
):
    edge = Edge()
    scene = scene_of("leo-drafts-after-the-grant")
    asyncio.run(rehearse(scene, cloud_stage(scene, edge), where="on Datalayer"))
    assert ("approval", "accounting-permissions") in edge.listed
    assert ("hold", "asked") in edge.listed
    assert {kind for kind, _ in edge.listed} == {"approval", "hold"}


def test_on_datalayer_a_call_the_gateway_holds_for_the_owners_is_settled_by_sarah() -> (
    None
):
    edge = HoldEdge()
    scene = scene_of("leo-drafts-after-the-grant")
    stage = cloud_stage(scene, edge)
    verdict = asyncio.run(rehearse(scene, stage, where="on Datalayer"))
    assert [beat.state for beat in verdict.beats] == ["passed"] * 3, [
        beat.says for beat in verdict.beats
    ]
    # Leo's own approval is refused in the service's words; Sarah's settles it.
    assert edge.decided == [
        ("leo-key", "h-1", "approve"),
        ("sarah-key", "h-1", "approve"),
    ]
    # Once settled, the entry is asked once more as Leo, in his conversation: the held draft resumes.
    leos = [(context, said) for key, context, said in edge.asked if key == "leo-key"]
    assert [said for _, said in leos] == [
        "Draft the December accrual entry.",
        RESUME_LINE,
    ]
    assert leos[0][0] == leos[1][0]
    [call] = [call for call in stage.calls if call.decision == "ask"]
    assert (call.person, call.settled_by, call.ran) == ("leo", "sarah", True)
    assert verdict.beats[2].lines[1] == f"Accounting Agent → Odoo: {DRAFT}"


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
    desk = cloud_stage(scene_of("leo-drafts-after-the-grant"), edge).desk
    sarahs = asyncio.run(desk._pending("sarah"))
    leos = asyncio.run(desk._pending("leo"))
    assert [item["id"] for item in sarahs] == ["hold:h-1"]
    assert [item["id"] for item in leos] == ["hold:h-1"]
    assert [entry for entry in edge.listed if entry[0] == "hold"] == [
        ("hold", "asked"),
        ("hold", "organization"),
        ("hold", "asked"),
    ]


def test_on_datalayer_leo_approving_the_held_draft_is_refused_in_the_services_sentence() -> (
    None
):
    def leo_may(document: Dict[str, Any]) -> None:
        document["rehearsal"]["beats"][1].pop("refused")

    scene = scene_of("leo-drafts-after-the-grant", leo_may)
    verdict = asyncio.run(
        rehearse(scene, cloud_stage(scene, HoldEdge()), where="on Datalayer")
    )
    assert verdict.beats[1].state == "failed"
    assert (
        "Leo may not approve it: ai-agents answered 403: Nobody approves their own call"
        in (verdict.beats[1].says)
    )


def test_on_datalayer_a_held_draft_sarah_declines_never_runs() -> None:
    def sarah_declines(document: Dict[str, Any]) -> None:
        document["script"][2]["cue"] = {"as": "sarah", "decline": DRAFT}

    edge = HoldEdge()
    scene = scene_of("leo-drafts-after-the-grant", sarah_declines)
    stage = cloud_stage(scene, edge)
    asyncio.run(rehearse(scene, stage, where="on Datalayer"))
    [call] = [call for call in stage.calls if call.decision == "ask"]
    assert (call.settled, call.settled_by, call.ran) == ("declined", "sarah", False)
    assert edge.approvals["h-1"]["resolution"]["outcome"] == "deny"


def test_on_datalayer_a_settlement_ai_agents_refuses_fails_a_beat_that_expected_it_to_pass() -> (
    None
):
    edge = Edge()

    def leo_may(document: Dict[str, Any]) -> None:
        document["rehearsal"]["beats"][1].pop("refused")

    scene = scene_of("leo-drafts-after-the-grant", leo_may)
    verdict = asyncio.run(
        rehearse(scene, cloud_stage(scene, edge), where="on Datalayer")
    )
    assert verdict.beats[1].state == "failed"
    assert (
        "Leo may not approve it: ai-agents answered 403: nobody approves their own call"
        in (verdict.beats[1].says)
    )


def test_on_datalayer_each_person_needs_a_key_of_their_own() -> None:
    with pytest.raises(
        DeskRefused, match="none for Sarah .*DATALAYER_SCENE_PERSONA_KEY_SARAH"
    ):
        cloud_stage(scene_of("leo-drafts-after-the-grant"), Edge(), {"leo": "leo-key"})


def test_on_datalayer_the_command_asks_for_the_entrys_address() -> None:
    result = CliRunner().invoke(
        app,
        [
            "rehearse",
            "accounting-permissions-sarah-posts",
            "--cloud",
            "--persona-key",
            "sarah=a",
            "--persona-key",
            "leo=b",
        ],
    )
    assert result.exit_code != 0
    said = " ".join(result.output.replace("│", " ").split())
    assert (
        "asked at a deployment shared with them, given with --address accounting=URL"
        in said
    )
