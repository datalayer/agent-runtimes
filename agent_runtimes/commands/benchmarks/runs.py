# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Running a benchmark: `run`, `subjects`, `experiments`, `runs` and `launches`.

`agent benchmarks run` imports a spec when it is given one, makes one
experiment per subject, validates, launches and follows the launch. An
experiment is one subject (an agentspec, a model) on the benchmark; a launch
is one submission across experiments; a run is one experiment's part of it.
"""

from __future__ import annotations

import time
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
from agent_runtimes.evals.links import benchmark_url, launch_url
from agent_runtimes.evals.remote.evals import (
    load_evalset_spec,
)
from agent_runtimes.evals.remote.evals import (
    merge_dicts as _merge_dicts,
)
from agent_runtimes.evals.remote.evals import (
    parse_json_file as _parse_json_file,
)
from agent_runtimes.evals.remote.evals import (
    parse_json_value as _parse_json_value,
)
from agent_runtimes.evals.remote.runner import (
    DEFAULT_CONCURRENCY,
    DEFAULT_LOCAL_AGENT_BASE_URL,
    DEFAULT_REQUEST_TIMEOUT_SECONDS,
    DEFAULT_TIME_RESERVATION_MINUTES,
    DEFAULT_WATCH_TIMEOUT_SECONDS,
    ensure_experiments,
    execute_evalset_spec,
    launch_config,
    launch_outcome_lines,
    resolve_evalset,
    submit_launch,
    watch_launch,
)
from agent_runtimes.evals.report import (
    _now_iso,
    _parse_csv_values,
    _parse_evaluator_specs,
    _status_style,
)
from agent_runtimes.evals.spec_schema import BenchmarkNeedsStage
from agent_runtimes.evals.status import is_terminal_run_status

app = group.app
experiments_app = group.sub_app(
    "experiments", "Manage the experiments of a benchmark, one subject each."
)
runs_app = group.sub_app("runs", "Record, follow, cancel and remove experiment runs.")
launches_app = group.sub_app(
    "launches", "Follow the launches of a benchmark across its experiments."
)


def _print_plan(plan: dict[str, Any], say: Any = console.print) -> None:
    """The pre-launch plan, as the wizard's review step shows it."""
    estimate = plan.get("estimate") or {}
    compute = plan.get("compute") or {}
    table = Table(title="Launch plan")
    table.add_column("Field", style="cyan")
    table.add_column("Value", style="white")
    duration = float(estimate.get("duration_seconds") or 0.0)
    table.add_row("Tasks", str(estimate.get("cases", 0)))
    table.add_row("Experiments", str(estimate.get("experiments", 0)))
    table.add_row("Slots per experiment", str(estimate.get("slots", 0)))
    table.add_row(
        "Estimated duration",
        f"{duration / 60:.1f} min ({estimate.get('duration_basis', 'assumed')})",
    )
    reserved = estimate.get("credits_reserved")
    table.add_row(
        "Credits reserved", "unknown" if reserved is None else f"{float(reserved):.1f}"
    )
    available = estimate.get("credits_available")
    table.add_row(
        "Credits available",
        "unknown" if available is None else f"{float(available):.1f}",
    )
    budget = estimate.get("budget_limit")
    table.add_row("Budget", "none" if budget is None else f"{float(budget):.1f}")
    rate = compute.get("burning_rate")
    table.add_row(
        "Environment",
        f"{compute.get('environment', '')}"
        + ("" if rate is None else f" ({float(rate):g} credits/s)"),
    )
    say(table)
    for problem in plan.get("problems") or []:
        severity = str(problem.get("severity") or "error")
        style = "red" if severity == "error" else "yellow"
        say(
            f"[{style}]{severity}[/{style}] {problem.get('code')}: {problem.get('message')}"
        )


