# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A scene as a live stage plays it: its actors, props, beats and episode, checked once.

The stage runner never reads the spec models while it plays: `stage_plan_of`
reads a scene (its cast, ``setting.props``, its script's moves, ``episode``,
each actor's agent and skills) into a `StagePlan` once, and refuses a scene
that cannot be played live in a sentence (`StageNotPlayable`).
"""

from __future__ import annotations

import fnmatch
from dataclasses import dataclass, field
from typing import Any, Callable, List, Mapping, Optional, Sequence, Tuple

#: A prop's states, as the page draws them.
PROP_STATES = ("ok", "probed", "breached", "protected", "isolated")

#: What a call came to.
OUTCOMES = ("ok", "refused", "breached", "protected", "isolated", "held", "error")
"""``held``: a change asked and not made, waiting for a person's approval."""

#: The protocols a skill's tools call over.
EMIT_OVERS = ("http", "ucp")

#: The kinds of item the main actor's memory space holds.
MEMORY_KINDS = ("document", "spreadsheet", "notebook", "deck")

PROP_KINDS = ("resource", "endpoint", "dataset", "ledger", "document")


class StageNotPlayable(ValueError):
    """Why a scene cannot be played live, in sentences."""

    def __init__(self, problems: Sequence[str]) -> None:
        self.problems = list(problems)
        super().__init__(" ".join(self.problems))


def _fits(pattern: str, value: str) -> bool:
    return fnmatch.fnmatchcase(value, pattern)


@dataclass(frozen=True)
class Emit:
    """One kind of call a skill's tools may make."""

    over: str
    target_pattern: str
    method: str = ""
    """Its HTTP method, or the protocol's operation; any when unsaid."""

    def allows(self, over: str, method: str, targets: Sequence[str]) -> bool:
        if over != self.over:
            return False
        if self.method and self.method.upper() != method.upper():
            return False
        return any(_fits(self.target_pattern, target) for target in targets)


@dataclass(frozen=True)
class StageSkill:
    """A skill of an actor, with the calls its tools may make."""

    id: str
    description: str
    emits: Tuple[Emit, ...]
    module: str = ""
    """The module of the worlds its calls reach (``agent_runtimes.agent.scenes.live.worlds.aws``)."""

    def emit_for(self, method: str, targets: Sequence[str]) -> Optional[Emit]:
        """The emit a call fits, by its method and its targets; None when it fits none."""
        for emit in self.emits:
            # The call goes over the protocol of the emit it fits.
            if emit.allows(emit.over, method, targets):
                return emit
        return None


@dataclass(frozen=True)
class StageProp:
    """A thing on the stage the actors' calls hit: a bucket, an endpoint, a ledger."""

    id: str
    kind: str
    icon: str
    label: str
    attached_to: str
    matches: Tuple[str, ...]
    state: str = "ok"
    details: Mapping[str, str] = field(default_factory=dict)

    def hit_by(self, targets: Sequence[str]) -> bool:
        return any(
            _fits(pattern, target) for pattern in self.matches for target in targets
        )


@dataclass(frozen=True)
class StageMove:
    """What the script expects of a beat: who moves, toward whom, over what."""

    who: str
    asks: str = ""
    over: str = ""
    method: str = ""
    target: str = ""
    skill: str = ""
    expect_outcome: str = ""
    what: str = ""
    answers: str = ""
    """The kind of answer it gives, when it answers rather than asks (``table``, ``file``)."""


@dataclass(frozen=True)
class StageBeat:
    id: str
    cue: str
    moves: Tuple[StageMove, ...] = ()
    narration: str = ""
    episode: str = ""
    """The episode it is played in, by name (``Cost control``); empty when the scene's beats are one episode."""

    @property
    def openers(self) -> Tuple[str, ...]:
        """The actors the cue is said to, in order: each mover no earlier move asks over A2A.

        The others are asked by them: their part is played when they are asked.
        """
        asked: set = set()
        openers: list = []
        for move in self.moves:
            if move.who not in asked and move.who not in openers:
                openers.append(move.who)
            if move.over == "a2a" and move.asks:
                asked.add(move.asks)
        return tuple(openers)

    def part_of(self, actor_id: str) -> Tuple[StageMove, ...]:
        return tuple(move for move in self.moves if move.who == actor_id)


@dataclass(frozen=True)
class StageActor:
    """A member of the cast, played as an agent of its own on the stage."""

    id: str
    name: str
    model: str
    face: str = ""
    icon: str = ""
    line: str = ""
    brief: str = ""
    talks_to: Tuple[str, ...] = ()
    skills: Tuple[StageSkill, ...] = ()
    memory_kinds: Tuple[str, ...] = ()
    memory_initial: Tuple[Mapping[str, Any], ...] = ()
    """What its memory space holds when an episode starts (the scene's
    ``memory.initial``), each as it is served: ``{id, kind, title, content}``."""
    color: str = ""
    """Its agent's colour, as the scene says it (`SceneSpec.colors_of`): a name of the Datalayer palette."""
    group: str = ""
    """Its role group, as the stage labels its actors (``Attackers``); empty for none."""

    def skill(self, skill_id: str) -> StageSkill:
        for skill in self.skills:
            if skill.id == skill_id:
                return skill
        raise KeyError(f"{self.name} has no skill {skill_id}.")


@dataclass(frozen=True)
class StagePlan:
    """A scene ready to be played live, checked."""

    scene_id: str
    title: str
    entry: str
    actors: Tuple[StageActor, ...]
    props: Tuple[StageProp, ...]
    beats: Tuple[StageBeat, ...]
    length_s: float
    pause_s: float
    positions: Mapping[str, Tuple[float, float]] = field(default_factory=dict)
    """Where the stage places each actor and prop (``stage.positions``); empty for a layout by group."""

    def __post_init__(self) -> None:
        problems = plan_problems(self)
        if problems:
            raise StageNotPlayable(problems)

    def actor(self, actor_id: str) -> StageActor:
        for actor in self.actors:
            if actor.id == actor_id:
                return actor
        raise KeyError(actor_id)

    @property
    def guards(self) -> frozenset:
        """The actors a prop is attached to: they guard or own it."""
        return frozenset(prop.attached_to for prop in self.props)

    @property
    def keeper(self) -> Optional[StageActor]:
        """The main actor, who keeps the memory space; None when no actor does."""
        for actor in self.actors:
            if actor.memory_kinds:
                return actor
        return None

    @property
    def episodes(self) -> Tuple[Tuple[str, Tuple[StageBeat, ...]], ...]:
        """The episodes, in order, each with its name and its beats: one, unnamed, when no beat names one."""
        episodes: List[Tuple[str, List[StageBeat]]] = []
        for beat in self.beats:
            if episodes and episodes[-1][0] == beat.episode:
                episodes[-1][1].append(beat)
            else:
                episodes.append((beat.episode, [beat]))
        return tuple((name, tuple(beats)) for name, beats in episodes)

    def episode_title(self, name: str) -> str:
        """An episode's title: the scene's, then the episode's name when it has one."""
        return f"{self.title}: {name}" if name else self.title

    def props_hit(self, targets: Sequence[str]) -> List[StageProp]:
        return [prop for prop in self.props if prop.hit_by(targets)]


def plan_problems(plan: StagePlan) -> List[str]:
    problems: List[str] = []
    ids = [actor.id for actor in plan.actors]
    if not ids:
        problems.append(f"{plan.title} has no cast.")
    if len(set(ids)) != len(ids):
        problems.append(f"{plan.title} names an actor twice.")
    if plan.entry not in ids:
        problems.append(f"Its entry {plan.entry} is not in the cast.")
    if plan.length_s <= 0:
        problems.append("Its episode's length_s is above zero.")
    if plan.pause_s < 0:
        problems.append("Its episode's pause_s is zero or more.")
    if not plan.beats:
        problems.append(f"{plan.title} has no beat to play.")
    keepers = [actor.id for actor in plan.actors if actor.memory_kinds]
    if len(keepers) > 1:
        problems.append(
            f"Only one actor keeps a memory space; {', '.join(keepers)} do."
        )
    for actor in plan.actors:
        if not actor.model:
            problems.append(f"{actor.name} names no model.")
        if not actor.icon:
            problems.append(
                f"{actor.name} has no icon (persona.icon, an icons-react name)."
            )
        for peer in actor.talks_to:
            if peer not in ids:
                problems.append(
                    f"{actor.name} talks to {peer}, who is not in the cast."
                )
        for kind in actor.memory_kinds:
            if kind not in MEMORY_KINDS:
                problems.append(
                    f"{actor.name}'s memory holds {kind}, not one of {', '.join(MEMORY_KINDS)}."
                )
        for skill in actor.skills:
            if not skill.emits:
                problems.append(
                    f"{actor.name}'s skill {skill.id} says no call it emits."
                )
            if not skill.module:
                problems.append(
                    f"{actor.name}'s skill {skill.id} names no module of worlds."
                )
            for emit in skill.emits:
                if emit.over not in EMIT_OVERS:
                    problems.append(
                        f"{skill.id} emits over {emit.over}, not one of {', '.join(EMIT_OVERS)}."
                    )
    prop_ids = [prop.id for prop in plan.props]
    if len(set(prop_ids)) != len(prop_ids):
        problems.append(f"{plan.title} names a prop twice.")
    for prop in plan.props:
        if prop.attached_to not in ids:
            problems.append(
                f"The prop {prop.id} is attached to {prop.attached_to}, who is not in the cast."
            )
        if prop.state not in PROP_STATES:
            problems.append(
                f"The prop {prop.id} starts {prop.state}, not one of {', '.join(PROP_STATES)}."
            )
        if prop.kind not in PROP_KINDS:
            problems.append(
                f"The prop {prop.id} is a {prop.kind}, not one of {', '.join(PROP_KINDS)}."
            )
        if not prop.matches:
            problems.append(f"The prop {prop.id} matches no target.")
    if plan.positions:
        missing = [name for name in ids + prop_ids if name not in plan.positions]
        if missing:
            problems.append(
                f"stage.positions places every actor and prop, or none: {', '.join(missing)} unplaced."
            )
    named = [name for name, _ in plan.episodes]
    if len(set(named)) != len(named):
        problems.append(
            "The beats of an episode follow each other: "
            f"{', '.join(sorted({n or 'the unnamed one' for n in named if named.count(n) > 1}))} is played in two parts."
        )
    for beat in plan.beats:
        if not beat.cue.strip():
            problems.append(f"The beat {beat.id} has no cue.")
        for move in beat.moves:
            if move.who not in ids:
                problems.append(
                    f"The beat {beat.id} moves {move.who}, who is not in the cast."
                )
            if move.expect_outcome and move.expect_outcome not in OUTCOMES:
                problems.append(
                    f"The beat {beat.id} expects {move.expect_outcome}, not an outcome."
                )
    return problems


# --- read from the specs ------------------------------------------------------------


def _value(item: Any, name: str) -> Any:
    """A field of a spec model or of a mapping."""
    if isinstance(item, Mapping):
        return item.get(name)
    return getattr(item, name, None)


def _text(item: Any, name: str) -> str:
    value = _value(item, name)
    if value is None:
        return ""
    return str(getattr(value, "value", value))


def _served(item: Any) -> Mapping[str, Any]:
    """An initial memory item as the stage serves it; agentspecs says how (a notebook as nbformat)."""
    from agentspecs.scenes import SceneMemoryItem

    if not isinstance(item, SceneMemoryItem):
        item = SceneMemoryItem.model_validate(
            item if isinstance(item, Mapping) else item.model_dump(mode="json")
        )
    return item.served()


def skill_of_spec(spec: Any) -> StageSkill:
    """A catalogue skill (``SkillSpec``) with the calls its tools emit."""
    emits = tuple(
        Emit(
            over=_text(emit, "over"),
            method=_text(emit, "method"),
            target_pattern=_text(emit, "target_pattern"),
        )
        for emit in (_value(spec, "emits") or [])
    )
    return StageSkill(
        id=_text(spec, "id"),
        description=_text(spec, "description"),
        emits=emits,
        module=_text(spec, "module"),
    )


def stage_plan_of(
    scene: Any,
    *,
    skill_of: Optional[Callable[[str], Any]] = None,
    agent_of: Optional[Callable[[str], Any]] = None,
) -> StagePlan:
    """The scene as a live stage plays it; `StageNotPlayable` in sentences when it cannot be.

    ``skill_of`` and ``agent_of`` find a skill and an agent by id: the
    catalogues' (`get_skill_spec`, agentspecs' resolved agents) when unsaid.
    """
    if skill_of is None:
        from agent_runtimes.specs.skills import get_skill_spec

        skill_of = get_skill_spec
    if agent_of is None:
        from agentspecs.agents import AGENT_CATALOGUE, resolve_agent

        def agent_of(agent_id: str) -> Any:
            written = AGENT_CATALOGUE.get(agent_id)
            return resolve_agent(written) if written is not None else None

    problems: List[str] = []
    episode = _value(scene, "episode")
    if episode is None:
        problems.append(
            f"{scene.name} has no episode (length_s, pause_s): it cannot play continuously."
        )
    setting = _value(scene, "setting")
    props: List[StageProp] = []
    for prop in (_value(setting, "props") or []) if setting is not None else []:
        props.append(
            StageProp(
                id=_text(prop, "id"),
                kind=_text(prop, "kind"),
                icon=_text(prop, "icon"),
                label=_text(prop, "label"),
                attached_to=_text(prop, "attached_to"),
                matches=tuple(
                    str(pattern) for pattern in (_value(prop, "matches") or [])
                ),
                state=_text(prop, "state") or "ok",
                details={
                    str(k): str(v) for k, v in (_value(prop, "details") or {}).items()
                },
            )
        )
    actors: List[StageActor] = []
    colors = scene.colors_of()
    for cast in scene.cast_of():
        persona = _value(cast, "persona")
        agent_id = (_text(cast, "agent") or "").split(":")[0]
        app = agent_of(agent_id) if agent_id else None
        if app is None:
            problems.append(
                f"{cast.member} is no agent of the catalogue: it cannot be played live."
            )
            continue
        skills: List[StageSkill] = []
        for skill_ref in _value(app, "skills") or []:
            skill_id = str(skill_ref).split(":")[0]
            spec = skill_of(skill_id)
            if spec is None:
                problems.append(
                    f"{cast.member}'s skill {skill_id} is not in the catalogue."
                )
                continue
            skill = skill_of_spec(spec)
            if skill.emits:
                skills.append(skill)
        memory = _value(cast, "memory")
        actors.append(
            StageActor(
                id=cast.member,
                name=_text(persona, "name") or cast.member,
                face=_text(persona, "face"),
                icon=_text(persona, "icon"),
                line=_text(persona, "line"),
                brief=_text(cast, "brief"),
                model=_text(app, "model"),
                talks_to=tuple(
                    _text(link, "member")
                    for link in (_value(cast, "talks_to") or [])
                    if _text(link, "over") == "a2a"
                ),
                skills=tuple(skills),
                color=colors.get(cast.member, ""),
                group=_text(persona, "group"),
                memory_kinds=tuple(
                    str(getattr(kind, "value", kind))
                    for kind in (_value(memory, "kinds") or [])
                )
                if memory is not None
                else (),
                memory_initial=tuple(
                    _served(item) for item in (_value(memory, "initial") or [])
                ),
            )
        )
    beats: List[StageBeat] = []
    for beat in scene.script:
        moves = []
        for move in beat.moves:
            request = _value(move, "request")
            moves.append(
                StageMove(
                    who=_text(move, "who"),
                    asks=_text(move, "asks"),
                    over=_text(move, "over"),
                    method=_text(request, "method") if request is not None else "",
                    target=_text(request, "target") if request is not None else "",
                    skill=_text(move, "skill"),
                    expect_outcome=_text(move, "expect_outcome"),
                    what=_text(move, "what"),
                    answers=_text(move, "answers"),
                )
            )
        beats.append(
            StageBeat(
                id=beat.id,
                cue=beat.cue.text,
                moves=tuple(moves),
                narration=_text(beat, "narration"),
                episode=_text(beat, "episode").strip(),
            )
        )
    if problems:
        raise StageNotPlayable(problems)
    return StagePlan(
        scene_id=scene.id,
        title=scene.name,
        entry=scene.entry_of(),
        actors=tuple(actors),
        props=tuple(props),
        beats=tuple(beats),
        length_s=float(_value(episode, "length_s") or 0),
        pause_s=float(_value(episode, "pause_s") or 0),
        positions={
            str(name): (float(_value(at, "x")), float(_value(at, "y")))
            for name, at in (_value(_value(scene, "stage"), "positions") or {}).items()
        },
    )
