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

Beside the arguments, an approval carries what the runtime notes of the call
(:func:`filed`): names that begin with an underscore, which no card shows as an
argument and which a host reads to know what it may let a person decide. They
are the runtime's alone. An argument the model gives whose name begins so is
filed in brackets (:func:`own_names`): it sets no note, hides none, and is
shown as any other.
"""

from __future__ import annotations

import json
from typing import (
    Any,
    Callable,
    Collection,
    Dict,
    List,
    Mapping,
    Optional,
    Protocol,
    Sequence,
)

from agent_shield.approvals import arguments_digest
from agent_shield.policy.classify import strictest

from agent_runtimes.guardrails.redaction import cut

#: How much of one argument a person is shown.
SHOWN_CHARACTERS = 500

#: What the call does, the strictest of its classes: as the Rules, the Shield
#: or the catalogue class it. Absent when nobody classed it.
ACTION_CLASS = "_action_class"

#: What the tool's server declares of it: of `HINTS`, the ones it says.
ANNOTATIONS = "_annotations"

#: The names of the arguments whose value was shortened, as they are filed:
#: an empty list when all are whole.
CUT = "_cut"

#: The annotations a host reads.
HINTS = ("destructiveHint", "readOnlyHint")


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


def own_names(arguments: Any, taken: Collection[str] = ()) -> Dict[str, Any]:
    """
    The arguments of a call, none under a name the runtime notes something by.

    Parameters
    ----------
    arguments : Any
        The arguments: a mapping, or its JSON text.
    taken : collection of str
        The other names the runtime files something under, for this call.

    Returns
    -------
    dict
        Each value as it is. `_rule` is named `(_rule)`, and so is a name
        taken: nothing the model gives is lost, or read as the runtime's.
    """
    named: Dict[str, Any] = {}
    for key, value in _read(arguments).items():
        name = str(key)
        while name.startswith("_") or name in taken or name in named:
            name = f"({name})"
        named[name] = value
    return named


def hints_of(tool_def: Any) -> Dict[str, bool]:
    """
    What a tool's server declares of it, among `HINTS`.

    Parameters
    ----------
    tool_def : ToolDefinition or None
        The tool, as the run has it: pydantic-ai keeps an MCP tool's
        annotations in its metadata.

    Returns
    -------
    dict[str, bool]
        The hints it says, and no other: empty for a tool that says none.
    """
    metadata = getattr(tool_def, "metadata", None)
    said = metadata.get("annotations") if isinstance(metadata, Mapping) else None
    if not isinstance(said, Mapping):
        return {}
    return {name: said[name] for name in HINTS if isinstance(said.get(name), bool)}


def filed(
    arguments: Any,
    *,
    classes: Sequence[str] = (),
    tool_def: Any = None,
    limit: Optional[int] = SHOWN_CHARACTERS,
    text: Callable[[Any], str] = _text,
    taken: Collection[str] = (),
) -> Dict[str, Any]:
    """
    What an approval is filed with: the arguments as a person is shown them,
    and what the runtime notes of the call.

    Parameters
    ----------
    arguments : Any
        The arguments: a mapping, or its JSON text.
    classes : sequence of str
        What the call does; empty when nobody classed it.
    tool_def : ToolDefinition, optional
        The tool, when the run has it.
    limit : int, optional
        How much of each argument is shown; ``None`` files them as they are.
    text : Callable
        How a value is said, when it is cut.
    taken : collection of str
        The other names the runtime files something under, for this call.

    Returns
    -------
    dict
        The arguments under names of their own (`own_names`), then the notes.
    """
    given = own_names(arguments, taken)
    shortened: List[str] = []
    if limit is not None:
        for name, value in given.items():
            said = cut(text(value), limit + 1)
            if len(said) > limit:
                shortened.append(name)
            given[name] = said[:limit]
    does = strictest(tuple(classes))
    hints = hints_of(tool_def)
    return {
        **given,
        **({ACTION_CLASS: does} if does else {}),
        **({ANNOTATIONS: hints} if hints else {}),
        CUT: shortened,
    }


def without_notes(filed_with: Mapping[str, Any]) -> Dict[str, Any]:
    """The arguments an approval was filed with, without what the runtime notes."""
    return {
        name: value for name, value in filed_with.items() if not name.startswith("_")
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
