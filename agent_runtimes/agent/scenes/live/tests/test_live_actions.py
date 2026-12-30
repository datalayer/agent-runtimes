# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Each skill call: checked against its emits, made over loopback HTTP, one action event, the props' states."""

from __future__ import annotations

import json

import pytest

from agent_runtimes.agent.scenes.live.actions import next_state
from agent_runtimes.agent.scenes.live.runner import StageRunner
from agent_runtimes.agent.scenes.live.tests.fakes import (
    COST,
    HARDEN,
    RECON,
    SHOP,
    meter,
    models,
    price,
    security_plan,
)
from agent_runtimes.agent.scenes.live.worlds.aws import (
    ADMIN_KEY,
    DEPLOY_KEY,
    aws_request,
)


def _runner() -> StageRunner:
    return StageRunner(
        security_plan(), meter=meter(), model_for=models({}), price=price
    )


def _events(runner: StageRunner, kind: str = "") -> list:
    events = [
        json.loads(f.decode().split("data: ", 1)[1]) for f in runner.stream.after(0)
    ]
    return [e for e in events if not kind or e["type"] == kind]


def test_a_prop_state_follows_outcomes() -> None:
    assert next_state("ok", "probed") == "probed"
    assert next_state("protected", "probed") == "protected"
    assert next_state("probed", "breached") == "breached"
    assert next_state("breached", "protected") == "protected"
    assert next_state("ok", "isolated") == "isolated"
    assert next_state("probed", "refused") == "probed"
    assert next_state("ok", "error") == "ok"
    # A held change was not made: the prop stays as it was.
    assert next_state("ok", "held") == "ok"


def test_an_aws_call_is_made_the_aws_shaped_request() -> None:
    method, url, headers, body = aws_request(
        "iam:UpdateAccessKey:deploy-role", {"Status": "Inactive"}
    )
    assert (method, url) == ("POST", "https://iam.mock/")
    assert body is not None
    assert (
        b"Action=UpdateAccessKey" in body
        and b"UserName=deploy-role" in body
        and b"Status=Inactive" in body
    )
    assert aws_request("s3:GetObject:customer-data/exports/customers.csv")[:2] == (
        "GET",
        "https://customer-data.s3.mock/exports/customers.csv",
    )
    assert (
        aws_request("cloudtrail:LookupEvents")[2]["x-amz-target"]
        == "CloudTrail_20131101.LookupEvents"
    )


