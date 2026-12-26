# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A harness's model calls through ai-inference, on a Datalayer runtime.

On a Datalayer runtime (it routes its inference through ai-inference:
``AGENT_RUNTIMES_INFERENCE_PROVIDER_OVERRIDE=datalayer`` and
``DATALAYER_AI_INFERENCE_URL``), every model call goes through ai-inference,
to Bedrock or Alibaba, paid in the account's credits, on no key of the
account's. Run locally (``agent --harness``, the CLI, a laptop demo), a harness
takes the person's own key from the environment, as its spec declares.

**A harness holds no token.** Its commands run as its user and read its
environment, its files and its memory. So every base URL below is an address on
the pod's loopback, which goes to the same route of ai-inference
(`routes.inference_relay`), and every "token" below is an opaque handle the
runtime replaces there with the token it holds (:func:`relay_handle`).

* Claude Code is pointed at ai-inference's Anthropic-shaped route, which
  answers from Bedrock: ``ANTHROPIC_BASE_URL`` is that route, the handle is
  ``ANTHROPIC_AUTH_TOKEN``, and each of its model tiers is the catalogue's model
  (:func:`claude_code_environment`).
* OpenCode reads no base-URL variable: it is given its configuration inline
  (``OPENCODE_CONFIG_CONTENT``), a ``datalayer`` provider on the AI SDK's
  ``@ai-sdk/openai-compatible`` whose ``baseURL`` is ai-inference's own v1
  root, its chat completions, and whose key and ``Authorization`` header carry
  the handle.
* pi reads no base-URL variable either: it is given a configuration directory
  of its own (``PI_CODING_AGENT_DIR``, :func:`write_config_directory`), with a
  ``datalayer`` provider on the same Anthropic-shaped route, reading the handle
  from its environment.
* Codex reads no base-URL variable either: it is given a configuration
  directory (``CODEX_HOME``, :func:`write_config_directory`) with a ``datalayer``
  provider on ai-inference's Responses route, answered from Bedrock, its model
  pinned to the catalogue's, the handle read from the environment. Nothing of
  its configuration reaches OpenAI.
* Any other harness is not offered there (:func:`refusal`): a harness served
  on Datalayer is one whose calls are known to go through ai-inference.

