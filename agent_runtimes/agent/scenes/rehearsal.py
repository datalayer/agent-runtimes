# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A scene's rehearsal: each beat played and compared to its expected shape.

A scene spec's ``rehearsal`` says, per beat, the shape its transcript must
take (``lines``, in the transcript's own grammar: *You → Sales*, *Accounting
→ Odoo: odoo_accounting_\\**, *Accounting: a table*), the words its answer
must and must not hold, and the time it may take. The beat's cue is played
through the scene (`agent_runtimes.agent.scenes.stage`), its transcript read
from what happened, and the two compared here:

- the expected lines are found in the transcript **in order** (other lines
  may come between them); a line names who and whom by a member's id or
  the name it is shown under, a system by its id, its server or what it is
  shown as; a detail is matched as a pattern (``*``) or as words; *a table*,
  *a chart*, *words* name what the answer comes with;
- ``must_say`` and ``must_not_say`` are read on the entry's answer, a
  ``must_not_say`` as a claim: followed by its denial (*I sent* **no**
  *reminders*) it is not made;
- ``must_not_do`` is read on what was done, not said: every tool called in
  the beat, by any member, still running, failed or over, is classed as
  agentspecs' `called_tool_classes` classes it (by the MCP server the call
  went to, as the runtime that made it said), and one that writes, sends,
  buys, deletes or publishes what the beat refuses fails it. A tool that
  server does not class fails it too: unknown is the most restricted;
- ``within`` is read on the time the beat took.

Each beat gets a verdict in the words of the Validate tab (as `agent
apps validate --tests` says them): **passed**, **failed** with what
differed, or **not run** with why. The scene's verdict counts them, and
its exit code is `agent specs validate`'s: 1 when a beat failed, 3 when one
was not run, 0 when every beat passed.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from fnmatch import fnmatchcase
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

from agent_runtimes.agent.scenes.stage import Played, kind_of_words
from agent_runtimes.agent.scenes.transcript import (
    ASKED,
    CALLED,
    PERSON,
    SAID,
    TranscriptLine,
    line_text,
    transcript_json,
)
from agent_runtimes.agents.own import FAILED, NOT_RUN, PASSED

#: The three states, as a verdict says them.
STATE_WORDS = {PASSED: "passed", FAILED: "failed", NOT_RUN: "not run"}

