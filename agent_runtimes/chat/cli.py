# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Agent Runtimes interactive CLI assistant using AG-UI and ACP."""

import asyncio
import atexit
import functools
import itertools
import multiprocessing
import os
import signal
import sys
import threading
import time
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Any, Callable, List, NoReturn, Optional, Sequence

import typer
from rich.markup import escape

from .banner import (
    BOLD,
    GRAY,
    GREEN_DARK,
    GREEN_LIGHT,
    GREEN_MEDIUM,
    RED,
    RESET,
    WHITE,
    print_goodbye,
)
from .runtime_auth import runtime_headers
from .spinners import Spin, current_spinner, glyphs, spinning

if TYPE_CHECKING:
    from pydantic_ai import Agent

    from agent_runtimes.commands.serve import Protocol


DEFAULT_RUNTIME_AGENT_NAME = "chat"


# Global reference to subprocess for cleanup
_subprocess_ref: Optional[multiprocessing.Process] = None


def _cleanup_subprocess() -> None:
    """Clean up subprocess on exit."""
    global _subprocess_ref
    if _subprocess_ref is not None:
        try:
            if _subprocess_ref.is_alive():
                _subprocess_ref.terminate()
                _subprocess_ref.join(timeout=2.0)
                if _subprocess_ref.is_alive():
                    _subprocess_ref.kill()
                    _subprocess_ref.join(timeout=1.0)
        except Exception:
            pass
        _subprocess_ref = None


def _cleanup_subprocess_with_spinner(app: bool = False) -> None:
    """Stop the local runtime, saying where and what it is while it stops
    and once it has: a local agent, or a local app.
    """
    from agent_runtimes.agent.launch import stopped_said, stopping_said

    global _subprocess_ref
    message = stopping_said(cloud=False, app=app)
    if (
        _subprocess_ref is None
        or not _subprocess_ref.is_alive()
        or not sys.stdout.isatty()
    ):
        _cleanup_subprocess()
        return

    try:
        from rich.console import Console

        console = Console()
        with spinning(message, console):
            _cleanup_subprocess()
        console.print(stopped_said(cloud=False, app=app), style="dim")
    except Exception:
        _cleanup_subprocess()


def _signal_handler(signum: int, frame: Any) -> None:
    """Handle SIGTERM by cleaning up subprocess and exiting."""
    _cleanup_subprocess()
    # Re-raise with default handler for proper exit
    signal.signal(signum, signal.SIG_DFL)
    os.kill(os.getpid(), signum)


def _leave_handler(signum: int, frame: Any) -> None:
    """Ctrl-C and Ctrl-Z leave `agent` the way /exit does, with its goodbye.

    Raised as a KeyboardInterrupt, the press reaches the paths that stop the
    server and say goodbye; killed by the default handler, the process died
    silent (Ctrl-C), or stopped its server and suspended itself (Ctrl-Z).
    """
    raise KeyboardInterrupt


# Register cleanup handlers
atexit.register(_cleanup_subprocess)
signal.signal(signal.SIGINT, _leave_handler)
signal.signal(signal.SIGTERM, _signal_handler)
try:
    signal.signal(signal.SIGTSTP, _leave_handler)
except (AttributeError, OSError):
    pass  # SIGTSTP not available on Windows


class Transport(str, Enum):
    """Transport protocol options for connecting to agent-runtimes."""

    ag_ui = "ag-ui"
    acp = "acp"


class Spinner:
    """Animated loading spinner for terminal output."""

    def __init__(self, message: str = "Thinking", style: Optional[str] = None):
        self.message = message
        self.spinner_active = False
        self.spinner_thread: threading.Thread | None = None

        # The session's spinner, or the one named (`chat.spinners`): an
        # unknown name fails here.
        self.frames = glyphs(style or current_spinner())

    def _spin(self) -> None:
        """The spinning animation loop."""
        for frame in itertools.cycle(self.frames):
            if not self.spinner_active:
                break
            # Use green color for the spinner
            sys.stdout.write(
                f"\r{GREEN_MEDIUM}{frame}{RESET} {GRAY}{self.message}...{RESET}"
            )
            sys.stdout.flush()
            time.sleep(0.1)

        # Clear the spinner line
        sys.stdout.write("\r" + " " * (len(self.message) + 20) + "\r")
        sys.stdout.flush()

    def start(self) -> None:
        """Start the spinner animation."""
        if not sys.stdout.isatty():
            return

        self.spinner_active = True
        self.spinner_thread = threading.Thread(target=self._spin, daemon=True)
        self.spinner_thread.start()

    def stop(self) -> None:
        """Stop the spinner animation."""
        self.spinner_active = False
        if self.spinner_thread:
            self.spinner_thread.join()

    def __enter__(self) -> "Spinner":
        """Context manager entry."""
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        """Context manager exit."""
        self.stop()


# The embedded assistant agent used when no remote runtime is selected: made
# when first used, not at import — pydantic-ai and the default model's provider
# (boto3 for Bedrock) take seconds, and `agent` draws its first line before.
_embedded_agent: Optional["Agent"] = None


def embedded_agent() -> "Agent":
    """The embedded assistant agent, made once."""
    global _embedded_agent
    if _embedded_agent is None:
        from pydantic_ai import Agent

        from agent_runtimes.specs.models import DEFAULT_MODEL

        _embedded_agent = Agent(
            DEFAULT_MODEL.value,
            instructions="""You are the Agent assistant, a helpful AI specialized in code analysis,
    Jupyter notebooks, and data science workflows. You help users with:
    - Writing and debugging code
    - Analyzing Jupyter notebooks
    - Data science and machine learning tasks
    - Software development best practices
    - Python programming and related tools

    Always provide clear, concise, and actionable responses.""",
            name="Agent Runtimes Chat Assistant",
        )
    return _embedded_agent


def __getattr__(name: str) -> Any:
    """``agent``: the embedded assistant agent, made when first asked for."""
    if name == "agent":
        return embedded_agent()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


async def run_query_with_spinner(query: str) -> str:
    """Run a query with a loading spinner animation."""
    spinner = Spinner("Thinking")

    try:
        spinner.start()
        result = await embedded_agent().run(query)
        spinner.stop()
        return result.output
    except Exception as e:
        spinner.stop()
        raise e


# Create Typer app
app = typer.Typer(
    name="chat",
    help="Agent Runtimes Chat assistant",
    add_completion=False,
    no_args_is_help=False,
    invoke_without_command=True,
    pretty_exceptions_show_locals=False,
)


def _quiet_the_logs(debug: bool) -> None:
    """Keep library logging out of the terminal unless it is asked for.

    `agent_runtimes.__main__` configures logging at INFO for the command-line
    tools, and in this terminal that means every HTTP request the session
    makes prints over the conversation. This is a reader's window, not a
    developer's console: errors still surface, everything under them goes,
    and `--debug` puts the lot back.
    """
    import logging

    if debug or os.environ.get("AG_CHAT_DEBUG") == "1":
        logging.getLogger().setLevel(logging.DEBUG)
        return
    logging.getLogger().setLevel(logging.ERROR)
    # Named as well as inherited: a library that sets its own level is not
    # quieted by the root's.
    for noisy in ("httpx", "httpcore", "urllib3", "asyncio", "reactor"):
        logging.getLogger(noisy).setLevel(logging.ERROR)


def _show_version() -> None:
    """Display version information."""
    from .banner import AGENT_VERSION

    typer.echo(f"{GREEN_LIGHT}Agent Runtimes Chat{RESET} v{AGENT_VERSION}")
    typer.echo(
        f"{GRAY}Powered by Datalayer • \033]8;;https://datalayer.ai\033\\https://datalayer.ai\033]8;;\033\\{RESET}"
    )


def _run_agent_runtime_server(
    host: str,
    port: int,
    agent_id: str,
    codemode: bool,
    protocol: "Protocol",
    port_value: Any = None,
) -> None:
    """Run the agent-runtimes server (for multiprocessing).

    This must be a module-level function (not nested) to be picklable.

    Args:
        host: Host to bind to
        port: Requested port (0 = auto-select a random free port)
        agent_id: Agent spec ID
        codemode: Enable codemode
        protocol: Server protocol (vercel-ai, ag-ui, etc.)
        port_value: Optional multiprocessing.Value('i') to communicate the
            effective port back to the parent process.
    """
    import logging
    import os
    import sys

    from agent_runtimes.commands import (
        LogLevel,
        find_random_free_port,
        serve_server,
    )
    from agent_runtimes.specs.agents import get_agent_spec

    # Only suppress logging if not in debug mode
    debug_mode = (
        os.environ.get("AG_CHAT_DEBUG") == "1" or os.environ.get("CODEAI_DEBUG") == "1"
    )

    if not debug_mode:
        # Redirect stdout and stderr to devnull to keep terminal clean
        devnull = open(os.devnull, "w")
        sys.stdout = devnull
        sys.stderr = devnull

        # Suppress all logging
        logging.getLogger().setLevel(logging.CRITICAL)
        logging.getLogger("uvicorn").setLevel(logging.CRITICAL)
        logging.getLogger("uvicorn.access").setLevel(logging.CRITICAL)
        logging.getLogger("uvicorn.error").setLevel(logging.CRITICAL)
        logging.getLogger("rich").setLevel(logging.CRITICAL)

        # Disable Rich console output
        os.environ["TERM"] = "dumb"
        os.environ["NO_COLOR"] = "1"
    else:
        # Enable debug logging
        logging.basicConfig(level=logging.DEBUG)
        print("[DEBUG] Starting agent runtime server in debug mode")

    # Resolve port in this process so we can communicate it back
    actual_port = port
    if port == 0:
        actual_port = find_random_free_port(host)

    # Write effective port to shared value so the parent process can read it
    if port_value is not None:
        port_value.value = actual_port

    # Point the codemode MCP proxy at this server's actual port. The loop
    # binds to a random free port, so the hardcoded 8765 default would make the
    # sandbox's tool calls unreachable ("Connection error to MCP proxy at
    # http://localhost:8765..."). Respect an explicit override if already set.
    os.environ.setdefault(
        "AGENT_RUNTIMES_MCP_PROXY_URL",
        f"http://127.0.0.1:{actual_port}/api/v1/mcp/proxy",
    )

    # Load agent spec to get MCP servers and sandbox variant
    # Keep empty by default so specs with no MCP servers do not start any.
    mcp_servers_str = ""
    sandbox_variant = "jupyter-server"  # Default interactive CLI sandbox variant
    agent_spec = get_agent_spec(agent_id)
    if agent_spec:
        if agent_spec.mcp_servers:
            mcp_servers_str = ",".join([server.id for server in agent_spec.mcp_servers])
        if agent_spec.sandbox_variant:
            sandbox_variant = agent_spec.sandbox_variant

    if os.environ.get("AGENT_RUNTIMES_HARNESS"):
        # A harness: the runtime makes its agent at startup
        # from the catalogue, named `chat`; no library agent, no codemode.
        os.environ["AGENT_RUNTIMES_AGENT_NAME"] = DEFAULT_RUNTIME_AGENT_NAME
        serve_server(
            host=host,
            port=actual_port,
            log_level=LogLevel.debug if debug_mode else LogLevel.critical,
            no_config_mcp_servers=True,
            codemode=False,
            protocol=protocol,
        )
        return

    serve_server(
        host=host,
        port=actual_port,
        log_level=LogLevel.debug if debug_mode else LogLevel.critical,
        agent_id=agent_id,
        agent_name=DEFAULT_RUNTIME_AGENT_NAME,
        no_config_mcp_servers=True,  # Disable config MCP servers
        mcp_servers=mcp_servers_str,  # Use MCP servers from agent spec
        codemode=codemode,  # Enable/disable codemode based on flag
        sandbox_variant=sandbox_variant if codemode else None,
        protocol=protocol,
    )


def _start_agent_runtime_server(
    agent_id: str,
    host: str = "127.0.0.1",
    port: int = 0,
    transport: Transport = Transport.ag_ui,
    codemode: bool = True,
    debug: bool = False,
) -> tuple[multiprocessing.Process, int]:
    """Start agent-runtimes server in a background process.

    Args:
        agent_id: Agent spec ID to start
        host: Host to bind to
        port: Port to bind to (0 = auto-select a random free port)
        transport: Transport protocol to use (ag-ui or acp)
        codemode: Enable codemode (default True)
        debug: Enable debug logging (default False)

    Returns:
        Tuple of (process, actual_port)
    """
    from agent_runtimes.commands import Protocol

    # Map transport to protocol
    protocol = (
        Protocol.ag_ui if transport == Transport.ag_ui else Protocol.ag_ui
    )  # ACP uses same server

    # Set debug environment variable if needed
    if debug:
        import os

        os.environ["AG_CHAT_DEBUG"] = "1"
        # Each model call dumped: what is sent, what is answered.
        from agent_runtimes.capabilities.debug import DEBUG_DUMP_ENV

        os.environ[DEBUG_DUMP_ENV] = "1"

    # The runtime's token, drawn before its process starts, which inherits
    # it: its loopback is no proof of anybody, and the CLI signs its calls
    # with it (`runtime_auth`).
    from .runtime_auth import ensure_runtime_token

    ensure_runtime_token()

    # Shared value so the child process can report the effective port
    port_value = multiprocessing.Value("i", 0)

    process = multiprocessing.Process(
        target=_run_agent_runtime_server,
        args=(host, port, agent_id, codemode, protocol, port_value),
        daemon=True,
    )
    process.start()

    # Wait for the child to resolve the port (happens before uvicorn.run)
    timeout = 10.0
    start = time.time()
    while port_value.value == 0 and time.time() - start < timeout:
        if not process.is_alive():
            break
        time.sleep(0.05)

    actual_port = port_value.value
    if actual_port == 0:
        raise RuntimeError("Agent runtime failed to resolve a port")

    return process, actual_port


