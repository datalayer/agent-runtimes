# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""How a session is named: ``<AGENT_ULID>:<SESSION_ULID>``.

Every agent agent-runtimes builds has a ULID (`agent_uid`), and every
session of it one of its own (`session_uid`, its AG-UI thread id). The two,
joined by a colon, are the session's **address**: what the CLI, the REPL,
the runtime's routes and the Operator name a session by. ULIDs are minted
uppercase and compared case-insensitively.

A session is **local** (kept in files on the machine that runs its agent)
or **cloud** (kept in the runtime process on Datalayer, exported whole when
the runtime pauses): its `locality`.
"""

from __future__ import annotations

from dataclasses import dataclass

from agent_runtimes.utils.ulid import is_ulid, new_ulid

#: A session kept on this machine, in files.
LOCAL = "local"
#: A session kept in a runtime process on Datalayer.
CLOUD = "cloud"
#: The two localities.
LOCALITIES = (LOCAL, CLOUD)


class NotAnAddress(ValueError):
    """What was given is not a session address, said in a sentence."""


def ulid_of(value: str, what: str) -> str:
    """``value`` as a ULID, uppercased, or `NotAnAddress` naming ``what`` it was meant to be."""
    candidate = str(value or "").strip().upper()
    if not is_ulid(candidate):
        raise NotAnAddress(
            f"{what} is a ULID, 26 characters of Crockford's base32, not {value!r}."
        )
    return candidate


@dataclass(frozen=True)
class Address:
    """A session's address: its agent's ULID and its own."""

    agent_uid: str
    session_uid: str

    def __str__(self) -> str:
        return f"{self.agent_uid}:{self.session_uid}"


def address_of(agent_uid: str, session_uid: str) -> str:
    """The address of a session, as a string."""
    return str(
        Address(
            ulid_of(agent_uid, "An agent's uid"),
            ulid_of(session_uid, "A session's uid"),
        )
    )


def parse_address(text: str) -> Address:
    """An address from its text.

    Raises
    ------
    NotAnAddress
        When ``text`` is not ``<AGENT_ULID>:<SESSION_ULID>``.
    """
    given = str(text or "").strip()
    agent_uid, colon, session_uid = given.partition(":")
    if not colon or not agent_uid or not session_uid:
        raise NotAnAddress(
            f"A session address is <AGENT_ULID>:<SESSION_ULID>, not {given!r}."
        )
    return Address(
        ulid_of(agent_uid, "The agent's uid of an address"),
        ulid_of(session_uid, "The session's uid of an address"),
    )


def is_address(text: str) -> bool:
    """Whether ``text`` is a session address."""
    try:
        parse_address(text)
    except NotAnAddress:
        return False
    return True


def new_session_uid() -> str:
    """A new session's uid: a ULID."""
    return new_ulid()


__all__ = [
    "Address",
    "CLOUD",
    "LOCAL",
    "LOCALITIES",
    "NotAnAddress",
    "address_of",
    "is_address",
    "new_session_uid",
    "parse_address",
    "ulid_of",
]
