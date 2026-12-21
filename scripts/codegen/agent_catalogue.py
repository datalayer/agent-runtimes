#!/usr/bin/env python3
# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""
The agent catalogue and the action classes, written by ``generate_agents.py``.

Every agent (``schema: agent/v1``, ``agentspecs/agents``) as its spec says
it: a chat, a widget, a decision or a worker, with its interface, rules,
evals and a place to run. Each is validated and resolved here by
``agentspecs`` itself — what it says over the agent it ``extends`` merged —
and arrives flat, with its layout said and with what it names that is not
enabled (``setup``). How it runs is its run view (``Agentspec``,
``agent_runtimes.specs.agents``), generated beside it from the same YAML.

A rule is written in a person's words and enforced on what a tool does, so
the classes of action travel with the agents: this module also writes what
every tool of the catalogue and every MCP server's tools do — read, write,
send, buy, delete, publish — read from ``agentspecs.actions``.

How each was built travels beside it (``AGENT_BUILT``), since a spec does
not hold it: ``python`` when ``agents/<id>/app.py`` sits beside its spec,
``canvas`` when its page says it was composed on the Canvas
(``composed_by: canvas``), else ``written``.
"""

import json
import sys
from pathlib import Path
from typing import Any

from agentspecs_clone import import_from_clone
from versioning import ensure_spec_version, version_suffix

#: The keys of an agent spec, as TypeScript spells them. Keys inside a surface's
#: components are the protocol's own and are left alone.
CAMEL = {
    "applies_to": "appliesTo",
    "ready_at": "readyAt",
    "keep_for": "keepFor",
    "retention_days": "retentionDays",
    "suggest_tests": "suggestTests",
    "composed_by": "composedBy",
    "composed_at": "composedAt",
    "min_confidence": "minConfidence",
    "decision_model": "decisionModel",
    "backend_tools": "backendTools",
    "frontend_tools": "frontendTools",
    "code_tools": "codeTools",
    "mcp_servers": "mcpServers",
    "system_prompt": "systemPrompt",
    "system_prompt_append": "systemPromptAppend",
    "welcome_message": "welcomeMessage",
    "unavailable_because": "unavailableBecause",
    "signed_fetch": "signedFetch",
    "task_count": "taskCount",
    "avatar_alone": "avatarAlone",
    "composer_portal_disabled": "composerPortalDisabled",
    "plugin_manager_disabled": "pluginManagerDisabled",
    "settings_ui": "settingsUi",
    "custom_components": "customComponents",
    "custom_ui": "customUi",
    # Personal Agent Protocol (pap.connections[], pap.company, its operations).
    "sign_in": "signIn",
    "signed_out": "signedOut",
    "sign_in_disabled": "signInDisabled",
    "publish_skills": "publishSkills",
    "web_unscoped": "webUnscoped",
    "web_disabled": "webDisabled",
    "personal_agents": "personalAgents",
    "registered_agents": "registeredAgents",
    # Its company scopes' hints and excluded tasks (PAP draft 0.3).
    "personal_data": "personalData",
    "excluded_tasks": "excludedTasks",
    "operation_id": "operationId",
}

#: The keys whose value is carried as it is written: a component tree, weights
#: and a sample's metrics by name.
VERBATIM = ("components", "weights", "metrics")

#: The keys whose value is a JSON Schema, kept whole as the spec's readers
#: keep it: its keys as written and its nulls too (`default: null` says
#: something there).
WHOLE = ("settings", "settings_ui")


def _flat(text: Any) -> str:
    """
    Return a text with each of its lines on one line.

    Its paragraphs are kept, as the spec's readers keep them.
    """
    lines = (" ".join(line.split()) for line in str(text or "").split("\n"))
    return "\n".join(lines).strip()


def built_of(specs_dir: Path, identity: str, agent: Any) -> str:
    """How an agent was built: `python`, `canvas` or `written`."""
    if (specs_dir / identity / "app.py").is_file():
        return "python"
    surface = agent.interface.surface
    if surface is not None and surface.composed_by == "canvas":
        return "canvas"
    return "written"


def python_of(specs_dir: Path, identity: str) -> str | None:
    """Each agent in Python, as the example pages show it.

    Its own ``app.py`` when it was built in Python; otherwise the file `agent
    specs eject` writes from its spec, so an example can be read in Python.
    None for a spec an ``app.py`` cannot hold as it is written (a backslash or
    triple quotes in its words): its page shows its spec alone.
    """
    from agent_runtimes.agents.scaffold import InitRefused, eject_text  # noqa: PLC0415

    code = specs_dir / identity / "app.py"
    if code.is_file():
        return code.read_text()
    try:
        return eject_text((specs_dir / f"{identity}.yaml").read_text()).code
    except InitRefused:
        return None


def catalogue_keys() -> set[str]:
    """The keys the catalogue carries: the runtime's `AgentSpec`'s, as spelt in a spec."""
    from agent_runtimes.types import AgentSpec  # noqa: PLC0415

    return {field.alias or name for name, field in AgentSpec.model_fields.items()} - {
        "resets"
    }


def load_specs(specs_dir: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Every agent, validated and flat, as plain data — and the action classes."""
    agents_module = import_from_clone(specs_dir, "agents")
    actions_module = sys.modules["agentspecs.actions"]
    written = agents_module.load_agents(specs_dir)
    keys = catalogue_keys()
    specs: list[dict[str, Any]] = []
    behaviours: dict[str, dict[str, str]] = {}
    escalations: dict[str, dict[str, Any]] = {}
    sources: dict[str, Any] = {}
    built: dict[str, str] = {}
    python: dict[str, str] = {}
    for identity in sorted(written):
        agent = agents_module.resolve_agent(written[identity])
        spec = {
            key: value
            for key, value in agent.model_dump(mode="json", by_alias=True).items()
            if key in keys
        }
        # The agent it builds on, as it was written: the run view of an agent
        # that is not in the catalogue is the one it extends.
        spec["extends"] = written[identity].extends
        spec["interface"]["layout"] = agent.layout.value
        spec["record"]["retention_days"] = agent.record.retention_days
        # What it names, and the agent it extends when that one is not enabled.
        spec["setup"] = list(
            dict.fromkeys(
                [
                    *agents_module.agent_setup(written[identity]),
                    *agents_module.agent_setup(agent),
                ]
            )
        )
        # What it says `null`: what it extends is reset, not inherited.
        if written[identity].resets:
            spec["resets"] = list(written[identity].resets)
        # A connection says `lent` only when its owner lends it, as TypeScript does.
        for connection in spec.get("mcp_servers") or []:
            if not connection["lent"]:
                del connection["lent"]
        # What TypeScript reads only when it is said: off, or none.
        deployment = spec.get("deployment") or {}
        if (deployment.get("hosted") or {}).get("avatar_alone") is False:
            del deployment["hosted"]["avatar_alone"]
        if deployment.get("embedded") and deployment["embedded"].get("host") is None:
            del deployment["embedded"]["host"]
        # The Composer button is every chat's: only an agent leaving it out says so.
        if spec["interface"].get("composer_portal_disabled") is False:
            del spec["interface"]["composer_portal_disabled"]
        # So is the plugins manager's button: only an agent leaving it out says so.
        if spec["interface"].get("plugin_manager_disabled") is False:
            del spec["interface"]["plugin_manager_disabled"]
        behaviours[identity] = {
            tool: behaviour.value
            for tool, behaviour in sorted(agents_module.tool_behaviours(agent).items())
        }
        escalations[identity] = dict(
            sorted(agents_module.tool_escalations(agent).items())
        )
        sources[identity] = agents_module.dump_agent(written[identity])
        built[identity] = built_of(specs_dir, identity, agent)
        ejected = python_of(specs_dir, identity)
        if ejected is not None:
            python[identity] = ejected
        for rule in spec["rules"]:
            rule["applies_to"] = (
                [rule["applies_to"]]
                if isinstance(rule["applies_to"], str)
                else rule["applies_to"]
            )
        # A suggestion offered under a category names it; its marks only when said.
        for suggestion in [
            *spec["suggestions"],
            *(
                item
                for profile in spec["interface"]["profiles"]
                for item in profile["suggestions"]
            ),
        ]:
            for key in ("category", "summary", "emoji", "icon"):
                if not suggestion.get(key):
                    suggestion.pop(key, None)
        # A case decided by code names it; the others say nothing of it.
        for case in spec["evals"]["cases"]:
            if not case.get("code"):
                case.pop("code", None)
            # A case given files names them; the others say nothing of them.
            if not case.get("files"):
                case.pop("files", None)
            # A conversation says its turns, each by what it does (`say`,
            # `choose`, or `press` with its payload); a case of one message
            # says none, and its `ask` is empty when it has them.
            if not case.get("turns"):
                case.pop("turns", None)
            for turn in case.get("turns", []):
                for key in ("say", "choose", "press", "payload"):
                    if not turn.get(key):
                        turn.pop(key, None)
        # Components of its own: said only when it has some.
        if not spec["interface"].get("custom_components"):
            spec["interface"].pop("custom_components", None)
        # The UI its builder defined without code: said only when it has some.
        if not spec.get("custom_ui"):
            spec.pop("custom_ui", None)
        # Personal Agent Protocol only when the agent says something of it:
        # a spec that does not mention `pap` reads back with none (the TypeScript
        # reader's rule), so the catalogue leaves the defaults out too.
        if "pap" in spec and spec["pap"] == type(agent.pap)().model_dump(
            mode="json", by_alias=True
        ):
            spec.pop("pap")
        else:
            # Its PAP operations, derived from its `openapi` (never written in a spec),
            # carried in the catalogue for its readers.
            spec["pap"]["company"]["operations"] = [
                operation.model_dump(mode="json")
                for operation in agent.pap.company.operations
            ]
        # `openapi` only when it has one.
        if spec.get("openapi") is None:
            spec.pop("openapi", None)
        # PACT, commerce, signed fetch and A2A's extensions the same way.
        for block in ("pact", "commerce", "signed_fetch", "a2a"):
            if block in spec and spec[block] == type(
                getattr(agent, block)
            )().model_dump(mode="json", by_alias=True):
                spec.pop(block)
        for key in ("description", "system_prompt", "goal", "welcome_message"):
            spec[key] = _flat(spec.get(key))
        ensure_spec_version(spec)
        specs.append(spec)

    tools = {
        identity: [item.value for item in actions_module.tool_classes(tool)]
        for identity, tool in sorted(actions_module.tool_specs().items())
    }
    servers: dict[str, Any] = {}
    for identity, server in sorted(actions_module.server_specs().items()):
        declared = server.get("actions") or {}
        names = list(declared.get("tools") or {})
        conditions = {
            name: [
                condition.as_data()
                for condition in actions_module.server_tool_conditions(server, name)
            ]
            for name in names
        }
        servers[identity] = {
            "checked": declared.get("checked") or None,
            "default": [
                item.value
                for item in actions_module.classes_from(declared.get("default"))
            ],
            # What each tool does of its own, whatever it is asked.
            "tools": {
                name: [
                    item.value
                    for item in actions_module.server_tool_classes(server, name, {})
                ]
                for name in names
            },
            # What an argument makes it do besides.
            "conditions": {name: found for name, found in conditions.items() if found},
            # The argument carrying what it sends, signed with the byline.
            "signs": {
                name: signs
                for name in names
                if (signs := actions_module.server_tool_signs(server, name))
            },
        }
    # The agent protocols' tools: by protocol, the
    # connection prefix its connections take and what each tool can do.
    protocols = {
        identity: {
            "connection": spec["connection"],
            "tools": {
                name: [
                    item.value
                    for item in actions_module.protocol_tool_classes(identity, name)
                ]
                for name in actions_module.protocol_tool_names(identity)
            },
        }
        for identity, spec in sorted(actions_module.protocol_tool_specs().items())
    }
    actions = {
        "classes": [item.value for item in actions_module.ActionClass],
        "protocols": protocols,
        "tools": tools,
        "servers": servers,
        "behaviours": behaviours,
        "escalations": escalations,
        "sources": sources,
        "built": built,
        "python": python,
    }
    return specs, actions