@app.command(name="subjects", rich_help_panel=group.RUN)
def benchmarks_subjects(
    token: Optional[str] = api_key_option(),
    billing_entity_uid: Optional[str] = billing_option(),
    as_json: bool = json_option(),
) -> None:
    """List what an experiment can run: the subject kinds and the models offered."""
    client = group.make_client(token=token)
    payload = client.evals_list_subjects(billing_entity_uid=billing_entity_uid)
    if as_json:
        print_json(payload)
        return
    table = Table(title="Subject kinds")
    table.add_column("Kind", style="cyan")
    table.add_column("Executable", style="white")
    table.add_column("What it is", style="white")
    for item in payload.get("kinds") or []:
        table.add_row(
            str(item.get("kind")),
            "yes" if item.get("executable") else "not yet",
            str(item.get("label") or ""),
        )
    console.print(table)
    models = payload.get("models") or []
    if models:
        console.print("Models (--models): " + ", ".join(str(model) for model in models))
        if payload.get("default_model"):
            console.print(f"Default model: {payload['default_model']}")
    elif payload.get("models_available") is False:
        console.print(
            "[yellow]AI Inference could not be asked which models it offers.[/yellow]"
        )


@app.command(name="run", rich_help_panel=group.RUN)
def benchmarks_run(
    target: str = typer.Argument(
        ...,
        help="An *.evalset.json spec file, or the id of an evalset already on the platform.",
    ),
    agent_spec_ids: Optional[str] = typer.Option(
        None,
        "--agent-spec-ids",
        help="Comma-separated agentspec ids: one experiment per id.",
    ),
    models: Optional[str] = typer.Option(
        None,
        "--models",
        help="Comma-separated model names (see `agent benchmarks subjects`): one experiment per model, answered through AI Inference.",
    ),
    execution_target: str = typer.Option(
        "cloud",
        "--execution-target",
        help="cloud: a launch the platform executes; local: this machine, through a local agent-runtimes server.",
    ),
    concurrency: int = typer.Option(
        DEFAULT_CONCURRENCY,
        "--concurrency",
        min=1,
        max=64,
        help="Sandboxes the tasks run on, per experiment.",
    ),
    environment: str = typer.Option(
        "ai-agents-env", "--env", help="Runtimes environment of the sandboxes."
    ),
    time_reservation: float = typer.Option(
        DEFAULT_TIME_RESERVATION_MINUTES,
        "--time-reservation",
        min=5,
        help="Minutes each sandbox is reserved for.",
    ),
    budget: Optional[float] = typer.Option(
        None,
        "--budget",
        min=0,
        help="Credits the launch may spend; it ends blocked when reached.",
    ),
    request_timeout_seconds: int = typer.Option(
        DEFAULT_REQUEST_TIMEOUT_SECONDS,
        "--timeout",
        min=1,
        help="Seconds one task may take.",
    ),
    run_environment: str = typer.Option(
        "sdk", "--run-environment", help="Lane an imported spec lands in: ui or sdk."
    ),
    watch: bool = typer.Option(
        True, "--watch/--no-watch", help="Follow the launch to its end."
    ),
    watch_timeout_seconds: int = typer.Option(
        DEFAULT_WATCH_TIMEOUT_SECONDS,
        "--watch-timeout",
        min=5,
        help="Seconds to follow the launch for.",
    ),
    validate_only: bool = typer.Option(
        False,
        "--validate-only",
        help="Show the plan (duration, cost, problems) and stop.",
    ),
    local_agent_base_url: str = typer.Option(
        DEFAULT_LOCAL_AGENT_BASE_URL,
        "--local-agent-base-url",
        help="The local agent-runtimes server, for --execution-target local.",
    ),
    token: Optional[str] = api_key_option(),
    billing_entity_uid: Optional[str] = billing_option(),
    as_json: bool = json_option(),
) -> None:
    """Run a benchmark and follow its launch.

    Run a benchmark: import the spec if needed, one experiment per subject,
    validate, launch, and follow the launch.

    On the cloud the platform executes the launch on a pool of sandboxes as
    you, grades it, and keeps the evidence; the command exits 0 when the
    launch completed, 1 when it failed, was cancelled, or ended blocked. With
    --execution-target local the tasks run on this machine through a local
    agent-runtimes server and the runs are recorded on the platform.

    A benchmark with people is refused: `stages rehearse` plays it.
    """
    execution = str(execution_target or "cloud").strip().lower()
    if execution not in {"cloud", "local"}:
        raise typer.BadParameter("--execution-target must be cloud or local")
    agents = _parse_csv_values(agent_spec_ids) if agent_spec_ids else []
    model_names = _parse_csv_values(models) if models else []
    subjects = [{"kind": "agentspec", "ref": item} for item in agents] + [
        {"kind": "model", "ref": item} for item in model_names
    ]
    if not subjects:
        raise typer.BadParameter(
            "Give at least one subject: --agent-spec-ids and/or --models"
        )
    client = group.make_client(token=token)
    say = group.narrator(as_json)

    if execution == "local":
        if model_names:
            raise typer.BadParameter(
                "--models runs through AI Inference on the platform; use --execution-target cloud"
            )
        path = Path(target)
        if path.is_file():
            spec = load_evalset_spec(path, require_cases=True)
        else:
            exported = client.evals_export_eval(
                target, billing_entity_uid=billing_entity_uid
            )
            spec = (
                exported.get("spec")
                if isinstance(exported.get("spec"), dict)
                else exported
            )
            if not isinstance(spec, dict) or not spec.get("cases"):
                raise typer.BadParameter(
                    f"{target} is neither a spec file nor an evalset with cases"
                )
        try:
            execution_result = execute_evalset_spec(
                client,
                spec=spec,
                agentspec_ids=agents,
                run_environment=run_environment,
                backend_run_environment=run_environment,
                execution_target="local",
                local_agent_base_url=local_agent_base_url,
                auto_start_local_agent_runtime=True,
                request_timeout_seconds=request_timeout_seconds,
                launch_source="datalayer-cli",
                billing_entity_uid=billing_entity_uid,
                log=lambda message: say(message),
            )
        except BenchmarkNeedsStage as refused:
            raise typer.BadParameter(str(refused)) from None
        if as_json:
            print_json(execution_result)
        else:
            console.print(
                f"[green]Runs recorded:[/green] {', '.join(execution_result.get('run_ids') or [])}"
            )
            console.print(f"Open: {execution_result.get('view_url', '')}")
        return

    try:
        resolved = resolve_evalset(
            client,
            target,
            run_environment=run_environment,
            billing_entity_uid=billing_entity_uid,
            log=lambda message: say(message),
        )
    except BenchmarkNeedsStage as refused:
        raise typer.BadParameter(str(refused)) from None
    evalset_id = str(resolved["evalset_id"])
    experiment_ids = ensure_experiments(
        client,
        evalset_id=evalset_id,
        subjects=subjects,
        launch_source="datalayer-cli",
        billing_entity_uid=billing_entity_uid,
        log=lambda message: say(message),
    )
    config = launch_config(
        concurrency=concurrency,
        environment=environment,
        time_reservation=time_reservation,
        request_timeout_seconds=request_timeout_seconds,
        budget=budget,
    )
    plan = client.evals_validate_launch(
        evalset_id,
        experiment_ids=experiment_ids,
        config=config,
        billing_entity_uid=billing_entity_uid,
    )
    if as_json and validate_only:
        print_json(plan)
    else:
        _print_plan(plan, say)
    if validate_only:
        raise typer.Exit(0 if plan.get("ok") else 1)
    if not plan.get("ok"):
        say("[red]The launch would not run; fix the problems above.[/red]")
        raise typer.Exit(1)

    submitted = submit_launch(
        client,
        evalset_id=evalset_id,
        experiment_ids=experiment_ids,
        config=config,
        billing_entity_uid=billing_entity_uid,
    )
    launch = submitted["launch"]
    launch_id = str(launch["uid"])
    say(
        f"[green]Launch {launch.get('number') or launch_id} submitted:[/green] {launch_id}"
    )
    say(f"Open: {launch_url(launch_id)}")
    if not watch:
        if as_json:
            print_json(submitted)
        return
    watched = watch_launch(
        client,
        launch_id,
        timeout_seconds=watch_timeout_seconds,
        billing_entity_uid=billing_entity_uid,
        log=lambda message: say(message),
    )
    final = watched.get("launch") or {}
    status = str(final.get("status") or "unknown")
    if as_json:
        print_json(watched)
    else:
        progress = final.get("progress") or {}
        console.print(
            f"[{_status_style(status)}]{status}[/{_status_style(status)}] "
            f"tasks={progress.get('completed_cases', 0)}/{progress.get('total_cases', 0)} "
            f"failed={progress.get('failed_cases', 0)} credits={float(progress.get('cost_credits') or 0.0):.2f}"
        )
        for line in launch_outcome_lines(watched):
            console.print(
                f"[yellow]{line}[/yellow]" if line.startswith("Blocked") else line
            )
        for run in watched.get("runs") or []:
            style = _status_style(str(run.get("status")))
            console.print(
                f"  run {run.get('uid')} [{style}]{run.get('status')}[/{style}] "
                f"pass_rate={percent((run.get('metrics') or {}).get('pass_rate'))}"
            )
    if status != "completed":
        raise typer.Exit(1)