def _wait_for_server(host: str, port: int, timeout: float = 30.0) -> bool:
    """Wait for the server to become available.

    Args:
        host: Server host
        port: Server port
        timeout: Maximum time to wait in seconds

    Returns:
        True if server is ready, False if timeout
    """
    import httpx

    url = f"http://{host}:{port}/health"
    start_time = time.time()

    while time.time() - start_time < timeout:
        try:
            response = httpx.get(url, timeout=1.0)
            if response.status_code == 200:
                return True
        except (httpx.ConnectError, httpx.TimeoutException):
            pass
        time.sleep(0.2)

    return False


def _fetch_startup_info(host: str, port: int) -> dict | None:
    """Fetch startup info from the running agent-runtimes server.

    Args:
        host: Server host
        port: Server port

    Returns:
        The startup info dict, or None on failure.
    """
    import httpx

    url = f"http://{host}:{port}/health/startup"
    try:
        # What it runs is said to the runtime's owner: its token goes with it.
        response = httpx.get(url, timeout=3.0, headers=runtime_headers())
        if response.status_code == 200:
            return response.json()
    except Exception:
        pass
    return None


def _format_startup_info(
    host: str, port: int, info: dict | None, where: Optional[str] = None
) -> str:
    """Format startup info for CLI display.

    Args:
        host: Runtime server host
        port: Runtime server port
        info: The startup info dict from /health/startup

    Returns:
        Formatted string ready for terminal output.
    """
    lines: list[str] = []

    def add_row(label: str, value: str) -> None:
        # Keep values vertically aligned regardless of label length.
        lines.append(f"  {GREEN_MEDIUM}{label:<13}{RESET} {value}")

    if where:
        # On Datalayer: the runtime, and the relay on this machine reaching it.
        add_row("Agent", f"{where}  {GRAY}(via http://{host}:{port}){RESET}")
    else:
        add_row("Agent", f"http://{host}:{port}")

    if info:
        agent_info = info.get("agent", {})
        sandbox_info = info.get("sandbox", {})

        if agent_info.get("transport"):
            add_row("Transport", str(agent_info["transport"]))
        if agent_info.get("model"):
            add_row("Model", str(agent_info["model"]))
        if agent_info.get("codemode"):
            add_row("Codemode", "enabled")

        variant = sandbox_info.get("variant")
        if variant:
            sandbox_line = str(variant)
            jupyter_url = sandbox_info.get("jupyter_url")
            if jupyter_url:
                sandbox_line += f"  {GRAY}({jupyter_url}){RESET}"
            else:
                jupyter_host = sandbox_info.get("jupyter_host")
                jupyter_port = sandbox_info.get("jupyter_port")
                if jupyter_host and jupyter_port:
                    sandbox_line += f"  {GRAY}({jupyter_host}:{jupyter_port}){RESET}"
            add_row("Code Sandbox", sandbox_line)

            kernel_id = sandbox_info.get("kernel_id")
            if str(variant).lower() == "jupyter-server" and kernel_id:
                add_row("Kernel ID", str(kernel_id))

        skills = agent_info.get("skills", [])
        if skills:
            add_row("Skills", ", ".join(skills))

        from .commands.decisions import header_value as decisions_header_value

        decisions = decisions_header_value(agent_info.get("decisions"))
        if decisions:
            add_row("Decisions", decisions)

        mcp_servers = agent_info.get("mcp_servers", [])
        if mcp_servers:
            add_row("MCP", ", ".join(mcp_servers))

    return "\n".join(lines)


def _available_model_ids_by_env() -> tuple[set[str], list[str], int]:
    """Return model IDs offered here, and which of them the env vars reach.

    A model whose spec says ``available: false`` is switched off in the
    catalogue: it is not listed, not counted, and not a reason to let an
    agent through. So the total is the number of models this build offers
    at all, and the ids are those of them whose credentials are present —
    the two figures the terminal prints as a ratio.

    Returns:
        (available_ids, available_display_lines, offered_model_specs)
    """
    try:
        from agent_runtimes.specs.models import (
            check_env_vars_available,
            list_chat_models,
        )
    except Exception:
        return set(), [], 0

    available_ids: set[str] = set()
    available_lines: list[str] = []
    models = [model for model in list_chat_models() if model.available]
    for model in sorted(models, key=lambda m: m.id):
        if check_env_vars_available(list(model.required_env_vars or [])):
            available_ids.add(model.id)
            available_lines.append(f"{model.id} ({model.name})")
    return available_ids, available_lines, len(models)


def _env_var_name(reference: str) -> str:
    """An env var's name from its reference, versioned (``NAME:0.0.1``) or not."""
    return str(reference).rsplit(":", 1)[0] if ":" in str(reference) else str(reference)


def _spec_has_valid_env(spec: Any, available_model_ids: set[str] | None = None) -> bool:
    """Return True when a spec is enabled and its model can be reached.

    Validation includes:
    - spec is enabled
    - model required env vars are present (when model exists in catalog)

    An MCP server whose env vars are missing does not hold the agent back:
    it is listed in red, and the agent runs without its tools (the server
    fails to start, and says why).
    """
    if not spec.enabled:
        return False

    if available_model_ids is not None and getattr(spec, "model", None):
        try:
            from agent_runtimes.specs.models import get_model

            model_ref = str(spec.model)
            model_spec = get_model(model_ref)
            # Only gate on catalog models; unknown/custom models remain allowed.
            if model_spec is not None and model_spec.id not in available_model_ids:
                return False
        except Exception:
            pass

    return True


def offered_agentspec_ids() -> list[str]:
    """The ids of the agents the catalogue offers, sorted: the ones `agent` offers.

    Enabled and listed: an enabled agent kept out of the pickers (``listed:
    false``), as ``assistant``, runs by id only.
    """
    from agent_runtimes.specs.agents import list_agentspecs

    return sorted(spec.id for spec in list_agentspecs() if spec.offered)


def _parse_agentspec_context_ids() -> list[str]:
    """Return agent spec IDs to expose in interactive selection.

    Environment overrides (comma-separated IDs):
    - ``AGENT_AGENTSPEC_CONTEXT_IDS``
    - ``DATALAYER_AGENT_AGENTSPEC_CONTEXT_IDS``

    Without an override, the agents the catalogue enables and lists: what the
    agentspecs say is offered is the whole of the list, with no second one here.
    """
    raw = os.environ.get("AGENT_AGENTSPEC_CONTEXT_IDS") or os.environ.get(
        "DATALAYER_AGENT_AGENTSPEC_CONTEXT_IDS"
    )
    if raw is None:
        return offered_agentspec_ids()
    return [part.strip() for part in raw.split(",") if part.strip()]


def spec_mark(spec: Any, selectable: bool = True) -> str:
    """What leads a spec's row in the picker: its own emoji, else a dot.

    Parameters
    ----------
    spec : Any
        The agent spec.
    selectable : bool
        Whether it can be picked: a spec without an emoji gets a green dot
        then, a grey ring otherwise.

    Returns
    -------
    str
        The emoji, or the dot (with its colors).
    """
    emoji = str(getattr(spec, "emoji", "") or "").strip()
    if emoji:
        return emoji
    return f"{GREEN_MEDIUM}●{RESET}" if selectable else f"{GRAY}○{RESET}"


def spec_env_vars(spec: Any) -> tuple[list[str], list[str]]:
    """The env vars a spec's MCP servers read, each said once: the required,
    then the optional (those of the servers it starts without), a variable
    both required and optional said as required only.

    Parameters
    ----------
    spec : Any
        The agent spec.

    Returns
    -------
    tuple[list[str], list[str]]
        The required names and the optional names, each sorted.
    """
    optional_servers = set(spec.optional.mcp_servers if spec.optional else [])
    required: set[str] = set()
    optional: set[str] = set()
    for mcp in spec.mcp_servers:
        names = {_env_var_name(v) for v in mcp.required_env_vars}
        (optional if mcp.id in optional_servers else required).update(names)
    return sorted(required), sorted(optional - required)


def _pick_agentspec_interactive(cloud: bool = False) -> str:
    """Show available agent specs and let the user pick one interactively.

    Specs are split into two groups:
            ○ Invalid – disabled or missing env vars (shown first for reference)
            ● Valid   – enabled with all required env vars present (selectable)

    The first valid spec is proposed as the default (press Enter to select it).

    Parameters
    ----------
    cloud : bool
        The agent runs on Datalayer, which reaches its model: every enabled
        spec is selectable, whatever model keys this machine holds.

    Returns
    -------
    str
        The chosen agent spec ID.
    """
    from agent_runtimes.specs.agents import list_agentspecs

    all_specs = list_agentspecs()
    if not all_specs:
        print(f"{GREEN_DARK}[ERROR]{RESET} No agent specs found", file=sys.stderr)
        raise typer.Exit(1)

    context_ids = _parse_agentspec_context_ids()
    context_set = set(context_ids)
    show_all_specs = False

    while True:
        specs = all_specs
        if not show_all_specs and context_ids:
            specs = [s for s in all_specs if s.id in context_set]
            if not specs:
                print(
                    f"{GREEN_DARK}[ERROR]{RESET} No agent specs found in AGENT_AGENTSPEC_CONTEXT_IDS filter",
                    file=sys.stderr,
                )
                raise typer.Exit(1)

        # Resolve model credentials from env vars and list available model specs.
        available_model_ids, available_model_lines, total_models = (
            _available_model_ids_by_env()
        )
        reachable: Optional[set[str]] = None if cloud else available_model_ids

        # The welcome above ends with its own blank line: nothing more before
        # the first line, and one blank line between the blocks.
        if total_models > 0 and not cloud:
            print(
                f"{GREEN_LIGHT}Model specs available by env vars:{RESET} "
                f"{len(available_model_ids)}/{total_models}"
            )
            if available_model_lines:
                for line in available_model_lines:
                    print(f"       {GREEN_MEDIUM}●{RESET} {WHITE}{line}{RESET}")
            else:
                print(f"       {RED}No model specs are currently available.{RESET}")
            print(
                f"{GRAY}Only agents whose model requirements are available are selectable.{RESET}"
            )
            print()

        # Partition into valid (enabled, its model reachable) and the rest, each sorted by id.
        # Display invalid first, then valid, while keeping selection restricted to valid.
        valid_specs = sorted(
            [s for s in specs if _spec_has_valid_env(s, reachable)],
            key=lambda s: s.id,
        )
        other_specs = sorted(
            [s for s in specs if not _spec_has_valid_env(s, reachable)],
            key=lambda s: s.id,
        )
        ordered = other_specs + valid_specs
        valid_count = len(valid_specs)
        invalid_count = len(other_specs)

        if valid_count == 0:
            print(f"\n{RED}No valid agent specs available.{RESET}")
            print(f"{GRAY}Enable a spec and/or set the env vars of its model.{RESET}")
            raise typer.Exit(1)

        # The first valid spec is proposed.
        default_idx: Optional[int] = invalid_count

        print(f"{GREEN_LIGHT}Agent specs:{RESET}\n")
        for i, spec in enumerate(ordered, 1):
            is_valid = (i - 1) >= invalid_count
            bullet = f" {spec_mark(spec, is_valid)}"
            default_marker = (
                f" {GREEN_LIGHT}(default){RESET}" if (i - 1) == default_idx else ""
            )
            num_color = GREEN_MEDIUM if is_valid else GRAY
            print(
                f"  {num_color}{i:>3}.{RESET}{bullet} {WHITE}{spec.id}{RESET}{default_marker}"
            )
            if spec.description:
                desc_line = spec.description.strip().split("\n")[0]
                if len(desc_line) > 70:
                    desc_line = desc_line[:67] + "..."
                print(f"       {GRAY}{desc_line}{RESET}")
            # Show required env vars with availability status; those of the
            # servers it starts without (`optional`) are said so, never red.
            env_vars, optional_vars = spec_env_vars(spec)
            if env_vars or optional_vars:
                env_parts: list[str] = []
                for var in env_vars:
                    if os.environ.get(var):
                        env_parts.append(f"{GREEN_LIGHT}{var}{RESET}")
                    else:
                        env_parts.append(f"{RED}{var}{RESET}")
                for var in optional_vars:
                    color = GREEN_LIGHT if os.environ.get(var) else GRAY
                    env_parts.append(f"{color}{var} (optional){RESET}")
                print(f"       {' '.join(env_parts)}")

            model_ref = str(getattr(spec, "model", "") or "")
            if model_ref:
                try:
                    from agent_runtimes.specs.models import get_model

                    model_spec = get_model(model_ref)
                except Exception:
                    model_spec = None
                if model_spec is not None:
                    model_ok = model_spec.id in available_model_ids
                    model_color = GREEN_LIGHT if model_ok else RED
                    print(f"       model: {model_color}{model_spec.id}{RESET}")
                else:
                    print(f"       model: {GRAY}{model_ref} (custom/unknown){RESET}")

        show_all_index: Optional[int] = None
        if not show_all_specs:
            show_all_index = len(ordered) + 1
            print(
                f"  {GREEN_MEDIUM}{show_all_index:>3}.{RESET} {GREEN_MEDIUM}●{RESET} {WHITE}show-all-specs{RESET}"
            )
            print(f"       {GRAY}Show the complete spec list{RESET}")

        default_display = f" [{default_idx + 1}]" if default_idx is not None else ""
        max_choice = len(ordered) + (1 if show_all_index is not None else 0)
        print()
        try:
            choice = input(
                f"{GREEN_MEDIUM}Choose an agentspec [1-{max_choice}]{default_display}: {RESET}"
            ).strip()
            if not choice:
                if default_idx is not None:
                    chosen = ordered[default_idx]
                    print(f"\n{GREEN_LIGHT}Selected:{RESET} {chosen.id}\n")
                    return chosen.id
                continue
            idx = int(choice) - 1

            if show_all_index is not None and idx == (show_all_index - 1):
                show_all_specs = True
                continue

            if invalid_count <= idx < len(ordered):
                chosen = ordered[idx]
                print(f"\n{GREEN_LIGHT}Selected:{RESET} {chosen.id}\n")
                return chosen.id
            elif 0 <= idx < len(ordered):
                print(
                    f"{GRAY}Agent spec #{choice} is not available (disabled or missing MCP/model env vars).{RESET}"
                )
                print(
                    f"{GRAY}Please choose a valid (●) spec or press Enter for the default.{RESET}"
                )
            else:
                print(f"{GRAY}Please enter a number between 1 and {max_choice}.{RESET}")
        except ValueError:
            # Allow typing the spec ID directly (only valid ones)
            matching = [s for s in valid_specs if s.id == choice]
            if matching:
                print(f"\n{GREEN_LIGHT}Selected:{RESET} {matching[0].id}\n")
                return matching[0].id
            # Check if it matches an invalid spec for a helpful message
            invalid_match = [s for s in other_specs if s.id == choice]
            if invalid_match:
                print(
                    f"{GRAY}Agent spec '{choice}' is not available (disabled or missing MCP/model env vars).{RESET}"
                )
            elif not show_all_specs and choice.lower() in {
                "show-all",
                "show-all-specs",
                "all",
            }:
                show_all_specs = True
            else:
                print(
                    f"{GRAY}Invalid input. Enter a number or a valid agent spec ID.{RESET}"
                )
        except (KeyboardInterrupt, EOFError):
            print()
            raise typer.Exit(0)


