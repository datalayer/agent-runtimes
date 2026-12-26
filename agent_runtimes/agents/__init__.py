# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Agents in Agent: the agent API, and what decides their tool calls.

An agent written in Python is an `Agent` — its agent spec and the
code that reacts to its sessions — run by an `AgentspecHost`; its code is handed a
`Session`, an agent's session, apart from the workspace's `AgentSession`
(`agent_runtimes.agent.session`).

An agent (`agent_runtimes.specs.catalogue`) carries rules written in a
person's words and applied to what a tool does. This package is where they are
decided.
"""

from importlib import import_module
from typing import TYPE_CHECKING, Any, Dict, List

if TYPE_CHECKING:
    from agent_runtimes.agents.agent import (
        AgentFactory,
        Answer,
        SessionAgent,
        app_capabilities,
        local_agent,
    )
    from agent_runtimes.agents.application import (
        Agent,
        AgentspecHost,
        load_agent_file,
    )
    from agent_runtimes.agents.enforcement import (
        AgentRuleBlockedError,
        AgentRulesCapability,
        Enforced,
    )
    from agent_runtimes.agents.own import Conversation
    from agent_runtimes.agents.record import AgentRecorder
    from agent_runtimes.agents.rules import (
        BEHAVIOURS,
        DEFAULT_BEHAVIOURS,
        Decision,
        behaviour_for,
        classes_of,
        condition_holds,
        decision_for,
        gives,
        is_comparable,
        is_pattern,
        is_read_only,
        matches,
        split_ref,
        strictest,
        tool_behaviours,
        tool_escalations,
    )
    from agent_runtimes.agents.session import (
        AskTimeout,
        Channel,
        ChoiceQuestion,
        Closed,
        Delta,
        Element,
        Feedback,
        FileQuestion,
        FormQuestion,
        Interrupted,
        InvalidAnswer,
        MemoryChannel,
        Message,
        PageShown,
        Question,
        Removed,
        Said,
        Session,
        Shown,
        Step,
        StepDelta,
        TextQuestion,
        UploadedFile,
        WindowMessage,
    )
    from agent_runtimes.agents.speech import HeardSpeech, hear_speech
    from agent_runtimes.agents.utilities import cache, run_sync

#: Where each name lives: a name is loaded when it is first asked for, so a
#: command that reads the rules alone does not load the agent and its model library.
_WHERE: Dict[str, str] = {
    "AgentFactory": "agent_runtimes.agents.agent",
    "Answer": "agent_runtimes.agents.agent",
    "SessionAgent": "agent_runtimes.agents.agent",
    "app_capabilities": "agent_runtimes.agents.agent",
    "local_agent": "agent_runtimes.agents.agent",
    "Agent": "agent_runtimes.agents.application",
    "AgentspecHost": "agent_runtimes.agents.application",
    "load_agent_file": "agent_runtimes.agents.application",
    "AgentRuleBlockedError": "agent_runtimes.agents.enforcement",
    "AgentRulesCapability": "agent_runtimes.agents.enforcement",
    "Enforced": "agent_runtimes.agents.enforcement",
    "Conversation": "agent_runtimes.agents.own",
    "AgentRecorder": "agent_runtimes.agents.record",
    "BEHAVIOURS": "agent_runtimes.agents.rules",
    "DEFAULT_BEHAVIOURS": "agent_runtimes.agents.rules",
    "Decision": "agent_runtimes.agents.rules",
    "behaviour_for": "agent_runtimes.agents.rules",
    "classes_of": "agent_runtimes.agents.rules",
    "condition_holds": "agent_runtimes.agents.rules",
    "decision_for": "agent_runtimes.agents.rules",
    "gives": "agent_runtimes.agents.rules",
    "is_comparable": "agent_runtimes.agents.rules",
    "is_pattern": "agent_runtimes.agents.rules",
    "is_read_only": "agent_runtimes.agents.rules",
    "matches": "agent_runtimes.agents.rules",
    "split_ref": "agent_runtimes.agents.rules",
    "strictest": "agent_runtimes.agents.rules",
    "tool_behaviours": "agent_runtimes.agents.rules",
    "tool_escalations": "agent_runtimes.agents.rules",
    "AskTimeout": "agent_runtimes.agents.session",
    "Channel": "agent_runtimes.agents.session",
    "ChoiceQuestion": "agent_runtimes.agents.session",
    "Closed": "agent_runtimes.agents.session",
    "Delta": "agent_runtimes.agents.session",
    "Element": "agent_runtimes.agents.session",
    "Feedback": "agent_runtimes.agents.session",
    "FileQuestion": "agent_runtimes.agents.session",
    "FormQuestion": "agent_runtimes.agents.session",
    "Interrupted": "agent_runtimes.agents.session",
    "InvalidAnswer": "agent_runtimes.agents.session",
    "MemoryChannel": "agent_runtimes.agents.session",
    "Message": "agent_runtimes.agents.session",
    "PageShown": "agent_runtimes.agents.session",
    "Question": "agent_runtimes.agents.session",
    "Removed": "agent_runtimes.agents.session",
    "Said": "agent_runtimes.agents.session",
    "Session": "agent_runtimes.agents.session",
    "Shown": "agent_runtimes.agents.session",
    "Step": "agent_runtimes.agents.session",
    "StepDelta": "agent_runtimes.agents.session",
    "TextQuestion": "agent_runtimes.agents.session",
    "UploadedFile": "agent_runtimes.agents.session",
    "WindowMessage": "agent_runtimes.agents.session",
    "HeardSpeech": "agent_runtimes.agents.speech",
    "hear_speech": "agent_runtimes.agents.speech",
    "cache": "agent_runtimes.agents.utilities",
    "run_sync": "agent_runtimes.agents.utilities",
}


def __getattr__(name: str) -> Any:
    """Load a name of this package from its module, the first time it is asked for.

    Parameters
    ----------
    name : str
        The name asked for.

    Returns
    -------
    Any
        What the name is in its module.
    """
    where = _WHERE.get(name)
    if where is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(where), name)
    globals()[name] = value
    return value


def __dir__() -> List[str]:
    """List the names of this package, loaded or not.

    Returns
    -------
    List[str]
        The names.
    """
    return sorted(set(globals()) | set(_WHERE))


__all__ = [
    "AgentFactory",
    "Feedback",
    "Answer",
    "SessionAgent",
    "AgentspecHost",
    "AgentRecorder",
    "Agent",
    "AskTimeout",
    "Channel",
    "ChoiceQuestion",
    "Closed",
    "Conversation",
    "Delta",
    "Element",
    "FileQuestion",
    "FormQuestion",
    "HeardSpeech",
    "Interrupted",
    "InvalidAnswer",
    "MemoryChannel",
    "Message",
    "PageShown",
    "Question",
    "Removed",
    "Said",
    "Session",
    "Shown",
    "Step",
    "StepDelta",
    "TextQuestion",
    "UploadedFile",
    "WindowMessage",
    "app_capabilities",
    "cache",
    "hear_speech",
    "load_agent_file",
    "local_agent",
    "run_sync",
    "AgentRuleBlockedError",
    "AgentRulesCapability",
    "Enforced",
    "BEHAVIOURS",
    "DEFAULT_BEHAVIOURS",
    "Decision",
    "behaviour_for",
    "classes_of",
    "condition_holds",
    "decision_for",
    "gives",
    "is_comparable",
    "is_pattern",
    "is_read_only",
    "matches",
    "split_ref",
    "strictest",
    "tool_behaviours",
    "tool_escalations",
]