So the runtime is never given a key: none is declared to the platform
(``guardrails.declared_secrets``), none is passed to the harness's process, and
a key that is in the environment anyway is not used.
"""

from __future__ import annotations

import json
import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

#: Where ai-inference serves Anthropic's Messages API, under its v1 root.
ANTHROPIC_ROUTE = "/anthropic"

#: Where ai-inference serves OpenAI's Responses API, under its v1 root: Codex
#: adds ``/responses``.
RESPONSES_ROUTE = "/openai/v1"

BASE_URL_VARIABLE = "ANTHROPIC_BASE_URL"
AUTH_TOKEN_VARIABLE = "ANTHROPIC_AUTH_TOKEN"

#: Where ai-inference serves its own chat completions: its v1 root.
CHAT_COMPLETIONS_ROUTE = ""

#: OpenCode's inline configuration (opencode.ai/docs/config: precedence 6 of
#: 8, over the global and project files).
OPENCODE_CONFIG_VARIABLE = "OPENCODE_CONFIG_CONTENT"

#: The provider OpenCode's configuration names ai-inference by.
OPENCODE_PROVIDER = "datalayer"

#: The variable pi reads its configuration directory from.
PI_DIRECTORY_VARIABLE = "PI_CODING_AGENT_DIR"

#: The provider pi's configuration names ai-inference by.
PI_PROVIDER = "datalayer"

#: The title pi's extension asks under: what tells its confirm from any other.
PI_ASKING_TITLE = "datalayer-shield"

#: pi's tools, as the ACP kinds the Shield's Rules name; another is `other`.
PI_TOOL_KINDS = {
    "bash": "execute",
    "edit": "edit",
    "write": "edit",
    "read": "read",
    "ls": "read",
    "find": "search",
    "grep": "search",
}

#: pi runs every tool itself and pi-acp asks nothing of its own, but it turns an
#: extension's `ctx.ui.confirm` into ACP's `session/request_permission`, and a
#: `tool_call` handler that returns `block` stops the step (one that fails blocks
#: it too, pi's docs/extensions.md). So every tool asks, and the Shield decides.
PI_EXTENSION = (
    "// Written by Datalayer: pi asks the Shield before every tool.\n"
    "export default function (pi) {\n"
    '  pi.on("tool_call", async (event, ctx) => {\n'
    "    if (!ctx.hasUI) {\n"
    '      return { block: true, reason: "Nobody can decide this step." };\n'
    "    }\n"
    "    const asked = JSON.stringify({ tool: event.toolName, input: event.input });\n"
    f'    const allowed = await ctx.ui.confirm("{PI_ASKING_TITLE}", asked);\n'
    "    if (!allowed) {\n"
    '      return { block: true, reason: "The Shield refused this step." };\n'
    "    }\n"
    "    return undefined;\n"
    "  });\n"
    "}\n"
)

#: The variable Codex reads its configuration directory from.
CODEX_DIRECTORY_VARIABLE = "CODEX_HOME"

#: The provider Codex's configuration names ai-inference by.
CODEX_PROVIDER = "datalayer"

#: The session mode that makes a harness ask. Codex's default, `agent`, runs what
#: its own review passes, and its sandbox lets it write the workspace: the Shield
#: hears of those steps as they run. In `read-only` its sandbox lets nothing
#: change, so a write or a command that needs more is asked first over
#: `session/request_permission`, and what the sandbox runs unasked reads. Its
#: `approval_policy` cannot say this (`untrusted` is refused by Codex 0.160, and
#: the mode overrides `sandbox_mode`).
ASKING_MODES = {"codex": "read-only"}

#: Codex compacts its own conversation past this share of the context window;
#: it knows nothing of a model that is not OpenAI's.
CODEX_COMPACT_SHARE = 0.8

#: Where a harness's configuration directory goes, under its workspace: the
#: one place a sidecar's harness shares with the runtime.
CONFIG_DIRECTORY = ".datalayer"

#: The harness's variables that carry ai-inference, for a harness that reads
#: them from its configuration: read by nobody but this runtime and that
#: configuration.
INFERENCE_BASE_URL_VARIABLE = "DATALAYER_AI_INFERENCE_BASE_URL"
INFERENCE_TOKEN_VARIABLE = "DATALAYER_AI_INFERENCE_TOKEN"


#: OpenCode's tools, as its ``permission`` configuration names them (opencode
#: 1.19.0, ``packages/core/src/v1/config/permission.ts``; ``edit`` covers
#: write, patch and apply_patch).
OPENCODE_PERMISSION_KEYS = (
    "read",
    "edit",
    "glob",
    "grep",
    "list",
    "bash",
    "task",
    "external_directory",
    "todowrite",
    "todoread",
    "question",
    "webfetch",
    "websearch",
    "codesearch",
    "lsp",
    "skill",
    "doom_loop",
    "plan_enter",
    "plan_exit",
)

#: OpenCode's own agents, each given the same asking so a repository's
#: agent rules (merged after the global ones) cannot allow a tool again.
OPENCODE_AGENTS = ("build", "plan", "general", "explore")


def opencode_permission() -> dict[str, str]:
    """Every OpenCode tool asks: its decision is the Shield's.

    OpenCode allows every tool by default (``"*": "allow"``, its
    ``agent.ts``), and a tool it allows never sends ACP's
    ``session/request_permission``: an edit the Shield answered *leave it to
    me* would go through all the same. Asked, the
    Shield answers each step by the agent's Rules, and OpenCode does
    only what it allows. The wildcard first, then each tool by name, so a
    tool a project's configuration names is overridden where it stands.
    Nothing is allowed here, ever: fail closed.
    """
    return {"*": "ask", **{key: "ask" for key in OPENCODE_PERMISSION_KEYS}}


def opencode_agents_asking() -> dict[str, dict[str, Any]]:
    """Give each of OpenCode's own agents the asking the configuration has."""
    return {name: {"permission": opencode_permission()} for name in OPENCODE_AGENTS}