def _joined_runtime(row: Any) -> str:
    """The runtime an open session is joined on (`joined_runtime`), or
    ``""`` to resume it as a paused one. What a terminal cannot join, and
    the runtimes that cannot be listed, are said in a sentence and the exit.
    """
    from agent_runtimes.agent.launch import running_runtimes
    from agent_runtimes.agent.paused import RunsElsewhere, joined_runtime

    try:
        return joined_runtime(row, running_runtimes)
    except RunsElsewhere as elsewhere:
        print(f"{GREEN_DARK}[ERROR]{RESET} {elsewhere}", file=sys.stderr)
        raise typer.Exit(1)
    except Exception as refused:  # noqa: BLE001 - said, and nothing launched
        print(
            f"{GREEN_DARK}[ERROR]{RESET} Session {row.uid} is open, and your runtimes on "
            f"Datalayer could not be listed to join it ({str(refused)[:160]}): nothing was launched.",
            file=sys.stderr,
        )
        raise typer.Exit(1)


def _paused_runtime(row: Any) -> str:
    """The runtime a paused session paused with (`paused_runtime`), to be
    resumed and the session gone on with there, or ``""`` to resume it on a
    new runtime. The runtimes that cannot be listed are said in a sentence
    and the exit.
    """
    from agent_runtimes.agent.launch import running_runtimes
    from agent_runtimes.agent.paused import paused_runtime

    try:
        return paused_runtime(row, running_runtimes)
    except Exception as refused:  # noqa: BLE001 - said, and nothing launched
        print(
            f"{GREEN_DARK}[ERROR]{RESET} Session {row.uid} is paused, and your runtimes on "
            f"Datalayer could not be listed to resume it ({str(refused)[:160]}): nothing was launched.",
            file=sys.stderr,
        )
        raise typer.Exit(1)


def _runtime_of_agent(agent_uid: str) -> str:
    """The runtime the Operator records an agent on (`runtime_of_agent`), or
    ``""``. The runtimes that cannot be listed are said in a sentence and the
    exit.
    """
    from agent_runtimes.agent.launch import runtime_of_agent

    try:
        return runtime_of_agent(agent_uid)
    except Exception as refused:  # noqa: BLE001 - said, and nothing launched
        print(
            f"{GREEN_DARK}[ERROR]{RESET} Your runtimes on Datalayer could not be listed "
            f"to find agent {agent_uid} ({str(refused)[:160]}): nothing was launched.",
            file=sys.stderr,
        )
        raise typer.Exit(1)


def _session_runtime(row: Any) -> str:
    """The runtime a session on Datalayer is gone on with on: the one it is
    open on (joined, `_joined_runtime`), else the one it paused with (resumed
    first, `_paused_runtime`); ``""`` to resume it on a new runtime.
    """
    return _joined_runtime(row) or _paused_runtime(row)


@dataclass(frozen=True)
class AgentNamed:
    """The agent `--connect <agent-ulid>` names, for a new session on it:
    started on this machine (``agent_id``), reached on the runtime that runs
    it on Datalayer (``runtime``), or deployed (``slug``), the caller's or
    shared with them: chatted with as itself (`commands.ask.converse`), never
    as the agent its runtime started with.
    """

    agent_uid: str
    agent_id: Optional[str] = None
    runtime: str = ""
    slug: str = ""
    #: Where a deployed agent shared with the caller is reached: its runtime's
    #: address, as ai-agents names it. At its own address unsaid.
    base: str = ""


def _named_session(launch: Any) -> Optional[str]:
    """Ask the name of the new session on a running agent, and open it under
    that name: its ULID. ``None`` when it is given none: the first message
    opens it.
    """
    from agent_runtimes.commands.sessions import SessionsRefused, _run, runtime_place

    from .always_on import ask_session_name

    name = ask_session_name()
    if not name or not launch.agent_uid:
        return None
    try:
        opened = _run(
            runtime_place(
                launch.ingress_base, launch.agent_uid, launch.relay.token
            ).open(name=name)
        )
    except SessionsRefused as refused:
        print(f"{GREEN_DARK}[ERROR]{RESET} {refused}", file=sys.stderr)
        launch.relay.stop()
        raise typer.Exit(1) from None
    return str(opened.get("session_uid") or opened.get("uid") or "") or None


def _chat_deployed(
    address: str,
    *,
    base: str = "",
    prompts: Sequence[str] = (),
    output: Optional[str] = None,
    welcomed: bool = False,
) -> NoReturn:
    """Chat with a deployed agent in a new session, under the welcome (drawn
    here unless the `agent` this one goes on from drew it), and exit.
    """
    from agent_runtimes.commands.ask import converse

    from .welcome import stop_waiting

    stop_waiting()
    if not prompts and not welcomed:
        from .tux import CliTux

        CliTux(
            agent_url="http://127.0.0.1:0/api/v1/ag-ui/chat/",
            server_url="http://127.0.0.1:0",
            agent_id=DEFAULT_RUNTIME_AGENT_NAME,
            output=output,
        ).show_welcome()
    raise typer.Exit(converse(address, base=base, prompts=prompts, output=output))


def _agent_named(uid: str) -> AgentNamed:
    """The agent of this ULID, for a new session: `--connect <agent-ulid>`.

    `--connect <agent-ulid>:<session-ulid>` connects to an open session; the
    agent's ULID alone opens a new one on it, where it runs. On Datalayer it is
    reached on the runtime one of its open sessions runs on; paused, it is
    brought back with one of its sessions (`--resume`), which the refusal
    names. Every refusal is one sentence and the exit.
    """
    from agent_runtimes.commands.sessions import _token, deployed_slug, every_session
    from agent_runtimes.sessions.agents import local_agent_uids

    wanted = uid.strip().upper()
    for spec_id, agent_uid in local_agent_uids().items():
        if agent_uid.upper() == wanted:
            return AgentNamed(agent_uid=wanted, agent_id=spec_id)
    token = _token()
    slug = deployed_slug(token, wanted) if token else ""
    if slug:
        return AgentNamed(agent_uid=wanted, slug=slug)
    rows = (
        [
            row
            for row in every_session(token)
            if row.agent_uid.upper() == wanted and row.state != "ended"
        ]
        if token
        else []
    )
    for row in rows:
        if row.state == "open":
            runtime = _joined_runtime(row)
            if runtime:
                return AgentNamed(agent_uid=wanted, runtime=runtime)
    if token and not rows:
        # An agent with no session yet (a runtime reconnected to and left
        # before its first message): found on the runtime the Operator
        # records it on.
        runtime = _runtime_of_agent(wanted)
        if runtime:
            return AgentNamed(agent_uid=wanted, runtime=runtime)
    if rows:
        print(
            f"{GREEN_DARK}[ERROR]{RESET} Agent {wanted} is paused: "
            f"`agent --resume {rows[0].session_address}` brings it back with that session.",
            file=sys.stderr,
        )
        raise typer.Exit(1)
    from agent_runtimes.commands.sessions import (
        SessionsRefused,
        deployed_not_running,
        shared_agent_base,
    )

    deployed = deployed_not_running(token, wanted)
    if deployed:
        # Deployed, and no runtime runs it: said with the command that starts it.
        print(f"{GREEN_DARK}[ERROR]{RESET} {deployed}", file=sys.stderr)
        raise typer.Exit(1)
    if token:
        # Somebody else's, shared with the caller: reached where its owner runs it.
        try:
            base, slug = shared_agent_base(token, wanted)
        except SessionsRefused as refused:
            print(f"{GREEN_DARK}[ERROR]{RESET} {refused}", file=sys.stderr)
            raise typer.Exit(1) from None
        if slug:
            return AgentNamed(agent_uid=wanted, slug=slug, base=base)
    print(
        f"{GREEN_DARK}[ERROR]{RESET} There is no agent {wanted} on this machine"
        + (
            " or on Datalayer"
            if token
            else "; not signed in, those on Datalayer are not read"
        )
        + ". `agent --connect <agent-ulid>:<session-ulid>` connects to an open session, "
        "`agent --resume <agent-ulid>:<session-ulid>` brings back a paused one: "
        "`agent sessions` lists yours.",
        file=sys.stderr,
    )
    raise typer.Exit(1)


def _local_start(*, query: bool) -> Optional[str]:
    """The agentspec started on this machine when none is named: asked, the
    default (`agent specs set-default`, else the shipped one) or a pick among
    the agentspecs (``None``: the list is shown next); nobody to ask, or a
    query, the default when one is set, else the list.
    """
    from agent_runtimes.agent.launch import (
        LAUNCH_DEFAULT,
        choose_start,
        default_agent_label,
        default_agentspec,
        default_agentspec_is_set,
        interactive,
    )

    default = default_agentspec()
    if query or not interactive():
        return default if default_agentspec_is_set() else None
    started = choose_start([], can_ask=True, default=default_agent_label(default))
    return default if started == LAUNCH_DEFAULT else None


def _join_shared(token: str, address: str, *, joins: bool) -> None:
    """Go on as `agent sessions join <address>` when the address names
    another person's session shared with the account signed in here; with
    ``joins`` off, say that command and exit. Nothing shared by that
    address: back to the caller, which says there is none.
    """
    from agent_runtimes.commands.sessions import (
        SessionsRefused,
        agent_program,
        shared_session_named,
    )

    try:
        shared = shared_session_named(token, address)
    except SessionsRefused as refused:
        print(f"{GREEN_DARK}[ERROR]{RESET} {refused}", file=sys.stderr)
        raise typer.Exit(1)
    if shared is None:
        return
    said = address.upper()
    if not joins:
        print(
            f"{GREEN_DARK}[ERROR]{RESET} Session {said} is another person's, shared with you: "
            f"`agent sessions join {said} --say <message>` posts in it.",
            file=sys.stderr,
        )
        raise typer.Exit(2)
    print(
        f"Session {said} is another person's, shared with you: joined, as `agent sessions join {said}`.",
        file=sys.stderr,
    )
    program = agent_program()
    os.execvp(program, [program, "sessions", "join", said])


def _join_own_on_shared(address: str, *, joins: bool) -> None:
    """Go on as `agent sessions join <address>` for one's own session of
    another person's deployment shared with one: the deployment's runtime
    holds it; with ``joins`` off, say that command and exit.
    """
    from agent_runtimes.commands.sessions import agent_program

    said = address.upper()
    if not joins:
        print(
            f"{GREEN_DARK}[ERROR]{RESET} Session {said} runs on an agent shared with you: "
            f"`agent sessions join {said} --say <message>` posts in it.",
            file=sys.stderr,
        )
        raise typer.Exit(2)
    print(
        f"Session {said} runs on an agent shared with you: joined, as `agent sessions join {said}`.",
        file=sys.stderr,
    )
    program = agent_program()
    os.execvp(program, [program, "sessions", "join", said])