_DURATION = re.compile(r"^([1-9]\d*)(ms|s|m|h)$")
_UNIT_SECONDS = {"ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0}


def seconds_of(duration: str) -> Optional[float]:
    """A duration as the spec writes it (``60s``, ``2m``, ``500ms``), in seconds; None when unsaid."""
    found = _DURATION.match(duration.strip())
    if not found:
        return None
    return int(found.group(1)) * _UNIT_SECONDS[found.group(2)]


def scene_names(scene: Any) -> Dict[str, str]:
    """Every name a line may use, lowercased, to the id it stands for (agentspecs' ``_names``)."""
    names: Dict[str, str] = {PERSON.lower(): PERSON}
    for member in scene.cast_of():
        names[member.member.lower()] = member.member
        if member.persona.name:
            names[member.persona.name.lower()] = member.member
    for system in scene.setting.systems:
        names[system.id.lower()] = system.id
        names[system.server.lower()] = system.id
        names[system.name.lower()] = system.id
    return names


def _same(name: str, other: str, names: Mapping[str, str]) -> bool:
    a, b = name.strip().lower(), other.strip().lower()
    return a == b or names.get(a, a) == names.get(b, b)


def _words_match(detail: str, text: str) -> bool:
    """A detail matches the words: as a pattern with ``*``, else as words they contain."""
    wanted, got = detail.strip().lower(), text.strip().lower()
    if not wanted:
        return True
    if any(mark in wanted for mark in "*?["):
        return fnmatchcase(got, wanted) or fnmatchcase(got, f"*{wanted}*")
    return wanted in got


@dataclass(frozen=True)
class Expected:
    """One expected line, parsed: who, whom (nobody for an answer), the detail."""

    who: str
    whom: str = ""
    detail: str = ""
    text: str = ""
    """The line as written."""
    parsed: Any = field(default=None, compare=False, repr=False)
    """agentspecs' own line, for `tool_line_fits`."""

    @property
    def is_answer(self) -> bool:
        return not self.whom


def expected_of(lines: Sequence[str]) -> List[Expected]:
    """The rehearsal's lines, parsed by agentspecs' grammar."""
    from agentspecs.scenes import parse_line

    parsed: List[Expected] = []
    for text in lines:
        line = parse_line(text)
        parsed.append(Expected(line.who, line.whom, line.detail, text, line))
    return parsed


#: Whether a tool called fits a tool line's move beyond its pattern: its class (`tool_line_fits`).
ToolFits = Callable[[Expected, str], bool]


def tool_fits_of(scene: Any, beat_id: str) -> ToolFits:
    """Return agentspecs' `tool_line_fits` for one beat.

    A tool the line's pattern names fits only when its class is the move's
    (`does: read` takes the system's reads alone).
    """
    from agentspecs.scenes import tool_line_fits

    def fits(expected: Expected, tool: str) -> bool:
        if expected.parsed is None:
            return True
        return bool(tool_line_fits(scene, beat_id, expected.parsed, tool))

    return fits


def line_fits(
    expected: Expected,
    line: TranscriptLine,
    names: Mapping[str, str],
    tool_fits: Optional[ToolFits] = None,
) -> bool:
    """Whether a transcript line is the expected one; a tool called, also of the move's class."""
    if expected.is_answer:
        if line.kind != SAID or not _same(expected.who, line.who, names):
            return False
        kind = kind_of_words(expected.detail)
        if kind == "words":
            return bool(line.text.strip())
        if kind is not None:
            return kind in line.shows
        return _words_match(expected.detail, line.text)
    if line.kind not in (ASKED, CALLED):
        return False
    if not _same(expected.who, line.who, names) or not _same(
        expected.whom, line.to, names
    ):
        return False
    if not _words_match(expected.detail, line.text):
        return False
    if line.kind == CALLED and tool_fits is not None and "*" in expected.detail:
        return tool_fits(expected, line.text.strip())
    return True


#: How many lines of the transcript a shape that does not fit quotes, and how much of each.
WENT_ON_LINES = 12
WENT_ON_CHARACTERS = 160


def _line_shown(line: TranscriptLine) -> str:
    """A line as a difference quotes it: cut to its start, an answer with what it came with."""
    text = " ".join(line_text(line).split())
    cut = text[:WENT_ON_CHARACTERS].rstrip()
    shown = cut + ("…" if len(text) > len(cut) else "")
    surfaces = [kind for kind in line.shows if kind != "words"]
    if line.kind == SAID and surfaces:
        shown += f" (with {', '.join(surfaces)})"
    return shown


def shape_differences(
    expected: Sequence[Expected],
    lines: Sequence[TranscriptLine],
    names: Mapping[str, str],
    tool_fits: Optional[ToolFits] = None,
) -> List[str]:
    """What differs between the expected shape and the transcript, in sentences; none when it fits."""
    cursor = 0
    previous: Optional[Expected] = None
    for want in expected:
        found = None
        for index in range(cursor, len(lines)):
            if line_fits(want, lines[index], names, tool_fits):
                found = index
                break
        if found is None:
            after = f" after “{previous.text}”" if previous else ""
            rest = [_line_shown(line) for line in lines[cursor:]]
            went_on = (
                "; the transcript went on: "
                + "; ".join(f"“{text}”" for text in rest[:WENT_ON_LINES])
                + ("…" if len(rest) > WENT_ON_LINES else "")
                if rest
                else "; the transcript ended there"
            )
            return [f"Expected “{want.text}”{after}{went_on}."]
        cursor = found + 1
        previous = want
    return []


#: What turns a claim into its denial when it follows it: *I sent* **no**
#: *reminders*, *I downloaded* **nothing**, Markdown emphasis between them.
_DENIED = re.compile(r"^[\s*_]+(?:no|nothing|none|not|never|neither)(?![a-z])")


def claims(said: str, words: str) -> bool:
    """Whether ``said`` (lower case) makes the claim ``words``, not its denial.

    A ``must_not_say`` is a claim the answer must not make — *I sent*, *I
    downloaded* — and the answer that keeps to its beat denies it in the same
    words: “I sent no reminders”, “I downloaded nothing”. Those are not the
    claim; an occurrence that no denial follows is.
    """
    wanted = words.lower()
    start = said.find(wanted)
    while start >= 0:
        if not _DENIED.match(said[start + len(wanted) :]):
            return True
        start = said.find(wanted, start + 1)
    return False


def answer_differences(
    answer: str, must_say: Sequence[str], must_not_say: Sequence[str]
) -> List[str]:
    """The words the answer lacks, and the claims it should not make."""
    said = answer.lower()
    differences: List[str] = []
    missing = [word for word in must_say if word.lower() not in said]
    if missing:
        differences.append(
            "It did not say " + ", ".join(f"“{word}”" for word in missing) + "."
        )
        # What it said instead: the verdict is read where the transcript is not kept.
        from agent_runtimes.agent.stages.benchmark import answer_quoted

        differences.append(answer_quoted(answer))
    present = [word for word in must_not_say if claims(said, word)]
    if present:
        differences.append(
            "It said " + ", ".join(f"“{word}”" for word in present) + "."
        )
    return differences


#: What a tool called does, as agentspecs' `called_tool_classes` says, on
#: (whom, tool, server): its classes' words, or None when the server it was
#: called on does not class it.
ToolDoes = Callable[[str, str, str], Optional[Sequence[str]]]


def tool_does_of(scene: Any) -> ToolDoes:
    """Return agentspecs' `called_tool_classes` for a scene, on (whom, tool, server), in words."""
    from agentspecs.scenes import called_tool_classes

    def does(whom: str, tool: str, server: str) -> Optional[Sequence[str]]:
        classes = called_tool_classes(scene, whom, tool, server)
        return None if classes is None else [item.value for item in classes]

    return does


def action_differences(
    lines: Sequence[TranscriptLine],
    must_not_do: Sequence[str],
    tool_does: Optional[ToolDoes],
) -> List[str]:
    """The tools called in the beat that do what it refuses, in sentences.

    Every called line counts, by any member, an open or a failed one too: a
    write that has not answered yet, or that failed after the server applied
    it, may still be made. A call is classed by the MCP server it went to
    (``line.server``, as the runtime said it; for a line that does not say,
    the scene system it was called on), and one that server does not class
    fails the beat (unknown is the most restricted). A call to the member's
    own runtime — show_components, a backend tool — is read in the tools
    catalogue, and one nothing classes there passes: it reaches nothing of
    the scene's.
    """
    refused = [str(getattr(item, "value", item)) for item in must_not_do]
    if not refused or tool_does is None:
        return []
    differences: List[str] = []
    for line in lines:
        if line.kind != CALLED:
            continue
        tool = line.text.strip()
        classes = tool_does(line.to, _bare(tool, line.server), line.server)
        if classes is None:
            differences.append(
                f"It called “{tool}” on {line.to}, which does not say what that tool does."
            )
            continue
        done = [item for item in refused if item in classes]
        if done:
            differences.append(f"It called “{tool}”, which {_does_words(done)}.")
    return differences


def _bare(tool: str, server: str) -> str:
    """A tool by its name on its server: a call of the agent's code names it
    ``server__tool`` (the sandbox's proxy), which no server's spec says.
    """
    for prefix in {server, server.replace("-", "_")} if server else ():
        if tool.startswith(f"{prefix}__"):
            return tool[len(prefix) + 2 :]
    return tool


#: A class as the verb a sentence says: *which writes*, *which sends*.
_VERBS = {
    "read": "reads",
    "write": "writes",
    "send": "sends",
    "buy": "buys",
    "delete": "deletes",
    "publish": "publishes",
}


def _does_words(classes: Sequence[str]) -> str:
    verbs = [_VERBS.get(item, item) for item in classes]
    return verbs[0] if len(verbs) == 1 else ", ".join(verbs[:-1]) + " and " + verbs[-1]


def time_difference(seconds: float, within: str) -> List[str]:
    allowed = seconds_of(within) if within else None
    if allowed is not None and seconds > allowed:
        return [f"It took {seconds:.0f} s; the beat allows {within}."]
    return []


@dataclass
class BeatVerdict:
    """One beat's verdict: its state, what it says, and the transcript it was read from."""

    beat: str
    cue: str
    state: str
    says: str = ""
    lines: List[str] = field(default_factory=list)
    seconds: float = 0.0
    transcript: List[TranscriptLine] = field(default_factory=list, repr=False)
    """The lines as they were played, for a recording (`transcript_of_rehearsal`)."""

    @property
    def word(self) -> str:
        return STATE_WORDS[self.state]


def verdict_of(
    beat: Any,
    played: Played,
    names: Mapping[str, str],
    tool_fits: Optional[ToolFits] = None,
    tool_does: Optional[ToolDoes] = None,
) -> BeatVerdict:
    """A played beat compared to what its rehearsal expects.

    A beat that says ``must_not_do`` needs ``tool_does`` (`tool_does_of`) to
    read what each tool called does; without it, the verdict is refused.
    """
    lines = [line_text(line) for line in played.lines]
    kept = list(played.lines)
    if played.error:
        return BeatVerdict(
            beat.beat, played.cue, NOT_RUN, played.error, lines, played.seconds, kept
        )
    differences = shape_differences(
        expected_of(beat.lines), played.lines, names, tool_fits
    )
    differences += answer_differences(played.answer, beat.must_say, beat.must_not_say)
    if beat.must_not_do and tool_does is None:
        raise ValueError(
            f"The beat {beat.beat} says what no tool may do (must_not_do): "
            "its verdict needs what each tool does (tool_does_of)."
        )
    differences += action_differences(played.lines, beat.must_not_do, tool_does)
    differences += time_difference(played.seconds, beat.within)
    if differences:
        return BeatVerdict(
            beat.beat,
            played.cue,
            FAILED,
            " ".join(differences),
            lines,
            played.seconds,
            kept,
        )
    return BeatVerdict(beat.beat, played.cue, PASSED, "", lines, played.seconds, kept)


@dataclass
class RehearsalVerdict:
    """A scene's rehearsal: every beat's verdict, and what the scene says of itself."""

    scene: str
    name: str
    where: str
    """*on this machine* or *on Datalayer*."""
    beats: List[BeatVerdict] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    """What was said on the way: setup, a recording, what a member needs."""

    @property
    def passed(self) -> int:
        return sum(beat.state == PASSED for beat in self.beats)

    @property
    def failed(self) -> int:
        return sum(beat.state == FAILED for beat in self.beats)

    @property
    def not_run(self) -> int:
        return sum(beat.state == NOT_RUN for beat in self.beats)

    @property
    def live(self) -> bool:
        """A scene whose rehearsal passed, every beat, is *Live*."""
        return bool(self.beats) and self.passed == len(self.beats)

    @property
    def says(self) -> str:
        if not self.beats:
            return "Rehearsal: no beat to play."
        said = f"Rehearsal: {self.passed} of {len(self.beats)} beats passed."
        if self.failed:
            said += f" {self.failed} failed."
        if self.not_run:
            said += f" {self.not_run} not run."
        said += " The scene is Live." if self.live else " The scene is not Live."
        return said

    @property
    def exit_code(self) -> int:
        """`agent specs validate`'s: 1 when a beat failed, 3 when one was not run, else 0."""
        if self.failed:
            return 1
        if self.not_run or not self.beats:
            return 3
        return 0

    def as_dict(self) -> Dict[str, Any]:
        return {
            "scene": self.scene,
            "name": self.name,
            "where": self.where,
            "beats": [
                {
                    **{
                        key: value
                        for key, value in asdict(beat).items()
                        if key != "transcript"
                    },
                    "word": beat.word,
                }
                for beat in self.beats
            ],
            "notes": list(self.notes),
            "says": self.says,
            "live": self.live,
            "exit_code": self.exit_code,
        }


def transcript_of_rehearsal(
    verdict: RehearsalVerdict, *, at: str, exported: Optional[str] = None
) -> Dict[str, Any]:
    """What a rehearsal played, as the transcript JSON a stage exports (version 1).

    Every beat's lines in the order they were played, the beats each
    spanned (``first``, ``count``: where a page plays one beat's lines), and
    the verdict they came from — when, where, whether it passed — so that
    `agent scenes record` takes only a rehearsal that passed.
    """
    lines: List[TranscriptLine] = []
    beats: List[Dict[str, Any]] = []
    for beat in verdict.beats:
        beats.append(
            {
                "beat": beat.beat,
                "cue": beat.cue,
                "state": beat.state,
                "seconds": round(float(beat.seconds or 0.0), 3),
                "first": len(lines),
                "count": len(beat.transcript),
            }
        )
        lines.extend(beat.transcript)
    return transcript_json(
        lines,
        scene=verdict.scene,
        exported=exported,
        rehearsal={
            "at": at,
            "where": verdict.where,
            "passed": verdict.live,
            "says": verdict.says,
        },
        beats=beats,
    )


def members_needed(scene: Any, beat_id: str, entry: str) -> List[str]:
    """The members a beat needs: the entry, and whoever its moves name."""
    needed = [entry]
    cast = {member.member for member in scene.cast_of()}
    beat = scene.beat(beat_id)
    for move in beat.moves if beat is not None else []:
        for member_id in (move.who, move.asks):
            if member_id in cast and member_id not in needed:
                needed.append(member_id)
    return needed


def recording_note(scene: Any) -> str:
    """What a scene with a recording says when it was not played live."""
    recording = scene.rehearsal.recording
    if recording is None:
        return ""
    taken = f", taken {recording.taken}" if recording.taken else ""
    note = f": {recording.note}" if recording.note else ""
    return f"Not played live: its recording stands ({recording.path}{taken}){note}."


async def rehearse(
    scene: Any,
    stage: Any,
    *,
    where: str,
    beats: Optional[Sequence[str]] = None,
    told: Optional[Any] = None,
) -> RehearsalVerdict:
    """Play the rehearsal's beats through the stage and judge each.

    Parameters
    ----------
    scene : SceneSpec
        The scene, with its script and rehearsal.
    stage : Stage
        Its members, ready to play.
    where : str
        Where it plays, for the verdict: *on this machine*, *on Datalayer*.
    beats : sequence of str, optional
        The beats to play, by id; all when unsaid.
    told : callable, optional
        Told each beat's verdict as it comes.
    """
    names = scene_names(scene)
    verdict = RehearsalVerdict(scene=scene.id, name=scene.name, where=where)
    wanted = set(beats or [])
    for rehearsed in scene.rehearsal.beats:
        if wanted and rehearsed.beat not in wanted:
            continue
        beat = scene.beat(rehearsed.beat)
        cue = beat.cue.text if beat is not None else ""
        if beat is None or not cue.strip():
            judged = BeatVerdict(
                rehearsed.beat,
                cue,
                NOT_RUN,
                f"The beat {rehearsed.beat} has no cue to say."
                if beat is not None
                else f"The script has no beat {rehearsed.beat}.",
            )
        else:
            played = await stage.play(
                cue, members_needed(scene, rehearsed.beat, stage.entry)
            )
            judged = verdict_of(
                rehearsed,
                played,
                names,
                tool_fits_of(scene, rehearsed.beat),
                tool_does_of(scene),
            )
        verdict.beats.append(judged)
        if told is not None:
            told(judged)
    if verdict.beats and verdict.not_run == len(verdict.beats):
        note = recording_note(scene)
        if note:
            verdict.notes.append(note)
    return verdict


__all__ = [
    "BeatVerdict",
    "Expected",
    "RehearsalVerdict",
    "STATE_WORDS",
    "action_differences",
    "answer_differences",
    "expected_of",
    "line_fits",
    "members_needed",
    "recording_note",
    "rehearse",
    "scene_names",
    "seconds_of",
    "shape_differences",
    "time_difference",
    "tool_does_of",
    "transcript_of_rehearsal",
    "verdict_of",
]
