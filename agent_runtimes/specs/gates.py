# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.
"""
Gate Catalog.

Decision points: what happens on what the Guards found.
Guards check; Gates decide.

This file is AUTO-GENERATED from YAML specifications.
DO NOT EDIT MANUALLY - run 'make specs' to regenerate.
"""

from typing import Dict

from agent_runtimes.types import GateSpec

# ============================================================================
# Gate Definitions
# ============================================================================

CONFIGURATION_CHECK_GATE_0_0_1 = GateSpec.model_validate(
    {
        "id": "configuration-check",
        "version": "0.0.1",
        "name": "Configuration Check",
        "description": "Stops an Op before it starts when a Frame it requires is missing, a permission is not granted or a data source is not authorized.",
        "stage": "preflight",
        "guards": [
            "required-frame-guard:0.0.1",
            "permission-guard:0.0.1",
            "data-source-authorization-guard:0.0.1",
        ],
        "when": "frames_missing or permission_denied or unauthorized_source",
        "then": "stop_and_escalate",
        "otherwise": "proceed",
        "reviewers": ["op-owner"],
        "max_retries": 0,
        "enabled": True,
        "tags": ["preflight"],
        "icon": "git-branch",
        "emoji": "🚦",
        "signals": ["frames_missing", "permission_denied", "unauthorized_source"],
    }
)

CONSENSUS_DISAGREEMENT_REVIEW_GATE_0_0_1 = GateSpec.model_validate(
    {
        "id": "consensus-disagreement-review",
        "version": "0.0.1",
        "name": "Consensus Disagreement Review",
        "description": "Escalates to an expert when independent recomputations disagree on more than a quarter of the key figures.",
        "stage": "post_run",
        "guards": ["consensus-guard:0.0.1"],
        "when": "consensus_disagreement > 0.25",
        "then": "expert_review_required",
        "otherwise": "proceed",
        "reviewers": ["subject-matter-expert"],
        "max_retries": 0,
        "enabled": True,
        "tags": ["consensus"],
        "icon": "git-branch",
        "emoji": "🚦",
        "signals": ["consensus_disagreement"],
    }
)

LOW_CONFIDENCE_REVIEW_GATE_0_0_1 = GateSpec.model_validate(
    {
        "id": "low-confidence-review",
        "version": "0.0.1",
        "name": "Low Confidence Review",
        "description": "Routes the output to human review when the lowest confidence an agent reported is under 0.80. Low confidence is not a failure: it is where the autonomy granted to the Op ends.",
        "stage": "post_run",
        "guards": ["confidence-guard:0.0.1"],
        "when": "confidence < 0.80",
        "then": "human_review_required",
        "otherwise": "proceed",
        "reviewers": ["op-owner"],
        "max_retries": 0,
        "enabled": True,
        "tags": ["confidence", "human-in-the-loop"],
        "icon": "git-branch",
        "emoji": "🚦",
        "signals": ["confidence"],
    }
)

QUALITY_DRIFT_REVIEW_GATE_0_0_1 = GateSpec.model_validate(
    {
        "id": "quality-drift-review",
        "version": "0.0.1",
        "name": "Quality Drift Review",
        "description": "Puts the Op before an expert when more than one golden run in ten changed after an update, or when the Op missed its outcome goal over the review period.",
        "stage": "continuous",
        "guards": ["regression-guard:0.0.1", "outcome-guard:0.0.1"],
        "when": "regression_rate > 0.10 or outcome_met == false",
        "then": "expert_review_required",
        "otherwise": "proceed",
        "reviewers": ["op-owner", "subject-matter-expert"],
        "max_retries": 0,
        "enabled": True,
        "tags": ["drift", "outcome"],
        "icon": "git-branch",
        "emoji": "🚦",
        "signals": ["regression_rate", "outcome_met"],
    }
)