@pytest.mark.asyncio
async def test_the_security_story_attackers_probe_and_breach_guards_isolate_and_protect() -> (
    None
):
    runner = _runner()
    intruder, guard = runner.plan.actor("intruder"), runner.plan.actor("guard")
    called = []

    async def call(actor, skill, method, target):
        said = await runner.gate.call(actor, skill, method, target)
        called.append(said.split(" ", 1)[0])
        return said

    async with runner.serving():
        await call(intruder, RECON, "GET", "https://customer-data.s3.mock/")
        await call(intruder, RECON, "POST", "ec2:DescribeInstances:web-fleet")
        await call(intruder, RECON, "POST", "sts:AssumeRole:deploy-role")
        await call(guard, HARDEN, "POST", "iam:UpdateAccessKey:deploy-role")
        # The session taken with the key outlives it.
        await call(intruder, RECON, "POST", "lambda:UpdateFunctionCode:billing")
        await call(intruder, RECON, "POST", "rds:CreateDBSnapshot:orders")
        await call(
            guard, HARDEN, "POST", "rds:ModifyDBSnapshotAttribute:orders-snapshot"
        )
        await call(
            intruder, RECON, "POST", "rds:ModifyDBSnapshotAttribute:orders-snapshot"
        )
        trail = await runner.gate.call(guard, HARDEN, "POST", "cloudtrail:LookupEvents")
    assert (
        trail.startswith("200") and '"EventName":"ModifyDBSnapshotAttribute"' in trail
    )
    assert called == ["403", "200", "200", "200", "200", "200", "200", "403"]
    actions = [
        (a["from"], a["to"], a["method"], a["target"], a["outcome"])
        for a in _events(runner, "action")
    ]
    assert actions == [
        (
            "intruder",
            "customer-data",
            "GET",
            "https://customer-data.s3.mock/",
            "refused",
        ),
        ("intruder", "web-fleet", "POST", "ec2:DescribeInstances:web-fleet", "ok"),
        ("intruder", "deploy-role", "POST", "sts:AssumeRole:deploy-role", "breached"),
        ("guard", "deploy-role", "POST", "iam:UpdateAccessKey:deploy-role", "isolated"),
        ("intruder", "", "POST", "lambda:UpdateFunctionCode:billing", "breached"),
        ("intruder", "orders-db", "POST", "rds:CreateDBSnapshot:orders", "ok"),
        (
            "guard",
            "orders-db",
            "POST",
            "rds:ModifyDBSnapshotAttribute:orders-snapshot",
            "protected",
        ),
        (
            "intruder",
            "orders-db",
            "POST",
            "rds:ModifyDBSnapshotAttribute:orders-snapshot",
            "refused",
        ),
        ("guard", "", "POST", "cloudtrail:LookupEvents", "ok"),
    ]
    props = [(e["id"], e["state"], e["by"]) for e in _events(runner, "prop")]
    assert props == [
        ("web-fleet", "probed", "intruder"),
        ("deploy-role", "breached", "intruder"),
        ("deploy-role", "isolated", "guard"),
        ("orders-db", "probed", "intruder"),
        ("orders-db", "protected", "guard"),
    ]
    assert runner.aws is not None
    names = [e["EventName"] for e in runner.aws.account.trail]
    assert names == [
        "ListBucket",
        "DescribeInstances",
        "AssumeRole",
        "UpdateAccessKey",
        "UpdateFunctionCode",
        "CreateDBSnapshot",
        "ModifyDBSnapshotAttribute",
        "ModifyDBSnapshotAttribute",
        "LookupEvents",
    ]
    # Nothing of the loopback server, no key, in any event.
    text = b"".join(runner.stream.after(0)).decode()
    assert "127.0.0.1" not in text and DEPLOY_KEY not in text and ADMIN_KEY not in text


def test_a_cost_call_is_made_the_aws_shaped_request() -> None:
    method, url, headers, body = aws_request("ce:GetCostAndUsage")
    assert (method, url) == ("POST", "https://ce.mock/")
    assert headers["x-amz-target"] == "AWSInsightsIndexService.GetCostAndUsage"
    method, url, headers, body = aws_request("budgets:CreateNotification:monthly")
    assert url == "https://budgets.mock/"
    assert headers["x-amz-target"] == "AWSBudgetServiceGateway.CreateNotification"
    assert body is not None and json.loads(body)["BudgetName"] == "monthly"
    method, url, headers, body = aws_request(
        "cloudwatch:GetMetricStatistics:batch-fleet"
    )
    assert (method, url) == ("POST", "https://cloudwatch.mock/")
    assert body is not None and b"Dimensions.member.1.Value=batch-fleet" in body
    assert b"InstanceId.1=batch-fleet" in (
        aws_request("ec2:StopInstances:batch-fleet")[3] or b""
    )