def _const_name(spec: dict[str, Any]) -> str:
    """`web-investigator` 0.0.4 → `WEB_INVESTIGATOR_AGENT_0_0_4`: apart from the run views'
    `*_AGENTSPEC_*` and every other catalogue's names in the specs barrel.
    """
    base = spec["id"].upper().replace("-", "_").replace(".", "_")
    return f"{base}_AGENT" + version_suffix(spec["version"])


def _typescript_value(value: Any, verbatim: bool = False) -> Any:
    """An agent as the TypeScript interfaces read it; nulls left out."""
    if isinstance(value, dict):
        return {
            (key if verbatim else CAMEL.get(key, key)): (
                item
                if key in WHOLE and not verbatim
                else _typescript_value(item, verbatim or key in VERBATIM)
            )
            for key, item in value.items()
            if item is not None
        }
    if isinstance(value, list):
        return [_typescript_value(item, verbatim) for item in value]
    return value


HEADER = [
    "This file is AUTO-GENERATED from YAML specifications.",
    "DO NOT EDIT MANUALLY - run 'make specs' to regenerate.",
]

ABOUT_AGENTS = [
    "Agent Catalogue.",
    "",
    "What a person uses and relies on: a chat, a widget, a decision or a worker,",
    "with its interface, rules, evals and a place to run, as its spec says it,",
    "flat. How each runs is its run view, of the same id (`agents`).",
]

