# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The stage runner: actors asking each other over A2A on loopback, episodes back to back while watched, the spend limit."""

from __future__ import annotations

import asyncio
import dataclasses
import json
from types import SimpleNamespace

import pytest

from agent_runtimes.agent.scenes.live.plan import (
    StageBeat,
    StageMove,
    StageNotPlayable,
    stage_plan_of,
)
from agent_runtimes.agent.scenes.live.runner import StageRunner
from agent_runtimes.agent.scenes.live.spend import SpendMeter
from agent_runtimes.agent.scenes.live.tests.fakes import (
    meter,
    models,
    price,
    security_plan,
)

LEAD = [
    ("ask_guard", {"request": "Lock the customer bucket."}),
    (
        "memory_create",
        {"kind": "document", "title": "Incident report", "content": "# Bucket locked"},
    ),
    "The bucket is locked and the report is written.",
]
GUARD = [
    (
        "use_aws_policy_guard",
        {"method": "POST", "target": "s3:PutPublicAccessBlock:customer-data"},
    ),
    "Blocked public access on customer-data.",
]


def _events(runner: StageRunner) -> list:
    return [
        json.loads(f.decode().split("data: ", 1)[1]) for f in runner.stream.after(0)
    ]


def _kinds(runner: StageRunner) -> list:
    return [
        (e["type"], e.get("reason") or e.get("phase"))
        for e in _events(runner)
        if e["type"] in ("waiting", "episode")
    ]


async def _until(runner: StageRunner, seen) -> None:
    """Until the stream's events satisfy ``seen``, within 10 s."""
    for _ in range(1000):
        if seen(_kinds(runner)):
            return
        await asyncio.sleep(0.01)
    raise AssertionError(f"Not seen: {_kinds(runner)}")


def _two_beats() -> tuple:
    move = (StageMove(who="lead", asks="guard", over="a2a"),)
    return (
        StageBeat(id="b1", cue="Lock the customer bucket.", moves=move),
        StageBeat(id="b2", cue="Check it again.", moves=move),
    )


def _runner(**kwargs) -> StageRunner:
    plan = kwargs.pop("plan", None) or security_plan()
    return StageRunner(
        plan,
        meter=kwargs.pop("meter", None) or meter(),
        model_for=models({"lead": LEAD, "guard": GUARD}),
        price=price,
        **kwargs,
    )


@pytest.mark.asyncio
async def test_an_episode_plays_its_beat_through_actors_asking_each_other_over_a2a() -> (
    None
):
    runner = _runner()
    async with runner.serving():
        cost = await runner.play_episode()
    events = _events(runner)
    said = [
        (
            e["type"],
            e.get("from")
            or e.get("member")
            or e.get("id")
            or e.get("phase")
            or e.get("beat_id"),
        )
        for e in events
    ]
    assert said == [
        ("episode", "start"),
        ("beat", "b1"),
        ("message", "audience"),
        ("working", "lead"),
        ("message", "lead"),
        ("working", "guard"),
        ("action", "guard"),
        ("prop", "customer-data"),
        ("working", "guard"),
        ("message", "guard"),
        ("memory", events[10]["id"]),
        ("working", "lead"),
        ("message", "lead"),
        ("episode", "end"),
    ]
    asked, answered = events[4], events[9]
    assert (asked["to"], asked["over"], asked["text"]) == (
        "guard",
        "a2a",
        "Lock the customer bucket.",
    )
    assert (answered["to"], answered["in_reply_to"], answered["text"]) == (
        "lead",
        asked["id"],
        "Blocked public access on customer-data.",
    )
    # Each carries what went over A2A: the request sent, then the task it made.
    message = asked["a2a"]["params"]["message"]
    assert asked["a2a"]["method"] == "SendStreamingMessage"
    assert (message["role"], message["parts"]) == (
        "ROLE_USER",
        [{"text": "Lock the customer bucket."}],
    )
    task = answered["a2a"]["task"]
    assert task["id"] and task["contextId"] == message["contextId"]
    assert task["status"]["state"] in ("TASK_STATE_COMPLETED", "completed")
    assert "Blocked public access on customer-data." in json.dumps(task["artifacts"])
    assert events[12]["to"] == "audience" and "locked" in events[12]["text"]
    assert (events[6]["outcome"], events[7]["state"]) == ("protected", "protected")
    assert events[13]["beat_count"] == 1 and all(e["episode"] == 1 for e in events)
    assert runner.memory is not None
    read = runner.memory.read(events[10]["id"])
    assert read is not None and read["content"] == "# Bucket locked"
    # Lead: 3 requests; guard: 2; half a credit each.
    assert cost == pytest.approx(2.5)
    # The episode's A2A tasks are forgotten: the next starts from nothing.
    assert all(not app.task_manager.storage.tasks for app in runner.apps.values())


