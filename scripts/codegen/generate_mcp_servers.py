#!/usr/bin/env python3
# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""
Generate Python and TypeScript code from YAML MCP server specifications.

Usage:
    python generate_mcp_servers.py \\
      --specs-dir specs/mcp-servers \\
      --python-output agent_runtimes/mcp/catalog_mcp_servers.py \\
      --typescript-output src/config/mcpServers.ts
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import yaml
from marks import check_marks
from versioning import ensure_spec_version, version_suffix

#: What an ``install`` says is installed (agentspecs: mcp-servers, skills).
INSTALL_TYPES = ("npm", "python", "docker", "git", "remote", "built-in", "other")


def install_of(spec: dict) -> dict | None:
    """A spec's ``install``, checked: ``{type, command, note?}``; None when it has none.

    Raises
    ------
    ValueError
        When it is not of that shape, in a sentence naming the spec.
    """
    install = spec.get("install")
    if install is None:
        return None
    where = f"{spec.get('id')}: install"
    if not isinstance(install, dict) or set(install) - {"type", "command", "note"}:
        raise ValueError(f"{where} is {{type, command, note}}, not {install!r}")
    if install.get("type") not in INSTALL_TYPES:
        raise ValueError(
            f"{where}.type is one of {', '.join(INSTALL_TYPES)}, not {install.get('type')!r}"
        )
    command = install.get("command", "")
    if not isinstance(command, str):
        raise ValueError(f"{where}.command is a shell command, a string")
    if not command.strip() and install["type"] not in ("remote", "built-in", "other"):
        raise ValueError(
            f"{where}.command says how a {install['type']} install is run: it is empty"
        )
    out = {"type": install["type"], "command": command.strip()}
    if install.get("note"):
        out["note"] = " ".join(str(install["note"]).split())
    return out


def load_mcp_specs(specs_dir: Path) -> list[dict[str, Any]]:
    """Load all MCP server YAML specifications from a directory."""
    specs = []
    for yaml_file in sorted(specs_dir.glob("*.yaml")):
        with open(yaml_file) as f:
            spec = yaml.safe_load(f)
            ensure_spec_version(spec)
            specs.append(spec)
    return specs


