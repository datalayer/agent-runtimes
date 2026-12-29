# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Live monitoring: `agent benchmarks live targets|events|alerts|emit`.

An agent in production reports what it was graded on as live events
(`emit`); each target (an agent, an experiment) is read in rolling windows
(`targets`, `events`), and the windows raise alerts on failure spikes and
drifts (`alerts`). An event bound to an experiment is graded with that
experiment's evals and counted into its open interactive launch.
"""

from __future__ import annotations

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
    percent,
    print_json,
)

app = group.sub_app(
    "live", "Emit and read the live events graded on agents in production."
)

WINDOW_HELP = "Window: 1h, 6h, 24h, 7d, 30d."


@app.command(name="targets")
def live_targets(
    window: str = typer.Option("24h", "--window", help=WINDOW_HELP),
    limit: int = typer.Option(50, "--limit", min=1, max=200),
    token: Optional[str] = api_key_option(),
    billing_entity_uid: Optional[str] = billing_option(),
    as_json: bool = json_option(),
) -> None:
    """List the live targets and how they did in the window."""
    client = group.make_client(token=token)
    payload = client.evals_list_live_targets(
        window=window,
        limit=limit,
        account_uid=billing_entity_uid,
    )
    if as_json:
        print_json(payload.get("targets") or [])
        return
    targets = payload.get("targets") or []
    table = Table(title=f"Live targets ({len(targets)})")
    table.add_column("Target", style="cyan")
    table.add_column("Type", style="white")
    table.add_column("Events", style="white")
    table.add_column("Pass Rate", style="white")
    table.add_column("Avg Value", style="white")
    table.add_column("Last Event", style="white")
    for item in targets:
        table.add_row(
            str(item.get("target_id", "")),
            str(item.get("target_type", "")),
            str(item.get("event_count", 0)),
            percent(item.get("pass_rate")),
            str(item.get("avg_value", "n/a")),
            str(item.get("last_event_at", "")),
        )
    console.print(table)


@app.command(name="events")
def live_events(
    target_id: str = typer.Argument(..., help="The target: an agent, an experiment."),
    target_type: str = typer.Option(
        "agent", "--target-type", help="agent or experiment."
    ),
    window: str = typer.Option("24h", "--window", help=WINDOW_HELP),
    evaluator: Optional[str] = typer.Option(
        None, "--eval", help="Only the events of this eval."
    ),
    limit: int = typer.Option(50, "--limit", min=1, max=200),
    offset: int = typer.Option(0, "--offset", min=0),
    token: Optional[str] = api_key_option(),
    billing_entity_uid: Optional[str] = billing_option(),
    as_json: bool = json_option("the events"),
) -> None:
    """List the live events of a target, newest first."""
    payload = group.make_client(token=token).evals_list_live_events(
        target_id=target_id,
        target_type=target_type,
        window=window,
        evaluator_name=evaluator,
        limit=limit,
        offset=offset,
        account_uid=billing_entity_uid,
    )
    events = [item for item in payload.get("events") or [] if isinstance(item, dict)]
    if as_json:
        print_json(events)
        return
    table = Table(
        title=f"Live events of {target_id} ({payload.get('total', len(events))})"
    )
    for column in ("At", "Eval", "Metric", "Value", "Label", "Passed"):
        table.add_column(column, style="cyan" if column == "At" else "white")
    for event in events:
        passed = event.get("passed")
        table.add_row(
            str(event.get("created_at") or ""),
            str(event.get("evaluator_name") or ""),
            str(event.get("metric_name") or ""),
            "" if event.get("value_num") is None else str(event.get("value_num")),
            str(event.get("label") or ""),
            "" if passed is None else ("yes" if passed else "no"),
        )
    console.print(table)


@app.command(name="alerts")
def live_alerts(
    target_id: Optional[str] = typer.Option(
        None, "--target-id", help="Only this target's."
    ),
    target_type: Optional[str] = typer.Option(
        None, "--target-type", help="Only targets of this type."
    ),
    experiment_id: Optional[str] = typer.Option(
        None, "--experiment-id", help="Only this experiment's."
    ),
    launch_id: Optional[str] = typer.Option(
        None, "--launch-id", help="Only this launch's."
    ),
    window: str = typer.Option("24h", "--window", help=WINDOW_HELP),
    limit: int = typer.Option(50, "--limit", min=1, max=200),
    token: Optional[str] = api_key_option(),
    billing_entity_uid: Optional[str] = billing_option(),
    as_json: bool = json_option("the alerts"),
) -> None:
    """List the alerts the rolling windows raised: failure spikes and drifts."""
    payload = group.make_client(token=token).evals_list_live_alerts(
        target_id=target_id,
        target_type=target_type,
        experiment_id=experiment_id,
        launch_id=launch_id,
        window=window,
        limit=limit,
        account_uid=billing_entity_uid,
    )
    alerts = [item for item in payload.get("alerts") or [] if isinstance(item, dict)]
    if as_json:
        print_json(alerts)
        return
    if not alerts:
        console.print(f"No alert in the last {window}.")
        return
    table = Table(title=f"Live alerts ({len(alerts)})")
    for column in ("At", "Target", "Kind", "What"):
        table.add_column(column, style="cyan" if column == "At" else "white")
    for alert in alerts:
        table.add_row(
            str(alert.get("created_at") or ""),
            f"{alert.get('target_id', '')} ({alert.get('target_type', '')})",
            str(alert.get("kind") or ""),
            str(alert.get("message") or ""),
        )
    console.print(table)


def _attributes(values: list[str]) -> dict[str, Any]:
    attributes: dict[str, Any] = {}
    for item in values:
        key, separator, value = item.partition("=")
        if not separator or not key.strip():
            raise typer.BadParameter(f"--attribute takes key=json: {item!r}.")
        attributes[key.strip()] = parse_json(value, "--attribute")
    return attributes


@app.command(name="emit")
def live_emit(
    target_id: str = typer.Argument(
        ..., help="The target: the agent, or the experiment."
    ),
    target_type: str = typer.Option(
        "agent", "--target-type", help="agent or experiment."
    ),
    evaluator: Optional[str] = typer.Option(
        None, "--eval", help="The eval this event reports."
    ),
    metric: Optional[str] = typer.Option(None, "--metric", help="The metric measured."),
    value: Optional[float] = typer.Option(None, "--value", help="The value measured."),
    label: Optional[str] = typer.Option(None, "--label", help="A label for the event."),
    passed: Optional[bool] = typer.Option(
        None,
        "--passed/--failed",
        help="Whether it passed: graded by the experiment when absent.",
    ),
    attribute: list[str] = typer.Option(
        [], "--attribute", help="key=json, repeatable: the output graded, the case..."
    ),
    experiment_id: Optional[str] = typer.Option(
        None, "--experiment-id", help="The experiment that grades and counts it."
    ),
    evalset_id: Optional[str] = typer.Option(
        None, "--benchmark-id", help="The benchmark it belongs to."
    ),
    case_id: Optional[str] = typer.Option(
        None, "--case-id", help="The task it answered: its expected output grades it."
    ),
    created_at: Optional[str] = typer.Option(
        None, "--at", help="When it happened, ISO 8601: now by default."
    ),
    token: Optional[str] = api_key_option(),
    billing_entity_uid: Optional[str] = billing_option(),
    as_json: bool = json_option("the event and the alerts it raised"),
) -> None:
    """Report one live event of a target, as an agent in production does."""
    payload = group.make_client(token=token).evals_create_live_event(
        target_id=target_id,
        target_type=target_type,
        evaluator_name=evaluator,
        metric_name=metric,
        value_num=value,
        label=label,
        passed=passed,
        attributes=_attributes(attribute),
        created_at=created_at,
        experiment_id=experiment_id,
        evalset_id=evalset_id,
        case_id=case_id,
        account_uid=billing_entity_uid,
    )
    if as_json:
        print_json(payload)
        return
    event = payload.get("event") or {}
    graded = event.get("passed")
    console.print(
        f"Event {event.get('uid')} of {target_id} recorded"
        + ("" if graded is None else (": passed" if graded else ": failed"))
        + (
            ""
            if event.get("value_num") is None
            else f", value {event.get('value_num')}"
        )
        + "."
    )
    for alert in payload.get("alerts") or []:
        console.print(
            f"[yellow]Alert {alert.get('kind')}:[/yellow] {alert.get('message') or ''}"
        )
