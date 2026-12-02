# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Capability-native guardrails for pydantic-ai agents.

Each name is loaded from its module when first asked for: importing one light
module of this package (``guardrails.credentials``, which the MCP config reads)
must not load pydantic_ai through ``execution_hooks``, or every `datalayer`
command would pay for it when the agent CLI's groups register.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

#: Where each exported name lives.
_EXPORTS: dict[str, str] = {
    "GuardrailBlockedError": "common",
    "_contains_any": "common",
    "_parse_token_limit": "common",
    "AsyncGuardrailCapability": "execution_hooks",
    "InputGuardCapability": "execution_hooks",
    "OutputGuardCapability": "execution_hooks",
    "BlockedKeywordsCapability": "input_output_safety",
    "ContentSafetyCapability": "input_output_safety",
    "DataScopeCapability": "input_output_safety",
    "NoRefusalsCapability": "input_output_safety",
    "PiiDetectorCapability": "input_output_safety",
    "PromptInjectionCapability": "input_output_safety",
    "SecretRedactionCapability": "input_output_safety",
    "MCPToolsGuardrailCapability": "mcp_tools",
    "SkillsGuardrailCapability": "skills",
    "DEFAULT_TOOL_PERMISSION_MAP": "tool_access",
    "PermissionCapability": "tool_access",
    "ToolGuardCapability": "tool_access",
    "ToolApprovalConfig": "tool_approvals",
    "ToolApprovalManager": "tool_approvals",
    "ToolApprovalRejectedError": "tool_approvals",
    "ToolApprovalTimeoutError": "tool_approvals",
    "ToolsGuardrailCapability": "tool_approvals",
    "ApiBudgetCapability": "usage_limits",
    "CostBudgetCapability": "usage_limits",
    "TokenLimitCapability": "usage_limits",
}

__all__ = list(_EXPORTS)


def __getattr__(name: str) -> Any:
    module = _EXPORTS.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(f".{module}", __name__), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(_EXPORTS))


# The names, for type checkers and readers of the source (the docs' checks):
# loaded at runtime by `__getattr__` above, on first use.
if TYPE_CHECKING:  # pragma: no cover - typing only
    from .common import (
        GuardrailBlockedError as GuardrailBlockedError,
    )
    from .common import (
        _contains_any as _contains_any,
    )
    from .common import (
        _parse_token_limit as _parse_token_limit,
    )
    from .execution_hooks import (
        AsyncGuardrailCapability as AsyncGuardrailCapability,
    )
    from .execution_hooks import (
        InputGuardCapability as InputGuardCapability,
    )
    from .execution_hooks import (
        OutputGuardCapability as OutputGuardCapability,
    )
    from .input_output_safety import (
        BlockedKeywordsCapability as BlockedKeywordsCapability,
    )
    from .input_output_safety import (
        ContentSafetyCapability as ContentSafetyCapability,
    )
    from .input_output_safety import (
        DataScopeCapability as DataScopeCapability,
    )
    from .input_output_safety import (
        NoRefusalsCapability as NoRefusalsCapability,
    )
    from .input_output_safety import (
        PiiDetectorCapability as PiiDetectorCapability,
    )
    from .input_output_safety import (
        PromptInjectionCapability as PromptInjectionCapability,
    )
    from .input_output_safety import (
        SecretRedactionCapability as SecretRedactionCapability,
    )
    from .mcp_tools import (
        MCPToolsGuardrailCapability as MCPToolsGuardrailCapability,
    )
    from .skills import (
        SkillsGuardrailCapability as SkillsGuardrailCapability,
    )
    from .tool_access import (
        DEFAULT_TOOL_PERMISSION_MAP as DEFAULT_TOOL_PERMISSION_MAP,
    )
    from .tool_access import (
        PermissionCapability as PermissionCapability,
    )
    from .tool_access import (
        ToolGuardCapability as ToolGuardCapability,
    )
    from .tool_approvals import (
        ToolApprovalConfig as ToolApprovalConfig,
    )
    from .tool_approvals import (
        ToolApprovalManager as ToolApprovalManager,
    )
    from .tool_approvals import (
        ToolApprovalRejectedError as ToolApprovalRejectedError,
    )
    from .tool_approvals import (
        ToolApprovalTimeoutError as ToolApprovalTimeoutError,
    )
    from .tool_approvals import (
        ToolsGuardrailCapability as ToolsGuardrailCapability,
    )
    from .usage_limits import (
        ApiBudgetCapability as ApiBudgetCapability,
    )
    from .usage_limits import (
        CostBudgetCapability as CostBudgetCapability,
    )
    from .usage_limits import (
        TokenLimitCapability as TokenLimitCapability,
    )
