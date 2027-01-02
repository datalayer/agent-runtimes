# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Which call an approval is for.

An approval lets through the call the person was asked about, and no other. A
person reads the arguments cut to a length a card can show (:func:`shown`);
what is compared is the Shield's digest of the arguments **whole**
(:func:`digest_of`, `agent_shield.approvals`): two calls that differ in their
last character are two calls.

A value is compared as its text, since the same argument arrives as a word on
one transport and as a number on another.
"""

from __future__ import annotations

import json
from typing import Any, Dict, Mapping, Optional, Protocol

from agent_shield.approvals import arguments_digest

from agent_runtimes.guardrails.credentials import cut

#: How much of one argument a person is shown.
SHOWN_CHARACTERS = 500


def _read(arguments: Any) -> Mapping[str, Any]:
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except ValueError:
            # Not JSON: compared as it was written.
            return {"": arguments}
    return arguments if isinstance(arguments, Mapping) else {}


def _text(value: Any) -> str:
    if isinstance(value, (dict, list)):
        return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return str(value)


def shown(arguments: Any) -> Dict[str, str]:
    """
    The arguments of a call as a person is shown them.

    Parameters
    ----------
    arguments : Any
        The arguments: a mapping, or its JSON text.

    Returns
    -------
    dict[str, str]
        Each as its text, cut to `SHOWN_CHARACTERS`.
    """
    return {
        str(key): cut(_text(value), SHOWN_CHARACTERS)
        for key, value in _read(arguments).items()
    }


def digest_of(arguments: Any) -> str:
    """
    What an approval of a call is bound to: the digest of its whole arguments.

    Parameters
    ----------
    arguments : Any
        The arguments: a mapping, or its JSON text.

    Returns
    -------
    str
        The Shield's digest; nothing is cut.
    """
    return arguments_digest(
        {str(key): _text(value) for key, value in _read(arguments).items()}
    )


class AskedCall(Protocol):
    """What is read of an approval: whose call it is for."""

    agent_id: str
    tool_name: str
    tool_call_id: Optional[str]

    @property
    def digest(self) -> str:
        """The digest of the call's whole arguments."""
        ...


def is_for(
    approval: AskedCall,
    digest: str,
    *,
    agent_id: str,
    tool_name: str,
    tool_call_id: Optional[str] = None,
) -> bool:
    """
    Whether an approval is for a call.

    Parameters
    ----------
    approval : AskedCall
        The approval.
    digest : str
        The digest of the call's arguments (`digest_of`).
    agent_id : str
        The agent that calls.
    tool_name : str
        The tool it calls.
    tool_call_id : str, optional
        The call itself, when only an approval of that one will do.

    Returns
    -------
    bool
        True when the agent, the tool, the whole arguments and, when given,
        the call are the same.
    """
    return (
        approval.agent_id == agent_id
        and approval.tool_name == tool_name
        and (tool_call_id is None or approval.tool_call_id == tool_call_id)
        and approval.digest == digest
    )
