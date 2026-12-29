# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A benchmark's publication packages: `agent benchmarks publications ls|create|rm`.

A package is the immutable snapshot of everything a benchmark's numbers
depend on: its version, the launches published, a report, the comments and
decisions selected. The leaderboard counts the runs of packages only, and a
package withdrawn stays as it was written.
"""

from __future__ import annotations

from typing import Optional

import typer
from rich.table import Table

from agent_runtimes.commands.benchmarks import group
from agent_runtimes.commands.benchmarks.group import (
    api_key_option,
    billing_option,
    console,
    json_option,
    print_json,
)

app = group.sub_app(
    "publications", "Publish the packages a benchmark's leaderboard counts."
)


@app.command(name="ls")
def publications_ls(
    evalset_id: str = typer.Argument(..., help="The benchmark."),
    limit: int = typer.Option(50, "--limit", min=1, max=200),
    offset: int = typer.Option(0, "--offset", min=0),
    token: Optional[str] = api_key_option(),
    billing_entity_uid: Optional[str] = billing_option(),
    as_json: bool = json_option("the packages"),
) -> None:
    """List every package published of a benchmark, withdrawn ones included."""
    payload = group.make_client(token=token).evals_list_publications(
        evalset_id, limit=limit, offset=offset, account_uid=billing_entity_uid
    )
    publications = [
        item for item in payload.get("publications") or [] if isinstance(item, dict)
    ]
    if as_json:
        print_json(publications)
        return
    table = Table(
        title=f"Packages of {evalset_id} ({payload.get('total', len(publications))})"
    )
    for column in ("Package", "Status", "Version", "Launches", "Created", "Note"):
        table.add_column(column, style="cyan" if column == "Package" else "white")
    for item in publications:
        table.add_row(
            str(item.get("uid") or ""),
            str(item.get("status") or ""),
            str(item.get("evalset_version") or ""),
            ", ".join(str(launch) for launch in item.get("launch_ids") or []),
            str(item.get("created_at") or ""),
            str(item.get("note") or ""),
        )
    console.print(table)


@app.command(name="create")
def publications_create(
    evalset_id: str = typer.Argument(..., help="The benchmark: yours."),
    launch: list[str] = typer.Option(
        [],
        "--launch",
        help="A launch whose results are published, repeatable: the benchmark's own by default.",
    ),
    report: str = typer.Option("", "--report", help="The report published with it."),
    comment: list[str] = typer.Option(
        [], "--comment", help="A comment selected for publication, repeatable."
    ),
    decision: list[str] = typer.Option(
        [], "--decision", help="A decision selected for publication, repeatable."
    ),
    note: str = typer.Option("", "--note", help="What this package is."),
    version: Optional[int] = typer.Option(
        None, "--version", min=1, help="The version published: the current by default."
    ),
    token: Optional[str] = api_key_option(),
    billing_entity_uid: Optional[str] = billing_option(),
    as_json: bool = json_option("the package"),
) -> None:
    """Publish a package of a benchmark: what its leaderboard counts.

    A package that would name a secret, cite data that is not public, carry
    a restricted prompt or publish a report nobody approved is refused, with
    the reasons, and nothing is written.
    """
    payload = group.make_client(token=token).evals_publish_package(
        evalset_id,
        launch_ids=launch,
        report_id=report,
        comment_uids=comment,
        decision_uids=decision,
        note=note,
        version=version,
        account_uid=billing_entity_uid,
    )
    publication = payload.get("publication") or {}
    if as_json:
        print_json(publication)
        return
    console.print(
        f"Package {publication.get('uid')} of {evalset_id} published: version "
        f"{publication.get('evalset_version')}, "
        f"{len(publication.get('launch_ids') or [])} launch(es)."
    )


@app.command(name="rm")
def publications_rm(
    evalset_id: str = typer.Argument(..., help="The benchmark."),
    publication_id: str = typer.Argument(..., help="The package."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Do not ask."),
    token: Optional[str] = api_key_option(),
    billing_entity_uid: Optional[str] = billing_option(),
    as_json: bool = json_option(),
) -> None:
    """Withdraw a package from the library: what it holds stays as written."""
    group.confirm(
        f"Withdraw package {publication_id} of {evalset_id} from the library?", yes
    )
    payload = group.make_client(token=token).evals_withdraw_publication(
        evalset_id, publication_id, account_uid=billing_entity_uid
    )
    if as_json:
        print_json(payload.get("publication") or {})
        return
    console.print(f"Package {publication_id} of {evalset_id} withdrawn.")
