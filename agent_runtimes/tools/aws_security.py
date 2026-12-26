# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Read an AWS account's security posture, with the same read-only role as Clouder.

The Security Auditor (the agentspec ``security-auditor``) runs in the
organization's Amazon Bedrock AgentCore, as a team seat a Datalayer
coordinator asks over A2A, and reads four sources:

- **AWS Security Hub** — the active findings, by severity and workflow status;
- **IAM** — the account summary, its roles and the policies attached to one;
- **Amazon Bedrock AgentCore** — the agent runtimes of the account, one in
  detail (its execution role, its network, its authorizer), their endpoints,
  the Gateways and the workload identities;
- **Amazon CloudWatch** — the alarms, and the log groups of the AgentCore
  runtimes (their retention and their encryption).

Every call is made exactly as `agent_runtimes.tools.aws_account` makes
Clouder's: with the account's **read role** (``DATALAYER_AWS_ACCOUNT_READ_ROLE_ARN``,
assumed with the organization's external id ``DATALAYER_AWS_ACCOUNT_EXTERNAL_ID``),
through a `Reader` that declares ``Get…``, ``List…`` and ``Describe…``
operations only and refuses to start with any other, paginated, answered in
the evidence shape (``source``, ``call``, ``region``, ``read_at``,
``items``, ``pages``, ``truncated``). Neither variable set, nothing is read
and the tool says so. Nothing here creates, changes or deletes anything.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

from agent_runtimes.tools.aws_account import (
    ACCOUNT_REGIONS,
    GLOBAL_REGION,
    HTTPS_PORT,
    Reader,
    RegionRefused,
    _answer,
    _bounded,
    _region,
    read,
)

SECURITY_HUB = Reader("security-hub", "securityhub", ("GetFindings",))

IAM = Reader(
    "iam",
    "iam",
    ("GetAccountSummary", "ListRoles", "ListAttachedRolePolicies", "ListRolePolicies"),
)

AGENTCORE = Reader(
    "agentcore",
    "bedrock-agentcore-control",
    (
        "ListAgentRuntimes",
        "GetAgentRuntime",
        "ListAgentRuntimeEndpoints",
        "ListGateways",
        "ListWorkloadIdentities",
    ),
)

CLOUDWATCH = Reader("cloudwatch", "cloudwatch", ("DescribeAlarms",))

CLOUDWATCH_LOGS = Reader("cloudwatch-logs", "logs", ("DescribeLogGroups",))

#: Every reader of the module, checked at import (each refuses a write).
READERS: Sequence[Reader] = (SECURITY_HUB, IAM, AGENTCORE, CLOUDWATCH, CLOUDWATCH_LOGS)

#: Security Hub's severity labels, lowest first.
SEVERITIES = ("INFORMATIONAL", "LOW", "MEDIUM", "HIGH", "CRITICAL")

#: The workflow statuses of a finding still to work on.
OPEN_WORKFLOW = ("NEW", "NOTIFIED")

#: Where the log groups of AgentCore's agent runtimes are.
AGENTCORE_LOG_GROUPS = "/aws/bedrock-agentcore/"

#: IAM answers from one global endpoint.
IAM_HOST = "iam.amazonaws.com"


def egress_hosts(regions: Sequence[str] = ACCOUNT_REGIONS) -> List[str]:
    """The ``host:443`` entries the tools reach, for the agentspec's firewall egress.

    IAM's global endpoint; STS (the read role assumed), Security Hub,
    AgentCore's control plane, CloudWatch and CloudWatch Logs in each region
    of ``regions``. The agentspec ``security-auditor`` lists exactly these
    (and the platform's own hosts); a test holds the two together.
    """
    hosts = [IAM_HOST]
    for region in regions:
        hosts += [
            f"sts.{region}.amazonaws.com",
            f"securityhub.{region}.amazonaws.com",
            f"bedrock-agentcore-control.{region}.amazonaws.com",
            f"monitoring.{region}.amazonaws.com",
            f"logs.{region}.amazonaws.com",
        ]
    return [f"{host}:{HTTPS_PORT}" for host in hosts]


def _split(text: str) -> List[str]:
    return [piece.strip() for piece in (text or "").split(",") if piece.strip()]


def _where(region: str) -> Tuple[Optional[str], Optional[str]]:
    """The region to read, or the sentence that refuses it."""
    try:
        return _region(region), None
    except RegionRefused as refused:
        return None, str(refused)


async def aws_security_hub_findings(
    severities: str = "CRITICAL,HIGH",
    region: str = "",
    max_items: int = 100,
) -> Any:
    """Read AWS Security Hub's active findings still to work on, in a region.

    Each item is Security Hub's finding as AWS gives it (ASFF): its ``Id``,
    ``Title``, ``Description``, ``Severity.Label``, the ``Resources`` it is
    about, the ``ProductName`` that raised it (GuardDuty, Inspector, Config,
    IAM Access Analyzer, the foundational best practices…), its
    ``Compliance.Status``, ``Remediation.Recommendation`` and
    ``Workflow.Status``. Only active findings whose workflow is NEW or
    NOTIFIED are read.

    Args:
        severities: Comma-separated severity labels to keep, among
            INFORMATIONAL, LOW, MEDIUM, HIGH and CRITICAL (default
            ``CRITICAL,HIGH``).
        region: The AWS region to read (default: the runtime's region).
        max_items: How many findings to read, 1 to 500 (default 100).

    Returns:
        ``{source, call, region, read_at, items, pages, truncated}``, or a
        sentence when the account is not connected, Security Hub is not
        enabled in the region or AWS refused the read.
    """
    labels = [label.upper() for label in _split(severities)] or list(SEVERITIES)
    unknown = [label for label in labels if label not in SEVERITIES]
    if unknown:
        return f"{', '.join(unknown)} is not a severity: {', '.join(SEVERITIES)}."
    where, refused = _where(region)
    if refused:
        return refused
    filters: Dict[str, Any] = {
        "RecordState": [{"Value": "ACTIVE", "Comparison": "EQUALS"}],
        "WorkflowStatus": [{"Value": s, "Comparison": "EQUALS"} for s in OPEN_WORKFLOW],
        "SeverityLabel": [{"Value": s, "Comparison": "EQUALS"} for s in labels],
    }
    return await _answer(
        lambda: read(
            SECURITY_HUB,
            "GetFindings",
            {"Filters": filters, "MaxResults": 100},
            "Findings",
            ("NextToken", "NextToken"),
            region=where or GLOBAL_REGION,
            max_items=_bounded(max_items),
        )
    )


#: IAM's views: operation, items key.
IAM_VIEWS: Dict[str, Tuple[str, str]] = {
    "summary": ("GetAccountSummary", "SummaryMap"),
    "roles": ("ListRoles", "Roles"),
    "role_policies": ("ListAttachedRolePolicies", "AttachedPolicies"),
    "role_inline_policies": ("ListRolePolicies", "PolicyNames"),
}


async def aws_iam(
    view: str = "summary", role_name: str = "", max_items: int = 100
) -> Any:
    """Read the account's IAM: its summary, its roles, or the policies of one role.

    Args:
        view: ``summary`` (the account's counts and quotas: users, roles,
            policies, MFA devices, whether the root has MFA and access keys),
            ``roles`` (each role with its trust policy, ``AssumeRolePolicyDocument``,
            and when it was last used when IAM says it), ``role_policies``
            (the managed policies attached to ``role_name``) or
            ``role_inline_policies`` (the names of its inline policies).
        role_name: The role, for ``role_policies`` and ``role_inline_policies``.
        max_items: How many items to read, 1 to 500 (default 100).

    Returns:
        ``{source, call, region, read_at, items, pages, truncated}``, or a
        sentence when the account is not connected, a parameter is wrong or
        AWS refused the read.
    """
    if view not in IAM_VIEWS:
        return f"{view!r} is not an IAM view: {', '.join(IAM_VIEWS)}."
    operation, items_key = IAM_VIEWS[view]
    params: Dict[str, Any] = {}
    tokens: Optional[Tuple[str, str]] = ("Marker", "Marker")
    if view == "summary":
        tokens = None
    elif view in ("role_policies", "role_inline_policies"):
        if not role_name.strip():
            return f"The {view} view reads one role: name it (`role_name`)."
        params["RoleName"] = role_name.strip()
    return await _answer(
        lambda: read(
            IAM,
            operation,
            params,
            items_key,
            tokens,
            region=GLOBAL_REGION,
            max_items=_bounded(max_items),
        )
    )


#: AgentCore's views: operation, items key.
AGENTCORE_VIEWS: Dict[str, Tuple[str, str]] = {
    "runtimes": ("ListAgentRuntimes", "agentRuntimes"),
    "runtime": ("GetAgentRuntime", ""),
    "endpoints": ("ListAgentRuntimeEndpoints", "runtimeEndpoints"),
    "gateways": ("ListGateways", "items"),
    "workload_identities": ("ListWorkloadIdentities", "workloadIdentities"),
}


async def aws_agentcore_inventory(
    view: str = "runtimes",
    runtime_id: str = "",
    region: str = "",
    max_items: int = 100,
) -> Any:
    """Read the account's Amazon Bedrock AgentCore: its agents and what they reach.

    Args:
        view: ``runtimes`` (each agent runtime: id, ARN, name, status, last
            update), ``runtime`` (one in detail: its execution role
            ``roleArn``, its ``networkConfiguration``, its authorizer and
            protocol when AWS gives them, its status and failure reason),
            ``endpoints`` (the endpoints of ``runtime_id``), ``gateways`` or
            ``workload_identities``.
        runtime_id: The agent runtime, for ``runtime`` and ``endpoints``.
        region: The AWS region to read (default: the runtime's region).
        max_items: How many items to read, 1 to 500 (default 100).

    Returns:
        ``{source, call, region, read_at, items, pages, truncated}`` (for
        ``runtime``, one item: the runtime as AWS describes it), or a
        sentence when the account is not connected, a parameter is wrong or
        AWS refused the read.
    """
    if view not in AGENTCORE_VIEWS:
        return f"{view!r} is not an AgentCore view: {', '.join(AGENTCORE_VIEWS)}."
    where, refused = _where(region)
    if refused:
        return refused
    operation, items_key = AGENTCORE_VIEWS[view]
    params: Dict[str, Any] = {}
    tokens: Optional[Tuple[str, str]] = ("nextToken", "nextToken")
    if view in ("runtime", "endpoints"):
        if not runtime_id.strip():
            return f"The {view} view reads one agent runtime: name it (`runtime_id`)."
        params["agentRuntimeId"] = runtime_id.strip()
    if view == "runtime":
        tokens = None
    else:
        params["maxResults"] = 100

    def work() -> Dict[str, Any]:
        answer = read(
            AGENTCORE,
            operation,
            params,
            items_key or "_",
            tokens,
            region=where or GLOBAL_REGION,
            max_items=_bounded(max_items),
        )
        if view == "runtime":
            # A Get answers one object: it is the one item.
            answer["items"] = [answer.pop("extra", {})]
        return answer

    return await _answer(work)


async def aws_cloudwatch(
    view: str = "alarms", region: str = "", max_items: int = 100
) -> Any:
    """Read the account's CloudWatch: its alarms, or the log groups of its AgentCore runtimes.

    Args:
        view: ``alarms`` (each metric alarm, its state and what it watches) or
            ``agentcore_log_groups`` (the log groups under
            ``/aws/bedrock-agentcore/``, with their retention and KMS key:
            none means kept forever, unencrypted by a key of yours).
        region: The AWS region to read (default: the runtime's region).
        max_items: How many items to read, 1 to 500 (default 100).

    Returns:
        ``{source, call, region, read_at, items, pages, truncated}``, or a
        sentence when the account is not connected, a parameter is wrong or
        AWS refused the read.
    """
    where, refused = _where(region)
    if refused:
        return refused
    if view == "alarms":
        return await _answer(
            lambda: read(
                CLOUDWATCH,
                "DescribeAlarms",
                {"MaxRecords": 100},
                "MetricAlarms",
                ("NextToken", "NextToken"),
                region=where or GLOBAL_REGION,
                max_items=_bounded(max_items),
            )
        )
    if view == "agentcore_log_groups":
        return await _answer(
            lambda: read(
                CLOUDWATCH_LOGS,
                "DescribeLogGroups",
                {"logGroupNamePrefix": AGENTCORE_LOG_GROUPS, "limit": 50},
                "logGroups",
                ("nextToken", "nextToken"),
                region=where or GLOBAL_REGION,
                max_items=_bounded(max_items),
            )
        )
    return f"{view!r} is not a CloudWatch view: alarms or agentcore_log_groups."


__all__ = [
    "READERS",
    "aws_agentcore_inventory",
    "aws_cloudwatch",
    "aws_iam",
    "aws_security_hub_findings",
    "egress_hosts",
]
