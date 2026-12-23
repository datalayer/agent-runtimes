# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Benchmarks commands for Datalayer CLI.

A benchmark is an evalset of the AI Agents service: `ls`, `show`, `create`,
`update` and `rm` read and change them, `import` brings one from a
framework, `publish` and `unpublish` share it, `download` fetches its source.
"""

import json
import sys
from pathlib import Path
from typing import Any, Optional

import typer
from datalayer_core.utils.urls import DatalayerURLs
from rich.console import Console
from rich.table import Table

from agent_runtimes.commands import evals as evals_commands

# Create a Typer app for benchmarks commands
app = typer.Typer(
    name="benchmarks",
    help="Manage benchmarks.",
    invoke_without_command=True,
    pretty_exceptions_show_locals=False,
)

console = Console()


@app.callback()
def benchmarks_callback(ctx: typer.Context) -> None:
    """Manage benchmark commands."""
    if ctx.invoked_subcommand is None:
        typer.echo(ctx.get_help())


def _billing_entity_option() -> Any:
    return typer.Option(
        None,
        "--billing-entity-uid",
        help="Billing Entity UID context (organization/team/user).",
    )


def _print_json(payload: Any) -> None:
    typer.echo(json.dumps(payload, indent=2, ensure_ascii=False))


@app.command(name="ls")
def benchmarks_ls(
    q: Optional[str] = typer.Option(None, "--q", help="Search query."),
    kind: Optional[str] = typer.Option(
        None, "--kind", help="Only this kind (batch/interactive)."
    ),
    run_environment: Optional[str] = typer.Option(
        None, "--run-environment", help="Only this run environment (ui/sdk)."
    ),
    limit: int = typer.Option(50, "--limit", min=1, max=200),
    offset: int = typer.Option(0, "--offset", min=0),
    token: Optional[str] = typer.Option(None, "--api-key", help="API key."),
    billing_entity_uid: Optional[str] = _billing_entity_option(),
    as_json: bool = typer.Option(False, "--json", help="Print the list as JSON."),
) -> None:
    """List your benchmarks."""
    payload = evals_commands._make_client(token=token).evals_list_evals(
        q=q,
        kind=kind,
        run_environment=run_environment,
        limit=limit,
        offset=offset,
        account_uid=billing_entity_uid,
    )
    benchmarks = [
        item for item in (payload.get("evalsets") or []) if isinstance(item, dict)
    ]
    if as_json:
        _print_json(benchmarks)
        return
    if not benchmarks:
        console.print("You have no benchmarks.")
        return
    table = Table(title=f"Benchmarks ({payload.get('total', len(benchmarks))})")
    table.add_column("ID", style="cyan", no_wrap=True)
    table.add_column("Name")
    table.add_column("Kind")
    table.add_column("Tasks", justify="right")
    table.add_column("Version", justify="right")
    table.add_column("Public")
    table.add_column("Updated")
    for item in benchmarks:
        table.add_row(
            str(item.get("id", "")),
            str(item.get("name", "")),
            str(item.get("kind", "")),
            str(len(item.get("cases") or [])),
            str(item.get("version", "")),
            "yes" if item.get("is_public") else "no",
            str(item.get("updated_at") or ""),
        )
    console.print(table)


@app.command(name="show")
def benchmarks_show(
    evalset_id: str = typer.Argument(..., help="The benchmark."),
    token: Optional[str] = typer.Option(None, "--api-key", help="API key."),
    billing_entity_uid: Optional[str] = _billing_entity_option(),
    as_json: bool = typer.Option(False, "--json", help="Print the benchmark as JSON."),
) -> None:
    """Show a benchmark: what it is, its tasks and its evaluators."""
    payload = evals_commands._make_client(token=token).evals_get_eval(
        evalset_id, account_uid=billing_entity_uid
    )
    benchmark = payload.get("evalset") or {}
    if as_json:
        _print_json(benchmark)
        return
    console.print(f"[bold]{benchmark.get('name', '')}[/bold] {benchmark.get('id', '')}")
    if benchmark.get("description"):
        console.print(str(benchmark["description"]))
    console.print(
        f"Kind {benchmark.get('kind', '')}, run environment "
        f"{benchmark.get('run_environment', '')}, version {benchmark.get('version', '')}, "
        f"{'public' if benchmark.get('is_public') else 'private'}."
    )
    if benchmark.get("category"):
        console.print(f"Category: {benchmark['category']}")
    if benchmark.get("tags"):
        console.print(f"Tags: {', '.join(str(tag) for tag in benchmark['tags'])}")
    framework = (benchmark.get("external_definition") or {}).get("framework")
    if framework:
        console.print(f"Imported from {framework}.")
    evaluators = [
        str(item.get("name") or item.get("type") or "")
        for item in (benchmark.get("evalset_evaluators") or [])
        + (benchmark.get("report_evaluators") or [])
        if isinstance(item, dict)
    ]
    if evaluators:
        console.print(f"Evaluators: {', '.join(evaluators)}")
    cases = [item for item in (benchmark.get("cases") or []) if isinstance(item, dict)]
    console.print(f"{len(cases)} tasks.")
    for case in cases:
        console.print(f"  {case.get('id', '')} {case.get('name', '')}")


@app.command(name="create")
def benchmarks_create(
    spec_file: Optional[Path] = typer.Argument(
        None,
        exists=True,
        dir_okay=False,
        help="An evalset spec (*.evalset.json): its tasks and evaluators.",
    ),
    name: Optional[str] = typer.Option(
        None, "--name", help="The benchmark's name (the spec's by default)."
    ),
    description: Optional[str] = typer.Option(
        None, "--description", help="What the benchmark measures."
    ),
    kind: Optional[str] = typer.Option(
        None, "--kind", help="batch or interactive (the spec's, else batch)."
    ),
    run_environment: str = typer.Option(
        "sdk", "--run-environment", help="Where it runs (ui/sdk)."
    ),
    tags: list[str] = typer.Option([], "--tag", help="A tag, repeatable."),
    token: Optional[str] = typer.Option(None, "--api-key", help="API key."),
    billing_entity_uid: Optional[str] = _billing_entity_option(),
    as_json: bool = typer.Option(
        False, "--json", help="Print the benchmark created as JSON."
    ),
) -> None:
    """Create a benchmark, from a spec file or empty with a name.

    A spec is imported the way the web wizard imports it: the evaluators the
    platform cannot run are dropped, and named.
    """
    client = evals_commands._make_client(token=token)
    unsupported: list[str] = []
    if spec_file is not None:
        try:
            spec = evals_commands.load_evalset_spec(spec_file)
        except ValueError as error:
            console.print(f"[red]The spec cannot be read:[/red] {error}")
            raise typer.Exit(1)
        for key, value in (
            ("name", name),
            ("description", description),
            ("kind", kind),
            ("tags", tags or None),
        ):
            if value is not None:
                spec[key] = value
        payload = client.evals_import_eval(
            spec=spec,
            run_environment=run_environment,
            account_uid=billing_entity_uid,
        )
        unsupported = [
            str(item) for item in payload.get("unsupported_evaluators") or []
        ]
    else:
        if not (name or "").strip():
            console.print("[red]Give the benchmark a --name, or a spec file.[/red]")
            raise typer.Exit(1)
        payload = client.evals_create_eval(
            name=str(name).strip(),
            description=description or "",
            run_environment=run_environment,
            kind=kind or "batch",
            tags=tags,
            account_uid=billing_entity_uid,
        )
    benchmark = payload.get("evalset") or {}
    if as_json:
        _print_json(payload)
        return
    console.print(
        f"Benchmark {benchmark.get('id')} {benchmark.get('name')} created: "
        f"{len(benchmark.get('cases') or [])} tasks."
    )
    if unsupported:
        console.print(
            f"[yellow]Evaluators the platform cannot run were dropped:[/yellow] "
            f"{', '.join(unsupported)}"
        )


@app.command(name="update")
def benchmarks_update(
    evalset_id: str = typer.Argument(..., help="The benchmark."),
    name: Optional[str] = typer.Option(None, "--name", help="A new name."),
    description: Optional[str] = typer.Option(
        None, "--description", help="A new description."
    ),
    kind: Optional[str] = typer.Option(
        None,
        "--kind",
        help="batch or interactive: fixed once the benchmark has a run.",
    ),
    run_environment: Optional[str] = typer.Option(
        None, "--run-environment", help="Where it runs (ui/sdk)."
    ),
    category: Optional[str] = typer.Option(
        None,
        "--category",
        help="data, coding, tool-use, model, visual or performance.",
    ),
    tags: list[str] = typer.Option(
        [], "--tag", help="A tag, repeatable: the tags given replace its tags."
    ),
    token: Optional[str] = typer.Option(None, "--api-key", help="API key."),
    billing_entity_uid: Optional[str] = _billing_entity_option(),
    as_json: bool = typer.Option(
        False, "--json", help="Print the benchmark updated as JSON."
    ),
) -> None:
    """Change a benchmark's name, description, kind, run environment, category or tags.

    Only what is given changes. `publish` and `unpublish` share it or take it
    back.
    """
    changes: dict[str, Any] = {
        key: value
        for key, value in (
            ("name", name),
            ("description", description),
            ("kind", kind),
            ("run_environment", run_environment),
            ("category", category),
            ("tags", tags or None),
        )
        if value is not None
    }
    if not changes:
        console.print("[red]Nothing to change: give at least one option.[/red]")
        raise typer.Exit(1)
    payload = evals_commands._make_client(token=token).evals_update_eval(
        evalset_id, changes=changes, account_uid=billing_entity_uid
    )
    if as_json:
        _print_json(payload.get("evalset") or {})
        return
    console.print(f"Benchmark {evalset_id} updated: {', '.join(changes)}.")


@app.command(name="rm")
def benchmarks_rm(
    evalset_id: str = typer.Argument(..., help="The benchmark."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Do not ask."),
    token: Optional[str] = typer.Option(None, "--api-key", help="API key."),
    billing_entity_uid: Optional[str] = _billing_entity_option(),
) -> None:
    """Remove a benchmark, with its experiments, runs and tasks: its owner's alone."""
    if not yes:
        typer.confirm(
            f"Remove benchmark {evalset_id}, with its experiments, runs and tasks?",
            abort=True,
        )
    payload = evals_commands._make_client(token=token).evals_delete_eval(
        evalset_id, account_uid=billing_entity_uid
    )
    cascade = payload.get("cascade") or {}
    console.print(
        f"Benchmark {evalset_id} removed, with {cascade.get('experiments_deleted', 0)} "
        f"experiments, {cascade.get('runs_deleted', 0)} runs and "
        f"{cascade.get('cases_deleted', 0)} tasks."
    )


