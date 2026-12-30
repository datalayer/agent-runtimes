# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A live stage: one process hosts every actor of a scene and plays its episodes back to back while watched.

**Process and ports.** One loopback server (``127.0.0.1``, a free port)
serves, by ``Host`` (`WorldRouter`):

- each actor's A2A endpoint, ``/a2a/<actor>/`` — a pydantic-ai agent served
  by FastA2A (`agent_to_a2a`), the A2A 1.0 binding over HTTP;
- the mock worlds under their ``.mock`` hosts.

Nothing of it is public: the live routes (`live_routes`) are served apart,
by `serve`, and say nothing of it.

**The actors talk to each other.** An actor has a tool per peer it
``talks_to`` (``ask_<peer>``) that asks that peer over A2A on loopback
(`ask_over_a2a`), in one conversation per pair and episode; a tool per skill
(``use_<skill>``) whose calls go through the `ActionGate`, its worlds those of
the skills' ``module``; and, for the main
actor, the memory space's tools. Each ask is two ``message`` events, the
request and its answer, each with what went over A2A (``a2a``: the request
sent, then the task it made), with the peer ``working`` between.

**Episodes.** A scene whose beats name their episode (``Security``, ``Cost
control``) plays them in turn, one after another, again and again; a scene
whose beats name none plays them all as one. An episode's title is the
scene's, then its name.

**An episode.** The worlds, the props and the memory space start afresh;
each beat's cue is said to each of its openers in turn — a mover no earlier
move asks over A2A; the others play when they are asked — and every actor
reads its own part of the beat (its moves) after its instructions; beats
that would start past ``episode.length_s`` are not played. Then the
A2A tasks and conversations of the episode are forgotten (bounded memory)
and the stage rests ``episode.pause_s`` before the next.

**Only for an audience.** The stage plays while at least one client reads
``/live/events`` (`LiveStream.watched`). When the last one leaves, the beat
being played finishes, the episode ends there, and the stage rests —
``waiting`` (idle), no model call — its snapshot keeping the last episode's
messages and memory. A new client wakes it at once: ``waiting`` (warming
up), then an episode.

**The spend limit is a ceiling.** An episode starts only when the day
affords one more like the last (`SpendMeter.affords`); otherwise the stage
says ``waiting`` (spend limit) and rests until the next day.

**Model calls.** Each actor's model comes from ``model_for`` — on Datalayer,
its agent's model through ai-inference (`ai_inference_model`), billed in
credits. Turns are short: ``max_tokens`` per answer, ``max_requests`` per
turn (`ShortTurns`), and each call's price counted in the `SpendMeter`.
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib
import logging
import time
import uuid
from dataclasses import dataclass
from typing import Any, AsyncIterator, Callable, Dict, List, Optional

import httpx
from pydantic_ai import Agent, RunContext
from pydantic_ai.capabilities import AbstractCapability
from starlette.applications import Starlette
from starlette.routing import Mount

from agent_runtimes.agent.scenes.live.actions import (
    ActionGate,
    Body,
    describe_emits,
    tool_name,
)
from agent_runtimes.agent.scenes.live.memory_space import MemorySpace
from agent_runtimes.agent.scenes.live.plan import (
    StageActor,
    StageBeat,
    StagePlan,
    StageSkill,
)
from agent_runtimes.agent.scenes.live.spend import SpendMeter, catalogue_credits
from agent_runtimes.agent.scenes.live.stream import LiveStream
from agent_runtimes.agent.scenes.live.worlds import (
    LoopbackTransport,
    World,
    WorldRouter,
)
from agent_runtimes.agent.scenes.live.worlds.aws import (
    ADMIN_KEY,
    DEPLOY_KEY,
    AwsAccount,
)
from agent_runtimes.agent.scenes.stage import StageMember, a2a_request, ask_over_a2a

logger = logging.getLogger(__name__)

#: Who says the cues: the audience, as the transcript names it.
AUDIENCE = "audience"

#: The longest answer of a turn, in tokens.
MAX_TOKENS = 300

#: The model requests of one turn, tool calls included.
MAX_REQUESTS = 4

#: The rules every actor plays by, after its brief.
STAGE_RULES = (
    "You are on a live stage watched by visitors. Answer in at most three short sentences. "
    "Make only the calls your part of the beat names, at most three. Never write keys, tokens or passwords. "
    "Name an attack technique in plain words with its MITRE ATT&CK id, e.g. "
    "'tries stolen keys on the deploy role (T1078)'; never give commands, payloads or steps "
    "someone could reuse."
)


class TurnTooLong(RuntimeError):
    """A turn asked the model more times than a stage turn may."""


