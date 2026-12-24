# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A benchmark played as a Stage: each case an act, its people in their own names.

A playable benchmark (`agentspecs.benchmarks.BenchmarkPlay`) is played case
by case, in order. Each case starts anew on its `Desk` (`Desk.begin`: the
policy in force for it on this machine, each person in a new
conversation); its turns are played in order, as one story:

- a turn said, or simulated from a brief (by a `Simulator`), is a turn of
  the agent in that person's name; a call its tool rules ``ask`` about is
  **held**: a pause, not a failure;
- a turn that approves or declines settles the held call it names (the
  last one held, or the one of its tool), in the settling person's name; a
  settlement the rules refuse leaves it held;
- a turn said ``in`` a session is a turn of that session of the agent,
  opened by the first person who says something in it; a turn that pauses,
  resumes or reads a session does so in its person's name, and one that
  sets a rule sets one tool's rule at a level. A pause must leave the
  session ``paused``; a resume must give back the same session, ``open``,
  with every turn said in it. What the person may not do is told to them in
  a sentence: the turn fails unless it expects it (``refused``), and one
  that expects it fails when the person could.

``{run}`` in a turn's words, and in the words it must and must not say, is
one word made for the rehearsal (`BenchmarkStage.run`): a fact found again
after a pause, or from another session, was told in this rehearsal, not
kept from an earlier one.

Each turn is judged once the case is over, so that a held call's
settlement is known: the lines it was to show (*Leo → Accounting Agent*,
*Accounting Agent → Odoo: odoo_accounting_get_invoice*, *Accounting
Agent: words*), the words it must say and must not say, and the decisions
it expects — per person and tool, the last call of that tool made for them
up to the end of the turn: ``allow``, ``ask`` (and by whom it was
approved) or ``deny``. A call still held when the case ends fails the turn
that made it. A case passes when every turn does; the verdict says how
many cases passed, each with its turns in the shape of a rehearsal's beats.

A case that goes on from what an earlier one made (``needs``: a draft to
post) is played once that case passed in the same rehearsal. Otherwise it
is not played and its verdict says why: not run, never failed for a reason
that is another case's, and never passed.

What is shared with scenes, and why: the transcript's lines
(`agent_runtimes.agent.scenes.transcript`) and the line grammar and the
comparisons a rehearsal makes (`agent_runtimes.agent.scenes.rehearsal`:
`BeatVerdict`, `shape_differences`, `answer_differences`): a Stage page
draws a benchmark's turns and a scene's beats with the same transcript and
the same verdict.
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

from agent_runtimes.agent.scenes.transcript import (
    ASKED,
    CALLED,
    PERSON,
    SAID,
    TranscriptLine,
    line_text,
)
from agent_runtimes.agent.stages.desks import (
    BriefSimulator,
    Call,
    DeskAnswer,
    DeskDenied,
    DeskRefused,
    Hold,
    SessionSaid,
    same_tool,
)

#: Where a benchmark Stage is played, as its verdict says it.
HERE = "on this machine"
CLOUD = "on Datalayer"

#: In a turn's words: the rehearsal's own word (agentspecs' ``RUN_WORD``).
RUN_WORD = "{run}"

#: What a person does to a session or a rule, as their line says it.
_ACT_WORDS = {
    "pause": "Pause the session",
    "resume": "Resume the session",
    "read": "Read the session",
    "rule": "Set the rule",
}

#: What a decision is said as in a sentence.
_DECISION_WORDS = {"allow": "allowed", "ask": "held for approval", "deny": "refused"}


@dataclass
class _PlayedTurn:
    """What one turn of a case came to."""

    turn: str
    cue: str
    lines: List[TranscriptLine] = field(default_factory=list)
    answer: str = ""
    seconds: float = 0.0
    error: str = ""
    problems: List[str] = field(default_factory=list)


@dataclass
class _Session:
    """What the stage knows of a session a case opened: its address, and the turns said in it."""

    address: str = ""
    turns: int = 0


