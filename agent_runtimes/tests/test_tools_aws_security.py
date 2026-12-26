# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The AWS security readers: the same read role as Clouder's, every call a
read, paginated, answered in the evidence shape; AWS stubbed, never called.
"""

from __future__ import annotations

import asyncio
import datetime as dt
from typing import Any, Dict, List

import boto3
import pytest
from botocore.stub import Stubber

from agent_runtimes.tools import aws_account, aws_security

ROLE = "arn:aws:iam::123456789012:role/datalayer-security-read"
EXTERNAL = "org-external-id-0123456789"


@pytest.fixture(autouse=True)
def _connected(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv(aws_account.ROLE_ARN_ENV, ROLE)
    monkeypatch.setenv(aws_account.EXTERNAL_ID_ENV, EXTERNAL)
    monkeypatch.setenv("AWS_REGION", "eu-west-1")
    aws_account.forget_credentials()
    yield
    aws_account.forget_credentials()


class _Stubs:
    """Real botocore clients with fake credentials, each behind a Stubber."""

    def __init__(self) -> None:
        self.stubbers: Dict[str, Stubber] = {}
        self.clients: Dict[str, Any] = {}
        self.made: List[Dict[str, Any]] = []

    def client(self, service: str, region: str = "eu-west-1") -> Stubber:
        if service not in self.clients:
            client = boto3.client(
                service,
                region_name=region,
                aws_access_key_id="fake",
                aws_secret_access_key="fake",
            )
            self.clients[service] = client
            self.stubbers[service] = Stubber(client)
            self.stubbers[service].activate()
        return self.stubbers[service]

    def factory(self, service: str, region: str, **credentials: Any) -> Any:
        self.made.append({"service": service, "region": region, **credentials})
        self.client(service, region)
        return self.clients[service]

    def done(self) -> None:
        for stubber in self.stubbers.values():
            stubber.assert_no_pending_responses()


@pytest.fixture
def stubs(monkeypatch: pytest.MonkeyPatch) -> _Stubs:
    stubs = _Stubs()
    stubs.client("sts").add_response(
        "assume_role",
        {
            "Credentials": {
                "AccessKeyId": "ASIAREADONLYEXAMPLE",
                "SecretAccessKey": "secret-example",
                "SessionToken": "session-token-example",
                "Expiration": dt.datetime.now(dt.timezone.utc)
                + dt.timedelta(minutes=15),
            }
        },
        {
            "RoleArn": ROLE,
            "RoleSessionName": aws_account.SESSION_NAME,
            "ExternalId": EXTERNAL,
            "DurationSeconds": aws_account.SESSION_SECONDS,
        },
    )
    monkeypatch.setattr(aws_account, "_boto_client", stubs.factory)
    return stubs


def test_every_security_reader_declares_reads_only() -> None:
    for reader in aws_security.READERS:
        assert reader.operations
        assert all(aws_account.READ_OPERATION.match(op) for op in reader.operations)


def test_not_connected_reads_nothing_and_says_so(
    monkeypatch: pytest.MonkeyPatch, stubs: _Stubs
) -> None:
    monkeypatch.delenv(aws_account.ROLE_ARN_ENV)
    answer = asyncio.run(aws_security.aws_security_hub_findings())
    assert isinstance(answer, str) and "not connected" in answer
    assert stubs.made == []


def test_security_hub_reads_the_open_findings_with_the_read_role(stubs: _Stubs) -> None:
    hub = stubs.client("securityhub")
    finding = {
        "SchemaVersion": "2018-10-08",
        "Id": "f-1",
        "ProductArn": "arn:aws:securityhub:eu-west-1::product/aws/securityhub",
        "GeneratorId": "aws-foundational-security-best-practices/v/1.0.0/IAM.1",
        "AwsAccountId": "123456789012",
        "CreatedAt": "2026-12-01T00:00:00Z",
        "UpdatedAt": "2026-12-01T00:00:00Z",
        "Title": "IAM policies should not allow full administrative privileges",
        "Description": "A role allows *:*.",
        "Resources": [
            {"Type": "AwsIamRole", "Id": "arn:aws:iam::123456789012:role/agent"}
        ],
        "Severity": {"Label": "HIGH"},
    }
    filters = {
        "RecordState": [{"Value": "ACTIVE", "Comparison": "EQUALS"}],
        "WorkflowStatus": [
            {"Value": "NEW", "Comparison": "EQUALS"},
            {"Value": "NOTIFIED", "Comparison": "EQUALS"},
        ],
        "SeverityLabel": [
            {"Value": "CRITICAL", "Comparison": "EQUALS"},
            {"Value": "HIGH", "Comparison": "EQUALS"},
        ],
    }
    hub.add_response(
        "get_findings",
        {"Findings": [finding], "NextToken": "page2"},
        {"Filters": filters, "MaxResults": 100},
    )
    hub.add_response(
        "get_findings",
        {"Findings": [{**finding, "Id": "f-2"}]},
        {"Filters": filters, "MaxResults": 100, "NextToken": "page2"},
    )
    answer = asyncio.run(aws_security.aws_security_hub_findings())
    assert answer["source"] == "security-hub" and answer["call"] == "GetFindings"
    assert [item["Id"] for item in answer["items"]] == ["f-1", "f-2"]
    assert answer["pages"] == 2 and answer["truncated"] is False
    assert answer["region"] == "eu-west-1"
    # Read with the assumed role's credentials, never the runtime's own.
    hub_made = [made for made in stubs.made if made["service"] == "securityhub"]
    assert hub_made[0]["aws_access_key_id"] == "ASIAREADONLYEXAMPLE"
    stubs.done()


def test_security_hub_refuses_an_unknown_severity(stubs: _Stubs) -> None:
    answer = asyncio.run(aws_security.aws_security_hub_findings(severities="URGENT"))
    assert "URGENT is not a severity" in answer and stubs.made == []


def test_iam_summary_and_one_roles_policies(stubs: _Stubs) -> None:
    iam = stubs.client("iam")
    iam.add_response(
        "get_account_summary", {"SummaryMap": {"AccountMFAEnabled": 0, "Roles": 12}}, {}
    )
    iam.add_response(
        "list_attached_role_policies",
        {
            "AttachedPolicies": [
                {
                    "PolicyName": "AdministratorAccess",
                    "PolicyArn": "arn:aws:iam::aws:policy/AdministratorAccess",
                }
            ],
            "IsTruncated": False,
        },
        {"RoleName": "agent"},
    )
    summary = asyncio.run(aws_security.aws_iam("summary"))
    assert summary["items"] == [{"AccountMFAEnabled": 0, "Roles": 12}]
    policies = asyncio.run(aws_security.aws_iam("role_policies", role_name="agent"))
    assert policies["items"][0]["PolicyName"] == "AdministratorAccess"
    assert asyncio.run(aws_security.aws_iam("role_policies")).startswith(
        "The role_policies view reads one role"
    )
    stubs.done()


def test_agentcore_inventory_lists_then_describes_a_runtime(stubs: _Stubs) -> None:
    control = stubs.client("bedrock-agentcore-control")
    created = dt.datetime(2026, 12, 1, tzinfo=dt.timezone.utc)
    control.add_response(
        "list_agent_runtimes",
        {
            "agentRuntimes": [
                {
                    "agentRuntimeArn": "arn:aws:bedrock-agentcore:eu-west-1:123456789012:runtime/support-AbCdEfGhIj",
                    "agentRuntimeId": "support-AbCdEfGhIj",
                    "agentRuntimeVersion": "1",
                    "agentRuntimeName": "support",
                    "description": "Support agent",
                    "lastUpdatedAt": created,
                    "status": "READY",
                }
            ]
        },
        {"maxResults": 100},
    )
    control.add_response(
        "get_agent_runtime",
        {
            "agentRuntimeArn": "arn:aws:bedrock-agentcore:eu-west-1:123456789012:runtime/support-AbCdEfGhIj",
            "agentRuntimeName": "support",
            "agentRuntimeId": "support-AbCdEfGhIj",
            "agentRuntimeVersion": "1",
            "createdAt": created,
            "lastUpdatedAt": created,
            "roleArn": "arn:aws:iam::123456789012:role/support-execution",
            "networkConfiguration": {"networkMode": "PUBLIC"},
            "status": "READY",
            "lifecycleConfiguration": {
                "idleRuntimeSessionTimeout": 900,
                "maxLifetime": 28800,
            },
        },
        {"agentRuntimeId": "support-AbCdEfGhIj"},
    )
    listed = asyncio.run(aws_security.aws_agentcore_inventory())
    assert [item["agentRuntimeName"] for item in listed["items"]] == ["support"]
    one = asyncio.run(
        aws_security.aws_agentcore_inventory("runtime", runtime_id="support-AbCdEfGhIj")
    )
    assert one["call"] == "GetAgentRuntime" and len(one["items"]) == 1
    assert one["items"][0]["roleArn"].endswith("role/support-execution")
    assert one["items"][0]["networkConfiguration"] == {"networkMode": "PUBLIC"}
    stubs.done()


def test_cloudwatch_reads_the_agentcore_log_groups(stubs: _Stubs) -> None:
    logs = stubs.client("logs")
    logs.add_response(
        "describe_log_groups",
        {
            "logGroups": [
                {
                    "logGroupName": "/aws/bedrock-agentcore/runtimes/support-AbCdEfGhIj-DEFAULT"
                }
            ]
        },
        {"logGroupNamePrefix": "/aws/bedrock-agentcore/", "limit": 50},
    )
    answer = asyncio.run(aws_security.aws_cloudwatch("agentcore_log_groups"))
    assert (
        answer["source"] == "cloudwatch-logs"
        and "retentionInDays" not in answer["items"][0]
    )
    assert "is not a CloudWatch view" in asyncio.run(
        aws_security.aws_cloudwatch("dashboards")
    )
    stubs.done()


def test_a_region_outside_the_egress_is_refused_before_reading(stubs: _Stubs) -> None:
    answer = asyncio.run(aws_security.aws_agentcore_inventory(region="me-central-1"))
    assert "not a region this agent reads" in answer and stubs.made == []


def test_every_endpoint_boto3_calls_is_in_the_egress() -> None:
    allowed = {entry.rsplit(":", 1)[0] for entry in aws_security.egress_hosts()}
    calls = [("iam", aws_account.GLOBAL_REGION)]
    for region in aws_account.ACCOUNT_REGIONS:
        calls += [
            ("sts", region),
            ("securityhub", region),
            ("bedrock-agentcore-control", region),
            ("cloudwatch", region),
            ("logs", region),
        ]
    for service, region in calls:
        client = boto3.client(
            service,
            region_name=region,
            aws_access_key_id="fake",
            aws_secret_access_key="fake",
        )
        host = client.meta.endpoint_url.removeprefix("https://")
        assert host in allowed, (service, region, host)


def test_the_agentspec_egress_is_what_the_tools_reach() -> None:
    from agent_runtimes.specs.agents import get_agent_spec

    spec = get_agent_spec("security-auditor")
    assert spec is not None and spec.policy is not None
    platform = ["run1.datalayer.run:443", "core1.datalayer.run:443"]
    tokenizer = ["openaipublic.blob.core.windows.net:443"]
    assert (
        list(spec.policy["shield"]["egress"])
        == aws_security.egress_hosts() + platform + tokenizer
    )