def generate_python_code(specs: list[dict[str, Any]]) -> str:
    """Generate Python code from MCP server specifications."""
    lines = [
        "# Copyright (c) 2025-2026 Datalayer, Inc.",
        "# Distributed under the terms of the Modified BSD License.",
        '"""',
        "MCP Server Catalog.",
        "",
        "Predefined MCP server configurations that can be used by agents.",
        "Credentials are configured via environment variables.",
        "",
        "This file is AUTO-GENERATED from YAML specifications.",
        "DO NOT EDIT MANUALLY - run 'make specs' to regenerate.",
        '"""',
        "",
        "import os",
        *(
            ["import tempfile"]
            if any("$TMPDIR" in spec.get("args", []) for spec in specs)
            else []
        ),
        "from typing import Dict",
        "",
        "from agent_runtimes.types import "
        + ("InstallSpec, " if any(spec.get("install") for spec in specs) else "")
        + "MCPServer"
        + (", MCPServerAuth" if any(spec.get("auth") for spec in specs) else ""),
        "",
        "# " + "=" * 76,
        "# MCP Server Definitions",
        "# " + "=" * 76,
        "",
    ]

    # Generate server constants
    for spec in specs:
        server_id = spec["id"]
        version = spec["version"]
        const_name = (
            f"{server_id.upper().replace('-', '_')}_MCP_SERVER{version_suffix(version)}"
        )

        # Format args properly
        args_list = spec.get("args", [])
        if args_list:
            arg_items = []
            for arg in args_list:
                if arg == "$TMPDIR":
                    arg_items.append("        tempfile.gettempdir()")
                else:
                    arg_items.append(f'        "{arg}"')
            args_formatted = "[\n" + ",\n".join(arg_items) + ",\n    ]"
        else:
            args_formatted = "[]"

        # Format env dict
        env_dict = spec.get("env", {})
        if env_dict:
            env_formatted = (
                "{\n"
                + ",\n".join(
                    f'        "{key}": "{value}"' for key, value in env_dict.items()
                )
                + ",\n    }"
            )
        else:
            env_formatted = None

        # Format envvars
        envvars = spec.get("envvars", [])
        if envvars:
            envvars_formatted = "[" + ", ".join(f'"{v}"' for v in envvars) + "]"
        else:
            envvars_formatted = "[]"

        # Format optional fields
        icon = f'"{spec.get("icon")}"' if spec.get("icon") else "None"
        emoji = f'"{spec.get("emoji")}"' if spec.get("emoji") else "None"

        # A remote server names no command: it is reached at its url with its
        # headers (`transport: streamable-http`, the Datalayer gateway's
        # toolsets). A local one names the command that runs it.
        command = f'"{spec["command"]}"' if spec.get("command") else "None"

        lines.extend(
            [
                f"{const_name} = MCPServer(",
                f'    id="{server_id}",',
                f'    version="{version}",',
                f'    name="{spec["name"]}",',
                f'    description="{spec["description"]}",',
                f"    icon={icon},",
                f"    emoji={emoji},",
                f"    command={command},",
                f"    args={args_formatted},",
                f'    transport="{spec.get("transport", "stdio")}",',
                f"    enabled={spec.get('enabled', False)},",
                "    tools=[],",
            ]
        )
        # Where an HTTP server is reached: a remote one is connected to there
        # (`odoo-accounting`), a local one's command listens there
        # (`google-workspace`).
        if spec.get("url"):
            lines.append(f'    url="{spec["url"]}",')
        # The headers a remote server is sent with every request, their
        # `${VAR}` expanded as it starts (the bearer among them).
        headers = spec.get("headers") or {}
        if headers:
            lines.append("    headers={")
            for key, value in headers.items():
                lines.append(f'        "{key}": "{value}",')
            lines.append("    },")
        # A bearer minted for the run: an AgentCore Gateway trusting
        # the identity named, never a header written in the spec.
        if spec.get("auth"):
            auth = spec["auth"]
            lines.append(
                f'    auth=MCPServerAuth(kind="{auth["kind"]}", identity="{auth["identity"]}"),'
            )

        # Add env field if present
        if env_formatted:
            lines.append(f"    env={env_formatted},")

        lines.append(f"    required_env_vars={envvars_formatted},")
        # The UI plugins it brings to the chat.
        if spec.get("ui"):
            lines.append(f"    ui={json.dumps(list(spec['ui']), ensure_ascii=False)},")
        # Whether an agent's owner may lend a connection to it: said only when so.
        if spec.get("lendable"):
            lines.append("    lendable=True,")
        # What the code its tools write reads in the code sandbox: given there
        # when the account has them, never required.
        sandbox_envvars = spec.get("sandbox_envvars", [])
        if sandbox_envvars:
            lines.append(
                "    sandbox_env_vars=["
                + ", ".join(f'"{v}"' for v in sandbox_envvars)
                + "],"
            )
        # What the runtime is given when the account has it, never required
        # (LinkedIn's LINKEDIN_LI_AT, the person's session).
        optional_envvars = spec.get("optional_envvars", [])
        if optional_envvars:
            lines.append(
                "    optional_env_vars=["
                + ", ".join(f'"{v}"' for v in optional_envvars)
                + "],"
            )
        # The rest of what the spec says: its tags,
        # where to read about it and get its key, and what its tools do.
        if spec.get("tags"):
            lines.append(f"    tags={list(spec['tags'])!r},")
        for key in ("documentation_url", "signup_url", "api_key_url", "setup"):
            if spec.get(key):
                lines.append(f"    {key}={str(spec[key])!r},")
        install = install_of(spec)
        if install:
            lines.append(
                "    install=InstallSpec("
                + ", ".join(f"{k}={v!r}" for k, v in install.items())
                + "),"
            )
        if spec.get("actions"):
            lines.append(f"    actions={_actions_of(spec)!r},")
        lines.extend([")", ""])

    # Generate catalog dictionary
    lines.extend(
        [
            "# " + "=" * 76,
            "# MCP Server Catalog",
            "# " + "=" * 76,
            "",
            "MCP_SERVER_CATALOG: Dict[str, MCPServer] = {",
        ]
    )

    for spec in specs:
        server_id = spec["id"]
        version = spec["version"]
        const_name = (
            f"{server_id.upper().replace('-', '_')}_MCP_SERVER{version_suffix(version)}"
        )
        lines.append(f'    "{server_id}": {const_name},')

    lines.extend(
        [
            "}",
            "",
            "",
            "def check_env_vars_available(env_vars: list[str]) -> bool:",
            '    """',
            "    Check if all required environment variables are set.",
            "",
            "    Args:",
            "        env_vars: List of environment variable names to check.",
            "",
            "    Returns:",
            "        True if all env vars are set (non-empty), False otherwise.",
            '    """',
            "    if not env_vars:",
            "        return True  # No env vars required",
            "    return all(os.environ.get(var.rsplit(':', 1)[0]) for var in env_vars)",
            "",
            "",
            "def get_catalog_server(server_id: str) -> MCPServer | None:",
            '    """',
            "    Get a catalog MCP server by ID (accepts both bare and versioned refs).",
            "",
            "    Args:",
            "        server_id: The unique identifier of the MCP server.",
            "",
            "    Returns:",
            "        The MCPServer configuration, or None if not found.",
            '    """',
            "    server = MCP_SERVER_CATALOG.get(server_id)",
            "    if server is not None:",
            "        return server",
            "    base, _, ver = server_id.rpartition(':')",
            "    if base and '.' in ver:",
            "        return MCP_SERVER_CATALOG.get(base)",
            "    return None",
            "",
            "",
            "def list_catalog_servers() -> list[MCPServer]:",
            '    """',
            "    List all catalog MCP servers with availability status.",
            "",
            "    For each server, checks if the required environment variables are set",
            "    and updates the `is_available` field accordingly.",
            "",
            "    Returns:",
            "        List of all catalog MCPServer configurations with updated availability.",
            '    """',
            "    servers = []",
            "    for server in MCP_SERVER_CATALOG.values():",
            "        # Create a copy with updated availability",
            "        server_copy = server.model_copy()",
            "        server_copy.is_available = check_env_vars_available(server.required_env_vars)",
            "        servers.append(server_copy)",
            "    return servers",
            "",
        ]
    )

    return "\n".join(lines)


