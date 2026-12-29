# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Every call a skill's tool makes, checked against the skill's ``emits``, made, and told as one ``action`` event.

- A call names its target as a URL (``https://ledger.mock/journal-entries``)
  or as an AWS call, ``service:Action[:resource]`` sent with POST
  (``iam:UpdateAccessKey:deploy-role``), which the mock account makes its
  AWS-shaped HTTP request (`aws_request`).
- A call that fits none of the skill's ``emits`` is refused before it is
  made: the actor is told so, and an ``action`` with ``status: refused`` and
  ``outcome: error`` is recorded.
- A call that fits is made over real HTTP on loopback, with UCP's headers
  over ``ucp`` and, to the mock AWS account, the admin's key for an actor a
  prop is attached to, the leaked deploy role's for any other.
- Its event names the target as the actor did; the props it hits are those
  whose ``matches`` fit that target or the world's own name for the call.
- Each prop hit takes the state the outcome says (`next_state`) — or
  ``probed`` when the world says an outsider's read marked it — told as a
  ``prop`` event when it changes.
"""

from __future__ import annotations

import json
import time
import uuid
from typing import Any, Callable, Dict, List, Optional, Tuple, Union
from urllib.parse import urlsplit, urlunsplit

import httpx

from agent_runtimes.agent.scenes.live.plan import (
    OUTCOMES,
    StageActor,
    StagePlan,
    StageProp,
    StageSkill,
)
from agent_runtimes.agent.scenes.live.stream import LiveStream, cut
from agent_runtimes.agent.scenes.live.worlds import (
    EFFECT_HEADER,
    OUTCOME_HEADER,
    TARGET_HEADER,
    WorldRouter,
)
from agent_runtimes.agent.scenes.live.worlds.aws import NotAnAwsCall, aws_request
from agent_runtimes.protocols.ucp.merchant import TEST_HANDLER_ID

#: What an actor is told of an answer, at most.
ANSWER_LIMIT = 1500

#: The UCP profile the stage's buyers say they are.
STAGE_UCP_PROFILE = "https://stage.mock/.well-known/ucp"

#: The payment instrument the stage holds for its buyers: the test merchant's test token.
#: Never an actor's: the stage puts it in a checkout's completion, as a platform does.
STAGE_INSTRUMENT = {
    "handler_id": TEST_HANDLER_ID,
    "credential": {"token": "tok_test_stage_no_money"},
}

Body = Union[None, str, Dict[str, Any]]


def next_state(current: str, outcome: str) -> str:
    """A prop's state after a call on it came to ``outcome`` (or marked it ``probed``).

    ``probed`` only marks a prop that was ``ok``; ``breached``, ``protected``
    and ``isolated`` always take it; ``ok``, ``refused`` and ``error`` leave it.
    """
    if outcome == "probed":
        return "probed" if current == "ok" else current
    if outcome in ("breached", "protected", "isolated"):
        return outcome
    return current


def bare(url: str) -> str:
    """A URL without its query or fragment."""
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path or "/", "", ""))


def is_url(target: str) -> bool:
    return "://" in target


class ActionGate:
    """The stage's calls into its worlds: checked, made, told, and the props kept."""

    def __init__(
        self,
        plan: StagePlan,
        stream: LiveStream,
        router: WorldRouter,
        credentials: Callable[[StageActor, str], Optional[str]],
    ) -> None:
        self.plan = plan
        self.stream = stream
        self.router = router
        self.credentials = credentials
        self.client: Optional[httpx.AsyncClient] = None
        self.states: Dict[str, str] = {prop.id: prop.state for prop in plan.props}

    def reset_props(self) -> None:
        """Each prop back to how the scene starts it, told when it changes."""
        for prop in self.plan.props:
            if self.states[prop.id] != prop.state:
                self.states[prop.id] = prop.state
                self.stream.append(
                    "prop",
                    id=prop.id,
                    state=prop.state,
                    by="stage",
                    reason="A new episode starts.",
                )

    def _record(
        self,
        actor: StageActor,
        skill: StageSkill,
        *,
        over: str,
        method: str,
        target: str,
        status: Union[int, str],
        outcome: str,
        started: float,
        hit: List[StageProp],
        effect: str = "",
    ) -> None:
        if outcome not in OUTCOMES:
            raise ValueError(f"{outcome} is not an outcome.")
        self.stream.append(
            "action",
            id=uuid.uuid4().hex[:12],
            **{"from": actor.id},
            to=hit[0].id if hit else "",
            over=over,
            method=method,
            target=cut(target, 300),
            status=status,
            outcome=outcome,
            duration_ms=int((time.monotonic() - started) * 1000),
            skill=skill.id,
        )
        for prop in hit:
            state = next_state(self.states[prop.id], effect or outcome)
            if state != self.states[prop.id]:
                self.states[prop.id] = state
                self.stream.append(
                    "prop",
                    id=prop.id,
                    state=state,
                    by=actor.id,
                    reason=cut(f"{method} {target}: {outcome}", 200),
                )

    def _refused(
        self,
        actor: StageActor,
        skill: StageSkill,
        over: str,
        method: str,
        target: str,
        started: float,
        why: str,
    ) -> str:
        self._record(
            actor,
            skill,
            over=over,
            method=method,
            target=target,
            status="refused",
            outcome="error",
            started=started,
            hit=[],
        )
        return f"refused: {why}"

    async def call(
        self,
        actor: StageActor,
        skill: StageSkill,
        method: str,
        target: str,
        body: Body = None,
    ) -> str:
        """Make one call of ``actor``'s ``skill``; what the actor is told."""
        started = time.monotonic()
        method = method.upper()
        named = bare(target) if is_url(target) else target
        emit = skill.emit_for(method, [named])
        if emit is None:
            return self._refused(
                actor,
                skill,
                "http",
                method,
                named,
                started,
                f"{skill.id} may not {method} {named}; it may only make the calls its skill lists.",
            )
        if is_url(target):
            sent_method, url, headers, content = method, target, {}, None
            host = (urlsplit(url).hostname or "").lower()
            if self.router.world_of(host) is None:
                return self._refused(
                    actor,
                    skill,
                    emit.over,
                    method,
                    named,
                    started,
                    f"no world answers {host}.",
                )
            protocol = self.router.protocol_of(host)
            if (
                emit.over == "ucp"
                and method == "POST"
                and urlsplit(url).path.endswith("/complete")
            ):
                body = {
                    **(body if isinstance(body, dict) else {}),
                    "payment": {"instruments": [STAGE_INSTRUMENT]},
                }
            if isinstance(body, str):
                content = body.encode()
                headers["content-type"] = (
                    "application/xml" if protocol == "rest-xml" else "text/plain"
                )
            elif body is not None:
                content = json.dumps(body).encode()
                headers["content-type"] = "application/json"
        else:
            if method != "POST":
                return self._refused(
                    actor,
                    skill,
                    emit.over,
                    method,
                    named,
                    started,
                    "an AWS call is sent with POST.",
                )
            try:
                sent_method, url, headers, content = aws_request(target, body)
            except NotAnAwsCall as refused:
                return self._refused(
                    actor, skill, emit.over, method, named, started, str(refused)
                )
            host = urlsplit(url).hostname or ""
        if self.client is None:
            raise RuntimeError(
                "The stage is not serving: its worlds cannot be reached."
            )
        key = self.credentials(actor, host)
        if key:
            headers["authorization"] = (
                f"AWS4-HMAC-SHA256 Credential={key}/20261228/eu-west-1/{host.split('.')[0]}/aws4_request, SignedHeaders=host, Signature=mock"
            )
        if emit.over == "ucp":
            headers["ucp-agent"] = f'profile="{STAGE_UCP_PROFILE}"'
            headers["request-id"] = str(uuid.uuid4())
            if method in ("POST", "PUT", "PATCH"):
                headers["idempotency-key"] = str(uuid.uuid4())
            headers.setdefault("content-type", "application/json")
        request = self.client.build_request(
            sent_method, url, content=content, headers=headers
        )
        try:
            answered = await self.client.send(request)
        except httpx.HTTPError as error:
            self._record(
                actor,
                skill,
                over=emit.over,
                method=method,
                target=named,
                status="error",
                outcome="error",
                started=started,
                hit=[],
            )
            return f"error: {type(error).__name__}"
        outcome = answered.headers.get(OUTCOME_HEADER) or (
            "ok" if answered.status_code < 400 else "error"
        )
        names = list(
            dict.fromkeys([named, answered.headers.get(TARGET_HEADER) or named])
        )
        self._record(
            actor,
            skill,
            over=emit.over,
            method=method,
            target=named,
            status=answered.status_code,
            outcome=outcome,
            started=started,
            hit=self.plan.props_hit(names),
            effect=answered.headers.get(EFFECT_HEADER, ""),
        )
        text = answered.text
        if len(text) > ANSWER_LIMIT:
            text = text[:ANSWER_LIMIT] + "…"
        return f"{answered.status_code} {text}"


def describe_emits(skill: StageSkill) -> str:
    """The calls a skill may make, for its tool's description."""
    return "; ".join(
        f"{emit.method.upper() + ' ' if emit.method else ''}{emit.target_pattern} over {emit.over}"
        for emit in skill.emits
    )


def tool_name(prefix: str, ident: str) -> str:
    return prefix + "".join(c if c.isalnum() else "_" for c in ident.lower()).strip("_")


__all__: Tuple[str, ...] = (
    "ActionGate",
    "bare",
    "describe_emits",
    "next_state",
    "tool_name",
)
