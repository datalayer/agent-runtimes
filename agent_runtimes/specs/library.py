# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The library's agents, by id.

Kept apart from the server's routes so that what reads an agent spec (the
agent loader, a deployment's payload) needs none of the server's extras.
"""

from __future__ import annotations

from typing import Any

from agent_runtimes.specs.agents import get_agent_spec


def get_library_agent_spec(agent_id: str) -> Any:
    """An agent of the library by id, `id` or `id:version`: its run view, or None."""
    return get_agent_spec(agent_id)
