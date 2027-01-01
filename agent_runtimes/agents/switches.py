# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A conversation's switches: its MCP tools, their approvals, its skills
and their approvals, for that conversation alone: the switches of an
agent's page work on its runtime, for visitors and people signed in alike.

An agent's agent is shared: a deployment's by every visitor, a
Preview's by its builder's conversations. So a conversation's switches are
never written to the agent's state (``streams.pubsub``), which the monitoring
stream's controls switch for everybody: they are kept on the session
(``LiveSession.switches``) and are in force during its turns only
(`conversation_switches`), where the agent's MCP and skills guardrails read
them through ``streams.pubsub``'s accessors.

What a switch is, and what it may say, are the Shield's
(:mod:`agent_shield.rules.switches`). Only what the runtime offers is
switched (`offered_of`): an MCP server that
runs here and the tools it lists, a skill that is active. Anything else is
refused in a sentence (`SwitchRefused`), and nothing is half-switched.
Codemode is the agent's, made with its agent: no conversation
switches it.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Dict, Iterator, List, Mapping, Optional, Set, Tuple
from uuid import uuid4
from weakref import WeakValueDictionary

from agent_shield.rules.switches import ConversationSwitches as SwitchesOfAConversation
from agent_shield.rules.switches import Offered, SwitchRefused, enabled_tools


@dataclass
class ConversationSwitches(SwitchesOfAConversation):
    """What one conversation switched, and what tells it from any other."""

    key: str = field(default_factory=lambda: uuid4().hex, repr=False, compare=False)
    """What tells this conversation from any other while its session is held: never sent."""


def _bare(ref: Any) -> str:
    return str(ref or "").split(":", 1)[0].strip()


def _equipment_of(agent_id: str) -> Optional[Dict[str, Any]]:
    from agent_runtimes.agents.equipment import equipment_of_agent

    return equipment_of_agent(agent_id)


def _running_tools() -> Dict[str, Set[str]]:
    from agent_runtimes.streams.pubsub import _build_all_mcp_tools_by_server

    return _build_all_mcp_tools_by_server()


def offered_of(agent_id: str) -> Offered:
    """What a conversation with an agent of this runtime may switch, now.

    Raises
    ------
    SwitchRefused
        404 for no such agent.
    """
    said = _equipment_of(agent_id)
    if said is None:
        raise SwitchRefused(404, f"No agent {agent_id} runs on this runtime.")
    running = {_bare(k): set(v) for k, v in _running_tools().items()}
    servers = {
        _bare(row.get("id")): frozenset(running.get(_bare(row.get("id")), set()))
        for row in said.get("mcp_servers") or []
        if row.get("state") == "started"
    }
    skills = frozenset(
        _bare(row.get("id"))
        for row in said.get("skills") or []
        if row.get("state") == "active"
    )
    return Offered(servers=servers, skills=skills)


#: The switches of the conversation whose turn is under way, with its agent.
_IN_FORCE: ContextVar[Optional[Tuple[str, ConversationSwitches]]] = ContextVar(
    "conversation_switches", default=None
)


#: The switches of the conversations that ran a turn, by agent, while their
#: session holds them: where an approval switched off in the agent's menu
#: finds the approvals standing in its conversations (`revoke_standing`).
_CONVERSATIONS: Dict[str, "WeakValueDictionary[int, ConversationSwitches]"] = {}


def enter_conversation_switches(agent_id: str, switches: ConversationSwitches) -> Any:
    """Make a conversation's switches the turn's; answer the token to reset it."""
    _CONVERSATIONS.setdefault(agent_id, WeakValueDictionary())[id(switches)] = switches
    return _IN_FORCE.set((agent_id, switches))


def revoke_standing(
    agent_id: Optional[str], *, server: str = "", tool: str = "", skill: str = ""
) -> int:
    """
    End the approvals of a tool, or of a skill, in an agent's conversations.

    A person who switches Approved off in the agent's menu takes back every
    approval of it: the one the agent holds for all its conversations, which
    the menu's own handler takes back, and the ones that stand in a
    conversation, taken back here.

    Parameters
    ----------
    agent_id : str or None
        The agent whose menu was switched.
    server : str
        The MCP server of the tool, with ``tool``.
    tool : str
        The tool no longer approved.
    skill : str
        The skill no longer approved, instead of a tool.

    Returns
    -------
    int
        How many conversations held an approval of it.
    """
    ended = 0
    for switched in list(_CONVERSATIONS.get(agent_id or "", {}).values()):
        if skill:
            if switched.skills_approved.get(skill):
                del switched.skills_approved[skill]
                ended += 1
        elif tool in switched.mcp_approved.get(server, set()):
            switched.mcp_approved[server].discard(tool)
            ended += 1
    return ended


@contextmanager
def conversation_switches(
    agent_id: str, switches: ConversationSwitches
) -> Iterator[ConversationSwitches]:
    """A conversation's switches in force, for what runs inside."""
    token = enter_conversation_switches(agent_id, switches)
    try:
        yield switches
    finally:
        _IN_FORCE.reset(token)


def in_force(agent_id: Optional[str]) -> Optional[ConversationSwitches]:
    """The switches of the turn under way, when it is a conversation with this agent."""
    current = _IN_FORCE.get()
    if current is None or not agent_id or current[0] != agent_id:
        return None
    return current[1]


def conversation_in_force(agent_id: Optional[str]) -> str:
    """
    Say which conversation with an agent the turn under way is of.

    Parameters
    ----------
    agent_id : str or None
        The agent whose turn it is.

    Returns
    -------
    str
        The conversation's key, ``""`` when no conversation with this agent
        is under way: what an approval is kept with, so that it is reused
        in the conversation that asked it and no other.
    """
    switched = in_force(agent_id)
    return switched.key if switched is not None else ""


