# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""AARM on the pydantic-ai path: each session's mediator, the agent's key, its receipts.

The mediator is the Shield's (:mod:`agent_shield.aarm`); this module only
says where, on this runtime, it finds what it needs:

- **the agent's key** (:func:`receipt_signer`): a key IAM holds in Vault's
  transit engine when the runtime is given the route that signs with it
  (``AGENT_RUNTIMES_AARM_SIGNING_URL``), else a key of its own in a file
  only its owner reads (``~/.agent-shield/keys``, or under
  ``AGENT_SHIELD_HOME``) — on a laptop, the agent's key; in a runtime pod
  without the route, a key of the pod's;
- **the receipts**: one chained log per process (``~/.agent-shield/receipts.jsonl``),
  which ``agent conformance aarm`` lists and verifies; on Datalayer each receipt is also
  an entry of its session's record (``AgentRecorder.receipted``), so the
  platform lists them beside the decisions;
- **the deferrals**: a directory of files (``~/.agent-shield/deferrals``),
  which ``agent conformance aarm resolve`` resolves from outside the session;
- **the documents**: the organization's and the teams' from IAM, beside the
  agent's own decision on the call as a ``session`` document
  (:func:`agent_document`).

How the agent's decision becomes a document. Its Rules name tools
(``server.tool``) and what a call asks of them, which a Shield Rule — on
classes, kinds, paths and commands — cannot say; so the agent's engine says
what the call is and what its Rules decide of it, and that decision is the
``session`` document of the call:

- *do it* and *ask me first* are a Rule on the call's class, which the
  stricter documents decide before (strictest scope first);
- *ask me first* is also a context rule of the ``aarm`` section, so that a
  document allowing the class does not lift it: the stricter of the two
  stands;
