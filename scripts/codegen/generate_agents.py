#!/usr/bin/env python3
# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""
Agent Specification Code Generator.

Generates Python and TypeScript code from YAML agent specifications.
"""

import argparse
import json
import sys
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, List

import yaml
from agentspecs_clone import import_from_clone  # noqa: E402
from generate_decisions import apply_agent_decisions
from icons_react import icon_problem
from versioning import (
    ensure_spec_version,
    split_spec_ref,
    version_suffix,
    versioned_ref,
)


def _fmt_list(items: list[str]) -> str:
    """Format a list of strings with double quotes for ruff compliance."""
    if not items:
        return "[]"
    return "[" + ", ".join(_fmt_py_literal(item) for item in items) + "]"


def _fmt_py_literal(value: Any) -> str:
    """Format a value as a Python literal for code generation."""
    if value is None:
        return "None"
    return repr(value)


def _fmt_ts_literal(value: Any) -> str:
    """Format a value as a TypeScript/JSON literal for code generation."""
    if value is None:
        return "undefined"
    return json.dumps(value, ensure_ascii=False)


def _suggestion_fields(item: Any) -> dict[str, Any]:
    """A suggestion's fields, from either shape it may be written in.

    A bare string is a suggestion with no marks.
    """
    if isinstance(item, str):
        return {"text": item}
    return {
        "text": item.get("text", ""),
        # The label, when the text is too long to be one.
        "summary": item.get("summary"),
        # The heading it is offered under; unsaid, it goes first.
        "category": item.get("category"),
        "icon": item.get("icon"),
        "emoji": item.get("emoji"),
    }


def _fmt_py_suggestions(items: list[Any]) -> str:
    """`AgentSuggestion(...)` calls, one per line, or an empty list."""
    if not items:
        return "[]"
    rendered = []
    for item in items:
        fields = _suggestion_fields(item)
        parts = [f"text={_fmt_py_literal(fields['text'])}"]
        for key in ("summary", "category", "icon", "emoji"):
            if fields.get(key):
                parts.append(f"{key}={_fmt_py_literal(fields[key])}")
        rendered.append(f"AgentSuggestion({', '.join(parts)})")
    return "[\n        " + ",\n        ".join(rendered) + ",\n    ]"


def _fmt_ts_suggestions(items: list[Any]) -> str:
    """Object literals, one per line, or an empty array."""
    if not items:
        return "[]"
    rendered = []
    for item in items:
        fields = _suggestion_fields(item)
        parts = [f"text: {_fmt_ts_literal(fields['text'])}"]
        for key in ("summary", "category", "icon", "emoji"):
            if fields.get(key):
                parts.append(f"{key}: {_fmt_ts_literal(fields[key])}")
        rendered.append("{ " + ", ".join(parts) + " }")
    return "[\n    " + ",\n    ".join(rendered) + ",\n  ]"


def _delegable_fields(item: Any) -> dict[str, Any]:
    """
    One `delegable` entry from YAML, as a mapping.

    Parameters
    ----------
    item : Any
        A mapping, or a bare string naming a capability with nothing else
        said about it — the common case, and worth allowing so a spec that
        has nothing to add beyond the id does not have to write a mapping.

    Returns
    -------
    dict[str, Any]
        The entry's fields.
    """
    if isinstance(item, str):
        return {"id": item}
    return dict(item or {})


def _fmt_py_delegable(items: list[Any]) -> str:
    """`AgentCapability(...)` calls, one per line, or an empty list."""
    if not items:
        return "[]"
    rendered = []
    for item in items:
        fields = _delegable_fields(item)
        parts = [f"id={_fmt_py_literal(fields['id'])}"]
        for key in ("name", "description"):
            if fields.get(key):
                parts.append(f"{key}={_fmt_py_literal(fields[key])}")
        for key in ("inputs", "outputs", "tags"):
            if fields.get(key):
                parts.append(f"{key}={_fmt_py_literal(list(fields[key]))}")
        rendered.append(f"AgentCapability({', '.join(parts)})")
    return "[\n        " + ",\n        ".join(rendered) + ",\n    ]"


def _fmt_ts_delegable(items: list[Any]) -> str:
    """Object literals, one per line, or an empty array."""
    if not items:
        return "[]"
    rendered = []
    for item in items:
        fields = _delegable_fields(item)
        parts = [f"id: {_fmt_ts_literal(fields['id'])}"]
        for key in ("name", "description"):
            if fields.get(key):
                parts.append(f"{key}: {_fmt_ts_literal(fields[key])}")
        for key in ("inputs", "outputs", "tags"):
            if fields.get(key):
                parts.append(f"{key}: {_fmt_ts_literal(list(fields[key]))}")
        rendered.append("{ " + ", ".join(parts) + " }")
    return "[\n    " + ",\n    ".join(rendered) + ",\n  ]"


def _normalize_subagents_for_typescript(value: Any) -> Any:
    """Convert subagents config keys from YAML snake_case to TS camelCase."""
    if not isinstance(value, dict):
        return value

    top_level_map = {
        "default_model": "defaultModel",
        "include_general_purpose": "includeGeneralPurpose",
        "max_nesting_depth": "maxNestingDepth",
    }
    subagent_map = {
        "can_ask_questions": "canAskQuestions",
        "max_questions": "maxQuestions",
        "preferred_mode": "preferredMode",
        "typical_complexity": "typicalComplexity",
        "typically_needs_context": "typicallyNeedsContext",
    }

    normalized: dict[str, Any] = {}
    for key, raw_val in value.items():
        mapped_key = top_level_map.get(key, key)
        if mapped_key == "subagents" and isinstance(raw_val, list):
            normalized_subagents: list[Any] = []
            for subagent in raw_val:
                if isinstance(subagent, dict):
                    normalized_subagent: dict[str, Any] = {}
                    for sa_key, sa_val in subagent.items():
                        normalized_subagent[subagent_map.get(sa_key, sa_key)] = sa_val
                    normalized_subagents.append(normalized_subagent)
                else:
                    normalized_subagents.append(subagent)
            normalized[mapped_key] = normalized_subagents
        else:
            normalized[mapped_key] = raw_val

    return normalized


def _sanitize_tool_hooks_for_codegen(value: Any) -> Any:
    """Normalize tool hook paths that would trigger bandit in generated code."""
    if not isinstance(value, dict):
        return value

    tool_hooks = deepcopy(value)
    for key in ("audit_log_path", "auditLogPath"):
        raw_path = tool_hooks.get(key)
        if isinstance(raw_path, str):
            raw_parts = Path(raw_path).parts
            if len(raw_parts) >= 3 and raw_parts[0] == "/" and raw_parts[1] == "tmp":
                tool_hooks[key] = Path(raw_path).name
    return tool_hooks


def _sanitize_spec_for_codegen(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Return a spec copy sanitized for generated Python/TypeScript outputs."""
    sanitized = deepcopy(spec)
    sanitized["tool_hooks"] = _sanitize_tool_hooks_for_codegen(
        sanitized.get("tool_hooks")
    )
    return sanitized


def load_fragments(specs_dir: Path) -> List[Dict[str, Any]]:
    """Load capability fragments, which live beside the agents.

    A fragment is not a runnable agent — no model, no system prompt, only
    capability — so it is loaded separately and never generated into the
    catalogue. See `scripts/codegen/compose.py`.
    """
    fragments_dir = specs_dir.parent / "fragments"
    if not fragments_dir.is_dir():
        return []

    fragments: List[Dict[str, Any]] = []
    for yaml_file in sorted(fragments_dir.glob("*.yaml")):
        with open(yaml_file, "r") as f:
            fragment = yaml.safe_load(f)
            if fragment:
                fragments.append(fragment)
    return fragments


def refuse_tools_field(spec: Dict[str, Any], path: Path) -> None:
    """Refuse an agent spec that still says `tools` (it is `backend_tools` now) or
    `ui_plugin` (it is `ui` now).
    """
    if "ui_plugin" in spec:
        raise SystemExit(
            f"Error: {path} says `ui_plugin`: the field is `ui`, one of agentspecs/ui"
        )
    ui = spec.get("ui")
    # `!replace` and `!remove <plugin>` open the list of an agent that extends
    # another: directives of composition (agentspecs.compose), not choices.
    if ui is not None and (
        not isinstance(ui, list)
        or not all(
            (isinstance(choice, dict) and "plugin" in choice)
            or (
                isinstance(choice, str)
                and (choice == "!replace" or choice.startswith("!remove "))
            )
            for choice in ui
        )
    ):
        raise SystemExit(
            f"Error: {path} says `ui: {ui!r}`: `ui` lists UI plugins, each "
            "`{plugin, renderer}` (R8); a renderer is said as a plugin's `renderer`"
        )
    if "tools" in spec:
        raise SystemExit(
            f"Error: {path} says `tools`: the field is `backend_tools` — the tools "
            "that run on the runtime, as `frontend_tools` are those that run on the page"
        )


