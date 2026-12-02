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