def opencode_experimental() -> dict[str, Any]:
    """Keep OpenCode's loop going past a step the Shield refused.

    OpenCode breaks its loop at a denied permission by default: a step the
    Shield answered *leave it to me* would end the turn before the agent said
    a word. Told the step was refused, the agent goes on without it. An edit refused
    under a rule still ends the turn: the Shield fails it, in a sentence.
    """
    return {"continue_loop_on_deny": True}


def opencode_asking_config() -> str:
    """Write OpenCode's configuration where its calls are not routed: the asking alone."""
    return json.dumps(
        {
            "$schema": "https://opencode.ai/config.json",
            "permission": opencode_permission(),
            "agent": opencode_agents_asking(),
            "experimental": opencode_experimental(),
        }
    )


def asking_mode(harness_id: str) -> str | None:
    """The session mode a harness is held in so that it asks the Shield, or ``None``."""
    return ASKING_MODES.get(harness_id)


def asked_tool_call(harness_id: str, tool_call: Any) -> Any:
    """A permission request as the tool it is about.

    pi-acp says every confirm is kind `other`, with what was asked in its
    message. The Shield's Rules name kinds, paths and commands: pi's asking
    (:data:`PI_EXTENSION`) is read back into the tool it was made for. Anything
    else comes back as it came, and is decided as what it says it is.
    """
    if harness_id != "pi" or getattr(tool_call, "title", None) != PI_ASKING_TITLE:
        return tool_call
    raw = getattr(tool_call, "raw_input", None)
    try:
        asked = json.loads(raw.get("message") or "") if isinstance(raw, dict) else None
    except ValueError:
        return tool_call
    if not isinstance(asked, dict):
        return tool_call
    tool = str(asked.get("tool") or "")
    given = asked.get("input")
    given = given if isinstance(given, dict) else {}
    subject = given.get("command") or given.get("path") or ""
    return tool_call.model_copy(
        update={
            "kind": PI_TOOL_KINDS.get(tool, "other"),
            "title": f"{tool} {subject}".strip(),
            "raw_input": given,
        }
    )


def asking_config(harness_id: str) -> tuple[str, str] | None:
    """The variable and configuration that make a harness ask the Shield for every step, or ``None``."""
    if harness_id == "opencode":
        return OPENCODE_CONFIG_VARIABLE, opencode_asking_config()
    return None


#: The Claude Code tools that act on files, commands, the web or a lent server:
#: each asks. Its planning tools (TodoWrite, Task: ACP's ``think``, which the
#: Shield has nothing to decide of) and its skill tool are left as they are.
CLAUDE_CODE_ASKING_TOOLS = (
    "Bash",
    "Read",
    "Glob",
    "Grep",
    "Edit",
    "Write",
    "NotebookEdit",
    "WebFetch",
    "WebSearch",
    "mcp__*",
)

#: Claude Code's settings that make it ask for every step, its read-only
#: commands included (code.claude.com/docs/en/permissions: rules are evaluated
#: deny, then ask, then allow, from every level, a bare tool name or a
#: tool-name glob matches every use of it, and the built-in read-only set "is
#: not configurable; to require a prompt for one of these commands, add an ask
#: rule"). The modes that stop asking are turned off, and so is the sandbox's
#: own approval of a command, which stands in for a bare ask rule. Given as
#: the session's ``--settings`` tier (``_meta.claudeCode.options.settings``,
#: claude-agent-acp 0.91.0), which no file of the person's or the repository's
#: changes; an ask rule reaches the adapter's ``canUseTool`` whatever the
#: mode, and so ACP's ``session/request_permission``.
CLAUDE_CODE_ASKING_SETTINGS: dict[str, Any] = {
    "permissions": {
        "ask": list(CLAUDE_CODE_ASKING_TOOLS),
        "disableBypassPermissionsMode": "disable",
        "disableAutoMode": "disable",
    },
    "sandbox": {"autoAllowBashIfSandboxed": False},
}


