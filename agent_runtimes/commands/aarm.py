# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""``agent conformance aarm``: verify, from a terminal, that a local agent conforms to AARM.

Every tool call of an agent run here is decided by its session's mediator,
and each decision is a signed, chained receipt under ``~/.agent-shield`` (or
``AGENT_SHIELD_HOME``). These commands read them:

- ``receipts`` lists them, of one session or the latest — with ``--cloud``,
  those the Datalayer MCP gateway signed, read from Agent Server (ai-agents)
  at a person's, a team's or an organization's level;
- ``verify`` verifies the whole log offline, from the agent's public key —
  with ``--cloud``, one session's chain, verified by Agent Server;
- ``deferrals`` and ``resolve`` are a resolver's side of a suspended call,
  on this machine or, with ``--agent`` (and ``--server``, else
  ``AGENT_RUNTIMES_URL``), of a running agent through its runtime's routes;
- ``selftest`` runs AARM's conformance tests against the Shield's mediator;
- ``status`` and ``key`` say what is in force on this machine, ``status``
  with what of its receipts reached the Datalayer MCP gateway (a managed
  runtime sends them there: :mod:`agent_runtimes.guardrails.aarm_gateway`);
- ``components`` lists AARM's seven components with their tests and their
  state — the gateway among the telemetry's destinations when this machine
  sends there — of this machine or, with ``--cloud``, of the Datalayer MCP
  gateway.

The logic is the Shield's (:mod:`agent_shield.aarm`); ``selftest`` and
``key`` are its own commands, and so are ``deferrals`` and ``resolve`` on
this machine.
"""

from __future__ import annotations

import json
from typing import Any, Optional

import typer
from agent_shield.aarm import LocalSigner, default_key_path, public_keys, verify
from agent_shield.aarm import cli as shield_cli

from agent_runtimes.guardrails.aarm import receipt_log, session_receipts
from agent_runtimes.guardrails.aarm_gateway import gateway_state

app = typer.Typer(
    name="aarm",
    help="Verify a local agent's AARM receipts, deferrals and conformance.",
    no_args_is_help=True,
    pretty_exceptions_show_locals=False,
)


_CLOUD = typer.Option(
    False, "--cloud", help="The Datalayer MCP gateway's, not this machine's."
)
_LEVEL = typer.Option(
    "personal", "--level", help="With --cloud: personal, team or organization."
)
_ORG = typer.Option("", "--org", help="With --cloud: the organization's uid.")
_TEAM = typer.Option("", "--team", help="With --cloud: the team's uid.")


@app.command("receipts")
def receipts(
    session: Optional[str] = typer.Option(
        None, "--session", "-s", help="Only the receipts of this session."
    ),
    last: int = typer.Option(20, "--last", "-n", help="How many of the latest."),
    as_json: bool = typer.Option(False, "--json", help="The receipts as JSON."),
    cloud: bool = _CLOUD,
    level: str = _LEVEL,
    org: str = _ORG,
    team: str = _TEAM,
) -> None:
    """List a session's receipts, or the latest, of this machine or of the gateway."""
    if cloud:
        found = server_call(
            "GET",
            "/receipts",
            params={
                "level": level,
                "org": org,
                "team": team,
                "session": session or "",
                "limit": max(1, last),
            },
            reading="read the receipts",
        )
        items = found.get("items") or []
        if as_json:
            typer.echo(json.dumps(items, indent=2))
        elif not items:
            typer.echo(f"No receipt at the {level} level of Agent Server.")
        for row in [] if as_json else items:
            typer.echo(
                f"{row.get('seq'):>6}  {row.get('at')}  {str(row.get('session') or '-')[:12]:<12} "
                f"{row.get('decision'):<8} {row.get('actionClass') or '-':<8} "
                f"{row.get('tool') or '-'}: {row.get('reason')}"
            )
        return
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
    cloud: bool = _CLOUD,
    session: str = typer.Option(
        "", "--session", "-s", help="With --cloud: the session whose chain is verified."
    ),
    level: str = _LEVEL,
    org: str = _ORG,
    team: str = _TEAM,
) -> None:
    """Verify the receipts offline (hashes, signatures and chain), or a session's at the gateway."""
    if cloud:
        if not session:
            typer.echo(
                "Name the session whose receipts are verified: --session <id>.",
                err=True,
            )
            raise typer.Exit(2)
        found = server_call(
            "POST",
            "/receipts/verify",
            body={"session": session, "level": level, "org": org, "team": team},
            reading="verify the receipts",
        )
        if as_json:
            typer.echo(json.dumps(found, indent=2))
        elif found.get("ok"):
            typer.echo(
                f"{found.get('receipts')} receipts of the session {session} verify at Agent Server: "
                f"none was changed, removed or reordered (signed by {', '.join(found.get('keys') or []) or 'no key'})."
            )
        else:
            problems = found.get("problems") or []
            typer.echo(f"{len(problems)} problems in the session {session}'s receipts:")
            for problem in problems[:50]:
                typer.echo(f"  - {problem}")
        if not found.get("ok"):
            raise typer.Exit(1)
        return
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