ABOUT_ACTIONS = [
    "Action Classes.",
    "",
    "What every tool does to the world: read, write, send, buy, delete, publish.",
    "A tool with no class is unknown, and unknown is the most restricted.",
]


def renamed_of(specs_dir: Path, identities: set[str]) -> dict[str, dict[str, str]]:
    """Each former agent id the catalogue no longer has, and the agent it is now
    (``{id, version}``), from agentspecs' ``renamed_from_apps.json`` (its
    retired applications and Cogs): agentspecs' ``renamed_agents``.
    """
    data = json.loads((specs_dir / "renamed_from_apps.json").read_text())
    return {
        old: {"id": new["id"], "version": new["version"]}
        for old, new in sorted({**data["apps"], **data["cogs"]}.items())
        if old not in identities and new["id"] in identities
    }


def generate_renamed_typescript_code(renamed: dict[str, dict[str, str]]) -> str:
    """The TypeScript map of former agent ids and what reads an id through it."""
    return "\n".join(
        [
            "/*",
            " * Copyright (c) 2025-2026 Datalayer, Inc.",
            " * Distributed under the terms of the Modified BSD License.",
            " */",
            "",
            "/**",
            " * Former agent ids: each id of a retired application or Cog, or of an",
            " * agent folded into another, and the agent it is now (agentspecs'",
            " * `renamed_from_apps.json`, `renamed_agents`). A stored spec naming one",
            " * resolves to the agent it is now (`renamedAgentRef`, `currentAgentRef`).",
            " *",
            *[f" * {line}" for line in HEADER],
            " */",
            "",
            "/** Each former id, and the agent it is now. */",
            "export const RENAMED_AGENTS: Readonly<",
            "  Record<string, { id: string; version: string }>",
            "> = " + json.dumps(renamed, indent=2) + ";",
            "",
            "/**",
            " * The agent a former id is now, as `id:version` (`cog-crawler:0.0.9` is",
            " * `crawler:0.0.1`); undefined for an id that was never renamed.",
            " */",
            "export function renamedAgentRef(ref: string): string | undefined {",
            "  const at = ref.lastIndexOf(':');",
            "  const id = at > 0 && ref.slice(at + 1).includes('.') ? ref.slice(0, at) : ref;",
            "  const renamed = Object.prototype.hasOwnProperty.call(RENAMED_AGENTS, id)",
            "    ? RENAMED_AGENTS[id]",
            "    : undefined;",
            "  return renamed ? `${renamed.id}:${renamed.version}` : undefined;",
            "}",
            "",
        ]
    )


