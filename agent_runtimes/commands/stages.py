# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Stages: `agent stages …`.

A Stage is something of the catalogue put on stage (`agentspecs.stages`): a
scene played whole, one agent, a Battle, or a benchmark played case by
case. A playable benchmark (`agentspecs.benchmarks`: its cases bundled in
the catalogue) is a Stage of its own even when no Stage names it: its id is
the benchmark's.

- ``agent stages ls`` lists the Stages, and the playable benchmarks no
  Stage names, each with what it stages.
- ``agent stages show <stage>`` says what a benchmark Stage plays: its
  agent, its people, and each case with the policy in force for it and its
  turns (``--json``: the play itself, as the catalogue holds it).
- ``agent stages rehearse <stage>`` plays a benchmark Stage, every case in
  order, each an act: on this machine (the default) with agent-shield's
  tool rules deciding each call over the case's policy; with ``--cloud`` in
  sessions of the agent on its runtime (``--sessions-address
  <member>=<runtime>/api/v1/agents/<AGENT_ULID>/sessions``), each person
  with their own token, as they hold it signed in (``--persona-token
  id=TOKEN``, or ``DATALAYER_STAGE_PERSONA_TOKEN_<ID>``): the path anybody
  who talks to a shared agent takes. Each person has let the agent act in
  their name first (at its address: *Let it act in my name*), so the
  gateway decides each call for them; what it decided is read from its
  record with their token, and a held call is settled at ai-agents by the
  person who may: a call held for an organization's owners by one of them,
  with their own token. On Datalayer the policy in force is the organization's
  own: whoever plays a case sets the case's ``policy`` first (``--case``
  plays one). A benchmark whose people set a rule is told the uid of the
  organization and of each team (``--organization``, ``--team``). A case
  that goes on from what an earlier one made (``needs``) is played once
  that case passed in the same rehearsal, and said not run otherwise;
  played case by case, the rehearsal's word is given to each (``--run``)
  and the cases that passed so far are named (``--after``). A scene's
  Stage is rehearsed by its scene (``agent scenes rehearse``).
"""

from __future__ import annotations

import asyncio
import json
import os
import re
from typing import Any, Callable, Dict, List, Optional, Tuple

import typer
from rich.console import Console

app = typer.Typer(
    name="stages",
    help="List the Stages, show what a benchmark Stage plays, and rehearse it.",
    invoke_without_command=True,
    pretty_exceptions_show_locals=False,
)

console = Console(soft_wrap=True)

_MARKS = {"passed": "[green]✓[/green]", "failed": "[red]✗[/red]", "not_run": "·"}

#: What a rehearsal's word is made of (``--run``): it is said in turns, and written in the books as a reference.
RUN_SHAPE = re.compile(r"^[a-z0-9]{4,24}$")

#: Where the agent's sessions are served, by member: ``DATALAYER_STAGE_SESSIONS_ADDRESS_<MEMBER>``.
SESSIONS_ADDRESS_VARIABLE = "DATALAYER_STAGE_SESSIONS_ADDRESS_"

#: The deployment the agent serves, by member: ``DATALAYER_STAGE_DEPLOYMENT_UID_<MEMBER>``.
DEPLOYMENT_VARIABLE = "DATALAYER_STAGE_DEPLOYMENT_UID_"

#: The organization whose tool rules a ``rule`` turn sets, and each team's uid by name.
ORGANIZATION_VARIABLE = "DATALAYER_STAGE_ORGANIZATION_UID"
TEAM_VARIABLE = "DATALAYER_STAGE_TEAM_UID_"


def _variable(prefix: str, name: str) -> str:
    return prefix + "".join(
        character if character.isalnum() else "_" for character in name.upper()
    )


def sessions_address_variable(member: str) -> str:
    """Name the variable a member's sessions address is read from."""
    return _variable(SESSIONS_ADDRESS_VARIABLE, member)


def team_variable(team: str) -> str:
    """Name the variable a team's uid is read from."""
    return _variable(TEAM_VARIABLE, team)


@app.callback()
def stages_callback(ctx: typer.Context) -> None:
    if ctx.invoked_subcommand is None:
        typer.echo(ctx.get_help())


