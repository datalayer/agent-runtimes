# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A benchmark itself: `ls`, `show`, `create`, `update`, `rm`, `clone`,
`download`, `publish`, `unpublish`, `versions`, `compare`, `leaderboard` and
`report`.

A benchmark is an evalset of the AI Agents service: its tasks (cases), the
evals that grade them, its versions, and what was published of it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

import typer
from rich.table import Table

from agent_runtimes.commands.benchmarks import group
from agent_runtimes.commands.benchmarks.group import (
    api_key_option,
    billing_option,
    console,
    json_option,
    percent,
    print_json,
)
from agent_runtimes.evals.links import benchmark_report_url, benchmark_url
from agent_runtimes.evals.remote.evals import load_evalset_spec
from agent_runtimes.evals.remote.evaluators import require_executable_evaluators
from agent_runtimes.evals.report import (
    _now_iso,
    _print_report_console,
    _report_data,
    _report_markdown,
    _timestamp_slug,
    _write_report_csv,
)

app = group.app
versions_app = group.sub_app(
    "versions", "Read the versions of a benchmark's definition."
)


@app.command(name="ls", rich_help_panel=group.SUITES)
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
    token: Optional[str] = api_key_option(),
    billing_entity_uid: Optional[str] = billing_option(),
    as_json: bool = json_option("the list"),
) -> None:
    """List your benchmarks."""
    payload = group.make_client(token=token).evals_list_evals(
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
        print_json(benchmarks)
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
            str(item.get("uid", "")),
            str(item.get("name", "")),
            str(item.get("kind", "")),
            str(len(item.get("cases") or [])),
            str(item.get("version", "")),
            "yes" if item.get("is_public") else "no",
            str(item.get("updated_at") or ""),
        )
    console.print(table)


@app.command(name="show", rich_help_panel=group.SUITES)
def benchmarks_show(
    evalset_id: str = typer.Argument(..., help="The benchmark."),
    token: Optional[str] = api_key_option(),
    billing_entity_uid: Optional[str] = billing_option(),
    as_json: bool = json_option("the benchmark"),
) -> None:
    """Show a benchmark: what it is, its tasks and its evals."""
    payload = group.make_client(token=token).evals_get_eval(
        evalset_id, account_uid=billing_entity_uid
    )
    benchmark = payload.get("evalset") or {}
    if as_json:
        print_json(benchmark)
        return
    console.print(
        f"[bold]{benchmark.get('name', '')}[/bold] {benchmark.get('uid', '')}"
    )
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
        console.print(f"Evals: {', '.join(evaluators)}")
    cases = [item for item in (benchmark.get("cases") or []) if isinstance(item, dict)]
    console.print(f"{len(cases)} tasks.")
    for case in cases:
        console.print(f"  {case.get('id', '')} {case.get('name', '')}")
    console.print(f"Open: {benchmark_url(str(benchmark.get('uid') or evalset_id))}")