@app.command(name="import")
def benchmarks_import(
    framework: str = typer.Argument(
        ..., help="The framework, as `evals adapters ls` names it."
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
    token: Optional[str] = typer.Option(None, "--api-key", help="API key."),
    raw: bool = typer.Option(False, "--raw", help="Print raw JSON output."),
) -> None:
    """Inspect a source in a sandbox and import it as a benchmark."""
    client = evals_commands._make_client(token=token)
    data, filename = evals_commands.source_bytes(
        source, git=git, commit=commit, subfolder=subfolder, registry=registry
    )
    record = evals_commands.inspected_source(
        client, framework, data, filename, task_arg
    )
    if record.get("status") != "ready":
        console.print(f"[red]The source could not be read:[/red] {record.get('error')}")
        raise typer.Exit(1)
    payload = client.evals_import_external(
        inspection_id=str(record.get("id")),
        selection=evals_commands.import_selection(
            entry_point, model, scorer, threshold, limit, name
        ),
    )
    if raw:
        console.print_json(json.dumps(payload))
        return
    evalset = payload.get("evalset") or {}
    console.print(
        f"Benchmark {evalset.get('id')} {evalset.get('name')}: "
        f"{len(evalset.get('cases') or [])} tasks, source sha256:{record.get('digest')}"
    )


@app.command(name="publish")
def benchmarks_publish(
    evalset_id: str = typer.Argument(..., help="The benchmark."),
    token: Optional[str] = typer.Option(None, "--api-key", help="API key."),
) -> None:
    """Publish a benchmark, and its source read-only: anybody can then read them."""
    evals_commands._make_client(token=token).evals_set_public(evalset_id, public=True)
    console.print(f"Benchmark {evalset_id} is public.")


@app.command(name="unpublish")
def benchmarks_unpublish(
    evalset_id: str = typer.Argument(..., help="The benchmark."),
    token: Optional[str] = typer.Option(None, "--api-key", help="API key."),
) -> None:
    """Take a benchmark back, and its source with it."""
    evals_commands._make_client(token=token).evals_set_public(evalset_id, public=False)
    console.print(f"Benchmark {evalset_id} is private.")


@app.command(name="download")
def benchmarks_download(
    evalset_id: str = typer.Argument(..., help="The benchmark."),
    output: Optional[Path] = typer.Option(
        None, "--output", "-o", help="Where to write it: its own name here by default."
    ),
    version: Optional[int] = typer.Option(
        None, "--version", min=1, help="A version of the benchmark."
    ),
    public: bool = typer.Option(
        False,
        "--public",
        help="As anybody reading its Library page: no credential is sent.",
    ),
    token: Optional[str] = typer.Option(None, "--api-key", help="API key."),
) -> None:
    """Download an imported benchmark's original source, checked against its digest."""
    client = evals_commands._make_client(token=token)
    data, filename, digest = client.evals_download_source(
        evalset_id, version=version, public=public
    )
    target = output or Path(Path(filename).name)
    target.write_bytes(data)
    console.print(f"{target}: {len(data)} bytes, sha256:{digest}")


@app.command(name="web")
def benchmarks_web(
    iam_url: Optional[str] = typer.Option(
        None,
        "--iam-url",
        help="Datalayer URL",
    ),
    disable_xsrf: bool = typer.Option(
        True,
        "--disable-xsrf/--enable-xsrf",
        help="Disable XSRF protection",
    ),
) -> None:
    """Launch the benchmarks web application."""
    try:
        # Get URLs configuration
        urls = DatalayerURLs.from_environment(iam_url=iam_url)

        # Prepare arguments for Jupyter server
        sys.argv = [
            "",
            f"--ServerApp.disable_check_xsrf={disable_xsrf}",
            "--DatalayerExtensionApp.benchmarks=True",
            f"--DatalayerExtensionApp.iam_url={urls.iam_url}",
        ]

        console.print("[green]Starting benchmarks web application...[/green]")
        console.print(f"Datalayer IAM URL: {urls.iam_url}")
        console.print("[yellow]Press Ctrl+C to stop the server[/yellow]")

        # Launch the Jupyter server. Imported here, where it runs: at the top
        # of this module it loaded jupyter_server (about a second) for every
        # `datalayer` command, since every command group is registered at start.
        from datalayer_core.base.serverapplication import launch_new_instance

        launch_new_instance()

    except KeyboardInterrupt:
        console.print("\n[yellow]Benchmarks web application stopped.[/yellow]")
    except Exception as e:
        console.print(f"[red]Error starting benchmarks web application: {e}[/red]")
        raise typer.Exit(1)


if __name__ == "__main__":
    app()
