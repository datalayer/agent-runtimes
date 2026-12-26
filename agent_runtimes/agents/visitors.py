# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Visitors without an account, on the runtime their agent runs on.

A public agent is reached while it runs, on the runtime of its own that its
owner keeps always on: nothing is started for a visitor, and no runtime is
shared between agents. A runtime answers a visitor only for the address of a
deployment it serves, and only while ai-agents, asked as nobody, says a
visitor may talk to it (its owner made it public, it runs, it is not held at
its limit). Every other runtime refuses a visitor.

**Who calls.** A visitor holds a token ai-inference minted for them
(``POST /anonymous/token``), naming the visitor, the id their tab keeps, and
the agent it is for: ``at:<slug>``, an agent at its address. The runtime asks
ai-inference who it is for (``GET /anonymous/whoami``), as any runtime asks IAM
who a person is (`agent_runtimes.agents.callers`). A caller is then
``visitor:<id>``.

**The agent a visitor talks to** is ``at-<slug>``, held by the runtime from the
first verified call of a visitor of its address (:func:`ensure_address_agent`):
the deployment's version as ai-agents shows it to nobody, with its code when
it has code of its own. No route makes it: ``GET /api/v1/agents/current`` says
it to the visitor's page.

**A session is its own.** A visitor's session answers that visitor and nobody
else: somebody else's is not found, as for people. A token reaches the one
agent it names.

**Who pays.** The agent's owner. A visitor's turn calls its models as every
turn of the agent does, with its deployment's principal's token
(`principal.api_key_for`): the calls are metered on the deployment, to its
owner's credits, within the budget its owner keeps it always on with (its
spend limit a day). Once that budget is spent the agent answers no visitor
until tomorrow (UTC): ai-agents says so when the runtime asks whether a
visitor may talk to it, as each session opens. The visitor's own token names
them and their agent and is never what a model is called with.

**What a visitor is given.** A tool whose action class is not *read* is refused
before it runs, whatever the agent's rules say (:func:`visitor_refusal`).
Nothing is remembered and no record is sent (`AgentRecorder.kept`).

**Limits.** Per visitor, a number of turns a day
(``AGENT_RUNTIMES_VISITOR_TURNS``, 10) and a session's life from its start
(``AGENT_RUNTIMES_VISITOR_SESSION_MINUTES``, 15), each said in a sentence when
it is reached. How many new visitors one address may start in a day is
ai-inference's, where their token is minted. A visitor whose token ai-inference minted from an address on
its allowlist (``turns_unlimited``, said by ``/anonymous/whoami``) is not
counted turns: their session's minutes still hold.

**Reach.** A visitor reaches the agent's own routes only
(`agent_runtimes.agents.own_routes`): never one that makes, configures or
starts anything.
"""

from __future__ import annotations

import hmac
import os
import re
import secrets
import threading
import time
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple

__all__ = [
    "AT_PREFIX",
    "NOT_HERE",
    "OTHER_AGENT",
    "AddressRefused",
    "agent_of",
    "battle_of_a2a",
    "battle_of_the_run",
    "ensure_address_agent",
    "enter_battle_run",
    "leave_battle_run",
    "forget_turns",
    "is_anonymous_audience",
    "session_minutes",
    "turns_a_day",
    "use_turn_token",
    "verified_a2a",
    "verified_mark",
    "visitor_refusal",
]

#: Turns a visitor may take in a day, and how long a session of theirs lives.
TURNS_ENV = "AGENT_RUNTIMES_VISITOR_TURNS"
SESSION_MINUTES_ENV = "AGENT_RUNTIMES_VISITOR_SESSION_MINUTES"
DEFAULT_TURNS = 10
DEFAULT_SESSION_MINUTES = 15

#: The audience of a visitor's token (ai-inference's `anonymous`).
ANONYMOUS_AUDIENCE = "datalayer:ai-inference:anonymous"

#: What a token for an agent at its address names: ``at:<slug>``.
AT_PREFIX = "at:"

NOT_HERE = "A visitor's token is answered by the runtime its agent runs on only."
OTHER_AGENT = "This visitor's token is for another agent."
NO_TOKEN = (
    "A conversation without an account needs a visitor's token from ai-inference: "
    "reload the page to get one."
)
NOTHING_KEPT = (
    "Nothing is kept of a conversation without an account: it cannot be resumed "
    "once this runtime no longer holds it."
)

#: The slug of an address, as ai-agents allows it.
_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,99}$")


def _positive(name: str, default: int) -> int:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ValueError(f"{name}={raw!r} is not a whole number.") from None
    if value <= 0:
        raise ValueError(f"{name}={raw!r} is not a positive number.")
    return value


def turns_a_day() -> int:
    """How many turns a visitor may take in a day."""
    return _positive(TURNS_ENV, DEFAULT_TURNS)


def session_minutes() -> int:
    """How long a visitor's session lives from its start, in minutes."""
    return _positive(SESSION_MINUTES_ENV, DEFAULT_SESSION_MINUTES)