@launches_app.command(name="ls")
def launches_list(
    evalset_id: Optional[str] = typer.Option(
        None, "--evalset-id", help="Only this benchmark's launches."
    ),
    status: Optional[str] = typer.Option(
        None, "--status", help="Only launches in this status."
    ),
    include_archived: bool = typer.Option(
        False, "--include-archived", help="Archived launches too."
    ),
    limit: int = typer.Option(50, "--limit", min=1, max=200),
    token: Optional[str] = api_key_option(),
    billing_entity_uid: Optional[str] = billing_option(),
    as_json: bool = json_option(),
) -> None:
    """List launches."""
    client = group.make_client(token=token)
    payload = client.evals_list_launches(
        evalset_id=evalset_id,
        status=status,
        include_archived=include_archived,
        limit=limit,
        billing_entity_uid=billing_entity_uid,
    )
    if as_json:
        print_json(payload)
        return
    table = Table(title=f"Launches ({payload.get('total', 0)})")
    for column in (
        "Number",
        "Launch",
        "Evalset",
        "Status",
        "Tasks",
        "Credits",
        "Created",
    ):
        table.add_column(column, style="cyan" if column == "Launch" else "white")
    for launch in payload.get("launches") or []:
        progress = launch.get("progress") or {}
        table.add_row(
            str(launch.get("number") or ""),
            str(launch.get("uid") or ""),
            str(launch.get("evalset_id") or ""),
            f"[{_status_style(str(launch.get('status')))}]{launch.get('status')}[/{_status_style(str(launch.get('status')))}]",
            f"{progress.get('completed_cases', 0)}/{progress.get('total_cases', 0)}",
            f"{float(progress.get('cost_credits') or 0.0):.2f}",
            str(launch.get("created_at") or ""),
        )
    console.print(table)


