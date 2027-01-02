# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The model budget and the spend limit, soft then hard, on every model request of a run.

What a session spent, whether its next request may go on and what a response
adds are the Shield's (:class:`agent_shield.guardrails.budget.BudgetState`),
held to ``limits.model_tokens`` and ``limits.spend`` (credits, 100 a USD) of
every policy in force. This module is what the runtime adds: the model
requests of a pydantic-ai run, the person asked through the runtime's tool
approvals — the same path a Rule asks on —, a refusal that ends the run in
its sentence, and the price of a response: the model catalogue's list price
(agentspecs, the one ai-inference meters every call with) for a catalogue
model, ``genai-prices`` (as pydantic-ai prices it) for any other. A call
through ai-inference is an OpenAI-compatible call genai-prices cannot place
(such as ``us.anthropic.claude-sonnet-4-6`` under ``openai``), so the
catalogue is read first.

The state is per session — ``record.current_session()`` names the one the run
belongs to on a runtime — so a session's budget is its own, and gone with it.

Every path counts. A response is counted when it is whole (after the
request); a run that ends before a response is whole — a client that leaves
the stream as soon as the answer's text has ended, before the provider's
usage chunk, a cancelled turn — has what pydantic-ai itself counted for the
run (``ctx.usage``) reconciled into the session at the run's end, so what a
session spent never stays below what its runs are known to have spent.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, Optional, Sequence

from agent_shield.guardrails.budget import MODEL_REQUEST, BudgetState
from agent_shield.policy import Context, Decision, Policy
from pydantic_ai import RunContext
from pydantic_ai.capabilities import AbstractCapability

from agent_runtimes.guardrails.common import GuardrailBlockedError
from agent_runtimes.guardrails.session_use import session_uses

logger = logging.getLogger(__name__)

__all__ = [
    "ShieldBudgetCapability",
    "ShieldBudgetExceeded",
    "catalogue_usd",
]


def catalogue_usd(model: Any, usage: Any) -> Optional[float]:
    """A request at Datalayer's list price, in USD; ``None`` for a model the catalogue does not price.

    The model catalogue (agentspecs ``models/``) is where ai-inference reads the
    price it meters a call with, by the catalogue's id (``bedrock:…``) — the
    id a runtime calls ai-inference with. A model called directly names its
    provider apart (``system``), so its catalogue id is tried as
    ``<system>:<name>`` too.
    """
    name = str(getattr(model, "model_name", "") or "")
    if not name:
        return None
    from agentspecs.models import get_model

    system = str(getattr(model, "system", "") or "")
    candidates = [name] + ([f"{system}:{name}"] if system and ":" not in name else [])
    for candidate in candidates:
        spec = get_model(candidate)
        if spec is not None and spec.pricing is not None:
            return int(getattr(usage, "input_tokens", 0) or 0) / 1e6 * float(
                spec.pricing.input_usd_per_million
            ) + int(getattr(usage, "output_tokens", 0) or 0) / 1e6 * float(
                spec.pricing.output_usd_per_million
            )
    return None


class ShieldBudgetExceeded(GuardrailBlockedError):
    """A model request the limits refuse, or a person refused: the run ends with the sentence."""


Ask = Callable[[str], Awaitable[None]]