def enabled_tools_in_force(
    agent_id: Optional[str], by_server: Dict[str, List[str]]
) -> Dict[str, List[str]]:
    """An agent's tools on by server, as the conversation under way switched them."""
    return enabled_tools(in_force(agent_id), by_server)


def approved_tools_in_force(
    agent_id: Optional[str],
    approved_by_server: Dict[str, List[str]],
    enabled_by_server: Dict[str, List[str]],
    by_default: Optional[Mapping[str, Set[str]]] = None,
) -> Dict[str, List[str]]:
    """An agent's tools approved by server, as the conversation under way switched them.

    ``approved_by_server`` is what the agent approves for every conversation:
    the conversation adds the tools it approved to it, never replaces it.
    ``by_default`` are the tools approved unless somebody says they ask: those
    the catalogue classes read only (`guardrails.read_only_tools`). What the
    conversation said must ask asks, whatever the tool's class or the agent's
    approval.
    """
    switched = in_force(agent_id)
    if switched is None:
        return approved_by_server
    defaults = by_default or {}
    result = dict(approved_by_server)
    for server in set(switched.mcp_approved) | set(switched.mcp_asked):
        # What the agent approves for every conversation stays approved:
        # the conversation adds its own, and takes out what it said asks.
        approved = (
            set(approved_by_server.get(server, []))
            | switched.mcp_approved.get(server, set())
            | set(defaults.get(server, set()))
        )
        approved -= switched.mcp_asked.get(server, set())
        result[server] = sorted(set(enabled_by_server.get(server, [])) & approved)
    return result


#: The private argument an approval carries when it would stand: the tool's
#: full name, its server first (``github__create_issue``), or ``skill:<id>``.
STANDS = "_stands"

#: What starts a standing approval that names a skill.
SKILL_PREFIX = "skill:"


def standing_of(agent_id: Optional[str], tool_name: str) -> str:
    """
    What an approval of a call would stand for, in the conversation under way.

    An approval stands for one tool of one server, or one skill, in the one
    conversation that asked: the answer is that tool's full name, its server
    first (``github__create_issue``), or ``skill:<id>``.

    Parameters
    ----------
    agent_id : str or None
        The agent whose turn asks.
    tool_name : str
        The tool as the agent calls it, with its server or bare, or
        ``skill:<id>``.

    Returns
    -------
    str
        The full name; ``""`` when the approval covers that call alone: no
        conversation is under way, the runtime does not offer the tool or
        the skill, a bare name is a tool of several servers, or a person
        said the tool asks before it runs.
    """
    switched = in_force(agent_id)
    if switched is None or not agent_id:
        return ""
    try:
        offered = offered_of(agent_id)
    except SwitchRefused:
        return ""
    name = str(tool_name or "").strip()
    if name.startswith(SKILL_PREFIX):
        skill = _bare(name[len(SKILL_PREFIX) :])
        return f"{SKILL_PREFIX}{skill}" if skill in offered.skills else ""
    if "__" in name:
        server, tool = name.split("__", 1)
        if tool not in offered.servers.get(server, frozenset()):
            return ""
    else:
        hosts = [each for each, tools in offered.servers.items() if name in tools]
        if len(hosts) != 1:
            return ""
        server, tool = hosts[0], name
    if tool in switched.mcp_asked.get(server, set()) or _asked_of_agent(
        agent_id, server, tool
    ):
        # The person's word, in the conversation or in the agent's menu.
        return ""
    return f"{server}__{tool}"


def _asked_of_agent(agent_id: str, server: str, tool: str) -> bool:
    from agent_runtimes.streams.pubsub import is_mcp_tool_asked

    return is_mcp_tool_asked(agent_id, f"{server}__{tool}")


def stand_in_conversation(agent_id: Optional[str], stands: str) -> bool:
    """
    Make an approval stand in the conversation under way, and nowhere else.

    Written to that conversation's switches, by server and tool (or by
    skill): never to the agent's state, which every conversation with the
    agent shares.

    Parameters
    ----------
    agent_id : str or None
        The agent whose turn was approved.
    stands : str
        What `standing_of` answered for the call approved.

    Returns
    -------
    bool
        Whether it stands: ``False`` with nothing to stand for, no
        conversation under way, or a switch the runtime refuses.
    """
    switched = in_force(agent_id)
    if switched is None or not stands or not agent_id:
        return False
    said: Dict[str, Any]
    if stands.startswith(SKILL_PREFIX):
        said = {
            "kind": "skill_approval",
            "skill": stands[len(SKILL_PREFIX) :],
            "approved": True,
        }
    else:
        server, _, tool = stands.partition("__")
        said = {
            "kind": "tool_approval",
            "server": server,
            "tool": tool,
            "approved": True,
        }
    try:
        switched.switch(said, offered_of(agent_id))
    except SwitchRefused:
        return False
    return True


def read_only_of(offered: Offered) -> Dict[str, List[str]]:
    """
    The tools of what a conversation may switch that run without asking by default.

    By server: those the catalogue classes read only.
    """
    from agent_runtimes.guardrails.read_only_tools import read_only_tools_by_server

    return {
        server: sorted(tools)
        for server, tools in read_only_tools_by_server(offered.servers).items()
    }


def skills_in_force(
    agent_id: Optional[str], ids: Set[str], *, approvals: bool
) -> Set[str]:
    """An agent's skills on (or approved), as the conversation under way switched them."""
    switched = in_force(agent_id)
    if switched is None:
        return ids
    result = set(ids)
    for skill, on in (
        switched.skills_approved if approvals else switched.skills
    ).items():
        if on:
            result.add(skill)
        else:
            result.discard(skill)
    return result