def _session_named(
    uid: Optional[str],
    continue_last: bool,
    agent_id: Optional[str],
    *,
    local: bool,
    cloud: bool,
    welcomed: bool = False,
    offered: bool = False,
    joins: bool = True,
    go_on: str = "",
) -> Any:
    """The session `--connect <uid>` or `--resume <uid>` names, or the one
    `--continue` goes on with: the most recent that is not ended. `--resume`
    alone opens the picker. Every refusal is one sentence and the exit.

    ``go_on`` is the flag that named it, ``connect`` or ``resume``: an open
    session is connected to and a paused one resumed, so the other flag is
    refused (exit 2) with the command that goes on with it, read from the
    row in hand, with no request more.

    An address of another person's session shared with the account signed
    in here (the web app's command, copied while signed in as somebody
    else) is joined: this process goes on as `agent sessions join
    <address>`; with ``joins`` off (`--prompt`) the join is said instead.

    ``welcomed`` says the welcome is drawn above the picker, and ``offered``
    that the credits and the models are said there too: the `agent` a pick
    goes on as says neither again.
    """
    from agent_runtimes.agent.paused import (
        DEPLOYMENT_WHY_NOT,
        ON_DATALAYER,
        ON_THIS_MACHINE,
    )
    from agent_runtimes.agent.picker import why_not
    from agent_runtimes.commands.sessions import (
        SessionsRefused,
        _token,
        every_session,
        pick_or_start,
        sessions_named,
    )

    if uid is not None and not uid.strip():
        from agent_runtimes.commands.sessions import _run_loop

        pick_or_start(
            run=functools.partial(_run_loop, welcomed=welcomed, offered=offered)
        )
        raise typer.Exit(0)
    token = _token()
    if uid is not None:
        # Open or paused on Datalayer, the Operator says it; ended, the record.
        try:
            named = sessions_named(token, uid.strip())
        except SessionsRefused as refused:
            print(f"{GREEN_DARK}[ERROR]{RESET} {refused}", file=sys.stderr)
            raise typer.Exit(1)
        if not named and token:
            _join_shared(token, uid.strip(), joins=joins)
        if not named:
            print(
                f"{GREEN_DARK}[ERROR]{RESET} There is no session {uid} on this machine"
                + (
                    " or on Datalayer"
                    if token
                    else "; not signed in, those on Datalayer are not read"
                )
                + ": `agent sessions` lists yours"
                + (
                    "; another person's is joined with `agent sessions join <agent-ulid>:<session-ulid>` "
                    "by the account it is shared with, or the agent's owner."
                    if token
                    else "."
                ),
                file=sys.stderr,
            )
            raise typer.Exit(1)
        # Transferred, it is ended where it was and lives where it went.
        live = [row for row in named if row.state != "ended"]
        chosen = (live or named)[0]
    else:
        rows = every_session(token)
        place = ON_THIS_MACHINE if local else ON_DATALAYER if cloud else ""
        candidates = [
            row
            for row in rows
            if row.state != "ended"
            and row.resumable
            and (not place or row.where == place)
            and (
                not agent_id
                or agent_id
                in (row.agent, row.agentspec_uid, row.agentspec_uid[len("agent:") :])
            )
        ]
        if not candidates:
            print(
                f"{GREEN_DARK}[ERROR]{RESET} There is no session to continue"
                + (f" of {agent_id}" if agent_id else "")
                + ": `agent sessions` lists yours.",
                file=sys.stderr,
            )
            raise typer.Exit(1)
        chosen = candidates[0]
    _check_go_on(go_on, chosen)
    why = why_not("resume", chosen, signed_in=bool(token))
    if why and token and chosen.why_not == DEPLOYMENT_WHY_NOT:
        # One's own session of another person's deployment shared with one:
        # its runtime is theirs, running, so it is joined, never started here.
        _join_own_on_shared(chosen.session_address, joins=joins)
    if why:
        print(f"{GREEN_DARK}[ERROR]{RESET} {why}", file=sys.stderr)
        raise typer.Exit(1)
    return chosen


def _check_go_on(go_on: str, row: Any) -> None:
    """Refuse, in one sentence (exit 2), `--resume` on an open session and
    `--connect` on a paused one, naming the command that goes on with it.
    """
    from agent_runtimes.agent.paused import go_on_command

    address = row.session_address
    if go_on == "resume" and row.state == "open":
        said = f"Session {address} is open: `{go_on_command('open', address)}` connects to it."
    elif go_on == "connect" and row.state == "paused":
        said = f"Session {address} is paused: `{go_on_command('paused', address)}` brings it back."
    else:
        return
    print(f"{GREEN_DARK}[ERROR]{RESET} {said}", file=sys.stderr)
    raise typer.Exit(2)


def _prompt_session(
    uid: Optional[str],
    continue_last: bool,
    agent_id: Optional[str],
    *,
    local: bool,
    cloud: bool,
    runtime: Optional[str],
    go_on: str = "",
) -> tuple[Any, str]:
    """How ``--prompt`` goes on with the session ``--connect <uid>`` or
    ``--resume <uid>`` names (``go_on``), or
    the most recent one ``--continue`` finds: its plan, its agent started
    where it lives, and the runtime on Datalayer it is gone on with on (open
    there, joined; paused with it, resumed first: `_session_runtime`), or
    ``""`` for a new one. What ``--prompt`` cannot go on with is refused in one
    sentence (exit 2): ``--resume`` with no uid (the picker asks), and a
    deployed agent's session or a team run's seat (their agent or run is
    started by ``agent --connect <uid>`` or ``agent --resume <uid>`` without
    ``--prompt``; a person posts in a deployed agent's session with ``agent
    sessions join <address> --say``, which the sentence names).
    """
    from agent_runtimes.agent.paused import go_on_command, resume_plan

    if uid is not None and not uid.strip():
        _say(
            "--resume with --prompt needs the session: "
            "<agent-ulid>:<session-ulid>, which `agent sessions` lists."
        )
        raise typer.Exit(2)
    row = _session_named(
        uid,
        continue_last,
        agent_id,
        local=local,
        cloud=cloud,
        joins=False,
        go_on=go_on,
    )
    plan = resume_plan(row)
    if plan.team_run or plan.agentspec_uid:
        go_on = go_on_command(row.state, row.session_address)
        if plan.team_run:
            said = f"`{go_on}` without --prompt starts its run."
        else:
            # A deployed agent's: a person posts in it, as themselves, with a join.
            post = f'`agent sessions join {row.session_address} --say "…"`'
            said = (
                f"post in it with {post}, or open it with `{go_on}` without --prompt."
                if go_on.startswith("agent --connect")
                else f"resume it with `{go_on}` without --prompt, then post in it with {post}."
            )
        what = "a team run's seat" if plan.team_run else "a deployed agent's session"
        _say(
            f"Session {plan.uid} is {what}: --prompt goes on with a session of an agent "
            f"`agent` started itself only; {said}"
        )
        raise typer.Exit(2)
    if runtime and not plan.cloud:
        _say(
            f"Session {plan.uid} lives on this machine: drop --runtime, which attaches on Datalayer."
        )
        raise typer.Exit(2)
    return plan, (_session_runtime(row) if plan.cloud and not runtime else "")


def _asks_for_the_agent(
    agent_id: Optional[str], *, runtime: Optional[str], resumed: bool, query: bool
) -> bool:
    """Whether `agent` on Datalayer may ask which agentspec to launch.

    When none is named (``--spec``), nothing is attached to or resumed, no
    query is given and a person is at the terminal: the start then offers
    the default agentspec, when one is set, beside ``Launch a new agent``,
    which lists the agentspecs (`launch.choose_start`).

    Parameters
    ----------
    agent_id : Optional[str]
        The agentspec named with ``--spec``, if any.
    runtime : Optional[str]
        The runtime attached to with ``--runtime``, if any.
    resumed : bool
        A session is gone on with (``--resume``, ``--continue``).
    query : bool
        A query is given as arguments.

    Returns
    -------
    bool
        True when the picker is shown.
    """
    from agent_runtimes.agent.launch import interactive

    if agent_id or runtime or resumed or query:
        return False
    return interactive()


def _choose_where_at_start(*, local: bool, cloud: bool) -> str:
    """On this machine with ``--local``, on Datalayer otherwise: `agent`
    alone is the default agentspec in the cloud, nothing asked. Signed out,
    the cloud launch says so and offers this machine.
    """
    from agent_runtimes.agent.launch import where_of_agent

    try:
        return where_of_agent(local=local, cloud=cloud)
    except ValueError as error:
        print(f"{GREEN_DARK}[ERROR]{RESET} {error}", file=sys.stderr)
        raise typer.Exit(2)


def _preamble_file(output: Optional[str]) -> Any:
    """
    Where the start's lines go before the chat: standard output, but standard
    error with the ``json`` and ``yaml`` outputs, whose standard output
    carries the turns alone.

    Parameters
    ----------
    output : str or None
        The output format (``--output``), None for the terminal's default.

    Returns
    -------
    file
        ``sys.stdout`` or ``sys.stderr``, read now.
    """
    from .output import MACHINE_OUTPUTS

    return sys.stderr if output in MACHINE_OUTPUTS else sys.stdout


def _launch_on_datalayer(
    agent_id: Optional[str],
    *,
    environment: Optional[str],
    minutes: Optional[int],
    runtime: Optional[str] = None,
    pick_agent: Optional[Callable[[], str]] = None,
    output: Optional[str] = None,
    offered: bool = False,
    run_as: Optional[str] = None,
) -> Any:
    """A cloud runtime for the agent, or None to run it on this machine instead.

    ``offered`` says this `agent` goes on from another's pick, which said the
    credits and the models above (``--offered``): they are not said again, and
    the credits are not read again either when a runtime is named, which is
    reached and never launched.

    What Datalayer offers is read through the SDK and shown first — the
    credits left and the agents already running — then a running
    one is attached to (``runtime``, or chosen) or a new one is launched in
    an environment picked from the SDK's list, only those that can launch an
    agent selectable. The runtime's agent is ``agent_id`` (``--spec``), else
    the default agentspec, said in one line, else ``pick_agent``'s, asked only
    once a new agent is to be launched. Every refusal is one sentence and the
    exit.
    """
    from rich.console import Console

    from agent_runtimes.agent.launch import (
        CloudRefused,
        NotSignedIn,
        asking_quiets,
        interactive,
        launch_cloud,
        make_client,
        offer_lines,
        read_offer,
    )
    from agent_runtimes.agent.start_lists import GoOnWith
    from agent_runtimes.chat.activity import Activity
    from agent_runtimes.chat.welcome import stop_waiting

    # Standard error with json and yaml (`_preamble_file`).
    console = Console(file=_preamble_file(output))
    activity = Activity(console)
    # The start's own pulse, drawn under the welcome while the command line
    # was imported (`chat.welcome`), hands over to this one.
    stop_waiting()
    try:
        # Each wait pulses until what it waited for is printed, or a question
        # asked (`asking_quiets`).
        client, _ = make_client()
        if offered:
            activity.wait(
                f"Reaching {runtime}…"
                if runtime
                else "Looking for your running agents…"
            )
            offer = read_offer(client, credits=not runtime)
        else:
            activity.wait("Reading your credits…")
            offer = read_offer(client)
            activity.clear()
            # The welcome above ends with its own blank line: one line between.
            for line in offer_lines(offer):
                console.print(f"[dim]{line}[/dim]")
            console.print()
        activity.wait(
            "Looking for your running agents…"
            if not runtime
            else f"Reaching {runtime}…"
        )
        with asking_quiets(activity.clear):
            launch = launch_cloud(
                agent_id,
                environment=environment,
                minutes=minutes,
                runtime=runtime,
                offer=offer,
                pick_agent=pick_agent,
                run_as=run_as,
                # Each step pulses while it is under way, as the wait for an
                # answer does, and is checked once done (`chat.activity`).
                status=activity.step,
                note=activity.note,
            )
        activity.stop()
    except NotSignedIn:
        activity.stop(failed=True)
        console.print(
            "[yellow]Not signed in to Datalayer: run `datalayer sign in`, or set DATALAYER_API_KEY.[/yellow]"
        )
        if interactive():
            import questionary

            if questionary.confirm(
                "Run it on this machine instead?", default=True
            ).unsafe_ask():
                return None
        raise typer.Exit(1)
    except CloudRefused as refused:
        activity.stop(failed=True)
        console.print(f"[red]✗[/red] {refused}")
        raise typer.Exit(1)
    except GoOnWith as going:
        # A session or an agent picked at the start that its runtime does not
        # let the start reach itself: gone on with as `agent --connect` or
        # `agent --resume` does.
        from agent_runtimes.commands.sessions import _run_loop

        activity.stop()
        # The welcome, the credits and the models are above: not said twice.
        _run_loop(going.arguments, welcomed=True, offered=True)
        raise typer.Exit(0)
    # The agent's name leads; the runtime's uid is said once, dimmed, for
    # `agent runtimes pause`.
    if launch.unmetered:
        terms = "unmetered: no credits used, no time limit"
    elif launch.attached:
        terms = "billed until it is paused or its reservation ends"
    else:
        terms = f"at most {launch.credits:.2f} credits"
    if launch.attached:
        console.print(
            f"[green]●[/green] Back on [bold]{escape(launch.named)}[/bold] on Datalayer — "
            f"{launch.environment}, {launch.minutes} min left "
            f"[dim]({terms}) · {launch.runtime_name}[/dim]"
        )
    else:
        reserved = "" if launch.unmetered else f", reserved {launch.minutes} min"
        console.print(
            f"[green]●[/green] [bold]{escape(launch.named)}[/bold] is running on Datalayer — "
            f"{launch.environment}{reserved} "
            f"[dim]({terms}) · {launch.runtime_name}[/dim]"
        )
    return launch


def _say(message: str) -> None:
    """Say a status line on standard error, which ``--prompt`` keeps answers off."""
    print(message, file=sys.stderr, flush=True)


def _interrupted(signum: int, frame: Any) -> None:
    """Turn a termination into an interrupt, so that cleanup runs."""
    raise KeyboardInterrupt


async def _run_lines(tux: Any, lines: List[str]) -> int:
    """Run each line in the session, in order: the exit code.

    Parameters
    ----------
    tux : CliTux
        The session the lines run in.
    lines : list of str
        What ``--prompt`` gave, each run as if typed at the prompt.

    Returns
    -------
    int
        0 when every line ran, 1 at the first that errored (the rest are
        not run).
    """
    tux.running = True
    tux.scripted = True
    try:
        for number, line in enumerate(lines, 1):
            _say(f"[{number}/{len(lines)}] {line}")
            if not await tux.run_line(line):
                _say(f"Stopped at step {number} of {len(lines)}: {tux.last_error}")
                return 1
            if not tux.running:  # /exit
                break
        return 0
    finally:
        if tux._agui_client is not None:
            await tux._agui_client.disconnect()
            tux._agui_client = None


