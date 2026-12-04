# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""
Large tool output eviction.

Saves oversized tool results to files in the agent's workspace,
replacing them with a compact preview + file reference. The agent
can still access the full content via ``read_file``.

:class:`ToolResultsBoundedCapability`, given to every agent, cuts any tool
result over :func:`tool_result_limit` as it returns, with a marker the model
reads.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import Any, Awaitable, Callable

from pydantic_ai import RunContext, ToolReturn
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.tools import ToolDefinition

logger = logging.getLogger(__name__)

# Default eviction directory inside the agent pod workspace
_DEFAULT_EVICTION_DIR = os.path.join(tempfile.gettempdir(), "agent-evicted")


class ToolOutputEviction:
    """Evict oversized tool outputs to files.

    Parameters
    ----------
    token_limit : int
        Tool outputs estimated to exceed this token count are evicted.
    eviction_dir : str
        Directory where evicted files are stored.
    preview_lines : int
        Number of lines to show in the preview (head + tail).
    """

    def __init__(
        self,
        token_limit: int = 20_000,
        eviction_dir: str = _DEFAULT_EVICTION_DIR,
        preview_lines: int = 5,
    ):
        self.token_limit = token_limit
        self.eviction_dir = eviction_dir
        self.preview_lines = preview_lines
        self._eviction_count = 0

    def should_evict(self, content: str) -> bool:
        """Check whether content should be evicted based on estimated tokens."""
        # Rough estimate: 1 token ≈ 4 chars
        estimated_tokens = len(content) // 4
        return estimated_tokens > self.token_limit

    def evict(self, tool_name: str, content: str) -> str:
        """Save content to a file and return a compact preview.

        Parameters
        ----------
        tool_name : str
            Name of the tool that produced the output.
        content : str
            The full tool output.

        Returns
        -------
        str
            A compact preview with a file reference.
        """
        # Create eviction directory
        os.makedirs(self.eviction_dir, exist_ok=True)

        # Generate unique filename
        content_hash = hashlib.md5(
            content.encode()[:1000], usedforsecurity=False
        ).hexdigest()[:8]
        self._eviction_count += 1
        filename = f"tool_{self._eviction_count}_{tool_name}_{content_hash}.txt"
        filepath = os.path.join(self.eviction_dir, filename)

        # Write full content to file
        Path(filepath).write_text(content, encoding="utf-8")

        lines = content.splitlines()
        total_lines = len(lines)

        # Build preview
        head = lines[: self.preview_lines]
        tail = (
            lines[-self.preview_lines :] if total_lines > self.preview_lines * 2 else []
        )
        truncated = total_lines - len(head) - len(tail)

        preview_parts = [
            f"Tool result too large ({total_lines} lines, ~{len(content) // 4} tokens), saved to: {filepath}",
            f'Read with: read_file(path="{filepath}", offset=0, limit=100)',
            "",
            f"Preview (first {len(head)} / last {len(tail)} lines):",
        ]
        preview_parts.extend(head)
        if truncated > 0:
            preview_parts.append(f"... [{truncated} lines truncated] ...")
        if tail:
            preview_parts.extend(tail)

        logger.info(
            "Evicted tool '%s' output (%d lines, %d chars) to %s",
            tool_name,
            total_lines,
            len(content),
            filepath,
        )

        return "\n".join(preview_parts)

    def process_tool_result(self, tool_name: str, result: Any) -> Any:
        """Process a tool result — evict if too large, return as-is otherwise."""
        result_str = str(result)
        if self.should_evict(result_str):
            return self.evict(tool_name, result_str)
        return result


# --- Every tool result the model reads is bounded ---------------------------------

#: The most tokens of one tool result the model reads, unless
#: ``AGENT_CONTEXT_EVICTION_LIMIT`` says otherwise. A result stays in the
#: conversation for every later request of the turn and of the turns after:
#: an Earthdata search that answered full CMR records (~100k tokens) cost each
#: specialist turn of the Stage rehearsals 100 to 400 credits.
DEFAULT_TOOL_RESULT_TOKENS = 10_000

#: Characters per token, as :meth:`ToolOutputEviction.should_evict` estimates.
CHARS_PER_TOKEN = 4

#: Below this, a list shows no more items: the others are said as a count.
_MIN_ITEM_CHARS = 200