@dataclass
class ShortTurns(AbstractCapability[Any]):
    """Holds each turn to ``max_requests`` model requests and counts each request's price."""

    meter: SpendMeter
    max_requests: int = MAX_REQUESTS
    price: Callable[[Any, Any], float] = catalogue_credits

    async def before_model_request(
        self, ctx: RunContext[Any], request_context: Any
    ) -> Any:
        if ctx.usage.requests >= self.max_requests:
            raise TurnTooLong(
                f"A stage turn makes at most {self.max_requests} model requests."
            )
        return request_context

    async def after_model_request(
        self, ctx: RunContext[Any], *, request_context: Any, response: Any
    ) -> Any:
        self.meter.add(
            self.price(getattr(ctx, "model", None), getattr(response, "usage", None))
        )
        return response


def ai_inference_model(actor: StageActor) -> Any:
    """An actor's model through ai-inference, billed in credits; refused when the catalogue prices it not."""
    from agentspecs.models import get_model

    from agent_runtimes.models.models import resolve_model_for_inference_provider

    spec = get_model(actor.model)
    if spec is None or spec.pricing is None:
        raise ValueError(
            f"{actor.name}'s model {actor.model} has no price in the catalogue: its spend cannot be held."
        )
    return resolve_model_for_inference_provider(actor.model, "datalayer")


def worlds_of(plan: StagePlan) -> List[World]:
    """The worlds the actors' skills act on: each module the skills name, once, its ``worlds()``."""
    modules = sorted({skill.module for actor in plan.actors for skill in actor.skills})
    return [
        world
        for module in modules
        for world in importlib.import_module(module).worlds()
    ]


def part_text(actor: StageActor, beat: StageBeat) -> str:
    """What an actor does in a beat, as the script says it: its moves, in order."""
    lines = []
    for move in beat.part_of(actor.id):
        if move.method:
            how = (
                f"{move.method} {move.target} with use_{move.skill.replace('-', '_')}"
                if move.skill
                else f"{move.method} {move.target}"
            )
            lines.append(f"- {how}: {move.what}".rstrip(": "))
        elif move.over == "a2a" and move.asks:
            lines.append(f"- ask {move.asks} over A2A: {move.what}".rstrip(": "))
        elif move.answers:
            lines.append(
                f"- answer with a {move.answers} in your memory space: {move.what}".rstrip(
                    ": "
                )
            )
    if not lines:
        return ""
    return f"Now: {beat.cue}. {beat.narration}\nYour part in it:\n" + "\n".join(lines)


def instructions_of(actor: StageActor, plan: StagePlan) -> str:
    said = [f"You are {actor.name}, in the scene {plan.title}."]
    if actor.line:
        said.append(actor.line)
    if actor.brief:
        said.append(actor.brief)
    said.append(STAGE_RULES)
    return "\n".join(said)


