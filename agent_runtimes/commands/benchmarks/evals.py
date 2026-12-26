# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The eval catalogue: `agent benchmarks evals ls|show|evaluate`.

An eval is one comparison of the catalogue (`contains`, `equals`,
`llm-judge`...): it grades one task's answer (a case eval) or a whole run (a
report eval). A benchmark's tasks name the evals that grade them. `evaluate`
grades outputs against a spec on this machine, with nothing sent.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

import typer
from rich.table import Table

from agent_runtimes.commands.benchmarks import group
from agent_runtimes.commands.benchmarks.group import console, json_option, print_json
from agent_runtimes.evals.links import evals_catalogue_url
from agent_runtimes.evals.remote.evals import load_evalset_spec

app = group.sub_app("evals", "List the eval catalogue and grade outputs with it here.")


@app.command(name="ls")
def evals_ls(
    as_json: bool = json_option("the catalogue"),
) -> None:
    """List the evals of the catalogue."""
    from agent_runtimes.specs.evals import list_eval_specs

    specs = list_eval_specs()
    if as_json:
        print_json([spec.model_dump() for spec in specs])
        return
    table = Table(title=f"Evals ({len(specs)})")
    for column in ("ID", "Category", "Grades", "Executable", "Cost"):
        table.add_column(column, style="cyan" if column == "ID" else "white")
    for spec in specs:
        table.add_row(
            spec.id,
            spec.category,
            "a task" if spec.evaluator_type == "case" else "a run (report)",
            "yes" if spec.executable else "not yet",
            spec.cost_tier,
        )
    console.print(table)
    console.print(f"Open: {evals_catalogue_url()}")


@app.command(name="show")
def evals_show(
    eval_id: str = typer.Argument(..., help="The eval, as `ls` names it."),
    as_json: bool = json_option("the eval"),
) -> None:
    """Show an eval of the catalogue: what it grades, what it needs, its defaults."""
    from agent_runtimes.specs.evals import EVAL_CATALOG, get_eval_spec

    spec = get_eval_spec(eval_id)
    if spec is None:
        console.print(
            f"[red]No eval {eval_id} in the catalogue:[/red] {', '.join(EVAL_CATALOG)}."
        )
        raise typer.Exit(1)
    if as_json:
        print_json(spec.model_dump())
        return
    console.print(f"[bold]{spec.name}[/bold] {spec.id} {spec.version}")
    if spec.description:
        console.print(spec.description)
    console.print(
        f"{spec.category}, grades {'a task' if spec.evaluator_type == 'case' else 'a run (report)'}, "
        f"output {spec.output_kind}, cost {spec.cost_tier}, latency {spec.latency}, "
        f"{'executable on the platform' if spec.executable else 'not executable on the platform yet'}."
    )
    console.print(f"Requires: {', '.join(spec.requires) or 'nothing'}")
    console.print(
        f"Default config: {json.dumps(spec.default_config, ensure_ascii=False)}"
    )
    console.print(f"Class: {spec.pydantic_class}")
    if spec.source:
        console.print(f"Source: {spec.source}")


@app.command(name="evaluate")
def evals_evaluate(
    evalset_spec: str = typer.Argument(
        ..., help="Path to an evalset spec JSON file (with cases and evaluators)."
    ),
    outputs_file: str = typer.Option(
        ...,
        "--outputs",
        help='JSON file of agent outputs aligned with the evalset cases (list of strings or {text} objects, or {"outputs": [...]}).',
    ),
    statuses_file: Optional[str] = typer.Option(
        None,
        "--statuses",
        help="Optional JSON file of per-case run statuses aligned with cases.",
    ),
    output_file: Optional[str] = typer.Option(
        None, "--output", help="Write the computed metrics JSON to this file."
    ),
    as_json: bool = json_option("the metrics"),
) -> None:
    """Grade agent outputs against a spec's evals, here.

    Grades the provided outputs against an evalset spec using the shared evals
    API (``agent_runtimes.evals.remote.evaluate_evalset``) and emits run metrics
    (``case_results`` + ``evaluator_results``). Callers produce outputs and
    delegate all evaluator execution here instead of re-implementing it.
    """
    spec = load_evalset_spec(evalset_spec, require_cases=True)
    outputs_payload = json.loads(Path(outputs_file).read_text(encoding="utf-8"))
    if isinstance(outputs_payload, dict) and "outputs" in outputs_payload:
        outputs = outputs_payload["outputs"]
    else:
        outputs = outputs_payload
    if not isinstance(outputs, list):
        raise typer.BadParameter(
            '--outputs must be a JSON list (or {"outputs": [...]}).'
        )
    statuses: Optional[list] = None
    if statuses_file:
        statuses_payload = json.loads(Path(statuses_file).read_text(encoding="utf-8"))
        if isinstance(statuses_payload, dict) and "statuses" in statuses_payload:
            statuses_payload = statuses_payload["statuses"]
        if statuses_payload is not None and not isinstance(statuses_payload, list):
            raise typer.BadParameter("--statuses must be a JSON list.")
        statuses = statuses_payload

    from agent_runtimes.evals.remote.evaluators import evaluate_evalset

    metrics = evaluate_evalset(spec, outputs, statuses=statuses)

    if output_file:
        Path(output_file).write_text(
            json.dumps(metrics, indent=2) + "\n", encoding="utf-8"
        )
        console.print(f"[green]Metrics written:[/green] {output_file}")

    if as_json:
        print_json(metrics)
        return

    summary = Table(title="Metrics")
    summary.add_column("Metric", style="cyan")
    summary.add_column("Value", style="white")
    summary.add_row("Pass rate", f"{float(metrics.get('pass_rate', 0.0)):.2%}")
    summary.add_row("Cases", str(metrics.get("total_cases", 0)))
    summary.add_row("Passed", str(metrics.get("passed", 0)))
    summary.add_row("Failed", str(metrics.get("failed", 0)))
    summary.add_row("Avg score", f"{float(metrics.get('avg_score', 0.0)):.4f}")
    console.print(summary)

    evaluator_results = metrics.get("evaluator_results") or []
    if evaluator_results:
        evaluators_table = Table(title="Evals")
        evaluators_table.add_column("Eval", style="cyan")
        evaluators_table.add_column("Scope", style="white")
        evaluators_table.add_column("Score", style="white")
        evaluators_table.add_column("Passed", style="white")
        evaluators_table.add_column("Summary", style="white")
        for item in evaluator_results:
            if not isinstance(item, dict):
                continue
            score = item.get("score")
            passed = bool(item.get("passed"))
            evaluators_table.add_row(
                str(item.get("name", "")),
                str(item.get("scope", "")),
                "n/a" if score is None else f"{float(score):.4f}",
                f"[{'green' if passed else 'red'}]{'pass' if passed else 'fail'}[/{'green' if passed else 'red'}]",
                str(item.get("summary", "")),
            )
        console.print(evaluators_table)