def tool_result_limit() -> int:
    """The most characters of one tool result the model reads."""
    raw = os.environ.get("AGENT_CONTEXT_EVICTION_LIMIT", "").strip()
    tokens = int(raw) if raw else DEFAULT_TOOL_RESULT_TOKENS
    return tokens * CHARS_PER_TOKEN


def cut_marker(hidden: int, total: int) -> str:
    """What stands where a tool result was cut, said to the model."""
    return (
        f"\n…[tool result cut: {hidden:,} of {total:,} characters not shown. "
        "Ask for less: fewer items, a narrower filter, or print only the fields "
        "you need.]…\n"
    )


def _size(value: Any) -> int:
    """Measure its size as the model reads it: JSON, a text's escapes counted."""
    try:
        return len(json.dumps(value, default=str))
    except (TypeError, ValueError):
        return len(str(value))


def _cut(text: str, budget: int) -> str:
    total = len(text)
    marker = cut_marker(total, total)
    # A budget in JSON characters: a text full of escapes keeps fewer of its own.
    keep = max((budget - _size(marker)) * total // max(_size(text), 1), 0)
    head = text[: (keep * 2) // 3]
    tail = text[total - (keep - len(head)) :] if keep > len(head) else ""
    return head + cut_marker(total - len(head) - len(tail), total) + tail


def _shares(sizes: list[int], available: int) -> list[int]:
    """Each part's share of ``available``: the small ones whole, the rest evenly."""
    shares = [0] * len(sizes)
    remaining = max(available, 0)
    for done, index in enumerate(sorted(range(len(sizes)), key=sizes.__getitem__)):
        share = remaining // (len(sizes) - done)
        shares[index] = min(sizes[index], share)
        remaining -= shares[index]
    return shares


def bound(value: Any, budget: int) -> Any:
    """``value`` in at most ``budget`` characters of JSON, its shape kept.

    A text is cut in its middle, its start and end kept; a mapping keeps
    every key, its small values whole and its large ones cut; a list keeps
    its first items, the others said as a count. Each cut says so
    (:func:`cut_marker`). Any other value is kept.
    """
    target = budget
    bounded = _bound(value, target)
    # What the cuts' own markers add is paid for by a smaller budget.
    for _ in range(4):
        size = _size(bounded)
        if size <= budget:
            break
        target = max(target * budget // size - 64, 0)
        bounded = _bound(value, target)
    return bounded


def _bound(value: Any, budget: int) -> Any:
    if _size(value) <= budget:
        return value
    if isinstance(value, str):
        return _cut(value, budget)
    if isinstance(value, dict):
        keys = list(value)
        overhead = sum(len(str(key)) + 6 for key in keys)
        shares = _shares([_size(value[key]) for key in keys], budget - overhead)
        return {key: _bound(value[key], share) for key, share in zip(keys, shares)}
    if isinstance(value, (list, tuple)):
        items = list(value)
        shown = len(items)
        while shown > 1 and budget // shown < _MIN_ITEM_CHARS:
            shown //= 2
        shares = _shares([_size(item) for item in items[:shown]], budget - 2 * shown)
        kept = [_bound(item, share) for item, share in zip(items[:shown], shares)]
        if shown < len(items):
            kept.append(
                f"…[tool result cut: {len(items) - shown} more items not shown. "
                "Ask for fewer.]…"
            )
        return kept
    return value


class ToolResultsBoundedCapability(AbstractCapability[Any]):
    """No tool result the model reads is larger than :func:`tool_result_limit`.

    A result over it is cut as the tool returns (:func:`bound`), with a marker
    the model reads, so what the conversation keeps, and sends again with
    every later request, is the bounded result. The cut is logged with the
    tool's name and both sizes.
    """

    async def wrap_tool_execute(
        self,
        ctx: RunContext[Any],
        *,
        call: Any,
        tool_def: ToolDefinition,
        args: dict[str, Any],
        handler: Callable[[dict[str, Any]], Awaitable[Any]],
    ) -> Any:
        result = await handler(args)
        limit = tool_result_limit()
        size = _size(result)
        if size <= limit:
            return result
        if isinstance(result, ToolReturn):
            bounded: Any = replace(
                result, return_value=bound(result.return_value, limit)
            )
        else:
            bounded = bound(result, limit)
        logger.warning(
            "Tool '%s' answered %d characters (~%d tokens): the model reads %d.",
            tool_def.name,
            size,
            size // CHARS_PER_TOKEN,
            _size(bounded.return_value if isinstance(bounded, ToolReturn) else bounded),
        )
        return bounded