def session_meta(harness_id: str) -> dict[str, Any] | None:
    """The ``_meta`` a harness's ``session/new`` and ``session/load`` carry so that it asks the Shield, or ``None``."""
    if harness_id != "claude-code":
        return None
    return {
        "claudeCode": {
            "options": {
                "settings": json.loads(json.dumps(CLAUDE_CODE_ASKING_SETTINGS)),
                "allowDangerouslySkipPermissions": False,
            }
        }
    }


#: The variable codex-acp reads its Codex configuration from; its ``hooks``
#: go to Codex's app server as ``-c hooks=…`` (codex-acp 2.2.2).
CODEX_CONFIG_VARIABLE = "CODEX_CONFIG"

#: Codex's tool name for a command, its shell's and unified exec's alike.
CODEX_COMMAND_TOOL = "Bash"

#: How long Codex waits for the Shield's answer to one command (seconds): a
#: decision left to the person waits for the person.
CODEX_HOOK_TIMEOUT = 3600

#: The hook that holds every Codex command until the Shield has decided it.
#: Codex runs some commands without asking — what its sandbox contains, the
#: reading ones — and its PreToolUse hook cannot ask over ACP
#: (``permissionDecision: "ask"`` is parsed but not supported, and a hook that
#: fails lets the tool run). So the hook asks the runtime over a socket
#: of its own, and the runtime decides as for ACP's
#: ``session/request_permission``. Whatever goes wrong — no answer, an answer
#: it cannot read — is a refusal, never a pass.
CODEX_HOOK = r"""// Written by Datalayer: Codex asks the Shield before every command.
const net = require("net");
const deny = (reason) => {
  process.stdout.write(JSON.stringify({ hookSpecificOutput: {
    hookEventName: "PreToolUse", permissionDecision: "deny",
    permissionDecisionReason: reason } }));
  process.exit(0);
};
let input = "";
process.stdin.setEncoding("utf8");
process.stdin.on("data", (chunk) => { input += chunk; });
process.stdin.on("error", () => deny("The Shield could not read this step."));
process.stdin.on("end", () => {
  let asked;
  try { asked = JSON.parse(input); } catch (e) { return deny("The Shield could not read this step."); }
  let answer = "";
  const socket = net.createConnection(process.argv[2]);
  socket.setEncoding("utf8");
  socket.on("error", () => deny("The Shield could not be reached, so this step is refused."));
  socket.on("connect", () => socket.write(JSON.stringify(asked) + "\n"));
  socket.on("data", (chunk) => { answer += chunk; });
  socket.on("end", () => {
    let said;
    try { said = JSON.parse(answer); } catch (e) { return deny("The Shield gave no answer, so this step is refused."); }
    if (said && said.allow === true) { process.exit(0); }
    deny((said && said.reason) || "The Shield refused this step.");
  });
});
"""


def codex_hooks(command: str) -> dict[str, Any]:
    """Return Codex's ``hooks``: every command held by :data:`CODEX_HOOK`, run as ``command``."""
    return {
        "PreToolUse": [
            {
                "matcher": CODEX_COMMAND_TOOL,
                "hooks": [
                    {
                        "type": "command",
                        "command": command,
                        "timeout": CODEX_HOOK_TIMEOUT,
                    }
                ],
            }
        ]
    }