def is_anonymous_audience(claims: Mapping[str, Any]) -> bool:
    """Whether a token's claims are a visitor's, read unverified to choose who checks it."""
    audience = claims.get("aud")
    return audience == ANONYMOUS_AUDIENCE or (
        isinstance(audience, list) and ANONYMOUS_AUDIENCE in audience
    )


def agent_of(app_key: str) -> str:
    """The agent of this runtime an agent a token names runs as.

    An agent at its address, ``at:<slug>``, is ``at-<slug>`` here. A token
    names nothing else: one for anything but an address reaches no agent.
    """
    if not app_key.startswith(AT_PREFIX):
        raise ValueError(f"{app_key!r} is no agent's address.")
    slug = app_key[len(AT_PREFIX) :]
    if not _SLUG.match(slug):
        raise ValueError(f"{app_key!r} is no agent's address.")
    return f"at-{slug}"


# --- what a visitor's turn calls its models with ---------------------------------

#: The visitor's token, in the turn under way: what its model calls are made with.
_TURN_TOKEN: ContextVar[str] = ContextVar("agent_visitor_turn_token", default="")


def use_turn_token(token: str) -> None:
    """Mark the turn under way as a visitor's, by their token ('' for none): it only
    reads. Its models are called with its deployment's principal's token, never this one.
    """
    _TURN_TOKEN.set(token or "")


#: A visitor's run of an agent served to visitors over A2A, on its
#: owner's runtime (`agent_runtimes.agents.a2a`): only reading, as every
#: visitor's turn, while its models are the runtime's.
_READ_ONLY_RUN: ContextVar[str] = ContextVar("agent_visitor_a2a_run", default="")

#: Where the gate marks an A2A run as a visitor's: ``datalayer.visitor`` in the
#: message's metadata, beside the credential (`datalayer.credential`).
A2A_VISITOR_FIELD = "visitor"


def visitor_of_a2a(meta: Any) -> str:
    """The visitor an A2A message was marked for by the gate, or ``""``."""
    from agent_runtimes.context.delegation import DELEGATION_META_KEY

    ours = meta.get(DELEGATION_META_KEY) if isinstance(meta, Mapping) else None
    visitor = ours.get(A2A_VISITOR_FIELD) if isinstance(ours, Mapping) else None
    return visitor if isinstance(visitor, str) else ""


#: Where the gate marks the A2A run of a caller whose key it verified (a
#: person's key granted to the route, the deployment's own principal), under
#: the delegation's `_meta` key: this process's own mark (`_VERIFIED_MARK`),
#: which no caller knows, so a message that says it of itself is not believed.
A2A_VERIFIED_FIELD = "verified"

#: What the gate of this process marks a verified caller's run with: drawn at
#: start, never sent anywhere but in the message the gate hands its own worker.
_VERIFIED_MARK = secrets.token_urlsafe(24)


def verified_mark() -> str:
    """The mark this runtime's gate puts on the run of a caller it verified."""
    return _VERIFIED_MARK


def verified_a2a(meta: Any) -> bool:
    """Whether an A2A message is of a caller this runtime's gate verified
    and that is no visitor: marked by the gate with this process's own mark.
    A message that reached the worker any other way, or says so of itself,
    is nobody's who was verified.
    """
    from agent_runtimes.context.delegation import DELEGATION_META_KEY

    ours = meta.get(DELEGATION_META_KEY) if isinstance(meta, Mapping) else None
    if not isinstance(ours, Mapping) or ours.get(A2A_VISITOR_FIELD):
        return False
    mark = ours.get(A2A_VERIFIED_FIELD)
    # As bytes: a mark of other than ASCII letters is refused, not an error.
    return isinstance(mark, str) and hmac.compare_digest(
        mark.encode("utf-8", "surrogatepass"), _VERIFIED_MARK.encode("utf-8")
    )


