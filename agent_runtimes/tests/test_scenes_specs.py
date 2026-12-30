# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Scenes: the catalogue generated from agentspecs.

A scene stages a team; the generated catalogue carries it with its cast
resolved, its entry said, what each beat shows, and what it needs set up.
"""

import pytest

from agent_runtimes.specs.scenes import (
    SCENE_CATALOGUE,
    get_scene_spec,
    list_scene_specs,
    scenes_staging,
)
from agent_runtimes.specs.teams import get_team_spec
from agent_runtimes.types import SceneSpec

#: The four scenes of the home page: the entry, the members on a runtime.
HOME_SCENES = {
    "sales-and-accounting": ("sales", ["accounting"]),
    "month-end-close": ("month-end-close", ["month-end-close"]),
    "crop-monitoring": ("crop-monitoring", ["crop-monitoring"]),
    "disaster-assessment": (
        "event-response",
        ["disaster-assessment", "change-detection"],
    ),
}


#: The demo stages: the home page's four, and a native agent behind the Shield.
DEMO_SCENES = (*HOME_SCENES, "coding-agent-behind-the-shield", "buy-from-a-shop")

#: The Personal Agent Protocol's Stages, scripted.
PAP_STAGES = (
    "poppy-a-person-and-a-company",
    "poppy-approve-once",
    "poppy-your-application-a-company",
    "poppy-two-companies",
)
#: The other protocols' Stages, scripted.
PROTOCOL_STAGES = ("ucp-a-purchase-approved", "pact-a-personal-agent-at-a-business")
#: The markets' Stages, scripted.
MARKET_STAGES = ("security-operations-audit",)
#: The market stages of the home page: live, shared, played continuously.
LIVE_STAGES = (
    "ai-cloud-operations",
    "ai-accounting-operations",
    "collaborative-data-analysis",
)


def test_the_catalogue_holds_the_four_scenes_with_their_faces() -> None:
    assert set(SCENE_CATALOGUE) == set(DEMO_SCENES) | set(PAP_STAGES) | set(
        PROTOCOL_STAGES
    ) | set(MARKET_STAGES) | set(LIVE_STAGES)
    faces = [scene.emoji for scene in SCENE_CATALOGUE.values()]
    assert len(set(faces)) == len(faces) and "👀" not in faces
    for scene in SCENE_CATALOGUE.values():
        assert isinstance(scene, SceneSpec) and scene.schema_ == "agent.scene/v1"
        assert scene.name and scene.description and scene.icon
        assert scene.emoji not in {member.persona.face for member in scene.cast}


def test_a_scene_is_found_by_id_or_reference() -> None:
    assert get_scene_spec("month-end-close:0.0.1") is SCENE_CATALOGUE["month-end-close"]
    assert get_scene_spec("nope") is None
    assert [scene.id for scene in list_scene_specs("odoo")] == [
        "month-end-close",
        "sales-and-accounting",
    ]
    assert [scene.id for scene in scenes_staging("disaster-assessment:0.0.1")] == [
        "disaster-assessment"
    ]


def test_the_cast_arrives_resolved_from_the_team() -> None:
    for scene_id, (entry, on_runtime) in HOME_SCENES.items():
        scene = SCENE_CATALOGUE[scene_id]
        team = get_team_spec(scene.team)
        assert team is not None and scene.entry == entry, scene_id
        assert [member.member for member in scene.cast] == [
            agent.id for agent in team.agents
        ]
        for member in scene.cast:
            assert member.agent and member.persona.name and member.persona.face, (
                scene_id,
                member.member,
            )
            assert member.runs_in in ("browser", "runtime") and member.brief, scene_id
        assert list(scene.deployment.addresses) == on_runtime, scene_id
        assert all(
            variable.endswith("_A2A_URL")
            for variable in scene.deployment.addresses.values()
        )


def test_the_pap_stages_arrive_scripted_with_their_actors_and_lines() -> None:
    for scene_id in PAP_STAGES:
        scene = SCENE_CATALOGUE[scene_id]
        assert scene.kind == "scripted" and not scene.team and not scene.cast, scene_id
        assert scene.actors and scene.lines and scene.live, scene_id
        ids = {actor.id for actor in scene.actors}
        assert all(line.from_ in ids for line in scene.lines), scene_id
        assert any(line.turn for line in scene.lines), scene_id


def test_each_beat_says_its_cue_its_moves_and_what_it_shows() -> None:
    for scene in (
        scene
        for scene in SCENE_CATALOGUE.values()
        if scene.kind == "team" and scene.id not in LIVE_STAGES
    ):
        # The home page's scenes play four beats; buying from a shop three; the native agent two.
        beats = (
            4 if scene.id in HOME_SCENES else 3 if scene.id == "buy-from-a-shop" else 2
        )
        assert len(scene.script) == beats, scene.id
        for beat in scene.script:
            assert beat.cue.say and beat.moves and beat.expect and beat.shows, (
                scene.id,
                beat.id,
            )
            assert any(move.who == scene.entry and not move.asks for move in beat.moves)
        assert [item.beat for item in scene.rehearsal.beats] == [
            beat.id for beat in scene.script
        ]
        assert (
            scene.audience.who == "visitors" and scene.stage.opens_first == scene.entry
        )


def test_the_demo_stages_say_the_hero_backdrop_and_the_others_the_studio() -> None:
    for scene in SCENE_CATALOGUE.values():
        wanted = (
            "hero"
            if scene.id in DEMO_SCENES
            else "minimal"
            if scene.id in LIVE_STAGES
            else "studio"
        )
        assert scene.stage.backdrop == wanted, scene.id


def test_the_live_stages_arrive_with_props_icons_memory_and_episodes() -> None:
    """Each beat is cued by an event and answered by the main actor, who alone remembers."""
    for scene_id in LIVE_STAGES:
        scene = SCENE_CATALOGUE[scene_id]
        assert scene.episode is not None and scene.episode.length_s > 0, scene_id
        assert scene.stage.panels == ["messages", "memory"], scene_id
        assert scene.setting.props, scene_id
        assert all(member.persona.icon for member in scene.cast), scene_id
        assert all(m.persona.group and m.persona.color for m in scene.cast), scene_id
        assert [m.member for m in scene.cast if m.memory is not None] == [scene.entry]
        for beat in scene.script:
            assert beat.cue.event and beat.moves and beat.expect and beat.shows
            assert any(move.who == scene.entry and not move.asks for move in beat.moves)
            for move in beat.moves:
                if move.over in ("http", "ucp"):
                    assert (
                        move.request is not None and move.skill and move.expect_outcome
                    )
        assert scene.setup == [], scene_id


def test_ai_cloud_operations_plays_security_then_cost_control_and_holds_what_touches_the_bill() -> (
    None
):
    from agent_runtimes.agent.scenes.live.plan import stage_plan_of
    from agent_runtimes.agent.scenes.live.serve import scene_of

    scene = SCENE_CATALOGUE["ai-cloud-operations"]
    assert scene.name == "AI Cloud Operations" and scene.entry == "soc-lead"
    cast = {member.member: member for member in scene.cast}
    assert (cast["soc-lead"].persona.name, cast["soc-lead"].agent) == (
        "Cloud Ops Lead",
        "secops-soc-lead:0.0.1",
    )
    assert (
        cast["cost-analyst"].persona.name,
        cast["cost-analyst"].persona.group,
        cast["cost-analyst"].agent,
    ) == ("Cost Analyst", "Cost control", "finops-cost-analyst:0.0.1")
    # The stage plays it as two episodes, in turn, each with its own beats.
    with pytest.raises(SystemExit, match="No scene nowhere in the catalogue"):
        scene_of("nowhere")
    plan = stage_plan_of(scene_of(scene.id))
    assert [(name, [beat.id for beat in beats]) for name, beats in plan.episodes] == [
        (
            "Security",
            ["recon", "stolen-keys", "escalation", "exfiltration", "briefing"],
        ),
        ("Cost control", ["spend", "idle-workers", "oversized-database", "approval"]),
    ]
    assert plan.episode_title("Cost control") == "AI Cloud Operations: Cost control"
    # The Cost Analyst owns its props: it calls with the account's own key, as the defenders do.
    analyst = plan.actor("cost-analyst")
    assert analyst.id in plan.guards and analyst.talks_to == ("soc-lead",)
    assert [skill.id for skill in analyst.skills] == ["aws-cost-control"]
    # It alone calls in the cost control episode: six reads, then three changes, each held;
    # every call is one its skill emits and reaches the prop the script names.
    cost = [move for beat in plan.episodes[1][1] for move in beat.moves if move.method]
    assert {move.who for move in cost} == {"cost-analyst"}
    assert [(move.target, move.expect_outcome) for move in cost] == [
        ("ce:GetCostAndUsage", "ok"),
        ("budgets:DescribeBudgets:monthly", "ok"),
        ("ce:GetAnomalies", "ok"),
        ("cloudwatch:GetMetricStatistics:batch-fleet", "ok"),
        ("ce:GetRightsizingRecommendation", "ok"),
        ("cloudwatch:GetMetricStatistics:orders", "ok"),
        ("ec2:StopInstances:batch-fleet", "held"),
        ("rds:ModifyDBInstance:orders", "held"),
        ("budgets:CreateNotification:monthly", "held"),
    ]
    for move in cost:
        assert analyst.skill(move.skill).emit_for(move.method, [move.target])
        assert [prop.id for prop in plan.props_hit([move.target])] == [move.asks]
    # Nothing is held in the security episode.
    assert not any(
        move.expect_outcome == "held"
        for beat in plan.episodes[0][1]
        for move in beat.moves
    )


def test_what_a_scene_needs_arrives_as_setup() -> None:
    # Folded into its agent, which is enabled.
    assert SCENE_CATALOGUE["crop-monitoring"].setup == []
    # odoo-accounting is enabled: it is no setup step.
    assert not any(
        "odoo-accounting" in step
        for step in SCENE_CATALOGUE["sales-and-accounting"].setup
    )


def test_every_icon_a_scene_draws_has_a_loader_unless_it_is_pending() -> None:
    import re
    from pathlib import Path

    loaders = (
        Path(__file__).resolve().parents[2]
        / "src/components/teams/live/stageIconLoaders.generated.ts"
    ).read_text()
    loaded = set(re.findall(r"^  (\w+): \(\) =>", loaders, re.MULTILINE))
    drawn = {
        m.persona.icon
        for s in SCENE_CATALOGUE.values()
        for m in s.cast
        if m.persona.icon
    }
    drawn |= {p.icon for s in SCENE_CATALOGUE.values() for p in s.setting.props}
    # The ones icons-react does not export yet (`PENDING_ICONS` of the codegen) are left out.
    pending = {"AwsAmazonApiGatewayIcon", "AwsAwsCloudtrailIcon"}
    assert loaded <= drawn and drawn - loaded <= pending


def test_each_market_stage_starts_its_four_tabs_on_an_item_of_its_market() -> None:
    """One definition, the scene's `memory.initial`: the plan serves it, the catalogue carries it."""
    import json

    import nbformat

    from agent_runtimes.agent.scenes.live.plan import stage_plan_of
    from agent_runtimes.agent.scenes.live.serve import scene_of

    said = {
        "ai-cloud-operations": ("11,100 USD", "111122223333"),
        "ai-accounting-operations": ("25,000 EUR", "1,000 EUR"),
        "collaborative-data-analysis": ("new onboarding", "activation"),
    }
    for scene_id, words in said.items():
        keeper = stage_plan_of(scene_of(scene_id)).keeper
        assert keeper is not None
        initial = keeper.memory_initial
        assert sorted(item["kind"] for item in initial) == [
            "deck",
            "document",
            "notebook",
            "spreadsheet",
        ], scene_id
        assert set(keeper.memory_kinds) == {item["kind"] for item in initial}
        text = json.dumps(list(initial))
        # Small: the four together are read in one glance, and weigh a few kilobytes.
        assert len(text) < 8192, scene_id
        for word in words:
            assert word in text, (scene_id, word)
        notebook = next(item for item in initial if item["kind"] == "notebook")
        nbformat.validate(nbformat.from_dict(notebook["content"]))
        # The generated catalogue carries them as the scene writes them.
        member = next(m for m in SCENE_CATALOGUE[scene_id].cast if m.memory is not None)
        assert member.memory is not None
        assert [item.id for item in member.memory.initial] == [
            item["id"] for item in initial
        ]
    # A scene that says none starts on an empty memory.
    others = [
        member
        for scene_id, scene in SCENE_CATALOGUE.items()
        if scene_id not in said
        for member in scene.cast
        if member.memory is not None
    ]
    assert all(
        member.memory is not None and member.memory.initial == [] for member in others
    )
