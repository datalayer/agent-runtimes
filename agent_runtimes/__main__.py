#!/usr/bin/env python
# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""
.

This module provides the command-line interface for managing the agent-runtimes
server and querying running agents.

Usage:
    # Start the server
    agent-runtimes serve

    # Start with custom host/port
    agent-runtimes serve --host 0.0.0.0 --port 8080

    # List running agents on a server
    agent-runtimes list-agents

    # List agents on a specific server
    agent-runtimes list-agents --host 0.0.0.0 --port 8080

    # List available agent specs from the library
    agent-runtimes list-specs

For programmatic usage, import from agent_runtimes.commands:
    from agent_runtimes.commands import serve_server, list_agents_from_server
"""

import asyncio
import logging
import os
import sys
from typing import Annotated, Optional

import typer
from datalayer_core.authn import AuthenticationManager

from agent_runtimes._version import __version__
from agent_runtimes.commands.agent_mcp_servers import (
    AgentMcpServersError,
    parse_env_vars,
    print_mcp_servers_result,
    start_agent_mcp_servers,
    stop_agent_mcp_servers,
)
from agent_runtimes.commands.agent_nodes import app as agent_nodes_app
from agent_runtimes.commands.agentcore import app as agentcore_app
from agent_runtimes.commands.apps import app as apps_app
from agent_runtimes.commands.benchmarks import app as benchmarks_app
from agent_runtimes.commands.checkpoints import app as checkpoints_app
from agent_runtimes.commands.console import app as console_app
from agent_runtimes.commands.envs import app as envs_app
from agent_runtimes.commands.evals import app as evals_app
from agent_runtimes.commands.events import app as events_app
from agent_runtimes.commands.events import events_list
from agent_runtimes.commands.exec import main as exec_main
from agent_runtimes.commands.executions import app as executions_app
from agent_runtimes.commands.kagent import app as kagent_app
from agent_runtimes.commands.list_agents import (
    ListAgentsError,
    OutputFormat,
    list_agents_from_server,
)
from agent_runtimes.commands.list_specs import (
    OutputFormat as SpecsOutputFormat,
)
from agent_runtimes.commands.list_specs import (
    list_agentspecs,
)
from agent_runtimes.commands.mcp import app as mcp_app
from agent_runtimes.commands.mcp_servers_catalog import (
    OutputFormat as CatalogOutputFormat,
)
from agent_runtimes.commands.mcp_servers_catalog import (
    list_mcp_servers_catalog,
)
from agent_runtimes.commands.mcp_servers_config import (
    OutputFormat as ConfigOutputFormat,
)
from agent_runtimes.commands.mcp_servers_config import (
    list_mcp_servers_config,
)
from agent_runtimes.commands.memory import app as memory_app
from agent_runtimes.commands.plugins import app as plugins_app
from agent_runtimes.commands.pools import app as pools_app
from agent_runtimes.commands.ray import app as ray_app
from agent_runtimes.commands.runtimes import app as runtimes_app
from agent_runtimes.commands.sandbox_snapshots import app as snapshots_app
from agent_runtimes.commands.sandboxes import app as sandboxes_app
from agent_runtimes.commands.scenes import app as scenes_app
from agent_runtimes.commands.schedules import app as schedules_app
from agent_runtimes.commands.serve import (
    LogLevel,
    Protocol,
    ServeError,
    Target,
    serve_server,
)
from agent_runtimes.commands.sessions import app as sessions_app
from agent_runtimes.commands.specs import app as specs_app
from agent_runtimes.commands.tool_approvals import app as tool_approvals_app
from agent_runtimes.utils.logs import AWS_LOGGERS, asked_verbose, quiet_loggers


def _log_level(argv: list[str]) -> int:
    """INFO, but WARNING for `agent-runtimes mcp …` without `-v`.

    `mcp` prints a result meant for `| jq`; the libraries imported below
    (botocore at the chat import) log at INFO before any command runs.
    """
    words = [word for word in argv[1:] if not word.startswith("-")]
    if words[:1] == ["mcp"] and not {"-v", "--verbose"} & set(argv[1:]):
        return logging.WARNING
    return logging.INFO


logging.basicConfig(
    level=_log_level(sys.argv),
    stream=sys.stderr,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
# AWS's SDK says at INFO where it found its credentials, over whatever the
# command prints (`agent sessions`): shown when asked for, its warnings always.
if not asked_verbose(sys.argv[1:], os.environ):
    quiet_loggers(AWS_LOGGERS)
logger = logging.getLogger(__name__)

app = typer.Typer(
    name="agent-runtimes",
    help="Agent Runtimes CLI - manage and query ai agents",
    add_completion=True,
    no_args_is_help=False,
    context_settings={
        "allow_extra_args": True,
        "ignore_unknown_options": True,
    },
    pretty_exceptions_show_locals=False,
)


def version_callback(value: bool) -> None:
    """Display version information and exit."""
    if value:
        typer.echo(f"agent_runtimes: {__version__}")
        raise typer.Exit()


def _lookup_billing_entity_uid_by_handle(
    *, iam_url: str, access_token: str, account_handle: str
) -> Optional[str]:
    """Resolve an account handle to UID using IAM APIs."""
    import requests

    handle = str(account_handle or "").strip().lower()
    if not handle:
        return None

    headers = {"Authorization": f"Bearer {access_token}"}

    whoami_response = requests.get(
        f"{iam_url.rstrip('/')}/api/iam/v1/whoami",
        headers=headers,
        timeout=10,
    )
    if whoami_response.status_code == 200:
        payload = whoami_response.json()
        profile = payload.get("profile") or {}
        profile_handle = str(profile.get("handle") or "").strip().lower()
        if profile_handle == handle:
            return str(profile.get("uid") or "").strip() or None

    memberships_response = requests.get(
        f"{iam_url.rstrip('/')}/api/iam/v1/memberships",
        headers=headers,
        timeout=10,
    )
    if memberships_response.status_code != 200:
        return None
    memberships_payload = memberships_response.json()
    memberships = memberships_payload.get("memberships") or []
    for membership in memberships:
        membership_handle = str(membership.get("handle") or "").strip().lower()
        if membership_handle == handle:
            return str(membership.get("uid") or "").strip() or None
    return None


@app.callback(
    invoke_without_command=True,
    context_settings={
        "allow_extra_args": True,
        "ignore_unknown_options": True,
    },
)
def main_callback(
    ctx: typer.Context,
    version: bool = typer.Option(
        False,
        "--version",
        callback=version_callback,
        is_eager=True,
        help="Show version and exit",
    ),
    iam_url: str | None = typer.Option(
        None,
        "--iam-url",
        help="Override DATALAYER_IAM_URL for this CLI invocation.",
    ),
    runtimes_url: str | None = typer.Option(
        None,
        "--runtimes-url",
        help="Override DATALAYER_RUNTIMES_URL for this CLI invocation.",
    ),
    spacer_url: str | None = typer.Option(
        None,
        "--spacer-url",
        "--space-url",
        help="Override DATALAYER_SPACER_URL for this CLI invocation.",
    ),
    library_url: str | None = typer.Option(
        None,
        "--library-url",
        help="Override DATALAYER_LIBRARY_URL for this CLI invocation.",
    ),
    manager_url: str | None = typer.Option(
        None,
        "--manager-url",
        help="Override DATALAYER_MANAGER_URL for this CLI invocation.",
    ),
    ai_agents_url: str | None = typer.Option(
        None,
        "--ai-agents-url",
        help="Override DATALAYER_AI_AGENTS_URL for this CLI invocation.",
    ),
    ai_inference_url: str | None = typer.Option(
        None,
        "--ai-inference-url",
        help="Override DATALAYER_AI_INFERENCE_URL for this CLI invocation.",
    ),
    growth_url: str | None = typer.Option(
        None,
        "--growth-url",
        help="Override DATALAYER_GROWTH_URL for this CLI invocation.",
    ),
    otel_url: str | None = typer.Option(
        None,
        "--otel-url",
        help="Override DATALAYER_OTEL_URL for this CLI invocation.",
    ),
    success_url: str | None = typer.Option(
        None,
        "--success-url",
        help="Override DATALAYER_SUCCESS_URL for this CLI invocation.",
    ),
    status_url: str | None = typer.Option(
        None,
        "--status-url",
        help="Override DATALAYER_STATUS_URL for this CLI invocation.",
    ),
    support_url: str | None = typer.Option(
        None,
        "--support-url",
        help="Override DATALAYER_SUPPORT_URL for this CLI invocation.",
    ),
    datalayer_mcp_server_url: str | None = typer.Option(
        None,
        "--datalayer-mcp-server-url",
        help="Override DATALAYER_MCP_SERVER_URL for this CLI invocation.",
    ),
    scheduler_url: str | None = typer.Option(
        None,
        "--scheduler-url",
        help="Override DATALAYER_SCHEDULER_URL for this CLI invocation.",
    ),
    api_key: str | None = typer.Option(
        None,
        "--api-key",
        help=(
            "Auth token for backend calls. Falls back to DATALAYER_API_KEY when "
            "omitted; otherwise built-in auth resolution is used."
        ),
    ),
    billing_entity_uid: str | None = typer.Option(
        None,
        "--billing-entity-uid",
        help=(
            "Billing Entity UID context. Falls back to DATALAYER_ACCOUNT_UID "
            "when omitted."
        ),
    ),
    billing_entity_handle: str | None = typer.Option(
        None,
        "--billing-entity-handle",
        help=(
            "Billing Entity handle context. Falls back to DATALAYER_ACCOUNT_HANDLE "
            "when omitted and is resolved to UID via IAM lookup."
        ),
    ),
    eggs: bool = typer.Option(
        False,
        "--eggs",
        help="Enable Easter egg commands in default chat mode.",
    ),
    agentspec_id: str | None = typer.Option(
        None,
        "--agentspec-id",
        "-a",
        help="Agent spec ID to use when defaulting to chat mode.",
    ),
    port: int | None = typer.Option(
        None,
        "--port",
        "-p",
        help="Port for chat runtime server when defaulting to chat mode.",
    ),
    banner: bool = typer.Option(
        False,
        "--banner",
        "-b",
        help="Show chat banner when defaulting to chat mode.",
    ),
    banner_all: bool = typer.Option(
        False,
        "--banner-all",
        "-B",
        help="Show full chat banner animations when defaulting to chat mode.",
    ),
    debug: bool = typer.Option(
        False,
        "--debug",
        "-d",
        help="Enable chat debug mode when defaulting to chat mode.",
    ),
    codemode_disabled: bool = typer.Option(
        False,
        "--codemode-disabled",
        "--no-codemode",
        help="Disable codemode when defaulting to chat mode.",
    ),
    suggestions: str | None = typer.Option(
        None,
        "--suggestions",
        "-s",
        help="Extra suggestions (comma-separated) when defaulting to chat mode.",
    ),
    local: bool = typer.Option(
        False,
        "--local",
        help="Run the agent on this machine (chat mode); without it, on Datalayer.",
    ),
    cloud: bool = typer.Option(
        False,
        "--cloud",
        help=(
            "Run the agent on Datalayer, in a cloud runtime billed by the second "
            "(chat mode), what `agent` does unless --local: the agent is your "
            "default agentspec (`agent specs default`) unless -a names another. "
            "Needs `datalayer login` or DATALAYER_API_KEY."
        ),
    ),
    runtime: str | None = typer.Option(
        None,
        "--runtime",
        "-r",
        help=(
            "Attach to an agent runtime already running on Datalayer, by its name "
            "(implies --cloud; nothing is launched)."
        ),
    ),
    continue_last: bool = typer.Option(
        False,
        "--continue",
        "-c",
        help="Go on with your most recent session that is not ended, without asking (chat mode).",
    ),
    resume: str | None = typer.Option(
        None,
        "--resume",
        help=(
            "Go on with the session of this uid, where it lives — on this machine "
            "or on Datalayer; with no uid, pick one, as `agent sessions` does."
        ),
    ),
    environment: str | None = typer.Option(
        None,
        "--environment",
        "-e",
        help=(
            "The Datalayer environment of a new cloud runtime, without asking "
            "(default: the first that can launch an agent, ai-agents-env)."
        ),
    ),
    minutes: int | None = typer.Option(
        None,
        "--minutes",
        "-m",
        help="How long to reserve a new cloud runtime for, in minutes (default 30).",
    ),
    keep: bool = typer.Option(
        False,
        "--keep",
        help="Leave the cloud runtime running when the session ends.",
    ),
    without_mcp_servers: bool = typer.Option(
        False,
        "--without-mcp-servers",
        help="Configure the cloud runtime's agent with none of its MCP servers (with --cloud and --prompt).",
    ),
    without_skills: list[str] | None = typer.Option(
        None,
        "--without-skill",
        help="Leave this skill of the agent out, by id; repeat for each (with --cloud and --prompt).",
    ),
    prompts: list[str] | None = typer.Option(
        None,
        "--prompt",
        "-q",
        help=(
            "Run without interaction (chat mode): launch the agent, run this line "
            "as if typed (a /slash command, else a message whose answer is "
            "printed), then stop. Repeatable, run in order in one session."
        ),
    ),
    harness: Optional[str] = typer.Option(
        None,
        "--harness",
        help=(
            "Run a harness of the catalogue (claude-code, codex, …) on this machine "
            "over ACP, in the directory you run from; "
            "`agent harnesses` lists them."
        ),
    ),
    voice: bool = typer.Option(
        False,
        "--voice",
        help=(
            "Listen with this machine's microphone (chat mode): Ctrl+T or /voice "
            "starts and stops, the words go on the prompt line (VO-15; "
            "needs agent-runtimes[voice])."
        ),
    ),
    speak: bool = typer.Option(
        False,
        "--speak",
        help="Say the answers through this machine's speaker (chat mode, VO-15).",
    ),
) -> None:
    """Main callback to handle global options."""
    overrides = {
        "DATALAYER_IAM_URL": iam_url,
        "DATALAYER_RUNTIMES_URL": runtimes_url,
        "DATALAYER_SPACER_URL": spacer_url,
        "DATALAYER_LIBRARY_URL": library_url,
        "DATALAYER_MANAGER_URL": manager_url,
        "DATALAYER_AI_AGENTS_URL": ai_agents_url,
        "DATALAYER_AI_INFERENCE_URL": ai_inference_url,
        "DATALAYER_GROWTH_URL": growth_url,
        "DATALAYER_OTEL_URL": otel_url,
        "DATALAYER_SUCCESS_URL": success_url,
        "DATALAYER_STATUS_URL": status_url,
        "DATALAYER_SUPPORT_URL": support_url,
        "DATALAYER_MCP_SERVER_URL": datalayer_mcp_server_url,
        "DATALAYER_SCHEDULER_URL": scheduler_url,
    }
    for env_name, value in overrides.items():
        if value is not None:
            os.environ[env_name] = value.rstrip("/")

    if api_key is not None:
        normalized_api_key = str(api_key).strip()
        if normalized_api_key:
            os.environ["DATALAYER_API_KEY"] = normalized_api_key

    resolved_uid = (
        str(billing_entity_uid or "").strip()
        or str(os.environ.get("DATALAYER_ACCOUNT_UID") or "").strip()
    )
    resolved_handle = (
        str(billing_entity_handle or "").strip()
        or str(os.environ.get("DATALAYER_ACCOUNT_HANDLE") or "").strip()
    )

    if not resolved_uid and resolved_handle:
        effective_iam_url = str(os.environ.get("DATALAYER_IAM_URL") or "").strip()
        if not effective_iam_url:
            effective_iam_url = "http://localhost:9700"

        resolved_token = str(os.environ.get("DATALAYER_API_KEY") or "").strip()
        if not resolved_token:
            auth = AuthenticationManager(iam_url=effective_iam_url)
            resolved_token = str(auth.get_stored_token() or "").strip()

        if not resolved_token:
            raise typer.BadParameter(
                "Cannot resolve --billing-entity-handle without authentication. "
                "Pass --api-key, set DATALAYER_API_KEY, or login first."
            )

        resolved_from_handle = _lookup_billing_entity_uid_by_handle(
            iam_url=effective_iam_url,
            access_token=resolved_token,
            account_handle=resolved_handle,
        )
        if not resolved_from_handle:
            raise typer.BadParameter(
                f"Could not resolve billing entity handle '{resolved_handle}' to a UID."
            )
        resolved_uid = resolved_from_handle

    if resolved_uid:
        os.environ["DATALAYER_ACCOUNT_UID"] = resolved_uid
        os.environ["DATALAYER_BILLING_ENTITY_UID"] = resolved_uid
    if resolved_handle:
        os.environ["DATALAYER_ACCOUNT_HANDLE"] = resolved_handle

    # When no subcommand is given, default to the interactive `chat` command
    # so that running `agent` behaves like running `agent chat`.
    if ctx.invoked_subcommand is None:
        # Four console scripts share this callback. `agent` and `a` open the
        # interactive workspace; `agent-runtimes` and `datalayer-agents` print
        # help, so scripts and documentation calling them keep behaving as they
        # read. Anything with a subcommand routes normally either way.
        from agent_runtimes.agent.entrypoint import opens_workspace

        if not opens_workspace():
            typer.echo(ctx.get_help())
            raise typer.Exit()

        from agent_runtimes.chat.cli import app as chat_app

        chat_args: list[str] = []
        if eggs:
            chat_args.append("--eggs")
        if agentspec_id:
            chat_args.extend(["--agentspec-id", agentspec_id])
        if port is not None:
            chat_args.extend(["--port", str(port)])
        if banner:
            chat_args.append("--banner")
        if banner_all:
            chat_args.append("--banner-all")
        if debug:
            chat_args.append("--debug")
        if codemode_disabled:
            chat_args.append("--no-codemode")
        if suggestions:
            chat_args.extend(["--suggestions", suggestions])
        # Where the agent runs.
        if local:
            chat_args.append("--local")
        if cloud:
            chat_args.append("--cloud")
        if runtime:
            chat_args.extend(["--runtime", runtime])
        if continue_last:
            chat_args.append("--continue")
        if resume is not None:
            chat_args.extend(["--resume", resume])
        if environment:
            chat_args.extend(["--environment", environment])
        if minutes is not None:
            chat_args.extend(["--minutes", str(minutes)])
        if keep:
            chat_args.append("--keep")
        # Declared here and handed on: an option the group does not know is
        # read as the name of a command.
        if without_mcp_servers:
            chat_args.append("--without-mcp-servers")
        for skill in without_skills or []:
            chat_args.extend(["--without-skill", skill])
        for prompt in prompts or []:
            chat_args.extend(["--prompt", prompt])
        if harness:
            chat_args.extend(["--harness", harness])
        if voice:
            chat_args.append("--voice")
        if speak:
            chat_args.append("--speak")
        # Forward any additional CLI args to chat so `agent --<chat-option>`
        # behaves like `agent chat --<chat-option>`.
        chat_args.extend(ctx.args)
        chat_app(args=chat_args)


# Register the interactive assistant CLI under `agent-runtimes chat`.
# Keep this import lazy and guarded so server/node startup does not depend on
# chat-specific model provider configuration (for example Bedrock env vars).
try:
    from agent_runtimes.chat.cli import app as interactive_cli_app

    app.add_typer(
        interactive_cli_app,
        name="chat",
        help="Interactive assistant CLI for agent runtimes",
    )
except Exception as exc:  # noqa: BLE001
    # Said where it matters — when the chat is asked for — not before every
    # command: an install without the chat's dependencies (boto3 for the
    # default Bedrock models) runs every other command quietly.
    _chat_unavailable = str(exc)

    @app.command(
        "chat",
        help="Interactive assistant CLI for agent runtimes.",
        context_settings={"allow_extra_args": True, "ignore_unknown_options": True},
    )
    def chat_unavailable() -> None:
        """Interactive assistant CLI for agent runtimes."""
        typer.echo(
            "The chat cannot start in this installation: "
            f"{_chat_unavailable}. Install its dependencies with "
            "`pip install 'agent-runtimes[chat,aws]'`.",
            err=True,
        )
        raise typer.Exit(1)


@app.command("harnesses")
def harnesses_command() -> None:
    """List the harnesses of the catalogue, each with its terms.

    A harness — Claude Code, Codex, OpenCode, Gemini CLI, or any program
    speaking the Agent Client Protocol — runs on this machine with
    `agent --harness <id>`, in the directory you run from; one the catalogue
    describes and does not offer is listed with why.
    """
    from agent_runtimes.chat.cli import harnesses

    harnesses()


# Register events command group and root aliases.
app.add_typer(events_app)
app.add_typer(executions_app)
app.add_typer(runtimes_app)
app.add_typer(agent_nodes_app)
app.add_typer(benchmarks_app)
app.add_typer(checkpoints_app)
app.add_typer(sandboxes_app)
app.add_typer(console_app)
app.add_typer(memory_app)
app.add_typer(tool_approvals_app)
app.add_typer(mcp_app)
app.add_typer(envs_app)
app.add_typer(evals_app)
app.add_typer(pools_app)
app.add_typer(snapshots_app)
app.add_typer(ray_app)
app.add_typer(schedules_app)
app.add_typer(apps_app)
app.add_typer(plugins_app)
app.add_typer(agentcore_app)
app.add_typer(kagent_app)
app.add_typer(sessions_app)
app.add_typer(scenes_app)
app.add_typer(specs_app)
app.command("list-events")(events_list)
app.command("exec")(exec_main)


@app.command()
def about() -> None:
    """Show the about animation."""
    from rich.console import Console

    from agent_runtimes.chat.animations.about import about_animation

    try:
        asyncio.run(about_animation(Console()))
    except KeyboardInterrupt:
        # Allow clean interruption while the animation is running.
        pass


# ============================================================================
# serve command
# ============================================================================


#: The options of `serve` that only a server on this machine reads: refused,
#: when said on the command line, for a place on Datalayer.
LOCAL_ONLY_SERVE_OPTIONS = (
    "host",
    "port",
    "reload",
    "debug",
    "workers",
    "log_level",
    "agent_name",
    "no_config_mcp_servers",
    "no_catalog_mcp_servers",
    "mcp_servers",
    "codemode",
    "skills",
    "jupyter_sandbox",
    "generated_code_folder",
    "skills_folder",
    "sandbox_variant",
    "protocol",
    "orchestrator_root",
    "find_free_port",
    "node",
    "disable_tool_approvals",
    "target",
    "mode",
    "app_reference",
    "address_name",
)

#: The options of `serve` that only a place on Datalayer reads.
CLOUD_ONLY_SERVE_OPTIONS = ("environment", "minutes")


def _said_on_the_command_line(ctx: typer.Context, names: tuple[str, ...]) -> list[str]:
    """The options among ``names`` given on the command line, as typed (``--port``).

    The source is read by its name: Typer 0.29 and later carry their own copy of
    Click (``typer._click``), whose ``ParameterSource`` is another enum than
    ``click.core``'s, so comparing to Click's member never matched there.
    """
    said = []
    for parameter in ctx.command.params:
        source = ctx.get_parameter_source(parameter.name)
        if parameter.name in names and getattr(source, "name", "") == "COMMANDLINE":
            said.append(parameter.opts[0])
    return said


@app.command()
def serve(
    ctx: typer.Context,
    place: Annotated[
        Optional[str],
        typer.Argument(
            metavar="[local:|cloud:]SPEC",
            help="Where, and which agentspec: local:<spec> on this machine, local: "
            "with no agent, cloud:<spec> on Datalayer; a spec alone is cloud:<spec>, "
            "nothing is cloud: with your default agentspec (`agent specs default`).",
            show_default=False,
        ),
    ] = None,
    environment: Annotated[
        Optional[str],
        typer.Option(
            "--environment",
            help="cloud: the Datalayer environment of the runtime "
            "(default: the first that can launch an agent, ai-agents-env).",
        ),
    ] = None,
    minutes: Annotated[
        Optional[int],
        typer.Option(
            "--minutes",
            help="cloud: how long to reserve the runtime for, in minutes (default 30).",
        ),
    ] = None,
    host: Annotated[
        str,
        typer.Option(
            "--host", "-h", envvar="AGENT_RUNTIMES_HOST", help="Host to bind to"
        ),
    ] = "127.0.0.1",
    port: Annotated[
        int,
        typer.Option(
            "--port", "-p", envvar="AGENT_RUNTIMES_PORT", help="Port to bind to"
        ),
    ] = 8000,
    reload: Annotated[
        bool,
        typer.Option(
            "--reload",
            "-r",
            envvar="AGENT_RUNTIMES_RELOAD",
            help="Enable auto-reload for development",
        ),
    ] = False,
    debug: Annotated[
        bool,
        typer.Option(
            "--debug",
            "-d",
            envvar="AGENT_RUNTIMES_DEBUG",
            help="Enable debug mode with verbose logging",
        ),
    ] = False,
    workers: Annotated[
        int,
        typer.Option(
            "--workers",
            "-w",
            envvar="AGENT_RUNTIMES_WORKERS",
            help="Number of worker processes",
        ),
    ] = 1,
    log_level: Annotated[
        LogLevel,
        typer.Option(
            "--log-level", "-l", envvar="AGENT_RUNTIMES_LOG_LEVEL", help="Log level"
        ),
    ] = LogLevel.info,
    agent_name: Annotated[
        Optional[str],
        typer.Option(
            "--agent-name",
            "-n",
            envvar="AGENT_RUNTIMES_AGENT_NAME",
            help="local: the name of the agent hosted (default 'default')",
        ),
    ] = None,
    no_config_mcp_servers: Annotated[
        bool,
        typer.Option(
            "--no-config-mcp-servers",
            envvar="AGENT_RUNTIMES_NO_CONFIG_MCP_SERVERS",
            help="Skip starting config MCP servers from ~/.datalayer/mcp.json",
        ),
    ] = False,
    no_catalog_mcp_servers: Annotated[
        bool,
        typer.Option(
            "--no-catalog-mcp-servers",
            envvar="AGENT_RUNTIMES_NO_CATALOG_MCP_SERVERS",
            help="Skip starting catalog MCP servers defined in the agent spec (with local:<spec>)",
        ),
    ] = False,
    mcp_servers: Annotated[
        Optional[str],
        typer.Option(
            "--mcp-servers",
            "-m",
            envvar="AGENT_RUNTIMES_MCP_SERVERS",
            help="Comma-separated list of MCP server IDs from the catalog to start",
        ),
    ] = None,
    codemode: Annotated[
        bool,
        typer.Option(
            "--codemode",
            "-c",
            envvar="AGENT_RUNTIMES_CODEMODE",
            help="Enable Codemode: MCP servers become programmatic tools via CodemodeToolset",
        ),
    ] = False,
    skills: Annotated[
        Optional[str],
        typer.Option(
            "--skills",
            "-s",
            envvar="AGENT_RUNTIMES_SKILLS",
            help="Comma-separated list of skills to enable (requires --codemode)",
        ),
    ] = None,
    jupyter_sandbox: Annotated[
        Optional[str],
        typer.Option(
            "--jupyter-sandbox",
            "-j",
            envvar="AGENT_RUNTIMES_JUPYTER_SANDBOX",
            help="Jupyter sandbox URL (e.g., http://localhost:8888), its token in JUPYTER_TOKEN, "
            "never in the URL. If provided, uses a Jupyter kernel for code execution instead of local eval.",
        ),
    ] = None,
    generated_code_folder: Annotated[
        Optional[str],
        typer.Option(
            "--generated-code-folder",
            envvar="AGENT_RUNTIMES_GENERATED_CODE_FOLDER",
            help="Folder for generated code bindings. When using a shared volume with Jupyter, "
            "set this to a path accessible by both containers.",
        ),
    ] = None,
    skills_folder: Annotated[
        Optional[str],
        typer.Option(
            "--skills-folder",
            envvar="AGENT_RUNTIMES_SKILLS_FOLDER",
            help="Folder for agent skills. When using a shared volume with Jupyter, "
            "set this to a path accessible by both containers.",
        ),
    ] = None,
    sandbox_variant: Annotated[
        Optional[str],
        typer.Option(
            "--sandbox-variant",
            envvar="AGENT_RUNTIMES_SANDBOX_VARIANT",
            help="Sandbox variant: 'eval' (default in-process exec), "
            "'jupyter-server' (connects to existing Jupyter server, "
            "requires --jupyter-sandbox), or a provider reached with the "
            "credentials this machine holds for it — 'docker', 'datalayer', "
            "'google-colab', 'kaggle', 'monty', 'modal', 'daytona', "
            "'cloudflare', 'coreweave', 'e2b', 'agentcore'.",
        ),
    ] = None,
    protocol: Annotated[
        Protocol,
        typer.Option(
            "--protocol",
            "-t",
            envvar="AGENT_RUNTIMES_PROTOCOL",
            help="Transport protocol to use (ag-ui, vercel-ai, vercel-ai-jupyter, a2a)",
        ),
    ] = Protocol.ag_ui,
    orchestrator_root: Annotated[
        Optional[str],
        typer.Option(
            "--orchestrator-root",
            envvar="AGENT_RUNTIMES_ORCHESTRATOR_ROOT",
            help="Register the orchestrator as an ACP agent, delegating each turn to this agent: "
            "an agentspec ID, or an A2A (http) or ACP (ws) endpoint",
        ),
    ] = None,
    find_free_port: Annotated[
        bool,
        typer.Option(
            "--find-free-port",
            "-f",
            envvar="AGENT_RUNTIMES_FIND_FREE_PORT",
            help="If the port is in use, find the next available port",
        ),
    ] = False,
    node: Annotated[
        bool,
        typer.Option(
            "--node",
            envvar="AGENT_RUNTIMES_NODE",
            help="Run in Agent Node mode (enables Agent Node routes, sync and tunnel loops)",
        ),
    ] = False,
    disable_tool_approvals: Annotated[
        bool,
        typer.Option(
            "--disable-tool-approvals",
            envvar="AGENT_RUNTIMES_DISABLE_TOOL_APPROVALS",
            help="Disable tool approval flows for all agents started by this server",
        ),
    ] = False,
    target: Annotated[
        Optional[Target],
        typer.Option(
            "--target",
            envvar="AGENT_RUNTIMES_TARGET",
            help="Answer a platform's runtime contract: 'agentcore' serves Amazon Bedrock "
            "AgentCore Runtime's /invocations, /ping and /ws on 0.0.0.0:8080 "
            "(AGENTCORE_PORT), the agentspec of AGENT_SPEC_ID configured at start; "
            "'kagent' serves the agentspec of AGENT_SPEC_ID over A2A on loopback for "
            "the kagent bridge, with the model and MCP servers kagent configured; "
            "'ate' answers Agent Substrate's actor contract on 0.0.0.0:80 (ATE_PORT): "
            "the wakeup probe and the actor's identity, read at each wake",
        ),
    ] = None,
    mode: Annotated[
        Optional[str],
        typer.Option(
            "--mode",
            help="Serve one of an agent's addresses for the application of --app, in this "
            "process: 'mcp' its MCP server at /mcp (port 8766), 'api' its REST API with "
            "/openapi.json and /docs (8767), 'web' its page and /.well-known/poppy.json "
            "(8768); each operation of its openapi (or 'ask') answered by its agent",
        ),
    ] = None,
    app_reference: Annotated[
        Optional[str],
        typer.Option(
            "--app",
            help="With --mode: the application, a path to its Appspec or a catalogue id",
        ),
    ] = None,
    address_name: Annotated[
        Optional[str],
        typer.Option(
            "--name",
            help="With --mode: its name in its four addresses ({name}.agent.<domain>…), "
            "which its poppy.json and its API's servers say",
        ),
    ] = None,
) -> None:
    """
    Serve an agent: on this machine (local:) or on Datalayer (cloud:).

    local:<spec> starts the agent-runtimes server here hosting that
    agentspec, local: alone hosts no agent; every option but --environment
    and --minutes is for local:. cloud:<spec> launches a runtime on Datalayer
    with that agentspec, keeps it and says its address; a spec with no
    prefix is cloud:<spec>, and `agent serve` alone serves your default
    agentspec (`agent specs default`) on Datalayer.

    Examples:

        # Your default agentspec, on Datalayer
        agent serve

        # crawler on Datalayer, reserved for an hour
        agent serve crawler --minutes 60

        # The server on this machine, no agent (localhost:8000)
        agent-runtimes serve local:

        # On all interfaces, a custom port
        agent-runtimes serve local: --host 0.0.0.0 --port 8080

        # Auto-reload and debug logging, for development
        agent-runtimes serve local: --reload --debug

        # An agent from the library, on this machine
        agent-runtimes serve local:data-acquisition

        # With a custom agent name
        agent-runtimes serve local:crawler --agent-name my-crawler

        # Without the config MCP servers (from ~/.datalayer/mcp.json)
        agent-runtimes serve local: --no-config-mcp-servers

        # An agent without its catalog MCP servers
        agent-runtimes serve local:data-acquisition --no-catalog-mcp-servers

        # Specific MCP servers from the catalog
        agent-runtimes serve local: --mcp-servers tavily,github

        # Codemode (MCP servers become programmatic tools), with skills
        agent-runtimes serve local: --codemode --mcp-servers tavily --skills web_search,github_lookup

        # A Jupyter sandbox for code execution (an existing Jupyter server)
        JUPYTER_TOKEN=my-token agent-runtimes serve local: --codemode --jupyter-sandbox http://localhost:8888

        # Another protocol
        agent-runtimes serve local:crawler --protocol vercel-ai

        # The next free port if 8000 is taken
        agent-runtimes serve local: --find-free-port

        # Environment variables instead of options
        AGENT_RUNTIMES_PORT=8080 agent-runtimes serve local:

        # Answer Amazon Bedrock AgentCore Runtime's contract (0.0.0.0:8080)
        AGENT_SPEC_ID=crawler agent-runtimes serve local: --target agentcore

        # Serve a Kagent BYO actor's agent, for the bridge beside it
        AGENT_SPEC_ID=crawler agent-runtimes serve local: --target kagent

        # Run as an Agent Substrate actor (port 80, the wakeup probe at /ate/wakeup)
        AGENT_SPEC_ID=crawler agent-runtimes serve local: --target ate

        # An application's MCP server, REST API or web page (8766, 8767, 8768)
        agent-runtimes serve local: --mode mcp --app exchange-desk
        agent-runtimes serve local: --mode api --app ./shop.yaml --name shop
        agent-runtimes serve local: --mode web --app ./shop.yaml --name shop
    """
    from agent_runtimes.agent.launch import default_agentspec
    from agent_runtimes.commands.serve import parse_place, serve_cloud

    try:
        where = parse_place(place, default_agentspec)
    except ServeError as e:
        logger.error(str(e))
        raise typer.Exit(2)
    if not where.local:
        local_only = _said_on_the_command_line(ctx, LOCAL_ONLY_SERVE_OPTIONS)
        if local_only:
            one = len(local_only) == 1
            logger.error(
                f"{', '.join(local_only)} {'is' if one else 'are'} for a server on this "
                f"machine: `agent serve local:{where.spec}` with "
                f"{'it' if one else 'them'}, or drop {'it' if one else 'them'} to serve "
                "on Datalayer."
            )
            raise typer.Exit(2)
        try:
            serve_cloud(where.spec, environment=environment, minutes=minutes)
        except ServeError as e:
            logger.error(str(e))
            raise typer.Exit(1)
        return
    cloud_only = _said_on_the_command_line(ctx, CLOUD_ONLY_SERVE_OPTIONS)
    if cloud_only:
        one = len(cloud_only) == 1
        logger.error(
            f"{', '.join(cloud_only)} {'is' if one else 'are'} for a runtime on "
            f"Datalayer: `agent serve cloud:{where.spec}` with {'it' if one else 'them'}."
        )
        raise typer.Exit(2)
    agent_id = where.spec or None
    if mode is not None:
        import asyncio

        from agent_runtimes.addresses.addressed import local_addressed
        from agent_runtimes.addresses.servers import PORTS, serve_mode

        if mode not in PORTS:
            logger.error(f"--mode is mcp, api or web, not {mode!r}.")
            raise typer.Exit(1)
        if not app_reference:
            logger.error("--mode serves an application: name it with --app <path|id>.")
            raise typer.Exit(1)
        try:
            addressed = local_addressed(app_reference, name=address_name)
        except ValueError as error:
            logger.error(str(error))
            raise typer.Exit(1)
        asyncio.run(
            serve_mode(addressed, mode, host=host, port=None if port == 8000 else port)
        )
        return
    if app_reference or address_name:
        logger.error("--app and --name are for --mode mcp|api|web.")
        raise typer.Exit(1)
    try:
        serve_server(
            host=host,
            port=port,
            reload=reload,
            debug=debug,
            workers=workers,
            log_level=log_level,
            agent_id=agent_id,
            agent_name=agent_name,
            no_config_mcp_servers=no_config_mcp_servers,
            no_catalog_mcp_servers=no_catalog_mcp_servers,
            mcp_servers=mcp_servers,
            codemode=codemode,
            skills=skills,
            jupyter_sandbox=jupyter_sandbox,
            generated_code_folder=generated_code_folder,
            skills_folder=skills_folder,
            sandbox_variant=sandbox_variant,
            protocol=protocol,
            find_free_port_flag=find_free_port,
            node=node,
            disable_tool_approvals=disable_tool_approvals,
            orchestrator_root=orchestrator_root,
            target=target,
        )
    except ServeError as e:
        logger.error(str(e))
        raise typer.Exit(1)


# ============================================================================
# list-agents command
# ============================================================================


@app.command("list-agents")
def list_agents(
    host: Annotated[
        str,
        typer.Option(
            "--host", "-h", envvar="AGENT_RUNTIMES_HOST", help="Server host to query"
        ),
    ] = "127.0.0.1",
    port: Annotated[
        int,
        typer.Option(
            "--port", "-p", envvar="AGENT_RUNTIMES_PORT", help="Server port to query"
        ),
    ] = 8000,
    output: Annotated[
        OutputFormat,
        typer.Option("--output", "-o", help="Output format"),
    ] = OutputFormat.table,
) -> None:
    """
    List running agents on a server.

    Queries the agent-runtimes server API to get information about
    currently running agents.

    Examples:

        # List agents on default server (localhost:8000)
        agent-runtimes list-agents

        # List agents on a specific server
        agent-runtimes list-agents --host 0.0.0.0 --port 8080

        # Output as JSON
        agent-runtimes list-agents --output json

        # Using environment variables
        AGENT_RUNTIMES_HOST=0.0.0.0 AGENT_RUNTIMES_PORT=8080 agent-runtimes list-agents
    """
    try:
        list_agents_from_server(host=host, port=port, output=output)
    except ListAgentsError as e:
        typer.echo(f"Error: {e}", err=True)
        raise typer.Exit(1)


# ============================================================================
# list-specs command
# ============================================================================


@app.command("list-specs")
def list_specs(
    output: Annotated[
        SpecsOutputFormat,
        typer.Option("--output", "-o", help="Output format"),
    ] = SpecsOutputFormat.table,
) -> None:
    """
    List available agent specs from the library.

    Shows predefined agent templates that can be used when starting the server
    with --agent-id.

    Examples:

        # List available agent specs
        agent-runtimes list-specs

        # Output as JSON
        agent-runtimes list-specs --output json
    """
    list_agentspecs(output=output)


# ============================================================================
# mcp-servers-catalog command
# ============================================================================


@app.command("mcp-servers-catalog")
def mcp_servers_catalog(
    output: Annotated[
        CatalogOutputFormat,
        typer.Option("--output", "-o", help="Output format"),
    ] = CatalogOutputFormat.table,
) -> None:
    """
    List MCP servers from the catalog.

    Shows predefined MCP server configurations with their availability status.
    Availability depends on whether required environment variables are set.

    Examples:

        # List catalog MCP servers
        agent-runtimes mcp-servers-catalog

        # Output as JSON
        agent-runtimes mcp-servers-catalog --output json
    """
    list_mcp_servers_catalog(output=output)


# ============================================================================
# mcp-servers-config command
# ============================================================================


@app.command("mcp-servers-config")
def mcp_servers_config(
    output: Annotated[
        ConfigOutputFormat,
        typer.Option("--output", "-o", help="Output format"),
    ] = ConfigOutputFormat.table,
) -> None:
    """
    List MCP servers from the user's config file.

    Shows MCP servers configured in ~/.datalayer/mcp.json.

    Examples:

        # List config MCP servers
        agent-runtimes mcp-servers-config

        # Output as JSON
        agent-runtimes mcp-servers-config --output json
    """
    list_mcp_servers_config(output=output)


# ============================================================================
# start-mcp-servers command
# ============================================================================


@app.command("start-mcp-servers")
def start_mcp_servers_cmd(
    agent_id: Annotated[
        Optional[str],
        typer.Option(
            "--agent-id",
            "-a",
            help="The agent identifier (if not provided, operates on all agents)",
        ),
    ] = None,
    env_vars: Annotated[
        Optional[str],
        typer.Option(
            "--env-vars",
            "-e",
            help="Environment variables in format VAR1:VALUE1;VAR2:VALUE2",
        ),
    ] = None,
    host: Annotated[
        str,
        typer.Option("--host", "-h", help="Agent-runtimes server host"),
    ] = "127.0.0.1",
    port: Annotated[
        int,
        typer.Option("--port", "-p", help="Agent-runtimes server port"),
    ] = 8000,
) -> None:
    """
    Start MCP servers for running agent(s).

    Starts the catalog MCP servers configured for the specified agent,
    or for all agents if no agent-id is provided.

    Environment variables can be provided to configure the servers
    (e.g., API keys).

    If an agent has Codemode enabled, the toolset will be rebuilt
    to include the newly started servers as programmatic tools.

    Examples:

        # Start MCP servers for all agents
        agent-runtimes start-mcp-servers

        # Start MCP servers for a specific agent
        agent-runtimes start-mcp-servers --agent-id my-agent

        # Start with environment variables
        agent-runtimes start-mcp-servers --agent-id my-agent \\
            --env-vars "TAVILY_API_KEY:xxx;OTHER_KEY:yyy"

        # Start for all agents with environment variables
        agent-runtimes start-mcp-servers \\
            --env-vars "TAVILY_API_KEY:xxx"

        # Connect to a different server
        agent-runtimes start-mcp-servers --agent-id my-agent \\
            --host 0.0.0.0 --port 8080
    """
    try:
        parsed_env_vars = parse_env_vars(env_vars)
        result = start_agent_mcp_servers(
            agent_id=agent_id,
            env_vars=parsed_env_vars,
            host=host,
            port=port,
        )
        print_mcp_servers_result(result, operation="start")
    except AgentMcpServersError as e:
        typer.echo(f"Error: {e}", err=True)
        raise typer.Exit(code=1)
    except ValueError as e:
        typer.echo(f"Invalid input: {e}", err=True)
        raise typer.Exit(code=1)


# ============================================================================
# stop-mcp-servers command
# ============================================================================


@app.command("stop-mcp-servers")
def stop_mcp_servers_cmd(
    agent_id: Annotated[
        Optional[str],
        typer.Option(
            "--agent-id",
            "-a",
            help="The agent identifier (if not provided, operates on all agents)",
        ),
    ] = None,
    host: Annotated[
        str,
        typer.Option("--host", "-h", help="Agent-runtimes server host"),
    ] = "127.0.0.1",
    port: Annotated[
        int,
        typer.Option("--port", "-p", help="Agent-runtimes server port"),
    ] = 8000,
) -> None:
    """
    Stop MCP servers for running agent(s).

    Stops the catalog MCP servers configured for the specified agent,
    or for all agents if no agent-id is provided.

    Examples:

        # Stop MCP servers for all agents
        agent-runtimes stop-mcp-servers

        # Stop MCP servers for a specific agent
        agent-runtimes stop-mcp-servers --agent-id my-agent

        # Connect to a different server
        agent-runtimes stop-mcp-servers --agent-id my-agent \\
            --host 0.0.0.0 --port 8080
    """
    try:
        result = stop_agent_mcp_servers(
            agent_id=agent_id,
            host=host,
            port=port,
        )
        print_mcp_servers_result(result, operation="stop")
    except AgentMcpServersError as e:
        typer.echo(f"Error: {e}", err=True)
        raise typer.Exit(code=1)


if __name__ == "__main__":
    app()