- what the agent leaves to the person — by its Rules, or by what the runtime
  knows of the call (a visitor's, nobody present, no code running) — is
  final: the document names the class under ``authorize`` and the runtime's
  authorizer refuses it, as the Shield's engine refuses anything an
  authorizer denies, before any Rule.
"""

from __future__ import annotations

import base64
import logging
import os
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

from agent_shield.aarm import (
    AgentIdentity,
    FileDeferrals,
    LocalSigner,
    Mediator,
    ReceiptLog,
    RemoteSigner,
    Signer,
    default_receipts_path,
    publish_key,
)
from agent_shield.aarm.receipts import shield_home
from agent_shield.policy import ACTION_CLASSES, Policy, Rule, Subject, strictest
from agent_shield.policy.aarm import Aarm, ContextRule
from agent_shield.policy.authorize import Authorization, AuthorizeHook

logger = logging.getLogger(__name__)

#: The route of IAM that signs a receipt's hash with the agent's key; unset,
#: the runtime signs with a key of its own.
SIGNING_URL_VARIABLE = "AGENT_RUNTIMES_AARM_SIGNING_URL"

#: The label every session of this runtime carries from its start, so that the
#: context rule of the agent's own document applies from the first call.
RUNTIME_LABEL = "runtime:agent-runtimes"

#: Who refuses what the agent leaves to the person, as a receipt names the authorizer.
AGENT_RULES = "agent-rules"
#: Who refuses what the runtime knows not to run (a visitor's, nobody present…).
AGENT_RUNTIMES = "agent-runtimes"

#: How many sessions' mediators a process holds; the oldest goes first.
SESSIONS_HELD = 512

_VERDICT_CONTEXT = {"ask": "step_up", "deny": "deny"}


class ReceiptSigningUnavailable(RuntimeError):
    """The agent's key cannot sign: the route is configured and does not answer."""


class IamReceiptSigner:
    """A receipt signed by IAM with the agent's key, which stays in Vault's transit engine.

    Two calls of the route ``url`` (``AGENT_RUNTIMES_AARM_SIGNING_URL``), with
    the runtime's credential as a bearer token:

    - ``POST {url}/key`` → ``{"keyid", "public_key", "algorithm": "ed25519"}``,
      the public key as standard base64 of its 32 raw bytes;
    - ``POST {url}/sign`` with ``{"hash": "<64 hex>"}`` →
      ``{"signature", "keyid"}``, the Ed25519 signature of the hash's 32
      bytes as standard base64.

    A key that rotated between the two is refused rather than signed under.
    """

    def __init__(
        self,
        url: str,
        credential: Callable[[], str],
        *,
        transport: Any = None,
        timeout: float = 10.0,
    ) -> None:
        self.url = url.rstrip("/")
        self.credential = credential
        self.transport = transport
        self.timeout = timeout
        self.keyid = ""

    def _post(self, path: str, body: Mapping[str, Any]) -> Dict[str, Any]:
        import httpx

        token = self.credential()
        if not token:
            raise ReceiptSigningUnavailable(
                "The agent's key cannot sign: the runtime holds no credential for IAM."
            )
        with httpx.Client(transport=self.transport, timeout=self.timeout) as client:
            response = client.post(
                f"{self.url}{path}",
                json=dict(body),
                headers={"Authorization": f"Bearer {token}"},
            )
        if response.status_code != 200:
            raise ReceiptSigningUnavailable(
                f"The agent's key cannot sign: IAM answered {response.status_code} at {path}."
            )
        answer = response.json()
        if not isinstance(answer, dict):
            raise ReceiptSigningUnavailable(f"IAM answered {path} with no object.")
        return answer

    def signer(self) -> RemoteSigner:
        key = self._post("/key", {})
        if str(key.get("algorithm", "")).lower() != "ed25519":
            raise ReceiptSigningUnavailable(
                "IAM holds no Ed25519 key for the agent's receipts."
            )
        self.keyid = str(key.get("keyid") or "")
        public = base64.b64decode(str(key.get("public_key") or ""), validate=True)
        if len(public) != 32:
            raise ReceiptSigningUnavailable("IAM's public key is not an Ed25519 key.")
        return RemoteSigner(public, self.sign)

    def sign(self, message: bytes) -> bytes:
        answer = self._post("/sign", {"hash": message.hex()})
        if str(answer.get("keyid") or "") != self.keyid:
            raise ReceiptSigningUnavailable(
                "IAM signed under another key: the agent's key rotated."
            )
        return base64.b64decode(str(answer.get("signature") or ""), validate=True)


_SIGNERS: Dict[str, Signer] = {}
_LOGS: Dict[Path, ReceiptLog] = {}


def receipt_signer(
    credential: Optional[Callable[[], str]] = None,
    *,
    environ: Mapping[str, str] = os.environ,
    transport: Any = None,
) -> Signer:
    """The agent's key on this runtime: IAM's when the signing route is configured, else a local one.

    Raises
    ------
    ReceiptSigningUnavailable
        The route is configured and refuses, or no credential is held: no
        receipt is signed by another key in its place.
    """
    url = (environ.get(SIGNING_URL_VARIABLE) or "").strip()
    if url:
        held = _SIGNERS.get(url)
        if held is None:
            held = IamReceiptSigner(
                url, credential or (lambda: ""), transport=transport
            ).signer()
            _SIGNERS[url] = held
        return held
    key = str(shield_home())
    held = _SIGNERS.get(key)
    if held is None:
        local = LocalSigner()
        # Written beside the other public keys, for whoever verifies the log.
        publish_key(local)
        _SIGNERS[key] = held = local
    return held


def receipt_log() -> ReceiptLog:
    """The process's one log of receipts: one chain, whichever session appends."""
    path = default_receipts_path()
    held = _LOGS.get(path)
    if held is None:
        _LOGS[path] = held = ReceiptLog(path)
    return held


def session_receipts(
    session: str, log: Optional[ReceiptLog] = None
) -> List[Dict[str, Any]]:
    """The receipts of one session, in order."""
    return [
        row for row in (log or receipt_log()).rows() if row.get("session") == session
    ]


class SessionMediators:
    """The mediator of each session of one agent, made at its first call."""

    def __init__(
        self,
        agent: AgentIdentity,
        *,
        signer: Callable[[], Signer] = receipt_signer,
        receipts: Callable[[], ReceiptLog] = receipt_log,
        deferrals: Callable[[], Any] = FileDeferrals,
        telemetry_labels: Optional[Mapping[str, Any]] = None,
    ) -> None:
        self.agent = agent
        self._signer = signer
        self._receipts = receipts
        self._deferrals = deferrals
        self._labels = dict(telemetry_labels or {"host": "agent-runtimes"})
        self._held: "OrderedDict[str, Mediator]" = OrderedDict()

    def of(self, session: str, requester: Optional[Subject] = None) -> Mediator:
        held = self._held.get(session)
        if held is not None:
            self._held.move_to_end(session)
            return held
        mediator = Mediator(
            signer=self._signer(),
            agent=self.agent,
            receipts=self._receipts(),
            session_id=session or None,
            requester=requester,
            deferrals=self._deferrals(),
            telemetry_labels=self._labels,
        )
        mediator.carry(RUNTIME_LABEL)
        self._held[session] = mediator
        while len(self._held) > SESSIONS_HELD:
            self._held.popitem(last=False)
        return mediator

    def forget(self, session: str) -> None:
        self._held.pop(session, None)


def shield_class(classes: Sequence[str], *, runs_code: bool = False) -> str:
    """The Shield's class of a call, from what the agent's engine says it does.

    Code is ``execute``. Otherwise the strictest of its classes the Shield
    knows; a call of no class the Shield knows (unclassed, or ``publish``
    alone) is a ``write``, as the Shield classes an unknown kind: it fails
    closed.
    """
    if runs_code:
        return "execute"
    known = [item for item in classes if item in ACTION_CLASSES]
    return strictest(known) or "write"


def agent_document(
    verdict: str, action_class: str, rule: str, *, final: bool = False
) -> Policy:
    """The agent's decision on one call as a ``session`` document (see the module).

    Parameters
    ----------
    verdict : str
        ``allow``, ``ask`` or ``deny``: what the agent's Rules — tightened by
        the session's rules — decide of the call.
    action_class : str
        The call's class (:func:`shield_class`).
    rule : str
        The agent's rule that decided, or a name for its default.
    final : bool
        A refusal no document lifts: the class is named under ``authorize``,
        which the runtime's authorizer refuses (:func:`runtime_authorize`).
    """
    name = rule or "the agent's rules"
    context = (
        [
            ContextRule(
                name=name,
                decision=_VERDICT_CONTEXT[verdict],  # type: ignore[arg-type]
                after=[RUNTIME_LABEL],
                classes=[action_class],  # type: ignore[list-item]
                reason="the agent's rules",
            )
        ]
        if verdict in _VERDICT_CONTEXT and not final
        else []
    )
    return Policy(
        scope="session",
        rules=[
            Rule(
                name=name,
                decision=verdict,  # type: ignore[arg-type]
                classes=[action_class],  # type: ignore[list-item]
                reason="the agent's rules",
            )
        ],
        authorize=[action_class] if final else [],  # type: ignore[list-item]
        aarm=Aarm(context=context) if context else None,
    )


def runtime_authorize(
    refusal: Optional[str], by: str, iam: Optional[AuthorizeHook]
) -> AuthorizeHook:
    """The authorize hook of one call: the agent's final refusal first, then IAM's.

    With a refusal, every class is denied in its sentence, by ``by``. Without
    one, IAM's authorizer answers what the documents send it; with no IAM,
    every class a document names under ``authorize`` is denied — nothing is
    authorized unsaid.
    """

    def ask(request: Any) -> Authorization:
        if refusal is not None:
            return Authorization(verdict="deny", reason=refusal, authorizer=by)
        if iam is not None:
            return iam(request)
        return Authorization(
            verdict="deny",
            reason="no authorizer is configured on this runtime",
            authorizer=AGENT_RUNTIMES,
        )

    return ask


def managed_documents() -> List[Policy]:
    """The organization's and the teams' documents in force on this runtime: ``[]`` unmanaged.

    The same read as a coding agent's sessions (``policies_in_force``):
    IAM's documents, pulled or kept until they expire, the poll keeping them
    fresh. Raises ``PolicyUnavailable`` on a managed runtime with none readable.
    """
    from agent_runtimes.guardrails.managed_policies import runtime_policies

    policies = runtime_policies()
    documents = policies.in_force()
    policies.ensure_watching()
    return [document for document in documents if document.scope != "session"]


def forget_processes_keys() -> None:
    """Forget the signers and logs held (a test's fresh ``AGENT_SHIELD_HOME``)."""
    _SIGNERS.clear()
    _LOGS.clear()


__all__ = [
    "AGENT_RULES",
    "AGENT_RUNTIMES",
    "RUNTIME_LABEL",
    "SIGNING_URL_VARIABLE",
    "IamReceiptSigner",
    "ReceiptSigningUnavailable",
    "SessionMediators",
    "agent_document",
    "forget_processes_keys",
    "managed_documents",
    "receipt_log",
    "receipt_signer",
    "runtime_authorize",
    "session_receipts",
    "shield_class",
]
