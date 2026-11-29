# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Personal Agent Protocol capabilities: a personal agent and a company, with model-safe result boundaries."""

from .capability import (
    PoppyAgentIdentitySummary,
    PoppyAnswer,
    PoppyCapabilityError,
    PoppyCompanySummary,
    PoppyConfirmSummary,
    PoppyOperationSummary,
    PoppyPersonalAgentCapability,
    PoppySignInSummary,
    company_domain,
)
from .company import A2AApplication, PoppyCompanyCapability

__all__ = [
    "A2AApplication",
    "PoppyCompanyCapability",
    "PoppyAgentIdentitySummary",
    "PoppyAnswer",
    "PoppyCapabilityError",
    "PoppyCompanySummary",
    "PoppyConfirmSummary",
    "PoppyOperationSummary",
    "PoppyPersonalAgentCapability",
    "PoppySignInSummary",
    "company_domain",
]