def load_yaml_specs(specs_dir: Path) -> List[tuple[str, Dict[str, Any]]]:
    """
    Load all YAML agent specifications from directory and subdirectories.

    Specs that declare `extends` or `includes` are flattened here, at
    generation time, so the generated catalogue stays flat, the runtime keeps
    no inheritance logic, and the pod companion — which forwards specs without
    interpreting a field (D33) — never meets an unresolved reference.

    Returns list of tuples: (subfolder_name, spec_dict)
    where subfolder_name is the immediate parent folder name, or "" for root level.
    """
    specs = []

    # First, load specs from root level
    for yaml_file in sorted(specs_dir.glob("*.yaml")):
        with open(yaml_file, "r") as f:
            spec = yaml.safe_load(f)
            if spec:  # Skip empty files
                ensure_spec_version(spec)
                refuse_tools_field(spec, yaml_file)
                specs.append(("", spec))

    # Then, load specs from subdirectories (one level deep)
    for subdir in sorted(specs_dir.iterdir()):
        if subdir.is_dir() and not subdir.name.startswith("."):
            for yaml_file in sorted(subdir.glob("*.yaml")):
                with open(yaml_file, "r") as f:
                    spec = yaml.safe_load(f)
                    if spec:  # Skip empty files
                        ensure_spec_version(spec)
                        refuse_tools_field(spec, yaml_file)
                        specs.append((subdir.name, spec))

    fragments = load_fragments(specs_dir)
    by_id = {str(spec.get("id")): spec for _, spec in specs if spec.get("id")}
    fragments_by_id = {str(f.get("id")): f for f in fragments if f.get("id")}

    # agentspecs' own rules (`agentspecs.compose`), from the clone.
    compose = import_from_clone(specs_dir, "compose")
    resolved: List[tuple[str, Dict[str, Any]]] = []
    for subfolder, spec in specs:
        if spec.get("extends") or spec.get("includes"):
            spec = without_inherited_optionals(
                compose.resolve_spec(spec, by_id, fragments_by_id)
            )
        resolved.append((subfolder, run_view_of(spec)))

    # Every agent as agentspecs reads it: its model, and what it names.
    check_agents(specs_dir)
    check_model_additionals(resolved, load_model_ids(specs_dir))
    check_protocols(resolved, load_protocol_ids(specs_dir))
    check_harnesses(resolved, load_harnesses(specs_dir))
    check_runtime_engines(resolved, specs_dir)
    check_identities(resolved, load_identity_ids(specs_dir))
    # Decisions: an agent decides only when its spec names one; it brings `decide`.
    apply_agent_decisions([spec for _, spec in resolved], specs_dir)
    return resolved


def run_view_of(spec: Dict[str, Any]) -> Dict[str, Any]:
    """An agent as its run view reads it: each MCP server it reaches by its ref.

    An agent says an MCP server as a ref or as `{server, access, as, only, lent}`
    (how far, in whose name, which tools, whether its owner lends it): the run view starts the server,
    and the rules engine reads the rest from the catalogue
    (`agent_runtimes.specs.catalogue`).
    """
    servers = [
        str(entry["server"]) if isinstance(entry, dict) else str(entry)
        for entry in spec.get("mcp_servers") or []
        if not (isinstance(entry, str) and entry.startswith("!"))
    ]
    return {**spec, "mcp_servers": servers}


def without_inherited_optionals(spec: Dict[str, Any]) -> Dict[str, Any]:
    """An agent that extends another, without the optionals it no longer has.

    An agent that replaces the MCP servers, skills or backend tools of the
    agent it extends (`!replace`) inherits that agent's `optional` list as
    well: what it no longer names is not optional for it, it is gone.
    """
    optional = spec.get("optional")
    if not isinstance(optional, dict):
        return spec
    base = lambda ref: str(  # noqa: E731
        ref["server"] if isinstance(ref, dict) else ref
    ).split(":")[0]
    kept: Dict[str, Any] = dict(optional)
    for key in ("mcp_servers", "skills", "backend_tools"):
        own = {base(ref) for ref in spec.get(key) or []}
        if optional.get(key):
            kept[key] = [ref for ref in optional[key] if base(ref) in own]
    named = {
        base(ref)
        for key in ("mcp_servers", "skills", "backend_tools")
        for ref in kept.get(key) or []
    }
    kept["at_least_one"] = [
        group
        for group in (
            [ref for ref in group if base(ref) in named]
            for group in optional.get("at_least_one") or []
        )
        if group
    ]
    return {**spec, "optional": kept}


#: How an avatar that is a drawing of `@datalayer/icons-react` is written.
ICONS_REACT_AVATAR = "@datalayer/icons-react:"


def check_avatar_icons(specs: List[tuple[str, Dict[str, Any]]]) -> None:
    """Refuse the catalogue when an agent's avatar names an icon `@datalayer/icons-react` does not export."""
    problems = []
    for _, spec in specs:
        avatar = str(spec.get("avatar") or "").strip()
        if avatar.startswith(ICONS_REACT_AVATAR):
            why = icon_problem(
                avatar[len(ICONS_REACT_AVATAR) :], f"{spec.get('id')}: its avatar"
            )
            if why:
                problems.append(why)
    if problems:
        raise SystemExit("Error: " + "\n".join(problems))


def check_agents(specs_dir: Path) -> None:
    """Refuse the catalogue when agentspecs refuses an agent of it (`agent_problems`)."""
    agents = import_from_clone(specs_dir, "agents")
    try:
        loaded = agents.load_agents(specs_dir)
    except ValueError as refused:
        raise SystemExit(f"Error: {refused}") from None
    problems = [
        f"{identity}: {problem}"
        for identity in sorted(loaded)
        for problem in agents.agent_problems(agents.resolve_agent(loaded[identity]))
    ]
    if problems:
        raise SystemExit("\n".join(problems))


def voice_of(spec: Dict[str, Any]) -> Dict[str, Any] | None:
    """An agent's voice with every field said; None when unsaid."""
    if not spec.get("voice"):
        return None
    from agentspecs.agents import AgentVoice

    return AgentVoice(**spec["voice"]).model_dump(mode="json")


def load_protocol_ids(specs_dir: Path) -> set[str]:
    """Every id of the protocols catalogue (`agentspecs/protocols`)."""
    ids: set[str] = set()
    for yaml_file in sorted((specs_dir.parent / "protocols").glob("*.yaml")):
        protocol = yaml.safe_load(yaml_file.read_text()) or {}
        if protocol.get("id"):
            ids.add(str(protocol["id"]))
    return ids


def load_identity_ids(specs_dir: Path) -> set[str]:
    """Every id of the identities catalogue (`agentspecs/identities`)."""
    ids: set[str] = set()
    for yaml_file in sorted((specs_dir.parent / "identities").glob("*.yaml")):
        identity = yaml.safe_load(yaml_file.read_text()) or {}
        if identity.get("id"):
            ids.add(str(identity["id"]))
    return ids


def check_identities(
    specs: List[tuple[str, Dict[str, Any]]], identity_ids: set[str]
) -> None:
    """Refuse an agent that names no identity, or one the identities catalogue does not hold."""
    problems = []
    for _, spec in specs:
        said = spec.get("identity")
        if not said:
            if identity_ids:
                problems.append(
                    f"{spec.get('id')}: identity is required (who the agent acts as)"
                )
            continue
        base, _, version = str(said).rpartition(":")
        identity = base if base and "." in version else str(said)
        if identity not in identity_ids:
            problems.append(
                f"{spec.get('id')}: identity names what the catalogue does not know: {said}"
            )
    if problems:
        raise SystemExit("\n".join(problems))


def check_protocols(
    specs: List[tuple[str, Dict[str, Any]]], protocol_ids: set[str]
) -> None:
    """Refuse an agent whose `protocols` is not a list of the catalogue's ids, each once."""
    problems = []
    for _, spec in specs:
        said = spec.get("protocols")
        if said is None:
            continue
        if not isinstance(said, list) or len(set(map(str, said))) != len(said):
            problems.append(
                f"{spec.get('id')}: protocols is a list of protocol ids, each once"
            )
            continue
        unknown = [str(p) for p in said if str(p) not in protocol_ids]
        if unknown:
            problems.append(
                f"{spec.get('id')}: protocols names what the catalogue does not know: {', '.join(unknown)}"
            )
    if problems:
        raise SystemExit("\n".join(problems))


BUILTIN_HARNESSES = ("pydantic-ai", "vercel-ai")


def load_harnesses(specs_dir: Path) -> dict[str, dict[str, Any]]:
    """Every harness of the catalogue (`agentspecs/harnesses`), by id."""
    harnesses: dict[str, dict[str, Any]] = {}
    for yaml_file in sorted((specs_dir.parent / "harnesses").glob("*.yaml")):
        if yaml_file.name == "register.yaml":
            continue
        harness = yaml.safe_load(yaml_file.read_text()) or {}
        if harness.get("id"):
            harnesses[str(harness["id"])] = harness
    return harnesses


def check_harnesses(
    specs: List[tuple[str, Dict[str, Any]]], harnesses: dict[str, dict[str, Any]]
) -> None:
    """Refuse an agent naming a harness the catalogue does not know, or asking what it cannot honour."""
    problems = []
    for _, spec in specs:
        harness_id = str(spec.get("harness") or BUILTIN_HARNESSES[0])
        if harness_id in BUILTIN_HARNESSES:
            continue
        harness = harnesses.get(harness_id)
        if harness is None:
            problems.append(
                f"{spec.get('id')}: there is no harness named {harness_id!r}: one of "
                f"{', '.join([*BUILTIN_HARNESSES, *sorted(harnesses)])}"
            )
            continue
        if harness_id == "custom":
            problems.append(
                f"{spec.get('id')}: the harness 'custom' names no command: an organization's "
                "own harness spec names it"
            )
            continue
        honours = harness.get("honours") or {}
        if spec.get("model") and not honours.get("model"):
            problems.append(
                f"{spec.get('id')}: the harness {harness_id!r} does not take a model"
            )
        if spec.get("subagents") and not honours.get("subagents"):
            problems.append(
                f"{spec.get('id')}: the harness {harness_id!r} has its own subagents"
            )
        if spec.get("skills") and (harness.get("skills") or {}).get("format") == "none":
            problems.append(
                f"{spec.get('id')}: the harness {harness_id!r} reads no skills"
            )
    if problems:
        raise SystemExit("\n".join(problems))


def check_runtime_engines(
    specs: List[tuple[str, Dict[str, Any]]], specs_dir: Path
) -> None:
    """Refuse an agent that names no runtime engine, an unknown one, or one that cannot run its harness."""
    engines = import_from_clone(specs_dir, "runtime_engines")
    problems = [
        problem
        for _, spec in specs
        for problem in engines.agent_runtime_engine_problems(spec)
    ]
    if problems:
        raise SystemExit("\n".join(problems))