def _signed_call(
    base: str,
    name: str,
    method: str,
    path: str,
    *,
    params: Optional[dict[str, Any]],
    body: Any,
    reading: str,
) -> Any:
    """One call with the person's credentials, to ``base``; its refusal in its own sentence."""
    import httpx

    from agent_runtimes.agent.launch import NotSignedIn, make_client

    try:
        _, token = make_client()
    except NotSignedIn as error:
        typer.echo(f"{error} Sign in to {reading}.", err=True)
        raise typer.Exit(2) from None
    options: dict[str, Any] = {
        "params": {key: value for key, value in (params or {}).items() if value},
        "headers": {"Authorization": f"Bearer {token}"},
        "timeout": 60,
    }
    if body is not None:
        options["json"] = body
    try:
        answer = getattr(httpx, method.lower())(f"{base}{path}", **options)
    except httpx.HTTPError as error:
        typer.echo(f"{name} at {base} could not be reached: {error}", err=True)
        raise typer.Exit(1) from None
    if answer.status_code != 200:
        detail = (
            answer.json().get("detail")
            if "json" in answer.headers.get("content-type", "")
            else answer.text
        )
        typer.echo(f"{name} refused ({answer.status_code}): {detail}", err=True)
        raise typer.Exit(1)
    return answer.json()


def gateway_call(
    method: str,
    path: str,
    *,
    params: Optional[dict[str, Any]] = None,
    body: Any = None,
    reading: str = "the gateway",
) -> Any:
    """One call of the Datalayer MCP gateway with the person's credentials.

    ``reading`` says what is read or done, for a person who is not signed in.
    """
    from agent_runtimes.mcp.datalayer_gateway import gateway_url

    base = gateway_url().split("?", 1)[0].rstrip("/").removesuffix("/mcp")
    return _signed_call(
        base, "The gateway", method, path, params=params, body=body, reading=reading
    )


#: Agent Server's routes on ai-agents: what the gateway decided, read and verified there.
SERVER_PATH = "/api/ai-agents/v1/server"


def server_call(
    method: str,
    path: str,
    *,
    params: Optional[dict[str, Any]] = None,
    body: Any = None,
    reading: str = "Agent Server",
) -> Any:
    """One call of Agent Server (``/api/ai-agents/v1/server...``) with the person's credentials.

    ai-agents is ``DATALAYER_AI_AGENTS_URL``, else the platform's default.
    """
    from datalayer_core.utils.urls import DatalayerURLs

    base = str(DatalayerURLs.from_environment().ai_agents_url).rstrip("/")
    return _signed_call(
        base,
        "Agent Server",
        method,
        f"{SERVER_PATH}{path}",
        params=params,
        body=body,
        reading=reading,
    )


def _gateway_components(level: str, org: str, team: str, tests: bool) -> dict[str, Any]:
    """The seven components as the Datalayer MCP gateway has them, read with the person's credentials."""
    return gateway_call(
        "GET",
        "/api/mcp/v1/aarm/components",
        params={
            "level": level,
            "tests": "true" if tests else "false",
            "org": org,
            "team": team,
        },
        reading="read the gateway's components",
    )