def _agent_setup(
    without_mcp_servers: bool, without_skills: Optional[List[str]]
) -> Optional[dict]:
    """How a cloud runtime's agent is configured, from the options; ``None`` as its spec says."""
    setup: dict = {}
    if without_mcp_servers:
        setup["without_mcp_servers"] = True
    if without_skills:
        setup["without_skills"] = list(without_skills)
    return setup or None


def run_prompts(
    prompts: List[str],
    *,
    agent_id: Optional[str],
    local: bool = False,
    cloud: bool = False,
    runtime: Optional[str] = None,
    environment: Optional[str] = None,
    minutes: Optional[int] = None,
    keep: bool = False,
    port: int = 0,
    codemode: bool = True,
    debug: bool = False,
    eggs: bool = False,
    agent_setup: Optional[dict] = None,
    resume: Optional[str] = None,
    output: Optional[str] = None,
    run_as: Optional[str] = None,
) -> int:
    """``agent --prompt``: launch the agent, run each line in one session, pause it.

    The session starts as interactive ``agent`` starts it — on this machine,
    or on Datalayer through `launch_cloud` — but asks nothing: every choice
    comes from the options or their defaults, and a choice that would need
    asking is refused in a sentence. Each prompt then runs through
    `CliTux.run_line`, as if typed: ``/command`` is that slash command,
    anything else a message whose answer is printed. The cloud runtime is
    paused at the end unless ``keep``, on an error or an interrupt too, and
    a local server is always stopped.

    Parameters
    ----------
    prompts : list of str
        The lines to run, in order.
    agent_id : str or None
        The agentspec (``-a``). Needed on this machine; on Datalayer it
        defaults to the person's default agentspec.
    local, cloud : bool
        Where the agent runs (``--local``, ``--cloud``); on Datalayer
        unless ``--local``.
    runtime : str or None
        A running Datalayer runtime to attach to (``--runtime``).
    environment : str or None
        The environment of a new cloud runtime (``--env``).
    minutes : int or None
        How long to reserve a new cloud runtime for (``--minutes``).
    keep : bool
        Leave the cloud agent running at the end (``--keep``).
    port : int
        The local server's port, 0 for any free one.
    codemode : bool
        Whether the local agent runs with codemode.
    debug : bool
        Whether the local server logs.
    eggs : bool
        Whether the Easter egg commands are registered.
    agent_setup : dict or None
        How a cloud runtime's agent is configured (``--no-mcp-servers``,
        ``--no-skills``).
    resume : str or None
        A session to go on with (``--resume <uid>``, ``--continue``): resumed
        first, as ``/resume <uid>`` would be, so the lines continue its
        conversation; a refused resume stops before any line runs.
    output : str or None
        How the answers are written (``--output``, `chat.output`): markdown,
        plain, json or yaml; markdown on a terminal, plain elsewhere.

    Returns
    -------
    int
        0 when every line ran; 1 when the launch was refused, the runtime did
        not start or answer, or a line errored; 2 when the options leave a
        choice that would need asking; 130 when interrupted.
    """
    from agent_runtimes.agent.launch import (
        CLOUD,
        CLOUD_AGENT_NAME,
        CloudRefused,
        NotSignedIn,
        finish_cloud,
        launch_cloud,
        where_of_agent,
    )

    global _subprocess_ref

    # This module's handlers kill the process outright; here an interrupt
    # must reach the cleanup below, which stops what is billed.
    previous = {sig: signal.getsignal(sig) for sig in (signal.SIGINT, signal.SIGTERM)}
    signal.signal(signal.SIGINT, signal.default_int_handler)
    signal.signal(signal.SIGTERM, _interrupted)
    cloud_launch = None
    try:
        if runtime and local:
            _say("--runtime attaches on Datalayer: drop --local.")
            return 2
        try:
            where = where_of_agent(local=local, cloud=cloud or bool(runtime))
        except ValueError as error:
            _say(str(error))
            return 2
        if run_as and (where != CLOUD or runtime or resume):
            _say(
                "--run-as is whom a new agent on Datalayer runs as: not for a local "
                "agent, a runtime or a session gone back to (`agent run-as <agent> "
                "<account>` moves an agent of yours)."
            )
            return 2
        if where == CLOUD:
            try:
                cloud_launch = launch_cloud(
                    agent_id,
                    environment=environment,
                    minutes=minutes,
                    runtime=runtime,
                    can_ask=False,
                    run_as=run_as,
                    status=_say,
                    note=_say,
                    agent_setup=agent_setup,
                )
            except NotSignedIn:
                _say(
                    "Not signed in to Datalayer: run `datalayer sign in`, or set DATALAYER_API_KEY."
                )
                return 1
            except (CloudRefused, RuntimeError, ValueError) as refused:
                _say(str(refused))
                return 1
            _say(
                f"{cloud_launch.named} is running on Datalayer ({cloud_launch.environment}, "
                + (
                    "unmetered"
                    if cloud_launch.unmetered
                    else f"{cloud_launch.minutes} min"
                )
                + f") · {cloud_launch.runtime_name}."
            )
            server_url = cloud_launch.server_url
            agent_name = CLOUD_AGENT_NAME
        else:
            if not agent_id:
                _say(
                    "Name the agent to run on this machine with -a <agentspec>: "
                    "--prompt asks nothing."
                )
                return 2
            _say(f"Starting {agent_id} on this machine…")
            process, actual_port = _start_agent_runtime_server(
                agent_id,
                port=port,
                transport=Transport.ag_ui,
                codemode=codemode,
                debug=debug,
            )
            _subprocess_ref = process
            if not _wait_for_server("127.0.0.1", actual_port, timeout=60.0):
                _say(f"The agent {agent_id} did not start on this machine.")
                return 1
            server_url = f"http://127.0.0.1:{actual_port}"
            agent_name = DEFAULT_RUNTIME_AGENT_NAME

        from agent_runtimes.agent.session import AgentRefused, conversation_url

        from .tux import CliTux

        # Each thread of the prompt is a session of its agent — recorded,
        # listed, paused and resumed.
        try:
            agent_url = conversation_url(
                server_url, agent_name, headers=runtime_headers()
            )
        except AgentRefused as refused:
            _say(str(refused))
            return 1
        tux = CliTux(
            agent_url=agent_url,
            server_url=server_url,
            agent_id=agent_name,
            eggs=eggs,
            jupyter_url=cloud_launch.jupyter_url if cloud_launch else None,
            where=cloud_launch.label if cloud_launch else None,
            cloud_runtime=cloud_launch.runtime_name if cloud_launch else None,
            output=output,
        )
        lines = ([f"/resume {resume}"] if resume else []) + list(prompts)
        return asyncio.run(_run_lines(tux, lines))
    except KeyboardInterrupt:
        _say("Interrupted.")
        return 130
    finally:
        # A second interrupt does not cut the cleanup short.
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        try:
            if cloud_launch is not None:
                finish_cloud(cloud_launch, keep=keep, can_ask=False, say=_say)
            _cleanup_subprocess()
        finally:
            for sig, handler in previous.items():
                signal.signal(sig, handler)


def _goodbye_on_interrupt(command: Any) -> Any:
    """Ctrl-C or Ctrl-Z anywhere in ``agent`` — a picker before the session
    starts included — stops the server and leaves with the goodbye; click
    would otherwise swallow the interrupt as "Aborted".
    """
    import functools

    @functools.wraps(command)
    def leave_kindly(*args: Any, **kwargs: Any) -> Any:
        try:
            return command(*args, **kwargs)
        except KeyboardInterrupt:
            _cleanup_subprocess()
            print_goodbye()
            raise typer.Exit(0)

    return leave_kindly