@launches_app.command(name="show")
def launches_show(
    launch_id: str = typer.Argument(..., help="Launch ID."),
    token: Optional[str] = api_key_option(),
    billing_entity_uid: Optional[str] = billing_option(),
    as_json: bool = json_option(),
) -> None:
    """Show a launch and its runs."""
    client = group.make_client(token=token)
    payload = client.evals_get_launch(launch_id, billing_entity_uid=billing_entity_uid)
    if as_json:
        print_json(payload)
        return
    launch = payload.get("launch") or {}
    progress = launch.get("progress") or {}
    console.print(
        f"Launch {launch.get('number') or launch_id} [{_status_style(str(launch.get('status')))}]{launch.get('status')}[/{_status_style(str(launch.get('status')))}] {launch_url(launch_id)}"
    )
    console.print(
        f"tasks={progress.get('completed_cases', 0)}/{progress.get('total_cases', 0)} failed={progress.get('failed_cases', 0)} credits={float(progress.get('cost_credits') or 0.0):.2f}"
    )
    if launch.get("blocked_reason"):
        console.print(f"[yellow]Blocked:[/yellow] {launch['blocked_reason']}")
    table = Table(title="Runs")
    for column in ("Run", "Experiment", "Status", "Pass rate", "Credits"):
        table.add_column(column, style="cyan" if column == "Run" else "white")
    for run in payload.get("runs") or []:
        metrics = run.get("metrics") or {}
        pass_rate = metrics.get("pass_rate")
        cost = run.get("cost_credits")
        table.add_row(
            str(run.get("uid") or ""),
            str(run.get("experiment_id") or ""),
            f"[{_status_style(str(run.get('status')))}]{run.get('status')}[/{_status_style(str(run.get('status')))}]",
            "n/a"
            if not isinstance(pass_rate, (int, float))
            else f"{float(pass_rate) * 100:.1f}%",
            "" if cost is None else f"{float(cost):.2f}",
        )
    console.print(table)