def benchmark_stage_of(name: str) -> Tuple[str, Any]:
    """The Stage a name plays, and its benchmark: a Stage that stages one, or a playable benchmark itself.

    Refused in a sentence: a Stage that stages a scene, an agent or a Battle,
    a benchmark that is not playable, or nothing of the catalogue.
    """
    from agentspecs.benchmarks import get_benchmark, list_benchmarks
    from agentspecs.stages import STAGE_CATALOGUE, get_stage, staged_of

    stage = get_stage(name)
    if stage is not None:
        if not stage.benchmark:
            kind = stage.kind.value
            how = (
                f"rehearse its scene with `agent scenes rehearse {stage.scene.split(':')[0]}`"
                if stage.scene
                else "it is not rehearsed here"
            )
            raise typer.BadParameter(
                f"The Stage {stage.id} stages a {kind}, not a benchmark: {how}."
            )
        return stage.id, staged_of(stage)
    card = get_benchmark(name)
    if card is not None:
        if not card.playable:
            raise typer.BadParameter(
                f"The benchmark {card.id} is not playable as a Stage: its cases are not in the catalogue."
            )
        return card.id, card
    known = sorted(
        {stage.id for stage in STAGE_CATALOGUE.values() if stage.benchmark}
        | {card.id for card in list_benchmarks(playable=True)}
    )
    raise typer.BadParameter(
        f"No benchmark Stage {name!r}; they are {', '.join(known) or 'none'}."
    )


@app.command(name="ls")
def stages_ls(
    as_json: bool = typer.Option(False, "--json", help="Print the list as JSON."),
) -> None:
    """The Stages of the catalogue, and the playable benchmarks no Stage names."""
    from agentspecs.benchmarks import list_benchmarks
    from agentspecs.stages import list_stages

    rows: List[Dict[str, Any]] = [
        {
            "id": stage.id,
            "name": stage.name,
            "emoji": stage.emoji,
            "kind": stage.kind.value,
            "stages": stage.stages,
            "public": stage.public,
            "deployments": dict(stage.deployments),
        }
        for stage in list_stages()
    ]
    named = {
        stage.benchmark.split(":")[0] for stage in list_stages() if stage.benchmark
    }
    rows += [
        {
            "id": card.id,
            "name": card.name,
            "emoji": card.emoji,
            "kind": "benchmark",
            "stages": f"{card.id}:{card.version}",
            "public": False,
            "deployments": {},
        }
        for card in list_benchmarks(playable=True)
        if card.id not in named
    ]
    if as_json:
        typer.echo(json.dumps(rows, indent=2, ensure_ascii=False))
        return
    for row in rows:
        console.print(
            f"{row['emoji']}  [bold]{row['name']}[/bold] ({row['id']}): a {row['kind']}, {row['stages']}",
            highlight=False,
        )


def _policy_words(policy: Any) -> str:
    """A policy in one line: each layer's rules, and the approvers."""
    if policy is None:
        return "none"
    said = policy.model_dump(mode="json", exclude_defaults=True)
    return json.dumps(said, ensure_ascii=False) if said else "none"


