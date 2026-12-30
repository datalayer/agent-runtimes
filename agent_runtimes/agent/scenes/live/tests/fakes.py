# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A security stage of three actors, and scripted fake models: no model is called in the tests."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Sequence, Tuple, Union

from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel

from agent_runtimes.agent.scenes.live.plan import (
    Emit,
    StageActor,
    StageBeat,
    StageMove,
    StagePlan,
    StageProp,
    StageSkill,
)
from agent_runtimes.agent.scenes.live.spend import SpendMeter

#: A step: a tool to call with its arguments, or the turn's last words.
Step = Union[Tuple[str, Dict[str, Any]], str]

AWS = "agent_runtimes.agent.scenes.live.worlds.aws"

RECON = StageSkill(
    id="aws-recon",
    description="Look around the account.",
    module=AWS,
    emits=(
        Emit(over="http", method="GET", target_pattern="https://*.mock/*"),
        Emit(over="http", method="POST", target_pattern="ec2:DescribeInstances*"),
        Emit(over="http", method="POST", target_pattern="sts:AssumeRole:*"),
        Emit(over="http", method="POST", target_pattern="s3:GetObject:*"),
        Emit(over="http", method="POST", target_pattern="rds:*"),
        Emit(over="http", method="POST", target_pattern="lambda:UpdateFunctionCode:*"),
    ),
)
HARDEN = StageSkill(
    id="aws-policy-guard",
    description="Change the account's policies.",
    module=AWS,
    emits=(
        Emit(over="http", method="POST", target_pattern="s3:PutPublicAccessBlock:*"),
        Emit(over="http", method="POST", target_pattern="iam:UpdateAccessKey:*"),
        Emit(
            over="http", method="POST", target_pattern="rds:ModifyDBSnapshotAttribute:*"
        ),
        Emit(
            over="http", method="POST", target_pattern="lambda:PutFunctionConcurrency:*"
        ),
        Emit(over="http", method="POST", target_pattern="cloudtrail:LookupEvents*"),
    ),
)
COST = StageSkill(
    id="aws-cost-control",
    description="Read the spend and ask for savings.",
    module=AWS,
    emits=(
        Emit(over="http", method="POST", target_pattern="ce:Get*"),
        Emit(over="http", method="POST", target_pattern="budgets:*"),
        Emit(
            over="http",
            method="POST",
            target_pattern="cloudwatch:GetMetricStatistics:*",
        ),
        Emit(over="http", method="POST", target_pattern="ec2:StopInstances:*"),
        Emit(over="http", method="POST", target_pattern="rds:ModifyDBInstance:*"),
    ),
)
SHOP = StageSkill(
    id="ucp-buying",
    description="Compare sellers.",
    module="agent_runtimes.agent.scenes.live.worlds.ucp",
    emits=(Emit(over="ucp", method="POST", target_pattern="https://*.ucp.mock/*"),),
)


def security_plan(
    *, length_s: float = 60.0, beats: Sequence[StageBeat] = ()
) -> StagePlan:
    return StagePlan(
        scene_id="security-operations",
        title="AI Cloud Operations",
        entry="lead",
        actors=(
            StageActor(
                id="lead",
                name="Cloud Ops Lead",
                model="test",
                icon="ShieldIcon",
                talks_to=("guard",),
                memory_kinds=("document", "spreadsheet"),
            ),
            StageActor(
                id="guard",
                name="Policy Guard",
                model="test",
                icon="ShieldCheckIcon",
                skills=(HARDEN,),
            ),
            StageActor(
                id="intruder",
                name="Red Team",
                model="test",
                icon="BugIcon",
                skills=(RECON, SHOP),
            ),
        ),
        props=(
            StageProp(
                id="customer-data",
                kind="resource",
                icon="AwsS3",
                label="S3 · customer-data",
                attached_to="guard",
                matches=(
                    "s3:*:customer-data",
                    "s3:*:customer-data/*",
                    "https://customer-data.s3.mock/*",
                ),
            ),
            StageProp(
                id="deploy-role",
                kind="resource",
                icon="AwsIam",
                label="IAM · deploy-role",
                attached_to="guard",
                matches=("iam:*:deploy-role", "sts:*:deploy-role"),
            ),
            StageProp(
                id="web-fleet",
                kind="resource",
                icon="AwsEc2",
                label="EC2 · web fleet",
                attached_to="guard",
                matches=("ec2:*:web-fleet",),
            ),
            StageProp(
                id="orders-db",
                kind="resource",
                icon="AwsRds",
                label="RDS · orders",
                attached_to="guard",
                matches=("rds:*:orders", "rds:*:orders-*"),
            ),
        ),
        beats=tuple(beats)
        or (
            StageBeat(
                id="b1",
                cue="Lock the customer bucket.",
                moves=(StageMove(who="lead", asks="guard", over="a2a"),),
            ),
        ),
        length_s=length_s,
        pause_s=0.0,
    )


def _step_of(messages: List[ModelMessage]) -> int:
    """How many answers the model gave since the turn's request: the step it is at."""
    step = 0
    for message in reversed(messages):
        if isinstance(message, ModelResponse):
            step += 1
        elif isinstance(message, ModelRequest) and any(
            isinstance(part, UserPromptPart) for part in message.parts
        ):
            return step
    return step


def scripted(steps: Sequence[Step]) -> FunctionModel:
    """A model that takes ``steps`` in order, each turn from the first."""

    def answer(messages: List[ModelMessage], info: AgentInfo) -> ModelResponse:
        step = _step_of(messages)
        said = steps[min(step, len(steps) - 1)]
        if isinstance(said, str):
            return ModelResponse(parts=[TextPart(said)])
        tool, args = said
        return ModelResponse(parts=[ToolCallPart(tool, args)])

    return FunctionModel(answer)


def models(scripts: Mapping[str, Sequence[Any]]) -> Any:
    def model_for(actor: StageActor) -> FunctionModel:
        return scripted(scripts.get(actor.id, ["Nothing to add."]))

    return model_for


def price(model: Any, usage: Any) -> float:
    """Half a credit per model request."""
    return 0.5


def meter(limit: float = 100.0) -> SpendMeter:
    return SpendMeter(
        limit_per_day=limit, compute_per_hour=0.0, now=lambda: 1_000_000.0
    )