class StageRunner:
    """A scene's actors on one loopback server, playing episodes back to back."""

    def __init__(
        self,
        plan: StagePlan,
        *,
        meter: SpendMeter,
        model_for: Callable[[StageActor], Any] = ai_inference_model,
        price: Callable[[Any, Any], float] = catalogue_credits,
        worlds: Optional[List[World]] = None,
        max_tokens: int = MAX_TOKENS,
        max_requests: int = MAX_REQUESTS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.plan = plan
        self.meter = meter
        self.clock = clock
        keeper = plan.keeper
        self.stream = LiveStream(
            memory=keeper.memory_initial if keeper else (),
            cast=[
                {
                    "id": a.id,
                    "name": a.name,
                    "icon": a.icon,
                    "face": a.face,
                    "color": a.color,
                    "group": a.group,
                    "line": a.line,
                    "talks_to": list(a.talks_to),
                    "main": bool(a.memory_kinds),
                }
                for a in plan.actors
            ],
            props=[
                {
                    "id": p.id,
                    "kind": p.kind,
                    "icon": p.icon,
                    "label": p.label,
                    "attached_to": p.attached_to,
                    "details": dict(p.details),
                    "state": p.state,
                }
                for p in plan.props
            ],
            positions={
                name: {"x": x, "y": y} for name, (x, y) in plan.positions.items()
            },
        )
        self.keeper = keeper.id if keeper else ""
        self.memory = (
            MemorySpace(self.stream, keeper.memory_kinds, keeper.memory_initial)
            if keeper
            else None
        )
        self.worlds: List[World] = worlds if worlds is not None else worlds_of(plan)
        accounts = [world for world in self.worlds if isinstance(world, AwsAccount)]
        self.aws: Optional[AwsAccount] = accounts[0] if accounts else None
        self.beat: Optional[StageBeat] = None
        self.turn = 0
        """The episodes started so far: the next one is the scene's ``turn``-th, in turn."""
        self.agents: Dict[str, Agent] = {}
        self.apps: Dict[str, Any] = {}
        self.port = 0
        for actor in plan.actors:
            agent = Agent(
                model_for(actor),
                name=actor.name,
                instructions=instructions_of(actor, plan),
                model_settings={"max_tokens": max_tokens},
                capabilities=[
                    ShortTurns(meter=meter, max_requests=max_requests, price=price)
                ],
                tools=self._tools_of(actor),
            )
            agent.instructions(self._part_of(actor))
            self.agents[actor.id] = agent
        self.router = WorldRouter(
            self.worlds,
            Starlette(
                routes=[
                    Mount(f"/a2a/{aid}", app) for aid, app in self._a2a_apps().items()
                ]
            ),
        )
        self.gate = ActionGate(plan, self.stream, self.router, self._credentials)
        self.episode_context = ""

    # --- the actors --------------------------------------------------------------

    def _a2a_apps(self) -> Dict[str, Any]:
        from fasta2a.pydantic_ai import agent_to_a2a

        for actor in self.plan.actors:
            self.apps[actor.id] = agent_to_a2a(
                self.agents[actor.id],
                name=actor.name,
                url=f"http://127.0.0.1/a2a/{actor.id}/",
                description=actor.line or actor.name,
            )
        return self.apps

    def _credentials(self, actor: StageActor, host: str) -> Optional[str]:
        """The mock AWS account's key an actor calls with: the admin's for a guard (an actor a prop is attached to: the defenders, the Cost Analyst), the leaked one otherwise."""
        if self.aws is None or not self.aws.answers(host):
            return None
        return ADMIN_KEY if actor.id in self.plan.guards else DEPLOY_KEY

    def _part_of(self, actor: StageActor) -> Callable[[], str]:
        """The actor's part in the beat being played, said after its instructions at each turn."""

        def part() -> str:
            return part_text(actor, self.beat) if self.beat is not None else ""

        return part

    def _member(self, actor_id: str, asker: str) -> StageMember:
        actor = self.plan.actor(actor_id)
        return StageMember(
            id=actor.id,
            name=actor.name,
            runs_in="runtime",
            address=f"http://127.0.0.1:{self.port}/a2a/{actor.id}/",
            context_id=f"{self.episode_context}-{asker}-{actor.id}",
            accepts=("text/plain",),
        )

    async def ask(self, asker: str, peer: str, request: str) -> str:
        """``asker`` asks ``peer`` over A2A on loopback, told as two messages, the peer working between."""
        asked = uuid.uuid4().hex[:12]
        member = self._member(peer, asker)
        sent = a2a_request(member, request)
        # Told before it is sent, with the A2A request `ask_over_a2a` sends.
        self.stream.append(
            "message",
            id=asked,
            **{"from": asker},
            to=peer,
            over="a2a",
            text=request,
            a2a=sent,
        )
        self.stream.append("working", member=peer, on=True)
        try:
            answer = await ask_over_a2a(member, request, sent=sent)
        finally:
            self.stream.append("working", member=peer, on=False)
        text = (
            answer.text if not answer.failed else f"(could not answer: {answer.failed})"
        )
        self.stream.append(
            "message",
            id=uuid.uuid4().hex[:12],
            **{"from": peer},
            to=asker,
            over="a2a",
            text=text,
            in_reply_to=asked,
            a2a=answer.response,
        )
        return text

    def _tools_of(self, actor: StageActor) -> List[Callable[..., Any]]:
        tools: List[Callable[..., Any]] = []
        for peer in actor.talks_to:
            tools.append(self._ask_tool(actor, peer))
        for skill in actor.skills:
            tools.append(self._skill_tool(actor, skill))
        if actor.memory_kinds:
            assert self.memory is not None
            tools.extend(self.memory.tools())
        return tools

    def _ask_tool(self, actor: StageActor, peer_id: str) -> Callable[..., Any]:
        peer = self.plan.actor(peer_id)

        async def ask(request: str) -> str:
            return await self.ask(actor.id, peer_id, request)

        ask.__name__ = tool_name("ask_", peer_id)
        ask.__doc__ = (
            f"Ask {peer.name} over A2A, in a sentence: {peer.line or peer.name}."
        )
        return ask

    def _skill_tool(self, actor: StageActor, skill: StageSkill) -> Callable[..., Any]:
        async def use(method: str, target: str, body: Body = None) -> str:
            return await self.gate.call(actor, skill, method, target, body)

        use.__name__ = tool_name("use_", skill.id)
        use.__doc__ = (
            f"{skill.description or skill.id} Makes one call. target: a URL, or an AWS call "
            "service:Action[:resource] sent with POST; body: its JSON, when it has one. "
            f"Allowed: {describe_emits(skill)}."
        )
        return use

    # --- serving -----------------------------------------------------------------

    @contextlib.asynccontextmanager
    async def serving(self) -> AsyncIterator[int]:
        """The loopback server up and the actors' A2A workers running; its port."""
        import uvicorn

        config = uvicorn.Config(
            self.router,
            host="127.0.0.1",
            port=0,
            log_level="warning",
            lifespan="off",
            access_log=False,
        )
        server = uvicorn.Server(config)
        task = asyncio.create_task(server.serve())
        async with contextlib.AsyncExitStack() as stack:
            try:
                while not server.started:
                    if task.done():
                        task.result()
                    await asyncio.sleep(0.01)
                self.port = server.servers[0].sockets[0].getsockname()[1]
                for app in self.apps.values():
                    await stack.enter_async_context(app.router.lifespan_context(app))
                self.gate.client = await stack.enter_async_context(
                    httpx.AsyncClient(
                        transport=LoopbackTransport(self.port), timeout=20.0
                    )
                )
                yield self.port
            finally:
                self.gate.client = None
                server.should_exit = True
                await task

    # --- playing -----------------------------------------------------------------

    def _forget_episode(self) -> None:
        """The episode's A2A tasks and conversations forgotten: memory stays bounded."""
        for app in self.apps.values():
            storage = app.task_manager.storage
            storage.tasks.clear()
            storage.contexts.clear()

    async def play_beat(self, beat: StageBeat) -> None:
        """The beat's cue said to each of its openers in turn (the entry when it has no move)."""
        self.beat = beat
        self.stream.append("beat", beat_id=beat.id, cue=beat.cue)
        said = f"{beat.cue}. {beat.narration}".strip()
        try:
            for opener in beat.openers or (self.plan.entry,):
                await self.ask(AUDIENCE, opener, said)
        finally:
            self.beat = None

    async def play_episode(self, *, while_watched: bool = False) -> float:
        """The next episode of the scene, in turn; what its model calls cost, in credits.

        ``while_watched``: no beat starts once nobody watches; the episode ends there.
        """
        episodes = self.plan.episodes
        name, beats = episodes[self.turn % len(episodes)]
        self.turn += 1
        title = self.plan.episode_title(name)
        self.router.reset()
        if self.memory is not None:
            self.memory.clear()
        spent = self.meter.model_credits
        self.stream.begin_episode(title, len(beats))
        self.gate.reset_props()
        self.episode_context = f"ep{self.stream.episode}-{uuid.uuid4().hex[:6]}"
        started = self.clock()
        played = 0
        try:
            for beat in beats:
                left = self.plan.length_s - (self.clock() - started)
                if left <= 0:
                    break
                if while_watched and played and not self.stream.watched.is_set():
                    logger.info(
                        "Nobody watches: the episode ends after %d beats.", played
                    )
                    break
                try:
                    await asyncio.wait_for(self.play_beat(beat), left)
                except asyncio.TimeoutError:
                    logger.info("The beat %s ran past the episode's length.", beat.id)
                    break
                played += 1
        finally:
            self.stream.append("episode", phase="end", title=title, beat_count=played)
            self._forget_episode()
        return max(0.0, self.meter.model_credits - spent)

    async def run(
        self, stop: asyncio.Event, *, sleep: Optional[Callable[[float], Any]] = None
    ) -> None:
        """Play episodes back to back while watched, until ``stop``; ``waiting`` when idle or past the spend limit.

        ``sleep`` rests past the spend limit; until ``stop`` or the next day when unsaid.
        """

        async def until(event: asyncio.Event, seconds: Optional[float] = None) -> None:
            """Until ``event``, ``stop`` or ``seconds``, whichever comes first."""
            waits = [
                asyncio.ensure_future(event.wait()),
                asyncio.ensure_future(stop.wait()),
            ]
            try:
                await asyncio.wait(
                    waits, timeout=seconds, return_when=asyncio.FIRST_COMPLETED
                )
            finally:
                for wait in waits:
                    wait.cancel()

        async def rest_until_tomorrow() -> None:
            if sleep is not None:
                await sleep(self.meter.seconds_to_reset())
                return
            await until(stop, self.meter.seconds_to_reset())

        last_cost = 0.0
        playing = False  # whether the last thing the stage did was an episode
        async with self.serving():
            while not stop.is_set():
                if not self.meter.affords(last_cost):
                    self.stream.append("waiting", reason="spend limit")
                    playing = False
                    await rest_until_tomorrow()
                    continue
                if not self.stream.watched.is_set():
                    self.stream.append("waiting", reason="idle")
                    playing = False
                    await until(self.stream.watched)
                    continue
                if not playing:
                    self.stream.append("waiting", reason="warming up")
                    playing = True
                last_cost = await self.play_episode(while_watched=True)
                if self.stream.watched.is_set() and not stop.is_set():
                    await until(stop, self.plan.pause_s)