@launches_app.command(name="cancel")
def launches_cancel(
    launch_id: str = typer.Argument(..., help="Launch ID."),
    token: Optional[str] = api_key_option(),
    billing_entity_uid: Optional[str] = billing_option(),
    as_json: bool = json_option(),
) -> None:
    """Stop a launch: every run of it not yet over is cancelled."""
    client = group.make_client(token=token)
    payload = client.evals_cancel_launch(
        launch_id, billing_entity_uid=billing_entity_uid
    )
    if as_json:
        print_json(payload)
        return
    launch = payload.get("launch") or {}
    console.print(
        f"Launch {launch.get('number') or launch_id} {launch.get('status', '')}: {payload.get('cancelled_runs', 0)} run(s) cancelled"
    )


@experiments_app.command(name="ls")
def experiments_list(
    evalset_id: Optional[str] = typer.Option(
        None, "--evalset-id", help="Only this benchmark's experiments."
    ),
    status: Optional[str] = typer.Option(None, "--status", help="Filter by status."),
    limit: int = typer.Option(50, "--limit", min=1, max=200),
    offset: int = typer.Option(0, "--offset", min=0),
    token: Optional[str] = api_key_option(),
    billing_entity_uid: Optional[str] = billing_option(),
    as_json: bool = json_option(),
) -> None:
    """List the experiments of your benchmarks."""
    client = group.make_client(token=token)
    payload = client.evals_list_experiments(
        evalset_id=evalset_id,
        status=status,
        limit=limit,
        offset=offset,
        account_uid=billing_entity_uid,
    )
    if as_json:
        print_json(payload)
        return
    experiments = payload.get("experiments") or []
    table = Table(title=f"Experiments ({len(experiments)})")
    table.add_column("ID", style="cyan")
    table.add_column("Name", style="white")
    table.add_column("Benchmark", style="white")
    table.add_column("Status", style="white")
    table.add_column("Updated", style="white")
    for item in experiments:
        status_value = str(item.get("status", ""))
        table.add_row(
            str(item.get("uid", "")),
            str(item.get("name", "")),
            str(item.get("evalset_id", "")),
            f"[{_status_style(status_value)}]{status_value}[/{_status_style(status_value)}]",
            str(item.get("updated_at", "")),
        )
    console.print(table)