def _actions_of(spec: dict[str, Any]) -> dict[str, Any]:
    """What the spec says its tools do, as plain data: the classes by tool, the day checked, the note."""
    actions = spec.get("actions") or {}
    tidy: dict[str, Any] = {
        "tools": {str(k): str(v) for k, v in (actions.get("tools") or {}).items()}
    }
    if actions.get("checked"):
        tidy["checked"] = str(actions["checked"])
    if actions.get("note"):
        tidy["note"] = " ".join(str(actions["note"]).split())
    return tidy


def generate_typescript_code(specs: list[dict[str, Any]]) -> str:
    """Generate TypeScript code from MCP server specifications."""
    lines = [
        "/*",
        " * Copyright (c) 2025-2026 Datalayer, Inc.",
        " * Distributed under the terms of the Modified BSD License.",
        " */",
        "",
        "/**",
        " * MCP Server Catalog",
        " *",
        " * Predefined MCP server configurations.",
        " *",
        " * This file is AUTO-GENERATED from YAML specifications.",
        " * DO NOT EDIT MANUALLY - run 'make specs' to regenerate.",
        " */",
        "",
        "import type { MCPServer } from '../types';",
        "",
        "// " + "=" * 76,
        "// MCP Server Definitions",
        "// " + "=" * 76,
        "",
    ]

    # Generate server constants
    for spec in specs:
        server_id = spec["id"]
        version = spec["version"]
        const_name = (
            f"{server_id.upper().replace('-', '_')}_MCP_SERVER{version_suffix(version)}"
        )

        # Format args
        args_list = spec.get("args", [])
        args_formatted = "[" + ", ".join(f"'{arg}'" for arg in args_list) + "]"

        # Format envvars
        envvars = spec.get("envvars", [])
        if envvars:
            envvars_formatted = "[" + ", ".join(f"'{v}'" for v in envvars) + "]"
        else:
            envvars_formatted = "[]"

        # Format optional fields
        icon = f"'{spec.get('icon')}'" if spec.get("icon") else "undefined"
        emoji = f"'{spec.get('emoji')}'" if spec.get("emoji") else "undefined"

        # Escape description for TypeScript
        description = spec.get("description", "").replace("'", "\\'")

        lines.extend(
            [
                f"export const {const_name}: MCPServer = {{",
                f"  id: '{server_id}',",
                f"  version: '{version}',",
                f"  name: '{spec['name']}',",
                f"  description: '{description}',",
                f"  icon: {icon},",
                f"  emoji: {emoji},",
                f"  url: '{spec.get('url', '')}',",
                *([f"  command: '{spec['command']}',"] if spec.get("command") else []),
                f"  args: {args_formatted},",
                *(
                    [
                        "  headers: {"
                        + ", ".join(
                            f"'{key}': '{value}'"
                            for key, value in (spec.get("headers") or {}).items()
                        )
                        + "},"
                    ]
                    if spec.get("headers")
                    else []
                ),
                *(
                    [f"  auth: {json.dumps(spec['auth'], ensure_ascii=False)},"]
                    if spec.get("auth")
                    else []
                ),
                f"  transport: '{spec.get('transport', 'stdio')}',",
                f"  enabled: {str(spec.get('enabled', False)).lower()},",
                "  isAvailable: false,",
                "  tools: [],",
                f"  requiredEnvVars: {envvars_formatted},",
                *(
                    [f"  ui: {json.dumps(list(spec['ui']), ensure_ascii=False)},"]
                    if spec.get("ui")
                    else []
                ),
                *(["  lendable: true,"] if spec.get("lendable") else []),
                *(
                    [f"  tags: {json.dumps(list(spec['tags']), ensure_ascii=False)},"]
                    if spec.get("tags")
                    else []
                ),
                *(
                    [f"  env: {json.dumps(spec['env'], ensure_ascii=False)},"]
                    if spec.get("env")
                    else []
                ),
                *(
                    [f"  sandboxEnvVars: {json.dumps(list(spec['sandbox_envvars']))},"]
                    if spec.get("sandbox_envvars")
                    else []
                ),
                *(
                    [
                        f"  optionalEnvVars: {json.dumps(list(spec['optional_envvars']))},"
                    ]
                    if spec.get("optional_envvars")
                    else []
                ),
                *[
                    f"  {camel}: {json.dumps(str(spec[key]), ensure_ascii=False)},"
                    for key, camel in (
                        ("documentation_url", "documentationUrl"),
                        ("signup_url", "signupUrl"),
                        ("api_key_url", "apiKeyUrl"),
                        ("setup", "setup"),
                    )
                    if spec.get(key)
                ],
                *(
                    [f"  install: {json.dumps(install_of(spec), ensure_ascii=False)},"]
                    if spec.get("install")
                    else []
                ),
                *(
                    [f"  actions: {json.dumps(_actions_of(spec), ensure_ascii=False)},"]
                    if spec.get("actions")
                    else []
                ),
                "};",
                "",
            ]
        )

    # Generate library object
    lines.extend(
        [
            "// " + "=" * 76,
            "// MCP Server Library",
            "// " + "=" * 76,
            "",
            "export const MCP_SERVER_LIBRARY: Record<string, MCPServer> = {",
        ]
    )

    for spec in specs:
        server_id = spec["id"]
        version = spec["version"]
        const_name = (
            f"{server_id.upper().replace('-', '_')}_MCP_SERVER{version_suffix(version)}"
        )
        # Quote keys with hyphens for valid JavaScript syntax
        key = f"'{server_id}'" if "-" in server_id else server_id
        lines.append(f"  {key}: {const_name},")

    lines.extend(
        [
            "};",
            "",
        ]
    )

    return "\n".join(lines)


