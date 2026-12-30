# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The command groups register without pydantic_ai, Jupyter's server or jsonschema.

Every `datalayer` command registers every command group of this package
before it runs, so what those modules import at their top every command
pays. `agent_runtimes.models.models` imported `pydantic_ai.settings` (the
whole of pydantic_ai, its MCP client and fastmcp: over a second) and
`commands.benchmarks` imported jupyter_server (about a second), and
`evals.spec_schema` jsonschema with its format grammars (0.7 s) — all before
`datalayer sandboxes create` sent its first request. Each is imported where
it is used.

None of the three is loaded by anything at all, datalayer-core included: it
imports jupyter_server (and jsonschema under it) at its own top up to 1.2.30,
not from 1.2.31 (`datalayer-core>=1.2.31`).
"""

from __future__ import annotations

import subprocess
import sys

_REGISTER = """
import sys
import typer
from agent_runtimes.reactor_extension import AgentRuntimesCliExtension
AgentRuntimesCliExtension().provide_cli(typer.Typer())
print(sorted(m for m in ("pydantic_ai", "jupyter_server", "jsonschema") if m in sys.modules))
"""


def test_registering_the_command_groups_loads_none_of_them() -> None:
    answer = subprocess.run(
        [sys.executable, "-c", _REGISTER],
        capture_output=True,
        text=True,
        check=True,
        timeout=180,
    )
    assert answer.stdout.strip().splitlines()[-1] == "[]"


def test_the_agent_client_loads_without_pydantic_ai() -> None:
    probe = (
        "import sys\nimport agent_runtimes.client\nprint('pydantic_ai' in sys.modules)"
    )
    answer = subprocess.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        check=True,
        timeout=180,
    )
    assert answer.stdout.strip().splitlines()[-1] == "False"


def test_a_model_made_here_still_runs_deterministically() -> None:
    from agent_runtimes.models.models import _deterministic_settings

    assert _deterministic_settings() == {"parallel_tool_calls": False, "temperature": 0}


def test_the_session_commands_helpers_load_without_the_recorder_or_the_sandboxes() -> (
    None
):
    """`agent sessions …` imports `agent.cloud_sessions`, `agent.paused` and
    `agent.launch` on every call. They took `session_kind` from
    `agents.record` (the recorder: pydantic_ai and the MCP client, 1.2 s) and
    `unmetered_launch` at the top of `agent.launch` (the runtimes client:
    the sandboxes and a kernel client, 0.5 s) — 1.5 s of every session
    command of a Team Sessions drill, before its first request."""
    probe = (
        "import sys\n"
        "import agent_runtimes.agent.cloud_sessions\n"
        "import agent_runtimes.agent.paused\n"
        "import agent_runtimes.agent.launch\n"
        "print(sorted(m for m in ('pydantic_ai', 'fastmcp', 'mcp', 'code_sandboxes', "
        "'jupyter_kernel_client') if m in sys.modules))"
    )
    answer = subprocess.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        check=True,
        timeout=180,
    )
    assert answer.stdout.strip().splitlines()[-1] == "[]"


def test_the_recorder_says_the_session_kinds_of_the_light_module() -> None:
    from agent_runtimes.agents import record, session_kinds

    assert record.session_kind is session_kinds.session_kind
    assert record.RUNTIME_AGENT_PREFIX == session_kinds.RUNTIME_AGENT_PREFIX == "agent:"
    assert record.agentspec_uid_of_runtime_agent("blank") == "agent:blank"
    assert session_kinds.session_kind("agent:blank") == "runtime-agent"
    assert session_kinds.session_kind("01MB385N7BNM779BWB3PG2PWT4") == "agent"


def test_the_session_commands_reach_a_runtime_without_pydantic_ai() -> None:
    """`agent sessions …` parses an address, reads the local agents' ULIDs and
    makes a runtime's place before its first request. The `sessions` package
    imported its capability and its stores with any of its modules (Pydantic
    AI: about half a second of every session command of a Team Sessions
    drill). Its names are imported when asked for, the folder's path and
    `SessionsRefused` live in modules that import nothing, and the capability
    is loaded where a local place or a store is made."""
    probe = (
        "import sys\n"
        "import agent_runtimes.commands.sessions\n"
        "import agent_runtimes.commands.session_attach\n"
        "from agent_runtimes.sessions import SessionsRefused, parse_address, sessions_root\n"
        "from agent_runtimes.sessions.addresses import NotAnAddress\n"
        "from agent_runtimes.sessions.agents import local_agent_uids\n"
        "from agent_runtimes.sessions.places import RuntimePlace\n"
        "local_agent_uids()\n"
        "RuntimePlace(base='http://runtime.invalid', agent_uid='01MB385N7BNM779BWB3PG2PWT4')\n"
        "print(sorted(m for m in ('pydantic_ai', 'fastmcp', 'mcp') if m in sys.modules))"
    )
    answer = subprocess.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        check=True,
        timeout=180,
    )
    assert answer.stdout.strip().splitlines()[-1] == "[]"


def test_the_sessions_package_says_every_name_it_did() -> None:
    """Asked for, each name is the one its module holds: the capability's
    `SessionsRefused` is the light module's, the stores' folder the light one's."""
    import agent_runtimes.sessions as sessions
    from agent_runtimes.sessions import capability, refused, roots, stores

    for name in sessions.__all__:
        assert getattr(sessions, name) is not None, name
    assert sorted(sessions._WHERE) == sorted(sessions.__all__)
    assert sessions.SessionsRefused is capability.SessionsRefused
    assert capability.SessionsRefused is refused.SessionsRefused
    assert stores.sessions_root is roots.sessions_root is sessions.sessions_root
    assert stores.locked is roots.locked
    assert stores.DEFAULT_SESSIONS_PATH is roots.DEFAULT_SESSIONS_PATH
    try:
        sessions.nothing_of_the_kind
    except AttributeError as said:
        assert "nothing_of_the_kind" in str(said)
    else:
        raise AssertionError("A name the package does not hold is an AttributeError.")