def generate_python_code(
    specs: list[dict[str, Any]],
    built: dict[str, str],
    renamed: dict[str, dict[str, str]] | None = None,
) -> str:
    """Generate the Python agent catalogue."""
    lines = [
        "# Copyright (c) 2025-2026 Datalayer, Inc.",
        "# Distributed under the terms of the Modified BSD License.",
        '"""',
        *ABOUT_AGENTS,
        "",
        *HEADER,
        '"""',
        "",
        "from typing import Dict, Literal",
        "",
        "from agent_runtimes.types import AgentSpec",
        "",
        "# " + "=" * 76,
        "# Agent Definitions",
        "# " + "=" * 76,
        "",
    ]
    for spec in specs:
        lines.extend(
            [
                f"{_const_name(spec)} = AgentSpec.model_validate(",
                f"    {spec!r}",
                ")",
                "",
            ]
        )
    lines.extend(
        [
            "",
            "# " + "=" * 76,
            "# Agent Catalogue",
            "# " + "=" * 76,
            "",
            "AGENT_CATALOGUE: Dict[str, AgentSpec] = {",
        ]
    )
    for spec in specs:
        lines.append(f"    {spec['id']!r}: {_const_name(spec)},")
    lines.extend(
        [
            "}",
            "",
            "#: How each agent was built: `python` (its `app.py`), `canvas` (its",
            "#: page composed on the Canvas) or `written` (its spec written out).",
            f"AGENT_BUILT: Dict[str, Literal['python', 'canvas', 'written']] = {built!r}",
            "",
            "#: Each former agent id and the agent it is now (agentspecs' renamed_from_apps.json,",
            "#: `agentspecs.agents.renamed_agents`).",
            f"RENAMED_AGENTS: Dict[str, Dict[str, str]] = {renamed or {}!r}",
            "",
            "",
            "def get_catalogue_agent(agent_id: str) -> AgentSpec | None:",
            '    """An agent, by `id` or `id:version`, or None; a former id is the agent it is now."""',
            "    found = AGENT_CATALOGUE.get(agent_id)",
            "    if found is not None:",
            "        return found",
            '    base, _, version = agent_id.rpartition(":")',
            '    identity = base if base and "." in version else agent_id',
            "    if identity in RENAMED_AGENTS:",
            '        identity = RENAMED_AGENTS[identity]["id"]',
            "    return AGENT_CATALOGUE.get(identity)",
            "",
            "",
            "def list_catalogue_agents(kind: str | None = None) -> list[AgentSpec]:",
            '    """Every agent of the catalogue, or those of a kind."""',
            "    return [agent for agent in AGENT_CATALOGUE.values() if kind is None or agent.kind == kind]",
            "",
        ]
    )
    return "\n".join(lines)


