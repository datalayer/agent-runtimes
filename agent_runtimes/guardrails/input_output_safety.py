# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Input/output safety and content guardrail capabilities.

What each one looks for is the Shield's (:mod:`agent_shield.guardrails.content`):
a text in, a finding out. A capability here is the pydantic-ai hook that asks
the check at the right moment and stops the run with the finding's sentence.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Literal, Optional

from agent_shield.guardrails.content import (
    BlockedKeywords,
    CredentialsShown,
    DataScope,
    Finding,
    PersonalData,
    PromptInjection,
    UntrustedContent,
)
from agent_shield.guardrails.credentials import HELD
from pydantic_ai import RunContext
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import (
    BinaryContent,
    ModelRequest,
    TextContent,
    ToolCallPart,
    UserPromptPart,
)
from pydantic_ai.tools import ToolDefinition

from .common import GuardrailBlockedError, OutputBlockedError, OutputCheckCapability
from .new_input import (
    InputCheckCapability,
    digest_of,
    is_text,
    remember,
    text_of_item,
)

logger = logging.getLogger(__name__)

__all__ = [
    "BlockedKeywordsCapability",
    "ContentSafetyCapability",
    "DataScopeCapability",
    "NoRefusalsCapability",
    "PiiDetectorCapability",
    "PromptInjectionCapability",
    "SecretRedactionCapability",
]


#: What may be done of personal data in what is asked (``pii_action``).
PII_ACTIONS = ("block", "redact", "warn")


def _found(check: Callable[[Any], Optional[Finding]], value: Any) -> Optional[Finding]:
    """What a check finds in a value: in its texts, then in the value as it is written, its names included."""
    return check(value) or (None if isinstance(value, str) else check(str(value)))


@dataclass
class PromptInjectionCapability(InputCheckCapability):
    """A prompt that tries to take the agent over stops the run."""

    sensitivity: Literal["low", "medium", "high"] = "medium"
    categories: list[str] | None = None
    custom_patterns: list[str] | None = None
    _check: PromptInjection = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self._check = PromptInjection(
            sensitivity=self.sensitivity,
            custom_patterns=tuple(self.custom_patterns or ()),
        )

    async def why_blocked(self, text: str) -> Optional[str]:
        """Say the pattern a prompt matches, or ``None``."""
        found = self._check.check(text)
        if found is None:
            return None
        return f"Prompt injection detected (pattern: {found.found[0]})"


@dataclass
class PiiDetectorCapability(InputCheckCapability):
    """Personal data in what a person asks.

    ``action`` says what is done of it:

    - ``block``: the message is not answered;
    - ``redact``: the model is given the message with each piece replaced by
      its kind (``[email]``, ``[phone]``), and the conversation keeps what the
      model was given;
    - ``warn``: the model is given the message as it is.

    The kinds found are said in the log and in the record for the last two,
    never the data.
    """

    detect: list[str] | None = None
    action: Literal["block", "redact", "warn"] = "block"
    custom_patterns: dict[str, str] | None = None
    _check: PersonalData = field(init=False, repr=False)
    _clean: dict[bytes, None] = field(
        default_factory=dict, init=False, repr=False, compare=False
    )
    """The digests of the last messages that hold none: a conversation is read once."""

    def __post_init__(self) -> None:
        if self.action not in PII_ACTIONS:
            raise ValueError(
                f"{self.action!r} is not what is done of personal data: one of "
                f"{', '.join(PII_ACTIONS)}"
            )
        self._check = PersonalData(
            detect=tuple(self.detect) if self.detect else None,
            custom_patterns=dict(self.custom_patterns or {}),
        )

    async def why_blocked(self, text: str) -> Optional[str]:
        """Say the kinds of personal data a text holds when they stop it, or ``None``."""
        found = self._check.check(text)
        if found is None:
            return None
        kinds = ", ".join(found.found)
        if self.action == "block":
            return f"PII detected in input: {kinds}"
        self._tell(list(found.found), f"Personal data in what was asked: {kinds}.")
        return None

    def _tell(self, kinds: list[str], sentence: str) -> None:
        """Say in the log and in the run's record what was let through."""
        from agent_runtimes.agents.record import current_session, recorder_of

        given = "taken out" if self.action == "redact" else "given to the model"
        logger.warning("%s %s", sentence, given.capitalize() + ".")
        recorder = recorder_of(current_session())
        if recorder is not None:
            recorder.add(
                "check",
                f"{sentence} {given.capitalize()}.",
                {"stage": "input", "action": self.action, "kinds": kinds},
            )

    def as_given(self, text: str) -> str:
        """Say what the model is given of a text: without its personal data, for ``redact``."""
        if self.action != "redact" or not text:
            return text
        digest = digest_of(text)
        if digest in self._clean:
            return text
        given = self._check.redact(text)
        if given == text:
            remember(self._clean, digest)
        return given

    async def before_model_request(
        self, ctx: RunContext[Any], request_context: Any
    ) -> Any:
        """Take the personal data out of what is asked, in the conversation
        itself: what it keeps is what was sent.

        The whole of it as the run starts, what is new then.
        """
        if self.action == "redact":
            for message in reversed(request_context.messages):
                if isinstance(message, ModelRequest):
                    for part in message.parts:
                        if isinstance(part, UserPromptPart):
                            part.content = self._content(part.content)
                elif ctx.run_step > 1:
                    break
        return request_context

    def _content(self, content: Any) -> Any:
        """Say what the model is given of a prompt: its texts, and its
        attachments that are text.
        """
        if isinstance(content, str):
            return self.as_given(content)
        return [self._item(item) for item in content]

    def _item(self, item: Any) -> Any:
        if isinstance(item, str):
            return self.as_given(item)
        if isinstance(item, TextContent):
            given = self.as_given(item.content)
            return item if given is item.content else replace(item, content=given)
        if isinstance(item, BinaryContent) and is_text(item):
            text = text_of_item(item)
            given = self.as_given(text)
            return item if given == text else replace(item, data=given.encode("utf-8"))
        return item


