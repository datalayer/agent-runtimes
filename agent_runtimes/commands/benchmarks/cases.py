# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A benchmark's tasks: `agent benchmarks cases ls|add|update|rm`.

A task (a case of the evalset) is what the subject is asked, what it should
answer, and the evals that grade the answer. Each change makes a new version
of the benchmark. An imported benchmark's tasks are its framework's, and are
not edited here.
"""

from __future__ import annotations

import json
from typing import Any, Optional

import typer
from rich.table import Table

from agent_runtimes.commands.benchmarks import group
from agent_runtimes.commands.benchmarks.group import (
    api_key_option,
    billing_option,
    console,
    json_option,
    parse_json,
    print_json,
)

app = group.sub_app("cases", "Read and change the tasks of a benchmark.")


def _evaluators(values: list[str]) -> Optional[list[dict[str, Any]]]:
    evaluators = [parse_json(value, "--eval") for value in values]
    for item in evaluators:
        if not isinstance(item, dict):
            raise typer.BadParameter(
                '--eval takes a JSON object, as {"name": "contains"}.'
            )
    return evaluators or None


def _expected(text: Optional[str], as_json: Optional[str]) -> Any:
    if text is not None and as_json is not None:
        raise typer.BadParameter("Give --expected or --expected-json, not both.")
    return parse_json(as_json, "--expected-json") if as_json is not None else text


def _object(value: Optional[str], option: str) -> Optional[dict[str, Any]]:
    decoded = parse_json(value, option)
    if decoded is not None and not isinstance(decoded, dict):
        raise typer.BadParameter(f"{option} takes a JSON object.")
    return decoded


@app.command(name="ls")
def cases_ls(
    evalset_id: str = typer.Argument(..., help="The benchmark."),
    token: Optional[str] = api_key_option(),
    billing_entity_uid: Optional[str] = billing_option(),
    as_json: bool = json_option("the tasks"),
) -> None:
    """List the tasks of a benchmark."""
    payload = group.make_client(token=token).evals_list_cases(
        evalset_id, account_uid=billing_entity_uid
    )
    cases = [item for item in payload.get("cases") or [] if isinstance(item, dict)]
    if as_json:
        print_json(cases)
        return
    table = Table(title=f"Tasks of {evalset_id} ({len(cases)})")
    for column in ("ID", "Name", "Inputs", "Expected", "Evals"):
        table.add_column(column, style="cyan" if column == "ID" else "white")
    for case in cases:
        table.add_row(
            str(case.get("id", "")),
            str(case.get("name", "")),
            json.dumps(case.get("inputs") or {}, ensure_ascii=False)[:60],
            json.dumps(case.get("expected_output"), ensure_ascii=False)[:40],
            ", ".join(
                str(item.get("name") or "")
                for item in case.get("evaluators") or []
                if isinstance(item, dict)
            ),
        )
    console.print(table)


@app.command(name="add")
def cases_add(
    evalset_id: str = typer.Argument(..., help="The benchmark."),
    name: str = typer.Argument(..., help="The task's name."),
    inputs: Optional[str] = typer.Option(
        None,
        "--inputs",
        help='What the subject is given, a JSON object: {"prompt": "..."}.',
    ),
    expected: Optional[str] = typer.Option(
        None, "--expected", help="The answer expected, as text."
    ),
    expected_json: Optional[str] = typer.Option(
        None, "--expected-json", help="The answer expected, as JSON."
    ),
    evaluator: list[str] = typer.Option(
        [],
        "--eval",
        help='An eval of the catalogue grading this task, repeatable: {"name": "contains"}.',
    ),
    metadata: Optional[str] = typer.Option(
        None, "--metadata", help="Metadata, a JSON object."
    ),
    token: Optional[str] = api_key_option(),
    billing_entity_uid: Optional[str] = billing_option(),
    as_json: bool = json_option("the task added"),
) -> None:
    """Add a task to a benchmark."""
    payload = group.make_client(token=token).evals_create_case(
        evalset_id,
        name=name,
        inputs=_object(inputs, "--inputs"),
        expected_output=_expected(expected, expected_json),
        evaluators=_evaluators(evaluator),
        metadata=_object(metadata, "--metadata"),
        account_uid=billing_entity_uid,
    )
    case = payload.get("case") or {}
    if as_json:
        print_json(case)
        return
    console.print(f"Task {case.get('id')} {case.get('name')} added to {evalset_id}.")


@app.command(name="update")
def cases_update(
    evalset_id: str = typer.Argument(..., help="The benchmark."),
    case_id: str = typer.Argument(..., help="The task."),
    name: Optional[str] = typer.Option(None, "--name", help="A new name."),
    inputs: Optional[str] = typer.Option(
        None, "--inputs", help="What the subject is given, a JSON object."
    ),
    expected: Optional[str] = typer.Option(
        None, "--expected", help="The answer expected, as text."
    ),
    expected_json: Optional[str] = typer.Option(
        None, "--expected-json", help="The answer expected, as JSON."
    ),
    evaluator: list[str] = typer.Option(
        [],
        "--eval",
        help="An eval grading this task, repeatable: the evals given replace its evals.",
    ),
    metadata: Optional[str] = typer.Option(
        None, "--metadata", help="Metadata, a JSON object: it replaces the task's."
    ),
    token: Optional[str] = api_key_option(),
    billing_entity_uid: Optional[str] = billing_option(),
    as_json: bool = json_option("the task updated"),
) -> None:
    """Change a task of a benchmark: only what is given changes."""
    changes: dict[str, Any] = {
        key: value
        for key, value in (
            ("name", name),
            ("inputs", _object(inputs, "--inputs")),
            ("expected_output", _expected(expected, expected_json)),
            ("evaluators", _evaluators(evaluator)),
            ("metadata", _object(metadata, "--metadata")),
        )
        if value is not None
    }
    if not changes:
        console.print("[red]Nothing to change: give at least one option.[/red]")
        raise typer.Exit(1)
    payload = group.make_client(token=token).evals_update_case(
        evalset_id, case_id, changes=changes, account_uid=billing_entity_uid
    )
    if as_json:
        print_json(payload.get("case") or {})
        return
    console.print(f"Task {case_id} of {evalset_id} updated: {', '.join(changes)}.")


@app.command(name="rm")
def cases_rm(
    evalset_id: str = typer.Argument(..., help="The benchmark."),
    case_id: str = typer.Argument(..., help="The task."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Do not ask."),
    token: Optional[str] = api_key_option(),
    billing_entity_uid: Optional[str] = billing_option(),
    as_json: bool = json_option(),
) -> None:
    """Remove a task from a benchmark."""
    group.confirm(f"Remove task {case_id} from benchmark {evalset_id}?", yes)
    payload = group.make_client(token=token).evals_delete_case(
        evalset_id, case_id, account_uid=billing_entity_uid
    )
    if as_json:
        print_json(payload)
        return
    console.print(f"Task {case_id} removed from {evalset_id}.")