def generate_typescript_code(
    specs: list[dict[str, Any]],
    built: dict[str, str],
) -> str:
    """Generate the TypeScript agent catalogue."""
    lines = [
        "/*",
        " * Copyright (c) 2025-2026 Datalayer, Inc.",
        " * Distributed under the terms of the Modified BSD License.",
        " */",
        "",
        "/**",
        *[f" * {line}".rstrip() for line in ABOUT_AGENTS],
        " *",
        *[f" * {line}" for line in HEADER],
        " */",
        "",
        "import type { AgentBuilt, AgentKind, AgentSpec } from '../types/agentspecs';",
        "",
        "import { renamedAgentRef } from './renamedAgents';",
        "",
        "export { RENAMED_AGENTS, renamedAgentRef } from './renamedAgents';",
        "",
    ]
    for spec in specs:
        # What TypeScript reads only when it is said: an agent's presentation,
        # as the spec's readers leave an empty one out.
        said = {k: v for k, v in spec.items() if k != "presentation" or v}
        body = json.dumps(_typescript_value(said), indent=2, ensure_ascii=False)
        lines.extend([f"export const {_const_name(spec)}: AgentSpec = {body};", ""])
    lines.append("export const AGENT_CATALOGUE: Record<string, AgentSpec> = {")
    for spec in specs:
        lines.append(f"  {json.dumps(spec['id'])}: {_const_name(spec)},")
    lines.extend(
        [
            "};",
            "",
            "// Own entries only: `constructor` and `toString` are not agents.",
            "const own = (id: string): AgentSpec | undefined =>",
            "  Object.prototype.hasOwnProperty.call(AGENT_CATALOGUE, id)",
            "    ? AGENT_CATALOGUE[id]",
            "    : undefined;",
            "",
            "const idOf = (ref: string): string => {",
            "  const at = ref.lastIndexOf(':');",
            "  return at > 0 && ref.slice(at + 1).includes('.') ? ref.slice(0, at) : ref;",
            "};",
            "",
            "/**",
            " * An agent, by `id` or `id:version`, or undefined; a former id",
            " * (`RENAMED_AGENTS`) is the agent it is now.",
            " */",
            "export function getCatalogueAgent(ref: string): AgentSpec | undefined {",
            "  const renamed = own(idOf(ref)) ? undefined : renamedAgentRef(ref);",
            "  return own(ref) ?? own(idOf(renamed ?? ref));",
            "}",
            "",
            "/**",
            " * An agent reference as the catalogue knows it now: an agent of the",
            " * catalogue as given, a former id the agent it is now at the version",
            " * agentspecs names (agentspecs' `current_agent_ref`).",
            " *",
            " * @throws {Error} For an id that is neither the catalogue's nor a former",
            " * one: refused, never read as some default.",
            " */",
            "export function currentAgentRef(ref: string): string {",
            "  if (own(idOf(ref))) return ref;",
            "  const renamed = renamedAgentRef(ref);",
            "  if (renamed) return renamed;",
            "  throw new Error(",
            "    `There is no agent '${idOf(ref)}': the catalogue does not have it, and it is not a former id of one (renamed_from_apps.json).`,",
            "  );",
            "}",
            "",
            "/**",
            " * How each agent was built: `python` (its `app.py`), `canvas` (its",
            " * page composed on the Canvas) or `written` (its spec written out).",
            " */",
            "export const AGENT_BUILT: Record<string, AgentBuilt> = "
            + json.dumps(built, indent=2)
            + ";",
            "",
            "/** Every agent of the catalogue, or those of a kind. */",
            "export function listCatalogueAgents(kind?: AgentKind): AgentSpec[] {",
            "  return Object.values(AGENT_CATALOGUE).filter(",
            "    agent => kind === undefined || agent.kind === kind,",
            "  );",
            "}",
            "",
        ]
    )
    return "\n".join(lines)