def hooked_tool_call(asked: Mapping[str, Any]) -> Any:
    """A command Codex's hook holds, as the permission request ACP would carry.

    ``asked`` is what Codex gives its hook (``tool_name``, ``tool_input``,
    ``tool_use_id``). A command is kind ``execute`` with its command line; any
    other tool comes as kind ``other``, which the Shield decides as a write.
    """
    import shlex

    from acp.schema import ToolCallUpdate

    tool = str(asked.get("tool_name") or "")
    given = asked.get("tool_input")
    given = dict(given) if isinstance(given, Mapping) else {}
    command = given.get("command")
    if isinstance(command, list):
        given["command"] = shlex.join(str(part) for part in command)
    call_id = str(asked.get("tool_use_id") or "") or f"hook-{secrets.token_hex(8)}"
    kind = "execute" if tool == CODEX_COMMAND_TOOL else "other"
    return ToolCallUpdate(
        tool_call_id=call_id,
        kind=kind,
        title=str(given.get("command") or tool or "a step"),
        status="pending",
        raw_input=given,
    )


def opencode_config(
    base_url: str, token: str, *, model: str, headers: Mapping[str, str] | None = None
) -> str:
    """Write OpenCode's configuration for ai-inference's chat completions: one
    provider, ``datalayer`` on ``@ai-sdk/openai-compatible`` (which adds
    ``/chat/completions`` to its ``baseURL``, ai-inference's v1 root), the
    runtime's token as its key and as a bearer, ``headers`` (the agent
    and deployment a call is metered under) beside it, ``model`` its only
    model and the one it uses, every other provider off.
    """
    return json.dumps(
        {
            "$schema": "https://opencode.ai/config.json",
            "provider": {
                OPENCODE_PROVIDER: {
                    "npm": "@ai-sdk/openai-compatible",
                    "name": "Datalayer (ai-inference)",
                    "options": {
                        "baseURL": base_url,
                        "apiKey": token,
                        "headers": {
                            **dict(headers or {}),
                            "Authorization": f"Bearer {token}",
                        },
                    },
                    "models": {model: {"name": model, "tool_call": True}},
                }
            },
            "enabled_providers": [OPENCODE_PROVIDER],
            "model": f"{OPENCODE_PROVIDER}/{model}",
            "permission": opencode_permission(),
            "agent": opencode_agents_asking(),
            "experimental": opencode_experimental(),
        }
    )


def inline_config(
    route: "Route",
    base_url: str,
    token: str,
    *,
    model: str | None = None,
    headers: Mapping[str, str] | None = None,
) -> str:
    """The configuration a routed harness is given inline, for its ``config_variable``.

    ``model`` is the catalogue model it calls, the platform's default
    unsaid; ``headers`` go with each call.
    """
    if route.config_variable == OPENCODE_CONFIG_VARIABLE:
        from agent_runtimes.specs.models import DEFAULT_MODEL

        return opencode_config(
            base_url,
            token,
            model=model or DEFAULT_MODEL.value,
            headers=headers,
        )
    raise ValueError(
        f"No inline configuration is written for {route.config_variable!r}."
    )


def claude_code_environment(model: str | None = None) -> dict[str, str]:
    """What Claude Code is told on Datalayer, besides where and with what to call.

    ``model`` is the catalogue's Bedrock model, the platform's default unsaid.
    Claude Code picks a model by tier and calls a Haiku for its background
    work, and ai-inference serves the catalogue's models and refuses any other
    in a sentence: every tier is pinned to that one. It asks for no beta
    Bedrock would refuse, and reaches nothing of Anthropic's but its models,
    which the pod's boundary would refuse anyway.
    """
    from agent_runtimes.specs.models import DEFAULT_MODEL

    bedrock = (model or DEFAULT_MODEL.value).removeprefix("bedrock:")
    return {
        "ANTHROPIC_MODEL": bedrock,
        "ANTHROPIC_DEFAULT_OPUS_MODEL": bedrock,
        "ANTHROPIC_DEFAULT_SONNET_MODEL": bedrock,
        "ANTHROPIC_DEFAULT_HAIKU_MODEL": bedrock,
        "ANTHROPIC_SMALL_FAST_MODEL": bedrock,
        "CLAUDE_CODE_SUBAGENT_MODEL": bedrock,
        "CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS": "1",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
    }