#: Where the gate marks a visitor's A2A run with the catalogue Battle their
#: token names: ``datalayer.battle``, never what the message says.
A2A_BATTLE_FIELD = "battle"

#: The catalogue Battle the run under way is played for, as the visitor's
#: token names it at ai-inference: ``""`` for none (`battle_books`).
_BATTLE_RUN: ContextVar[str] = ContextVar("agent_battle_run", default="")


def battle_of_a2a(meta: Any) -> str:
    """The Battle an A2A message was marked for by the gate, or ``""``."""
    from agent_runtimes.context.delegation import DELEGATION_META_KEY

    ours = meta.get(DELEGATION_META_KEY) if isinstance(meta, Mapping) else None
    battle = ours.get(A2A_BATTLE_FIELD) if isinstance(ours, Mapping) else None
    return battle if isinstance(battle, str) else ""


def enter_battle_run(battle: str) -> Any:
    """Make the run under way a Battle's (``""`` for none); answer the token to reset it."""
    return _BATTLE_RUN.set(battle or "")


def leave_battle_run(token: Any) -> None:
    _BATTLE_RUN.reset(token)


def battle_of_the_run() -> str:
    """The catalogue Battle the run under way is played for, ``""`` for none."""
    return _BATTLE_RUN.get()


def enter_visitor_run(visitor: str) -> Any:
    """Make the run under way a visitor's (``""`` for none); answer the token to reset it."""
    return _READ_ONLY_RUN.set(visitor or "")


def leave_visitor_run(token: Any) -> None:
    _READ_ONLY_RUN.reset(token)


def in_visitor_turn() -> bool:
    """Whether the turn under way is a visitor's: at its agent's address, or over A2A."""
    return bool(_TURN_TOKEN.get()) or bool(_READ_ONLY_RUN.get())


# --- read only --------------------------------------------------------------------


def visitor_refusal(tool: str, classes: Sequence[str], behaviour: str) -> str:
    """Why a visitor's turn may not make a call, or ``""`` when it may.

    Only reading is done without an account, and only what its rules do
    without asking: nobody is there to be asked.
    """
    from agent_runtimes.agents.rules import DO_IT, is_read_only
    from agent_runtimes.agents.visitors_poppy import exempts

    if not in_visitor_turn():
        return ""
    if exempts(tool, classes, behaviour):
        # The one company this public deployment lets its visitors use, in its
        # owner's demo account (`visitors_poppy`): read, propose, confirm there.
        return ""
    if not is_read_only(classes):
        return (
            f"Without an account it only reads: `{tool}` would do more than read, "
            "so it asked nobody and did nothing."
        )
    if behaviour != DO_IT:
        return (
            f"Without an account nobody is asked: `{tool}` waits for a person, "
            "so it did nothing."
        )
    return ""


# --- limits ---------------------------------------------------------------------


