# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Benchmarks of external frameworks: `agent benchmarks adapters ls|inspect|launch|reproduce`.

A framework's source (Inspect AI, Harbor...) is kept by its digest and
inspected in a sandbox; `agent benchmarks import` makes a benchmark of it,
`adapters launch` runs it with the tools approved by name, and
`adapters reproduce` prints the pinned command to run it on your own machine.
"""

from __future__ import annotations

import base64
import json
import tempfile
import time
from pathlib import Path
from typing import Any, Optional

import typer
from rich.table import Table

from agent_runtimes.commands.benchmarks import group
from agent_runtimes.commands.benchmarks.group import (
    api_key_option,
    console,
    json_option,
    print_json,
)
from agent_runtimes.evals.links import launch_url

app = group.sub_app(
    "adapters", "Inspect, launch and reproduce benchmarks of external frameworks."
)

INSPECTION_POLL_SECONDS = 2.0
INSPECTION_TIMEOUT_SECONDS = 600.0


@app.command(name="ls")
def adapters_ls(
    token: Optional[str] = api_key_option(),
    as_json: bool = json_option(),
) -> None:
    """List the external frameworks this deployment offers."""
    payload = group.make_client(token=token).evals_list_adapters()
    if as_json:
        print_json(payload)
        return
    table = Table(title="External frameworks")
    for column in ("Framework", "Framework version", "Adapter version", "Environment"):
        table.add_column(column)
    for item in payload.get("adapters") or []:
        table.add_row(
            str(item.get("framework")),
            str(item.get("framework_version")),
            str(item.get("adapter_version")),
            str(item.get("environment")),
        )
    console.print(table)


def _print_inspection(record: dict[str, Any]) -> None:
    found = record.get("inspection") or {}
    console.print(
        f"Inspection {record.get('uid')} [{record.get('status')}] source sha256:{record.get('digest')}"
    )
    console.print(
        f"{found.get('framework')} {found.get('framework_version')}, adapter {found.get('adapter_version')}"
    )
    console.print(
        f"tasks: {', '.join(found.get('entry_points') or [])}; {len(found.get('cases') or [])} cases"
    )
    table = Table(title="Capabilities")
    for column in ("Status", "Kind", "Component", "Why"):
        table.add_column(column)
    for item in found.get("capabilities") or []:
        table.add_row(
            str(item.get("status")),
            str(item.get("kind")),
            str(item.get("component")),
            str(item.get("reason") or ""),
        )
    console.print(table)


def source_bytes(
    source: Optional[Path], *, git: str, commit: str, subfolder: str, registry: str
) -> tuple[bytes, str]:
    """A source as the archive it is kept as: fetched here if it is remote."""
    from agent_runtimes.evals.adapters.harbor_sources import (
        SourceNotFetched,
        fetch_git,
        fetch_registry,
    )
    from agent_runtimes.evals.adapters.source import pack_source

    if sum([source is not None, bool(git), bool(registry)]) != 1:
        console.print("[red]Name one source: a path, --git, or --registry.[/red]")
        raise typer.Exit(1)
    if source is not None:
        if source.is_dir():
            return pack_source(source), f"{source.name}.tar.gz"
        return source.read_bytes(), source.name
    with tempfile.TemporaryDirectory() as directory:
        into = Path(directory) / "source"
        try:
            root = (
                fetch_git(git, commit, into, path=subfolder)
                if git
                else fetch_registry(registry, into)
            )
        except SourceNotFetched as error:
            console.print(f"[red]{error}[/red]")
            raise typer.Exit(1) from None
        return pack_source(root), "fetched.tar.gz"


def inspected_source(
    client: Any,
    framework: str,
    data: bytes,
    filename: str,
    task_arg: list[str],
    *,
    wait: bool = True,
) -> dict[str, Any]:
    """A source kept by its digest and inspected in a sandbox: what was found."""
    task_args = {
        name: json.loads(value)
        for name, _, value in (item.partition("=") for item in task_arg)
    }
    answer = client.evals_inspect_source(
        framework=framework,
        filename=filename,
        content_base64=base64.b64encode(data).decode(),
        options={"task_args": task_args},
    )
    record = answer.get("inspection") or {}
    deadline = time.monotonic() + INSPECTION_TIMEOUT_SECONDS
    while wait and record.get("status") == "pending":
        if time.monotonic() >= deadline:
            console.print(
                f"[red]No answer yet: follow inspection {record.get('uid')}.[/red]"
            )
            raise typer.Exit(1)
        time.sleep(INSPECTION_POLL_SECONDS)
        record = (
            client.evals_get_inspection(str(record.get("uid"))).get("inspection") or {}
        )
    return record


def import_selection(
    entry_point: list[str],
    model: list[str],
    scorer: Optional[str],
    threshold: Optional[float],
    limit: Optional[int],
    name: Optional[str],
) -> dict[str, Any]:
    """What of a source to import, as the service takes it."""
    aggregation: dict[str, Any] = {}
    if scorer:
        aggregation["scorer"] = scorer
    if threshold is not None:
        aggregation["threshold"] = threshold
    return {
        key: value
        for key, value in {
            "entry_points": entry_point,
            "models": model,
            "aggregation": aggregation,
            "limit": limit,
            "name": name,
        }.items()
        if value
    }


@app.command(name="inspect")
def adapters_inspect(
    framework: str = typer.Argument(
        ..., help="The framework, as `agent benchmarks adapters ls` names it."
    ),
    source: Optional[Path] = typer.Argument(
        None, exists=True, help="An archive, or a directory to pack."
    ),
    git: str = typer.Option("", "--git", help="A Harbor repository, fetched here."),
    commit: str = typer.Option("", "--commit", help="The full commit of `--git`."),
    subfolder: str = typer.Option("", "--path", help="The folder of `--git` to read."),
    registry: str = typer.Option(
        "", "--registry", help="A Harbor registry reference, pinned, fetched here."
    ),
    token: Optional[str] = api_key_option(),
    task_arg: list[str] = typer.Option(
        [], "--task-arg", help="name=json, as the task takes it."
    ),
    wait: bool = typer.Option(
        True, "--wait/--no-wait", help="Wait for the sandbox's answer."
    ),
    as_json: bool = json_option(),
) -> None:
    """Keep a source by its digest and inspect it in a sandbox."""
    client = group.make_client(token=token)
    data, filename = source_bytes(
        source, git=git, commit=commit, subfolder=subfolder, registry=registry
    )
    record = inspected_source(client, framework, data, filename, task_arg, wait=wait)
    if as_json:
        print_json(record)
    elif record.get("status") == "failed":
        console.print(f"[red]The source could not be read:[/red] {record.get('error')}")
    else:
        _print_inspection(record)
    if record.get("status") == "failed":
        raise typer.Exit(1)


def _external_launch_body(
    client: Any, evalset_id: str, *, tool: list[str], concurrency: int
) -> tuple[list[str], dict[str, Any]]:
    experiments = [
        item
        for item in (
            client.evals_list_experiments(evalset_id=evalset_id).get("experiments")
            or []
        )
    ]
    return [str(item.get("uid")) for item in experiments], {
        "concurrency": concurrency,
        "tools": list(tool),
    }


@app.command(name="launch")
def adapters_launch(
    evalset_id: str = typer.Argument(..., help="The imported benchmark."),
    token: Optional[str] = api_key_option(),
    tool: list[str] = typer.Option(
        [], "--tool", help="A tool this launch approves, by name."
    ),
    concurrency: int = typer.Option(1, "--concurrency", min=1),
    budget: Optional[float] = typer.Option(
        None,
        "--budget",
        min=0,
        help="Credits this launch may spend; a run stops there.",
    ),
    agentspec_uid: str = typer.Option(
        "",
        "--agent-uid",
        help="The agent its model calls are metered under, if it has one.",
    ),
    deployment_uid: str = typer.Option(
        "", "--deployment-uid", help="That agent's deployment, if it has one."
    ),
    as_json: bool = json_option(),
) -> None:
    """Launch an imported benchmark: every experiment, the tools approved by name."""
    client = group.make_client(token=token)
    experiment_ids, config = _external_launch_body(
        client, evalset_id, tool=tool, concurrency=concurrency
    )
    if budget is not None:
        config["budget"] = budget
    if agentspec_uid or deployment_uid:
        config["application"] = {
            "agentspec_uid": agentspec_uid,
            "deployment_uid": deployment_uid,
        }
    plan = client.evals_validate_launch(
        evalset_id, experiment_ids=experiment_ids, config=config
    )
    if not plan.get("ok"):
        for problem in plan.get("problems") or []:
            if problem.get("severity") == "error":
                console.print(f"[red]{problem.get('message')}[/red]")
        raise typer.Exit(1)
    payload = client.evals_create_launch(
        evalset_id, experiment_ids=experiment_ids, config=config
    )
    if as_json:
        print_json(payload)
        return
    launch = payload.get("launch") or {}
    console.print(f"Launch {launch.get('uid')} {launch_url(str(launch.get('uid')))}")
    console.print(str(plan.get("metering") or ""))


@app.command(name="reproduce")
def adapters_reproduce(
    evalset_id: str = typer.Argument(..., help="The imported benchmark."),
    token: Optional[str] = api_key_option(),
    tool: list[str] = typer.Option(
        [], "--tool", help="A tool the launch would approve."
    ),
    as_json: bool = json_option("the command"),
) -> None:
    """Print the pinned framework command that runs this benchmark on your machine."""
    client = group.make_client(token=token)
    experiment_ids, config = _external_launch_body(
        client, evalset_id, tool=tool, concurrency=1
    )
    plan = client.evals_validate_launch(
        evalset_id, experiment_ids=experiment_ids, config=config
    )
    reproduction = str((plan.get("external_plan") or {}).get("reproduction") or "")
    if not reproduction:
        console.print("[red]This benchmark was not imported from a framework.[/red]")
        raise typer.Exit(1)
    if as_json:
        print_json({"reproduction": reproduction})
        return
    typer.echo(reproduction)


@group.app.command(name="import", rich_help_panel=group.SUITES)
def benchmarks_import(
    framework: str = typer.Argument(
        ..., help="The framework, as `agent benchmarks adapters ls` names it."
    ),
    source: Optional[Path] = typer.Argument(
        None, exists=True, help="An archive, or a directory to pack."
    ),
    git: str = typer.Option("", "--git", help="A Harbor repository, fetched here."),
    commit: str = typer.Option("", "--commit", help="The full commit of `--git`."),
    subfolder: str = typer.Option("", "--path", help="The folder of `--git` to read."),
    registry: str = typer.Option(
        "", "--registry", help="A Harbor registry reference, pinned, fetched here."
    ),
    task_arg: list[str] = typer.Option(
        [], "--task-arg", help="name=json, as the task takes it."
    ),
    entry_point: list[str] = typer.Option(
        [], "--entry-point", help="A task; every one when none is named."
    ),
    model: list[str] = typer.Option(
        [],
        "--model",
        help="A catalogue model of AI Inference (bedrock:..., alibaba:...): one experiment each.",
    ),
    scorer: Optional[str] = typer.Option(
        None, "--scorer", help="The scorer that is the headline."
    ),
    threshold: Optional[float] = typer.Option(
        None, "--threshold", help="The score a task must reach to pass."
    ),
    limit: Optional[int] = typer.Option(None, "--limit", min=1, help="How many tasks."),
    name: Optional[str] = typer.Option(None, "--name", help="The benchmark's name."),
    token: Optional[str] = api_key_option(),
    as_json: bool = json_option("the benchmark imported"),
) -> None:
    """Import a benchmark from a framework, its source inspected in a sandbox."""
    client = group.make_client(token=token)
    data, filename = source_bytes(
        source, git=git, commit=commit, subfolder=subfolder, registry=registry
    )
    record = inspected_source(client, framework, data, filename, task_arg)
    if record.get("status") != "ready":
        console.print(f"[red]The source could not be read:[/red] {record.get('error')}")
        raise typer.Exit(1)
    payload = client.evals_import_external(
        inspection_id=str(record.get("uid")),
        selection=import_selection(entry_point, model, scorer, threshold, limit, name),
    )
    if as_json:
        print_json(payload)
        return
    evalset = payload.get("evalset") or {}
    console.print(
        f"Benchmark {evalset.get('uid')} {evalset.get('name')}: "
        f"{len(evalset.get('cases') or [])} tasks, source sha256:{record.get('digest')}"
    )
    for experiment in payload.get("experiments") or []:
        console.print(f"  experiment {experiment.get('uid')} {experiment.get('name')}")