def runtime_engine_of(spec: Dict[str, Any]) -> str:
    """The spec's `runtime_engine`: every spec states it (`check_runtime_engines`)."""
    engine = spec.get("runtime_engine")
    if not engine:
        raise SystemExit(f"{spec.get('id')}: names no runtime_engine")
    return str(engine)


def load_model_ids(specs_dir: Path) -> set[str]:
    """Every id of the models catalogue."""
    ids: set[str] = set()
    for yaml_file in sorted((specs_dir.parent / "models").glob("*.yaml")):
        with open(yaml_file, "r") as f:
            model = yaml.safe_load(f) or {}
        if model.get("id"):
            ids.add(str(model["id"]))
    return ids


def check_model_additionals(
    specs: List[tuple[str, Dict[str, Any]]], model_ids: set[str]
) -> None:
    """Refuse an agent whose `model_additionals` names a model the catalogue does not know."""
    problems = []
    for _, spec in specs:
        additionals = spec.get("model_additionals")
        if additionals is None:
            continue
        if not isinstance(additionals, list):
            problems.append(f"{spec.get('id')}: model_additionals is not a list")
            continue
        unknown = [str(m) for m in additionals if str(m) not in model_ids]
        if unknown:
            problems.append(
                f"{spec.get('id')}: model_additionals names models the catalogue "
                f"does not know: {', '.join(unknown)}"
            )
    if problems:
        raise SystemExit("\n".join(problems))


def optional_of(spec: Dict[str, Any]) -> Dict[str, Any] | None:
    """What an agent starts without, by id without version.

    Refuses an entry that is not among the agent's own MCP servers, skills or
    backend tools (a backend tool set up by a linked account, 0.0.189), and a
    group naming what is not optional: the catalogue says it once. The backend
    tools are said only when there are some, so the other agents read as before.
    """
    optional = spec.get("optional")
    if optional is None:
        return None
    base = lambda ref: str(ref).split(":")[0]  # noqa: E731
    servers = [base(ref) for ref in optional.get("mcp_servers") or []]
    skills = [base(ref) for ref in optional.get("skills") or []]
    tools = [base(ref) for ref in optional.get("backend_tools") or []]
    own_servers = {base(ref) for ref in spec.get("mcp_servers") or []}
    own_skills = {base(ref) for ref in spec.get("skills") or []}
    own_tools = {base(ref) for ref in spec.get("backend_tools") or []}
    agent = spec.get("id")
    for kind, named, own in (
        ("MCP server", servers, own_servers),
        ("skill", skills, own_skills),
        ("backend tool", tools, own_tools),
    ):
        for ref in named:
            if ref not in own:
                raise SystemExit(f"{agent}: optional {kind} {ref} is not its own")
    groups = [
        [base(ref) for ref in group] for group in optional.get("at_least_one") or []
    ]
    for group in groups:
        for ref in group:
            if ref not in servers and ref not in skills and ref not in tools:
                raise SystemExit(f"{agent}: {ref} in at_least_one is not optional")
    said: Dict[str, Any] = {"mcp_servers": servers, "skills": skills}
    if tools:
        said["backend_tools"] = tools
    said["at_least_one"] = groups
    return said


