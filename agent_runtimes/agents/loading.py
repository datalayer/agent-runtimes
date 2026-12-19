# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An agent read for a runtime: validated by agentspecs, typed for the runtime.

An agent spec (`schema: agent/v1`) arrives as a document — the YAML or JSON
of its file. It is validated by the spec's own rules (`agentspecs.agents`),
so that a runtime never runs an agent its builder's checks would refuse,
resolved over the agent it `extends` (flat), and read into the runtime's own
type (`agent_runtimes.types.AgentSpec`), which the rules and the session
work on. A document written as `agent.app/v1` is refused, naming the
migration (`agent_runtimes.migrations.agentspecs`).
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence

from agent_runtimes.types import AgentSpec


class AgentNotRunnable(ValueError):
    """An agent that cannot be run, with the reasons, in sentences."""

    def __init__(self, problems: List[str]):
        self.problems = problems
        super().__init__(" ".join(problems))


def load_agent(
    document: Mapping[str, Any], plugins_off: Sequence[str] = ()
) -> AgentSpec:
    """An agent from its document, validated and flat, or `AgentNotRunnable`.

    Its setup notes say what it names that is not enabled today, a block of
    its page from a UI plugin in ``plugins_off`` — the catalogue ids its
    organization has turned off — among it.

    A context of its organization's own (``org-…``) is checked
    where its organization's contexts are read, when its agent is made
    (`frames.frames_instructions`), not here: the document does not say its
    organization.
    """
    from agentspecs import agents as spec
    from agentspecs.frames import is_organization_frame

    from agent_runtimes.agents.plugins_off import plugins_off_setup_notes

    try:
        written = spec.parse_agent(dict(document))
        validated = spec.resolve_agent(written)
    except spec.AgentError as error:
        raise AgentNotRunnable([str(error)]) from None
    own = [frame_id_of(ref) for ref in validated.context if is_organization_frame(ref)]
    problems = spec.agent_problems(validated, own)
    if problems:
        raise AgentNotRunnable(problems)
    data = runtime_data(validated)
    # A former id (renamed_from_apps.json) is the agent it is now: the run view
    # it runs as is that one's.
    data["extends"] = (
        spec.current_agent_ref(written.extends) if written.extends else written.extends
    )
    data["system_prompt_append"] = written.system_prompt_append
    if written.resets:
        data["resets"] = list(written.resets)
    # What it names, and the agent it extends when that one is not enabled.
    data["setup"] = list(
        dict.fromkeys(
            [
                *spec.agent_setup(written),
                *spec.agent_setup(validated),
                *plugins_off_setup_notes(validated.interface, plugins_off),
            ]
        )
    )
    agent = AgentSpec.model_validate(data)
    reserved = reserved_operation_problems(agent.openapi)
    if reserved:
        raise AgentNotRunnable(reserved)
    run_view = agent_id_of(agent)
    if run_view:
        # A mode's or a profile's model is one its agent offers: said here,
        # where the spec is read, never as a run refused.
        from agent_runtimes.models.offered import mode_model_problems, offered_of
        from agent_runtimes.specs.library import get_library_agent_spec

        offered = offered_of(get_library_agent_spec(run_view), {"model": agent.model})
        problems = mode_model_problems(agent, offered)
        if problems:
            raise AgentNotRunnable(problems)
    return agent


def reserved_operation_problems(openapi: Any) -> List[str]:
    """Why an agent's ``openapi`` cannot be served, in sentences: an operation
    named as the tool every agent's MCP server offers itself
    (`sessions.events.REPORT_OUTCOME`). Said where the spec is read, not when
    its MCP server is built.
    """
    from agent_runtimes.sessions.events import REPORT_OUTCOME

    paths = (openapi or {}).get("paths") if isinstance(openapi, Mapping) else None
    for path, item in (paths or {}).items():
        for method, operation in item.items() if isinstance(item, Mapping) else ():
            if (
                isinstance(operation, Mapping)
                and operation.get("operationId") == REPORT_OUTCOME
            ):
                return [
                    f"The operation `{REPORT_OUTCOME}` ({str(method).upper()} {path}) "
                    "takes the name of the tool every agent's MCP server offers "
                    "itself, by which a caller reports how its task went: rename "
                    "the operation."
                ]
    return []


def runtime_data(agent: Any) -> Dict[str, Any]:
    """An agentspecs `AgentSpec`, flat, as the runtime's `AgentSpec` reads it."""
    keys = {field.alias or name for name, field in AgentSpec.model_fields.items()} - {
        "resets"
    }
    from agentspecs.agents import dump_agent

    # What it says, nothing at its default: the runtime's type fills its own.
    data = {key: value for key, value in dump_agent(agent).items() if key in keys}
    # A server reached at its defaults is written as its ref.
    data["mcp_servers"] = [
        {"server": entry} if isinstance(entry, str) else entry
        for entry in data.get("mcp_servers") or []
    ]
    for rule in data.get("rules") or []:
        if isinstance(rule.get("applies_to"), str):
            rule["applies_to"] = [rule["applies_to"]]
    interface = data.setdefault("interface", {})
    interface["layout"] = agent.layout.value
    record = data.setdefault("record", {})
    record["retention_days"] = agent.record.retention_days
    return data


def connections_of(document: Optional[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """The MCP servers an agent's document reaches, each `{server, access, as, only}`.

    Resolved over the agent it extends, as it runs; a document that does not
    read gives none — loading it refuses it, in its sentences.
    """
    if not document:
        return []
    from agentspecs import agents as spec

    try:
        agent = spec.resolve_agent(spec.parse_agent(dict(document)))
    except (spec.AgentError, ValueError):
        return []
    return [
        connection.model_dump(mode="json", by_alias=True)
        for connection in agent.mcp_servers
    ]


def optional_servers_of(document: Optional[Mapping[str, Any]]) -> List[str]:
    """The MCP servers an agent's document starts without when they are not set up
    (``optional.mcp_servers``), by id, resolved over the agent it extends.
    """
    if not document:
        return []
    from agentspecs import agents as spec

    try:
        agent = spec.resolve_agent(spec.parse_agent(dict(document)))
    except (spec.AgentError, ValueError):
        return []
    return [
        frame_id_of(ref)
        for ref in (agent.optional.mcp_servers if agent.optional else [])
    ]


def frame_id_of(ref: str) -> str:
    """A context's id, without its version."""
    base, _, version = ref.rpartition(":")
    return base if base and "." in version else ref


def agent_id_of(agent: AgentSpec) -> str:
    """The catalogue agent whose run view it runs on, without its version.

    Itself when the catalogue has it; else the agent it extends; empty when
    it extends none the catalogue has.
    """
    from agent_runtimes.specs.agents import get_agent_spec

    if get_agent_spec(agent.id) is not None:
        return agent.id
    if agent.extends and get_agent_spec(agent.extends) is not None:
        return frame_id_of(agent.extends)
    return ""


def connected_server_ids(agent: AgentSpec) -> List[str]:
    """The MCP servers an agent reaches, without their versions: all it reaches."""
    ids: List[str] = []
    for connection in agent.mcp_servers:
        base, _, version = connection.server.rpartition(":")
        server = base if base and "." in version else connection.server
        if server not in ids:
            ids.append(server)
    return ids