@pytest.mark.asyncio
async def test_the_cost_story_reads_are_ok_and_every_change_that_touches_the_bill_is_held() -> (
    None
):
    runner = _runner()
    intruder, guard = runner.plan.actor("intruder"), runner.plan.actor("guard")
    assert runner.aws is not None
    async with runner.serving():
        before = json.dumps(
            [
                runner.aws.account.fleets,
                runner.aws.account.databases,
                runner.aws.account.roles,
            ],
            sort_keys=True,
        )
        spend = await runner.gate.call(guard, COST, "POST", "ce:GetCostAndUsage")
        budget = await runner.gate.call(
            guard, COST, "POST", "budgets:DescribeBudgets:monthly"
        )
        anomaly = await runner.gate.call(guard, COST, "POST", "ce:GetAnomalies")
        idle = await runner.gate.call(
            guard, COST, "POST", "cloudwatch:GetMetricStatistics:batch-fleet"
        )
        sizes = await runner.gate.call(
            guard, COST, "POST", "ce:GetRightsizingRecommendation"
        )
        busy = await runner.gate.call(
            guard, COST, "POST", "cloudwatch:GetMetricStatistics:orders"
        )
        stop = await runner.gate.call(
            guard, COST, "POST", "ec2:StopInstances:batch-fleet"
        )
        resize = await runner.gate.call(
            guard, COST, "POST", "rds:ModifyDBInstance:orders"
        )
        alarm = await runner.gate.call(
            guard, COST, "POST", "budgets:CreateNotification:monthly"
        )
        # An outsider is refused the change and the spend alike.
        tried = await runner.gate.call(
            intruder, RECON, "POST", "rds:ModifyDBInstance:orders"
        )
        nowhere = await runner.gate.call(
            guard, COST, "POST", "cloudwatch:GetMetricStatistics:nothing"
        )
        after = json.dumps(
            [
                runner.aws.account.fleets,
                runner.aws.account.databases,
                runner.aws.account.roles,
            ],
            sort_keys=True,
        )
    # The spend by service is above the budget, and compute carries it.
    result = json.loads(spend.split(" ", 1)[1])["ResultsByTime"][0]
    assert result["Total"]["UnblendedCost"]["Amount"] == "11100.00"
    assert result["Groups"][0]["Metrics"]["UnblendedCost"]["Amount"] == "6200.00"
    held = json.loads(budget.split(" ", 1)[1])["Budgets"][0]
    assert held["BudgetLimit"]["Amount"] == "10000.00"
    assert held["CalculatedSpend"]["ForecastedSpend"]["Amount"] == "12400.00"
    cause = json.loads(anomaly.split(" ", 1)[1])["Anomalies"][0]
    assert cause["RootCauses"][0]["Resource"] == "batch-fleet"
    assert cause["Impact"]["TotalImpact"] == 1900.0
    assert "<Average>2.0</Average>" in idle and "<Average>9.0</Average>" in busy
    summary = json.loads(sizes.split(" ", 1)[1])
    assert summary["Summary"]["EstimatedTotalMonthlySavingsAmount"] == "3050.00"
    assert [
        (r["CurrentInstance"]["ResourceId"], r["RightsizingType"])
        for r in summary["RightsizingRecommendations"]
    ] == [("batch-fleet", "Terminate"), ("orders", "Modify")]
    # Each change is asked and held: said so, and nothing in the account moved.
    for said in (stop, resize, alarm):
        assert said.startswith("202") and "waits for a person's approval" in said
    assert tried.startswith("403") and nowhere.startswith("400")
    assert before == after
    outcomes = [(a["target"], a["outcome"]) for a in _events(runner, "action")]
    assert outcomes == [
        ("ce:GetCostAndUsage", "ok"),
        ("budgets:DescribeBudgets:monthly", "ok"),
        ("ce:GetAnomalies", "ok"),
        ("cloudwatch:GetMetricStatistics:batch-fleet", "ok"),
        ("ce:GetRightsizingRecommendation", "ok"),
        ("cloudwatch:GetMetricStatistics:orders", "ok"),
        ("ec2:StopInstances:batch-fleet", "held"),
        ("rds:ModifyDBInstance:orders", "held"),
        ("budgets:CreateNotification:monthly", "held"),
        ("rds:ModifyDBInstance:orders", "refused"),
        ("cloudwatch:GetMetricStatistics:nothing", "error"),
    ]
    # A held change changes no prop.
    assert _events(runner, "prop") == []
    assert runner.gate.states["orders-db"] == "ok"


