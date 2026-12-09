# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""``agent conformance aarm``: verify, from a terminal, that a local agent conforms to AARM.

Every tool call of an agent run here is decided by its session's mediator,
and each decision is a signed, chained receipt under ``~/.agent-shield`` (or
``AGENT_SHIELD_HOME``). These commands read them:

- ``receipts`` lists them, of one session or the latest;
- ``verify`` verifies the whole log offline, from the agent's public key;
- ``deferrals`` and ``resolve`` are a resolver's side of a suspended call;
- ``selftest`` runs AARM's conformance tests against the Shield's mediator;
- ``status`` and ``key`` say what is in force on this machine;
- ``components`` lists AARM's seven components with their tests and their
  state, of this machine or, with ``--cloud``, of the Datalayer MCP gateway.

The logic is the Shield's (:mod:`agent_shield.aarm`); ``selftest``,
``deferrals``, ``resolve``, ``status`` and ``key`` are its own commands.
"""

from __future__ import annotations

import json
from typing import Any, Optional

import typer
from agent_shield.aarm import LocalSigner, default_key_path, public_keys, verify
from agent_shield.aarm import cli as shield_cli

from agent_runtimes.guardrails.aarm import receipt_log, session_receipts

app = typer.Typer(
    name="aarm",
    help="Verify a local agent's AARM receipts, deferrals and conformance.",
    no_args_is_help=True,
    pretty_exceptions_show_locals=False,
)


@app.command("receipts")
def receipts(
    session: Optional[str] = typer.Option(
        None, "--session", "-s", help="Only the receipts of this session."
    ),
    last: int = typer.Option(20, "--last", "-n", help="How many of the latest."),
    as_json: bool = typer.Option(False, "--json", help="The receipts as JSON."),
) -> None:
    """List the receipts of a session's decisions, or the latest."""
    rows = session_receipts(session) if session else receipt_log().rows()
    rows = rows[-last:] if last > 0 else rows
    if as_json:
        typer.echo(json.dumps(rows, indent=2))
        return
    if not rows:
        typer.echo(
            f"No receipt of the session {session}."
            if session
            else "No receipt yet: no agent decided a call on this machine."
        )
        return
    for row in rows:
        action = row.get("action") or {}
        typer.echo(
            f"{row.get('seq'):>6}  {row.get('ts')}  {str(row.get('session') or '-')[:12]:<12} "
            f"{row.get('decision'):<8} {action.get('class') or '-':<8} {row.get('reason')}"
        )


@app.command("verify")
def verify_receipts(
    as_json: bool = typer.Option(False, "--json", help="The verification as JSON."),
) -> None:
    """Verify the receipts offline: hashes, signatures and chain."""
    log = receipt_log()
    rows = log.rows()
    if not rows:
        typer.echo(f"There is no receipt to verify at {log.path}.")
        raise typer.Exit(2)
    keys = public_keys()
    if default_key_path().is_file():
        signer = LocalSigner()
        keys[signer.key_id] = signer.public_key()
    result = verify(rows, keys)
    if as_json:
        typer.echo(json.dumps(result.to_json(), indent=2))
    elif result.ok:
        typer.echo(
            f"{result.receipts} receipts verify: none was changed, removed or reordered "
            f"(signed by {', '.join(result.keys) or 'no key'})."
        )
    else:
        typer.echo(f"{len(result.problems)} problems in {result.receipts} receipts:")
        for problem in result.problems[:50]:
            typer.echo(f"  - {problem}")
    if not result.ok:
        raise typer.Exit(1)


def _gateway_components(level: str, org: str, team: str, tests: bool) -> dict[str, Any]:
    """The seven components as the Datalayer MCP gateway has them, read with the person's credentials."""
    import httpx

    from agent_runtimes.agent.launch import NotSignedIn, make_client
    from agent_runtimes.mcp.datalayer_gateway import gateway_url

    try:
        _, token = make_client()
    except NotSignedIn as error:
        typer.echo(f"{error} Sign in to read the gateway's components.", err=True)
        raise typer.Exit(2) from None
    base = gateway_url().split("?", 1)[0].rstrip("/").removesuffix("/mcp")
    params = {"level": level, "tests": "true" if tests else "false"}
    if org:
        params["org"] = org
    if team:
        params["team"] = team
    try:
        answer = httpx.get(
            f"{base}/api/mcp/v1/aarm/components",
            params=params,
            headers={"Authorization": f"Bearer {token}"},
            timeout=60,
        )
    except httpx.HTTPError as error:
        typer.echo(f"The gateway at {base} could not be reached: {error}", err=True)
        raise typer.Exit(1) from None
    if answer.status_code != 200:
        detail = (
            answer.json().get("detail")
            if "json" in answer.headers.get("content-type", "")
            else answer.text
        )
        typer.echo(f"The gateway refused ({answer.status_code}): {detail}", err=True)
        raise typer.Exit(1)
    return answer.json()


@app.command("components")
def components(
    cloud: bool = typer.Option(
        False,
        "--cloud",
        help="The Datalayer MCP gateway's components, not this machine's.",
    ),
    level: str = typer.Option(
        "personal", "--level", help="With --cloud: personal, team or organization."
    ),
    org: str = typer.Option("", "--org", help="With --cloud: the organization's uid."),
    team: str = typer.Option("", "--team", help="With --cloud: the team's uid."),
    as_json: bool = typer.Option(False, "--json", help="The components as JSON."),
    no_tests: bool = typer.Option(
        False, "--no-tests", help="Only the state: do not run the conformance tests."
    ),
) -> None:
    """Show AARM's seven components: what each does, its tests and its state."""
    if not cloud:
        shield_cli.components(as_json=as_json, no_tests=no_tests)
        return
    found = _gateway_components(level, org, team, not no_tests)
    if as_json:
        typer.echo(json.dumps(found, indent=2))
    else:
        for row in found["components"]:
            mark = shield_cli._MARK[row["status"]]
            typer.echo(f"{mark} {row['name']} ({', '.join(row['requirements'])})")
            typer.echo(f"    {row['does']}")
            for test in row["tests"]:
                typer.echo(
                    f"    {shield_cli._MARK[test['status']]} {test['req']} {test['test']}"
                )
            for line in shield_cli._state_lines(row["id"], row["state"]):
                typer.echo(f"    · {line}")
        window = found.get("window") or {}
        typer.echo("")
        typer.echo(
            f"Read from the latest {window.get('receipts', 0)} of {window.get('of', 0)} "
            f"receipts at the {found['of']['level']} level of the gateway."
        )
    if any(row["status"] == "fail" for row in found["components"]):
        raise typer.Exit(1)


app.command("deferrals")(shield_cli.deferrals)
app.command("resolve")(shield_cli.resolve)
app.command("selftest")(shield_cli.selftest)
app.command("status")(shield_cli.status)
app.command("key")(shield_cli.key)


__all__ = ["app"]