@app.command("components")
def components(
    cloud: bool = _CLOUD,
    level: str = _LEVEL,
    org: str = _ORG,
    team: str = _TEAM,
    as_json: bool = typer.Option(False, "--json", help="The components as JSON."),
    no_tests: bool = typer.Option(
        False, "--no-tests", help="Only the state: do not run the conformance tests."
    ),
) -> None:
    """Show AARM's seven components: what each does, its tests and its state."""
    if not cloud:
        found = _shield_json(shield_cli.components, no_tests=no_tests)
        sending = gateway_state(receipt_log().path)
        if sending is not None:
            for row in found["components"]:
                if row["id"] == "telemetry":
                    row["state"]["exporters"] = [
                        *(row["state"].get("exporters") or []),
                        sending,
                    ]
        if as_json:
            typer.echo(json.dumps(found, indent=2))
        else:
            _components_said(found)
            if not no_tests:
                typer.echo("")
                typer.echo(
                    f"{found['passed']} of {len(found['components'])} components pass their tests."
                )
        if any(row["status"] == "fail" for row in found["components"]):
            raise typer.Exit(1)
        return
    found = _gateway_components(level, org, team, not no_tests)
    if as_json:
        typer.echo(json.dumps(found, indent=2))
    else:
        _components_said(found)
        window = found.get("window") or {}
        typer.echo("")
        typer.echo(
            f"Read from the latest {window.get('receipts', 0)} of {window.get('of', 0)} "
            f"receipts at the {found['of']['level']} level of the gateway."
        )
    if any(row["status"] == "fail" for row in found["components"]):
        raise typer.Exit(1)


def _shield_json(command: Any, **options: Any) -> dict[str, Any]:
    """What one of the Shield's commands says as JSON, read here to add this runtime's own state."""
    import contextlib
    import io

    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        try:
            command(as_json=True, **options)
        except typer.Exit:
            # Its verdict is read again from what it said.
            pass
    return json.loads(said.getvalue())


def gateway_lines(sending: dict[str, Any]) -> list[str]:
    """What reached the Datalayer MCP gateway from this machine's log, in sentences."""
    lines = [
        f"to the gateway {sending['destination']}: {sending['sent']} sent "
        f"({sending['stored']} stored, {sending['already']} already there), "
        f"{sending['waiting']} waiting, {sending['refused']} refused"
        + (
            f", the last at {sending['last_sent_at']}"
            if sending["last_sent_at"]
            else ""
        )
    ]
    if sending["last_error"]:
        lines.append(f"not sent yet: {sending['last_error']}")
    for refusal in sending["refusals"][-3:]:
        lines.append(
            f"refused: receipt {refusal.get('seq')} ({str(refusal.get('id'))[:8]}): "
            f"{refusal.get('reason')}"
        )
    return lines


def _components_said(found: dict[str, Any]) -> None:
    for row in found["components"]:
        mark = shield_cli._MARK[row["status"]]
        typer.echo(f"{mark} {row['name']} ({', '.join(row['requirements'])})")
        typer.echo(f"    {row['does']}")
        for test in row["tests"]:
            typer.echo(
                f"    {shield_cli._MARK[test['status']]} {test['req']} {test['test']}"
            )
        state = dict(row["state"])
        sent = []
        if row["id"] == "telemetry":
            exporters = state.get("exporters") or []
            sent = [item for item in exporters if item.get("kind") == "gateway"]
            state["exporters"] = [
                item for item in exporters if item.get("kind") != "gateway"
            ]
        for line in shield_cli._state_lines(row["id"], state):
            typer.echo(f"    · {line}")
        for sending in sent:
            for line in gateway_lines(sending):
                typer.echo(f"    · {line}")


@app.command("status")
def status(as_json: bool = typer.Option(False, "--json")) -> None:
    """Show the agent's key, the log of receipts, what waits and what reached the gateway."""
    sending = gateway_state(receipt_log().path)
    if as_json:
        found = _shield_json(shield_cli.status)
        found["gateway"] = sending
        typer.echo(json.dumps(found, indent=2))
        return
    shield_cli.status(as_json=False)
    if sending is None:
        typer.echo("Gateway        nothing sent from this machine: it is not managed")
        return
    first, *rest = gateway_lines(sending)
    typer.echo(f"Gateway        {first}")
    for line in rest:
        typer.echo(f"               {line}")


def _on_a_runtime(server: Optional[str], agent: str) -> bool:
    return bool(server or agent)


