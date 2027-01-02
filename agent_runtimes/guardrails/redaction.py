# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A text without the credentials it holds, for what is shown, said or kept.

Apart from :mod:`.credentials`, which gives an agent its capability, so that a
command that says an error does not load what runs an agent.
"""

from __future__ import annotations

import re
from typing import Any, List, Mapping

from agent_shield.guardrails import credentials as shield

__all__ = ["credentials_in", "cut", "redact", "redacted"]

#: What looks like a credential and the Shield's shapes pass over: one written
#: right after a hyphen (``backup-AKIA…``), and a Google key a hyphen follows.
_BY_KIND = (
    ("an AWS access key", r"(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    ("a GitHub token", r"gh[pousr]_[A-Za-z0-9]{36,}\b"),
    ("a Slack token", r"xox[abposr]-[A-Za-z0-9-]{10,}\b"),
    ("an API key", r"sk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}\b"),
    ("a Google API key", r"AIza[0-9A-Za-z_-]{35}\b"),
    (
        "a signed token",
        r"eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b",
    ),
)
_PASSED_OVER = re.compile(r"\b(?:" + "|".join(f"({p})" for _, p in _BY_KIND) + ")")
#: One of these is in a text that holds one: the pattern is put to no other.
_NEEDS = ("AIza", "-AKIA", "-ASIA", "-gh", "-xox", "-sk-", "-eyJ")


def _passed_over(text: str) -> bool:
    return any(need in text for need in _NEEDS)


def redact(text: str) -> str:
    """A text with every credential in it redacted, as a model or a person reads it.

    The secrets this runtime holds, by their value, then what has a
    credential's own shape; a key block to its end.
    """
    text = shield.redact(text, precise=True)
    if text and _passed_over(text):
        text = _PASSED_OVER.sub(shield.REDACTED, text)
    return text


#: How much of a text is read beyond where it is cut: more than a credential
#: is long, but one this runtime holds, whose own length is taken then.
_BEYOND = 8192


def cut(text: str, limit: int, more: str = "") -> str:
    """The start of a text, every credential in it redacted.

    Redacted, then cut: the start of a credential that runs over the cut has
    its shape no longer, and would be shown. Only what is shown, and as much
    after it as a credential may be long, is read.

    Parameters
    ----------
    text : str
        The text.
    limit : int
        How many characters of it to keep.
    more : str
        What to end it with when there was more.

    Returns
    -------
    str
        Its start, without a credential.
    """
    held = shield.held_secrets()
    beyond = max(_BEYOND, len(held[0]) if held else 0)
    window = limit + beyond
    said = redact(text[:window])
    if len(text) > window and len(said) - beyond < limit:
        # What was redacted brought nearer what may be half a credential.
        said = redact(text)
    return said[:limit] + more if len(said) > limit else said


def redacted(value: Any) -> Any:
    """``value`` with every credential in it redacted, its shape kept.

    Text, and the text of a list, a tuple or a mapping, is redacted in place
    of its own; any other value that holds one is said as its redacted text.
    """
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, Mapping):
        return {key: redacted(inner) for key, inner in value.items()}
    if isinstance(value, list):
        return [redacted(inner) for inner in value]
    if isinstance(value, tuple):
        return tuple(redacted(inner) for inner in value)
    text = str(value)
    said = redact(text)
    return value if said == text else said


def credentials_in(value: Any) -> List[str]:
    """The kinds of credential a value holds, in order, each once."""
    found = shield.credentials_in(value, precise=True)
    text = value if isinstance(value, str) else str(value)
    if _passed_over(text):
        for match in _PASSED_OVER.finditer(text):
            kind = _BY_KIND[(match.lastindex or 1) - 1][0]
            if kind not in found:
                found.append(kind)
    return found