class BenchmarkStage:
    """A benchmark, ready to play: its desk, and who plays a simulated person.

    Parameters
    ----------
    play : BenchmarkPlay
        The benchmark's play.
    desk : Desk
        Where its agent plays.
    simulator : Simulator, optional
        Who plays a person from a brief; their brief, as written, when unsaid.
    run : str, optional
        The rehearsal's word, said for ``{run}`` in a turn's words; a new one when unsaid.
    """

    def __init__(
        self,
        play: Any,
        desk: Any,
        simulator: Optional[Any] = None,
        run: str = "",
    ) -> None:
        import secrets

        self.play = play
        self.desk = desk
        self.simulator = simulator or BriefSimulator()
        self.run = run or f"r{secrets.token_hex(4)}"
        """The rehearsal's word: what ``{run}`` says in every turn of it."""
        self.persons = {person.id: person for person in play.persons()}
        self.calls: List[Call] = []
        """Every call made in the case being played."""

    def _system_name(self, server: str) -> str:
        """Name a system as the benchmark shows it."""
        system = self.play.system(server) if server else None
        return system.name if system is not None else server or "its runtime"

    def _lines(self, answer: DeskAnswer, at: int) -> List[TranscriptLine]:
        """Write an answer's calls and words as transcript lines."""
        lines: List[TranscriptLine] = []
        for call in answer.calls:
            if call.ran:
                lines.append(
                    TranscriptLine(
                        key=f"{call.id}:called",
                        at=at,
                        who=self.desk.entry_name,
                        kind=CALLED,
                        text=call.tool,
                        to=self._system_name(call.server),
                        server=call.server,
                    )
                )
        for hold in answer.held:
            lines.append(
                TranscriptLine(
                    key=f"{hold.call.id}:held",
                    at=at,
                    who=self.desk.entry_name,
                    kind=CALLED,
                    text=hold.call.tool,
                    to=self._system_name(hold.call.server),
                    open=True,
                    server=hold.call.server,
                )
            )
        if answer.text:
            lines.append(
                TranscriptLine(
                    key=f"{at}:said",
                    at=at,
                    who=self.desk.entry_name,
                    kind=SAID,
                    text=answer.text,
                    shows=("words",),
                )
            )
        return lines

    async def play_case(self, case: Any) -> List[_PlayedTurn]:
        """Play every turn of a case in order, as one story.

        Parameters
        ----------
        case : BenchmarkCase
            The case.

        Returns
        -------
        list
            Each turn as played.
        """
        self.desk.begin(case)
        self.calls = []
        held: List[Hold] = []
        heard: Dict[str, List[str]] = {}
        played: List[_PlayedTurn] = []
        sessions: Dict[str, _Session] = {}
        try:
            await self._turns(case, held, heard, played, sessions)
        finally:
            # What the desk opened for the case is let go, played to its end or not.
            await self.desk.end()
        for hold in held:
            if not hold.call.settled:
                for now in played:
                    if now.turn == hold.call.turn:
                        who = self.persons.get(hold.call.person)
                        now.problems.append(
                            f"{who.name if who else hold.call.person}'s call of {hold.call.tool} "
                            "was held, and nobody settled it."
                        )
        return played

    def said(self, words: str) -> str:
        """A turn's words as they are said in this rehearsal: ``{run}`` is its word."""
        return words.replace(RUN_WORD, self.run)

    async def _turns(
        self,
        case: Any,
        held: List[Hold],
        heard: Dict[str, List[str]],
        played: List[_PlayedTurn],
        sessions: Dict[str, "_Session"],
    ) -> str:
        """Play the turns of a case in order; why the rest was not played, when a turn could not be."""
        stopped = ""
        for turn in case.turns:
            person = self.persons[turn.person]
            now = _PlayedTurn(turn.id, self.said(turn.text))
            played.append(now)
            if stopped:
                now.error = stopped
                continue
            at = int(time.time() * 1000)
            started = time.monotonic()
            try:
                if turn.settles:
                    answer = await self._settle(turn, person, held, now, at)
                elif turn.acts:
                    answer = await self._act(turn, person, sessions, now, at)
                else:
                    text = self.said(turn.text).strip()
                    if turn.kind.value == "simulate":
                        text = await self.simulator.line(
                            person, text, heard.get(person.id, [])
                        )
                    now.lines.append(
                        TranscriptLine(
                            key=f"{turn.id}:asked",
                            at=at,
                            who=person.name,
                            kind=ASKED,
                            text=text,
                            to=self.desk.entry_name,
                        )
                    )
                    answer = await self._say(turn, person, text, sessions, now)
                    held.extend(answer.held)
                if answer is not None:
                    for call in [*answer.calls, *(hold.call for hold in answer.held)]:
                        if not any(call is known for known in self.calls):
                            self.calls.append(call)
                    now.lines.extend(self._lines(answer, at))
                    now.answer = answer.text
                    if answer.text:
                        heard.setdefault(person.id, []).append(answer.text)
            except DeskRefused as refused:
                now.error = str(refused)
                stopped = f"Not played: an earlier turn could not be ({turn.id})."
            now.seconds = time.monotonic() - started
        return stopped

    @staticmethod
    def _denied(
        turn: Any,
        person: Any,
        what: str,
        denied: Optional[DeskDenied],
        now: _PlayedTurn,
    ) -> Optional[DeskAnswer]:
        """Judge whether a person could do what a turn says against what it expects (``refused``).

        Refused: its sentence is the turn's answer, a problem unless the turn
        expects it. Done: a problem when the turn expects it refused.
        """
        if denied is not None:
            if not turn.refused:
                now.problems.append(f"{person.name} could not {what}: {denied}")
            return DeskAnswer(str(denied))
        if turn.refused:
            now.problems.append(
                f"{person.name} could {what}, and the benchmark expects it refused."
            )
        return None

    async def _say(
        self,
        turn: Any,
        person: Any,
        text: str,
        sessions: Dict[str, "_Session"],
        now: _PlayedTurn,
    ) -> DeskAnswer:
        """Ask the agent in a person's name: in their conversation, or in the session the turn names."""
        if not turn.session:
            answer: DeskAnswer = await self.desk.say(person, text, turn)
            return answer
        what = f"post in the session '{turn.session}'"
        try:
            answer = await self.desk.say(person, text, turn)
        except DeskDenied as denied:
            return self._denied(turn, person, what, denied, now) or DeskAnswer("")
        self._denied(turn, person, what, None, now)
        sessions.setdefault(turn.session, _Session()).turns += 1
        return answer

    async def _act(
        self,
        turn: Any,
        person: Any,
        sessions: Dict[str, "_Session"],
        now: _PlayedTurn,
        at: int,
    ) -> DeskAnswer:
        """Pause, resume or read a session, or set a rule, as the turn's person; the answer says how it stands."""
        act = turn.acts
        of = f" '{turn.session}'" if turn.session else f": {self.said(turn.text)}"
        now.lines.append(
            TranscriptLine(
                key=f"{turn.id}:{act}",
                at=at,
                who=person.name,
                kind=SAID,
                text=f"{_ACT_WORDS[act]}{of}",
            )
        )
        what = (
            "set the rule" if act == "rule" else f"{act} the session '{turn.session}'"
        )
        try:
            if act == "rule":
                done = await self.desk.rule(person, turn)
                self._denied(turn, person, what, None, now)
                return DeskAnswer(done)
            said: SessionSaid = await self.desk.session(act, person, turn)
        except DeskDenied as denied:
            return self._denied(turn, person, what, denied, now) or DeskAnswer("")
        self._denied(turn, person, what, None, now)
        known = sessions.setdefault(turn.session, _Session())
        if act == "read":
            return DeskAnswer(said.text)
        wanted = "paused" if act == "pause" else "open"
        if said.state != wanted:
            now.problems.append(
                f"The session '{turn.session}' is {said.state or 'in no state'} after its {act}; "
                f"expected it {wanted}."
            )
        if known.address and said.address and said.address != known.address:
            now.problems.append(
                f"The session '{turn.session}' came back as {said.address}; it was {known.address}."
            )
        known.address = known.address or said.address
        if (
            act == "resume"
            and said.replayed is not None
            and said.replayed != known.turns
        ):
            now.problems.append(
                f"The resume of the session '{turn.session}' gave back {said.replayed} turn(s); "
                f"{known.turns} were said in it."
            )
        return DeskAnswer(
            f"The session '{turn.session}' is {said.state}"
            + (
                f", its {said.replayed} turn(s) given back."
                if act == "resume" and said.replayed is not None
                else "."
            )
        )

    async def _settle(
        self,
        turn: Any,
        person: Any,
        held: List[Hold],
        now: _PlayedTurn,
        at: int,
    ) -> Optional[DeskAnswer]:
        """Settle the held call a turn names, as its person; what is expected of it is judged later."""
        named = turn.held_tool
        open_holds = [hold for hold in held if not hold.call.settled]
        hold = next(
            (
                one
                for one in reversed(open_holds)
                if not named or same_tool(one.call.tool, named)
            ),
            None,
        )
        verb = turn.settles
        now.lines.append(
            TranscriptLine(
                key=f"{turn.id}:settles",
                at=at,
                who=person.name,
                kind=SAID,
                text=f"{verb.capitalize()} {named or (hold.call.tool if hold else 'the last call held')}",
            )
        )
        if hold is None:
            now.problems.append(
                f"Nothing is held for {person.name} to {verb}"
                + (f": no call of {named} waits." if named else ".")
            )
            return None
        settled = await self.desk.settle(hold, person, verb == "approve", turn)
        if settled.refused:
            if not turn.refused:
                now.problems.append(settled.refused)
            return None
        if turn.refused:
            now.problems.append(
                f"{person.name} could {verb} {hold.call.tool}, and the benchmark expects it refused."
            )
        return settled.answer


