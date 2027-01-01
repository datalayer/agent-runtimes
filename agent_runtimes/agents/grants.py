# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""*Do it if I asked*, decided from what the person approved in advance.

A rule that says *Do it if I asked* acts only on what the person approved
before — *send replies to my team, until Friday* — and asks otherwise. Never
from a model's reading of the conversation: from an approval the person gave,
can read back and can revoke, kept by IAM as a task grant of theirs whose one
detail is `datalayer_approval` (an agent, an action, to whom, until
when, their words).

**What covers a call** is the Shield's to say (`agent_shield.rules.advance`).

**Where they are read.** At the tool call, from IAM
(`GET /api/iam/v1/oauth/task-grants/approvals/standing?agentspec_uid=`), with the
token the agent acts with (`record.token_for`): a deployment's
principal's — IAM answers its owner's, for its own agent only — else
the person's whose Preview it is. Answers are kept `TTL_SECONDS`, so a revoke
is honoured within that window. One that cannot be read is no approval: the
person is asked, and the record says why.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Mapping, Optional, Tuple

from agent_shield.rules import RuleDecision
from agent_shield.rules.advance import AdvanceApproval, covering

logger = logging.getLogger(__name__)

#: How long the approvals read from IAM are kept: a revoke is honoured within it.
TTL_SECONDS = 10.0

#: What the capability asks before it asks the person: the approval covering a call, if any.
Granted = Callable[
    [str, Mapping[str, Any], RuleDecision], Awaitable[Optional[AdvanceApproval]]
]

#: How the standing approvals are read: the agent, the deployment; the approvals out.
Read = Callable[[str, str], Awaitable[List[Dict[str, Any]]]]


class ApprovalsNotRead(RuntimeError):
    """The approvals could not be read, and why, in a sentence."""


async def read_from_iam(
    agentspec_uid: str, deployment_uid: str
) -> List[Dict[str, Any]]:
    """The standing approvals of an agent, from IAM, with the token it acts with."""
    import httpx
    from datalayer_core.utils.urls import DatalayerURLs

    from agent_runtimes.agents.record import token_for

    token, refusal = token_for(deployment_uid)
    if not token:
        raise ApprovalsNotRead(f"Its approvals could not be read: {refusal}")
    url = getattr(DatalayerURLs.from_environment(), "iam_url", "") or ""
    if not url:
        raise ApprovalsNotRead(
            "Its approvals could not be read: no IAM to read them from."
        )
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.get(
            f"{url.rstrip('/')}/api/iam/v1/oauth/task-grants/approvals/standing",
            params={"agentspec_uid": agentspec_uid},
            headers={"Authorization": f"Bearer {token}"},
        )
    if response.status_code >= 300:
        raise ApprovalsNotRead(
            f"Its approvals could not be read: IAM answered {response.status_code}."
        )
    return list(response.json().get("approvals") or [])


@dataclass
class StandingApprovals:
    """The approvals given in advance for one agent, read at the tool call."""

    agentspec_uid: str
    deployment_uid: str = ""
    read: Read = read_from_iam
    #: Told why, when they could not be read: the person is asked instead.
    unread: Optional[Callable[[str], None]] = None
    _kept: Tuple[float, List[AdvanceApproval]] = field(
        default=(0.0, []), init=False, repr=False
    )

    async def approvals(self) -> List[AdvanceApproval]:
        """The standing ones, read again after `TTL_SECONDS`."""
        moment = time.monotonic()
        if self._kept[0] and moment - self._kept[0] <= TTL_SECONDS:
            return self._kept[1]
        try:
            found = [
                # IAM names the agent by its `agentspec_uid`.
                AdvanceApproval.of({**raw, "agent": raw.get("agentspec_uid")})
                for raw in await self.read(self.agentspec_uid, self.deployment_uid)
            ]
        except Exception as error:  # noqa: BLE001 - no approval: the person is asked
            logger.warning("Approvals of %s not read: %s", self.agentspec_uid, error)
            if self.unread is not None:
                self.unread(str(error))
            return []
        self._kept = (moment, found)
        return found

    async def granted(
        self, tool_name: str, arguments: Mapping[str, Any], decision: RuleDecision
    ) -> Optional[AdvanceApproval]:
        """The approval covering a call, or None: then the person is asked."""
        return covering(await self.approvals(), self.agentspec_uid, decision, arguments)