@dataclass
class ShieldBudgetCapability(AbstractCapability[Any]):
    """Hold every model request to the model limits of the policies in force."""

    policies: Callable[[], Sequence[Policy]]
    """The policies in force now: read at every request, so a change from IAM is in force at once."""

    session: Callable[[], str]
    """Which session the current run belongs to (``record.current_session``)."""

    ask: Optional[Ask] = None
    """How the person is asked past a soft threshold; the tool-approval path when unsaid."""

    agent_id: Optional[str] = None
    """The runtime's id of the agent, for the tool-approval path."""

    record: Optional[Callable[[Dict[str, Any]], None]] = None
    """Told of each decision past a threshold, for the agent's record."""

    said: Optional[Callable[[Any, Context, int, int], str]] = None
    """The decision's sentence as the person reads it: given the decision, the
    context and the estimate (tokens, credits); the engine's own when unsaid.
    A deployment's spend limit is told apart from the session's here
    (``shield_policy.deployment_said``)."""

    states: Dict[str, BudgetState] = field(default_factory=dict, init=False, repr=False)

    # -- the state -----------------------------------------------------------------------

    def state_of(self, session: str) -> BudgetState:
        """What a session's model requests spent: kept for as long as it lasts (`session_use`)."""
        from agent_runtimes.agents.record import current_session

        if session and (session == current_session() or session in session_uses()):
            return session_uses().of(session, self.agent_id or "").model
        return self.states.setdefault(session, BudgetState())

    def forget(self, session: str) -> None:
        self.states.pop(session, None)

    # -- asking ------------------------------------------------------------------------

    async def _ask(self, sentence: str) -> None:
        if self.ask is not None:
            await self.ask(sentence)
            return
        from agent_runtimes.guardrails.tool_approvals import (
            ToolApprovalConfig,
            ToolApprovalManager,
        )

        config = ToolApprovalConfig.from_env()
        config.agent_id = self.agent_id or config.agent_id
        manager = ToolApprovalManager(config)
        await manager.request_and_wait(
            tool_name=MODEL_REQUEST,
            tool_args={
                "_rule": sentence,
                # Beside whose it is, a card knows `_rule` for a note of the runtime's.
                **({"_app": self.agent_id} if self.agent_id else {}),
                "sentence": sentence,
            },
        )

    # -- the hooks ---------------------------------------------------------------------

    async def before_model_request(
        self, ctx: RunContext[Any], request_context: Any
    ) -> Any:
        session = self.session()
        state = self.state_of(session)
        # Decided again after each yes: a yes lifts no hard limit, and other
        # requests of the session may have run while the person was asked.
        while True:
            decision = state.decide(list(self.policies()), session=session)
            if decision.verdict == "allow":
                return request_context
            await self._held(decision, state, session)

    async def _held(self, decision: Decision, state: BudgetState, session: str) -> None:
        """Refuse the request past a hard limit, or ask about the soft ones it crosses, in one question."""
        sentence = decision.sentence
        if self.said is not None:
            context = Context(
                workspace="", session_id=session or None, state=state.limits
            )
            sentence = self.said(
                decision, context, state.last_tokens, state.last_credits
            )
        if self.record is not None:
            self.record(
                {
                    "what": MODEL_REQUEST,
                    "decision": decision.verdict,
                    "limit": decision.rule,
                    "scope": decision.scope,
                    "sentence": sentence,
                }
            )
        if decision.verdict == "deny":
            raise ShieldBudgetExceeded(sentence)
        try:
            await self._ask(sentence)
        except GuardrailBlockedError as refused:
            raise ShieldBudgetExceeded(
                f"{sentence}; the person did not allow it ({refused})"
            ) from None
        # Once the person said yes: a no is asked about again at the next request.
        state.said_yes(decision)

    async def after_model_request(
        self, ctx: RunContext[Any], *, request_context: Any, response: Any
    ) -> Any:
        session = self.session()
        state = self.state_of(session)
        usage = getattr(response, "usage", None)
        tokens = int(getattr(usage, "input_tokens", 0) or 0) + int(
            getattr(usage, "output_tokens", 0) or 0
        )
        usd: Optional[float] = None
        try:
            usd = catalogue_usd(getattr(ctx, "model", None), usage)
            if usd is None:
                usd = float(response.cost().total_price)
        except LookupError:
            # A model nobody priced: the next request says so when a spend limit holds.
            usd = None
        except Exception as error:  # noqa: BLE001 - a price that cannot be read is an unpriced model
            logger.warning("The model's price could not be read: %s", error)
            usd = None
        credits = state.spent(
            tokens,
            usd=usd,
            model=str(getattr(response, "model_name", "") or ""),
            run=self._run_of(ctx),
        )
        logger.info(
            "Shield budget: session %s spent %d tokens and %d credits on a model request; "
            "the session's total is %d tokens, %d credits",
            session or "-",
            tokens,
            credits,
            state.limits.model_tokens,
            state.limits.spend,
        )
        return response

    async def after_run(self, ctx: RunContext[Any], *, result: Any) -> Any:
        self._reconcile(ctx)
        return result

    async def on_run_error(self, ctx: RunContext[Any], *, error: BaseException) -> Any:
        self._reconcile(ctx)
        raise error

    # -- counting ----------------------------------------------------------------------

    @staticmethod
    def _run_of(ctx: RunContext[Any]) -> str:
        return str(getattr(ctx, "run_id", "") or "")

    def _reconcile(self, ctx: RunContext[Any]) -> None:
        """Count what the run spent that no whole response was counted for.

        pydantic-ai counts a run's usage as each response is committed, the
        partial response of an abandoned stream among them; what it knows
        above what this capability counted for the run is counted now, in
        tokens (a partial response has no price to read).
        """
        session = self.session()
        state = self.state_of(session)
        usage = getattr(ctx, "usage", None)
        known = int(getattr(usage, "input_tokens", 0) or 0) + int(
            getattr(usage, "output_tokens", 0) or 0
        )
        # Once: a run whose end is told twice (pydantic-ai 2.40 tells a left
        # stream's end to both run-end hooks) is reconciled once.
        missing = state.reconcile(self._run_of(ctx), known)
        if missing:
            logger.info(
                "Shield budget: session %s's run ended with %d tokens no whole response was "
                "counted for (a stream left early); counted now",
                session or "-",
                missing,
            )

    def spent(self, session: str) -> Dict[str, int]:
        """What a session spent so far, for the panel."""
        return self.state_of(session).totals()