def _runtime_call(
    server: Optional[str], agent: str, method: str, path: str, body: Any = None
) -> Any:
    """One call of a running agent's AARM routes, as `agent sessions` reaches a runtime:
    ``--server`` (else ``AGENT_RUNTIMES_URL``) and ``--agent``, with your Datalayer
    token, else the runtime's own; the runtime's refusal said in its own sentence.
    """
    import os

    import httpx

    from agent_runtimes.commands import sessions

    base = (server or os.environ.get("AGENT_RUNTIMES_URL") or "").rstrip("/")
    token = sessions._token()
    try:
        if not base and sessions._clients["make"] is None:
            raise sessions.SessionsRefused(
                "No runtime is named: say --server <url>, or set AGENT_RUNTIMES_URL."
            )
        agent_uid = sessions.runtime_agent_uid(base, agent, token)
    except sessions.SessionsRefused as refused:
        typer.echo(str(refused), err=True)
        raise typer.Exit(2) from None
    route = f"/api/v1/agents/{agent_uid}/aarm{path}"
    try:
        if sessions._clients["make"] is not None:
            answer = sessions._clients["make"](base).request(method, route, json=body)
        else:
            answer = httpx.request(
                method,
                base + route,
                json=body,
                headers=sessions._headers(token),
                timeout=30,
            )
    except httpx.HTTPError as error:
        typer.echo(f"The runtime at {base} could not be reached: {error}", err=True)
        raise typer.Exit(1) from None
    if answer.status_code != 200:
        detail = (
            answer.json().get("detail")
            if "json" in answer.headers.get("content-type", "")
            else answer.text
        )
        typer.echo(f"The runtime refused ({answer.status_code}): {detail}", err=True)
        raise typer.Exit(1)
    return answer.json()


_SERVER = typer.Option(
    None,
    "--server",
    "-s",
    help="A running agent's runtime, by its address (AGENT_RUNTIMES_URL when set).",
)
_AGENT = typer.Option(
    "",
    "--agent",
    help="A running agent, by its ULID or its agentspec id: its deferrals, not this machine's.",
)


@app.command("deferrals")
def deferrals(
    as_json: bool = typer.Option(False, "--json"),
    server: Optional[str] = _SERVER,
    agent: str = _AGENT,
) -> None:
    """List the actions suspended on this machine, or of a running agent, waiting for a resolver."""
    if not _on_a_runtime(server, agent):
        shield_cli.deferrals(as_json=as_json)
        return
    rows = _runtime_call(server, agent, "GET", "/deferrals")["deferrals"]
    if as_json:
        typer.echo(json.dumps(rows, indent=2))
        return
    if not rows:
        typer.echo("Nothing of this agent waits for you.")
        return
    for row in rows:
        typer.echo(
            f"{row['id']}  {row.get('class') or '-':<8} {row['title']} — {row['reason']} "
            f"(until {row['expires_at']}; resolved by {', '.join(row.get('resolvers') or []) or 'nobody'})"
        )


@app.command("resolve")
def resolve(
    deferral_id: str = typer.Argument(
        ..., help="The deferral's id, from `agent conformance aarm deferrals`."
    ),
    outcome: str = typer.Argument(..., help="allow or deny."),
    by: Optional[str] = typer.Option(
        None, "--by", help="On this machine: who resolves it; this account by default."
    ),
    note: Optional[str] = typer.Option(None, "--note", help="Why."),
    server: Optional[str] = _SERVER,
    agent: str = _AGENT,
) -> None:
    """Resolve a suspended action, allow or deny: on this machine, or of a running agent as you."""
    if not _on_a_runtime(server, agent):
        shield_cli.resolve(deferral_id=deferral_id, outcome=outcome, by=by, note=note)
        return
    if by:
        typer.echo(
            "A running agent's deferral is resolved as whoever your token is: --by is for this machine's.",
            err=True,
        )
        raise typer.Exit(2)
    row = _runtime_call(
        server,
        agent,
        "POST",
        f"/deferrals/{deferral_id}/resolve",
        {"outcome": outcome, "note": note or ""},
    )
    typer.echo(
        f"{row['title']}: resolved {row['resolution']['outcome']} by {row['resolution']['by']}."
    )


app.command("selftest")(shield_cli.selftest)
app.command("key")(shield_cli.key)


__all__ = ["app"]