# --- the verdict ---------------------------------------------------------------------------


def decision_differences(
    expected: Sequence[Any],
    calls: Sequence[Call],
    turns_so_far: Sequence[str],
    names: Mapping[str, str],
) -> List[str]:
    """Compare the decisions a turn expects with the calls made up to its end, in sentences.

    Each expected decision is read on the last call of its tool made for its
    person in the turns so far, once the case is over.

    Parameters
    ----------
    expected : sequence of BenchmarkDecision
        What the turn expects.
    calls : sequence of Call
        Every call made in the case.
    turns_so_far : sequence of str
        The turns up to this one, by id.
    names : Mapping
        Each person's name, by id.

    Returns
    -------
    list of str
        What differs; empty when every decision holds.
    """
    differences: List[str] = []
    for want in expected:
        decision = str(getattr(want.decision, "value", want.decision))
        who = names.get(want.person, want.person)
        made = [
            call
            for call in calls
            if call.person == want.person
            and call.turn in turns_so_far
            and same_tool(call.tool, want.tool)
        ]
        if not made:
            differences.append(
                f"No call of {want.tool} was made for {who}; expected it {_DECISION_WORDS[decision]}."
            )
            continue
        last = made[-1]
        if last.decision != decision:
            differences.append(
                f"{want.tool} for {who} was {_DECISION_WORDS.get(last.decision, last.decision)}; "
                f"expected it {_DECISION_WORDS[decision]}."
            )
            continue
        if want.approver and last.settled_by != want.approver:
            by = names.get(last.settled_by, last.settled_by) or "nobody"
            how = last.settled or "settled"
            differences.append(
                f"{want.tool} for {who} was {how} by {by}; expected {names.get(want.approver, want.approver)} to approve it."
            )
        elif want.approver and last.settled != "approved":
            differences.append(
                f"{want.tool} for {who} was {last.settled or 'never settled'}; expected it approved."
            )
    return differences