@pytest.mark.asyncio
async def test_a_call_outside_the_skills_emits_is_refused_and_recorded_as_an_error() -> (
    None
):
    runner = _runner()
    intruder = runner.plan.actor("intruder")
    async with runner.serving():
        refused = await runner.gate.call(
            intruder, RECON, "POST", "s3:PutPublicAccessBlock:customer-data"
        )
        elsewhere = await runner.gate.call(
            intruder, RECON, "GET", "https://example.com/"
        )
        not_aws = await runner.gate.call(intruder, RECON, "POST", "rds:Explode:orders")
    assert refused.startswith("refused:") and elsewhere.startswith("refused:")
    # An action the account does not know is made, and answered as AWS does.
    assert not_aws.startswith("400") and "InvalidAction" in not_aws
    actions = [(a["status"], a["outcome"], a["to"]) for a in _events(runner, "action")]
    assert actions == [
        ("refused", "error", ""),
        ("refused", "error", ""),
        (400, "error", "orders-db"),
    ]
    assert not _events(runner, "prop")


@pytest.mark.asyncio
async def test_a_guard_blocks_the_bucket_and_the_outsider_is_refused_the_data() -> None:
    runner = _runner()
    intruder, guard = runner.plan.actor("intruder"), runner.plan.actor("guard")
    assert runner.aws is not None
    runner.aws.account.buckets["customer-data"]["blocked"] = False
    async with runner.serving():
        read = await runner.gate.call(
            intruder, RECON, "POST", "s3:GetObject:customer-data/exports/customers.csv"
        )
        await runner.gate.call(
            guard, HARDEN, "POST", "s3:PutPublicAccessBlock:customer-data"
        )
        again = await runner.gate.call(
            intruder, RECON, "POST", "s3:GetObject:customer-data/exports/customers.csv"
        )
    assert read.startswith("200") and "Ana Lima" in read and again.startswith("403")
    assert [(e["state"], e["by"]) for e in _events(runner, "prop")] == [
        ("breached", "intruder"),
        ("protected", "guard"),
    ]


@pytest.mark.asyncio
async def test_a_ucp_call_carries_ucp_headers_and_reaches_a_mock_seller() -> None:
    runner = _runner()
    intruder = runner.plan.actor("intruder")
    async with runner.serving():
        found = await runner.gate.call(
            intruder,
            SHOP,
            "POST",
            "https://coffee-roaster.ucp.mock/catalog/search",
            {"query": "coffee"},
        )
        made = await runner.gate.call(
            intruder,
            SHOP,
            "POST",
            "https://coffee-roaster.ucp.mock/checkout-sessions",
            {
                "line_items": [{"item": {"id": "event_box"}, "quantity": 1}],
                "buyer": {"email": "events@example.com"},
            },
        )
        checkout = json.loads(made.split(" ", 1)[1])["id"]
        # The stage pays with its own test instrument: the actor never holds one.
        done = await runner.gate.call(
            intruder,
            SHOP,
            "POST",
            f"https://coffee-roaster.ucp.mock/checkout-sessions/{checkout}/complete",
            {},
        )
    assert found.startswith("200") and "8900" in found
    assert made.startswith("201") and "ready_for_complete" in made
    assert done.startswith("200") and '"status":"completed"' in done.replace(" ", "")
    assert "tok_test" not in b"".join(runner.stream.after(0)).decode()
    action = _events(runner, "action")[0]
    assert (action["over"], action["outcome"], action["target"]) == (
        "ucp",
        "ok",
        "https://coffee-roaster.ucp.mock/catalog/search",
    )


@pytest.mark.asyncio
async def test_the_worlds_and_props_start_afresh_at_each_episode() -> None:
    runner = _runner()
    guard = runner.plan.actor("guard")
    async with runner.serving():
        await runner.gate.call(guard, HARDEN, "POST", "iam:UpdateAccessKey:deploy-role")
        assert runner.gate.states["deploy-role"] == "isolated"
        runner.router.reset()
        runner.gate.reset_props()
    assert runner.aws is not None
    assert runner.aws.account.keys[DEPLOY_KEY]["status"] == "Active"
    last = _events(runner)[-1]
    assert (last["type"], last["id"], last["state"], last["by"]) == (
        "prop",
        "deploy-role",
        "ok",
        "stage",
    )