@app.command(name="show")
def stages_show(
    stage_name: str = typer.Argument(
        ..., metavar="STAGE", help="A benchmark Stage, or a playable benchmark, by id."
    ),
    as_json: bool = typer.Option(
        False,
        "--json",
        help="Print the play as JSON: agent, systems, people, policy, cases.",
    ),
) -> None:
    """What a benchmark Stage plays: its agent, its people, and each case with its policy."""
    stage_id, card = benchmark_stage_of(stage_name)
    play = card.play
    if as_json:
        typer.echo(
            json.dumps(
                {
                    "stage": stage_id,
                    "benchmark": card.id,
                    "name": card.name,
                    "play": play.model_dump(mode="json", by_alias=True),
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return
    agent = play.agent
    console.print(
        f"{play.emoji}  [bold]{card.name}[/bold] ({stage_id}): {agent.face} {agent.shown_name} ({agent.spec})",
        highlight=False,
    )
    for person in play.persons():
        console.print(
            f"   {person.face} {person.name}{', ' + person.role if person.role else ''}"
            f"{' (' + person.team + ')' if person.team else ''}",
            highlight=False,
        )
    for case in play.cases:
        console.print(
            f"  {case.emoji} [bold]{case.name}[/bold] ({case.id})", highlight=False
        )
        console.print(f"      Policy: {_policy_words(case.policy)}", highlight=False)
        for turn in case.turns:
            console.print(
                f"      {turn.id}: {turn.person} {turn.kind.value}s {turn.text!r}"
                + (
                    f" in the session '{turn.session}'"
                    if turn.session and turn.asks
                    else ""
                )
                + (" (refused)" if turn.refused else ""),
                highlight=False,
            )


def _named(given: List[str], option: str, takes: str) -> Dict[str, str]:
    """What an option said several times names: each ``name=value``."""
    named: Dict[str, str] = {}
    for item in given:
        if "=" not in item:
            raise typer.BadParameter(f"{option} takes {takes}, not {item!r}.")
        name, value = item.split("=", 1)
        named[name.strip()] = value.strip()
    return named


def _of_member(given: List[str], member: str, option: str, prefix: str) -> str:
    """What an option says of the agent's member (``member=VALUE``), else its variable; empty when unsaid."""
    said = _named(given, option, "member=VALUE").get(member, "")
    return said or (os.environ.get(_variable(prefix, member)) or "").strip()


def _team_uids(given: List[str], play: Any) -> Dict[str, str]:
    """Each team's uid, by the name the benchmark gives it: ``--team NAME=UID``, else its variable."""
    teams = {person.team for person in play.persons() if person.team}
    found = {
        team: (os.environ.get(team_variable(team)) or "").strip() for team in teams
    }
    found.update(_named(given, "--team", "NAME=UID"))
    return {team: uid for team, uid in found.items() if uid}


def benchmark_stage_in_cloud(
    play: Any,
    *,
    tokens: Dict[str, str],
    sessions_address: str,
    ai_agents_url: Optional[str] = None,
    deployment_uid: str = "",
    organization_uid: str = "",
    team_uids: Optional[Dict[str, str]] = None,
    run: str = "",
) -> Any:
    """Put a benchmark on Datalayer: the agent's sessions on its runtime, each person with their own token.

    Refused in a sentence when a person's token or the sessions' address is missing.
    """
    from agent_runtimes.agent.stages.benchmark import BenchmarkStage
    from agent_runtimes.agent.stages.desks import CloudDesk, DeskRefused
    from agent_runtimes.commands.tool_approvals import _resolve_base_url

    member = play.agent.member
    if not sessions_address:
        raise typer.BadParameter(
            f"On Datalayer the agent '{member}' is asked in sessions on the runtime of a deployment shared "
            f"with every person: say where they are served with --sessions-address "
            f"{member}=<runtime>/api/v1/agents/<AGENT_ULID>/sessions (or {sessions_address_variable(member)}); "
            "no runtime is launched for it."
        )
    try:
        desk = CloudDesk(
            play,
            tokens=tokens,
            ai_agents_url=_resolve_base_url(ai_agents_url),
            sessions_address=sessions_address,
            deployment_uid=deployment_uid,
            organization_uid=organization_uid,
            team_uids=team_uids,
        )
    except DeskRefused as refused:
        raise typer.BadParameter(str(refused)) from None
    return BenchmarkStage(play, desk, run=run)


def say_case(verdict: Any) -> None:
    """One case's verdict, then each turn's, indented."""
    said = f" — {verdict.says}" if verdict.says else ""
    console.print(
        f"  {_MARKS[verdict.state]} {verdict.emoji} {verdict.name} ({verdict.case}){said}",
        highlight=False,
    )
    for turn in verdict.turns:
        why = f" — {turn.says}" if turn.says else ""
        console.print(
            f"      {_MARKS[turn.state]} {turn.beat}: {turn.word}{why}", highlight=False
        )
        for line in turn.lines:
            console.print(f"          {line}", highlight=False)


@app.command(name="rehearse")
def stages_rehearse(
    stage_name: str = typer.Argument(
        ..., metavar="STAGE", help="A benchmark Stage, or a playable benchmark, by id."
    ),
    cloud: bool = typer.Option(
        False,
        "--cloud",
        help="Play it on Datalayer: in sessions of the agent on its runtime, each person with their own token.",
    ),
    cases: List[str] = typer.Option(
        None, "--case", help="A case to play, by id; every case, in order, when unsaid."
    ),
    persona_token: List[str] = typer.Option(
        None,
        "--persona-token",
        help=(
            "With --cloud: a person's own token, as they hold it signed in, as id=TOKEN (or "
            "DATALAYER_STAGE_PERSONA_TOKEN_<ID>). Each person talks to the agent, settles a held call and sets a rule with theirs."
        ),
    ),
    sessions_address: List[str] = typer.Option(
        None,
        "--sessions-address",
        help=(
            "With --cloud: where the agent's sessions are served, "
            "as member=<runtime>/api/v1/agents/<AGENT_ULID>/sessions (or DATALAYER_STAGE_SESSIONS_ADDRESS_<MEMBER>)."
        ),
    ),
    deployment: List[str] = typer.Option(
        None,
        "--deployment",
        help=(
            "With --cloud: the deployment the agent serves, as member=UID (or DATALAYER_STAGE_DEPLOYMENT_UID_<MEMBER>): "
            "a session opened by somebody it is shared with is the deployment's."
        ),
    ),
    organization: str = typer.Option(
        "",
        "--organization",
        help="With --cloud, for a benchmark that sets a rule: the organization's uid (or DATALAYER_STAGE_ORGANIZATION_UID).",
    ),
    team: List[str] = typer.Option(
        None,
        "--team",
        help="With --cloud, for a benchmark that sets a team's rule: its uid, as NAME=UID (or DATALAYER_STAGE_TEAM_UID_<NAME>).",
    ),
    run: str = typer.Option(
        "",
        "--run",
        help=(
            "The rehearsal's word, said for {run} in a turn's words: lowercase letters and digits. A new one when unsaid; "
            "said when a rehearsal is played case by case, so that a case finds what an earlier one made."
        ),
    ),
    after: List[str] = typer.Option(
        None,
        "--after",
        help=(
            "A case that passed already in this rehearsal (with --run), by id: a case that needs it is played. "
            "Without it, a case that needs one not played here is said not run."
        ),
    ),
    as_json: bool = typer.Option(False, "--json", help="Print the verdict as JSON."),
) -> None:
    """Play a benchmark Stage, every case in order, and judge each turn.

    Each case is an act: its turns played as one story, its people in their
    own names, each turn judged once the case is over (the lines it shows,
    the words it must and must not say, the decisions of the tool rules).
    On this machine the policy in force is the case's; on Datalayer it is
    the organization's, set first by whoever plays the case (`show --json`
    says each case's), and each person has let the agent act in their name.
    A case that needs an earlier one is played once that case passed in
    the same rehearsal, and is said not run otherwise.

    Exit 1 when a case failed, 3 when one was not run, 0 when every case passed.
    """
    from agent_runtimes.agent.stages.benchmark import (
        CLOUD,
        HERE,
        BenchmarkStage,
        rehearse_benchmark,
    )
    from agent_runtimes.agent.stages.desks import LocalDesk, persona_tokens
    from agent_runtimes.commands.agentspecs import _quiet

    stage_id, card = benchmark_stage_of(stage_name)
    play = card.play
    known = [case.id for case in play.cases]
    for case in cases or []:
        if case not in known:
            raise typer.BadParameter(
                f"The benchmark {card.id} has no case {case!r}; its cases are {', '.join(known)}."
            )
    for case in after or []:
        if case not in known:
            raise typer.BadParameter(
                f"The benchmark {card.id} has no case {case!r} to come after; its cases are {', '.join(known)}."
            )
    if after and not run:
        raise typer.BadParameter(
            "--after names cases of a rehearsal played case by case: say its word with --run."
        )
    if run and not RUN_SHAPE.match(run):
        raise typer.BadParameter(
            f"--run takes 4 to 24 lowercase letters and digits, not {run!r}."
        )
    if persona_token and not cloud:
        raise typer.BadParameter(
            "--persona-token is for --cloud: on this machine each person is named by a token in their name."
        )
    where = CLOUD if cloud else HERE
    if cloud:
        try:
            tokens = persona_tokens(
                persona_token or [], [person.id for person in play.persons()]
            )
        except ValueError as refused:
            raise typer.BadParameter(str(refused)) from None
        member = play.agent.member
        player = benchmark_stage_in_cloud(
            play,
            tokens=tokens,
            sessions_address=_of_member(
                sessions_address or [],
                member,
                "--sessions-address",
                SESSIONS_ADDRESS_VARIABLE,
            ),
            deployment_uid=_of_member(
                deployment or [], member, "--deployment", DEPLOYMENT_VARIABLE
            ),
            organization_uid=organization
            or (os.environ.get(ORGANIZATION_VARIABLE) or "").strip(),
            team_uids=_team_uids(team or [], play),
            run=run,
        )
    else:
        player = BenchmarkStage(play, LocalDesk(play), run=run)
    if not as_json:
        console.print(
            f"{play.emoji}  [bold]{card.name}[/bold] ({stage_id}), rehearsed {where}",
            highlight=False,
        )
    told: Optional[Callable[[Any], None]] = None if as_json else say_case
    with _quiet():
        verdict = asyncio.run(
            rehearse_benchmark(
                stage_id,
                card,
                player,
                where=where,
                cases=cases or None,
                told=told,
                after=after or None,
            )
        )
    if cloud:
        verdict.notes.append(
            "On Datalayer the policy in force is the organization's: each case's is in the verdict, to set before it plays; "
            "each person has let the agent act in their name."
        )
    if as_json:
        typer.echo(json.dumps(verdict.as_dict(), indent=2, ensure_ascii=False))
    else:
        for note in verdict.notes:
            console.print(f"  · {note}", highlight=False)
        colour = "green" if verdict.live else ("red" if verdict.failed else "yellow")
        console.print(f"  [{colour}]{verdict.says}[/{colour}]", highlight=False)
    if verdict.exit_code:
        raise typer.Exit(verdict.exit_code)