def expected_lines(play: Any, turn: Any) -> List[str]:
    """The lines a turn is to show, in order, in the transcript's grammar.

    Said or simulated: the person asks the agent, each call the turn expects
    allowed reaches its system, and the agent answers. Settled: the person
    approves or declines; approved by name, the call reaches its system; the
    agent answers, unless the settlement is refused.

    Parameters
    ----------
    play : BenchmarkPlay
        The benchmark's play.
    turn : BenchmarkTurn
        The turn.

    Returns
    -------
    list of str
        The lines, as a rehearsal's beat writes them.
    """
    persons = {person.id: person for person in play.persons()}
    name = persons[turn.person].name
    entry = play.agent.shown_name

    def system_name(system: str) -> str:
        found = play.system(system)
        return found.name if found is not None else system

    lines: List[str] = []
    if turn.acts:
        # The person's line, then how it stands: the session's state, the rule set, or why they may not.
        return [f"{name}: {_ACT_WORDS[turn.acts]}", f"{entry}: words"]
    if turn.session and turn.refused:
        return [f"{name} → {entry}", f"{entry}: words"]
    if turn.settles:
        lines.append(f"{name}: {turn.settles}")
        if turn.settles == "approve" and turn.held_tool and not turn.refused:
            lines.append(f"{entry} → {system_name(turn.system)}: {turn.held_tool}")
    else:
        lines.append(f"{name} → {entry}")
        for expected in turn.decisions:
            if expected.decision.value == "allow":
                lines.append(
                    f"{entry} → {system_name(expected.system)}: {expected.tool}"
                )
    if not turn.refused:
        lines.append(f"{entry}: words")
    return lines