def generate_python_code(specs: List[tuple[str, Dict[str, Any]]]) -> str:
    """Generate Python code from agent specifications."""
    # Header
    code = '''# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""
Agent Library.

Predefined agent specifications that can be instantiated as Agent Runtimes.
THIS FILE IS AUTO-GENERATED. DO NOT EDIT MANUALLY.
Generated from YAML specifications in specs/agents/
"""

from typing import Dict

from agent_runtimes.mcp.catalog_mcp_servers import MCP_SERVER_CATALOG
from agent_runtimes.types import (
    AgentCapability,
    Agentspec,
    AgentSuggestion,
    SubAgentspecConfig,
    SubAgentsConfig,
)

# ============================================================================
# Agent Specs
# ============================================================================

'''

    # Organize specs by subfolder
    from collections import defaultdict

    specs_by_folder: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for folder, spec in specs:
        specs_by_folder[folder].append(spec)

    # Generate agent spec constants organized by folder
    agent_ids = []

    # Sort folders: empty string (root) first, then alphabetically
    sorted_folders = sorted(
        specs_by_folder.keys(), key=lambda x: "" if x == "" else f"z{x}"
    )

    for folder in sorted_folders:
        folder_specs = specs_by_folder[folder]

        # Add folder header if not root
        if folder:
            code += f"\n# {folder.replace('-', ' ').title()} Agents\n"
            code += f"# {'=' * 76}\n\n"

        for spec in folder_specs:
            spec = _sanitize_spec_for_codegen(spec)
            agent_id = spec["id"]
            version = spec["version"]
            # Prefix agent ID with folder name for uniqueness
            full_agent_id = f"{folder}/{agent_id}" if folder else agent_id
            # Create constant name: e.g., "data-acquisition" -> "DATA_ACQUISITION_AGENTSPEC"
            # But if id already ends with "-agent", don't duplicate: "x-agent" -> "X_AGENTSPEC"
            # NO folder prefix for Python constants
            base_name = agent_id.upper().replace("-", "_")

            if agent_id.endswith("-agent"):
                const_name = base_name + "_SPEC"
            else:
                const_name = base_name + "_AGENTSPEC"
            const_name += version_suffix(version)
            agent_ids.append((full_agent_id, const_name, folder))

            # Get MCP servers
            mcp_server_refs = [
                split_spec_ref(sid)[0] for sid in spec.get("mcp_servers", [])
            ]
            mcp_servers_str = ", ".join(
                f'MCP_SERVER_CATALOG["{sid}"]' for sid in mcp_server_refs
            )

            skill_refs = [
                versioned_ref(*split_spec_ref(skill))
                for skill in spec.get("skills", [])
            ]
            tool_refs = [
                versioned_ref(*split_spec_ref(tool))
                for tool in spec.get("backend_tools", [])
            ]
            frontend_tool_refs = [
                versioned_ref(*split_spec_ref(ft))
                for ft in spec.get("frontend_tools", [])
            ]
            frontend_render_tools = spec.get("frontend_render_tools") or []
            frontend_render_tools_py_line = (
                f"    frontend_render_tools={_fmt_py_literal(frontend_render_tools)},\n"
                if frontend_render_tools
                else ""
            )

            # How it presents itself: its tagline and its Markdown document,
            # written only for an agent that says them.
            presentation_py_lines = "".join(
                f"    {key}={_fmt_py_literal(str(spec[key]).strip())},\n"
                for key in ("tagline", "presentation")
                if spec.get(key)
            )

            # Format optional fields
            icon = f'"{spec.get("icon")}"' if spec.get("icon") else "None"
            emoji = f'"{spec.get("emoji")}"' if spec.get("emoji") else "None"
            color = f'"{spec.get("color")}"' if spec.get("color") else "None"
            suggestions = spec.get("suggestions", [])
            suggestions_str = _fmt_py_suggestions(suggestions)
            # Escape multi-line strings properly
            welcome = (
                spec.get("welcome_message", "").replace('"', '\\"').replace("\n", " ")
            )
            welcome_notebook = spec.get("welcome_notebook")
            welcome_document = spec.get("welcome_document")
            system_prompt = spec.get("system_prompt", "")
            system_prompt_codemode_addons = spec.get(
                "system_prompt_codemode_addons", ""
            )

            # Escape triple quotes in system prompts for Python triple-quoted strings
            if system_prompt:
                system_prompt = system_prompt.replace('"""', r"\"\"\"")
            if system_prompt_codemode_addons:
                system_prompt_codemode_addons = system_prompt_codemode_addons.replace(
                    '"""', r"\"\"\""
                )

            # Clean description for Python (single line)
            description = (
                spec["description"]
                .replace("\n", " ")
                .replace("  ", " ")
                .strip()
                .replace('"', '\\"')
            )
            display_name = spec.get("title", spec["name"]).replace('"', '\\"')

            # Use triple quotes for multiline system prompts
            system_prompt_str = f'"""{system_prompt}"""' if system_prompt else "None"
            system_prompt_codemode_addons_str = (
                f'"""{system_prompt_codemode_addons}"""'
                if system_prompt_codemode_addons
                else "None"
            )

            # Model field
            model_id = spec.get("model")
            model_str = f'"{model_id}"' if model_id else "None"
            model_additionals = spec.get("model_additionals") or []
            model_additionals_py_line = (
                f"    model_additionals={_fmt_list(model_additionals)},\n"
                if model_additionals
                else ""
            )
            optional = optional_of(spec)
            optional_py_line = (
                f"    optional={_fmt_py_literal(optional)},\n" if optional else ""
            )
            voice = voice_of(spec)
            voice_py_line = (
                f"    voice={_fmt_py_literal(voice)},\n" if voice is not None else ""
            )
            identity_val = spec.get("identity")
            voice_py_line += f'    identity="{identity_val}",\n' if identity_val else ""
            inference_provider = spec.get("inference_provider")
            inference_provider_str = (
                f'"{inference_provider}"' if inference_provider else "None"
            )
            disable_tool_approvals = spec.get(
                "disable_tool_approvals", spec.get("disableToolApprovals")
            )
            disable_tool_approvals_line = (
                f"    disable_tool_approvals={str(bool(disable_tool_approvals))},\n"
                if disable_tool_approvals is not None
                else ""
            )

            # Sandbox variant field
            sandbox_variant = spec.get("sandbox_variant")
            sandbox_variant_str = f'"{sandbox_variant}"' if sandbox_variant else "None"
            # Defaulted rather than optional: every agent is run by something,
            # and a spec that says nothing is run by the server-side harness
            # that has always run it.
            harness = spec.get("harness") or "pydantic-ai"
            runtime_engine = runtime_engine_of(spec)

            # New flow-level fields
            goal_raw = spec.get("goal")
            goal_clean = (
                goal_raw.replace(chr(10), " ").replace("  ", " ").strip()
                if goal_raw
                else None
            )
            goal_str = _fmt_py_literal(goal_clean)
            transport_val = spec.get("transport")
            transport_str = f'"{transport_val}"' if transport_val else "None"
            delegable_str = _fmt_py_delegable(spec.get("delegable", []))
            ui_str = _fmt_py_literal(list(spec.get("ui") or []))
            triggers_val = list(spec.get("triggers") or [])
            model_cfg = spec.get("model_config")
            mcp_srv_tools = spec.get("mcp_server_tools")
            guardrails_val = spec.get("guardrails")
            evals_val = spec.get("evals")
            codemode_val = spec.get("codemode")
            output_val = spec.get("output")
            advanced_val = spec.get("advanced")
            checkpoints_val = spec.get("checkpoints")
            auth_policy = spec.get("authorization_policy")
            auth_policy_str = f'"{auth_policy}"' if auth_policy is not None else "None"
            notifs = spec.get("notification_addresses")
            memory_val = spec.get("memory")
            memory_str = f'"{memory_val}"' if memory_val else "None"
            decider_val = spec.get("decider")
            decider_str = f'"{decider_val}"' if decider_val else "None"
            pre_hooks_val = spec.get("pre_hooks")
            post_hooks_val = spec.get("post_hooks")
            tool_hooks_val = spec.get("tool_hooks")
            parameters_val = spec.get("parameters")
            subagents_val = spec.get("subagents")

            # Build subagents code if present
            subagents_str = "None"
            if isinstance(subagents_val, dict) and subagents_val.get("subagents"):
                sa_items = []
                for sa in subagents_val["subagents"]:
                    sa_fields = [
                        f"name={_fmt_py_literal(sa['name'])}",
                        f"description={_fmt_py_literal(sa['description'])}",
                        # Optional: a subagent that names a `ref` takes its
                        # instructions from the spec it refers to.
                        f"instructions={_fmt_py_literal(sa.get('instructions', ''))}",
                    ]
                    for opt_key in (
                        "ref",
                        # Where a subagent reached over A2A is, or how to
                        # launch it; a mapping, coerced by the pydantic model.
                        "a2a",
                        "model",
                        "can_ask_questions",
                        "max_questions",
                        "preferred_mode",
                        "typical_complexity",
                        "typically_needs_context",
                    ):
                        camel_key = "".join(
                            part if index == 0 else part.capitalize()
                            for index, part in enumerate(opt_key.split("_"))
                        )
                        opt_val = sa.get(opt_key)
                        if opt_val is None:
                            opt_val = sa.get(camel_key)
                        if opt_val is not None:
                            sa_fields.append(f"{opt_key}={_fmt_py_literal(opt_val)}")
                    sa_items.append("SubAgentspecConfig(" + ", ".join(sa_fields) + ")")
                sa_list_str = "[" + ", ".join(sa_items) + "]"

                # The specs write these options in camelCase
                # (`includeGeneralPurpose`), as the TypeScript does, or in
                # snake_case.
                def _subagents_option(snake: str) -> Any:
                    camel = "".join(
                        part if index == 0 else part.capitalize()
                        for index, part in enumerate(snake.split("_"))
                    )
                    value = subagents_val.get(snake)
                    return value if value is not None else subagents_val.get(camel)

                cfg_parts = [f"subagents={sa_list_str}"]
                for option in (
                    "default_model",
                    "include_general_purpose",
                    "max_nesting_depth",
                ):
                    option_value = _subagents_option(option)
                    if option_value is not None:
                        cfg_parts.append(f"{option}={_fmt_py_literal(option_value)}")
                subagents_str = "SubAgentsConfig(" + ", ".join(cfg_parts) + ")"

            domain_value = spec.get("domain") or spec.get("vertical")

            code += f'''{const_name} = Agentspec(
    id="{full_agent_id}",
    version="{version}",
                name="{display_name}",
    kind="{spec.get("kind") or "chat"}",
    description="{description}",
    tags={_fmt_list(spec.get("tags", []))},
    domain={f'"{domain_value}"' if domain_value else "None"},
    enabled={spec.get("enabled", True)},
    listed={spec.get("listed", True)},
{optional_py_line}    model={model_str},
{model_additionals_py_line}    inference_provider={inference_provider_str},
    mcp_servers=[{mcp_servers_str}],
    skills={_fmt_list(skill_refs)},
    backend_tools={_fmt_list(tool_refs)},
{disable_tool_approvals_line}    frontend_tools={_fmt_list(frontend_tool_refs)},
{frontend_render_tools_py_line}    environment_name="{spec.get("environment_name", "ai-agents-env")}",
    icon={icon},
    emoji={emoji},
    color={color},
{presentation_py_lines}    suggestions={suggestions_str},
    welcome_message="{welcome}",
    welcome_notebook={f'"{welcome_notebook}"' if welcome_notebook else "None"},
    welcome_document={f'"{welcome_document}"' if welcome_document else "None"},
    sandbox_variant={sandbox_variant_str},
    harness="{harness}",
    runtime_engine="{runtime_engine}",
    system_prompt={system_prompt_str},
    system_prompt_codemode_addons={system_prompt_codemode_addons_str},
    goal={goal_str},
    delegable={delegable_str},
    transport={transport_str},
    ui={ui_str},
    protocols={_fmt_list([str(p) for p in spec.get("protocols") or []])},
    triggers={_fmt_py_literal(triggers_val)},
    model_configuration={_fmt_py_literal(model_cfg)},
    mcp_server_tools={_fmt_py_literal(mcp_srv_tools)},
    guardrails={_fmt_py_literal(guardrails_val)},
    evals={_fmt_py_literal(evals_val)},
    codemode={_fmt_py_literal(codemode_val)},
    output={_fmt_py_literal(output_val)},
    advanced={_fmt_py_literal(advanced_val)},
    checkpoints={_fmt_py_literal(checkpoints_val)},
    authorization_policy={auth_policy_str},
    policy={_fmt_py_literal(spec.get("policy"))},
    notification_addresses={_fmt_py_literal(notifs)},
    memory={memory_str},
    decider={decider_str},
    pre_hooks={_fmt_py_literal(pre_hooks_val)},
    post_hooks={_fmt_py_literal(post_hooks_val)},
    tool_hooks={_fmt_py_literal(tool_hooks_val)},
    parameters={_fmt_py_literal(parameters_val)},
    subagents={subagents_str},
{voice_py_line})

'''

    # Generate registry organized by folder
    code += """
# ============================================================================
# Agent Specs Registry
# ============================================================================

AGENTSPECS: Dict[str, Agentspec] = {
"""

    # Sort by folder for organized registry
    for folder in sorted_folders:
        folder_agents = [(aid, cname) for aid, cname, f in agent_ids if f == folder]
        if folder_agents and folder:
            code += f"    # {folder.replace('-', ' ').title()}\n"
        for full_agent_id, const_name in folder_agents:
            code += f'    "{full_agent_id}": {const_name},\n'
        if folder_agents and folder:
            code += "\n"

    code += """}


def get_agent_spec(agent_id: str) -> Agentspec | None:
    \"\"\"
    Get an agent specification by ID (accepts both bare and versioned refs).

    Args:
        agent_id: The unique identifier of the agent.

    Returns:
        The Agentspec configuration, or None if not found.
    \"\"\"
    spec = AGENTSPECS.get(agent_id)
    if spec is not None:
        return spec
    base, _, ver = agent_id.rpartition(':')
    if base and '.' in ver:
        return AGENTSPECS.get(base)
    return None


def list_agentspecs(prefix: str | None = None) -> list[Agentspec]:
    \"\"\"
    List all available agent specifications.

    Args:
        prefix: If provided, only return specs whose ID starts with this prefix.

    Returns:
        List of all Agentspec configurations.
    \"\"\"
    specs = list(AGENTSPECS.values())
    if prefix is not None:
        specs = [s for s in specs if s.id.startswith(prefix)]
    return specs
"""

    return code