@experiments_app.command(name="create")
def experiments_create(
    name: Optional[str] = typer.Argument(None, help="Experiment name."),
    evalset_id: Optional[str] = typer.Option(
        None, "--evalset-id", help="The benchmark."
    ),
    description: Optional[str] = typer.Option(
        None, "--description", help="Description."
    ),
    status: Optional[str] = typer.Option(None, "--status", help="Initial status."),
    spec_file: Optional[str] = typer.Option(
        None, "--spec-file", help="Path to experimentspec JSON file."
    ),
    agent_spec_id: Optional[str] = typer.Option(
        None, "--agent-spec-id", help="Single agentspec id."
    ),
    agent_spec_ids: Optional[str] = typer.Option(
        None,
        "--agent-spec-ids",
        help="Comma-separated agentspec ids for multi-experiment creation.",
    ),
    config_json: Optional[str] = typer.Option(
        None, "--config-json", help="Config JSON object."
    ),
    summary_json: Optional[str] = typer.Option(
        None, "--summary-json", help="Summary JSON object."
    ),
    tags: list[str] = typer.Option([], "--tag", help="Repeatable tag."),
    token: Optional[str] = api_key_option(),
    billing_entity_uid: Optional[str] = billing_option(),
    as_json: bool = json_option(),
) -> None:
    """Create an experiment of a benchmark, one per agentspec given."""
    spec = _parse_json_file(spec_file, "--spec-file")

    resolved_name = str(name or spec.get("name") or "").strip()
    if not resolved_name:
        raise typer.BadParameter(
            "name argument is required unless provided in --spec-file"
        )
    resolved_evalset_id = (
        str(evalset_id or spec.get("evalset_id") or "").strip() or None
    )
    resolved_description = str(
        description if description is not None else spec.get("description") or ""
    )
    resolved_status = str(
        status if status is not None else spec.get("status") or "draft"
    )
    resolved_config = _merge_dicts(
        spec.get("config") if isinstance(spec.get("config"), dict) else {},
        _parse_json_value(config_json, "--config-json"),
    )
    resolved_summary = _merge_dicts(
        spec.get("summary") if isinstance(spec.get("summary"), dict) else {},
        _parse_json_value(summary_json, "--summary-json"),
    )
    spec_tags = spec.get("tags") if isinstance(spec.get("tags"), list) else []
    resolved_tags = (
        tags if tags else [str(tag) for tag in spec_tags if str(tag).strip()]
    )

    selected_agent_specs = _parse_csv_values(agent_spec_ids)
    if agent_spec_id:
        selected_agent_specs = [str(agent_spec_id).strip(), *selected_agent_specs]
    selected_agent_specs = [
        value for value in _parse_csv_values(",".join(selected_agent_specs)) if value
    ]

    client = group.make_client(token=token)
    payloads: list[dict[str, Any]] = []
    targets = selected_agent_specs or [""]
    for spec_index, target_agent_spec_id in enumerate(targets, start=1):
        config_payload = dict(resolved_config)
        summary_payload = dict(resolved_summary)
        experiment_name = resolved_name
        if target_agent_spec_id:
            config_payload["agent_spec_id"] = target_agent_spec_id
            if not str(config_payload.get("agent_spec_name") or "").strip():
                config_payload["agent_spec_name"] = target_agent_spec_id
            summary_payload["agent_spec_id"] = target_agent_spec_id
            if not str(summary_payload.get("agent_spec_name") or "").strip():
                summary_payload["agent_spec_name"] = str(
                    config_payload.get("agent_spec_name") or target_agent_spec_id
                )
            if len(targets) > 1:
                experiment_name = f"{resolved_name}-{target_agent_spec_id}"
                summary_payload["agentspec_variant_index"] = spec_index

        payload = client.evals_create_experiment(
            name=experiment_name,
            evalset_id=resolved_evalset_id,
            description=resolved_description,
            status=resolved_status,
            config=config_payload,
            summary=summary_payload,
            tags=resolved_tags,
            account_uid=billing_entity_uid,
        )
        payloads.append(payload)

    if as_json:
        print_json([item.get("experiment") for item in payloads])
        return

    if len(payloads) == 1:
        experiment = payloads[0].get("experiment") or {}
        console.print(
            f"[green]Experiment created:[/green] {experiment.get('uid', '')} ({experiment.get('name', '')})"
        )
        return

    table = Table(title=f"Experiments Created ({len(payloads)})")
    table.add_column("ID", style="cyan")
    table.add_column("Name", style="white")
    table.add_column("Agentspec", style="white")
    for payload in payloads:
        experiment = payload.get("experiment") or {}
        config = (
            experiment.get("config")
            if isinstance(experiment.get("config"), dict)
            else {}
        )
        table.add_row(
            str(experiment.get("uid", "")),
            str(experiment.get("name", "")),
            str(config.get("agent_spec_id") or "-"),
        )
    console.print(table)


@runs_app.command(name="ls")
def runs_list(
    experiment_id: str = typer.Option(..., "--experiment-id", help="Experiment ID."),
    limit: int = typer.Option(50, "--limit", min=1, max=200),
    offset: int = typer.Option(0, "--offset", min=0),
    token: Optional[str] = api_key_option(),
    billing_entity_uid: Optional[str] = billing_option(),
    as_json: bool = json_option(),
) -> None:
    """List the runs of an experiment."""
    client = group.make_client(token=token)
    payload = client.evals_list_runs(
        experiment_id,
        limit=limit,
        offset=offset,
        account_uid=billing_entity_uid,
    )
    if as_json:
        print_json(payload)
        return
    runs = payload.get("runs") or []
    table = Table(title=f"Runs ({len(runs)})")
    table.add_column("Run", style="cyan")
    table.add_column("Status", style="white")
    table.add_column("Pass Rate", style="white")
    table.add_column("Run Environment", style="white")
    table.add_column("Created", style="white")
    for run in runs:
        status_value = str(run.get("status", ""))
        metrics = run.get("metrics") or {}
        summary = run.get("summary") or {}
        pass_rate = metrics.get("pass_rate")
        if isinstance(pass_rate, (float, int)):
            pass_rate_text = f"{float(pass_rate) * 100:.1f}%"
        else:
            pass_rate_text = "n/a"
        run_environment = str(
            summary.get("run_environment") or summary.get("launch_source") or ""
        )
        table.add_row(
            str(run.get("uid", "")),
            f"[{_status_style(status_value)}]{status_value}[/{_status_style(status_value)}]",
            pass_rate_text,
            run_environment,
            str(run.get("created_at", "")),
        )
    console.print(table)