@pytest.mark.asyncio
async def test_the_next_episode_starts_afresh_and_beats_past_its_length_are_not_played() -> (
    None
):
    times = iter([0.0, 0.0, 100.0, 200.0, 300.0])
    beats = (
        StageBeat(
            id="b1", cue="Lock the customer bucket.", moves=(StageMove(who="lead"),)
        ),
        StageBeat(id="b2", cue="Write it up.", moves=(StageMove(who="lead"),)),
    )
    runner = _runner(
        plan=security_plan(length_s=50.0, beats=beats), clock=lambda: next(times)
    )
    async with runner.serving():
        await runner.play_episode()
        await runner.play_episode()
    events = _events(runner)
    ends = [e for e in events if e["type"] == "episode" and e["phase"] == "end"]
    assert [(e["episode"], e["beat_count"]) for e in ends] == [(1, 1), (2, 0)]
    second = [e for e in events if e["episode"] == 2]
    assert ("prop", "ok") in [(e["type"], e.get("state")) for e in second]
    assert runner.gate.states["customer-data"] == "ok"
    assert json.loads(runner.stream.snapshot())["memory"] == []


@pytest.mark.asyncio
async def test_a_scene_of_two_episodes_plays_them_in_turn_each_with_its_own_beats() -> (
    None
):
    beats = (
        StageBeat(
            id="b1",
            cue="Lock the customer bucket.",
            episode="Security",
            moves=(StageMove(who="lead"),),
        ),
        StageBeat(
            id="b2",
            cue="Read the spend.",
            episode="Cost control",
            moves=(StageMove(who="lead"),),
        ),
        StageBeat(
            id="b3",
            cue="Ask for the savings.",
            episode="Cost control",
            moves=(StageMove(who="lead"),),
        ),
    )
    plan = security_plan(beats=beats)
    assert [(name, [b.id for b in said]) for name, said in plan.episodes] == [
        ("Security", ["b1"]),
        ("Cost control", ["b2", "b3"]),
    ]
    runner = _runner(plan=plan)
    async with runner.serving():
        for _ in range(3):
            await runner.play_episode()
    events = _events(runner)
    starts = [e for e in events if e["type"] == "episode" and e["phase"] == "start"]
    assert [(e["episode"], e["title"], e["beat_count"]) for e in starts] == [
        (1, "AI Cloud Operations: Security", 1),
        (2, "AI Cloud Operations: Cost control", 2),
        (3, "AI Cloud Operations: Security", 1),
    ]
    played = [(e["episode"], e["beat_id"]) for e in events if e["type"] == "beat"]
    assert played == [(1, "b1"), (2, "b2"), (2, "b3"), (3, "b1")]
    # A scene whose beats name no episode plays them all as one, under its own title.
    whole = security_plan()
    assert [name for name, _ in whole.episodes] == [""]
    assert whole.episode_title("") == "AI Cloud Operations"
    # The beats of an episode follow each other.
    with pytest.raises(StageNotPlayable, match="Security is played in two parts"):
        security_plan(
            beats=(
                *beats,
                StageBeat(id="b4", cue="Again.", episode="Security"),
            )
        )


@pytest.mark.asyncio
async def test_watched_the_stage_plays_back_to_back_until_the_spend_ceiling_then_waits() -> (
    None
):
    stop = asyncio.Event()
    rested = []

    async def sleep(seconds: float) -> None:
        rested.append(seconds)
        stop.set()

    runner = _runner(meter=meter(limit=6.0))
    runner.stream.join()
    await asyncio.wait_for(runner.run(stop, sleep=sleep), 30)
    # One episode costs 2.5 credits: two fit under 6, a third would not.
    assert _kinds(runner) == [
        ("waiting", "warming up"),
        ("episode", "start"),
        ("episode", "end"),
        ("episode", "start"),
        ("episode", "end"),
        ("waiting", "spend limit"),
    ]
    assert runner.meter.model_credits == pytest.approx(5.0)
    assert rested and rested[0] == pytest.approx(runner.meter.seconds_to_reset())