@app.callback(invoke_without_command=True)
@_goodbye_on_interrupt
def main_callback(
    ctx: typer.Context,
    query: Optional[List[str]] = typer.Argument(
        None,
        help="Query to send to the AI agent. If not provided, starts interactive mode.",
    ),
    agentspec_id: Optional[str] = typer.Option(
        None,
        "--spec",
        "-a",
        help="The agentspec to start, by its id; your default agentspec when omitted (`agent specs get-default`).",
    ),
    port: int = typer.Option(
        0,
        "--port",
        "-p",
        help="Port for the agent-runtimes server (0 = auto-select random free port)",
    ),
    matrix: bool = typer.Option(
        False, "--preamble-matrix", help="Play the Matrix rain under the welcome."
    ),
    gif: bool = typer.Option(
        False,
        "--preamble-gif",
        help="Play the black hole animation under the welcome.",
    ),
    debug: bool = typer.Option(
        False,
        "--debug",
        "-d",
        help="Debug mode: verbose logging, and each model call dumped (the context and the message sent, then the response) when the agent runs on this machine.",
    ),
    codemode_disabled: bool = typer.Option(
        False,
        "--no-codemode",
        help="Disable codemode (MCP tools as programmatic tools)",
    ),
    suggestions: Optional[str] = typer.Option(
        None,
        "--suggestions",
        "-s",
        help="Extra suggestions to add (comma-separated), e.g. 'Search for X,Summarize Y'",
    ),
    eggs: bool = typer.Option(False, "--eggs", help="Enable Easter egg commands"),
    local: bool = typer.Option(
        False,
        "--local",
        help="Run the agent on this machine; without it, on Datalayer.",
    ),
    cloud: bool = typer.Option(
        False,
        "--cloud",
        help="Run the agent on Datalayer, in a cloud runtime: what `agent` does unless --local.",
    ),
    environment: Optional[str] = typer.Option(
        None,
        "--env",
        "-e",
        help=(
            "The Datalayer environment of a new cloud runtime, without asking "
            "(with --cloud; default: the first that can launch an agent)."
        ),
    ),
    run_as: Optional[str] = typer.Option(
        None,
        "--run-as",
        metavar="ACCOUNT",
        help=(
            "The account a new agent on Datalayer runs as and is billed to: @me (the default), "
            "or an organization's or a team's handle you are a member of, whose policies then apply."
        ),
    ),
    minutes: Optional[int] = typer.Option(
        None,
        "--minutes",
        "-m",
        help="How long to reserve the cloud runtime for, in minutes (with --cloud).",
    ),
    keep: bool = typer.Option(
        False,
        "--keep",
        help="Leave the cloud agent running when the session ends (with --cloud).",
    ),
    without_mcp_servers: bool = typer.Option(
        False,
        "--no-mcp-servers",
        help=(
            "Configure the cloud agent with none of its MCP servers: "
            "their secrets are not asked for (with --cloud and --prompt)."
        ),
    ),
    without_skills: Optional[List[str]] = typer.Option(
        None,
        "--no-skills",
        help=(
            "Leave this skill of the agent out, by id, its secrets not asked for; "
            "repeat it for each (with --cloud and --prompt)."
        ),
    ),
    runtime: Optional[str] = typer.Option(
        None,
        "--runtime",
        # Not offered: `agent --connect <agent-ulid>` reaches an agent where it
        # runs. Kept for `agent connect <runtime url>`, which reaches a
        # runtime by its address.
        hidden=True,
    ),
    continue_last: bool = typer.Option(
        False,
        "--continue",
        "-c",
        help="Go on with your most recent session that is not ended, without asking: of the agent named with -a, on this machine with --local or on Datalayer with --cloud, when they are said.",
    ),
    connect: Optional[str] = typer.Option(
        None,
        "--connect",
        help=(
            "<agent-ulid>:<session-ulid> connects to that session, open now, where "
            "it runs (on this machine, or on Datalayer); <agent-ulid> opens a new "
            "session on that running agent."
        ),
    ),
    resume: Optional[str] = typer.Option(
        None,
        "--resume",
        help=(
            "<agent-ulid>:<session-ulid> brings back that paused session, where it "
            "lives (on this machine, or on Datalayer). With nothing: pick one, as "
            "`agent sessions` does."
        ),
    ),
    show_version: bool = typer.Option(
        False, "--version", "-v", help="Show version information"
    ),
    prompts: Optional[List[str]] = typer.Option(
        None,
        "--prompt",
        "-q",
        help=(
            "Run without interaction: launch the agent, run this line as if typed "
            "(a /slash command, else a message whose answer is printed), then stop. "
            "Repeat it for several lines, run in order in one session. Nothing is "
            "asked; exits non-zero when a line errors."
        ),
    ),
    harness: Optional[str] = typer.Option(
        None,
        "--harness",
        help=(
            "Run a harness of the catalogue (claude-code, codex, …) on this machine "
            "over ACP, in the directory you run from, with the platform's default policy and "
            "the record in the terminal; `agent harness` lists them."
        ),
    ),
    voice: bool = typer.Option(
        False,
        "--voice",
        help="Listen with this machine's microphone: Ctrl+T (or /voice) starts and stops, the words go on the prompt line (VO-15, needs agent-runtimes[voice]).",
    ),
    speak: bool = typer.Option(
        False,
        "--speak",
        help="Say the answers through this machine's speaker, by Datalayer's speech service (VO-15).",
    ),
    output: Optional[str] = typer.Option(
        None,
        "--output",
        "-o",
        help=(
            "How the answers are written, in the chat and with --prompt: markdown "
            "(drawn: tables, lists, code, the tools' displays; the default on a "
            "terminal), plain (the text as it comes; the default when not a "
            "terminal), json (each turn as one JSON object per line) or yaml "
            "(each turn as one YAML document). /output switches in a chat."
        ),
    ),
    welcomed: bool = typer.Option(
        False,
        "--welcomed",
        # Not offered: said by an `agent` that goes on with a pick as this
        # one, whose welcome is already on the screen.
        hidden=True,
    ),
    offered: bool = typer.Option(
        False,
        "--offered",
        # Not offered either: the credits and the models were said under it.
        hidden=True,
    ),
) -> None:
    """Agent Runtimes Chat assistant.

    Run without arguments to start interactive chat mode with slash commands.
    Provide a query as arguments for single-shot mode.

    Without --spec, the agent is your default agentspec
    (`agent specs get-default`) on Datalayer; with --local, the agent specs your
    keys allow are listed to pick one.

    Examples:

        agent                        # Your default agentspec, on Datalayer

        agent --local                # On this machine, the agent spec picked

        agent --spec crawler      # Use specific agent spec

        agent --prompt "What is Python?"      # One line, then stop

        agent -a crawler -q "Search for AI trends"  # One line, a named agent

        agent -a crawler             # On Datalayer: a cloud runtime, billed by the second

        agent --connect <agent-ulid>  # A new session on that running agent

        agent --connect <agent-ulid>:<session-ulid>  # Into that open session

        agent --resume <agent-ulid>:<session-ulid>   # Back to that paused session

        agent -a assistant --prompt "/models" --prompt "Hello"

        agent -a assistant -o json --prompt "List the open invoices"  # One JSON object per turn

    The agent runs on Datalayer unless --local says this machine; nothing is
    asked. `agent --resume` alone lists your sessions to go on with one.
    """
    # If a subcommand was invoked, don't run the default behavior
    if ctx.invoked_subcommand is not None:
        return

    _quiet_the_logs(debug)

    if output is not None:
        from .output import output_format

        try:
            output = output_format(output)
        except ValueError as refused:
            raise typer.BadParameter(str(refused), param_hint="--output")
        if query:
            raise typer.BadParameter(
                "--output writes the chat's answers and those of --prompt: "
                "give the line with --prompt.",
                param_hint="--output",
            )

    if show_version:
        _show_version()
        raise typer.Exit(0)

    # A harness runs on this machine, in this directory:
    # resolved here, before anything starts, so a refusal is a sentence in
    # this terminal rather than a runtime that never answers.
    if harness:
        if cloud or runtime or agentspec_id:
            raise typer.BadParameter(
                "--harness runs on this machine, in this directory: "
                "drop --cloud, --runtime and --spec."
            )
        try:
            _prepare_harness(harness)
        except ValueError as refused:
            print(f"{GREEN_DARK}[ERROR]{RESET} {refused}", file=sys.stderr)
            raise typer.Exit(1)
        local = True
        agentspec_id = harness

    # `--connect` goes on with what runs now, `--resume` with what is
    # paused: the flag is checked against the session's row once it is read
    # (`_check_go_on`), and an agent alone is only connected to.
    go_on = ""
    if connect is not None and resume is not None:
        print(
            f"{GREEN_DARK}[ERROR]{RESET} --connect and --resume both name a session: give one.",
            file=sys.stderr,
        )
        raise typer.Exit(2)
    if resume and ":" not in resume:
        agent_said = resume.strip().upper()
        print(
            f"{GREEN_DARK}[ERROR]{RESET} --resume brings back a paused session, "
            f"<agent-ulid>:<session-ulid>: `agent --connect {agent_said}` opens a new session on agent {agent_said}.",
            file=sys.stderr,
        )
        raise typer.Exit(2)
    if resume:
        go_on = "resume"
    if connect is not None:
        go_on = "connect"
        resume = connect.strip()
        if not resume:
            print(
                f"{GREEN_DARK}[ERROR]{RESET} --connect needs <agent-ulid>:<session-ulid> or <agent-ulid>: "
                "`agent --resume` alone picks a session.",
                file=sys.stderr,
            )
            raise typer.Exit(2)
    agent_resumed = ""
    if go_on == "connect" and resume is not None and ":" not in resume:
        # An agent's ULID alone: a new session on it, where it runs.
        named_agent = _agent_named(resume)
        if named_agent.slug:
            # A deployed agent, the caller's or shared with them: a session of
            # theirs is opened on it, and chatted in here.
            _chat_deployed(
                named_agent.slug,
                base=named_agent.base,
                prompts=prompts or [],
                output=output,
                welcomed=welcomed,
            )
        resume, agent_resumed = None, named_agent.agent_uid
        if named_agent.runtime:
            runtime, cloud, local = named_agent.runtime, True, False
        else:
            agentspec_id, local, cloud = named_agent.agent_id, True, False

    if prompts:
        if query:
            raise typer.BadParameter(
                "Give the lines with --prompt only, not as arguments as well."
            )
        resumed: Optional[str] = None
        if resume is not None or continue_last:
            # The lines go on with the session named, where it lives.
            plan, reached = _prompt_session(
                resume,
                continue_last,
                agentspec_id,
                local=local,
                cloud=cloud,
                runtime=runtime,
                go_on=go_on,
            )
            resumed, agentspec_id = plan.uid, plan.agent
            cloud, local = plan.cloud, not plan.cloud
            if reached:
                # Its runtime's agent holds it: reached there, left as it is
                # (no agentspec set on it), nothing launched.
                runtime, agentspec_id = reached, None
        raise typer.Exit(
            run_prompts(
                prompts,
                agent_id=agentspec_id,
                local=local,
                cloud=cloud,
                runtime=runtime,
                environment=environment,
                minutes=minutes,
                keep=keep,
                port=port,
                codemode=not codemode_disabled,
                debug=debug,
                eggs=eggs,
                agent_setup=_agent_setup(without_mcp_servers, without_skills),
                resume=resumed,
                output=output,
                run_as=run_as,
            )
        )
    if without_mcp_servers or without_skills:
        raise typer.BadParameter(
            "--no-mcp-servers and --no-skills configure a cloud runtime "
            "with --prompt: give the lines with --prompt."
        )

    global _subprocess_ref

    # What plays under the welcome panel, once it is drawn.
    from .tux import CliTux

    CliTux.welcome_animations = tuple(
        name for name, asked in (("matrix", matrix), ("gif", gif)) if asked
    )

    extra_suggestions = (
        [s.strip() for s in suggestions.split(",") if s.strip()] if suggestions else []
    )

    if runtime and local:
        raise typer.BadParameter("--runtime attaches on Datalayer: drop --local.")
    cloud = cloud or bool(runtime)

    # Resolve agent spec: use provided ID or pick interactively
    agent_id = agentspec_id
    if not query:
        # The welcome and its preamble first, before anything is asked or
        # launched, whether the agentspec is named (--spec) or not: `agent
        # --spec X` opens as `agent` does.
        from .tux import CliTux

        if welcomed:
            # The welcome is above, drawn by the `agent` this one goes on
            # from: only what is new is said, once.
            from rich.console import Console as _Welcomed

            from .welcome import draw_gone_on, resumes, resuming_of

            draw_gone_on(
                _Welcomed(file=_preamble_file(output)),
                resuming_of(sys.argv[1:]),
                resumes(sys.argv[1:]),
            )
        preview_tux = CliTux(
            agent_url="http://127.0.0.1:0/api/v1/ag-ui/chat/",
            server_url="http://127.0.0.1:0",
            agent_id=DEFAULT_RUNTIME_AGENT_NAME,
            eggs=eggs,
            extra_suggestions=extra_suggestions,
            # With json and yaml, the welcome goes to standard error.
            output=output,
        )
        preview_tux.show_welcome()

    # Where it runs: on Datalayer with the default agentspec, unless
    # --local says this machine, where the agentspec is picked from the list
    # this machine's keys allow. The sessions to go on with are `agent --resume`'s.
    from agent_runtimes.agent.launch import CLOUD, CLOUD_AGENT_NAME

    resume_uid: Optional[str] = None
    paused: Any = None
    if query and (resume is not None or continue_last):
        print(
            f"{GREEN_DARK}[ERROR]{RESET} A message given as an argument starts a new conversation: "
            "to go on with a session, give it with --prompt "
            f'(`agent --{go_on or "connect"} <agent-ulid>:<session-ulid> --prompt "…"`).',
            file=sys.stderr,
        )
        raise typer.Exit(2)
    if resume is not None or continue_last:
        # A session named by its uid, or the most recent one: gone on with
        # where it lives, nobody asked.
        paused = _session_named(
            resume,
            continue_last,
            agent_id,
            local=local,
            cloud=cloud,
            # The welcome is drawn by now, above the picker `--resume` alone opens.
            welcomed=True,
            offered=offered,
            go_on=go_on,
        )
    joined = ""
    if paused is not None:
        # Under the welcome, which named the session by its address: what it is.
        from rich.console import Console as _Console

        from agent_runtimes.agent.paused import resume_plan

        from .welcome import say_session, stop_waiting

        stop_waiting()
        say_session(_Console(file=_preamble_file(output)), paused)

        plan = resume_plan(paused)
        # Open on a runtime that still runs it: joined there, nothing launched.
        joined = _joined_runtime(paused)
        if plan.team_run:
            # A seat of a team run: its run is let go on, and each
            # seat's session with it; nothing is started here.
            from agent_runtimes.agent.paused import (
                TeamResumeUnavailable,
                resume_team_run,
            )

            try:
                raise typer.Exit(resume_team_run(plan.team_run))
            except TeamResumeUnavailable as unavailable:
                print(f"{GREEN_DARK}[ERROR]{RESET} {unavailable}", file=sys.stderr)
                raise typer.Exit(1)
        if plan.agentspec_uid:
            # An agent's session: its agent is started, as
            # `agent specs run` starts it, and the session resumed on it.
            from agent_runtimes.commands.agentspecs import (
                ResumeRefused,
                resume_agent_session,
            )

            try:
                resume_agent_session(
                    plan.agentspec_uid,
                    plan.uid,
                    cloud=plan.cloud,
                    deployment_uid=plan.deployment,
                    environment=environment,
                    minutes=minutes,
                    keep=keep,
                    runtime=joined,
                    output=output,
                )
            except ResumeRefused as refused:
                print(f"{GREEN_DARK}[ERROR]{RESET} {refused}", file=sys.stderr)
                raise typer.Exit(1)
            raise typer.Exit(0)
        resume_uid, agent_id = plan.uid, plan.agent
        cloud, local = plan.cloud, not plan.cloud
        # Open on a runtime, joined there; paused with one, that runtime is
        # resumed first: its agent holds the session, a new one would not.
        reached = joined or (_paused_runtime(paused) if plan.cloud else "")
        if reached:
            # Its runtime's agent is left as it is: no agentspec is set on it.
            runtime, agent_id = reached, None

    where = _choose_where_at_start(local=local, cloud=cloud)
    if run_as and (where != CLOUD or resume_uid or runtime):
        raise typer.BadParameter(
            "--run-as is whom a new agent on Datalayer runs as: not for a local "
            "agent, a runtime or a session gone back to (`agent run-as <agent> "
            "<account>` moves an agent of yours).",
            param_hint="--run-as",
        )
    pick_agent: Optional[Callable[[], str]] = None
    if agent_id is None and not runtime and paused is None:
        if where == CLOUD:
            # On Datalayer the agents to go back to are asked first, of any
            # agentspec, with the default offered and a new one; only for a
            # new one are the agentspecs listed (`launch.choose_start`).
            if _asks_for_the_agent(
                agent_id, runtime=runtime, resumed=False, query=bool(query)
            ):
                pick_agent = functools.partial(_pick_agentspec_interactive, cloud=True)
        else:
            agent_id = _local_start(query=bool(query))
    cloud_launch = None
    if where == CLOUD:
        cloud_launch = _launch_on_datalayer(
            agent_id,
            environment=environment,
            minutes=minutes,
            runtime=runtime,
            pick_agent=pick_agent,
            output=output,
            offered=offered,
            run_as=run_as,
        )
        if cloud_launch is None:
            where = "local"
        else:
            # Joined for the open session it runs (named, or picked at the
            # start: `launch_cloud` says so): left running at the end.
            cloud_launch.joined = cloud_launch.joined or bool(joined)
            if cloud_launch.session and resume_uid is None:
                # A session picked at the start: gone on with, as --connect
                # or --resume does.
                resume_uid = cloud_launch.session
            if agent_resumed:
                cloud_launch.agent_uid = agent_resumed
            if cloud_launch.attached and resume_uid is None and not query:
                resume_uid = _named_session(cloud_launch)
            # A runtime gone back to may not say its agentspec: its agent is `default`.
            agent_id = cloud_launch.agent_spec_id or agent_id or CLOUD_AGENT_NAME
    if cloud_launch is None and agent_id is None:
        agent_id = _pick_agentspec_interactive()
    runtime_agent_name = (
        CLOUD_AGENT_NAME if cloud_launch else DEFAULT_RUNTIME_AGENT_NAME
    )

    try:
        if query:
            # Check if user typed "version" as a query - treat as version command
            query_str = " ".join(query)
            if query_str.strip().lower() == "version":
                _show_version()
                raise typer.Exit(0)

            # Non-interactive mode, on Datalayer: the query through the relay,
            # then the runtime paused unless it is kept running.
            if cloud_launch is not None:
                from agent_runtimes.agent.launch import finish_cloud

                try:
                    output = asyncio.run(
                        _run_single_query_ag_ui(cloud_launch.agent_url, query_str)
                    )
                    print(output)
                finally:
                    finish_cloud(cloud_launch, keep=keep, can_ask=False)
            # Non-interactive mode: start agent-runtimes server and run query
            elif agent_id:
                print(f"{GRAY}Starting agent-runtimes server with {agent_id}...{RESET}")
                process, actual_port = _start_agent_runtime_server(
                    agent_id,
                    port=port,
                    transport=Transport.ag_ui,
                    codemode=not codemode_disabled,
                    debug=debug,
                )
                _subprocess_ref = process  # Register for cleanup

                # Wait for server to be ready
                if not _wait_for_server("127.0.0.1", actual_port, timeout=30.0):
                    print(
                        f"{GREEN_DARK}[ERROR]{RESET} Server failed to start",
                        file=sys.stderr,
                    )
                    _cleanup_subprocess()
                    raise typer.Exit(1)

                # Display startup info
                startup_info = _fetch_startup_info("127.0.0.1", actual_port)
                print(_format_startup_info("127.0.0.1", actual_port, startup_info))
                print()

                # Connect to the agent and run the query
                url = f"http://127.0.0.1:{actual_port}/api/v1/ag-ui/{DEFAULT_RUNTIME_AGENT_NAME}/"
                try:
                    output = asyncio.run(_run_single_query_ag_ui(url, query_str))
                    print(output)
                finally:
                    # Cleanup
                    _cleanup_subprocess()
            else:
                # Fall back to local agent
                output = asyncio.run(run_query_with_spinner(query_str))
                print(output)
        else:
            # Interactive mode: start server and launch TUX
            if agent_id:
                from rich.console import Console

                from .tux import CliTux

                # Show the unified Agent banner immediately before startup.
                preview_tux = CliTux(
                    agent_url="http://127.0.0.1:0/api/v1/ag-ui/chat/",
                    server_url="http://127.0.0.1:0",
                    agent_id=DEFAULT_RUNTIME_AGENT_NAME,
                    eggs=eggs,
                    extra_suggestions=extra_suggestions,
                    output=output,
                )
                preview_tux.show_welcome()

                if cloud_launch is not None:
                    # The relay is this machine's address for the cloud runtime.
                    actual_port = cloud_launch.port
                else:
                    # Show starting message with spinner
                    console = Console(file=_preamble_file(output))
                    with spinning("Starting agent…", console) as live:
                        process, actual_port = _start_agent_runtime_server(
                            agent_id,
                            port=port,
                            transport=Transport.ag_ui,
                            codemode=not codemode_disabled,
                            debug=debug,
                        )
                        _subprocess_ref = process  # Register for cleanup

                        # Update status while waiting with more visible styling
                        live.update(
                            Spin(
                                f"Waiting for agent '{agent_id}' on port {actual_port}…",
                            )
                        )

                        # Show available model IDs on one line while the runtime starts.
                        _available_model_ids, _, _ = _available_model_ids_by_env()
                        _available_models_line = (
                            ", ".join(sorted(_available_model_ids))
                            if _available_model_ids
                            else "none"
                        )
                        console.print(
                            f"[dim]Available model IDs: {_available_models_line}[/dim]"
                        )

                        # Wait for server to be ready
                        if not _wait_for_server("127.0.0.1", actual_port, timeout=60.0):
                            live.stop()
                            print(
                                f"{GREEN_DARK}[ERROR]{RESET} Server failed to start",
                                file=sys.stderr,
                            )
                            _cleanup_subprocess()
                            raise typer.Exit(1)

                        live.update(Spin("Agent ready!"))

                # Display startup info
                startup_info = _fetch_startup_info("127.0.0.1", actual_port)
                print(
                    _format_startup_info(
                        "127.0.0.1",
                        actual_port,
                        startup_info,
                        where=cloud_launch.label if cloud_launch else None,
                    ),
                    file=_preamble_file(output),
                )
                print(file=_preamble_file(output))

                # Confirmation message based on the selected agent spec.
                try:
                    from agent_runtimes.specs.agents import get_agent_spec

                    _spec = get_agent_spec(agent_id)
                except Exception:
                    _spec = None
                _agent_label = _spec.name if _spec and _spec.name else agent_id
                _agent_emoji = (
                    str(getattr(_spec, "emoji", "") or "").strip() if _spec else ""
                )
                _agent_prefix = f"{_agent_emoji}  " if _agent_emoji else ""
                _ready_line = ""
                if _spec and _spec.description:
                    _desc_line = _spec.description.strip().split("\n")[0]
                    if len(_desc_line) > 90:
                        _desc_line = _desc_line[:87].rstrip() + "..."
                    _ready_line = f" - {_desc_line}"

                # Capability summary appended to the same confirmation line.
                # Prefer the ACTUAL running state reported by /health/startup
                # (mcp servers / skills started via CLI flags or catalog are not
                # in the static spec), falling back to the spec when unavailable.
                _agent_info = (startup_info or {}).get("agent", {}) or {}
                _sandbox_info = (startup_info or {}).get("sandbox", {}) or {}

                _mcp_list = _agent_info.get("mcp_servers")
                if _mcp_list is None and _spec is not None:
                    _mcp_list = [
                        getattr(m, "id", m)
                        for m in (getattr(_spec, "mcp_servers", []) or [])
                    ]
                _mcp_count = len(_mcp_list or [])

                _skill_list = _agent_info.get("skills")
                if _skill_list is None and _spec is not None:
                    _skill_list = list(getattr(_spec, "skills", []) or [])
                _skill_count = len(_skill_list or [])

                _sandbox_variant = _sandbox_info.get("variant")
                if not _sandbox_variant and _spec is not None:
                    _sandbox_variant = getattr(_spec, "sandbox_variant", None)

                _codemode_on = bool(_agent_info.get("codemode"))
                if not _codemode_on and _spec is not None:
                    _codemode = getattr(_spec, "codemode", None)
                    _codemode_on = bool(
                        _codemode.get("enabled")
                        if isinstance(_codemode, dict)
                        else _codemode
                    )

                _summary_parts: list[str] = [
                    f"{_mcp_count} MCP server{'s' if _mcp_count != 1 else ''}"
                ]
                if _skill_count:
                    _summary_parts.append(
                        f"{_skill_count} skill{'s' if _skill_count != 1 else ''}"
                    )
                if str(_sandbox_variant or "").lower() == "jupyter-server":
                    _summary_parts.append("Jupyter Code Sandbox")
                if _codemode_on and not codemode_disabled:
                    _summary_parts.append("Codemode")
                _summary_line = (
                    f" {GRAY}({' • '.join(_summary_parts)}){RESET}"
                    if _summary_parts
                    else ""
                )
                startup_message = (
                    f"{GREEN_MEDIUM}●{RESET} {BOLD}{WHITE}Agent {RESET}{GREEN_LIGHT}{_agent_prefix}{_agent_label}{RESET}"
                    f"{BOLD}{WHITE} is started and ready{RESET}"
                    f"{GRAY}{_ready_line}{RESET}"
                    f"{_summary_line}"
                )

                # The Jupyter server for /jupyter, /notebook and /document,
                # as the browser reaches it.
                jupyter_url = None
                if cloud_launch is not None:
                    # The runtime's ingress and its own token: what the runtime
                    # reports for its sandbox is the pod's local address.
                    jupyter_url = cloud_launch.jupyter_url
                elif startup_info:
                    sandbox_info = startup_info.get("sandbox", {})
                    jupyter_url = sandbox_info.get("jupyter_url")
                    if not jupyter_url:
                        jh = sandbox_info.get("jupyter_host")
                        jp = sandbox_info.get("jupyter_port")
                        if jh and jp:
                            jupyter_url = f"http://{jh}:{jp}"
                    # Append token as query param so the browser can authenticate
                    if jupyter_url:
                        jupyter_token = sandbox_info.get("jupyter_token")
                        if jupyter_token:
                            jupyter_url = f"{jupyter_url}?token={jupyter_token}"

                from agent_runtimes.agent.session import conversation_url

                server_url = f"http://127.0.0.1:{actual_port}"
                # Each thread of the prompt is a session of its agent —
                # recorded, listed, paused and resumed.
                url = conversation_url(
                    server_url, runtime_agent_name, headers=runtime_headers()
                )

                try:
                    # Use Rich-based TUX
                    from .tux import run_tux

                    asyncio.run(
                        run_tux(
                            url,
                            server_url,
                            agent_id=runtime_agent_name,
                            eggs=eggs,
                            jupyter_url=jupyter_url,
                            extra_suggestions=extra_suggestions,
                            startup_message=startup_message,
                            where=cloud_launch.label if cloud_launch else None,
                            cloud_runtime=cloud_launch.runtime_name
                            if cloud_launch
                            else None,
                            voice=voice,
                            speak=speak,
                            resume=resume_uid,
                            output=output,
                        )
                    )
                finally:
                    if cloud_launch is not None:
                        from agent_runtimes.agent.launch import finish_cloud

                        finish_cloud(cloud_launch, keep=keep)
                    else:
                        _cleanup_subprocess_with_spinner()
            else:
                # Fall back to local agent
                embedded_agent().to_cli_sync(prog_name="agent")

    except typer.Exit:
        _cleanup_subprocess()
        raise
    except KeyboardInterrupt:
        _cleanup_subprocess()
        print_goodbye()
        raise typer.Exit(0)
    except Exception as e:
        _cleanup_subprocess()
        print(f"{GREEN_DARK}[ERROR]{RESET} {e}", file=sys.stderr)
        raise typer.Exit(1)


