# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Talk to an agent at its address: `agent ask`, and `agent connect` on an address.

The caller is the person signed in: their own Datalayer key is sent, as a
Bearer, to ``https://<slug>.agent.<domain>`` and nowhere else. The transport is
the session API (AG-UI events, ``/api/v1/agents/{agent_uid}/sessions``), what
the agent's page speaks: the session is the caller's, under the agent's
policies and within its spend limit. What the agent reaches in their name
(``as: user``, its owner's accounts when the connection is lent) it reaches
once they let it act in their name, for 90 days: ``--in-my-name``, or the
question `agent connect` asks.
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict, Optional, Sequence, Tuple

import typer

from agent_runtimes.agents.hosted import (
    AtAddress,
    HostedRefused,
    at_address,
    let_act,
    may_act,
    servers_in_their_name,
    slug_of_address,
)
from agent_runtimes.commands.runtimes import (
    _API_KEY,
    _IAM_URL,
    _bearer,
    _clients,
    _json_option,
    _make_client,
    _print_json,
    _refuse,
    _say,
    console,
)

_IN_MY_NAME = typer.Option(
    False,
    "--in-my-name",
    help="Let this agent act in your name for 90 days, in what it reaches for who uses it "
    "(ended in Settings, In your name, or with `agent permissions in-my-name end`).",
)


def _http(client: Any) -> Any:
    """The client the platform's services are asked with, as the caller."""
    import logging

    import httpx

    logging.getLogger("httpx").setLevel(logging.WARNING)
    return _clients["runtime"] or httpx.Client(headers=_bearer(client), timeout=30.0)


def _opened(
    address: str, token: Optional[str], iam_url: Optional[str], base: str = ""
) -> Tuple[Any, Any, AtAddress, Any]:
    """The agent at an address (its URL or its slug) and the place its sessions are, as the caller."""
    from agent_runtimes.sessions.places import RuntimePlace

    said = address.strip()
    slug = slug_of_address(said) if "://" in said else said
    if not slug:
        raise HostedRefused(
            f"{said} is not an agent's address: https://<slug>.agent.datalayer.ai, or its slug."
        )
    client = _make_client(token=token, iam_url=iam_url)
    http = _http(client)
    agent = at_address(http, client.urls.ai_agents_url, slug)
    place = RuntimePlace(
        base=base or agent.url,
        agent_uid=agent.agent_uid,
        headers=_bearer(client),
        client=_clients["runtime"],
        deployment_uid=agent.deployment_uid,
    )
    return client, http, agent, place


def _needs_their_name(client: Any, http: Any, agent: AtAddress) -> list[str]:
    """The servers the agent reaches in the caller's name, when they have not let it yet."""
    if may_act(http, client.urls.iam_url, agent.deployment_uid):
        return []
    spec = agent.spec
    if spec is None:
        # Its owner is answered the deployment, not its spec: read of the version it runs.
        from agent_runtimes.client.agent_client import AGENTS_API_PATH

        answered = http.get(
            f"{str(client.urls.runtimes_url).rstrip('/')}{AGENTS_API_PATH}"
            f"/{agent.agent_uid}/versions/{agent.version}"
        )
        if answered.status_code >= 300:
            raise HostedRefused(
                f"What {agent.name} reaches could not be read ({answered.status_code})."
            )
        spec = (answered.json().get("definition") or {}).get("spec") or {}
    return servers_in_their_name(spec)


def _without(name: str, servers: list[str]) -> str:
    """What the agent ``name`` names, not let act in the caller's name, goes without."""
    return (
        f"{name} may not act in your name yet: it goes without {', '.join(servers)}. "
        "--in-my-name lets it, for 90 days."
    )


#: How long to wait, in seconds, before each new try of an address that
#: nothing answers yet: a deploy's address takes a minute or so to be routed.
ADDRESS_WAITS: Tuple[float, ...] = (5.0,) * 12


def not_routed(refused: Any) -> bool:
    """Whether a refusal is the address's router saying nothing is there
    yet (its bare ``404 page not found``), not the agent's own 404.
    """
    return (
        getattr(refused, "status", 0) == 404
        and str(getattr(refused, "reason", "")).strip().lower() == "404 page not found"
    )


def _turn(
    place: Any, line: str, session: str, name: str, timeout: float
) -> Dict[str, Any]:
    """One turn of the conversation, or `HostedRefused` with the agent's sentence.

    An address nothing answers at yet (just deployed: its router says
    ``404 page not found``, nothing reached the agent) is tried again for
    about a minute (`ADDRESS_WAITS`), said on standard error, then refused
    in a sentence.
    """
    import time

    from agent_runtimes.sessions.refused import SessionsRefused

    for wait in (*ADDRESS_WAITS, None):
        try:
            return dict(
                asyncio.run(
                    place.say(line, session_uid=session, name=name, timeout=timeout)
                )
            )
        except SessionsRefused as refused:
            if not not_routed(refused):
                raise HostedRefused(refused.reason) from None
            if wait is None:
                raise HostedRefused(
                    f"Nothing answers at {place.base} yet: a deployed agent's address "
                    "takes a minute or so to be reachable. Try again in a minute."
                ) from None
            _say(f"{place.base} is not reachable yet: trying again in {wait:g}s.")
            time.sleep(wait)
    raise AssertionError("unreachable")  # pragma: no cover


def ask(
    address: str = typer.Argument(
        ..., help="The agent: https://<slug>.agent.datalayer.ai, or its slug."
    ),
    question: str = typer.Argument(..., help="What to ask it."),
    session: str = typer.Option(
        "",
        "--session",
        help="The session it is the next turn of (its ULID, or its address); a new one unsaid.",
    ),
    name: str = typer.Option("", "--name", help="The new session's name."),
    in_my_name: bool = _IN_MY_NAME,
    timeout: float = typer.Option(
        600.0, "--timeout", help="How many seconds to wait for the answer."
    ),
    as_json: bool = _json_option("the turn"),
    token: Optional[str] = _API_KEY,
    iam_url: Optional[str] = _IAM_URL,
) -> None:
    """Ask an agent one question at its address, as yourself.

    An agent of yours, or one shared with you (execute): your Datalayer key is
    what it knows you by. The answer is printed; the session, on standard
    error, goes on with --session. Exits 1 when the turn failed.
    """
    import httpx

    from agent_runtimes.sessions.places import session_uid_of
    from agent_runtimes.sessions.refused import SessionsRefused

    if not question.strip():
        _refuse("Ask it something.")
        return
    try:
        client, http, agent, place = _opened(address, token, iam_url)
        held = session_uid_of(session, place) if session else ""
        if in_my_name:
            let_act(http, client.urls.iam_url, agent)
        said = _turn(place, question, held, name, timeout)
    except SessionsRefused as refused:
        _refuse(refused.reason)
        return
    except (HostedRefused, httpx.HTTPError, ValueError) as refused:
        _refuse(refused)
        return
    if said.get("goes_without"):
        # The turn's stream said it: nothing is read for it before the question is sent.
        _say(_without(agent.name, list(said["goes_without"])))
    said = {
        "agent_uid": agent.agent_uid,
        "deployment_uid": agent.deployment_uid,
        "url": agent.url,
        "transport": "ag-ui",
        **said,
    }
    if as_json:
        _print_json(said)
        if said["status"] in ("failed", "refused"):
            raise typer.Exit(1)
        return
    _say(f"Session {said['address']}" + ("." if held else " opened."))
    _print_turn(said)


def _print_turn(said: Dict[str, Any]) -> None:
    """The answer, and what the turn waits on or failed with."""
    if said["answer"]:
        console.print(said["answer"], markup=False, highlight=False)
    if said["status"] == "waiting":
        _say(said["failure_cause"])
    elif said["status"] in ("failed", "refused"):
        cause = said["failure_cause"] or "The turn failed."
        _refuse(cause)


def converse(
    address: str,
    token: Optional[str] = None,
    *,
    base: str = "",
    prompts: Sequence[str] = (),
    name: Optional[str] = None,
    output: Optional[str] = None,
) -> int:
    """Chat with the deployed agent at an address (its URL or its slug), in a
    new session of the caller's: `agent connect`, `agent --connect <agent>` and
    *New session* in the picker. The exit code.

    ``base`` is where the agent is reached when it is not at its address: the
    runtime its owner runs it on, as ai-agents says it to whoever may talk to it.
    """
    import httpx

    from agent_runtimes.chat.always_on import chat
    from agent_runtimes.sessions.refused import SessionsRefused

    try:
        client, http, agent, place = _opened(address, token, None, base)
        missing = _needs_their_name(client, http, agent)
        if missing:
            if not prompts and typer.confirm(
                f"{agent.name} reaches {', '.join(missing)} in your name. "
                "Let it act in your name, for 90 days?",
                default=False,
            ):
                let_act(http, client.urls.iam_url, agent)
            else:
                _say(_without(agent.name, missing))
        return chat(
            place,
            agent_name=agent.name,
            token=_bearer(client)["Authorization"].removeprefix("Bearer "),
            runtime_uid=agent.runtime_uid,
            prompts=prompts,
            name=name,
            output=output,
        )
    except SessionsRefused as refused:
        _refuse(refused.reason)
    except (HostedRefused, httpx.HTTPError, ValueError) as refused:
        _refuse(refused)
    return 1
