# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""What the session commands of the REPL share: the session API of the
runtime the REPL talks to, reached as `AgentSession` reaches it, and the
sentence said when this conversation is no session yet.

The prompt's turns go to its agent's AG-UI endpoint whose threads are
sessions, so a conversation is a session from its first message — an
agent's, or the session of an agent run as such, addressed
``<agent_uid>:<session_uid>`` — and ``/sessions <n|address>`` or
``/resume <address>`` opens another here, its conversation loaded:
``/pause``, ``/swap`` and the ``/sessions`` family act on it.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Any, Dict, List, Optional

import httpx

if TYPE_CHECKING:
    from ..tux import CliTux

NOT_A_SESSION = (
    "This conversation is not a session yet: it is one from its first message, and "
    "`/sessions <n or address>` opens another (`/sessions` lists yours); then `/pause`, "
    "`/swap` and the `/sessions` family act on it."
)


def session_of(tux: "CliTux") -> Any:
    """The REPL's `AgentSession`, whichever attribute the front-end keeps it under."""
    return getattr(tux, "agent_session", None) or getattr(tux, "session", None)


def sessions_base(tux: "CliTux") -> str:
    """Where this prompt's agent keeps its sessions on its runtime:
    ``…/api/v1/agents/<agent_uid>/sessions``.

    Raises
    ------
    RuntimeError
        When the runtime serves no such agent.
    """
    from agent_runtimes.agent.session import AgentRefused, AgentSession

    session = session_of(tux)
    if session is None:
        session = AgentSession(
            server_url=str(tux.server_url),
            agent_id=str(getattr(tux, "agent_id", "") or ""),
            token=(signing_headers(tux).get("Authorization") or "")[len("Bearer ") :]
            or None,
        )
    if not session.token:
        session.token = (signing_headers(tux).get("Authorization") or "")[
            len("Bearer ") :
        ] or None
    if not session.agent_id:
        session.agent_id = str(getattr(tux, "agent_id", "") or "")
    try:
        return str(session.sessions_base)
    except AgentRefused as refused:
        raise RuntimeError(str(refused)) from None


def current_address(tux: "CliTux") -> str:
    """The address of the session this conversation is, or ``""``."""
    session = session_of(tux)
    if session is None or not session.session_uid:
        return ""
    try:
        return f"{session.agent_uid_known()}:{session.session_uid}"
    except Exception:  # noqa: BLE001 - the runtime did not say: the uid alone
        return ""


def ask(tux: "CliTux", method: str, path: str, **kwargs: Any) -> httpx.Response:
    """A call to the runtime's session API of this prompt's agent, signed
    with the session's token when it has one.

    Raises
    ------
    RuntimeError
        The runtime's refusal, in its sentence.
    """
    headers = signing_headers(tux)
    response = httpx.request(
        method, f"{sessions_base(tux)}{path}", headers=headers, timeout=120.0, **kwargs
    )
    if response.status_code >= 300:
        try:
            detail = response.json().get("detail")
        except ValueError:
            detail = response.text
        raise RuntimeError(
            str(detail or f"The runtime answered {response.status_code}.")
        )
    return response


def signing_headers(tux: "CliTux") -> Dict[str, str]:
    """What the prompt signs its calls to its runtime with: the session's
    token; else the key `datalayer sign in` left, as `agent sessions` signs
    its calls — a runtime on this machine writes and reads the platform's
    record with it, in the person's name. Nothing without either.
    """
    session = session_of(tux)
    token: Optional[str] = getattr(session, "token", None) or (
        os.environ.get("DATALAYER_API_KEY") or None
    )
    return {"Authorization": f"Bearer {token}"} if token else {}


def current_uid(tux: "CliTux") -> Optional[str]:
    """The session this conversation is, or ``None``."""
    session = session_of(tux)
    return getattr(session, "session_uid", None) if session is not None else None


async def load_conversation(
    tux: "CliTux", uid: str, messages: List[Dict[str, Any]]
) -> int:
    """Make the prompt's conversation the session's: its thread the
    session's uid, its messages what was asked and answered so far, so the
    next message is the session's next turn. How many messages were loaded.

    A prompt that does not send its turns to an agent's sessions — one
    connected to an address of another kind — loads nothing.
    """
    from agent_runtimes.agent.session import is_session_agui_url

    agent_url = str(getattr(tux, "agent_url", "") or "")
    if not is_session_agui_url(agent_url):
        return 0
    from agent_runtimes.transports.clients import AGUIClient

    client = getattr(tux, "_agui_client", None)
    if client is None:
        client = AGUIClient(agent_url, headers=signing_headers(tux))
        await client.connect()
        tux._agui_client = client
    conversation = client.conversation
    conversation.clear()
    conversation.thread_id = uid
    loaded = 0
    for message in messages:
        role, content = message.get("role"), message.get("content")
        if not isinstance(content, str) or not content:
            continue
        if role == "user":
            conversation.add_user_message(content)
        elif role == "assistant":
            conversation.add_assistant_message(
                content, str(message.get("id") or "") or None
            )
        else:
            continue
        loaded += 1
    return loaded
