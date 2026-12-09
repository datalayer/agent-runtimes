#!/usr/bin/env python3
# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""
Generate Python and TypeScript code from the YAML flow specifications.

One YAML per Agent Flow under ``agentspecs/flows``: a DAG of agents, each node
an agentspec (a reference, or an agentspec of its own that ``extends`` one and
overrides or adds fields), each edge giving the output of one agent to another.
Every spec is validated by ``agentspecs.flows.FlowSpec`` — the model the
scheduler keeps a person's flows as — before anything is written, and the
JSON Schema beside the specs is carried whole, so a page checks a flow against
the same schema.

Usage:
    python generate_flows.py \\
      --specs-dir agentspecs/agentspecs/flows \\
      --python-output agent_runtimes/specs/flows.py \\
      --typescript-output src/specs/flows.ts
"""

import argparse
import json
import pprint
from pathlib import Path
from typing import Any

import yaml
from agentspecs.flows import FlowSpec


def load_flow_specs(specs_dir: Path) -> list[dict[str, Any]]:
    """Every flow spec of a directory, validated, each named for its id."""
    specs = []
    for yaml_file in sorted(specs_dir.glob("*.yaml")):
        data = yaml.safe_load(yaml_file.read_text()) or {}
        try:
            spec = FlowSpec.model_validate(data)
        except ValueError as error:
            raise SystemExit(f"{yaml_file.name}: {error}") from None
        if spec.id != yaml_file.stem:
            raise SystemExit(
                f"{yaml_file.name}: the file is named for {yaml_file.stem!r}, the spec says {spec.id!r}"
            )
        specs.append(spec.model_dump(mode="json", exclude_none=True))
    return specs


def load_schema(specs_dir: Path) -> dict[str, Any]:
    schema_path = specs_dir / "flow.schema.json"
    if not schema_path.exists():
        raise SystemExit(
            f"{schema_path} is missing: run `python -m agentspecs.flows` in agentspecs"
        )
    return json.loads(schema_path.read_text())


def _const(spec: dict[str, Any]) -> str:
    return spec["id"].replace("-", "_").upper() + "_FLOW"


def _json(value: Any, indent: int = 2) -> str:
    return json.dumps(value, ensure_ascii=False, indent=indent, sort_keys=False)


def _py(value: Any) -> str:
    """
    Write a value as a Python literal.

    The value itself is serialized, never its JSON text rewritten: a prompt
    that says ``flag: true`` keeps its words, and a boolean or a null inside
    a list is written ``True``, ``False`` or ``None``.

    Parameters
    ----------
    value : Any
        A spec's value: a mapping, a list, a string, a number, a boolean or None.

    Returns
    -------
    str
        Its Python literal, laid out over several lines.
    """
    return pprint.pformat(value, indent=4, width=100, sort_dicts=False)


def generate_python_code(specs: list[dict[str, Any]]) -> str:
    lines = [
        "# Copyright (c) 2025-2026 Datalayer, Inc.",
        "# Distributed under the terms of the Modified BSD License.",
        '"""',
        "Flow Catalog.",
        "",
        "The Agent Flows of the catalogue: DAGs of agents, each given the outputs",
        "of the agents before it. The model is agentspecs' (`agentspecs.flows`).",
        "",
        "This file is AUTO-GENERATED from YAML specifications.",
        "DO NOT EDIT MANUALLY - run 'make specs' to regenerate.",
        '"""',
        "",
        "from typing import Dict, List, Optional",
        "",
        "from agentspecs.flows import FlowSpec",
    ]
    for spec in specs:
        lines += [
            "",
            f"{_const(spec)} = FlowSpec.model_validate(",
            f"    {_py(spec)}",
            ")",
        ]
    lines += [
        "",
        "",
        "FLOW_SPECS: Dict[str, FlowSpec] = {",
        *[f"    {json.dumps(spec['id'])}: {_const(spec)}," for spec in specs],
        "}",
        "",
        "",
        "def get_flow_spec(flow_id: str) -> Optional[FlowSpec]:",
        '    """A flow of the catalogue by id (`<id>` or `<id>:<version>`), or None."""',
        '    base, _, version = flow_id.partition(":")',
        "    spec = FLOW_SPECS.get(base)",
        "    if spec is None or (version and spec.version != version):",
        "        return None",
        "    return spec",
        "",
        "",
        "def list_flow_specs() -> List[FlowSpec]:",
        '    """Every flow of the catalogue."""',
        "    return list(FLOW_SPECS.values())",
        "",
    ]
    return "\n".join(lines)