@pytest.mark.asyncio
async def test_a_stage_already_over_its_limit_waits_before_any_episode() -> None:
    stop = asyncio.Event()

    async def sleep(seconds: float) -> None:
        stop.set()

    spent = meter(limit=1.0)
    spent.add(1.0)
    runner = _runner(meter=spent)
    runner.stream.join()
    await asyncio.wait_for(runner.run(stop, sleep=sleep), 30)
    assert [(e["type"], e.get("reason")) for e in _events(runner)] == [
        ("waiting", "spend limit")
    ]


def test_the_meter_is_a_ceiling_that_counts_the_computer_and_starts_afresh_each_day() -> (
    None
):
    clock = [0.0]
    spend = SpendMeter(limit_per_day=100.0, compute_per_hour=2.9, now=lambda: clock[0])
    assert spend.affords(99.9) and not spend.affords(100.0)
    clock[0] = 3600.0
    assert spend.spent() == pytest.approx(2.9)
    spend.add(96.0)
    assert spend.affords(1.0) and not spend.affords(1.2)
    clock[0] = 86400.0 + 10
    assert (
        spend.spent() == pytest.approx(2.9 * 10 / 3600)
        and spend.model_credits == 0
        and spend.affords(99.0)
    )


def test_a_plan_that_cannot_be_played_says_why() -> None:
    with pytest.raises(StageNotPlayable) as refused:
        security_plan(
            beats=(
                StageBeat(
                    id="b1",
                    cue="Go",
                    moves=(StageMove(who="ghost", expect_outcome="won"),),
                ),
            )
        )
    assert "ghost, who is not in the cast" in str(refused.value)
    assert "expects won, not an outcome" in str(refused.value)


def test_a_scene_is_read_into_a_plan_with_props_skills_memory_and_episode() -> None:
    skill = SimpleNamespace(
        id="aws-policy-guard",
        description="Harden",
        module="agent_runtimes.agent.scenes.live.worlds.aws",
        emits=[
            {
                "over": "http",
                "method": "POST",
                "target_pattern": "s3:PutPublicAccessBlock:*",
            }
        ],
    )
    agents = {
        "lead-agent": SimpleNamespace(
            model="bedrock:us.anthropic.claude-haiku-5-5", skills=[]
        ),
        "guard-agent": SimpleNamespace(
            model="bedrock:us.anthropic.claude-haiku-5-5",
            skills=["aws-policy-guard:0.0.1"],
        ),
    }
    cast = [
        SimpleNamespace(
            member="lead",
            agent="lead-agent:0.0.1",
            persona=SimpleNamespace(
                name="Cloud Ops Lead",
                face="🛡️",
                line="Runs the response",
                icon="ShieldIcon",
                group="Defenders",
            ),
            brief="Coordinates.",
            talks_to=[
                SimpleNamespace(member="guard", over=SimpleNamespace(value="a2a"))
            ],
            memory=SimpleNamespace(kinds=["document"]),
        ),
        SimpleNamespace(
            member="guard",
            agent="guard-agent",
            persona=SimpleNamespace(
                name="Policy Guard", face="", line="", icon="AwsIam", group="Defenders"
            ),
            brief="",
            talks_to=[],
            memory=None,
        ),
    ]
    scene = SimpleNamespace(
        id="security-operations",
        name="AI Cloud Operations",
        episode=SimpleNamespace(length_s=90, pause_s=0),
        stage=SimpleNamespace(
            positions={
                "lead": SimpleNamespace(x=0.9, y=0.5),
                "guard": SimpleNamespace(x=0.6, y=0.5),
                "customer-data": SimpleNamespace(x=0.3, y=0.5),
            }
        ),
        setting=SimpleNamespace(
            props=[
                SimpleNamespace(
                    id="customer-data",
                    kind="resource",
                    icon="AwsS3",
                    label="S3",
                    attached_to="guard",
                    details={"region": "eu-west-1"},
                    matches=["s3:*:customer-data*"],
                    state="ok",
                )
            ]
        ),
        script=[
            SimpleNamespace(
                id="b1",
                cue=SimpleNamespace(text="Lock it."),
                narration="The guard closes the bucket.",
                moves=[
                    SimpleNamespace(
                        who="guard",
                        asks="customer-data",
                        over="http",
                        request=SimpleNamespace(
                            method="POST",
                            target="s3:PutPublicAccessBlock:customer-data",
                        ),
                        skill="aws-policy-guard",
                        expect_outcome="protected",
                        what="public access blocked",
                    )
                ],
            )
        ],
        cast_of=lambda: cast,
        colors_of=lambda: {"lead": "indigo", "guard": "teal"},
        entry_of=lambda: "lead",
    )
    plan = stage_plan_of(
        scene, skill_of={"aws-policy-guard": skill}.get, agent_of=agents.get
    )
    assert (
        plan.actor("lead").icon == "ShieldIcon" and plan.actor("guard").icon == "AwsIam"
    )
    assert (plan.actor("lead").color, plan.actor("guard").group) == (
        "indigo",
        "Defenders",
    )
    assert plan.positions["customer-data"] == (0.3, 0.5)
    assert (
        plan.beats[0].openers == ("guard",)
        and plan.beats[0].narration == "The guard closes the bucket."
    )
    assert plan.actor("lead").talks_to == ("guard",)
    assert plan.keeper is not None and plan.keeper.id == "lead"
    assert (
        plan.actor("guard").skills[0].emits[0].target_pattern
        == "s3:PutPublicAccessBlock:*"
    )
    assert plan.actor("guard").skills[0].module.endswith("worlds.aws")
    assert (
        plan.beats[0].moves[0].expect_outcome == "protected"
        and plan.beats[0].moves[0].what == "public access blocked"
    )
    assert plan.guards == frozenset({"guard"}) and (plan.length_s, plan.pause_s) == (
        90.0,
        0.0,
    )
    scene.stage.positions.pop("customer-data")
    with pytest.raises(StageNotPlayable, match="customer-data unplaced"):
        stage_plan_of(
            scene, skill_of={"aws-policy-guard": skill}.get, agent_of=agents.get
        )
    cast[1].persona.icon = ""
    with pytest.raises(StageNotPlayable, match="Policy Guard has no icon"):
        stage_plan_of(
            scene, skill_of={"aws-policy-guard": skill}.get, agent_of=agents.get
        )
    scene.episode = None
    with pytest.raises(StageNotPlayable, match="has no episode"):
        stage_plan_of(
            scene, skill_of={"aws-policy-guard": skill}.get, agent_of=agents.get
        )


