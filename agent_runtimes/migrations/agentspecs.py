# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A stored application spec (``agent.app/v1``) rewritten as an agent spec (``agent/v1``).

The application is gone: an application is an agent, and what it said over
its agent it says over the agent it ``extends``. A reader of ``agent/v1``
refuses the old document, naming this migration; what holds stored specs
(Spacer items, Library items, a deployment's spec) rewrites each once with
`migrate_spec`, a pure function, or with the command::

    python -m agent_runtimes.migrations.agentspecs app.yaml other.json      # to stdout
    python -m agent_runtimes.migrations.agentspecs --in-place specs/*.yaml  # rewritten

The field mapping is agentspecs' (`agentspecs.agents`, its module's table):

==============================  ==============================================
``agent.app/v1``                ``agent/v1``
==============================  ==============================================
``agent: <id>:<version>``       ``extends`` (a Cog: the agent it extended, its
                                Frames first in ``context``)
``instructions``                ``system_prompt_append`` (``system_prompt``
                                when it extends nothing)
``connections``                 ``mcp_servers``, ``!replace`` first always
                                (alone when it named none): it reaches what
                                it names, never what it extends
``connections[].optional``      ``optional.mcp_servers``
``tools``                       ``code_tools``
``tests``                       ``evals``
``interface.starters``          ``suggestions`` (``label`` → ``summary``,
                                ``message`` → ``text``), in its profiles too
``interface.welcome``           ``welcome_message``
``interface.voice``             ``voice``
``interface.translations``      ``welcome`` → ``welcome_message``,
                                ``starters`` → ``suggestions``
``team``                        refused: a team is a team spec
==============================  ==============================================

The ids are agentspecs' (``renamed_from_apps.json``): a former application
of the catalogue takes its agent id, and one folded into the agent of its id
becomes that agent as the catalogue writes it now.
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

import yaml

#: The spec a stored document is rewritten from.
APP_SCHEMA = "agent.app/v1"

#: The spec it is rewritten as.
AGENT_SCHEMA = "agent/v1"


class MigrationError(ValueError):
    """A stored document that cannot be rewritten, in a sentence."""


def renamed_ids() -> Dict[str, Dict[str, Dict[str, Any]]]:
    """The ids agentspecs renamed: `apps` (each former application id, its agent id and
    version) and `cogs` (each former Cog id, the agent it extended, its Frames).
    """
    from agentspecs.agents import renamed_ids as of_agentspecs

    return of_agentspecs()


def _renamed_agents() -> Dict[str, Dict[str, Any]]:
    """Each former agent id the catalogue no longer has, and the agent it is now."""
    from agentspecs.agents import renamed_agents

    return renamed_agents()


def current_ref(ref: str) -> str:
    """An agent reference as the catalogue knows it now (agentspecs'
    `current_agent_ref`): a former id is the agent it is now, at the version
    ``renamed_from_apps.json`` names; one that is neither is refused.
    """
    from agentspecs.agents import AgentError, current_agent_ref

    try:
        return current_agent_ref(ref)
    except AgentError as error:
        raise MigrationError(str(error)) from None


def _base(ref: str) -> str:
    """A reference's id, without its version."""
    head, _, version = str(ref).rpartition(":")
    return head if head and "." in version else str(ref)


def _version(ref: str) -> str:
    """A reference's version, or empty."""
    head, _, version = str(ref).rpartition(":")
    return version if head and "." in version else ""


def _suggestion(starter: Mapping[str, Any]) -> Dict[str, Any]:
    """A starter (`label`, `message`) as a suggestion (`summary`, `text`)."""
    if "text" in starter:
        return dict(starter)
    said: Dict[str, Any] = {
        "text": starter.get("message") or starter.get("label") or ""
    }
    label = starter.get("label") or ""
    if label and label != said["text"]:
        said["summary"] = label
    for key in ("category", "emoji", "icon"):
        if starter.get(key):
            said[key] = starter[key]
    return said


def _translation(words: Mapping[str, Any]) -> Dict[str, Any]:
    """A translation of an application's words as an agent's."""
    out = dict(words)
    if "welcome" in out:
        out["welcome_message"] = out.pop("welcome")
    if "starters" in out:
        out["suggestions"] = {
            key: {
                **({"summary": value["label"]} if value.get("label") else {}),
                **({"text": value["message"]} if value.get("message") else {}),
            }
            for key, value in (out.pop("starters") or {}).items()
        }
    return out


def _folded(agent_id: str) -> Dict[str, Any]:
    """The agent an application was folded into, as the catalogue writes it now."""
    from agentspecs.agents import dump_agent, get_agent

    agent = get_agent(agent_id)
    if agent is None:
        raise MigrationError(
            f"agentspecs has no agent {agent_id!r} to fold the application into"
        )
    return dump_agent(agent)


def migrate_spec(doc: Mapping[str, Any]) -> Dict[str, Any]:
    """A stored spec as an agent spec (``agent/v1``): pure, the input untouched.

    An ``agent/v1`` document is given back as it is (a copy), but for the
    agent ids it names: an id renamed since (``renamed_from_apps.json``), its
    own or the one it ``extends``, is the agent's id now (`current_ref`). The
    migration runs once, and again changes nothing.

    Parameters
    ----------
    doc : mapping
        The stored document, as its YAML or JSON reads.

    Returns
    -------
    dict
        The document written as ``agent/v1``.

    Raises
    ------
    MigrationError
        For a document of neither spec, one run by a team, or one that extends
        an agent the catalogue does not have under its id now or a former one.
    """
    if not isinstance(doc, Mapping):
        raise MigrationError(f"a spec is a mapping, not {type(doc).__name__}")
    schema = doc.get("schema")
    if schema == AGENT_SCHEMA:
        current = copy.deepcopy(dict(doc))
        identity = str(current.get("id") or "")
        if identity and _base(identity) in _renamed_agents():
            current["id"] = _base(current_ref(identity))
        if current.get("extends"):
            current["extends"] = current_ref(str(current["extends"]))
        return current
    if schema != APP_SCHEMA:
        raise MigrationError(
            f"{doc.get('id') or 'the document'} says schema {schema!r}: only {APP_SCHEMA} is rewritten "
            f"(as {AGENT_SCHEMA})"
        )
    old = copy.deepcopy(dict(doc))
    identity = str(old.get("id") or "")
    if old.get("team"):
        raise MigrationError(
            f"{identity or 'the application'} is run by the team {old['team']!r}: a team is a team spec "
            "(agentspecs teams), and an agent spec cannot say it"
        )
    ids = renamed_ids()
    agent_ref = str(old.pop("agent", "") or "")
    old.pop("team", None)
    renamed = ids["apps"].get(identity)
    if (
        renamed is not None
        and renamed.get("folded")
        and _base(agent_ref) == renamed["id"]
    ):
        # Folded into the agent of its id: that agent, as the catalogue says it now.
        return _folded(renamed["id"])
    new: Dict[str, Any] = {"schema": AGENT_SCHEMA}
    for key, value in old.items():
        if key == "schema":
            continue
        new[key] = value
    if renamed is not None:
        new["id"] = renamed["id"]
    # What it builds on: an agent, or the agent a Cog extended with its Frames.
    context: List[str] = list(new.get("context") or [])
    extends = ""
    if agent_ref:
        cog = ids["cogs"].get(_base(agent_ref))
        if cog is not None:
            extends = f"{cog['id']}:{cog['version']}"
            context = [
                *cog.get("frames", []),
                *[ref for ref in context if ref not in cog.get("frames", [])],
            ]
        else:
            extends = current_ref(agent_ref)
    if extends:
        new["extends"] = extends
    if context:
        new["context"] = context
    # What it told its agent on top of the agent's own.
    if "instructions" in new:
        instructions = new.pop("instructions")
        new["system_prompt_append" if extends else "system_prompt"] = instructions
    # What it reaches: what it names, and nothing an agent it extends would
    # bring — `!replace` always, alone when it named no connections, so no
    # migrated spec inherits the MCP servers of the agent it extends.
    connections = new.pop("connections", None) or []
    servers: List[Any] = ["!replace"]
    optional: List[str] = []
    for connection in connections:
        entry = dict(connection)
        if entry.pop("optional", False):
            optional.append(_base(str(entry.get("server", ""))))
        servers.append(entry)
    new["mcp_servers"] = servers
    if optional:
        said = dict(new.get("optional") or {})
        said["mcp_servers"] = [*said.get("mcp_servers", []), *optional]
        new["optional"] = said
    if "tools" in new:
        new["code_tools"] = new.pop("tools")
    if "tests" in new:
        new["evals"] = new.pop("tests")
    interface = new.get("interface")
    if isinstance(interface, dict):
        interface = dict(interface)
        if "starters" in interface:
            new["suggestions"] = [
                _suggestion(item) for item in interface.pop("starters") or []
            ]
        if "welcome" in interface:
            new["welcome_message"] = interface.pop("welcome")
        if "voice" in interface:
            new["voice"] = interface.pop("voice")
        profiles = []
        for profile in interface.get("profiles") or []:
            profile = dict(profile)
            if "starters" in profile:
                profile["suggestions"] = [
                    _suggestion(item) for item in profile.pop("starters") or []
                ]
            profiles.append(profile)
        if profiles:
            interface["profiles"] = profiles
        if interface.get("translations"):
            interface["translations"] = {
                language: _translation(words)
                for language, words in interface["translations"].items()
            }
        if interface:
            new["interface"] = interface
        else:
            new.pop("interface")
    return new


def migrate_text(text: str, *, as_json: bool = False) -> str:
    """A stored spec's text (YAML or JSON) rewritten, in the same format."""
    loaded = json.loads(text) if as_json else yaml.safe_load(text)
    migrated = migrate_spec(loaded)
    if as_json:
        return json.dumps(migrated, indent=2, ensure_ascii=False) + "\n"
    return yaml.safe_dump(
        migrated, sort_keys=False, allow_unicode=True, default_flow_style=False
    )


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Rewrite stored specs given as files: to stdout, or in place."""
    parser = argparse.ArgumentParser(
        prog="python -m agent_runtimes.migrations.agentspecs",
        description=f"Rewrite stored {APP_SCHEMA} specs as {AGENT_SCHEMA}.",
    )
    parser.add_argument("files", nargs="+", type=Path, help="YAML or JSON spec files")
    parser.add_argument(
        "--in-place", action="store_true", help="rewrite each file in place"
    )
    args = parser.parse_args(argv)
    failed = False
    for path in args.files:
        try:
            out = migrate_text(path.read_text(), as_json=path.suffix == ".json")
        except (MigrationError, ValueError, OSError) as error:
            print(f"{path}: {error}", file=sys.stderr)
            failed = True
            continue
        if args.in_place:
            path.write_text(out)
        else:
            sys.stdout.write(out if len(args.files) == 1 else f"# {path}\n{out}")
    return 1 if failed else 0


__all__ = [
    "AGENT_SCHEMA",
    "APP_SCHEMA",
    "MigrationError",
    "current_ref",
    "main",
    "migrate_spec",
    "migrate_text",
    "renamed_ids",
]


if __name__ == "__main__":
    raise SystemExit(main())
