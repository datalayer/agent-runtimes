# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The agents a person's message names: ``@researcher`` in its text.

Pure: what the message says is read against the agents the poster may
mention (`contract.Mentionable`, one bounded read by `mentionable_for`),
nothing is fetched here.

A name is an ``@`` at the start of the text or after a space or an opening
mark, then letters, digits, ``_``, ``.`` or ``-``; an e-mail address names
nobody. A name matches an agent's ``mention`` exactly, case ignored.
"""

from __future__ import annotations

import re
from typing import List, Sequence

from .contract import MAX_MENTIONS, Mentionable

__all__ = ["mention_key", "mentions_of", "named_in"]

#: An ``@name`` not glued to a word before it (an e-mail address is not one).
_NAMED = re.compile(r"(?<![\w@.])@([A-Za-z0-9][A-Za-z0-9_.\-]{0,79})")


def mention_key(mention: str) -> str:
    """
    The form a mention is compared in.

    Parameters
    ----------
    mention : str
        ``@researcher`` or ``researcher``.

    Returns
    -------
    str
        The name, its ``@`` and trailing punctuation taken away, lowercased.
    """
    return mention.strip().lstrip("@").rstrip(".-_").lower()


def named_in(text: str) -> List[str]:
    """
    Every name a text says with an ``@``, in order, each once.

    Parameters
    ----------
    text : str
        The message.

    Returns
    -------
    list of str
        The names, compared form (`mention_key`).
    """
    named: List[str] = []
    for found in _NAMED.finditer(text or ""):
        key = mention_key(found.group(1))
        if key and key not in named:
            named.append(key)
    return named


def mentions_of(
    text: str, known: Sequence[Mentionable], *, own: str = ""
) -> List[Mentionable]:
    """
    The agents a message names, among those the poster may mention.

    Parameters
    ----------
    text : str
        The message.
    known : sequence of Mentionable
        The agents the poster may mention in the session.
    own : str
        The ULID of the session's own agent: never one of them.

    Returns
    -------
    list of Mentionable
        In the order the text names them, each once, at most `MAX_MENTIONS`.
    """
    own = own.strip().upper()
    by_key = {
        mention_key(agent["mention"]): agent
        for agent in known
        if agent["agent_uid"].upper() != own
    }
    found: List[Mentionable] = []
    for key in named_in(text):
        agent = by_key.get(key)
        if agent is not None and agent not in found:
            found.append(agent)
            if len(found) == MAX_MENTIONS:
                break
    return found