def update_init_file(specs: list[dict[str, Any]], init_file: Path) -> None:
    """Update the __init__.py file with correct imports based on generated specs."""
    # Read the current __init__.py
    init_content = init_file.read_text()

    # Find the catalog_mcp_servers import section
    import_start = init_content.find("from .catalog_mcp_servers import (")
    if import_start == -1:
        print(f"Warning: Could not find catalog_mcp_servers import in {init_file}")
        return

    # Find the end of the import statement
    import_end = init_content.find(")", import_start)
    if import_end == -1:
        print(
            f"Warning: Could not find end of catalog_mcp_servers import in {init_file}"
        )
        return

    # Generate new import lines - all names sorted alphabetically (ruff/isort order)
    # Only the catalogue and its readers are re-exported: entries are read by
    # id, never by a version-named constant, so the
    # *_MCP_SERVER_<version> constants stay in catalog_mcp_servers alone and a
    # version bump touches no caller (test_catalogue_by_id.py holds it).
    all_names = sorted(
        [
            "MCP_SERVER_CATALOG",
            "check_env_vars_available",
            "get_catalog_server",
            "list_catalog_servers",
        ],
        key=str.casefold,
    )
    new_imports = ["from .catalog_mcp_servers import ("]
    for name in all_names:
        new_imports.append(f"    {name},")
    new_imports.append(")")

    # Replace the import section
    new_content = (
        init_content[:import_start]
        + "\n".join(new_imports)
        + init_content[import_end + 1 :]
    )

    # Update the __all__ list - find the catalog_mcp_servers.py exports section
    all_start = new_content.find("# catalog_mcp_servers.py exports")
    if all_start != -1:
        # Find the end of this section (next closing bracket or end of __all__)
        all_section_start = all_start

        # Generate new __all__ entries for MCP servers
        all_entries = [
            "    # catalog_mcp_servers.py exports",
            '    "MCP_SERVER_CATALOG",',
            '    "check_env_vars_available",',
            '    "get_catalog_server",',
            '    "list_catalog_servers",',
        ]
        all_entries.append("]")

        # Replace the section
        new_content = new_content[:all_section_start] + "\n".join(all_entries)

    # Write updated content
    init_file.write_text(new_content)
    print(f"✓ Updated {init_file}")