@app.command(name="create", rich_help_panel=group.SUITES)
def benchmarks_create(
    spec_file: Optional[Path] = typer.Argument(
        None,
        exists=True,
        dir_okay=False,
        help="An evalset spec (*.evalset.json): its tasks and evals.",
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
    token: Optional[str] = api_key_option(),
    billing_entity_uid: Optional[str] = billing_option(),
    as_json: bool = json_option("the benchmark created"),
) -> None:
    """Create a benchmark, from a spec file or empty with a name.

    A spec is imported the way the web wizard imports it. A spec naming an
    eval the platform cannot run, or a task an eval would grade against
    nothing (`equals_expected` with no expected output, `contains` with no
    tokens and no expected output), is refused, naming them, before anything
    is created. An empty benchmark gets its tasks with `agent benchmarks cases add`.
    """
    client = group.make_client(token=token)
    if spec_file is not None:
        try:
            spec = load_evalset_spec(spec_file)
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
        require_executable_evaluators(spec, source=str(spec_file))
        payload = client.evals_import_eval(
            spec=spec,
            run_environment=run_environment,
            account_uid=billing_entity_uid,
        )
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
        print_json(payload)
        return
    console.print(
        f"Benchmark {benchmark.get('uid')} {benchmark.get('name')} created: "
        f"{len(benchmark.get('cases') or [])} tasks."
    )


@app.command(name="update", rich_help_panel=group.SUITES)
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
    token: Optional[str] = api_key_option(),
    billing_entity_uid: Optional[str] = billing_option(),
    as_json: bool = json_option("the benchmark updated"),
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
    payload = group.make_client(token=token).evals_update_eval(
        evalset_id, changes=changes, account_uid=billing_entity_uid
    )
    if as_json:
        print_json(payload.get("evalset") or {})
        return
    console.print(f"Benchmark {evalset_id} updated: {', '.join(changes)}.")


@app.command(name="rm", rich_help_panel=group.SUITES)
def benchmarks_rm(
    evalset_id: str = typer.Argument(..., help="The benchmark."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Do not ask."),
    token: Optional[str] = api_key_option(),
    billing_entity_uid: Optional[str] = billing_option(),
    as_json: bool = json_option(),
) -> None:
    """Remove a benchmark, with its experiments, runs and tasks."""
    group.confirm(
        f"Remove benchmark {evalset_id}, with its experiments, runs and tasks?", yes
    )
    payload = group.make_client(token=token).evals_delete_eval(
        evalset_id, account_uid=billing_entity_uid
    )
    if as_json:
        print_json(payload)
        return
    cascade = payload.get("cascade") or {}
    console.print(
        f"Benchmark {evalset_id} removed, with {cascade.get('experiments_deleted', 0)} "
        f"experiments, {cascade.get('runs_deleted', 0)} runs and "
        f"{cascade.get('cases_deleted', 0)} tasks."
    )


@app.command(name="clone", rich_help_panel=group.SUITES)
def benchmarks_clone(
    evalset_id: str = typer.Argument(
        ..., help="The benchmark: a published one, or one shared with you."
    ),
    name: Optional[str] = typer.Option(
        None, "--name", help="The copy's name (its source's by default)."
    ),
    compare: bool = typer.Option(
        False,
        "--compare",
        help="Taken to run against your own agent, not to change it (a fork).",
    ),
    token: Optional[str] = api_key_option(),
    billing_entity_uid: Optional[str] = billing_option(),
    as_json: bool = json_option("the copy"),
) -> None:
    """Take a benchmark into your account, as a private copy."""
    payload = group.make_client(token=token).evals_clone_eval(
        evalset_id,
        name=name,
        derivation="compare" if compare else "fork",
        account_uid=billing_entity_uid,
    )
    copy = payload.get("evalset") or {}
    if as_json:
        print_json(copy)
        return
    console.print(
        f"Benchmark {copy.get('uid')} {copy.get('name')} taken from {evalset_id}: "
        f"{len(copy.get('cases') or [])} tasks."
    )
    console.print(f"Open: {benchmark_url(str(copy.get('uid') or ''))}")


@app.command(name="download", rich_help_panel=group.SUITES)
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
    token: Optional[str] = api_key_option(),
    as_json: bool = json_option("where it was written"),
) -> None:
    """Download an imported benchmark's original source, checked against its digest."""
    client = group.make_client(token=token)
    data, filename, digest = client.evals_download_source(
        evalset_id, version=version, public=public
    )
    target = output or Path(Path(filename).name)
    target.write_bytes(data)
    if as_json:
        print_json({"path": str(target), "bytes": len(data), "sha256": digest})
        return
    console.print(f"{target}: {len(data)} bytes, sha256:{digest}")


@app.command(name="publish", rich_help_panel=group.PUBLISH)
def benchmarks_publish(
    evalset_id: str = typer.Argument(..., help="The benchmark."),
    token: Optional[str] = api_key_option(),
    as_json: bool = json_option(),
) -> None:
    """Publish a benchmark, and its source read-only, for anybody to read."""
    payload = group.make_client(token=token).evals_set_public(evalset_id, public=True)
    if as_json:
        print_json(payload)
        return
    console.print(f"Benchmark {evalset_id} is public.")
    typer.echo(
        "Its leaderboard counts publication packages only: "
        f"`agent benchmarks publications create {evalset_id}`."
    )


@app.command(name="unpublish", rich_help_panel=group.PUBLISH)
def benchmarks_unpublish(
    evalset_id: str = typer.Argument(..., help="The benchmark."),
    token: Optional[str] = api_key_option(),
    as_json: bool = json_option(),
) -> None:
    """Take a benchmark back, and its source with it."""
    payload = group.make_client(token=token).evals_set_public(evalset_id, public=False)
    if as_json:
        print_json(payload)
        return
    console.print(f"Benchmark {evalset_id} is private.")


@versions_app.command(name="ls")
def versions_ls(
    evalset_id: str = typer.Argument(..., help="The benchmark."),
    limit: int = typer.Option(100, "--limit", min=1, max=500),
    offset: int = typer.Option(0, "--offset", min=0),
    token: Optional[str] = api_key_option(),
    billing_entity_uid: Optional[str] = billing_option(),
    as_json: bool = json_option("the versions"),
) -> None:
    """List every version of a benchmark's definition, newest first."""
    payload = group.make_client(token=token).evals_list_versions(
        evalset_id, limit=limit, offset=offset, account_uid=billing_entity_uid
    )
    versions = [
        item for item in payload.get("versions") or [] if isinstance(item, dict)
    ]
    if as_json:
        print_json(versions)
        return
    table = Table(
        title=f"Versions of {evalset_id} ({payload.get('total', len(versions))})"
    )
    for column in ("Version", "Name", "Tasks", "Created", "Note"):
        table.add_column(column, style="cyan" if column == "Version" else "white")
    for item in versions:
        table.add_row(
            str(item.get("version", "")),
            str(item.get("name", "")),
            str(len(item.get("cases") or [])),
            str(item.get("created_at") or ""),
            str(item.get("note") or ""),
        )
    console.print(table)


@app.command(name="compare", rich_help_panel=group.COMPARE)
def benchmarks_compare(
    evalset_id: str = typer.Argument(..., help="The benchmark."),
    launch_ids: Optional[list[str]] = typer.Argument(
        None,
        help="Launches, oldest first: the first is the baseline (the two newest by default).",
    ),
    token: Optional[str] = api_key_option(),
    billing_entity_uid: Optional[str] = billing_option(),
    as_json: bool = json_option("the comparison"),
) -> None:
    """Compare launches of a benchmark: per launch, per subject and per task."""
    payload = group.make_client(token=token).evals_compare_launches(
        evalset_id, launch_ids=list(launch_ids or []), account_uid=billing_entity_uid
    )
    comparison = payload.get("comparison") or {}
    if as_json:
        print_json(comparison)
        return
    launches = comparison.get("launches") or []
    if not launches:
        console.print(f"Benchmark {evalset_id} has no launch to compare.")
        return
    table = Table(title="Launches")
    for column in ("Launch", "Number", "Status", "Version", "Pass rate", "Credits"):
        table.add_column(column, style="cyan" if column == "Launch" else "white")
    for launch in launches:
        cost = launch.get("cost_credits")
        table.add_row(
            str(launch.get("launch_id") or ""),
            str(launch.get("number") or ""),
            str(launch.get("status") or ""),
            str(launch.get("evalset_version") or ""),
            percent(launch.get("pass_rate")),
            "" if cost is None else f"{float(cost):.2f}",
        )
    console.print(table)
    ids = [str(launch.get("launch_id") or "") for launch in launches]
    subjects = comparison.get("subjects") or []
    if subjects:
        table = Table(title="Subjects")
        table.add_column("Subject", style="cyan")
        for launch in launches:
            table.add_column(f"#{launch.get('number') or launch.get('launch_id')}")
        table.add_column("Delta")
        for subject in subjects:
            rates = subject.get("pass_rates") or {}
            delta = subject.get("delta")
            table.add_row(
                str(subject.get("label") or subject.get("ref") or ""),
                *[percent(rates.get(launch_id)) for launch_id in ids],
                "n/a" if delta is None else f"{float(delta) * 100:+.1f}",
            )
        console.print(table)
    console.print(
        f"{comparison.get('regressions', 0)} task(s) went from passing to failing, "
        f"{comparison.get('fixes', 0)} from failing to passing."
    )
    for task in comparison.get("tasks") or []:
        if task.get("regressed"):
            console.print(f"  [red]regressed[/red] {task.get('name')}")
        elif task.get("fixed"):
            console.print(f"  [green]fixed[/green] {task.get('name')}")


@app.command(name="leaderboard", rich_help_panel=group.PUBLISH)
def benchmarks_leaderboard(
    evalset_id: str = typer.Argument(..., help="A published benchmark."),
    token: Optional[str] = api_key_option(),
    as_json: bool = json_option("the leaderboard"),
) -> None:
    """Show a published benchmark's leaderboard: published runs only, best first."""
    payload = group.make_client(token=token).evals_get_public_leaderboard(evalset_id)
    board = payload.get("leaderboard") or {}
    if as_json:
        print_json(board)
        return
    rows = board.get("rows") or []
    if not rows:
        console.print(
            f"No published run of {evalset_id} yet: the leaderboard counts publication "
            f"packages only (`agent benchmarks publications create {evalset_id}`)."
        )
        return
    table = Table(title=f"Leaderboard of {evalset_id}")
    for column in ("Place", "Subject", "Best", "Latest", "Runs", "Version", "Package"):
        table.add_column(column, style="cyan" if column == "Subject" else "white")
    for row in rows:
        table.add_row(
            str(row.get("place", "")),
            str(row.get("label") or row.get("ref") or ""),
            percent(row.get("best_pass_rate")),
            percent(row.get("latest_pass_rate")),
            str(row.get("runs", 0)),
            str(row.get("evalset_version") or ""),
            str(row.get("publication_id") or ""),
        )
    console.print(table)
    console.print(
        f"{board.get('counted_runs', 0)} of {board.get('published_runs', 0)} published runs counted."
    )


@app.command(name="report", rich_help_panel=group.COMPARE)
def benchmarks_report(
    evalset_id: Optional[str] = typer.Argument(
        None, help="The benchmark: the one updated last by default."
    ),
    run_limit: int = typer.Option(
        50, "--run-limit", min=1, max=200, help="Runs fetched per experiment."
    ),
    token: Optional[str] = api_key_option(),
    billing_entity_uid: Optional[str] = billing_option(),
    output_file: Optional[str] = typer.Option(
        None, "--output", help="Write the Markdown report to this file."
    ),
    export: bool = typer.Option(
        False,
        "--export",
        help="Write report-<timestamp>.md and report-<timestamp>.csv here.",
    ),
    as_json: bool = json_option("the report"),
) -> None:
    """Report on a benchmark: its experiments compared, in Markdown with ASCII plots."""
    client = group.make_client(token=token)
    resolved_evalset_id = (evalset_id or "").strip()
    if not resolved_evalset_id:
        payload = client.evals_list_evals(
            limit=200,
            offset=0,
            account_uid=billing_entity_uid,
        )
        evalsets = [
            item for item in (payload.get("evalsets") or []) if isinstance(item, dict)
        ]
        if not evalsets:
            raise typer.BadParameter("You have no benchmarks: name one.")

        def _updated_key(item: dict[str, Any]) -> str:
            return str(item.get("updated_at") or item.get("created_at") or "")

        resolved_evalset_id = str(max(evalsets, key=_updated_key).get("uid") or "")
        group.narrator(as_json)(
            f"[yellow]No benchmark named:[/yellow] the one updated last, "
            f"[cyan]{resolved_evalset_id}[/cyan]."
        )

    report = _report_data(
        client=client,
        evalset_id=resolved_evalset_id,
        run_limit=run_limit,
        billing_entity_uid=billing_entity_uid,
        account_uid=billing_entity_uid,
    )
    if as_json:
        print_json(report)
        return
    if not report.get("experiments"):
        console.print(
            f"[yellow]Benchmark {resolved_evalset_id} has no experiment yet.[/yellow]"
        )
        return

    markdown_report = _report_markdown(report, run_limit=run_limit, colorize=False)
    if export:
        timestamp = _timestamp_slug(str(report.get("generated_at", _now_iso())))
        export_markdown_path = Path(f"report-{timestamp}.md")
        export_csv_path = Path(f"report-{timestamp}.csv")
        export_markdown_path.write_text(markdown_report + "\n", encoding="utf-8")
        _write_report_csv(report, export_csv_path)
        console.print(f"[green]Markdown export written:[/green] {export_markdown_path}")
        console.print(f"[green]CSV export written:[/green] {export_csv_path}")
    if output_file:
        output_path = Path(output_file)
        output_path.write_text(markdown_report + "\n", encoding="utf-8")
        console.print(f"[green]Report written:[/green] {output_path}")
    _print_report_console(report, run_limit=run_limit)
    # Where the same results are read, worked on and shared.
    console.print(f"Live report: {benchmark_report_url(resolved_evalset_id)}")


app.add_typer(versions_app, rich_help_panel=group.SUITES)
