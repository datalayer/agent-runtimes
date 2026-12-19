# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""
Serve command for the Agent Runtimes CLI.

``agent serve [local:|cloud:]<spec>`` says where the agent is served, and
which:

- ``local:<spec>`` starts the agent-runtimes server on this machine hosting
  that agentspec; ``local:`` alone hosts no agent (the form every container
  uses: ``agent-runtimes serve local: --target ate``);
- ``cloud:<spec>`` launches a runtime on Datalayer with that agentspec, keeps
  it, and says its address;
- ``<spec>`` with no prefix is ``cloud:<spec>``; nothing at all is
  ``cloud:`` with your default agentspec (``agent specs get-default``).

`parse_place` reads the word, `serve_cloud` launches on Datalayer,
`serve_server` runs the local server.

Usage as library:
    from agent_runtimes.commands.serve import serve_server, LogLevel

    # Start server programmatically
    serve_server(host="0.0.0.0", port=8080, debug=True)

    # With agent from the library
    serve_server(agent_id="crawler", agent_name="my-crawler")

    # With automatic port finding
    serve_server(port=8000, find_free_port=True)
"""

import logging
import os
import socket
from dataclasses import dataclass
from enum import Enum
from typing import Callable, Optional

logger = logging.getLogger(__name__)


class LogLevel(str, Enum):
    """
    Log level options.
    """

    debug = "debug"
    info = "info"
    warning = "warning"
    error = "error"
    critical = "critical"


class Protocol(str, Enum):
    """
    Transport protocol options.
    """

    ag_ui = "ag-ui"
    vercel_ai = "vercel-ai"
    vercel_ai_jupyter = "vercel-ai-jupyter"
    a2a = "a2a"


class Target(str, Enum):
    """
    Where the server runs, when it answers a platform's own contract.
    """

    agentcore = "agentcore"
    kagent = "kagent"
    ate = "ate"


#: The prefix of a place on this machine.
LOCAL_PREFIX = "local:"

#: The prefix of a place on Datalayer.
CLOUD_PREFIX = "cloud:"


@dataclass(frozen=True)
class Place:
    """Where ``agent serve`` serves, and which agentspec: ``spec`` is
    ``""`` for a local server hosting no agent.
    """

    where: str  # "local" or "cloud"
    spec: str

    @property
    def local(self) -> bool:
        return self.where == "local"


def parse_place(word: Optional[str], default_spec: Callable[[], str]) -> Place:
    """The place of ``agent serve``'s one argument.

    ``local:<spec>`` and ``local:`` (no agent) are this machine;
    ``cloud:<spec>`` is Datalayer, ``cloud:`` alone and nothing at all
    with the default agentspec (``default_spec()``, asked only then); a
    word with no prefix is ``cloud:<word>``. Any other ``<prefix>:`` is
    refused (`ServeError`): an agentspec id has no colon.
    """
    said = (word or "").strip()
    if said.startswith(LOCAL_PREFIX):
        return Place("local", said[len(LOCAL_PREFIX) :].strip())
    if said.startswith(CLOUD_PREFIX):
        spec = said[len(CLOUD_PREFIX) :].strip()
        return Place("cloud", spec or default_spec())
    if ":" in said:
        raise ServeError(
            f"{said!r} is no place to serve: local:<spec>, local: (no agent), "
            "cloud:<spec>, or an agentspec id (on Datalayer)."
        )
    return Place("cloud", said or default_spec())


def serve_cloud(
    spec: str,
    *,
    environment: Optional[str] = None,
    minutes: Optional[int] = None,
    can_ask: Optional[bool] = None,
    say: Callable[[str], None] = print,
) -> object:
    """Launch a runtime on Datalayer serving ``spec``, keep it, and say how
    to reach it and stop it. The launch, as `CloudLaunch`.

    The launch goes through the Datalayer runtimes API, as ``agent --cloud``
    launches one (`launch_cloud`), never back to a running runtime. Once the
    Operator records what a runtime runs (its kind, ``agent``, and its
    agentspec), this is where the launch asks for a runtime of kind agent.

    Raises
    ------
    ServeError
        Signed out, or Datalayer refused the launch: the sentence to say.
    """
    from agent_runtimes.agent.launch import (
        CloudRefused,
        NotSignedIn,
        build_url,
        launch_cloud,
    )

    try:
        launch = launch_cloud(
            spec,
            reconnect=False,
            environment=environment,
            minutes=minutes,
            can_ask=can_ask,
            status=say,
            note=say,
        )
    except NotSignedIn:
        raise ServeError(
            "Not signed in to Datalayer: run `datalayer sign in`, or set "
            "DATALAYER_API_KEY; `agent serve local:<spec>` serves on this machine."
        ) from None
    except (CloudRefused, RuntimeError, ValueError) as refused:
        raise ServeError(str(refused)) from None
    # The relay was this process's way in while the runtime came up: the
    # runtime is kept, reached at its own address.
    launch.relay.stop()
    reserved = (
        "not billed, it runs until paused"
        if launch.unmetered
        else f"reserved {launch.minutes} min, at most {launch.credits:.2f} credits"
    )
    say(
        f"{spec} is served on Datalayer by runtime {launch.runtime_name} "
        f"({launch.environment}, {reserved})."
    )
    say(f"Its address: {build_url(launch)}")
    say(
        f"Chat with it: `agent --resume {launch.agent_uid}`."
        if launch.agent_uid
        else f"Chat with it: `agent connect {build_url(launch)}`."
    )
    say(f"Pause it: `agent runtimes pause {launch.runtime_name}`.")
    return launch


def is_port_free(host: str, port: int) -> bool:
    """
    Check if a port is available for binding.

    Args:
        host: Host address to check
        port: Port number to check

    Returns:
        True if port is free, False otherwise
    """
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((host, port))
            return True
    except OSError:
        return False


def find_free_port(host: str, start_port: int, max_attempts: int = 100) -> int:
    """
    Find a free port starting from the given port.

    Args:
        host: Host address to check
        start_port: Starting port number
        max_attempts: Maximum number of ports to try

    Returns:
        First available port found

    Raises:
        ServeError: If no free port found within max_attempts
    """
    for offset in range(max_attempts):
        port = start_port + offset
        if is_port_free(host, port):
            return port
    raise ServeError(
        f"Could not find a free port between {start_port} and {start_port + max_attempts - 1}"
    )


def find_random_free_port(
    host: str = "127.0.0.1",
    min_port: int = 10000,
    max_port: int = 65000,
    max_attempts: int = 20,
) -> int:
    """
    Find a random free port within the given range.

    Binds to port 0 to let the OS pick a free port, then validates it
    falls within the desired range.  Retries up to *max_attempts* times.

    Args:
        host: Host address to check.
        min_port: Minimum acceptable port (inclusive).
        max_port: Maximum acceptable port (inclusive).
        max_attempts: Number of attempts before giving up.

    Returns:
        A free port number.

    Raises:
        ServeError: If no free port could be found after *max_attempts*.
    """
    import secrets

    for _ in range(max_attempts):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                # Bind to a random port in the range
                port = min_port + secrets.randbelow(max_port - min_port + 1)
                sock.bind((host, port))
                return port
        except OSError:
            continue
    raise ServeError(
        f"Could not find a free port in range {min_port}-{max_port} "
        f"after {max_attempts} attempts"
    )


def parse_skills(value: Optional[str]) -> list[str]:
    """
    Parse comma-separated skills string into a list.
    """
    if not value:
        return []
    return [s.strip() for s in value.split(",") if s.strip()]


def parse_mcp_servers(value: Optional[str]) -> list[str]:
    """
    Parse comma-separated MCP server IDs string into a list.
    """
    if not value:
        return []
    return [s.strip() for s in value.split(",") if s.strip()]


class ServeError(Exception):
    """
    Error raised during serve command execution.
    """

    pass


def start_node_jupyter_server(host: str = "127.0.0.1") -> Optional["object"]:
    """Start a local Jupyter server for Agent Node mode.

    In Agent Node mode (e.g. the packaged Docker image), the ephemeral notebook
    and Lexical document editors need a real kernel/contents backend. This spawns
    a Jupyter server as a child process and exports ``AGENT_NODE_JUPYTER_URL`` /
    ``AGENT_NODE_JUPYTER_TOKEN`` so the node kernel proxy can reach it.

    If an external Jupyter server is already configured (via
    ``AGENT_NODE_JUPYTER_URL``), this is a no-op.

    Args:
        host: Host the agent-runtimes server binds to (used only for logging).

    Returns:
        The spawned ``subprocess.Popen`` handle, or ``None`` if no server was
        started (already configured, or Jupyter is not installed).
    """
    import atexit
    import secrets
    import subprocess
    import sys

    # Respect an externally provided Jupyter server.
    if (os.environ.get("AGENT_NODE_JUPYTER_URL") or "").strip():
        logger.info(
            "Agent Node: using externally configured Jupyter server "
            "(AGENT_NODE_JUPYTER_URL set); not starting a local one"
        )
        return None

    base_url = os.environ.get("AGENT_NODE_JUPYTER_BASE_URL", "/api/jupyter-server/")
    if not base_url.startswith("/"):
        base_url = "/" + base_url
    if not base_url.endswith("/"):
        base_url = base_url + "/"

    token = (os.environ.get("AGENT_NODE_JUPYTER_TOKEN") or "").strip()
    if not token:
        token = secrets.token_hex(32)

    root_dir = os.environ.get("AGENT_NODE_JUPYTER_ROOT") or os.getcwd()

    # Resolve a bindable port (default 8888, search forward if taken).
    try:
        desired_port = int(os.environ.get("AGENT_NODE_JUPYTER_PORT", "8888"))
    except ValueError:
        desired_port = 8888
    jupyter_host = os.environ.get("AGENT_NODE_JUPYTER_HOST", "127.0.0.1")
    if is_port_free(jupyter_host, desired_port):
        jupyter_port = desired_port
    else:
        jupyter_port = find_free_port(jupyter_host, desired_port)
        logger.info(
            f"Agent Node: Jupyter port {desired_port} in use, using {jupyter_port}"
        )

    def _command(port: int) -> list[str]:
        return [
            sys.executable,
            "-m",
            "jupyter",
            "server",
            f"--ServerApp.ip={jupyter_host}",
            f"--ServerApp.port={port}",
            # Bind this port or exit. Jupyter otherwise walks forward on its own
            # when the port is taken — and it was taken, in dev, by a second
            # server that started between our probe above and its bind — which
            # left the URL recorded below pointing at a server that was not
            # ours, holding a token it did not know. Every kernel call the
            # tunnel relayed came back 403 and the notebook stayed blank.
            "--ServerApp.port_retries=0",
            f"--ServerApp.base_url={base_url}",
            f"--IdentityProvider.token={token}",
            "--ServerApp.disable_check_xsrf=True",
            "--ServerApp.allow_origin=*",
            "--ServerApp.open_browser=False",
            f"--ServerApp.root_dir={root_dir}",
        ]

    def _listening(port: int, proc: "subprocess.Popen[bytes]") -> bool:
        """Wait for *our* process to own the port, or for it to give up."""
        import time

        deadline = time.monotonic() + 30.0
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                return False
            if not is_port_free(jupyter_host, port):
                return True
            time.sleep(0.2)
        return proc.poll() is None

    proc = None
    for attempt in range(5):
        try:
            proc = subprocess.Popen(_command(jupyter_port))  # noqa: S603
        except FileNotFoundError:
            logger.warning(
                "Agent Node: Jupyter is not installed; ephemeral notebook/document "
                "editors will not have a kernel backend"
            )
            return None
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Agent Node: failed to start Jupyter server: {exc}")
            return None
        if _listening(jupyter_port, proc):
            break
        # Lost the port to someone else between the probe and the bind: the
        # process has exited. Take the next free one and try again, so the URL
        # we record is the one the server we started actually answers on.
        logger.info(
            f"Agent Node: Jupyter could not bind port {jupyter_port}; trying the next"
        )
        jupyter_port = find_free_port(jupyter_host, jupyter_port + 1)
        proc = None
    if proc is None:
        logger.warning(
            "Agent Node: could not start a local Jupyter server on any port; "
            "ephemeral notebook/document editors will not have a kernel backend"
        )
        return None

    local_url = f"http://{jupyter_host}:{jupyter_port}{base_url.rstrip('/')}"
    os.environ["AGENT_NODE_JUPYTER_URL"] = local_url
    os.environ["AGENT_NODE_JUPYTER_TOKEN"] = token
    logger.info(f"Agent Node: started local Jupyter server at {local_url}")

    def _terminate() -> None:
        if proc.poll() is not None:
            return
        try:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
        except Exception:  # noqa: BLE001
            pass

    atexit.register(_terminate)
    return proc


def announce_runtime_token(host: str, port: int) -> Optional[str]:
    """Draw the token of a runtime started on this machine, and say it.

    The runtime's loopback is no proof of anybody (1.8.9): a client on this
    machine sends the runtime's token, as one elsewhere does
    (`agents.callers.runtime_token`). ``AGENT_RUNTIMES_TOKEN`` when it is set,
    said by whoever started the server (the CLI, an editor), and then not
    printed; else drawn here, set in the environment so that a reloader's or
    a worker's process takes the same, and printed once on the terminal,
    never to the log. A Datalayer runtime (``DATALAYER_RUNTIME_ID``) draws
    none here: its owner holds its Jupyter token from the platform's record.

    Returns
    -------
    str | None
        The token drawn and printed, or ``None``.
    """
    import secrets
    import sys

    from agent_runtimes.agents.callers import RUNTIME_TOKEN_ENV

    if (os.environ.get("DATALAYER_RUNTIME_ID") or "").strip():
        return None
    if (os.environ.get(RUNTIME_TOKEN_ENV) or "").strip():
        return None
    token = secrets.token_urlsafe(32)
    os.environ[RUNTIME_TOKEN_ENV] = token
    shown = "127.0.0.1" if host in ("0.0.0.0", "::", "[::]") else host  # nosec B104
    print(
        "\nThis runtime's token (send it as 'Authorization: Bearer <token>', or as\n"
        "the 'token' query parameter of a websocket; set AGENT_RUNTIMES_TOKEN to\n"
        f"choose it):\n\n    {token}\n\n"
        f"    curl -H 'Authorization: Bearer {token}' "
        f"http://{shown}:{port}/api/v1/runtime-agents\n",
        file=sys.stderr,
        flush=True,
    )
    return token


def serve_server(
    host: str = "127.0.0.1",
    port: int = 0,
    reload: bool = False,
    debug: bool = False,
    workers: int = 1,
    log_level: LogLevel = LogLevel.info,
    agent_id: Optional[str] = None,
    agent_name: Optional[str] = None,
    no_config_mcp_servers: bool = False,
    no_catalog_mcp_servers: bool = False,
    mcp_servers: Optional[str] = None,
    codemode: bool = False,
    skills: Optional[str] = None,
    jupyter_sandbox: Optional[str] = None,
    generated_code_folder: Optional[str] = None,
    skills_folder: Optional[str] = None,
    sandbox_variant: Optional[str] = None,
    protocol: Protocol = Protocol.vercel_ai,
    find_free_port_flag: bool = False,
    node: bool = False,
    disable_tool_approvals: bool = False,
    orchestrator_root: Optional[str] = None,
    target: Optional[Target] = None,
) -> int:
    """
    Start the agent-runtimes server.

    This is the core logic of the serve command, usable by other libraries.

    Args:
        host: Host to bind to
        port: Port to bind to
        reload: Enable auto-reload for development
        debug: Enable debug mode with verbose logging
        workers: Number of worker processes
        log_level: Log level (debug, info, warning, error, critical)
        agent_id: Agent spec ID from the library to start
        agent_name: Custom name for the agent
        no_config_mcp_servers: Skip starting config MCP servers from ~/.datalayer/mcp.json
        no_catalog_mcp_servers: Skip starting catalog MCP servers defined in agent spec
        mcp_servers: Comma-separated list of MCP server IDs from the catalog to start
        codemode: Enable Codemode (MCP servers become programmatic tools)
        skills: Comma-separated list of skills to enable (requires codemode)
        jupyter_sandbox: Jupyter server URL (e.g., http://localhost:8888), its token in JUPYTER_TOKEN
                        for code execution instead of local eval
        generated_code_folder: Folder for generated code bindings. When using Jupyter sandbox
                              with a shared volume, set to a path accessible by both containers.
        skills_folder: Folder for agent skills. When using Jupyter sandbox with a shared
                      volume, set to a path accessible by both containers.
        sandbox_variant: Code sandbox variant to use. 'eval' runs the code
                           in this process, 'jupyter-server' starts a
                           Jupyter server per agent via code_sandboxes, and
                           the name of a provider — 'docker', 'datalayer',
                           'google-colab', 'kaggle', 'monty', 'modal',
                           'daytona', 'cloudflare', 'coreweave', 'e2b',
                           'agentcore' — runs
                           it there, under the credentials this machine holds
                           for that provider.
        protocol: Transport protocol to use (ag-ui, vercel-ai, vercel-ai-jupyter, a2a)
        find_free_port_flag: If True, find a free port starting from the given port
        node: Enable Agent Node mode (disabled by default)
        disable_tool_approvals: Disable tool approval flows for all agents
        orchestrator_root: Register the orchestrator as an ACP agent, delegating
                           each turn to this agent: an agentspec ID, or an A2A
                           (http) or ACP (ws) endpoint. Unset, none is registered.
        target: ``agentcore`` answers Amazon Bedrock AgentCore Runtime's
                contract: on ``0.0.0.0``, port 8080 (``AGENTCORE_PORT``
                to change it), ``/invocations``, ``/ping`` and ``/ws`` at the
                root, the agentspec named by ``AGENT_SPEC_ID`` configured at
                start; it refuses to start without one. ``kagent`` serves
                the agentspec of ``AGENT_SPEC_ID`` over A2A on loopback
                (``AGENT_RUNTIMES_KAGENT_PORT``, 8765), for the Kagent bridge
                beside it, with the model and MCP servers of Kagent's
                configuration (``/config/config.json``).
                ``ate`` answers Agent Substrate's actor contract: on
                ``0.0.0.0``, port 80 (``ATE_PORT``), the wakeup probe at
                ``/ate/wakeup`` and the actor's identity at ``/ate/identity``,
                the agentspec of ``AGENT_SPEC_ID`` when set.

    Returns:
        The actual port the server is running on

    Raises:
        ServeError: If validation fails or server cannot start
    """
    if target == Target.agentcore:
        from agent_runtimes.agentcore.settings import (
            TARGET_VARIABLE,
            agentcore_settings,
        )

        try:
            settings = agentcore_settings()
        except ValueError as refused:
            raise ServeError(str(refused)) from None
        if agent_id:
            raise ServeError(
                "--target agentcore serves the agentspec of AGENT_SPEC_ID, not --agent-id."
            )
        from agent_runtimes.specs.agents import get_agent_spec

        if not get_agent_spec(settings.spec_id):
            raise ServeError(
                f"AGENT_SPEC_ID names {settings.spec_id!r}, which the library does not have."
            )
        host, port, find_free_port_flag = settings.host, settings.port, False
        protocol = Protocol.ag_ui
        os.environ[TARGET_VARIABLE] = target.value
        logger.info(f"AgentCore target: agentspec {settings.spec_id} on {host}:{port}")

    if target == Target.kagent:
        from agent_runtimes.kagent.settings import TARGET_VARIABLE as KAGENT_TARGET
        from agent_runtimes.kagent.settings import kagent_settings

        try:
            kagent = kagent_settings()
        except ValueError as refused:
            raise ServeError(str(refused)) from None
        if agent_id:
            raise ServeError(
                "--target kagent serves the agentspec of AGENT_SPEC_ID, not --agent-id."
            )
        from agent_runtimes.specs.agents import get_agent_spec

        if not get_agent_spec(kagent.spec_id):
            raise ServeError(
                f"AGENT_SPEC_ID names {kagent.spec_id!r}, which the library does not have."
            )
        if kagent.model is not None:
            # The Agent's ModelConfig names the endpoint (Datalayer's
            # ai-inference or the user's provider) and its key stays in
            # Kagent's egress gateway: the call is made to that endpoint.
            os.environ["AGENT_RUNTIMES_MODEL"] = kagent.model.model_id
            os.environ["AGENT_RUNTIMES_INFERENCE_PROVIDER_OVERRIDE"] = "local"
            os.environ.update(kagent.model.env)
        agent_id = kagent.spec_id
        host, port, find_free_port_flag = kagent.host, kagent.port, False
        protocol = Protocol.a2a
        os.environ[KAGENT_TARGET] = target.value
        logger.info(
            f"kagent target: agentspec {kagent.spec_id} on {host}:{port}, "
            f"model {kagent.model.model_id if kagent.model else 'of the agentspec'}, "
            f"{len(kagent.mcp_servers)} kagent MCP server(s)"
        )

    if target == Target.ate:
        from agent_runtimes.ate.settings import TARGET_VARIABLE as ATE_TARGET
        from agent_runtimes.ate.settings import ate_settings

        try:
            ate = ate_settings()
        except ValueError as refused:
            raise ServeError(str(refused)) from None
        if agent_id and ate.spec_id and agent_id != ate.spec_id:
            raise ServeError(
                f"--target ate serves the agentspec of AGENT_SPEC_ID ({ate.spec_id!r}), "
                f"not --agent-id {agent_id!r}."
            )
        agent_id = agent_id or ate.spec_id or None
        if agent_id:
            from agent_runtimes.specs.agents import get_agent_spec

            if not get_agent_spec(agent_id):
                raise ServeError(
                    f"AGENT_SPEC_ID names {agent_id!r}, which the library does not have."
                )
        # Agent Substrate routes an actor's traffic to port 80 of its private
        # interface; identity and runtime id are bound at each wake, never here
        # (the golden snapshot is every actor's start).
        host, port, find_free_port_flag = ate.host, ate.port, False
        os.environ[ATE_TARGET] = target.value
        logger.info(
            f"ate target: {f'agentspec {agent_id}' if agent_id else 'no agent at start'} "
            f"on {host}:{port}, actor metadata in {ate.system_info_dir}"
        )

    # Resolve the effective port:
    # - port == 0  → pick a random free port (default behaviour)
    # - port > 0 + find_free_port_flag → sequential search from port
    # - port > 0 → use as-is
    if port == 0:
        actual_port = find_random_free_port(host)
        logger.info(f"Auto-selected free port {actual_port}")
    elif find_free_port_flag:
        if not is_port_free(host, port):
            actual_port = find_free_port(host, port)
            logger.info(f"Port {port} is in use, using port {actual_port} instead")
        else:
            actual_port = port
            logger.info(f"Port {port} is available")
    else:
        actual_port = port

    # Store the effective port in an env var so callers (e.g. chat
    # via multiprocessing) can retrieve it before the server starts.
    os.environ["AGENT_RUNTIMES_PORT"] = str(actual_port)

    # Validate agent_name requires agent_id
    if agent_name and not agent_id:
        raise ServeError("--agent-name requires --agent-id to be specified")

    # Validate skills requires codemode
    if skills and not codemode:
        raise ServeError("--skills requires --codemode to be specified")

    # Validate agent if specified
    if agent_id:
        from agent_runtimes.specs.agents import AGENTSPECS, get_agent_spec

        agent_spec = get_agent_spec(agent_id)
        if not agent_spec:
            available = list(AGENTSPECS.keys())
            raise ServeError(f"Agent '{agent_id}' not found. Available: {available}")

        # Ensure env vars are set for uvicorn (which loads app.py in separate context)
        os.environ["AGENT_RUNTIMES_DEFAULT_AGENT"] = agent_id

        # Set custom agent name if provided
        effective_name = agent_name or "default"
        os.environ["AGENT_RUNTIMES_AGENT_NAME"] = effective_name

        logger.info(
            f"Will start with agent: {agent_spec.name} "
            f"(registered as '{effective_name}')"
        )

    # Validate the agent the orchestrator delegates to, if one is named
    if orchestrator_root:
        from agent_runtimes.orchestration.orchestrator import root_binding

        try:
            root_binding(orchestrator_root)
        except ValueError as error:
            raise ServeError(str(error)) from error
        os.environ["AGENT_RUNTIMES_ORCHESTRATOR_ROOT"] = orchestrator_root
        logger.info(
            f"Will register the orchestrator, delegating to: {orchestrator_root}"
        )

    # Ensure env vars are set for uvicorn (which loads app.py in separate context)
    if no_config_mcp_servers:
        os.environ["AGENT_RUNTIMES_NO_CONFIG_MCP_SERVERS"] = "true"
        logger.info("Config MCP servers disabled (--no-config-mcp-servers)")

    if no_catalog_mcp_servers:
        os.environ["AGENT_RUNTIMES_NO_CATALOG_MCP_SERVERS"] = "true"
        logger.info("Catalog MCP servers disabled (--no-catalog-mcp-servers)")

    if mcp_servers:
        mcp_servers_list = parse_mcp_servers(mcp_servers)
        os.environ["AGENT_RUNTIMES_MCP_SERVERS"] = ",".join(mcp_servers_list)
        if codemode:
            logger.info(
                f"MCP servers (Codemode): {mcp_servers_list} - will be converted to programmatic tools"
            )
        else:
            logger.info(
                f"MCP servers: {mcp_servers_list} - will be started as toolsets"
            )

    if codemode:
        os.environ["AGENT_RUNTIMES_CODEMODE"] = "true"
        logger.info(
            "Codemode enabled: MCP servers will become programmatic tools via CodemodeToolset"
        )

        if skills:
            skills_list = parse_skills(skills)
            os.environ["AGENT_RUNTIMES_SKILLS"] = ",".join(skills_list)
            logger.info(f"Skills enabled: {skills_list}")

    # Configure Jupyter sandbox if provided
    if jupyter_sandbox:
        os.environ["AGENT_RUNTIMES_JUPYTER_SANDBOX"] = jupyter_sandbox
        logger.info(
            f"Jupyter sandbox configured: using Jupyter kernel at {jupyter_sandbox.split('?')[0]}"
        )

    # Configure generated code folder if provided
    if generated_code_folder:
        os.environ["AGENT_RUNTIMES_GENERATED_CODE_FOLDER"] = generated_code_folder
        logger.info(f"Generated code folder: {generated_code_folder}")

    # Configure skills folder if provided
    if skills_folder:
        os.environ["AGENT_RUNTIMES_SKILLS_FOLDER"] = skills_folder
        logger.info(f"Skills folder: {skills_folder}")

    # Configure sandbox variant if provided
    if sandbox_variant:
        os.environ["AGENT_RUNTIMES_SANDBOX_VARIANT"] = sandbox_variant
        logger.info(f"Sandbox variant: {sandbox_variant}")

    os.environ["AGENT_RUNTIMES_NODE"] = "true" if node else "false"
    if node:
        logger.info("Agent Node mode enabled (--node)")
        # Start a local Jupyter server so the ephemeral notebook / Lexical
        # document editors have a real kernel + contents backend. Skipped when
        # an external Jupyter server is already configured via
        # AGENT_NODE_JUPYTER_URL, and when running under uvicorn's reload
        # watcher (the reloader spawns a child that inherits this env).
        if not reload:
            start_node_jupyter_server(host)

    os.environ["AGENT_RUNTIMES_DISABLE_TOOL_APPROVALS"] = (
        "true" if disable_tool_approvals else "false"
    )
    if disable_tool_approvals:
        logger.info("Tool approvals disabled (--disable-tool-approvals)")

    # Set protocol
    os.environ["AGENT_RUNTIMES_PROTOCOL"] = protocol.value
    logger.info(f"Protocol: {protocol.value}")

    # Set log level
    effective_log_level = log_level.value.upper()
    if debug:
        effective_log_level = "DEBUG"
    logging.getLogger().setLevel(effective_log_level)

    try:
        import uvicorn
    except ImportError:
        raise ServeError(
            "uvicorn is not installed. Install it with: pip install uvicorn"
        )

    if node:
        # Where the node reaches its own HTTP API — the AG-UI mount the tunnel
        # relays runs to. Loopback whatever the bind address, which may be
        # ``0.0.0.0``.
        os.environ["AGENT_NODE_LOCAL_URL"] = f"http://127.0.0.1:{actual_port}"

    announce_runtime_token(host, actual_port)

    logger.info(f"Starting agent-runtimes server on {host}:{actual_port}")
    logger.info(f"API docs available at http://{host}:{actual_port}/docs")
    logger.info(
        f"ACP WebSocket endpoint: ws://{host}:{actual_port}/api/v1/acp/ws/{{agent_id}}"
    )

    # Exclude generated/ directory from reload watching (codemode generates bindings there)
    reload_excludes = ["generated/*", "generated/**/*", "*.pyc", "__pycache__"]

    uvicorn.run(
        "agent_runtimes.app:app",
        host=host,
        port=actual_port,
        reload=reload,
        reload_excludes=reload_excludes if reload else None,
        workers=workers if not reload else 1,
        log_level=log_level.value,
    )

    # Stopped for want of the pod's secret (`agents.pod_secret_awaited`): the
    # process exits non-zero, its reason already in the log.
    from agent_runtimes.agents.pod_secret_awaited import refused_for_want_of_a_secret

    if refused_for_want_of_a_secret():
        raise SystemExit(1)

    return actual_port