@runs_app.command(name="launch")
def runs_launch(
    experiment_id: str = typer.Option(..., "--experiment-id", help="Experiment ID."),
    status: str = typer.Option("queued", "--status", help="Initial run status."),
    run_mode: Optional[str] = typer.Option(
        None, "--run-mode", help="Run mode hint (batch/interactive)."
    ),
    agent_runtime_name: Optional[str] = typer.Option(
        None, "--agent-pod-name", help="Agent pod for interactive execution."
    ),
    submitted_code_file: Optional[str] = typer.Option(
        None,
        "--submitted-code-file",
        help="Python file to execute in interactive mode.",
    ),
    evalset_evaluator_json: list[str] = typer.Option(
        [],
        "--evalset-evaluator-json",
        help="Repeatable JSON object for evalset-level evaluators attached to this run context.",
    ),
    report_evaluator_json: list[str] = typer.Option(
        [],
        "--report-evaluator-json",
        help="Repeatable JSON object for evalset-level report evaluators attached to this run context.",
    ),
    metrics_json: Optional[str] = typer.Option(
        None, "--metrics-json", help="Inline metrics JSON object."
    ),
    summary_json: Optional[str] = typer.Option(
        None, "--summary-json", help="Inline summary JSON object."
    ),
    report_json: Optional[str] = typer.Option(
        None, "--report-json", help="Inline report JSON object."
    ),
    metrics_file: Optional[str] = typer.Option(
        None, "--metrics-file", help="Path to metrics JSON object."
    ),
    summary_file: Optional[str] = typer.Option(
        None, "--summary-file", help="Path to summary JSON object."
    ),
    report_file: Optional[str] = typer.Option(
        None, "--report-file", help="Path to report JSON object."
    ),
    started_at: Optional[str] = typer.Option(
        None, "--started-at", help="ISO timestamp override."
    ),
    ended_at: Optional[str] = typer.Option(
        None, "--ended-at", help="ISO timestamp override."
    ),
    token: Optional[str] = api_key_option(),
    billing_entity_uid: Optional[str] = billing_option(),
    as_json: bool = json_option("the run recorded"),
) -> None:
    """Record a run of an experiment, tagged as launched from the CLI."""
    cli_summary: dict[str, Any] = {
        "launch_source": "datalayer-cli",
        "launched_at": _now_iso(),
    }
    if run_mode:
        cli_summary["run_mode"] = run_mode
    if agent_runtime_name:
        cli_summary["runtime_name"] = agent_runtime_name
    if submitted_code_file:
        path = Path(submitted_code_file)
        if not path.exists():
            raise typer.BadParameter(
                f"submitted code file not found: {submitted_code_file}"
            )
        cli_summary["submitted_code"] = path.read_text(encoding="utf-8")

    evalset_evaluators = _parse_evaluator_specs(
        evalset_evaluator_json,
        "--evalset-evaluator-json",
    )
    report_evaluators = _parse_evaluator_specs(
        report_evaluator_json,
        "--report-evaluator-json",
    )
    if evalset_evaluators:
        cli_summary["evalset_evaluators"] = evalset_evaluators
    if report_evaluators:
        cli_summary["report_evaluators"] = report_evaluators

    metrics = _merge_dicts(
        _parse_json_file(metrics_file, "--metrics-file"),
        _parse_json_value(metrics_json, "--metrics-json"),
    )
    summary = _merge_dicts(
        _parse_json_file(summary_file, "--summary-file"),
        _parse_json_value(summary_json, "--summary-json"),
        cli_summary,
    )
    report = _merge_dicts(
        _parse_json_file(report_file, "--report-file"),
        _parse_json_value(report_json, "--report-json"),
    )
    if evalset_evaluators or report_evaluators:
        report = _merge_dicts(
            report,
            {
                "evalset_evaluators": {
                    "evalset_evaluators": evalset_evaluators,
                    "report_evaluators": report_evaluators,
                }
            },
        )

    client = group.make_client(token=token)
    payload = client.evals_create_run(
        experiment_id,
        status=status,
        started_at=started_at,
        ended_at=ended_at,
        metrics=metrics,
        summary=summary,
        report=report,
        account_uid=billing_entity_uid,
    )
    run = payload.get("run") or {}
    if as_json:
        print_json(run)
        return
    console.print(f"[green]Run recorded:[/green] {run.get('uid', '')}")
    page = (
        launch_url(str(run["launch_id"]))
        if run.get("launch_id")
        else benchmark_url(str(run.get("evalset_id") or ""))
    )
    if page:
        console.print(f"Open: {page}")