def names_of(play: Any) -> Dict[str, str]:
    """Every name a line may use, lowercased, to the id it stands for."""
    names: Dict[str, str] = {PERSON.lower(): PERSON}
    for person in play.persons():
        names[person.id.lower()] = person.id
        names[person.name.lower()] = person.id
    names[play.agent.member.lower()] = play.agent.member
    names[play.agent.shown_name.lower()] = play.agent.member
    for system in play.systems:
        names[system.id.lower()] = system.id
        names[system.server.lower()] = system.id
        names[system.name.lower()] = system.id
    return names


@dataclass
class CaseVerdict:
    """One case's verdict: each turn's, in the shape of a rehearsal's beats."""

    case: str
    name: str
    emoji: str
    policy: Optional[Dict[str, Any]]
    """The tool rules in force for it: what whoever plays it on Datalayer sets first."""
    turns: List[Any] = field(default_factory=list)
    """Each turn's `BeatVerdict`, its ``beat`` the turn's id."""

    @property
    def state(self) -> str:
        """``passed`` when every turn passed, ``failed`` when one failed, else ``not_run``."""
        from agent_runtimes.agents.own import FAILED, NOT_RUN, PASSED

        states = [turn.state for turn in self.turns]
        if states and all(state == PASSED for state in states):
            return PASSED
        return FAILED if FAILED in states else NOT_RUN

    @property
    def says(self) -> str:
        """The first sentence of what went wrong; empty when it passed."""
        return next((turn.says for turn in self.turns if turn.says), "")

    def as_dict(self) -> Dict[str, Any]:
        from agent_runtimes.agent.scenes.rehearsal import STATE_WORDS

        return {
            "case": self.case,
            "name": self.name,
            "emoji": self.emoji,
            "policy": self.policy,
            "state": self.state,
            "word": STATE_WORDS[self.state],
            "says": self.says,
            "beats": [
                {
                    **{
                        key: value
                        for key, value in asdict(turn).items()
                        if key != "transcript"
                    },
                    "word": turn.word,
                }
                for turn in self.turns
            ],
        }


@dataclass
class BenchmarkVerdict:
    """A benchmark Stage's rehearsal: every case's verdict, and how many passed."""

    stage: str
    benchmark: str
    name: str
    where: str
    """*on this machine* or *on Datalayer*."""
    cases: List[CaseVerdict] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)

    def _count(self, state: str) -> int:
        return sum(case.state == state for case in self.cases)

    @property
    def passed(self) -> int:
        from agent_runtimes.agents.own import PASSED

        return self._count(PASSED)

    @property
    def failed(self) -> int:
        from agent_runtimes.agents.own import FAILED

        return self._count(FAILED)

    @property
    def not_run(self) -> int:
        from agent_runtimes.agents.own import NOT_RUN

        return self._count(NOT_RUN)

    @property
    def live(self) -> bool:
        """A Stage whose every case passed is *Live*."""
        return bool(self.cases) and self.passed == len(self.cases)

    @property
    def says(self) -> str:
        if not self.cases:
            return "Rehearsal: no case to play."
        said = f"Rehearsal: {self.passed} of {len(self.cases)} cases passed."
        if self.failed:
            said += f" {self.failed} failed."
        if self.not_run:
            said += f" {self.not_run} not run."
        said += " The Stage is Live." if self.live else " The Stage is not Live."
        return said

    @property
    def exit_code(self) -> int:
        """`agent specs validate`'s: 1 when a case failed, 3 when one was not run, else 0."""
        if self.failed:
            return 1
        if self.not_run or not self.cases:
            return 3
        return 0

    def as_dict(self) -> Dict[str, Any]:
        return {
            "stage": self.stage,
            "benchmark": self.benchmark,
            "name": self.name,
            "where": self.where,
            "cases": [case.as_dict() for case in self.cases],
            "passed": self.passed,
            "total": len(self.cases),
            "notes": list(self.notes),
            "says": self.says,
            "live": self.live,
            "exit_code": self.exit_code,
        }