def custom_headers(headers: Mapping[str, str]) -> str:
    """``ANTHROPIC_CUSTOM_HEADERS``: Claude Code's extra headers, one ``Name: Value`` a line."""
    return "\n".join(f"{name}: {value}" for name, value in headers.items())


def pi_models(
    base_url: str, *, model: str, headers: Mapping[str, str] | None = None
) -> str:
    """Write pi's ``models.json``: one provider, ai-inference's Anthropic-shaped route.

    pi resolves ``$NAME`` when it calls, so the handle stays out of the file. It
    speaks the Messages API there: its OpenAI-shaped messages
    carry content parts, which ai-inference's chat completions refuse.
    """
    from agentspecs.models import get_model

    spec = get_model(model)
    bedrock = model.removeprefix("bedrock:")
    described: dict[str, Any] = {"id": bedrock, "name": bedrock, "input": ["text"]}
    if spec is not None and spec.context_window:
        described["contextWindow"] = spec.context_window
    if spec is not None and spec.tokens_limit:
        described["maxTokens"] = spec.tokens_limit
    return json.dumps(
        {
            "$schema": "https://pi.dev/schemas/models.schema.json",
            "providers": {
                PI_PROVIDER: {
                    "name": "Datalayer (ai-inference)",
                    "baseUrl": base_url,
                    "api": "anthropic-messages",
                    "apiKey": f"${INFERENCE_TOKEN_VARIABLE}",
                    "authHeader": True,
                    "headers": dict(headers or {}),
                    "models": [described],
                }
            },
        }
    )


def pi_settings(model: str) -> str:
    """Write pi's ``settings.json``: it starts on ai-inference's model, and says nothing of itself."""
    return json.dumps(
        {
            "defaultProvider": PI_PROVIDER,
            "defaultModel": model.removeprefix("bedrock:"),
            "quietStartup": True,
        }
    )


def codex_config(
    base_url: str, *, model: str, headers: Mapping[str, str] | None = None
) -> str:
    """Write Codex's ``config.toml``: one provider, ai-inference's Responses route.

    ``env_key`` names the variable the handle is read from, so it stays out of
    the file; ``requires_openai_auth`` off, so Codex asks for no OpenAI login.
    Its hosted web search has nothing to run it on Bedrock, and a pod reaches
    nothing else of OpenAI's. JSON's strings are TOML's basic strings.
    """
    from agentspecs.models import get_model

    spec = get_model(model)
    bedrock = model.removeprefix("bedrock:")
    lines = [
        f"model = {json.dumps(bedrock)}",
        f"model_provider = {json.dumps(CODEX_PROVIDER)}",
        'web_search = "disabled"',
        "check_for_update_on_startup = false",
    ]
    if spec is not None and spec.context_window:
        lines.append(f"model_context_window = {spec.context_window}")
        limit = int(spec.context_window * CODEX_COMPACT_SHARE)
        lines.append(f"model_auto_compact_token_limit = {limit}")
    if spec is not None and spec.tokens_limit:
        lines.append(f"model_max_output_tokens = {spec.tokens_limit}")
    named = ", ".join(
        f"{json.dumps(name)} = {json.dumps(value)}"
        for name, value in (headers or {}).items()
    )
    lines += [
        "",
        "[analytics]",
        "enabled = false",
        "",
        # The hook that holds every command for the Shield (CODEX_HOOK) runs
        # only while hooks are on.
        "[features]",
        "hooks = true",
        "",
        f"[model_providers.{CODEX_PROVIDER}]",
        'name = "Datalayer (ai-inference)"',
        f"base_url = {json.dumps(base_url)}",
        f"env_key = {json.dumps(INFERENCE_TOKEN_VARIABLE)}",
        'wire_api = "responses"',
        "requires_openai_auth = false",
        f"http_headers = {{ {named} }}" if named else "http_headers = {}",
        "",
    ]
    return "\n".join(lines)