async def _run_single_query_acp(url: str, query: str) -> str:
    """Run a single query against the remote agent via ACP (WebSocket).

    Args:
        url: WebSocket URL of the agent
        query: Query to send

    Returns:
        Response text from the agent
    """
    from agent_runtimes.transports.clients import ACPClient

    spinner = Spinner("Thinking")

    try:
        async with ACPClient(url) as client:
            spinner.start()

            response_text = ""
            async for event in client.run(query, stream=True):
                event_type = event.get("type", "")

                if event_type == "text_delta":
                    if spinner.spinner_active:
                        spinner.stop()
                    content = event.get("content", "")
                    response_text += content

                elif event_type == "completed":
                    break

            spinner.stop()
            return response_text

    except Exception as e:
        spinner.stop()
        raise e


async def _run_single_query_ag_ui(url: str, query: str) -> str:
    """Run a single query against the remote agent via AG-UI (HTTP/SSE).

    Args:
        url: HTTP URL of the agent
        query: Query to send

    Returns:
        Response text from the agent
    """
    from ag_ui.core import EventType

    from agent_runtimes.transports.clients import AGUIClient

    spinner = Spinner("Thinking")

    try:
        async with AGUIClient(url) as client:
            spinner.start()

            response_text = ""
            async for event in client.run(query):
                if event.type == EventType.TEXT_MESSAGE_CONTENT:
                    if spinner.spinner_active:
                        spinner.stop()
                    content = event.delta or ""
                    response_text += content

                elif event.type == EventType.RUN_FINISHED:
                    break

                elif event.type == EventType.RUN_ERROR:
                    raise Exception(event.error or "Unknown error")

            spinner.stop()
            return response_text

    except Exception as e:
        spinner.stop()
        raise e


def connect(
    url: str = typer.Argument(
        ..., help="URL of the agent server (WebSocket for ACP, HTTP for AG-UI)"
    ),
    transport: Transport = typer.Option(
        Transport.ag_ui,
        "--transport",
        "-t",
        help="Transport protocol (ag-ui: HTTP/SSE, acp: WebSocket)",
    ),
    welcomed: bool = typer.Option(
        False,
        "--welcomed",
        # Not offered: said by an `agent` that goes on with a pick as this
        # one, whose welcome is already on the screen.
        hidden=True,
    ),
    offered: bool = typer.Option(
        False,
        "--offered",
        # Not offered either: the credits and the models were said under it.
        hidden=True,
    ),
) -> None:
    """Connect to a remote agent server.

    A Datalayer runtime's address (``…/agent-runtimes/<pool>/<uid>/…``, as
    ``agent`` prints it for an always-on runtime) goes back to that runtime as
    ``agent --runtime <uid>`` does: through a relay with your Datalayer token,
    with every slash command.

    An agent's own address (``https://<slug>.agent.datalayer.ai``) is a
    conversation with it as yourself, with your Datalayer key, when it is
    yours or shared with you; ``agent ask`` asks it one question.

    Examples:

        agent connect https://my-agent.agent.datalayer.ai

        agent connect http://localhost:8000/api/v1/ag-ui/my-agent/

        agent connect ws://localhost:8000/api/v1/acp/ws/my-agent -t acp

        agent connect https://run1.datalayer.run/agent-runtimes/ai-agents-pool/<uid>/api/v1/ag-ui/default/
    """
    from agent_runtimes.agent.launch import runtime_of_url
    from agent_runtimes.agents.hosted import slug_of_address

    if slug_of_address(url) is not None:
        if transport != Transport.ag_ui:
            raise typer.BadParameter(
                "An agent's address is asked over AG-UI: drop --transport."
            )
        _chat_deployed(url, welcomed=welcomed)
    on_datalayer = runtime_of_url(url)
    if on_datalayer is not None:
        if transport != Transport.ag_ui:
            raise typer.BadParameter(
                "A Datalayer runtime is reached over AG-UI: drop --transport."
            )
        said = (["--welcomed"] if welcomed else []) + (["--offered"] if offered else [])
        app(args=["--runtime", on_datalayer, *said])
        return
    try:
        # Imported only to learn whether the transports' dependencies are installed.
        from agent_runtimes.transports.clients import (  # noqa: F401
            ACPClient,
            AGUIClient,
        )
    except ImportError:
        print(
            f"{GREEN_DARK}[ERROR]{RESET} agent-runtimes package required: pip install agent-runtimes",
            file=sys.stderr,
        )
        raise typer.Exit(1)

    if transport == Transport.acp:
        print(f"{GREEN_MEDIUM}Connecting via ACP:{RESET} {url}")
        print()
        asyncio.run(_remote_chat_loop_acp(url))
    else:
        print(f"{GREEN_MEDIUM}Connecting via AG-UI:{RESET} {url}")
        print()
        asyncio.run(_remote_chat_loop_ag_ui(url))