def generate_typescript_code(
    specs: List[tuple[str, Dict[str, Any]]],
    mcp_specs_dir: str,
    skills_specs_dir: str,
    tools_specs_dir: str,
) -> str:
    """Generate TypeScript code from agent specifications."""
    # Load available MCP servers from specs
    import glob
    import os

    mcp_server_files = glob.glob(os.path.join(mcp_specs_dir, "*.yaml"))
    mcp_specs = []
    for fpath in mcp_server_files:
        with open(fpath, "r") as f:
            spec = yaml.safe_load(f)
            ensure_spec_version(spec)
            mcp_specs.append(spec)
    mcp_specs.sort(key=lambda s: s["id"])

    # Load available skills from specs
    skill_files = glob.glob(os.path.join(skills_specs_dir, "*.yaml"))
    skill_specs = []
    for fpath in skill_files:
        with open(fpath, "r") as f:
            spec = yaml.safe_load(f)
            ensure_spec_version(spec)
            skill_specs.append(spec)
    skill_specs.sort(key=lambda s: s["id"])

    # Load available tools from specs
    tool_files = glob.glob(os.path.join(tools_specs_dir, "*.yaml"))
    tool_specs = []
    for fpath in tool_files:
        with open(fpath, "r") as f:
            spec = yaml.safe_load(f)
            ensure_spec_version(spec)
            tool_specs.append(spec)
    tool_specs.sort(key=lambda s: s["id"])

    # Determine which MCP servers and skills are actually used in these specs
    used_mcp_servers = set()
    used_skills = set()
    used_tools = set()
    used_frontend_tools = set()
    for _, spec in specs:
        for server in spec.get("mcp_servers", []):
            used_mcp_servers.add(versioned_ref(*split_spec_ref(server)))
        for skill in spec.get("skills", []):
            used_skills.add(versioned_ref(*split_spec_ref(skill)))
        for tool in spec.get("backend_tools", []):
            used_tools.add(versioned_ref(*split_spec_ref(tool)))
        for ft in spec.get("frontend_tools", []):
            used_frontend_tools.add(versioned_ref(*split_spec_ref(ft)))

    # Only import what's actually used
    mcp_imports = []
    mcp_map_entries = []
    for spec in mcp_specs:
        server_id = spec["id"]
        server_ref = versioned_ref(server_id, spec["version"])
        if server_ref in used_mcp_servers:
            const_name = (
                server_id.upper().replace("-", "_")
                + "_MCP_SERVER"
                + version_suffix(spec["version"])
            )
            mcp_imports.append(const_name)
            mcp_map_entries.append(f"  '{server_ref}': {const_name},")
            mcp_map_entries.append(f"  '{server_id}': {const_name},")

    # Generate skill import names and map entries
    skill_imports = []
    skill_map_entries = []
    for spec in skill_specs:
        sid = spec["id"]
        sref = versioned_ref(sid, spec["version"])
        if sref in used_skills:
            const_name = (
                sid.upper().replace("-", "_")
                + "_SKILL_SPEC"
                + version_suffix(spec["version"])
            )
            skill_imports.append(const_name)
            skill_map_entries.append(f"  '{sref}': {const_name},")
            skill_map_entries.append(f"  '{sid}': {const_name},")

    # Generate tool import names and map entries
    tool_imports = []
    tool_map_entries = []
    for spec in tool_specs:
        tid = spec["id"]
        tref = versioned_ref(tid, spec["version"])
        if tref in used_tools:
            const_name = (
                tid.upper().replace("-", "_")
                + "_BACKEND_TOOL_SPEC"
                + version_suffix(spec["version"])
            )
            tool_imports.append(const_name)
            tool_map_entries.append(f"  '{tref}': {const_name},")
            tool_map_entries.append(f"  '{tid}': {const_name},")

    # Generate frontend tool import names and map entries
    frontend_tool_imports = []
    frontend_tool_map_entries = []
    frontend_tools_specs_dir = Path(tools_specs_dir).parent / "frontend-tools"
    frontend_tool_specs = []
    if frontend_tools_specs_dir.exists():
        frontend_tool_files = sorted(frontend_tools_specs_dir.glob("*.yaml"))
        for fpath in frontend_tool_files:
            with open(fpath, "r") as f:
                ft_spec = yaml.safe_load(f)
                ensure_spec_version(ft_spec)
                frontend_tool_specs.append(ft_spec)
        for ft_spec in frontend_tool_specs:
            ftid = ft_spec["id"]
            ftref = versioned_ref(ftid, ft_spec["version"])
            if ftref in used_frontend_tools:
                const_name = (
                    ftid.upper().replace("-", "_")
                    + "_FRONTEND_TOOL_SPEC"
                    + version_suffix(ft_spec["version"])
                )
                frontend_tool_imports.append(const_name)
                frontend_tool_map_entries.append(f"  '{ftref}': {const_name},")
                frontend_tool_map_entries.append(f"  '{ftid}': {const_name},")

    # Determine if we need any helper code
    has_mcp = len(mcp_imports) > 0
    has_skills = len(skill_imports) > 0
    has_tools = len(tool_imports) > 0
    has_frontend_tools = len(frontend_tool_imports) > 0

    # Root-level specs produce src/specs/agents/agents.ts, while nested specs
    # produce src/specs/agents/<folder>/agents.ts. Import paths differ.
    is_root_layout = all(folder == "" for folder, _ in specs)
    types_import_path = "../../types" if is_root_layout else "../../../types"
    mcp_import_path = "../mcpServers" if is_root_layout else "../../mcpServers"
    skills_import_path = "../skills" if is_root_layout else "../../skills"
    tools_import_path = "../backendTools" if is_root_layout else "../../backendTools"
    frontend_tools_import_path = (
        "../frontendTools" if is_root_layout else "../../frontendTools"
    )

    # Header
    code = """/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Agent Library.
 *
 * Predefined agent specifications that can be instantiated as Agent Runtimes.
 * THIS FILE IS AUTO-GENERATED. DO NOT EDIT MANUALLY.
 * Generated from YAML specifications in specs/agents/
 */

import type { Agentspec } from '"""
    code += types_import_path
    code += """';
import { isAgentspecComponentOptional } from '"""
    code += types_import_path
    code += """/agentspecs';
import { renamedAgentRef } from '"""
    code += types_import_path.rsplit("types", 1)[0] + "specs/renamedAgents"
    code += """';
"""

    # Only add MCP server imports if needed
    if has_mcp:
        code += "import {\n"
        code += "  " + ",\n  ".join(mcp_imports) + ",\n"
        code += "} from '"
        code += mcp_import_path
        code += "';\n"

    # Only add skill imports if needed
    if has_skills:
        code += "import {\n"
        code += "  " + ",\n  ".join(skill_imports) + ",\n"
        code += "} from '"
        code += skills_import_path
        code += "';\n"
        code += "import type { SkillSpec } from '"
        code += types_import_path
        code += "';\n"

    # Only add tool imports if needed
    if has_tools:
        code += "import {\n"
        code += "  " + ",\n  ".join(tool_imports) + ",\n"
        code += "} from '"
        code += tools_import_path
        code += "';\n"

    # Only add frontend tool imports if needed
    if has_frontend_tools:
        code += "import {\n"
        code += "  " + ",\n  ".join(frontend_tool_imports) + ",\n"
        code += "} from '"
        code += frontend_tools_import_path
        code += "';\n"

    # Only add MCP server lookup if used
    if has_mcp:
        code += """
// ============================================================================
// MCP Server Lookup
// ============================================================================

const MCP_SERVER_MAP: Record<string, any> = {
"""
        code += "\n".join(mcp_map_entries) + "\n"
        code += "};\n"

    # Only add skill lookup if used
    if has_skills:
        code += """
/**
 * Map skill IDs to SkillSpec objects, converting to AgentSkillSpec shape.
 */
const SKILL_MAP: Record<string, any> = {
"""
        code += "\n".join(skill_map_entries) + "\n"
        code += "};\n"
        code += """
function toAgentSkillSpec(skill: SkillSpec) {
    return {
        id: skill.id,
        name: skill.name,
        description: skill.description,
        version: skill.version ?? '0.0.1',
        tags: skill.tags,
        enabled: skill.enabled,
        requiredEnvVars: skill.requiredEnvVars,
        icon: skill.icon,
        emoji: skill.emoji,
    };
}
"""

    # Only add tool lookup if used
    if has_tools:
        code += """
/**
 * Map backend tool IDs to BackendToolSpec objects.
 */
const TOOL_MAP: Record<string, any> = {
"""
        code += "\n".join(tool_map_entries) + "\n"
        code += "};\n"

    # Only add frontend tool lookup if used
    if has_frontend_tools:
        code += """
/**
 * Map frontend tool IDs to FrontendToolSpec objects.
 */
const FRONTEND_TOOL_MAP: Record<string, any> = {
"""
        code += "\n".join(frontend_tool_map_entries) + "\n"
        code += "};\n"

    code += """
// ============================================================================
// Agent Specs
// ============================================================================

"""

    # Organize specs by subfolder for TypeScript
    from collections import defaultdict

    specs_by_folder: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for folder, spec in specs:
        specs_by_folder[folder].append(spec)

    # Sort folders: empty string (root) first, then alphabetically
    sorted_folders = sorted(
        specs_by_folder.keys(), key=lambda x: "" if x == "" else f"z{x}"
    )

    # Generate agent spec constants organized by folder
    agent_ids = []

    for folder in sorted_folders:
        folder_specs = specs_by_folder[folder]

        # Add folder header if not root
        if folder:
            code += f"// {folder.replace('-', ' ').title()} Agents\n"
            code += f"// {'=' * 76}\n\n"

        for spec in folder_specs:
            spec = _sanitize_spec_for_codegen(spec)
            agent_id = spec["id"]
            version = spec["version"]
            # Prefix agent ID with folder name for uniqueness
            full_agent_id = f"{folder}/{agent_id}" if folder else agent_id
            # Create constant name: e.g., "data-acquisition" -> "DATA_ACQUISITION_AGENTSPEC"
            # But if id already ends with "-agent", don't duplicate: "x-agent" -> "X_AGENTSPEC"
            # NO folder prefix for TypeScript constants
            base_name = agent_id.upper().replace("-", "_")

            if agent_id.endswith("-agent"):
                const_name = base_name + "_SPEC"
            else:
                const_name = base_name + "_AGENTSPEC"
            const_name += version_suffix(version)
            agent_ids.append((full_agent_id, const_name, folder))

            # Get MCP servers
            mcp_server_ids = [
                versioned_ref(*split_spec_ref(sid))
                for sid in spec.get("mcp_servers", [])
            ]
            if has_mcp and mcp_server_ids:
                mcp_servers_str = ", ".join(
                    f"MCP_SERVER_MAP['{sid}']" for sid in mcp_server_ids
                )
            else:
                mcp_servers_str = ""

            # Get skills - resolve to AgentSkillSpec via toAgentSkillSpec
            skill_ids_list = [
                versioned_ref(*split_spec_ref(sid)) for sid in spec.get("skills", [])
            ]
            if has_skills and skill_ids_list:
                skills_str = ", ".join(
                    f"(SKILL_MAP['{sid}'] ? toAgentSkillSpec(SKILL_MAP['{sid}']) : undefined)"
                    for sid in skill_ids_list
                )
            else:
                skills_str = ""

            # Get backend tools - resolve to BackendToolSpec via TOOL_MAP
            tool_ids_list = [
                versioned_ref(*split_spec_ref(sid))
                for sid in spec.get("backend_tools", [])
            ]
            if has_tools and tool_ids_list:
                tools_str = ", ".join(f"TOOL_MAP['{tid}']" for tid in tool_ids_list)
            else:
                tools_str = ""

            # Get frontend tools - resolve to FrontendToolSpec via FRONTEND_TOOL_MAP
            frontend_tool_ids_list = [
                versioned_ref(*split_spec_ref(sid))
                for sid in spec.get("frontend_tools", [])
            ]
            if has_frontend_tools and frontend_tool_ids_list:
                frontend_tools_str = ", ".join(
                    f"FRONTEND_TOOL_MAP['{ftid}']" for ftid in frontend_tool_ids_list
                )
            else:
                frontend_tools_str = ""

            # Frontend render tools - inline structured data read verbatim
            frontend_render_tools = spec.get("frontend_render_tools") or []
            frontend_render_tools_ts_line = (
                f"    frontendRenderTools: {_fmt_ts_literal(frontend_render_tools)},\n"
                if frontend_render_tools
                else ""
            )

            # Format tags and suggestions as arrays
            tags = spec.get("tags", [])
            tags_str = "[" + ", ".join(f"'{t}'" for t in tags) + "]"

            domain_val = spec.get("domain") or spec.get("vertical")
            domain_ts = f"'{domain_val}'" if domain_val else "undefined"

            suggestions = spec.get("suggestions", [])
            suggestions_str = _fmt_ts_suggestions(suggestions)

            # How it presents itself, written only for an agent that says it.
            presentation_ts_lines = "".join(
                f"    {key}: {_fmt_ts_literal(str(spec[key]).strip())},\n"
                for key in ("tagline", "presentation")
                if spec.get(key)
            )

            # Format optional fields
            icon = f"'{spec.get('icon')}'" if spec.get("icon") else "undefined"
            emoji = f"'{spec.get('emoji')}'" if spec.get("emoji") else "undefined"
            color = f"'{spec.get('color')}'" if spec.get("color") else "undefined"
            system_prompt = spec.get("system_prompt")
            system_prompt_codemode_addons = spec.get("system_prompt_codemode_addons")

            # Escape backticks for TypeScript template literals
            if system_prompt:
                system_prompt = system_prompt.replace("`", "\\`")
            if system_prompt_codemode_addons:
                system_prompt_codemode_addons = system_prompt_codemode_addons.replace(
                    "`", "\\`"
                )

            welcome_message = spec.get("welcome_message")
            welcome_notebook = spec.get("welcome_notebook")
            welcome_document = spec.get("welcome_document")

            # Clean description for TypeScript (multi-line template literal)
            description = (
                spec["description"].replace("\n", " ").replace("  ", " ").strip()
            )
            display_name = spec.get("title", spec["name"]).replace("'", "\\'")

            # Model field
            model_id = spec.get("model")
            model_ts = f"'{model_id}'" if model_id else "undefined"
            model_additionals = spec.get("model_additionals") or []
            model_additionals_ts_line = (
                f"    modelAdditionals: {_fmt_ts_literal(model_additionals)},\n"
                if model_additionals
                else ""
            )
            optional = optional_of(spec)
            optional_ts_line = (
                "    optional: "
                + _fmt_ts_literal(
                    {
                        "mcpServers": optional["mcp_servers"],
                        "skills": optional["skills"],
                        **(
                            {"backendTools": optional["backend_tools"]}
                            if optional.get("backend_tools")
                            else {}
                        ),
                        "atLeastOne": optional["at_least_one"],
                    }
                )
                + ",\n"
                if optional
                else ""
            )
            voice = voice_of(spec)
            voice_ts_line = (
                f"    voice: {_fmt_ts_literal(voice)},\n" if voice is not None else ""
            )
            identity_val = spec.get("identity")
            voice_ts_line += (
                f"    identity: '{identity_val}',\n" if identity_val else ""
            )
            inference_provider = spec.get("inference_provider")
            inference_provider_ts = (
                f"'{inference_provider}'" if inference_provider else "undefined"
            )
            disable_tool_approvals = spec.get(
                "disable_tool_approvals", spec.get("disableToolApprovals")
            )
            disable_tool_approvals_line = (
                f"    disableToolApprovals: {'true' if bool(disable_tool_approvals) else 'false'},\n"
                if disable_tool_approvals is not None
                else ""
            )

            # Sandbox variant field
            sandbox_variant = spec.get("sandbox_variant")
            sandbox_variant_ts = (
                f"'{sandbox_variant}'" if sandbox_variant else "undefined"
            )
            harness = spec.get("harness") or "pydantic-ai"
            runtime_engine = runtime_engine_of(spec)

            # New flow-level fields
            goal_raw = spec.get("goal")
            goal_ts = (
                f"`{goal_raw.replace(chr(10), ' ').replace('  ', ' ').strip().replace('`', chr(92) + '`')}`"
                if goal_raw
                else "undefined"
            )
            transport_val = spec.get("transport")
            transport_ts = f"'{transport_val}'" if transport_val else "undefined"
            delegable_ts = _fmt_ts_delegable(spec.get("delegable", []))
            ui_ts = _fmt_ts_literal(list(spec.get("ui") or []))
            triggers_val = list(spec.get("triggers") or [])
            model_cfg = spec.get("model_config")
            mcp_srv_tools = spec.get("mcp_server_tools")
            guardrails_val = spec.get("guardrails")
            evals_val = spec.get("evals")
            codemode_val = spec.get("codemode")
            output_val = spec.get("output")
            advanced_val = spec.get("advanced")
            checkpoints_val = spec.get("checkpoints")
            auth_policy = spec.get("authorization_policy")
            auth_policy_ts = (
                f"'{auth_policy}'" if auth_policy is not None else "undefined"
            )
            notifs = spec.get("notification_addresses")
            memory_val = spec.get("memory")
            memory_ts = f"'{memory_val}'" if memory_val else "undefined"
            decider_val = spec.get("decider")
            decider_ts = f"'{decider_val}'" if decider_val else "undefined"
            pre_hooks_val = spec.get("pre_hooks")
            post_hooks_val = spec.get("post_hooks")
            tool_hooks_val = spec.get("tool_hooks")
            parameters_val = spec.get("parameters")
            subagents_val = spec.get("subagents")
            subagents_ts = _fmt_ts_literal(
                _normalize_subagents_for_typescript(subagents_val)
            )
            inference_provider_line = (
                f"    inferenceProvider: {inference_provider_ts},\n"
                if inference_provider
                else ""
            )

            code += f"""export const {const_name}: Agentspec = {{
    id: '{full_agent_id}',
    version: '{version}',
                name: '{display_name}',
    kind: '{spec.get("kind") or "chat"}',
    description: `{description}`,
    tags: {tags_str},
    domain: {domain_ts},
    enabled: {str(spec.get("enabled", True)).lower()},
    listed: {str(spec.get("listed", True)).lower()},
{optional_ts_line}    model: {model_ts},
{model_additionals_ts_line}{inference_provider_line}    mcpServers: [{mcp_servers_str}],
    skills: [{skills_str}].filter(Boolean) as SkillSpec[],
    backendTools: [{tools_str}],
{disable_tool_approvals_line}    frontendTools: [{frontend_tools_str}],
{frontend_render_tools_ts_line}    environmentName: '{spec.get("environment_name", "ai-agents-env")}',
    icon: {icon},
    emoji: {emoji},
    color: {color},
{presentation_ts_lines}    suggestions: {suggestions_str},
    welcomeMessage: {_fmt_ts_literal(welcome_message)},
    welcomeNotebook: {_fmt_ts_literal(welcome_notebook)},
    welcomeDocument: {_fmt_ts_literal(welcome_document)},
    sandboxVariant: {sandbox_variant_ts},
    harness: '{harness}',
    runtimeEngine: '{runtime_engine}',
    systemPrompt: {f"`{system_prompt}`" if system_prompt else "undefined"},
    systemPromptCodemodeAddons: {f"`{system_prompt_codemode_addons}`" if system_prompt_codemode_addons else "undefined"},
    goal: {goal_ts},
    delegable: {delegable_ts},
    transport: {transport_ts},
    ui: {ui_ts},
    protocols: {_fmt_ts_literal([str(p) for p in spec.get("protocols") or []])},
    triggers: {_fmt_ts_literal(triggers_val)},
    modelConfig: {_fmt_ts_literal(model_cfg)},
    mcpServerTools: {_fmt_ts_literal(mcp_srv_tools)},
    guardrails: {_fmt_ts_literal(guardrails_val)},
    evals: {_fmt_ts_literal(evals_val)},
    codemode: {_fmt_ts_literal(codemode_val)},
    output: {_fmt_ts_literal(output_val)},
    advanced: {_fmt_ts_literal(advanced_val)},
    checkpoints: {_fmt_ts_literal(checkpoints_val)},
    authorizationPolicy: {auth_policy_ts},
    policy: {_fmt_ts_literal(spec.get("policy"))},
    notificationAddresses: {_fmt_ts_literal(notifs)},
    memory: {memory_ts},
    decider: {decider_ts},
    preHooks: {_fmt_ts_literal(pre_hooks_val)},
    postHooks: {_fmt_ts_literal(post_hooks_val)},
    toolHooks: {_fmt_ts_literal(tool_hooks_val)},
    parameters: {_fmt_ts_literal(parameters_val)},
    subagents: {subagents_ts},
{voice_ts_line}}};

"""

    # Generate registry organized by folder
    code += """// ============================================================================
// Agent Specs Registry
// ============================================================================

export const AGENTSPECS: Record<string, Agentspec> = {
"""

    # Sort by folder for organized registry
    for folder in sorted_folders:
        folder_agents = [(aid, cname) for aid, cname, f in agent_ids if f == folder]
        if folder_agents and folder:
            code += f"  // {folder.replace('-', ' ').title()}\n"
        for full_agent_id, const_name in folder_agents:
            code += f"  '{full_agent_id}': {const_name},\n"
        if folder_agents and folder:
            code += "\n"

    code += """};

function resolveAgentId(agentId: string): string {
  if (agentId in AGENTSPECS) return agentId;
  const idx = agentId.lastIndexOf(':');
  if (idx > 0) {
    const base = agentId.slice(0, idx);
    if (base in AGENTSPECS) return base;
  }
  // A former id (agentspecs' renamed_from_apps.json): the agent it is now.
  const renamed = renamedAgentRef(agentId);
  return renamed ? renamed.slice(0, renamed.lastIndexOf(':')) : agentId;
}

/**
 * Get an agent specification by ID.
 */
export function getAgentspecs(agentId: string): Agentspec | undefined {
  return AGENTSPECS[resolveAgentId(agentId)];
}

/**
 * List all available agent specifications.
 *
 * @param prefix - If provided, only return specs whose ID starts with this prefix.
 */
export function listAgentspecs(prefix?: string): Agentspec[] {
  const specs = Object.values(AGENTSPECS);
  return prefix !== undefined ? specs.filter(s => s.id.startsWith(prefix)) : specs;
}

/**
 * Collect all required environment variables for an agent spec.
 *
 * Iterates over the spec's MCP servers and skills and returns the
 * deduplicated union of their `requiredEnvVars` arrays, without those of
 * the servers and skills it starts without (`optional`).
 */
export function getAgentspecRequiredEnvVars(spec: Agentspec): string[] {
  const vars = new Set<string>();
    const baseEnvVar = (v: string): string => v.split(':')[0] ?? v;
  for (const server of spec.mcpServers) {
    if (isAgentspecComponentOptional(spec, 'mcpServer', server.id)) continue;
    for (const v of server.requiredEnvVars ?? []) {
            vars.add(baseEnvVar(v));
    }
  }
  for (const skill of spec.skills) {
    if (isAgentspecComponentOptional(spec, 'skill', skill.id)) continue;
    for (const v of skill.requiredEnvVars ?? []) {
            vars.add(baseEnvVar(v));
    }
  }
  return Array.from(vars);
}
"""

    return code