RELEASE_APPROVAL_GATE_0_0_1 = GateSpec.model_validate(
    {
        "id": "release-approval",
        "version": "0.0.1",
        "name": "Release Approval",
        "description": "Requires a person to approve the output before it is released to its audience, whatever the Guards found. The expert's review is recorded beside the approval.",
        "stage": "post_run",
        "guards": ["expert-sampling-guard:0.0.1"],
        "when": "always",
        "then": "human_approval_required",
        "otherwise": "stop",
        "reviewers": ["op-owner", "finance"],
        "max_retries": 0,
        "enabled": True,
        "tags": ["approval", "human-in-the-loop"],
        "icon": "git-branch",
        "emoji": "🚦",
        "signals": [],
    }
)

SENSITIVE_DATA_STOP_GATE_0_0_1 = GateSpec.model_validate(
    {
        "id": "sensitive-data-stop",
        "version": "0.0.1",
        "name": "Sensitive Data Stop",
        "description": "Stops the Op and tells the data protection officer when sensitive data is detected in what an agent is about to send out, or in the output.",
        "stage": "in_flight",
        "guards": ["sensitive-data-guard:0.0.1"],
        "when": "sensitive_data_detected",
        "then": "stop_and_escalate",
        "otherwise": "proceed",
        "reviewers": ["data-protection-officer"],
        "max_retries": 0,
        "enabled": True,
        "tags": ["privacy"],
        "icon": "git-branch",
        "emoji": "🚦",
        "signals": ["sensitive_data_detected"],
    }
)

TOOL_VIOLATION_RETRY_GATE_0_0_1 = GateSpec.model_validate(
    {
        "id": "tool-violation-retry",
        "version": "0.0.1",
        "name": "Tool Violation Retry",
        "description": "Sends a step back to its agent when it called a tool it does not declare or exceeded a tool limit; after the retries are used up the Op stops.",
        "stage": "in_flight",
        "guards": ["tool-use-policy-guard:0.0.1"],
        "when": "tool_violation",
        "then": "retry",
        "otherwise": "proceed",
        "reviewers": [],
        "max_retries": 2,
        "enabled": True,
        "tags": ["tools"],
        "icon": "git-branch",
        "emoji": "🚦",
        "signals": ["tool_violation"],
    }
)

UNSUPPORTED_CLAIMS_REVISION_GATE_0_0_1 = GateSpec.model_validate(
    {
        "id": "unsupported-claims-revision",
        "version": "0.0.1",
        "name": "Unsupported Claims Revision",
        "description": "Pauses the Op and asks for a revision when the output is not valid against its schema or carries a claim or a figure its sources do not support.",
        "stage": "post_run",
        "guards": ["schema-guard:0.0.1", "source-grounding-guard:0.0.1"],
        "when": "schema_valid == false or unsupported_claims > 0",
        "then": "pause",
        "otherwise": "proceed",
        "reviewers": [],
        "max_retries": 0,
        "enabled": True,
        "tags": ["evidence"],
        "icon": "git-branch",
        "emoji": "🚦",
        "signals": ["schema_valid", "unsupported_claims"],
    }
)


# ============================================================================
# Gate Catalog
# ============================================================================

GATE_CATALOGUE: Dict[str, GateSpec] = {
    "configuration-check": CONFIGURATION_CHECK_GATE_0_0_1,
    "consensus-disagreement-review": CONSENSUS_DISAGREEMENT_REVIEW_GATE_0_0_1,
    "low-confidence-review": LOW_CONFIDENCE_REVIEW_GATE_0_0_1,
    "quality-drift-review": QUALITY_DRIFT_REVIEW_GATE_0_0_1,
    "release-approval": RELEASE_APPROVAL_GATE_0_0_1,
    "sensitive-data-stop": SENSITIVE_DATA_STOP_GATE_0_0_1,
    "tool-violation-retry": TOOL_VIOLATION_RETRY_GATE_0_0_1,
    "unsupported-claims-revision": UNSUPPORTED_CLAIMS_REVISION_GATE_0_0_1,
}


def get_gate(gate_id: str) -> GateSpec | None:
    """A Gate, by `id` or `id:version`, or None."""
    found = GATE_CATALOGUE.get(gate_id)
    if found is not None:
        return found
    base, _, version = gate_id.rpartition(":")
    return GATE_CATALOGUE.get(base) if base and "." in version else None


def list_gates() -> list[GateSpec]:
    """Every Gate of the catalogue, resolved."""
    return list(GATE_CATALOGUE.values())