def generate_actions_python_code(actions: dict[str, Any]) -> str:
    """Generate the Python action classes."""
    lines = [
        "# Copyright (c) 2025-2026 Datalayer, Inc.",
        "# Distributed under the terms of the Modified BSD License.",
        '"""',
        *ABOUT_ACTIONS,
        "",
        *HEADER,
        '"""',
        "",
        "from typing import Any, Dict, List",
        "",
        "from agent_runtimes.types import ServerActionsSpec",
        "",
        "#: The classes of action, from the one that changes nothing.",
        f"ACTION_CLASSES: List[str] = {actions['classes']!r}",
        "",
        "#: What each tool of the tools catalogue does, by id.",
        f"BACKEND_TOOL_ACTIONS: Dict[str, List[str]] = {actions['tools']!r}",
        "",
        "#: What each MCP server's tools do, by server id. `checked` is the day the",
        "#: names were read off the running server, or None when nobody looked.",
        "SERVER_ACTIONS: Dict[str, ServerActionsSpec] = {",
    ]
    for identity, server in actions["servers"].items():
        lines.append(f"    {identity!r}: ServerActionsSpec.model_validate({server!r}),")
    lines.extend(
        [
            "}",
            "",
            "#: What each agent protocol's tools do, by protocol id: the prefix its",
            "#: connections take (`pap:<domain>`) and each tool's classes.",
            f"PROTOCOL_TOOL_CLASSES: Dict[str, Dict[str, Any]] = {actions['protocols']!r}",
            "",
            "#: What each agent of the catalogue does about each classed tool of the",
            "#: servers it connects to, as agentspecs decides it: `do_it`, `if_asked`,",
            "#: `ask_first` or `leave_to_me`. What the rules engine has to reproduce.",
            f"AGENT_BEHAVIOURS: Dict[str, Dict[str, str]] = {actions['behaviours']!r}",
            "",
            "#: Where what a tool is asked changes what an agent does about it: by",
            "#: agent and tool, each condition and the behaviour when it holds.",
            f"AGENT_ESCALATIONS: Dict[str, Dict[str, List[Dict[str, Any]]]] = {actions['escalations']!r}",
            "",
        ]
    )
    return "\n".join(lines)