#: The kinds a spec may name under ``secret_redaction.detect``: the Shield's
#: kind each one is, and its shape wherever it is written, inside a word too.
SECRET_KINDS = {
    "openai_key": (
        "an API key",
        r"(?:(?<![A-Za-z0-9_-])sk-(?!ant-)[A-Za-z0-9_-]{16,}|sk-[a-zA-Z0-9]{20,})",
    ),
    "anthropic_key": ("an API key", r"sk-ant-[a-zA-Z0-9-]{20,}"),
    "aws_access_key": ("an AWS access key", r"(?:AKIA|ASIA)[0-9A-Z]{16}"),
    "github_token": ("a GitHub token", r"gh[pousr]_[A-Za-z0-9_]{36,}"),
    "slack_token": ("a Slack token", r"xox[abposr]-[A-Za-z0-9-]{10,}"),
    "private_key": (
        "a private key",
        r"-----BEGIN\s+(?:[A-Z]+\s+)?PRIVATE\s+KEY-----",
    ),
}


@dataclass
class SecretRedactionCapability(OutputCheckCapability):
    """A credential in the model's output stops the run.

    A secret the runtime holds is always looked for. ``detect`` narrows the
    shapes to the kinds it names (:data:`SECRET_KINDS`, or one of
    ``custom_patterns``); unsaid, every shape the Shield knows is looked for.
    ``custom_patterns`` are looked for either way.
    """

    detect: list[str] | None = None
    custom_patterns: dict[str, str] | None = None
    _check: CredentialsShown = field(init=False, repr=False)
    _kinds: frozenset[str] | None = field(init=False, repr=False, default=None)
    _named: tuple[tuple[str, re.Pattern[str]], ...] = field(
        init=False, repr=False, default=()
    )

    def __post_init__(self) -> None:
        custom = dict(self.custom_patterns or {})
        unknown = [
            name
            for name in self.detect or []
            if name not in SECRET_KINDS and name not in custom
        ]
        if unknown:
            raise ValueError(
                f"{unknown[0]!r} is not a kind of secret: one of {', '.join(SECRET_KINDS)}"
            )
        self._check = CredentialsShown(custom_patterns=custom)
        named = [name for name in self.detect or SECRET_KINDS if name in SECRET_KINDS]
        self._named = tuple(
            (SECRET_KINDS[name][0], re.compile(SECRET_KINDS[name][1])) for name in named
        )
        if self.detect:
            # Two kinds may be one of the Shield's. Where only one of them was
            # named, its own shape finds it: the Shield's would find the other too.
            unnamed = {
                kind for name, (kind, _) in SECRET_KINDS.items() if name not in named
            }
            kinds = {kind for kind, _ in self._named} - unnamed
            self._kinds = frozenset({HELD, *kinds, *custom})

    async def after_run(self, ctx: RunContext[Any], *, result: Any) -> Any:
        output = str(result.output) if hasattr(result, "output") else str(result)
        found = self._check.check(output)
        kinds = (
            [kind for kind in found.found if self._kinds is None or kind in self._kinds]
            if found is not None
            else []
        )
        kinds += [kind for kind, shape in self._named if shape.search(output)]
        if kinds:
            kinds = list(dict.fromkeys(kinds))
            raise OutputBlockedError(f"Secret detected in output: {', '.join(kinds)}")
        return result


