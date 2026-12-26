# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The Security Auditor's read role, read as AWS reads it: it grants exactly
the read calls its tools make (`agent_runtimes.tools.aws_security`), denies
every other action, and is assumed only by the AgentCore execution role
with the organization's external id.
"""

from __future__ import annotations

import pathlib
from typing import Any, Dict, List, Set

import agentspecs
from cfnlint.api import lint_file
from cfnlint.decode import cfn_yaml

from agent_runtimes.tools import aws_security

#: Read from the installed agentspecs package: the catalogue ships the template.
TEMPLATE = (
    pathlib.Path(agentspecs.__file__).resolve().parent
    / "scenes"
    / "security-operations-audit"
    / "security-read-role.yaml"
)

#: The IAM prefix of each service the readers make a client for.
IAM_PREFIX = {
    "securityhub": "securityhub",
    "iam": "iam",
    "bedrock-agentcore-control": "bedrock-agentcore",
    "cloudwatch": "cloudwatch",
    "logs": "logs",
}


def _statements() -> List[Dict[str, Any]]:
    template = cfn_yaml.load(str(TEMPLATE))
    [policy] = template["Resources"]["ReadRole"]["Properties"]["Policies"]
    return list(policy["PolicyDocument"]["Statement"])


def _called() -> Set[str]:
    return {
        f"{IAM_PREFIX[reader.service]}:{operation}"
        for reader in aws_security.READERS
        for operation in reader.operations
    }


def test_the_template_is_cfn_lint_clean() -> None:
    assert [str(match) for match in lint_file(TEMPLATE)] == []


def test_it_allows_exactly_what_the_tools_call() -> None:
    allowed: Set[str] = set()
    for statement in _statements():
        if statement["Effect"] == "Allow":
            actions = statement["Action"]
            allowed |= {actions} if isinstance(actions, str) else set(actions)
    assert allowed == _called()


def test_it_denies_every_other_action() -> None:
    [deny] = [s for s in _statements() if s["Effect"] == "Deny"]
    assert set(deny["NotAction"]) == _called() and deny["Resource"] == "*"


def test_it_is_assumed_only_by_the_execution_role_with_the_external_id() -> None:
    template = cfn_yaml.load(str(TEMPLATE))
    properties = template["Resources"]["ReadRole"]["Properties"]
    assert "ManagedPolicyArns" not in properties
    [trust] = properties["AssumeRolePolicyDocument"]["Statement"]
    assert trust["Principal"] == {"AWS": {"Ref": "ExecutionRoleArn"}}
    assert trust["Action"] == "sts:AssumeRole"
    assert trust["Condition"] == {
        "StringEquals": {"sts:ExternalId": {"Ref": "ExternalId"}}
    }
    assert set(template["Outputs"]) == {"ReadRoleArn", "ExternalId"}
