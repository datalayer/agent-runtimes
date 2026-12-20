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
  tool rules deciding each call over the case's policy; with ``--cloud`` at
  the agent's deployment (``--address <member>=URL``), each person asked
  with their own key (``--persona-key id=KEY``, or
  ``DATALAYER_STAGE_PERSONA_KEY_<ID>``), a held call settled at ai-agents by
  the person who may. On Datalayer the policy in force is the
  organization's own: whoever plays a case sets the case's ``policy``
  first (``--case`` plays one). A scene's Stage is rehearsed by its scene
  (``agent scenes rehearse``).
"""

from __future__ import annotations

import asyncio
import json
import os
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

#: The variable the agent's address is read from, by member: ``DATALAYER_STAGE_ADDRESS_<MEMBER>``.
ADDRESS_VARIABLE = "DATALAYER_STAGE_ADDRESS_"


def address_variable(member: str) -> str:
    """Name the variable a member's address is read from."""
    return ADDRESS_VARIABLE + member.upper().replace("-", "_")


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
    """What a benchmark Stage plays: its agent, its people, each case with its policy and its turns."""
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
                + (" (refused)" if turn.refused else ""),
                highlight=False,
            )


def _addresses_of(given: List[str], member: str) -> Dict[str, str]:
    """Where the agent is served over A2A: ``--address member=URL``, else its variable."""
    addresses: Dict[str, str] = {}
    if os.environ.get(address_variable(member)):
        addresses[member] = os.environ[address_variable(member)].strip()
    for item in given:
        if "=" not in item:
            raise typer.BadParameter(f"--address takes member=URL, not {item!r}.")
        named, url = item.split("=", 1)
        addresses[named.strip()] = url.strip()
    return addresses


def benchmark_stage_in_cloud(
    play: Any,
    *,
    keys: Dict[str, str],
    addresses: Dict[str, str],
    ai_agents_url: Optional[str] = None,
) -> Any:
    """Put a benchmark on Datalayer: the agent at its address, each person with their key.

    Refused in a sentence when the address or a key is missing.
    """
    from agent_runtimes.agent.stages.benchmark import BenchmarkStage
    from agent_runtimes.agent.stages.desks import CloudDesk, DeskRefused
    from agent_runtimes.commands.tool_approvals import _resolve_base_url

    member = play.agent.member
    address = addresses.get(member, "")
    if not address:
        raise typer.BadParameter(
            f"On Datalayer the agent '{member}' is asked at a deployment shared with every person: "
            f"give it with --address {member}=URL (or {address_variable(member)}); no runtime is launched for it."
        )
    try:
        desk = CloudDesk(
            play,
            address=address,
            keys=keys,
            ai_agents_url=_resolve_base_url(ai_agents_url),
        )
    except DeskRefused as refused:
        raise typer.BadParameter(str(refused)) from None
    return BenchmarkStage(play, desk)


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
        help="Play it on Datalayer: the agent at its deployment, each person with their own key.",
    ),
    cases: List[str] = typer.Option(
        None, "--case", help="A case to play, by id; every case, in order, when unsaid."
    ),
    addresses: List[str] = typer.Option(
        None,
        "--address",
        help="With --cloud: where the agent is served over A2A, as member=URL (or DATALAYER_STAGE_ADDRESS_<MEMBER>).",
    ),
    persona_key: List[str] = typer.Option(
        None,
        "--persona-key",
        help=(
            "With --cloud: a person's key, as id=KEY (or DATALAYER_STAGE_PERSONA_KEY_<ID>). "
            "Each person is asked in their own name, and settles a held call with their key."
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
    says each case's).

    Exit 1 when a case failed, 3 when one was not run, 0 when every case passed.
    """
    from agent_runtimes.agent.stages.benchmark import (
        CLOUD,
        HERE,
        BenchmarkStage,
        rehearse_benchmark,
    )
    from agent_runtimes.agent.stages.desks import LocalDesk, persona_keys
    from agent_runtimes.commands.agentspecs import _quiet

    stage_id, card = benchmark_stage_of(stage_name)
    play = card.play
    known = [case.id for case in play.cases]
    for case in cases or []:
        if case not in known:
            raise typer.BadParameter(
                f"The benchmark {card.id} has no case {case!r}; its cases are {', '.join(known)}."
            )
    if persona_key and not cloud:
        raise typer.BadParameter(
            "--persona-key is for --cloud: on this machine each person is named by a token in their name."
        )
    where = CLOUD if cloud else HERE
    if cloud:
        try:
            keys = persona_keys(
                persona_key or [], [person.id for person in play.persons()]
            )
        except ValueError as refused:
            raise typer.BadParameter(str(refused)) from None
        player = benchmark_stage_in_cloud(
            play, keys=keys, addresses=_addresses_of(addresses or [], play.agent.member)
        )
    else:
        player = BenchmarkStage(play, LocalDesk(play))
    if not as_json:
        console.print(
            f"{play.emoji}  [bold]{card.name}[/bold] ({stage_id}), rehearsed {where}",
            highlight=False,
        )
    told: Optional[Callable[[Any], None]] = None if as_json else say_case
    with _quiet():
        verdict = asyncio.run(
            rehearse_benchmark(
                stage_id, card, player, where=where, cases=cases or None, told=told
            )
        )
    if cloud:
        verdict.notes.append(
            "On Datalayer the policy in force is the organization's: each case's is in the verdict, to set before it plays."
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