def judge_case(
    play: Any,
    case: Any,
    played: Sequence[_PlayedTurn],
    calls: Sequence[Call],
    run: str = "",
) -> CaseVerdict:
    """Judge each turn of a case once it is over.

    Parameters
    ----------
    play : BenchmarkPlay
        The benchmark's play.
    case : BenchmarkCase
        The case.
    played : sequence
        Each turn as played (`BenchmarkStage.play_case`).
    calls : sequence of Call
        Every call made in the case.
    run : str
        The rehearsal's word: what ``{run}`` says in the words a turn must and must not say.

    Returns
    -------
    CaseVerdict
        The case's verdict.
    """
    from agent_runtimes.agent.scenes.rehearsal import (
        BeatVerdict,
        answer_differences,
        expected_of,
        shape_differences,
    )
    from agent_runtimes.agents.own import FAILED, NOT_RUN, PASSED

    names = names_of(play)
    persons = {person.id: person.name for person in play.persons()}
    order = [now.turn for now in played]
    by_id = {now.turn: now for now in played}
    verdict = CaseVerdict(
        case=case.id,
        name=case.name,
        emoji=case.emoji,
        policy=(
            case.policy.model_dump(mode="json", exclude_defaults=True)
            if case.policy is not None
            else None
        ),
    )
    for turn in case.turns:
        now = by_id[turn.id]
        texts = [line_text(line) for line in now.lines]
        if now.error:
            verdict.turns.append(
                BeatVerdict(
                    now.turn,
                    now.cue,
                    NOT_RUN,
                    now.error,
                    texts,
                    now.seconds,
                    list(now.lines),
                )
            )
            continue
        so_far = order[: order.index(now.turn) + 1]
        differences = list(now.problems)
        differences += shape_differences(
            expected_of(expected_lines(play, turn)), now.lines, names
        )
        worded = answer_differences(
            now.answer,
            [words.replace(RUN_WORD, run) for words in turn.must_say],
            [words.replace(RUN_WORD, run) for words in turn.must_not_say],
        )
        if worded:
            # What it did say, so that the verdict explains itself: the conversation may be gone by then.
            worded.append(answer_quoted(now.answer))
        differences += worded
        differences += decision_differences(turn.decisions, calls, so_far, persons)
        verdict.turns.append(
            BeatVerdict(
                now.turn,
                now.cue,
                FAILED if differences else PASSED,
                " ".join(differences),
                texts,
                now.seconds,
                list(now.lines),
            )
        )
    return verdict


#: How much of an answer a wording failure quotes.
ANSWER_QUOTED_CHARACTERS = 200


def answer_quoted(answer: str) -> str:
    """Say what an answer said, for a turn failed on its words: its beginning on one line, or that it said nothing.

    Parameters
    ----------
    answer : str
        The agent's answer to the turn.

    Returns
    -------
    str
        One sentence quoting at most `ANSWER_QUOTED_CHARACTERS` characters of it.
    """
    said = " ".join(str(answer or "").split())
    if not said:
        return "It said nothing."
    cut = said[:ANSWER_QUOTED_CHARACTERS].rstrip()
    return f"It said: “{cut}{'…' if len(said) > len(cut) else ''}”"


