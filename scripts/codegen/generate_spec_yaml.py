#!/usr/bin/env python
# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Each spec of the catalogue as its raw YAML, for a page to download.

Writes one TypeScript module per kind (the catalogue's folder: agents,
protocols, mcp-servers...), mapping each spec's id to the text of its file,
and an index whose `loadSpecYaml(kind, id)` imports only that kind's module,
when it is asked: the catalogue's pages never carry the YAML until a reader
downloads one.

The id is the spec's own `id`, else its file's name without `.yaml`.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

HEADER = """/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/*
 * This file is AUTO-GENERATED from YAML specifications.
 * DO NOT EDIT MANUALLY - run 'make specs' to regenerate.
 */
"""


def module_name(kind: str) -> str:
    """The module of a kind: `mcp-servers` → `mcpServers`."""
    head, *rest = kind.split("-")
    return head + "".join(part[:1].upper() + part[1:] for part in rest)


def spec_id(path: Path, text: str) -> str:
    try:
        document = yaml.safe_load(text)
    except yaml.YAMLError as error:
        raise SystemExit(f"{path}: not YAML: {error}") from error
    own = document.get("id") if isinstance(document, dict) else None
    return str(own) if own else path.stem


def kinds_of(specs_dir: Path) -> dict[str, dict[str, str]]:
    kinds: dict[str, dict[str, str]] = {}
    for folder in sorted(
        p
        for p in specs_dir.iterdir()
        if p.is_dir() and not p.name.startswith(("_", "."))
    ):
        specs: dict[str, str] = {}
        for path in sorted(folder.rglob("*.yaml")):
            text = path.read_text(encoding="utf-8")
            uid = spec_id(path, text)
            if uid in specs:
                raise SystemExit(
                    f"{folder.name}: two specs with the id {uid!r} ({path})"
                )
            specs[uid] = text
        if specs:
            kinds[folder.name] = specs
    return kinds


def write(output_dir: Path, kinds: dict[str, dict[str, str]]) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    for old in output_dir.glob("*.ts"):
        old.unlink()
    for kind, specs in kinds.items():
        lines = [
            HEADER,
            f"/** The {kind} of the catalogue, each id to the YAML of its file. */",
        ]
        lines.append("const SPECS: Record<string, string> = {")
        lines.extend(
            f"  {json.dumps(uid)}: {json.dumps(text, ensure_ascii=False)},"
            for uid, text in specs.items()
        )
        lines.append("};\n\nexport default SPECS;\n")
        (output_dir / f"{module_name(kind)}.ts").write_text(
            "\n".join(lines), encoding="utf-8"
        )
    cases = "\n".join(
        f"    case {json.dumps(kind)}:\n      return (await import('./{module_name(kind)}')).default;"
        for kind in kinds
    )
    index = f"""{HEADER}
/** The kinds whose specs can be downloaded as YAML: the catalogue's folders. */
export const SPEC_YAML_KINDS: readonly string[] = {json.dumps(list(kinds))};

async function specsOf(kind: string): Promise<Record<string, string> | undefined> {{
  switch (kind) {{
{cases}
    default:
      return undefined;
  }}
}}

/**
 * The raw YAML of one spec of the catalogue, by its kind (the catalogue's
 * folder, e.g. `agents`, `protocols`, `mcp-servers`) and its id; undefined
 * when the catalogue has no such spec. Only that kind's module is loaded.
 */
export async function loadSpecYaml(kind: string, id: string): Promise<string | undefined> {{
  return (await specsOf(kind))?.[id];
}}
"""
    (output_dir / "index.ts").write_text(index, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--specs-dir",
        type=Path,
        required=True,
        help="the catalogue's root (agentspecs/agentspecs)",
    )
    parser.add_argument("--typescript-output-dir", type=Path, required=True)
    args = parser.parse_args()
    kinds = kinds_of(args.specs_dir)
    if not kinds:
        raise SystemExit(f"{args.specs_dir}: no spec found")
    write(args.typescript_output_dir, kinds)
    total = sum(len(specs) for specs in kinds.values())
    print(
        f"Wrote the YAML of {total} specs in {len(kinds)} kinds to {args.typescript_output_dir}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