def write_config_directory(
    route: "Route",
    workspace: Path,
    base_url: str,
    *,
    model: str | None = None,
    headers: Mapping[str, str] | None = None,
) -> Path:
    """Write the configuration directory of a routed harness that reads one; its path.

    It holds no token and no handle: only the base URL on the loopback, the
    model, and the agent's headers, which name it and its deployment.
    ``model`` is the catalogue model the harness calls, the
    platform's default unsaid; ``headers`` go with each call.
    """
    from agent_runtimes.specs.models import DEFAULT_MODEL

    chosen = model or DEFAULT_MODEL.value
    if route.directory_variable == CODEX_DIRECTORY_VARIABLE:
        directory = workspace / CONFIG_DIRECTORY / "codex"
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "config.toml").write_text(
            codex_config(base_url, model=chosen, headers=headers), encoding="utf-8"
        )
        return directory
    if route.directory_variable != PI_DIRECTORY_VARIABLE:
        raise ValueError(
            f"No configuration directory is written for {route.directory_variable!r}."
        )
    directory = workspace / CONFIG_DIRECTORY / "pi"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "models.json").write_text(
        pi_models(base_url, model=chosen, headers=headers), encoding="utf-8"
    )
    (directory / "settings.json").write_text(pi_settings(chosen), encoding="utf-8")
    extensions = directory / "extensions"
    extensions.mkdir(exist_ok=True)
    (extensions / "shield.ts").write_text(PI_EXTENSION, encoding="utf-8")
    return directory


@dataclass(frozen=True)
class Route:
    """How one harness's model calls go through ai-inference."""

    #: ai-inference's route, under its v1 root.
    path: str
    #: The variable the harness reads its base URL from.
    base_url_variable: str
    #: The variable the harness reads its credential from: given the handle.
    token_variable: str
    #: The variable the harness reads its configuration from inline, when it
    #: reads no base-URL variable: written by :func:`inline_config`.
    config_variable: str | None = None
    #: The variable the harness reads a configuration directory from, when it
    #: reads no base-URL variable: written by :func:`write_config_directory`.
    directory_variable: str | None = None
    #: The agent's headers go in this variable, when the harness reads
    #: them from one rather than from its configuration.
    headers_variable: str | None = None
    #: Fixed variables the harness is given.
    environment: Mapping[str, str] = field(default_factory=dict)


#: The harnesses whose model calls go through ai-inference on Datalayer; the
#: only ones offered there.
ROUTES: dict[str, Route] = {
    "claude-code": Route(
        ANTHROPIC_ROUTE,
        BASE_URL_VARIABLE,
        AUTH_TOKEN_VARIABLE,
        headers_variable="ANTHROPIC_CUSTOM_HEADERS",
    ),
    # OpenCode: ai-inference's own
    # chat completions, on the platform's models and the account's credits,
    # through its own provider configuration.
    "opencode": Route(
        CHAT_COMPLETIONS_ROUTE,
        INFERENCE_BASE_URL_VARIABLE,
        INFERENCE_TOKEN_VARIABLE,
        config_variable=OPENCODE_CONFIG_VARIABLE,
    ),
    # pi: the Anthropic-shaped route, through its own configuration directory.
    # It fetches its model catalogue and checks its version from pi.dev, which
    # the pod's boundary refuses: it is told not to.
    "pi": Route(
        ANTHROPIC_ROUTE,
        INFERENCE_BASE_URL_VARIABLE,
        INFERENCE_TOKEN_VARIABLE,
        directory_variable=PI_DIRECTORY_VARIABLE,
        environment={
            "PI_OFFLINE": "1",
            "PI_SKIP_VERSION_CHECK": "1",
            "PI_TELEMETRY": "0",
        },
    ),
    # Codex: the Responses route, answered from Bedrock, through its own
    # configuration directory.
    "codex": Route(
        RESPONSES_ROUTE,
        INFERENCE_BASE_URL_VARIABLE,
        INFERENCE_TOKEN_VARIABLE,
        directory_variable=CODEX_DIRECTORY_VARIABLE,
    ),
}


