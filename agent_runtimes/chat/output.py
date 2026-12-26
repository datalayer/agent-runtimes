# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""How `agent` writes its answers: ``--output`` / ``-o`` and ``/output``.

- ``markdown``: the answer drawn as Markdown (tables, lists, code, headings),
  the tools' displays drawn under their line. The default on a terminal.
- ``plain``: the answer's text as it comes, the displays drawn without
  colour. The default when standard output is not a terminal.
- ``json``: each turn as one JSON object on one line (JSON Lines): the
  message, the answer's text, each tool call with its arguments and result,
  the displays, the usage. Progress goes to standard error.
- ``yaml``: the same object as one YAML document (``---``) per turn.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

__all__ = [
    "MACHINE_OUTPUTS",
    "OUTPUT_FORMATS",
    "default_output",
    "dump_turn",
    "output_format",
    "turn_record",
]

#: The formats, the default on a terminal first.
OUTPUT_FORMATS = ("markdown", "plain", "json", "yaml")

#: The formats a program reads: one object per turn on standard output, alone.
MACHINE_OUTPUTS = frozenset({"json", "yaml"})


def default_output(terminal: bool) -> str:
    """``markdown`` on a terminal, ``plain`` anywhere else (a pipe, a file)."""
    return "markdown" if terminal else "plain"


def output_format(value: str) -> str:
    """
    The output format named, or a refusal in a sentence.

    Parameters
    ----------
    value : str
        What was given (``-o``, ``/output``).

    Returns
    -------
    str
        One of :data:`OUTPUT_FORMATS`.

    Raises
    ------
    ValueError
        For any other name.
    """
    name = (value or "").strip().lower()
    if name not in OUTPUT_FORMATS:
        raise ValueError(
            f"There is no output format {value!r}: "
            f"choose one of {', '.join(OUTPUT_FORMATS)}."
        )
    return name


def _value(text: str) -> Any:
    """A tool's arguments or result: the object its JSON says, else the words."""
    if not text:
        return text
    try:
        return json.loads(text)
    except ValueError:
        return text


def turn_record(
    *,
    message: str,
    text: str,
    tool_calls: List[Any],
    displays: List[Dict[str, Any]],
    input_tokens: int,
    output_tokens: int,
    seconds: float,
    model: str = "",
    error: Optional[str] = None,
) -> Dict[str, Any]:
    """
    One turn as the ``json`` and ``yaml`` outputs say it.

    Parameters
    ----------
    message : str
        What was sent.
    text : str
        The answer's text, as the model wrote it (Markdown).
    tool_calls : list
        The turn's calls (`tux.ToolCallInfo`).
    displays : list of dict
        What the tools showed (`ToolDisplay.to_dict`, with its call's id and name).
    input_tokens, output_tokens : int
        The turn's usage.
    seconds : float
        How long the turn took.
    model : str
        The model that answered, when known.
    error : str or None
        Why the run stopped, when it failed.

    Returns
    -------
    dict
        ``{message, text, tool_calls, displays, usage, error}``.
    """
    return {
        "message": message,
        "text": text,
        "tool_calls": [
            {
                "id": call.tool_call_id,
                "name": call.tool_name,
                "args": _value(call.args_json),
                "result": _value(call.result or ""),
                "status": call.status,
            }
            for call in tool_calls
        ],
        "displays": displays,
        "usage": {
            "model": model,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens,
            "seconds": round(seconds, 3),
        },
        "error": error,
    }


def dump_turn(record: Dict[str, Any], output: str) -> str:
    """
    A turn's record written in a machine format.

    Parameters
    ----------
    record : dict
        :func:`turn_record`'s.
    output : str
        ``json`` (one line) or ``yaml`` (one document, ``---`` first).

    Returns
    -------
    str
        The text to print, without a trailing newline.
    """
    if output == "json":
        return json.dumps(record, ensure_ascii=False, default=str)
    if output == "yaml":
        import yaml

        class _Dumper(yaml.SafeDumper):
            """YAML's safe dumper, a text of several lines as a literal block."""

        def _text(dumper: Any, value: str) -> Any:
            block = "\n" in value and value == value.rstrip(" \t")
            return dumper.represent_scalar(
                "tag:yaml.org,2002:str", value, style="|" if block else None
            )

        _Dumper.add_representer(str, _text)
        return str(
            yaml.dump(
                record,
                Dumper=_Dumper,
                allow_unicode=True,
                sort_keys=False,
                explicit_start=True,
                default_flow_style=False,
            )
        ).rstrip("\n")
    raise ValueError(f"{output!r} is not a machine output: json or yaml.")
