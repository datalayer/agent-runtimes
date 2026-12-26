# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Who may hold a session of a deployment.

A hosted deployment says who may open it — only its owner, the people they
invite, their organization, anyone with the link, everyone — and ai-agents
decides it. A runtime asks before it opens or serves a session of a
deployment, with the caller's own token
(`GET /agents/deployments/{uid}/opens`), and refuses in ai-agents' sentence
whoever it does not let in: the principal's token the runtime already holds
for the deployment is no reason to let anybody else talk to it.

An answer is remembered for a minute, per deployment and caller, so a
conversation costs one call and a level narrowed reaches a session within a
minute. A visitor without an account (on the runtime the agent runs on) is
asked about with no token: ai-agents lets them talk to an agent anyone
with the link or everyone may open when it needs nothing a visitor nobody
knows may not be given, and says why not otherwise. An embed token is asked
about with itself: ai-agents lets it into a live embedded deployment of the
one agent it names, of the owner who was issued it, and
only for a page of a site its owner allows it on: the runtime says
the page's origin, as the visitor's browser sent it (`PAGE_ORIGIN`). A
caller with no token who is not a visitor holds no session. The machine
itself is not asked about.

A person who reads or posts in a session they did not open — its agent's
owner, somebody it is shared with — is asked about with the session's
address (``opens?session=<address>``): ai-agents lets somebody a session is
shared with in for that session, when the deployment's own sharing does not.
"""

from __future__ import annotations

import time
from contextvars import ContextVar
from typing import Any, Awaitable, Callable, Dict, Optional, Tuple

__all__ = [
    "PAGE_ORIGIN",
    "REMEMBERED_SECONDS",
    "SIGNED_OUT",
    "NotLetIn",
    "ensure_may_open",
    "ensure_may_see_computer",
    "forget_openings",
    "use_computer_asker",
    "use_opener",
    "use_session_opener",
]

#: The origin of the page an embed's visitor is on, for this request: what
#: the visitor's browser sent, said to ai-agents.
PAGE_ORIGIN: ContextVar[str] = ContextVar("agent_embed_page_origin", default="")

#: The header ai-agents reads it in.
PAGE_ORIGIN_HEADER = "X-Datalayer-Embed-Origin"


def page_origin_headers() -> Dict[str, str]:
    """The page's origin as a header, when an embed's visitor is calling."""
    origin = PAGE_ORIGIN.get()
    return {PAGE_ORIGIN_HEADER: origin} if origin else {}


#: How long an answer is trusted.
REMEMBERED_SECONDS = 60.0

#: Said to a caller who sent no token.
SIGNED_OUT = (
    "Who is calling is not said: sign in, or open it as a visitor from its page."
)


class NotLetIn(Exception):
    """A caller the deployment does not let in: the status to answer, and why."""

    def __init__(self, status: int, reason: str):
        """Keep the status to answer and the sentence that says why."""
        self.status = status
        self.reason = reason
        super().__init__(reason)


#: (deployment uid, caller uid, hold or read) -> (refusal or None, until).
_ANSWERS: Dict[Tuple[str, str, str], Tuple[Optional[NotLetIn], float]] = {}


def forget_openings() -> None:
    """Forget every answer (a test)."""
    _ANSWERS.clear()
    _COMPUTER_ANSWERS.clear()


async def _ask_ai_agents(
    deployment_uid: str, bearer: str, route: str = "opens"
) -> Tuple[int, str]:
    """What ai-agents answers the caller: its status, and its sentence when it refuses."""
    import httpx
    from datalayer_core.utils.urls import DatalayerURLs

    url = getattr(DatalayerURLs.from_environment(), "ai_agents_url", "") or ""
    if not url:
        return 503, "Who may open it cannot be asked: no ai-agents is configured."
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(
                f"{url.rstrip('/')}/api/ai-agents/v1/agents/deployments/{deployment_uid}/{route}",
                # A visitor is asked about as nobody: ai-agents does not take their token.
                headers={
                    **({"Authorization": f"Bearer {bearer}"} if bearer else {}),
                    **page_origin_headers(),
                },
            )
    except httpx.HTTPError as error:
        return 503, f"ai-agents could not be asked who may open it: {error}."
    detail = ""
    if response.status_code >= 300:
        try:
            detail = str((response.json() or {}).get("detail") or "")
        except ValueError:
            detail = response.text[:200]
    return response.status_code, detail


#: What a reader of a session of theirs is asked about: whether they may
#: hold it, never whether it has spent its limit — a read spends nothing.
READING_ROUTE = "opens?reading=true"


async def _ask_reading(deployment_uid: str, bearer: str) -> Tuple[int, str]:
    return await _ask_ai_agents(deployment_uid, bearer, READING_ROUTE)


async def _ask_of_session(
    deployment_uid: str, bearer: str, session: str, reading: bool
) -> Tuple[int, str]:
    """What ai-agents answers a caller who reads or posts in a session they
    did not open, named by its address.
    """
    from urllib.parse import quote

    route = f"opens?session={quote(session, safe='')}"
    return await _ask_ai_agents(
        deployment_uid, bearer, f"{route}&reading=true" if reading else route
    )


#: Who answers for a session its caller did not open; replaced by a test.
_session_opener: Dict[
    str, Callable[[str, str, str, bool], Awaitable[Tuple[int, str]]]
] = {"ask": _ask_of_session}


def use_session_opener(
    opener: Optional[Callable[[str, str, str, bool], Awaitable[Tuple[int, str]]]],
) -> None:
    """Who answers whether a caller reads or posts in a session they did not
    open: ai-agents, or a test; ``None`` for ai-agents.

    Parameters
    ----------
    opener : callable or None
        ``async (deployment_uid, bearer, session, reading) -> (status, detail)``.
    """
    _session_opener["ask"] = opener or _ask_of_session
    forget_openings()


#: Who answers, for a session held (``ask``) and read (``read``); replaced by a test.
_opener: Dict[str, Callable[[str, str], Awaitable[Tuple[int, str]]]] = {
    "ask": _ask_ai_agents,
    "read": _ask_reading,
}


def use_opener(
    opener: Optional[Callable[[str, str], Awaitable[Tuple[int, str]]]],
    reader: Optional[Callable[[str, str], Awaitable[Tuple[int, str]]]] = None,
) -> None:
    """Who answers who may open a deployment: ai-agents, or a test; ``None``
    for ai-agents. ``reader`` answers a read (the opener's answer unsaid).
    """
    _opener["ask"] = opener or _ask_ai_agents
    _opener["read"] = reader or opener or _ask_reading
    forget_openings()


async def ensure_may_open(
    deployment_uid: str,
    caller: Any,
    bearer: str,
    *,
    reading: bool = False,
    session: str = "",
) -> None:
    """
    Let the caller hold a session of the deployment, or refuse them.

    ``reading`` asks for a read of a session of theirs (its messages, its
    export): a deployment that has spent its limit for today still lets it.

    Parameters
    ----------
    deployment_uid : str
        The deployment the session is of.
    caller : Caller
        Who called (`agent_runtimes.agents.callers`).
    bearer : str
        The caller's token.
    session : str
        The address of the session a person reads or posts in without
        having opened it; ``""`` for a session of their own.

    Raises
    ------
    NotLetIn
        When the deployment does not let them in, in ai-agents' sentence.
    """
    kind = getattr(caller, "kind", "")
    if kind != "person":
        session = ""
    if kind == "local":
        return
    if kind == "visitor":
        # Every visitor nobody knows is let in, or not, alike.
        bearer = ""
    elif not bearer:
        raise NotLetIn(401, SIGNED_OUT)
    key = (
        deployment_uid,
        ""
        if kind == "visitor"
        # An embed's visit on the page it is on, apart from its owner's own
        # answer.
        else f"embed:{getattr(caller, 'visit', '')}@{PAGE_ORIGIN.get()}"
        if kind == "embed"
        else str(getattr(caller, "uid", "") or bearer),
        ("read" if reading else "hold") + (f":{session.upper()}" if session else ""),
    )
    remembered = _ANSWERS.get(key)
    if remembered and remembered[1] > time.monotonic():
        if remembered[0] is not None:
            raise remembered[0]
        return
    if session:
        status, detail = await _session_opener["ask"](
            deployment_uid, bearer, session, reading
        )
    else:
        status, detail = await _opener["read" if reading else "ask"](
            deployment_uid, bearer
        )
    if status == 200:
        _ANSWERS[key] = (None, time.monotonic() + REMEMBERED_SECONDS)
        return
    refusal = NotLetIn(
        status if status in (401, 403, 404) else 503,
        detail or f"ai-agents did not say who may open it ({status}).",
    )
    if refusal.status != 503:
        _ANSWERS[key] = (refusal, time.monotonic() + REMEMBERED_SECONDS)
    raise refusal


# ---------------------------------------------------------------------------
# Who sees a deployment's computer
# ---------------------------------------------------------------------------

#: (deployment uid, caller uid) -> (refusal or None, until).
_COMPUTER_ANSWERS: Dict[Tuple[str, str], Tuple[Optional[NotLetIn], float]] = {}


async def _ask_computer(deployment_uid: str, bearer: str) -> Tuple[int, str]:
    return await _ask_ai_agents(deployment_uid, bearer, "computer")


#: Who answers who sees a deployment's computer; replaced by a test.
_computer_asker: Dict[str, Callable[[str, str], Awaitable[Tuple[int, str]]]] = {
    "ask": _ask_computer
}


def use_computer_asker(
    asker: Optional[Callable[[str, str], Awaitable[Tuple[int, str]]]],
) -> None:
    """Who answers who sees a deployment's computer: ai-agents, or a test; ``None`` for ai-agents."""
    _computer_asker["ask"] = asker or _ask_computer
    _COMPUTER_ANSWERS.clear()


async def ensure_may_see_computer(
    deployment_uid: str, caller: Any, bearer: str
) -> None:
    """
    Show a deployment's computer to the caller, or refuse them.

    Its owner and the editors of its agent see it — ai-agents decides,
    asked with the caller's own token (`GET /agents/deployments/{uid}/computer`)
    — and nobody it acts for: an embed's visitor, a visitor nobody knows, a
    person it lets talk to it. The machine itself is not asked about. An
    answer is remembered for a minute, as an opening's is.

    Raises
    ------
    NotLetIn
        When the caller is not its owner or an editor, in ai-agents' sentence.
    """
    kind = getattr(caller, "kind", "")
    if kind == "local":
        return
    if kind != "person":
        raise NotLetIn(403, COMPUTER_NOT_SHOWN)
    if not bearer:
        raise NotLetIn(401, SIGNED_OUT)
    key = (deployment_uid, str(getattr(caller, "uid", "") or bearer))
    remembered = _COMPUTER_ANSWERS.get(key)
    if remembered and remembered[1] > time.monotonic():
        if remembered[0] is not None:
            raise remembered[0]
        return
    status, detail = await _computer_asker["ask"](deployment_uid, bearer)
    if status == 200:
        _COMPUTER_ANSWERS[key] = (None, time.monotonic() + REMEMBERED_SECONDS)
        return
    refusal = NotLetIn(
        status if status in (401, 403, 404) else 503,
        detail or f"ai-agents did not say who sees its computer ({status}).",
    )
    if refusal.status != 503:
        _COMPUTER_ANSWERS[key] = (refusal, time.monotonic() + REMEMBERED_SECONDS)
    raise refusal


#: Said to whoever a deployment's computer is not shown to, as ai-agents says it.
COMPUTER_NOT_SHOWN = (
    "Its computer is shown to its owner and the editors of its agent, "
    "not to the people it acts for."
)