def update_init_file(
    specs: List[tuple[str, Dict[str, Any]]], init_file_path: Path
) -> None:
    """Update __init__.py with the new agent spec constants."""
    # Collect all constant names
    const_names = []
    for folder, spec in specs:
        agent_id = spec["id"]
        if folder:
            base_name = (
                f"{folder}_{agent_id}".upper().replace("-", "_").replace("/", "_")
            )
        else:
            base_name = agent_id.upper().replace("-", "_")

        if agent_id.endswith("-agent"):
            const_name = base_name + "_SPEC"
        else:
            const_name = base_name + "_AGENTSPEC"
        const_names.append(const_name)

    # Sort for consistent ordering
    const_names.sort()

    # Read the current __init__.py
    with open(init_file_path, "r") as f:
        content = f.read()

    # Find the agents import block and replace it
    import re

    # Pattern to match the entire from .agents import block
    pattern = r"(from \.agents import \(\n)(.*?)(\n\))"

    # Build new imports
    new_imports = "    AGENTSPECS,\n"
    for const_name in const_names:
        new_imports += f"    {const_name},\n"
    new_imports += "    get_agent_spec,\n"
    new_imports += "    list_agentspecs,"

    # Replace the imports
    new_content = re.sub(pattern, r"\1" + new_imports + r"\3", content, flags=re.DOTALL)

    # Write back
    with open(init_file_path, "w") as f:
        f.write(new_content)


