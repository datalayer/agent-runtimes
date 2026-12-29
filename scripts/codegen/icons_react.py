# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The icons `@datalayer/icons-react` exports, read from the installed package.

A spec that names an icon by its export name (a scene's persona and props,
an agent's ``@datalayer/icons-react:<Name>Icon`` avatar) names one the page
can import: `make specs` fails on a name the package does not export.

The export list is the installed package's ``index.d.ts``, found in the
``node_modules`` of this checkout or of the workspace above it. No package
installed is a failure too: the names cannot be checked.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

#: PENDING: icons the specs name before `@datalayer/icons-react` ships them,
#: each with what it stands for. Accepted as if exported until then; remove each
#: entry once the package exports it, and remove this list when it is empty.
PENDING_ICONS: dict[str, str] = {}

_EXPORT = re.compile(
    r"export \{ default as ([A-Za-z0-9]+) \} from '\./([a-z0-9]+/[A-Za-z0-9]+)'"
)

#: This checkout's root: `scripts/codegen/..`.
_ROOT = Path(__file__).resolve().parents[2]


def _index() -> Path:
    for directory in (_ROOT, *_ROOT.parents):
        index = directory / "node_modules" / "@datalayer" / "icons-react" / "index.d.ts"
        if index.is_file():
            return index
    raise SystemExit(
        "Error: @datalayer/icons-react is not installed (node_modules/@datalayer/icons-react/index.d.ts): "
        "the icon names of the specs cannot be checked. Run `npm install` first."
    )


@lru_cache(maxsize=1)
def icons_react_paths() -> dict[str, str]:
    """Every icon the installed `@datalayer/icons-react` exports, to its module in the package: `aws/AwsAmazonEc2Icon`."""
    paths = dict(_EXPORT.findall(_index().read_text()))
    if not paths:
        raise SystemExit(f"Error: {_index()} exports no icon.")
    return paths


def icons_react_exports() -> frozenset[str]:
    """Every icon name the installed `@datalayer/icons-react` exports."""
    return frozenset(icons_react_paths())


def icon_path(name: str) -> str:
    """The module of an exported icon in the package, `data2/BankIcon`."""
    return icons_react_paths()[name]


def icon_problem(name: str, where: str) -> str | None:
    """A sentence when an icon name is neither exported nor pending; None otherwise."""
    if name in icons_react_exports() or name in PENDING_ICONS:
        return None
    return f"{where} names the icon {name!r}, which @datalayer/icons-react does not export."


def stale_pending() -> list[str]:
    """The pending icons the package now exports: to be removed from :data:`PENDING_ICONS`."""
    return sorted(name for name in PENDING_ICONS if name in icons_react_exports())