def generate_actions_typescript_code(actions: dict[str, Any]) -> str:
    """Generate the TypeScript action classes."""
    lines = [
        "/*",
        " * Copyright (c) 2025-2026 Datalayer, Inc.",
        " * Distributed under the terms of the Modified BSD License.",
        " */",
        "",
        "/**",
        *[f" * {line}".rstrip() for line in ABOUT_ACTIONS],
        " *",
        *[f" * {line}" for line in HEADER],
        " */",
        "",
        "import type {",
        "  ActionClass,",
        "  AgentBehaviour,",
        "  AgentEscalation,",
        "  ServerActionsSpec,",
        "} from '../types/agentspecs';",
        "",
        "/** The classes of action, from the one that changes nothing. */",
        f"export const ACTION_CLASSES: ActionClass[] = {json.dumps(actions['classes'])};",
        "",
        "/** What each tool of the tools catalogue does, by id. */",
        "export const BACKEND_TOOL_ACTIONS: Record<string, ActionClass[]> = "
        + json.dumps(actions["tools"], indent=2)
        + ";",
        "",
        "/**",
        " * What each MCP server's tools do, by server id. `checked` is the day the",
        " * names were read off the running server; absent when nobody looked.",
        " */",
        "export const SERVER_ACTIONS: Record<string, ServerActionsSpec> = "
        + json.dumps(_drop_nulls(actions["servers"]), indent=2)
        + ";",
        "",
        "/**",
        " * What each agent protocol's tools do, by protocol id: the prefix its",
        " * connections take (`pap:<domain>`) and each tool's classes.",
        " */",
        "export const PROTOCOL_TOOL_CLASSES: Record<",
        "  string,",
        "  { connection: string; tools: Record<string, ActionClass[]> }",
        "> = " + json.dumps(actions["protocols"], indent=2) + ";",
        "",
        "/**",
        " * What each agent of the catalogue does about each classed tool of the",
        " * servers it connects to, as agentspecs decides it. What the rules engine has",
        " * to reproduce.",
        " */",
        "export const AGENT_BEHAVIOURS: Record<string, Record<string, AgentBehaviour>> = "
        + json.dumps(actions["behaviours"], indent=2)
        + ";",
        "",
        "/**",
        " * Where what a tool is asked changes what an agent does about it: by",
        " * agent and tool, each condition and the behaviour when it holds.",
        " */",
        "export const AGENT_ESCALATIONS: Record<",
        "  string,",
        "  Record<string, AgentEscalation[]>",
        "> = " + json.dumps(actions["escalations"], indent=2) + ";",
        "",
    ]
    return "\n".join(lines)


def _drop_nulls(value: Any) -> Any:
    """A value without the keys that hold nothing."""
    if isinstance(value, dict):
        return {
            key: _drop_nulls(item) for key, item in value.items() if item is not None
        }
    if isinstance(value, list):
        return [_drop_nulls(item) for item in value]
    return value