def generate_subfolder_structure(specs: List[tuple[str, Dict[str, Any]]], args):
    """Generate separate agent files per subfolder."""
    from collections import defaultdict

    # Organize specs by folder
    specs_by_folder: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for folder, spec in specs:
        specs_by_folder[folder].append(spec)

    # Get MCP and skills specs directories
    mcp_specs_dir = args.specs_dir.parent / "mcp-servers"
    skills_specs_dir = args.specs_dir.parent / "skills"
    tools_specs_dir = args.specs_dir.parent / "backend-tools"

    # Determine base directories
    python_base = args.python_output.parent / "agents"
    typescript_base = args.typescript_output.parent / "agents"
    python_base.mkdir(parents=True, exist_ok=True)
    typescript_base.mkdir(parents=True, exist_ok=True)

    print(f"Generating subfolder structure in {python_base} and {typescript_base}...")

    # Generate files for each folder
    all_python_imports = []
    all_typescript_imports = []

    for folder, folder_specs in sorted(specs_by_folder.items()):
        is_root = not folder
        if is_root:
            print("  Generating agents for root level")
        else:
            print(f"  Generating agents for subfolder: {folder}")

        # Convert folder name to valid Python module name (replace hyphens with underscores)
        folder_python_name = folder.replace("-", "_") if folder else "agents"

        # Create Python output file
        if is_root:
            python_file = python_base / "agents.py"
        else:
            python_folder_dir = python_base / folder_python_name
            python_folder_dir.mkdir(parents=True, exist_ok=True)
            python_file = python_folder_dir / "agents.py"

        # Generate Python code for this folder
        python_code = generate_python_code([(folder, spec) for spec in folder_specs])
        with open(python_file, "w") as f:
            f.write(python_code)

        # Create __init__.py for Python subfolder
        if not is_root:
            python_init = python_folder_dir / "__init__.py"
            with open(python_init, "w") as f:
                f.write("""# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

from .agents import *

__all__ = ["AGENTSPECS", "get_agent_spec", "list_agentspecs"]
""")

        # Collect imports for main index
        if is_root:
            all_python_imports.append("from .agents import AGENTSPECS as ROOT_AGENTS")
        else:
            all_python_imports.append(
                f"from .{folder_python_name} import AGENTSPECS as {folder_python_name.upper()}_AGENTS"
            )

        # Create TypeScript output file
        if is_root:
            typescript_file = typescript_base / "agents.ts"
        else:
            typescript_folder_dir = typescript_base / folder
            typescript_folder_dir.mkdir(parents=True, exist_ok=True)
            typescript_file = typescript_folder_dir / "agents.ts"

        # Generate TypeScript code for this folder
        typescript_code = generate_typescript_code(
            [(folder, spec) for spec in folder_specs],
            str(mcp_specs_dir),
            str(skills_specs_dir),
            str(tools_specs_dir),
        )
        with open(typescript_file, "w") as f:
            f.write(typescript_code)

        # Create index.ts for TypeScript subfolder
        if not is_root:
            typescript_index = typescript_folder_dir / "index.ts"
            with open(typescript_index, "w") as f:
                f.write("""/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

export * from './agents';
""")

        # Collect imports for main index
        if is_root:
            all_typescript_imports.append("export * from './agents';")
        else:
            all_typescript_imports.append(f"export * from './{folder}';")

    # Create main Python index file
    python_index = python_base / "__init__.py"
    python_index_content = """# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

\"\"\"
Agent Library - Subfolder Organization.

THIS FILE IS AUTO-GENERATED. DO NOT EDIT MANUALLY.
\"\"\"

from typing import Dict
from agent_runtimes.types import Agentspec

"""

    # Add imports
    for imp in all_python_imports:
        python_index_content += f"{imp}\n"

    # Merge all agent specs
    python_index_content += """
# Merge all agent specs from subfolders
AGENTSPECS: Dict[str, Agentspec] = {}
"""

    for folder in sorted(specs_by_folder.keys()):
        if folder:
            folder_python_name = folder.replace("-", "_")
            python_index_content += (
                f"AGENTSPECS.update({folder_python_name.upper()}_AGENTS)\n"
            )
        else:
            python_index_content += "AGENTSPECS.update(ROOT_AGENTS)\n"

    python_index_content += """

def get_agent_spec(agent_id: str) -> Agentspec | None:
    \"\"\"Get an agent specification by ID.\"\"\"
    spec = AGENTSPECS.get(agent_id)
    if spec is not None:
        return spec
    base, _, ver = agent_id.rpartition(':')
    if base and '.' in ver:
        return AGENTSPECS.get(base)
    return None


def list_agentspecs(prefix: str | None = None) -> list[Agentspec]:
    \"\"\"List all available agent specifications.

    Args:
        prefix: If provided, only return specs whose ID starts with this prefix.
    \"\"\"
    specs = list(AGENTSPECS.values())
    if prefix is not None:
        specs = [s for s in specs if s.id.startswith(prefix)]
    return specs

__all__ = ["AGENTSPECS", "get_agent_spec", "list_agentspecs"]
"""

    with open(python_index, "w") as f:
        f.write(python_index_content)

    # Create main TypeScript index file
    typescript_index = typescript_base / "index.ts"
    typescript_index_content = """/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Agent Library - Subfolder Organization.
 *
 * THIS FILE IS AUTO-GENERATED. DO NOT EDIT MANUALLY.
 */

import type { Agentspec } from '../../types';
import { isAgentspecComponentOptional } from '../../types/agentspecs';
import { renamedAgentRef } from '../renamedAgents';

"""

    # Import AGENTSPECS from each subfolder
    for folder in sorted(specs_by_folder.keys()):
        if folder:
            folder_const = folder.replace("-", "_").upper()
            typescript_index_content += (
                f"import {{ AGENTSPECS as {folder_const}_AGENTS }} from './{folder}';\n"
            )
        else:
            typescript_index_content += (
                "import { AGENTSPECS as ROOT_AGENTS } from './agents';\n"
            )

    typescript_index_content += """
// Merge all agent specs from subfolders
export const AGENTSPECS: Record<string, Agentspec> = {
"""

    for folder in sorted(specs_by_folder.keys()):
        if folder:
            folder_const = folder.replace("-", "_").upper()
            typescript_index_content += f"  ...{folder_const}_AGENTS,\n"
        else:
            typescript_index_content += "  ...ROOT_AGENTS,\n"

    typescript_index_content += """};

function resolveAgentId(agentId: string): string {
  if (agentId in AGENTSPECS) return agentId;
  const idx = agentId.lastIndexOf(':');
  if (idx > 0) {
    const base = agentId.slice(0, idx);
    if (base in AGENTSPECS) return base;
  }
  // A former id (agentspecs' renamed_from_apps.json): the agent it is now.
  const renamed = renamedAgentRef(agentId);
  return renamed ? renamed.slice(0, renamed.lastIndexOf(':')) : agentId;
}

/**
 * Get an agent specification by ID.
 */
export function getAgentspecs(agentId: string): Agentspec | undefined {
  return AGENTSPECS[resolveAgentId(agentId)];
}

/**
 * List all available agent specifications.
 *
 * @param prefix - If provided, only return specs whose ID starts with this prefix.
 */
export function listAgentspecs(prefix?: string): Agentspec[] {
  const specs = Object.values(AGENTSPECS);
  return prefix !== undefined ? specs.filter(s => s.id.startsWith(prefix)) : specs;
}

/**
 * Collect all required environment variables for an agent spec, without
 * those of the servers and skills it starts without (`optional`).
 */
export function getAgentspecRequiredEnvVars(spec: Agentspec): string[] {
  const vars = new Set<string>();
  for (const server of spec.mcpServers) {
    if (isAgentspecComponentOptional(spec, 'mcpServer', server.id)) continue;
    for (const v of server.requiredEnvVars ?? []) {
      vars.add(v);
    }
  }
  for (const skill of spec.skills) {
    if (isAgentspecComponentOptional(spec, 'skill', skill.id)) continue;
    for (const v of skill.requiredEnvVars ?? []) {
      vars.add(v);
    }
  }
  return Array.from(vars);
}
"""

    with open(typescript_index, "w") as f:
        f.write(typescript_index_content)

    print(f"✓ Generated {len(specs_by_folder)} subfolder(s)")