async def _remote_chat_loop_acp(url: str) -> None:
    """Run the interactive chat loop with a remote ACP agent."""
    from agent_runtimes.transports.clients import ACPClient

    try:
        async with ACPClient(url) as client:
            agent_info = client.agent_info
            if agent_info:
                print(f"{GREEN_LIGHT}Connected to:{RESET} {agent_info.name}")
                if agent_info.description:
                    print(f"{GRAY}{agent_info.description}{RESET}")
            print()
            print(
                f"{GRAY}Type your message and press Enter. Type 'quit' or 'exit' to leave.{RESET}"
            )
            print()

            while True:
                try:
                    # Get user input
                    user_input = input(f"{GREEN_MEDIUM}You:{RESET} ").strip()

                    if not user_input:
                        continue

                    if user_input.lower() in ("quit", "exit", "q"):
                        print_goodbye()
                        break

                    # Show spinner while waiting
                    spinner = Spinner("Thinking")
                    spinner.start()

                    # Collect response
                    response_text = ""
                    async for event in client.run(user_input, stream=True):
                        event_type = event.get("type", "")

                        if event_type == "text_delta":
                            if spinner.spinner_active:
                                spinner.stop()
                            content = event.get("content", "")
                            response_text += content
                            print(content, end="", flush=True)

                        elif event_type == "completed":
                            break

                    spinner.stop()

                    # If we didn't get streaming text, print final output
                    if not response_text and "output" in event:
                        print(f"\n{GREEN_LIGHT}Agent:{RESET} {event.get('output', '')}")
                    else:
                        print()  # Newline after streamed response

                    print()

                except KeyboardInterrupt:
                    print_goodbye()
                    break

    except ConnectionRefusedError:
        print(f"{GREEN_DARK}[ERROR]{RESET} Could not connect to {url}", file=sys.stderr)
        print(f"{GRAY}Make sure the agent server is running.{RESET}", file=sys.stderr)
    except Exception as e:
        print(f"{GREEN_DARK}[ERROR]{RESET} Connection error: {e}", file=sys.stderr)


async def _remote_chat_loop_ag_ui(url: str) -> None:
    """Run the interactive chat loop with a remote AG-UI agent."""
    from ag_ui.core import EventType

    from agent_runtimes.transports.clients import AGUIClient

    try:
        async with AGUIClient(url) as client:
            print(f"{GREEN_LIGHT}Connected to AG-UI agent{RESET}")
            print()
            print(
                f"{GRAY}Type your message and press Enter. Type 'quit' or 'exit' to leave.{RESET}"
            )
            print()

            while True:
                try:
                    # Get user input
                    user_input = input(f"{GREEN_MEDIUM}You:{RESET} ").strip()

                    if not user_input:
                        continue

                    if user_input.lower() in ("quit", "exit", "q"):
                        print_goodbye()
                        break

                    # Show spinner while waiting
                    spinner = Spinner("Thinking")
                    spinner.start()

                    # Collect response
                    response_text = ""
                    async for event in client.run(user_input):
                        if event.type == EventType.TEXT_MESSAGE_CONTENT:
                            if spinner.spinner_active:
                                spinner.stop()
                            content = event.delta or ""
                            response_text += content
                            print(content, end="", flush=True)

                        elif event.type == EventType.RUN_FINISHED:
                            break

                        elif event.type == EventType.RUN_ERROR:
                            spinner.stop()
                            print(
                                f"\n{GREEN_DARK}[ERROR]{RESET} {event.error or 'Unknown error'}",
                                file=sys.stderr,
                            )
                            break

                    spinner.stop()

                    # Add newline after streamed response
                    if response_text:
                        print()

                    print()

                except KeyboardInterrupt:
                    print_goodbye()
                    break

    except ConnectionRefusedError:
        print(f"{GREEN_DARK}[ERROR]{RESET} Could not connect to {url}", file=sys.stderr)
        print(f"{GRAY}Make sure the agent server is running.{RESET}", file=sys.stderr)
    except Exception as e:
        print(f"{GREEN_DARK}[ERROR]{RESET} Connection error: {e}", file=sys.stderr)


def _prepare_harness(harness_id: str) -> None:
    """Resolve a catalogue harness for this machine, or refuse in a sentence.

    What the runtime would refuse at creation is refused here first, by the
    same functions (`agent_runtimes.adapters.acp_agent`), so the sentence
    reaches the terminal: the adapter not installed, a declared secret
    missing, no workspace. The workspace is the directory `agent` runs in.
    """
    import os

    from agent_runtimes.adapters.acp_agent import (
        WORKSPACE_VARIABLE,
        HarnessRefused,
        harness_environment,
        harness_workspace,
        launch_command,
    )

    spec = _offered_harness(harness_id)
    os.environ.setdefault(WORKSPACE_VARIABLE, os.getcwd())
    try:
        launch_command(spec)
        harness_environment(spec)
        harness_workspace()
    except HarnessRefused as refused:
        raise ValueError(str(refused)) from None
    os.environ["AGENT_RUNTIMES_HARNESS"] = harness_id


def _offered_harness(harness_id: str) -> Any:
    """The catalogue's spec of an offered harness, or a ``ValueError`` saying why not."""
    from agent_runtimes.specs.harnesses import HARNESS_CATALOGUE

    spec = HARNESS_CATALOGUE.get(harness_id)
    if spec is None:
        from agentspecs.harnesses import listed_refusal

        offered = sorted(h for h, s in HARNESS_CATALOGUE.items() if s.enabled)
        # The long tail is registered and not offered until drilled.
        raise ValueError(
            listed_refusal(harness_id)
            or f"There is no harness named {harness_id!r}: one of "
            f"{', '.join(offered)} (`agent harness`)."
        )
    if not spec.enabled:
        from agentspecs.harnesses import offered_refusal

        # Described, not offered: its own sentence, never a launch.
        raise ValueError(
            offered_refusal(harness_id)
            or f"The harness {harness_id!r} is not offered (`agent harness`)."
        )
    return spec


#: Each harness's emoji in `agent harness`; one not named here has the toolbox.
HARNESS_EMOJI = {
    "claude-code": "🟧",
    "codex": "📜",
    "opencode": "🔓",
    "pi": "🥧",
    "gemini-cli": "💎",
    "goose": "🦢",
    "openhands": "🙌",
    "fast-agent": "⚡",
    "custom": "🧩",
}
HARNESS_EMOJI_DEFAULT = "🧰"
#: The house colors (chat/tux.py): the name, the command, the labels.
_NAME = "bold rgb(26,188,156)"
_CODE = "rgb(46,204,113)"
_LABEL = "rgb(89,89,92)"
_OFFERED = "bold green"
_NOT_OFFERED = "bold yellow"


def _flag(on: bool, label: str) -> str:
    """A yes-or-no capability: a green tick, else a dim cross."""
    return f"[green]✓[/green] {label}" if on else f"[{_LABEL}]✗ {label}[/{_LABEL}]"


def _valued(label: str, value: object) -> str:
    """A capability with a value: the label dim, the value plain."""
    return f"[{_LABEL}]{label}[/{_LABEL}] {escape(str(value))}"


def harness(as_json: bool = False) -> None:
    """List the harnesses of the catalogue, each with its terms.

    A harness is a native agent — Claude Code, Codex, OpenCode, pi
    — or any program speaking the Agent Client Protocol, run with
    `agent --harness <id>` in the directory you run from. A harness the
    catalogue describes and does not offer is listed last, with why.
    With ``as_json``, the offered ones as ``GET /api/v1/harnesses`` answers
    them, for a program to read.
    """
    if as_json:
        import json

        from agent_runtimes.routes.harnesses import served_harnesses

        typer.echo(json.dumps({"harnesses": served_harnesses()}, indent=2))
        return
    from rich.console import Console

    from agent_runtimes.plugins.host import accepted, session_platform
    from agent_runtimes.plugins.points import HARNESSES

    console = Console(highlight=False, soft_wrap=True)

    def field(label: str, value: str) -> None:
        console.print(f"     [{_LABEL}]{label}:[/{_LABEL}] {value}")

    not_offered = []
    console.print()
    for contribution in accepted(session_platform(), HARNESSES):
        spec = contribution.value.spec
        if spec.acp is None or contribution.value.organization:
            continue
        if not spec.enabled:
            not_offered.append(spec)
            continue
        entry = spec.registered
        emoji = HARNESS_EMOJI.get(spec.id, HARNESS_EMOJI_DEFAULT)
        console.print(
            f"  {emoji} [{_NAME}]{escape(spec.name)}[/{_NAME}]  "
            f"[{_OFFERED}]offered[/{_OFFERED}]  "
            f"[{_CODE}]agent --harness {escape(spec.id)}[/{_CODE}]"
        )
        field("Adapter", escape(f"{entry.adapter} {entry.version}"))
        field("Credential", escape(str(entry.credential)))
        served = spec.terms.served_to_third_parties.replace("_", " ")
        tiers = (
            f" — {spec.terms.tier_restrictions}" if spec.terms.tier_restrictions else ""
        )
        field("Serving others", escape(f"{served}{tiers}"))
        field("Licence", escape(str(spec.terms.licence)))
        table = spec.capabilities
        dot = f" [{_LABEL}]·[/{_LABEL}] "
        field(
            "Capabilities",
            dot.join(
                [
                    _valued("resume", table.resume),
                    _valued("fork history", table.fork_history),
                    _valued("compaction", table.compaction),
                ]
            ),
        )
        field(
            "Supports",
            dot.join(
                [
                    _flag(table.interrupt, "interrupt"),
                    _flag(table.steering, "steering"),
                    _flag(table.images, "images"),
                ]
            ),
        )
        field(
            "Vendor session id",
            escape(str(spec.acp.native_session)),
        )
        field(
            "Runs unasked",
            f"{len(table.auto_run)} command families",
        )
        if contribution.plugin != f"agent-runtimes.harnesses.{spec.id}":
            field("Contributed by", escape(contribution.plugin))
        console.print()
    for spec in not_offered:
        emoji = HARNESS_EMOJI.get(spec.id, HARNESS_EMOJI_DEFAULT)
        console.print(
            f"  {emoji} [{_NAME}]{escape(spec.name)}[/{_NAME}]  "
            f"[{_NOT_OFFERED}]not offered[/{_NOT_OFFERED}]"
        )
        field("Why", escape(str(spec.unavailable_because)))
        console.print()


def harness_setup(harness_id: str) -> None:
    """Install a harness's adapter at the catalogue's pinned version.

    The adapter goes into the harness home (``~/.datalayer/harnesses/<id>@<version>``,
    ``agent_runtimes.adapters.acp_agent.harness_home``), with
    ``npm install --prefix`` — where `agent --harness <id>` and a local
    runtime launch it from, never fetched by ``npx -y`` at first run. One
    already there is said and left. A harness that is its own program, not
    an npm adapter, is looked for on the PATH.
    """
    import shutil

    from agent_shield.cli import install_adapter
    from agent_shield.config import harness_prefix
    from agent_shield.register import RegisterRefused
    from agent_shield.register import harness as registered_harness
    from rich.console import Console

    from agent_runtimes.adapters.acp_agent import harness_home, installed_bin
    from agent_runtimes.chat.activity import Activity

    console = Console(highlight=False, soft_wrap=True)

    def refuse(sentence: str) -> NoReturn:
        console.print(f"[red]{escape(sentence)}[/red]")
        raise typer.Exit(1)

    try:
        spec = _offered_harness(harness_id)
        entry = registered_harness(harness_id)
    except (ValueError, RegisterRefused) as refused:
        refuse(str(refused))
    emoji = HARNESS_EMOJI.get(spec.id, HARNESS_EMOJI_DEFAULT)
    console.print()
    console.print(
        f"  {emoji} [{_NAME}]{escape(spec.name)}[/{_NAME}]  "
        f"[{_LABEL}]{escape(f'{entry.adapter} {entry.version}')}[/{_LABEL}]"
    )
    package = entry.npm_package
    if package is None:
        found = shutil.which(entry.command)
        if found is None:
            refuse(
                f"{spec.name} is its own program, not an npm adapter: install "
                f"{entry.adapter} {entry.version} yourself, on the PATH."
            )
        console.print(f"     [{_LABEL}]On the PATH:[/{_LABEL}] {escape(str(found))}")
        console.print()
        return
    home = harness_home()
    prefix = harness_prefix(entry.id, entry.version, home)
    installed = installed_bin(spec, home=home)
    if installed is not None:
        console.print(
            f"     [{_LABEL}]Already installed:[/{_LABEL}] {escape(str(installed / entry.command))}"
        )
    else:
        if shutil.which("npm") is None:
            needs = f" {entry.node_requirement}" if entry.node_requirement else ""
            refuse(
                f"{spec.name}'s adapter is an npm package: install Node{needs} with npm "
                f"(nodejs.org), then run `agent harness setup {spec.id}` again."
            )
        activity = Activity(console)
        activity.step(f"Installing {package}@{entry.version} into {prefix}…")
        try:
            executable = install_adapter(entry, home)
        except RuntimeError as failed:
            activity.stop(failed=True)
            refuse(str(failed))
        activity.stop()
        if installed_bin(spec, home=home) is None:
            refuse(
                f"{package}@{entry.version} is installed at {executable}, and "
                f"{spec.name} does not launch from it."
            )
        console.print(f"     [{_LABEL}]Installed:[/{_LABEL}] {escape(str(executable))}")
    console.print(
        f"     [{_LABEL}]Run it:[/{_LABEL}] "
        f"[{_CODE}]agent --harness {escape(spec.id)}[/{_CODE}]"
    )
    console.print()


def main() -> None:
    """Main entry point for the Agent Runtimes interactive CLI assistant."""
    app()


if __name__ == "__main__":
    main()