def main():
    """Main entry point."""
    parser = argparse.ArgumentParser(
        description="Generate Python and TypeScript code from YAML MCP server specifications"
    )
    parser.add_argument(
        "--specs-dir",
        type=Path,
        required=True,
        help="Directory containing YAML specification files",
    )
    parser.add_argument(
        "--python-output",
        type=Path,
        required=True,
        help="Output path for generated Python file",
    )
    parser.add_argument(
        "--typescript-output",
        type=Path,
        required=True,
        help="Output path for generated TypeScript file",
    )

    args = parser.parse_args()

    # Validate specs directory
    if not args.specs_dir.exists():
        print(f"Error: Specs directory does not exist: {args.specs_dir}")
        sys.exit(1)

    # Load specifications
    print(f"Loading MCP server specs from {args.specs_dir}...")
    specs = load_mcp_specs(args.specs_dir)
    check_marks(specs, args.specs_dir)
    print(f"Loaded {len(specs)} MCP server specifications")

    # Generate Python code
    print("Generating Python code...")
    python_code = generate_python_code(specs)
    args.python_output.parent.mkdir(parents=True, exist_ok=True)
    args.python_output.write_text(python_code)
    print(f"✓ Generated {args.python_output}")

    # Generate TypeScript code
    print("Generating TypeScript code...")
    typescript_code = generate_typescript_code(specs)
    args.typescript_output.parent.mkdir(parents=True, exist_ok=True)
    args.typescript_output.write_text(typescript_code)
    print(f"✓ Generated {args.typescript_output}")

    # Update __init__.py with correct imports
    init_file = args.python_output.parent / "__init__.py"
    if init_file.exists():
        print("Updating imports in __init__.py...")
        update_init_file(specs, init_file)

    print(f"\n✓ Successfully generated code from {len(specs)} MCP server specs")


if __name__ == "__main__":
    main()