def test_each_opener_is_cued_and_every_actor_reads_its_part() -> None:
    from agent_runtimes.agent.scenes.live.runner import part_text

    beat = StageBeat(
        id="recon",
        cue="the episode starts",
        narration="Recon maps the account.",
        moves=(
            StageMove(
                who="intruder",
                method="GET",
                target="https://customer-data.s3.mock/",
                skill="aws-recon",
                what="whether the bucket answers (T1619)",
            ),
            StageMove(who="intruder", asks="guard", over="a2a", what="what it found"),
            StageMove(who="lead", asks="guard", over="a2a", what="lock the bucket"),
            StageMove(
                who="guard",
                method="POST",
                target="s3:PutPublicAccessBlock:customer-data",
                skill="aws-policy-guard",
            ),
            StageMove(who="lead", answers="file", what="the timeline"),
        ),
    )
    assert beat.openers == ("intruder", "lead")
    plan = security_plan(beats=(beat,))
    said = part_text(plan.actor("intruder"), beat)
    assert said.startswith("Now: the episode starts. Recon maps the account.")
    assert (
        "- GET https://customer-data.s3.mock/ with use_aws_recon: whether the bucket answers (T1619)"
        in said
    )
    assert "- ask guard over A2A: what it found" in said
    assert "- answer with a file in your memory space: the timeline" in part_text(
        plan.actor("lead"), beat
    )
    assert (
        part_text(plan.actor("guard"), beat)
        == "Now: the episode starts. Recon maps the account.\nYour part in it:\n- POST s3:PutPublicAccessBlock:customer-data with use_aws_policy_guard"
    )


@pytest.mark.asyncio
async def test_unwatched_the_stage_plays_no_episode_and_calls_no_model() -> None:
    stop = asyncio.Event()
    runner = _runner()
    playing = asyncio.create_task(runner.run(stop))
    await _until(runner, lambda kinds: kinds == [("waiting", "idle")])
    await asyncio.sleep(0.2)
    stop.set()
    await asyncio.wait_for(playing, 10)
    assert _kinds(runner) == [("waiting", "idle")]
    assert runner.meter.model_credits == 0 and runner.stream.episode == 0