def generate_typescript_code(
    specs: list[dict[str, Any]], schema: dict[str, Any]
) -> str:
    lines = [
        "/*",
        " * Copyright (c) 2025-2026 Datalayer, Inc.",
        " * Distributed under the terms of the Modified BSD License.",
        " */",
        "",
        "/**",
        " * Flow Catalog.",
        " *",
        " * The Agent Flows of the catalogue — DAGs of agents, each given the outputs",
        " * of the agents before it — and the JSON Schema a flow follows (agentspecs'",
        " * `flow.schema.json`), so a page checks a flow against the scheduler's model.",
        " *",
        " * This file is AUTO-GENERATED from YAML specifications.",
        " * DO NOT EDIT MANUALLY - run 'make specs' to regenerate.",
        " */",
        "",
        "import type { Flow, FlowEdge, FlowNode, FlowSpec } from '../types/agentspecs';",
        "",
        "/** The flow's start and end: ids an edge names besides the agents, never an agent's (`agentspecs.flows.START`, `END`). */",
        "export const FLOW_START = 'start';",
        "export const FLOW_END = 'end';",
        "",
        "/** The JSON Schema of a flow spec, as agentspecs writes it. */",
        f"export const FLOW_SPEC_SCHEMA: Record<string, unknown> = {_json(schema)};",
    ]
    for spec in specs:
        lines += [
            "",
            f"export const {_const(spec)}: FlowSpec = {_json(spec)} as FlowSpec;",
        ]
    lines += [
        "",
        "export const FLOW_SPECS: Record<string, FlowSpec> = {",
        *[f"  {json.dumps(spec['id'])}: {_const(spec)}," for spec in specs],
        "};",
        "",
        "/** A flow of the catalogue by id (`<id>` or `<id>:<version>`). */",
        "export function getFlowSpec(flowId: string): FlowSpec | undefined {",
        "  const [base, version] = flowId.split(':');",
        "  const spec = FLOW_SPECS[base];",
        "  return spec && (!version || spec.version === version) ? spec : undefined;",
        "}",
        "",
        "/** Every flow of the catalogue. */",
        "export function listFlowSpecs(): FlowSpec[] {",
        "  return Object.values(FLOW_SPECS);",
        "}",
        "",
        "/** The agentspec a node runs, or the one its own agentspec extends. */",
        "export function flowNodeBase(node: FlowNode): string {",
        "  return typeof node.agentspec === 'string' ? node.agentspec : String(node.agentspec.extends);",
        "}",
        "",
        "/** Whether a node says an agentspec of its own over its base. */",
        "export function flowNodeExtended(node: FlowNode): boolean {",
        "  return typeof node.agentspec !== 'string';",
        "}",
        "",
        "/** The edges between agents: those of the start and the end order nothing. */",
        "export function flowAgentEdges(edges: FlowEdge[]): FlowEdge[] {",
        "  return edges.filter(edge => edge.source !== FLOW_START && edge.target !== FLOW_END);",
        "}",
        "",
        "/**",
        " * The layers a run goes through: the agents of a layer have all their",
        " * inputs from the layers before, so they run together. `null` when the",
        " * edges close a loop (`agentspecs.flows.flow_layers`). The start's and",
        " * the end's edges order nothing.",
        " */",
        "export function flowLayers(flow: Pick<Flow, 'nodes' | 'edges'>): string[][] | null {",
        "  const edges = flowAgentEdges(flow.edges);",
        "  const incoming = new Map(flow.nodes.map(node => [node.id, 0]));",
        "  for (const edge of edges) {",
        "    incoming.set(edge.target, (incoming.get(edge.target) ?? 0) + 1);",
        "  }",
        "  const layers: string[][] = [];",
        "  let ready = flow.nodes.filter(node => incoming.get(node.id) === 0).map(node => node.id);",
        "  let placed = 0;",
        "  while (ready.length) {",
        "    layers.push(ready);",
        "    placed += ready.length;",
        "    const next: string[] = [];",
        "    for (const id of ready) {",
        "      for (const edge of edges) {",
        "        if (edge.source === id) {",
        "          const left = (incoming.get(edge.target) ?? 0) - 1;",
        "          incoming.set(edge.target, left);",
        "          if (left === 0) {",
        "            next.push(edge.target);",
        "          }",
        "        }",
        "      }",
        "    }",
        "    ready = next;",
        "  }",
        "  return placed === flow.nodes.length ? layers : null;",
        "}",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--specs-dir", type=Path, required=True)
    parser.add_argument("--python-output", type=Path, required=True)
    parser.add_argument("--typescript-output", type=Path, required=True)
    args = parser.parse_args()
    specs = load_flow_specs(args.specs_dir)
    schema = load_schema(args.specs_dir)
    args.python_output.write_text(generate_python_code(specs))
    args.typescript_output.write_text(generate_typescript_code(specs, schema))
    print(
        f"Generated {len(specs)} flows: {args.python_output}, {args.typescript_output}"
    )


if __name__ == "__main__":
    main()