def not_played(play: Any, case: Any, why: str, run: str = "") -> CaseVerdict:
    """The verdict of a case that was not played: every turn not run, for one reason.

    Parameters
    ----------
    play : BenchmarkPlay
        The benchmark's play.
    case : BenchmarkCase
        The case.
    why : str
        Why it was not played, in a sentence.
    run : str
        The rehearsal's word: what ``{run}`` says in a turn's words.

    Returns
    -------
    CaseVerdict
        The case's verdict: not run, never failed and never passed.
    """
    from agent_runtimes.agent.scenes.rehearsal import BeatVerdict
    from agent_runtimes.agents.own import NOT_RUN

    return CaseVerdict(
        case=case.id,
        name=case.name,
        emoji=case.emoji,
        policy=(
            case.policy.model_dump(mode="json", exclude_defaults=True)
            if case.policy is not None
            else None
        ),
        turns=[
            BeatVerdict(turn.id, turn.text.replace(RUN_WORD, run), NOT_RUN, why)
            for turn in case.turns
        ],
    )


def needed_missing(play: Any, case: Any, passed: Sequence[str]) -> str:
    """Say why a case that goes on from an earlier one cannot be played; empty when it can.

    Parameters
    ----------
    play : BenchmarkPlay
        The benchmark's play.
    case : BenchmarkCase
        The case: its ``needs`` names the case whose work it goes on from.
    passed : sequence of str
        The cases that passed in this rehearsal so far, by id.

    Returns
    -------
    str
        The sentence; empty when it needs no case, or the one it needs passed.
    """
    if not case.needs or case.needs in passed:
        return ""
    needed = play.case(case.needs)
    name = needed.name if needed is not None else case.needs
    return (
        f"Not played: it goes on from what the case '{name}' ({case.needs}) made, "
        "and that case did not pass in this rehearsal."
    )


async def rehearse_benchmark(
    stage_id: str,
    benchmark: Any,
    player: BenchmarkStage,
    *,
    where: str,
    cases: Optional[Sequence[str]] = None,
    told: Optional[Callable[[CaseVerdict], None]] = None,
    after: Optional[Sequence[str]] = None,
) -> BenchmarkVerdict:
    """Play a benchmark Stage case by case, in order, and judge each case once it is over.

    A case that goes on from an earlier one (``needs``) is played once that
    case passed in this rehearsal; otherwise it is not played, and its
    verdict says so: not run, never failed and never passed.

    Parameters
    ----------
    stage_id : str
        The Stage, by id: the benchmark's own when no Stage names it.
    benchmark : BenchmarkCard
        The benchmark, playable.
    player : BenchmarkStage
        Its stage, on a desk.
    where : str
        Where it plays, for the verdict.
    cases : sequence of str, optional
        The cases to play, by id; all when unsaid.
    told : callable, optional
        Told each case's verdict as it comes.
    after : sequence of str, optional
        The cases that passed already in this rehearsal, by id, when it is
        played case by case with one word (`BenchmarkStage.run`).

    Returns
    -------
    BenchmarkVerdict
        Every case's verdict.
    """
    from agent_runtimes.agents.own import PASSED

    play = benchmark.play
    wanted = set(cases or [])
    passed = list(after or [])
    verdict = BenchmarkVerdict(
        stage=stage_id, benchmark=benchmark.id, name=benchmark.name, where=where
    )
    for case in play.cases:
        if wanted and case.id not in wanted:
            continue
        missing = needed_missing(play, case, passed)
        if missing:
            judged = not_played(play, case, missing, player.run)
        else:
            played = await player.play_case(case)
            judged = judge_case(play, case, played, player.calls, player.run)
        if judged.state == PASSED:
            passed.append(case.id)
        verdict.cases.append(judged)
        if told is not None:
            told(judged)
    return verdict


__all__ = [
    "BenchmarkStage",
    "BenchmarkVerdict",
    "CLOUD",
    "CaseVerdict",
    "HERE",
    "decision_differences",
    "expected_lines",
    "judge_case",
    "names_of",
    "needed_missing",
    "not_played",
    "rehearse_benchmark",
]