class Turns:
    """The turns each visitor took today, in this process.

    ``limit`` says how many a visitor has in a day, read at each turn:
    :func:`turns_a_day` at an agent's address; an agent served over
    A2A to visitors has its own (`agent_runtimes.agents.a2a`).
    """

    def __init__(self, clock: Any = time.time, limit: Any = None) -> None:
        self._clock = clock
        self._limit = limit or turns_a_day
        self._lock = threading.Lock()
        self._day = int(clock() // 86400)
        self._taken: Dict[str, int] = {}

    def take(self, visitor: str) -> Tuple[bool, int]:
        """Take a turn for ``visitor`` if one is left today: (taken, the day's limit)."""
        limit = self._limit()
        with self._lock:
            today = int(self._clock() // 86400)
            if today != self._day:
                self._day, self._taken = today, {}
            taken = self._taken.get(visitor, 0)
            if taken >= limit:
                return False, limit
            self._taken[visitor] = taken + 1
            return True, limit

    def forget(self) -> None:
        with self._lock:
            self._taken.clear()


TURNS = Turns()


def forget_turns() -> None:
    """Forget every visitor's turns (a test)."""
    TURNS.forget()


def admit_turn(
    visitor: str,
    started_at: str,
    *,
    now: Optional[float] = None,
    take: bool = True,
    unlimited: bool = False,
) -> str:
    """Why a visitor's next turn is refused, or ``""`` — and the turn is then taken.

    ``take``: false for a run that only carries what the page's tools
    answered (`page_tools`): the session's minutes are checked, no turn is
    taken. ``unlimited``: the visitor's token says ai-inference exempts their
    address (`Caller.turns_unlimited`): the minutes are checked, no turn is
    counted.
    """
    minutes = session_minutes()
    started = datetime.fromisoformat(started_at)
    if started.tzinfo is None:
        started = started.replace(tzinfo=timezone.utc)
    at = now if now is not None else time.time()
    if at - started.timestamp() > minutes * 60:
        return (
            f"This conversation without an account has had its {minutes} minutes: "
            "start a new one, or sign in to keep going."
        )
    if not take or unlimited:
        return ""
    taken, limit = TURNS.take(visitor)
    if not taken:
        return (
            f"You have taken today's {limit} turns without an account: "
            "sign in to keep going, or come back tomorrow."
        )
    return ""


def loopback_url() -> str:
    """The runtime itself, as the pod reaches it."""
    return f"http://127.0.0.1:{os.environ.get('AGENT_RUNTIMES_PORT') or '8765'}"


def _create_body(
    name: str, spec: Dict[str, Any], instance: Dict[str, Any]
) -> Dict[str, Any]:
    """What the agent an agent extends is made with here, as the page makes it elsewhere."""
    from agent_runtimes.agents.loading import agent_id_of, load_agent

    return {
        "name": name,
        "transport": "ag-ui",
        "agent_spec_id": agent_id_of(load_agent(spec)),
        "agentspec": spec,
        "agentspec_instance": instance,
        "enable_codemode": False,
    }


class AddressRefused(Exception):
    """An agent at an address a visitor may not talk to: its status and why."""

    def __init__(self, status: int, reason: str):
        self.status = status
        self.reason = reason
        super().__init__(reason)


#: Who resolves an address as nobody: ai-agents, or a test. (slug) -> (status, body).
_resolver: Dict[str, Any] = {}

#: Who makes and deletes this runtime's agents: its own API, or a test.
_maker: Dict[str, Any] = {}

#: One making at a time per address.
_making: Dict[str, Any] = {}


async def _resolve_at(slug: str) -> Tuple[int, Dict[str, Any]]:
    """The agent at an address, as ai-agents answers somebody not signed in."""
    import httpx
    from datalayer_core.utils.urls import DatalayerURLs

    url = getattr(DatalayerURLs.from_environment(), "ai_agents_url", "") or ""
    if not url:
        return 503, {"detail": "No ai-agents is configured to find the agent."}
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(
                f"{url.rstrip('/')}/api/ai-agents/v1/agents/deployments/at/{slug}"
            )
    except httpx.HTTPError as error:
        return 503, {"detail": f"ai-agents could not be asked for the agent: {error}."}
    try:
        body = response.json()
    except ValueError:
        body = {"detail": response.text[:200]}
    return response.status_code, body if isinstance(body, dict) else {}


async def _make_agent(name: str, body: Optional[Dict[str, Any]]) -> Tuple[int, str]:
    """Make (``body``) or delete (``None``) one of this runtime's agents, through its own API."""
    import httpx

    from agent_runtimes.agents.callers import runtime_auth_headers
    from agent_runtimes.agents.principal import pod_secret_headers

    # Signed as the runtime itself: the loopback is no proof of anybody. On a
    # runtime that serves a deployment, making an agent is not one of the
    # agent's own routes: the pod alone is answered there, told by its secret
    # (`own_routes.OwnRoutesOnly`), which this process holds as its companion does.
    async with httpx.AsyncClient(
        base_url=loopback_url(),
        timeout=120.0,
        headers={**runtime_auth_headers(), **pod_secret_headers()},
    ) as client:
        if body is None:
            response = await client.delete(f"/api/v1/runtime-agents/{name}")
        else:
            response = await client.post("/api/v1/runtime-agents", json=body)
    return response.status_code, response.text[:300]


def use_address_resolver(resolver: Any = None, maker: Any = None) -> None:
    """Who resolves addresses and makes agents: ai-agents and this API, or a test's."""
    _resolver["resolve"] = resolver or _resolve_at
    _maker["make"] = maker or _make_agent


use_address_resolver()


#: Said by a runtime of an address it does not serve.
NOT_SERVED_HERE = "This runtime does not run the agent at that address."

#: How long an address ai-agents let a visitor talk to is believed before it is
#: asked again: its owner closing it, pausing it or its limit reached is heard
#: within that long by a visitor already talking (a new session asks at once).
ADDRESS_SECONDS = 30.0

#: When each address was last let in by ai-agents, with the agent held for it.
_let_in: Dict[str, float] = {}


def forget_addresses() -> None:
    """Forget which addresses were let in (a test, or an agent deleted)."""
    _let_in.clear()


async def ensure_address_agent(app_key: str, *, fresh: bool = False) -> str:
    """The agent a visitor of an address talks to on this runtime, ``at-<slug>``:
    held from the first verified visitor call for the address, and made again
    when its owner moved the deployment to another version. Only on the runtime
    that serves the deployment at that address (`principal.deployments_served`),
    for a version written as a spec or with code of its own alike: its code is
    read from the deployment as nobody, as the agent is made.

    Asked of ai-agents as nobody, at most every :data:`ADDRESS_SECONDS` once let
    in (``fresh``: now, as a session opens): refused, in its sentence, when the
    address lets nobody in, is not running, or a visitor nobody knows may not
    talk to it; and for every address this runtime does not serve.
    """
    import asyncio

    from agent_runtimes.agents.principal import deployments_served
    from agent_runtimes.routes import agents as agent_routes

    name = agent_of(app_key)
    slug = app_key[len(AT_PREFIX) :]
    lock = _making.setdefault(slug, asyncio.Lock())
    async with lock:
        let_in = _let_in.get(slug)
        if (
            not fresh
            and let_in is not None
            and time.monotonic() - let_in < ADDRESS_SECONDS
            and agent_routes._agentspecs.get(name)
        ):
            return name
        _let_in.pop(slug, None)
        status, said = await _resolver["resolve"](slug)
        if status != 200:
            raise AddressRefused(
                status if status in (401, 403, 404, 409) else 503,
                str(said.get("detail") or f"ai-agents did not find it ({status})."),
            )
        session = said.get("session") or {}
        if not said.get("visitor") or not session.get("opens"):
            raise AddressRefused(
                401, str(session.get("reason") or "Sign in to talk to it.")
            )
        deployment = said.get("deployment") or {}
        spec = said.get("spec")
        if not isinstance(spec, dict):
            raise AddressRefused(
                409, "Its owner has to deploy it again before anybody can talk to it."
            )
        deployment_uid = str(deployment.get("uid") or "")
        if not deployment_uid or deployment_uid not in deployments_served():
            # Another agent's address: never made here, whoever asks.
            raise AddressRefused(403, NOT_SERVED_HERE)
        # The Operator's Agent the deployment runs, as ai-agents names it
        # (``agent_uid``): the instance's ``agentspec_uid``. Without it the
        # visitors' agent would serve no agent, and its runs would reach
        # nothing of the gateway's — a public demo's company among them.
        agent_uid = str(deployment.get("agent_uid") or "").strip()
        if not agent_uid:
            raise AddressRefused(
                409,
                "ai-agents did not say which agent the deployment runs (agent_uid): "
                "its owner has to deploy it again before anybody can talk to it.",
            )
        instance = {
            "agentspec_uid": agent_uid,
            "deployment_uid": deployment_uid,
            "version": int(deployment.get("version") or 0),
            "visitor_app": app_key,
            # Whose deployment it is, as ai-agents said it.
            "owner_uid": str(deployment.get("account_uid") or ""),
        }
        held = (agent_routes._agentspecs.get(name) or {}).get(
            "agentspec_instance"
        ) or {}
        if not (
            held and all(held.get(key) == value for key, value in instance.items())
        ):
            if held:
                await _maker["make"](name, None)
            made, why = await _maker["make"](name, _create_body(name, spec, instance))
            if made >= 300:
                raise AddressRefused(
                    503, f"Its agent could not be made here ({made}): {why}"
                )
        _let_in[slug] = time.monotonic()
        return name