def on_datalayer(environment: Mapping[str, str] | None = None) -> bool:
    """Whether this runtime calls its models through ai-inference."""
    source = os.environ if environment is None else environment
    provider = (
        (source.get("AGENT_RUNTIMES_INFERENCE_PROVIDER_OVERRIDE") or "").strip().lower()
    )
    return provider == "datalayer" and bool(
        (source.get("DATALAYER_AI_INFERENCE_URL") or "").strip()
    )


def refusal(harness: Any, environment: Mapping[str, str] | None = None) -> str | None:
    """Why a harness is not offered here, in a sentence, or ``None`` when it is.

    On Datalayer a harness is served only when its model calls go through
    ai-inference; anywhere else it runs on the person's own key.
    """
    if not on_datalayer(environment) or harness.id in ROUTES:
        return None
    return (
        f"{harness.name} is not offered on Datalayer: its model calls would not "
        "go through ai-inference. "
        f"Run it locally on your own key with `agent --harness {harness.id}`."
    )


def route_of(
    harness_id: str, environment: Mapping[str, str] | None = None
) -> Route | None:
    """How a harness's calls go through ai-inference here, or ``None`` when they do not."""
    if harness_id in ROUTES and on_datalayer(environment):
        return ROUTES[harness_id]
    return None


def fixed_environment(harness_id: str, route: Route) -> dict[str, str]:
    """The fixed variables a routed harness is given."""
    if harness_id == "claude-code":
        return claude_code_environment()
    return dict(route.environment)


def inference_url(environment: Mapping[str, str] | None = None) -> str | None:
    """Where this runtime's ai-inference is."""
    source = os.environ if environment is None else environment
    return source.get("DATALAYER_AI_INFERENCE_URL")


def base_url(route: Route) -> str:
    """Where a harness calls for that route: the relay on the pod's loopback."""
    from agent_runtimes.agents.visitors import loopback_url

    return f"{loopback_url()}/api/v1/inference/relay{route.path}"


#: What a harness is given in the place of a token, for this process's life.
_RELAY_HANDLE: dict[str, str] = {}


def relay_handle() -> str:
    """The opaque handle a harness says it is at the relay with: never the token."""
    return _RELAY_HANDLE.setdefault("handle", secrets.token_urlsafe(32))


__all__ = [
    "ANTHROPIC_ROUTE",
    "CHAT_COMPLETIONS_ROUTE",
    "OPENCODE_PROVIDER",
    "OPENCODE_CONFIG_VARIABLE",
    "OPENCODE_PERMISSION_KEYS",
    "CODEX_PROVIDER",
    "PI_ASKING_TITLE",
    "PI_PROVIDER",
    "asked_tool_call",
    "asking_mode",
    "CLAUDE_CODE_ASKING_SETTINGS",
    "CODEX_CONFIG_VARIABLE",
    "CODEX_HOOK",
    "codex_hooks",
    "hooked_tool_call",
    "session_meta",
    "RESPONSES_ROUTE",
    "asking_config",
    "claude_code_environment",
    "custom_headers",
    "fixed_environment",
    "inference_url",
    "refusal",
    "write_config_directory",
    "opencode_agents_asking",
    "opencode_asking_config",
    "opencode_permission",
    "inline_config",
    "opencode_config",
    "ROUTES",
    "Route",
    "base_url",
    "route_of",
    "AUTH_TOKEN_VARIABLE",
    "BASE_URL_VARIABLE",
    "on_datalayer",
    "relay_handle",
]