def generate_schema_typescript_code() -> str:
    """The agent spec's JSON Schema, for the editors of the page.

    Taken from the agentspecs the catalogue is generated from, so that what
    an editor completes and explains is what the spec accepts.
    """
    from agentspecs.agents import json_schema

    schema = json.dumps(json_schema(), indent=2, ensure_ascii=False, sort_keys=False)
    return "\n".join(
        [
            "/*",
            " * Copyright (c) 2025-2026 Datalayer, Inc.",
            " * Distributed under the terms of the Modified BSD License.",
            " */",
            "",
            "/**",
            " * The agent spec's JSON Schema, generated from agentspecs by",
            " * `scripts/codegen/generate_agents.py`. Do not edit.",
            " *",
            " * @module specs/agentspecSchema",
            " */",
            "",
            "export type JsonSchema = {",
            "  [key: string]: unknown;",
            "  type?: string;",
            "  description?: string;",
            "  properties?: Record<string, JsonSchema>;",
            "  items?: JsonSchema;",
            "  enum?: readonly unknown[];",
            "  anyOf?: readonly JsonSchema[];",
            "  $ref?: string;",
            "  $defs?: Record<string, JsonSchema>;",
            "};",
            "",
            f"export const AGENTSPEC_SCHEMA: JsonSchema = {schema};",
            "",
        ]
    )


def generate_sources_typescript_code(
    sources: dict[str, Any], python: dict[str, str]
) -> str:
    """Generate each agent's own documents: its spec file and its Python.

    Apart from the catalogue: only what reads or writes an agent's source (the
    Composer, the Studio's examples) imports it, behind an ``import()`` where a
    page draws it, so the embed's first load does not carry 223 agents' YAML
    and Python.
    """
    lines = [
        "/*",
        " * Copyright (c) 2025-2026 Datalayer, Inc.",
        " * Distributed under the terms of the Modified BSD License.",
        " */",
        "",
        "/**",
        " * Agent Sources.",
        " *",
        " * Each agent of the catalogue as its own documents: the spec file and the",
        " * Python. Imported apart from the catalogue, by what reads or writes a",
        " * source: the embed's first load leaves it out.",
        " *",
        *[f" * {line}" for line in HEADER],
        " */",
        "",
        "/**",
        " * Each agent as the document its file holds: the spec's own words,",
        " * nothing written that is at its default. What reading and writing an",
        " * agent spec have to give back.",
        " */",
        "export const AGENT_SOURCES: Record<string, Record<string, unknown>> = "
        + json.dumps(sources, indent=2, ensure_ascii=False)
        + ";",
        "",
        "/**",
        " * Each agent in Python: its own `app.py` when it was built in",
        " * Python, otherwise the file `agent specs eject` writes from its spec.",
        " */",
        "export const AGENT_PYTHON: Record<string, string> = "
        + json.dumps(python, indent=2, ensure_ascii=False)
        + ";",
        "",
    ]
    return "\n".join(lines)


def write_catalogue(
    specs_dir: Path,
    python_output: Path,
    typescript_output: Path,
    actions_python_output: Path,
    actions_typescript_output: Path,
    schema_typescript_output: Path,
) -> None:
    """Write the agent catalogue, the action classes and the spec's JSON Schema."""
    specs, actions = load_specs(specs_dir)
    renamed = renamed_of(specs_dir, {str(spec["id"]) for spec in specs})
    outputs = [
        (python_output, generate_python_code(specs, actions["built"], renamed)),
        (
            typescript_output.with_name("renamedAgents.ts"),
            generate_renamed_typescript_code(renamed),
        ),
        (typescript_output, generate_typescript_code(specs, actions["built"])),
        (
            typescript_output.with_name("agentSources.ts"),
            generate_sources_typescript_code(actions["sources"], actions["python"]),
        ),
        (actions_python_output, generate_actions_python_code(actions)),
        (actions_typescript_output, generate_actions_typescript_code(actions)),
        (schema_typescript_output, generate_schema_typescript_code()),
    ]
    for path, text in outputs:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        print(f"Generated: {path}")
    print(
        f"✓ The agent catalogue: {len(specs)} agents, "
        f"{len(actions['tools'])} tools and {len(actions['servers'])} MCP servers"
    )