def generate_presentations_typescript_code(
    specs: List[tuple[str, Dict[str, Any]]],
) -> str:
    """The agents that present themselves, without the catalogue.

    A page that only names an agent (a tab, a card, a slide) reads its name,
    its emoji, its tagline and its presentation here: a module of a few
    kilobytes, where the catalogue of every agent is several hundred.
    """
    entries = []
    for _folder, spec in sorted(specs, key=lambda item: item[1]["id"]):
        if not spec.get("presentation") and not spec.get("tagline"):
            continue
        entry = {
            "id": spec["id"],
            "version": spec.get("version", "0.0.1"),
            "name": spec.get("title", spec["name"]),
            "emoji": spec.get("emoji") or "",
            "description": " ".join(str(spec.get("description", "")).split()),
            "tagline": str(spec.get("tagline") or "").strip(),
            "presentation": str(spec.get("presentation") or "").strip(),
        }
        entries.append(
            f"  {json.dumps(spec['id'])}: "
            + json.dumps(entry, ensure_ascii=False, indent=2).replace("\n", "\n  ")
            + ","
        )
    body = "\n".join(entries)
    return f"""/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The agents that present themselves: each one's name, emoji, description,
 * one-line tagline and presentation (a Markdown document), by its id —
 * without the catalogue of every agent, for a page that only names them.
 *
 * This file is AUTO-GENERATED from YAML specifications.
 * DO NOT EDIT MANUALLY - run 'make specs' to regenerate.
 *
 * @module specs/agentPresentations
 */

/** How an agent presents itself. */
export type AgentPresentation = {{
  /** Its id in the catalogue. */
  id: string;
  version: string;
  name: string;
  emoji: string;
  description: string;
  /** What it does on its own, in one line. */
  tagline: string;
  /** What it is, as one Markdown document. */
  presentation: string;
}};

export const AGENT_PRESENTATIONS: Record<string, AgentPresentation> = {{
{body}
}};

/** An agent's presentation, by `id` or `id:version`; none for one that says none. */
export function getAgentPresentation(
  agentId: string,
): AgentPresentation | undefined {{
  return AGENT_PRESENTATIONS[agentId.split(':')[0]];
}}
"""


def ensure_specs_barrel(specs_dir: Path) -> None:
    """Ensure top-level TypeScript specs barrel file exists.

    This keeps imports like ``from './specs'`` valid even when regenerating
    from an empty ``src/specs`` tree.
    """
    specs_dir.mkdir(parents=True, exist_ok=True)
    index_path = specs_dir / "index.ts"
    index_path.write_text(
        """/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Specs exports.
 *
 * This file is AUTO-GENERATED. DO NOT EDIT MANUALLY.
 */

export * from './agents';
export * from './teams';
export * from './flows';
export * from './envvars';
export * from './evals';
export * from './strategies';
export * from './mcpServers';
export * from './memory';
export * from './decisions';
export * from './models';
export * from './modelProviders';
export * from './notifications';
export * from './voices';
export * from './outputs';
export * from './skills';
export * from './backendTools';
export * from './triggers';
export * from './ui';
export * from './uiRenderers';
export * from './runtimeEngines';
export * from './protocols';
export * from './frames';
export * from './harnesses';
export * from './sessionFiles';
export * from './policies';
export * from './guards';
export * from './gates';
export * from './tracks';
export * from './ops';
export * from './agentCatalogue';
export * from './pluginManifests';
export * from './scenes';
export * from './actions';
export * from './agentspecSchema';
"""
    )


def main():
    """Main entry point."""
    parser = argparse.ArgumentParser(
        description="Generate Python and TypeScript code from YAML agent specifications"
    )
    parser.add_argument(
        "--specs-dir",
        type=Path,
        default=Path("specs/agents"),
        help="Directory containing YAML agent specifications",
    )
    parser.add_argument(
        "--python-output",
        type=Path,
        default=Path("agent_runtimes/config/agents.py"),
        help="Output path for generated Python code (if using --subfolder-structure, this will be the parent directory)",
    )
    parser.add_argument(
        "--typescript-output",
        type=Path,
        default=Path("src/config/agents.ts"),
        help="Output path for generated TypeScript code (if using --subfolder-structure, this will be the parent directory)",
    )
    parser.add_argument(
        "--subfolder-structure",
        action="store_true",
        help="Generate separate files per subfolder instead of one combined file",
    )
    parser.add_argument(
        "--catalogue-python-output",
        type=Path,
        help="The agent catalogue, every agent as its spec says it, flat (Python)",
    )
    parser.add_argument(
        "--catalogue-typescript-output",
        type=Path,
        help="The agent catalogue (TypeScript)",
    )
    parser.add_argument(
        "--actions-python-output",
        type=Path,
        help="The action classes of every tool and MCP server, and each agent's behaviours (Python)",
    )
    parser.add_argument(
        "--actions-typescript-output",
        type=Path,
        help="The action classes (TypeScript)",
    )
    parser.add_argument(
        "--schema-typescript-output",
        type=Path,
        help="The agent spec's JSON Schema, for the page's editors (TypeScript)",
    )

    args = parser.parse_args()

    # Check specs directory exists
    if not args.specs_dir.exists():
        print(f"Error: Specs directory not found: {args.specs_dir}", file=sys.stderr)
        sys.exit(1)

    # Load YAML specifications
    print(f"Loading agent specifications from {args.specs_dir}...")
    specs = load_yaml_specs(args.specs_dir)
    check_avatar_icons(specs)
    print(f"Loaded {len(specs)} agent specification(s)")

    if args.subfolder_structure:
        # Generate separate files per subfolder
        generate_subfolder_structure(specs, args)
        ensure_specs_barrel(args.typescript_output.parent)
        # The agents that present themselves, beside the catalogue and out of
        # the barrel: read alone, by a page that does not load the catalogue.
        presentations_path = args.typescript_output.parent / "agentPresentations.ts"
        print(f"Generating agent presentations to {presentations_path}...")
        presentations_path.write_text(generate_presentations_typescript_code(specs))
    else:
        # Generate Python code (single file)
        print(f"Generating Python code to {args.python_output}...")
        python_code = generate_python_code(specs)
        args.python_output.parent.mkdir(parents=True, exist_ok=True)
        with open(args.python_output, "w") as f:
            f.write(python_code)

        # Generate TypeScript code (single file)
        print(f"Generating TypeScript code to {args.typescript_output}...")
        # Get MCP and skills specs directories (siblings to agents directory)
        mcp_specs_dir = args.specs_dir.parent / "mcp-servers"
        skills_specs_dir = args.specs_dir.parent / "skills"
        tools_specs_dir = args.specs_dir.parent / "backend-tools"
        typescript_code = generate_typescript_code(
            specs,
            str(mcp_specs_dir),
            str(skills_specs_dir),
            str(tools_specs_dir),
        )
        args.typescript_output.parent.mkdir(parents=True, exist_ok=True)
        with open(args.typescript_output, "w") as f:
            f.write(typescript_code)

        ensure_specs_barrel(args.typescript_output.parent)

        # Update __init__.py with new agent spec constants
        init_file_path = args.python_output.parent / "__init__.py"
        if init_file_path.exists():
            print(f"Updating {init_file_path}...")
            update_init_file(specs, init_file_path)

    catalogue_outputs = (
        args.catalogue_python_output,
        args.catalogue_typescript_output,
        args.actions_python_output,
        args.actions_typescript_output,
        args.schema_typescript_output,
    )
    if any(catalogue_outputs):
        if not all(catalogue_outputs):
            raise SystemExit(
                "Error: the agent catalogue is written whole: give --catalogue-python-output, "
                "--catalogue-typescript-output, --actions-python-output, "
                "--actions-typescript-output and --schema-typescript-output"
            )
        from agent_catalogue import write_catalogue

        write_catalogue(args.specs_dir, *catalogue_outputs)

    print("✅ Code generation complete!")


if __name__ == "__main__":
    main()