@runs_app.command(name="watch")
def runs_watch(
    run_id: str = typer.Argument(..., help="Run ID."),
    interval_seconds: float = typer.Option(
        3.0, "--interval", min=0.5, help="Polling interval."
    ),
    timeout_seconds: int = typer.Option(
        600, "--timeout", min=5, help="Timeout in seconds."
    ),
    token: Optional[str] = api_key_option(),
    billing_entity_uid: Optional[str] = billing_option(),
    as_json: bool = json_option("the run once it ends"),
) -> None:
    """Follow a run until it ends."""
    client = group.make_client(token=token)
    say = group.narrator(as_json)
    started = time.time()
    last_status = ""

    while True:
        payload = client.evals_get_run(run_id, account_uid=billing_entity_uid)
        run = payload.get("run") or {}
        status = str(run.get("status", "unknown"))
        if status != last_status:
            say(
                f"[{_status_style(status)}]{status}[/{_status_style(status)}] "
                f"pass_rate={percent((run.get('metrics') or {}).get('pass_rate'))} "
                f"updated={run.get('updated_at', '')}"
            )
            last_status = status

        if is_terminal_run_status(status):
            if as_json:
                print_json(run)
            return

        if time.time() - started >= timeout_seconds:
            raise typer.Exit(1)

        time.sleep(interval_seconds)


@experiments_app.command(name="rm")
def experiments_rm(
    experiment_id: str = typer.Argument(..., help="The experiment."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Do not ask."),
    token: Optional[str] = api_key_option(),
    billing_entity_uid: Optional[str] = billing_option(),
    as_json: bool = json_option(),
) -> None:
    """Remove an experiment, with its runs."""
    group.confirm(f"Remove experiment {experiment_id}, with its runs?", yes)
    payload = group.make_client(token=token).evals_delete_experiment(
        experiment_id, account_uid=billing_entity_uid
    )
    if as_json:
        print_json(payload)
        return
    console.print(f"Experiment {experiment_id} removed.")


@runs_app.command(name="rm")
def runs_rm(
    run_id: str = typer.Argument(..., help="The run."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Do not ask."),
    token: Optional[str] = api_key_option(),
    billing_entity_uid: Optional[str] = billing_option(),
    as_json: bool = json_option(),
) -> None:
    """Remove a run."""
    group.confirm(f"Remove run {run_id}?", yes)
    payload = group.make_client(token=token).evals_delete_run(
        run_id, account_uid=billing_entity_uid
    )
    if as_json:
        print_json(payload)
        return
    console.print(f"Run {run_id} removed.")


@runs_app.command(name="cancel")
def runs_cancel(
    run_id: str = typer.Argument(..., help="The run."),
    token: Optional[str] = api_key_option(),
    billing_entity_uid: Optional[str] = billing_option(),
    as_json: bool = json_option("the run cancelled"),
) -> None:
    """Stop a run: its execution is stopped and it ends cancelled."""
    payload = group.make_client(token=token).evals_cancel_run(
        run_id, account_uid=billing_entity_uid
    )
    if as_json:
        print_json(payload.get("run") or {})
        return
    stopped = (
        "its execution stopped"
        if payload.get("execution_stopped")
        else "nothing was executing"
    )
    console.print(f"Run {run_id} cancelled: {stopped}.")


app.add_typer(experiments_app, rich_help_panel=group.RUN)
app.add_typer(runs_app, rich_help_panel=group.RUN)
app.add_typer(launches_app, rich_help_panel=group.RUN)