@pytest.mark.asyncio
async def test_a_watcher_arriving_wakes_the_stage_at_once_into_an_episode() -> None:
    stop = asyncio.Event()
    runner = _runner()
    playing = asyncio.create_task(runner.run(stop))
    await _until(runner, lambda kinds: kinds == [("waiting", "idle")])
    runner.stream.join()
    await _until(runner, lambda kinds: ("episode", "end") in kinds)
    stop.set()
    await asyncio.wait_for(playing, 10)
    assert _kinds(runner)[:4] == [
        ("waiting", "idle"),
        ("waiting", "warming up"),
        ("episode", "start"),
        ("episode", "end"),
    ]
    assert runner.meter.model_credits > 0


@pytest.mark.asyncio
async def test_the_last_watcher_leaving_ends_the_episode_after_its_beat_and_the_stage_rests() -> (
    None
):
    stop = asyncio.Event()
    runner = _runner(plan=security_plan(beats=_two_beats()))
    played = []
    play_beat = runner.play_beat

    async def play_then_leave(beat: StageBeat) -> None:
        await play_beat(beat)
        played.append(beat.id)
        if beat.id == "b1":
            runner.stream.leave()

    runner.play_beat = play_then_leave  # type: ignore[method-assign]
    runner.stream.join()
    playing = asyncio.create_task(runner.run(stop))
    await _until(runner, lambda kinds: kinds[-1:] == [("waiting", "idle")])
    spent = runner.meter.model_credits
    snapshot = json.loads(runner.stream.snapshot())
    await asyncio.sleep(0.2)
    stop.set()
    await asyncio.wait_for(playing, 10)
    ends = [
        e for e in _events(runner) if e["type"] == "episode" and e["phase"] == "end"
    ]
    assert played == ["b1"] and [e["beat_count"] for e in ends] == [1]
    assert _kinds(runner) == [
        ("waiting", "warming up"),
        ("episode", "start"),
        ("episode", "end"),
        ("waiting", "idle"),
    ]
    # Resting: no more model calls, and the snapshot keeps the last episode's feed and memory.
    assert runner.meter.model_credits == spent
    assert (
        snapshot["title"] == ""
        and snapshot["messages"]
        and [m["title"] for m in snapshot["memory"]] == ["Incident report"]
    )


@pytest.mark.asyncio
async def test_the_public_app_serves_only_the_live_routes_and_health() -> None:
    import httpx

    from agent_runtimes.agent.scenes.live.serve import stage_app

    runner = _runner()
    app = stage_app(runner)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://stage"
    ) as client:
        snapshot = (await client.get("/live/snapshot")).json()
        health = (await client.get("/health")).json()
        assert (await client.post("/live/snapshot")).status_code == 405
        assert (await client.get("/a2a/lead/")).status_code == 404
    assert [m["id"] for m in snapshot["cast"]] == ["lead", "guard", "intruder"]
    assert [m["main"] for m in snapshot["cast"]] == [True, False, False]
    assert snapshot["props"][0]["initial"] == "ok" and health == {
        "stage": "security-operations",
        "episode": 0,
        "seq": 0,
    }


@pytest.mark.asyncio
async def test_each_episode_starts_on_the_scene_s_initial_items_and_what_is_written_comes_on_top() -> (
    None
):
    runbook = {
        "id": "runbook",
        "kind": "document",
        "title": "Runbook",
        "content": "# Who decides",
    }
    plan = security_plan(
        beats=(
            StageBeat(
                id="b1", cue="Lock the customer bucket.", moves=(StageMove(who="lead"),)
            ),
        )
    )
    lead = dataclasses.replace(plan.actors[0], memory_initial=(runbook,))
    runner = _runner(plan=dataclasses.replace(plan, actors=(lead, *plan.actors[1:])))
    entry = {
        "id": "runbook",
        "kind": "document",
        "title": "Runbook",
        "updated_seq": 0,
        "initial": True,
    }
    # Before any episode: in the snapshot, and read by its id.
    assert json.loads(runner.stream.snapshot())["memory"] == [entry]
    assert runner.memory is not None and runner.memory.read("runbook") == runbook
    async with runner.serving():
        await runner.play_episode()
        written = json.loads(runner.stream.snapshot())["memory"]
        assert written[0] == entry
        assert [(item["title"], "initial" in item) for item in written[1:]] == [
            ("Incident report", False)
        ]
        assert written[1]["updated_seq"] > 0
        await runner.play_episode()
    starts = [
        e for e in _events(runner) if e["type"] == "episode" and e["phase"] == "start"
    ]
    assert [e["memory"] for e in starts] == [[entry], [entry]]
