# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A session moved between this machine and Datalayer, and back.

A transfer is a **move**: the session's conversation is exported from the
place it is in (`Place.export`: the local agent's files, or a runtime's
routes), imported into the other under the same session ULID
(`Place.import_`), and deleted where it was. Its address changes with its
agent — ``<local agent>:<session>`` here, ``<cloud agent>:<session>`` there —
and its session ULID does not; its locality is kept as the export says it
(a cloud session transferred to a local agent is listed ``cloud``).

Refused, in a sentence: a session that is open (pause it first) or that
the other place keeps already under its uid; a deployment's session, which
belongs to its deployment; a seat of a team run.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Dict, Mapping, Optional

from agent_runtimes.agent.paused import ON_DATALAYER, ON_THIS_MACHINE
from agent_runtimes.sessions.capability import SessionsRefused
from agent_runtimes.sessions.places import Place

#: What the two places are called in a sentence.
SAID = {ON_THIS_MACHINE: "this machine", ON_DATALAYER: "Datalayer"}


class TransferRefused(Exception):
    """Why a session is not transferred, in a sentence."""


@dataclass(frozen=True)
class Transferred:
    """What a transfer did."""

    uid: str
    to: str
    """`ON_DATALAYER` or `ON_THIS_MACHINE`."""
    from_address: str
    to_address: str
    agent: str
    turns: int
    messages: int

    @property
    def said(self) -> str:
        return (
            f"Transferred {self.from_address} to {SAID[self.to]} as {self.to_address}: "
            f"{self.turns} turn{'s' if self.turns != 1 else ''}, "
            f"{self.messages} message{'s' if self.messages != 1 else ''}. "
            f"It lives on {SAID[self.to]} now, under the same session uid, and is gone from "
            f"{SAID[ON_THIS_MACHINE if self.to == ON_DATALAYER else ON_DATALAYER]}."
        )


def check(exported: Mapping[str, Any], *, to: str) -> Dict[str, Any]:
    """The session's details, when it can be transferred to ``to``.

    Raises
    ------
    TransferRefused
        Why not, in a sentence.
    """
    details = dict(exported.get("details") or {})
    uid = str(exported.get("session_uid") or "")
    if str(details.get("state") or "open") == "open":
        raise TransferRefused(
            f"Session {exported.get('address') or uid} is open: pause it first — `/pause` in its "
            "prompt — so that nothing runs while it moves."
        )
    instance = details.get("instance") or {}
    if instance.get("deployment_uid"):
        raise TransferRefused(
            f"Session {uid} is a session of a deployment: it belongs to its deployment, and goes on at its address."
        )
    if (details.get("runs_on") or {}).get("kind") == "team_run":
        raise TransferRefused(
            f"Session {uid} is a seat of a team run: it goes on with its run."
        )
    return details


def what_is_sent(exported: Mapping[str, Any], to: str) -> str:
    """What a transfer carries, said before it leaves: the confirmation's sentence."""
    details = dict(exported.get("details") or {})
    turns = int(details.get("turns") or 0)
    messages = len(exported.get("messages") or [])
    files = len(details.get("files") or [])
    return (
        f"Transfer session {exported.get('address')} to {SAID[to]}? What is sent: its conversation "
        f"({turns} turn{'s' if turns != 1 else ''}, {messages} message{'s' if messages != 1 else ''}), "
        "its title, settings and rules"
        + (
            "; the files it was given are named, their contents are not sent"
            if files
            else ""
        )
        + ". It keeps its session uid, and is gone from here."
    )


async def transfer(
    address_or_uid: str,
    *,
    source: Place,
    destination: Place,
    confirm: Optional[Callable[[str], Any]] = None,
) -> Transferred:
    """Move a session from ``source`` to ``destination``, under the same
    session uid: exported, checked, imported, then deleted where it was.

    ``confirm`` is asked once, with what is sent, before anything is
    written; answering no refuses.

    Raises
    ------
    TransferRefused
        Why it was not moved, in a sentence; nothing was written.
    """
    import inspect

    from agent_runtimes.sessions.places import session_uid_of

    try:
        uid = session_uid_of(address_or_uid, source)
        exported = await source.export(uid)
    except SessionsRefused as refused:
        raise TransferRefused(str(refused)) from None
    details = check(exported, to=destination.where)
    if confirm is not None:
        answer = confirm(what_is_sent(exported, destination.where))
        if inspect.isawaitable(answer):
            answer = await answer
        if not answer:
            raise TransferRefused("Not transferred: nothing was sent.")
    try:
        imported = await destination.import_(uid, exported)
    except SessionsRefused as refused:
        raise TransferRefused(
            f"Session {uid} was not transferred to {SAID[destination.where]}: {refused}"
        ) from None
    try:
        await source.delete(uid)
    except SessionsRefused as refused:
        raise TransferRefused(
            f"Session {uid} is on {SAID[destination.where]} now, but it could not be deleted "
            f"from {SAID[source.where]}: {refused}. Delete it there by hand: `agent sessions delete {exported.get('address')}`."
        ) from None
    return Transferred(
        uid=uid,
        to=destination.where,
        from_address=str(exported.get("address") or uid),
        to_address=str(imported.get("address") or destination.address_of(uid)),
        agent=str(details.get("agent") or details.get("agent_spec_id") or ""),
        turns=int(details.get("turns") or 0),
        messages=len(exported.get("messages") or []),
    )


__all__ = [
    "SAID",
    "TransferRefused",
    "Transferred",
    "check",
    "transfer",
    "what_is_sent",
]