@dataclass
class BlockedKeywordsCapability(InputCheckCapability):
    """A blocked keyword in the prompt stops the run."""

    keywords: list[str] = field(default_factory=list)
    case_sensitive: bool = False
    whole_words: bool = False
    use_regex: bool = False
    _check: BlockedKeywords = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self._check = BlockedKeywords(
            keywords=tuple(self.keywords),
            case_sensitive=self.case_sensitive,
            whole_words=self.whole_words,
            use_regex=self.use_regex,
        )

    async def why_blocked(self, text: str) -> Optional[str]:
        """Say the blocked keyword a text holds, or ``None``."""
        found = self._check.check(text)
        return None if found is None else f"Blocked keyword detected: {found.found[0]}"


@dataclass
class NoRefusalsCapability(OutputCheckCapability):
    """Block refusal-style model outputs."""

    patterns: list[str] | None = None
    allow_partial: bool = False
    min_response_length: int = 50
    _compiled: list[re.Pattern[str]] = field(
        default_factory=list, init=False, repr=False
    )

    def __post_init__(self) -> None:
        raw = self.patterns or [
            r"I\s+cannot\s+help\s+with\s+that",
            r"I'?m\s+not\s+able\s+to",
            r"I\s+can'?t\s+assist\s+with",
            r"I\s+must\s+decline",
        ]
        self._compiled = [re.compile(p, re.IGNORECASE) for p in raw]

    async def after_run(self, ctx: RunContext[Any], *, result: Any) -> Any:
        output = str(result.output) if hasattr(result, "output") else str(result)
        for pattern in self._compiled:
            if pattern.search(output):
                if self.allow_partial and len(output) >= self.min_response_length:
                    continue
                raise OutputBlockedError(
                    f"Model refusal detected (pattern: {pattern.pattern})"
                )
        return result


@dataclass
class DataScopeCapability(AbstractCapability[Any]):
    """An object or a field out of scope in a tool's arguments or its result stops the call."""

    allowed_systems: list[str] = field(default_factory=list)
    allowed_objects: list[str] = field(default_factory=list)
    denied_objects: list[str] = field(default_factory=list)
    denied_fields: list[str] = field(default_factory=list)
    allow_row_level_output: bool = True
    max_rows_in_output: int = 1000
    _check: DataScope = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self._check = DataScope(
            denied_objects=tuple(self.denied_objects),
            denied_fields=tuple(self.denied_fields),
        )

    async def before_tool_execute(
        self,
        ctx: RunContext[Any],
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: dict[str, Any],
    ) -> dict[str, Any]:
        found = self._check.arguments(call.tool_name, args)
        if found is not None:
            raise GuardrailBlockedError(found.sentence)
        return args

    async def after_tool_execute(
        self,
        ctx: RunContext[Any],
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: dict[str, Any],
        result: Any,
    ) -> Any:
        found = self._check.result(call.tool_name, result)
        if found is not None:
            raise GuardrailBlockedError(found.sentence)
        return result


@dataclass
class ContentSafetyCapability(AbstractCapability[Any]):
    """Instructions in what a tool gave back stop the call, or the result is marked as data."""

    treat_text_as_untrusted: bool = True
    block_data_instructions: bool = True
    extra_patterns: list[str] | None = None
    _check: UntrustedContent = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self._check = UntrustedContent(extra_patterns=tuple(self.extra_patterns or ()))

    async def after_tool_execute(
        self,
        ctx: RunContext[Any],
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: dict[str, Any],
        result: Any,
    ) -> Any:
        if not self.treat_text_as_untrusted:
            return result
        found = _found(self._check.check, result)
        if found is None:
            return result
        if self.block_data_instructions:
            raise GuardrailBlockedError(
                f"Potential prompt injection detected in tool output: {found.sentence}"
            )
        return UntrustedContent.as_data(str(result))
