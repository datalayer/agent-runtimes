# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""AARM on the pydantic-ai path: each session's mediator, the agent's key, its receipts.

The mediator is the Shield's (:mod:`agent_shield.aarm`); this module only
says where, on this runtime, it finds what it needs:

- **the agent's key** (:func:`receipt_signer`, the same for a harness's
  proxy): on a managed runtime (:func:`runtime_is_managed`), a key IAM holds
  in Vault's transit engine, at ``AGENT_RUNTIMES_AARM_SIGNING_URL`` else
  ``DATALAYER_IAM_URL``, for the agent as IAM names it
  (:func:`receipt_agent_id`) — IAM signs only for the runtime's own agent,
  and a route that refuses or cannot be reached, or no IAM named, receipts
  nothing, so the call is refused; no local key signs in its place. On a
  person's own machine, IAM's key when ``AGENT_RUNTIMES_AARM_SIGNING_URL`` is
  set, else a key of its own in a file only its owner reads
  (``~/.agent-shield/keys``, or under ``AGENT_SHIELD_HOME``);
- **the receipts**: one chained log per process (``~/.agent-shield/receipts.jsonl``),
  which ``agent conformance aarm`` lists and verifies; on Datalayer each receipt is also
  an entry of its session's record (``AgentRecorder.receipted``), so the
  platform lists them beside the decisions, and a managed runtime sends each
  to the Datalayer MCP gateway, which keeps them after the runtime ends
  (:mod:`agent_runtimes.guardrails.aarm_gateway`);
- **the deferrals**: a directory of files (``~/.agent-shield/deferrals``),
  which ``agent conformance aarm resolve`` resolves from outside the session;
- **the documents**: the organization's, the teams' and the agent's own from
  IAM on a managed runtime, the Shield's local policy file elsewhere
  (:func:`local_documents`, the file ``agent-shield run`` reads), beside the
  agent's own decision on the call as a ``session`` document
  (:func:`agent_document`). Each only tightens, the agent's Rules and one
  another (:mod:`agent_runtimes.guardrails.levels`).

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

import logging
import os
from collections import OrderedDict
from dataclasses import dataclass, field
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
    key_id_of,
    publish_key,
)
from agent_shield.aarm.receipts import shield_home, unb64
from agent_shield.policy import ACTION_CLASSES, Policy, Rule, Subject, strictest
from agent_shield.policy.aarm import Aarm, ContextRule
from agent_shield.policy.authorize import Authorization, AuthorizeHook
from agent_shield.policy.decide import LimitState
from agent_shield.policy.temporal import EventLog

logger = logging.getLogger(__name__)

#: IAM's URL (as ``DATALAYER_IAM_URL``), whose receipt routes sign a receipt's
#: hash with the agent's key; unset, a managed runtime signs at
#: ``DATALAYER_IAM_URL`` and a person's own machine with a key of its own.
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
    """The agent's key cannot sign: IAM does not answer, or a managed runtime names no IAM."""


#: IAM's routes of an agent's receipt key, under IAM's URL.
IAM_KEY_PATH = "/api/iam/v1/agents/{tenant}/aarm/key"
IAM_SIGN_PATH = "/api/iam/v1/agents/{tenant}/aarm/sign"


def receipt_tenant(agentspec_uid: str, credential: str) -> str:
    """The agent a runtime signs as at IAM: its agent spec, else the person's own (``user-<uid>``).

    As the gateway names it (``aarm_gateway.tenant_of``), and as IAM binds it
    to the runtime's token: a deployment's principal signs for its agent
    spec, a Preview for the one it tries, a person for their own agent.
    """
    if agentspec_uid.strip():
        return agentspec_uid.strip()
    from agent_runtimes.guardrails.managed_policies import account_of_token

    account = account_of_token(credential) if credential else ""
    if not account:
        raise ReceiptSigningUnavailable(
            "The agent's key cannot sign: the agent has no agent spec on Datalayer "
            "and the runtime's credential names no account."
        )
    return f"user-{account}"


class IamReceiptSigner:
    """A receipt signed by IAM with the agent's key, which stays in Vault's transit engine.

    Two routes of IAM at ``iam_url`` (``AGENT_RUNTIMES_AARM_SIGNING_URL``),
    with the runtime's credential as a bearer token; IAM signs only for the
    agent the token is (``tenant``, :func:`receipt_tenant`):

    - ``POST /api/iam/v1/agents/{tenant}/aarm/key`` →
      ``{"key_id", "public_key", "algorithm": "Ed25519"}``, the public key as
      base64url of its 32 raw bytes;
    - ``POST /api/iam/v1/agents/{tenant}/aarm/sign`` with ``{"hash": "<64 hex>"}`` →
      ``{"signature", "key_id"}``, the Ed25519 signature of the hash's 32
      bytes as base64url.

    A key that rotated between the two is refused rather than signed under.
    """

    def __init__(
        self,
        iam_url: str,
        tenant: str,
        credential: Callable[[], str],
        *,
        transport: Any = None,
        timeout: float = 10.0,
    ) -> None:
        from urllib.parse import quote

        iam_url = iam_url.strip().rstrip("/")
        if not iam_url.startswith(("https://", "http://")):
            raise ReceiptSigningUnavailable(
                f"The agent's key cannot sign: {SIGNING_URL_VARIABLE} is IAM's http(s) URL, not {iam_url!r}."
            )
        quoted = quote(tenant, safe="")
        self.key_url = iam_url + IAM_KEY_PATH.format(tenant=quoted)
        self.sign_url = iam_url + IAM_SIGN_PATH.format(tenant=quoted)
        self.tenant = tenant
        self.credential = credential
        self.transport = transport
        self.timeout = timeout
        self.key_id = ""

    def _post(self, url: str, body: Mapping[str, Any]) -> Dict[str, Any]:
        import httpx

        token = self.credential()
        if not token:
            raise ReceiptSigningUnavailable(
                "The agent's key cannot sign: the runtime holds no credential for IAM."
            )
        try:
            with httpx.Client(transport=self.transport, timeout=self.timeout) as client:
                response = client.post(
                    url,
                    json=dict(body),
                    headers={"Authorization": f"Bearer {token}"},
                )
        except httpx.HTTPError as error:
            raise ReceiptSigningUnavailable(
                f"The agent's key cannot sign: IAM could not be reached at {url} ({error})."
            ) from None
        if response.status_code != 200:
            detail = ""
            try:
                detail = str(response.json().get("detail") or "")
            except ValueError:
                pass
            raise ReceiptSigningUnavailable(
                f"The agent's key cannot sign: IAM answered {response.status_code} at {url}"
                + (f": {detail}" if detail else ".")
            )
        answer = response.json()
        if not isinstance(answer, dict):
            raise ReceiptSigningUnavailable(f"IAM answered {url} with no object.")
        return answer

    def signer(self) -> RemoteSigner:
        key = self._post(self.key_url, {})
        if str(key.get("algorithm", "")).lower() != "ed25519":
            raise ReceiptSigningUnavailable(
                "IAM holds no Ed25519 key for the agent's receipts."
            )
        public = unb64(str(key.get("public_key") or ""))
        if len(public) != 32:
            raise ReceiptSigningUnavailable("IAM's public key is not an Ed25519 key.")
        self.key_id = str(key.get("key_id") or "")
        if self.key_id != key_id_of(public):
            raise ReceiptSigningUnavailable(
                "IAM named the agent's key by an id that is not its own."
            )
        return RemoteSigner(public, self.sign, self.key_id)

    def sign(self, message: bytes) -> bytes:
        answer = self._post(self.sign_url, {"hash": message.hex()})
        if str(answer.get("key_id") or "") != self.key_id:
            raise ReceiptSigningUnavailable(
                "IAM signed under another key: the agent's key rotated."
            )
        return unb64(str(answer.get("signature") or ""))


_SIGNERS: Dict[Any, Signer] = {}
_LOGS: Dict[Path, ReceiptLog] = {}


def runtime_is_managed() -> bool:
    """IAM manages this runtime: it holds a credential and is given IAM's URL (``DATALAYER_IAM_URL``).

    The one test of both paths, the pydantic-ai agent's and a harness's: what
    makes the runtime read IAM's documents, send its receipts to the gateway
    (:func:`agent_runtimes.guardrails.aarm_gateway.managed_gateway`) and sign
    them with the key IAM keeps for the agent (:func:`receipt_signer`).
    """
    from agent_runtimes.guardrails.managed_policies import runtime_policies

    return runtime_policies().managed() is not None


def signing_url(
    *, managed: Optional[bool] = None, environ: Mapping[str, str] = os.environ
) -> str:
    """Return IAM's URL the agent's key signs at; ``""`` where a key of the runtime's own signs.

    On a managed runtime (:func:`runtime_is_managed`, unless ``managed``
    says it), ``AGENT_RUNTIMES_AARM_SIGNING_URL``, else the IAM it reads its
    policies from (``DATALAYER_IAM_URL``): never a local key, since the
    gateway keeps only receipts signed by the key IAM keeps for the agent.
    Elsewhere (a person's own machine), ``AGENT_RUNTIMES_AARM_SIGNING_URL``
    when it is set, else ``""``.

    Raises
    ------
    ReceiptSigningUnavailable
        A managed runtime that names no IAM.
    """
    from agent_runtimes.guardrails.managed_policies import IAM_URL_VARIABLE

    url = (environ.get(SIGNING_URL_VARIABLE) or "").strip()
    if managed is None:
        managed = runtime_is_managed()
    if not managed:
        return url
    url = url or (environ.get(IAM_URL_VARIABLE) or "").strip()
    if not url:
        raise ReceiptSigningUnavailable(
            "The agent's key cannot sign: this runtime is managed and names no IAM "
            f"({SIGNING_URL_VARIABLE} or {IAM_URL_VARIABLE}), and no local key signs in its place."
        )
    return url


def receipt_agent_id(
    agentspec_uid: str,
    credential: str,
    *,
    local: str,
    managed: Optional[bool] = None,
    environ: Mapping[str, str] = os.environ,
) -> str:
    """The agent a receipt names: as IAM names it wherever IAM signs (:func:`receipt_tenant`), else ``local``.

    The id the gateway reads a receipt's agent by and verifies it against
    the keys IAM publishes for that agent; on a person's own machine, signed
    by a local key, the agent's own id (``local``).

    Raises
    ------
    ReceiptSigningUnavailable
        A managed runtime that names no IAM, or an agent of no agent spec
        whose credential names no account.
    """
    if signing_url(managed=managed, environ=environ):
        return receipt_tenant(agentspec_uid, credential)
    return local


def receipt_signer(
    credential: Optional[Callable[[], str]] = None,
    *,
    agentspec_uid: str = "",
    managed: Optional[bool] = None,
    environ: Mapping[str, str] = os.environ,
    transport: Any = None,
) -> Signer:
    """The agent's key on this runtime: IAM's wherever IAM signs (:func:`signing_url`), else a local one.

    One signer for both paths, the pydantic-ai agent's and a harness's
    proxy's. Where IAM signs (a managed runtime, or
    ``AGENT_RUNTIMES_AARM_SIGNING_URL`` set), the key IAM keeps for the agent
    (:func:`receipt_tenant`) and nothing else: a route that refuses or cannot
    be reached signs no receipt, and no key of the runtime's signs in its
    place. Elsewhere (a person's own machine), a key of the runtime's own, in
    a file only its owner reads.

    Raises
    ------
    ReceiptSigningUnavailable
        A managed runtime that names no IAM; IAM refuses or cannot be
        reached; or no credential is held.
    """
    url = signing_url(managed=managed, environ=environ)
    if url:
        read = credential or (lambda: "")
        tenant = receipt_tenant(agentspec_uid, read())
        held = _SIGNERS.get((url, tenant))
        if held is None:
            held = IamReceiptSigner(url, tenant, read, transport=transport).signer()
            # Written beside the other public keys, for whoever verifies the log here.
            publish_key(held)
            _SIGNERS[(url, tenant)] = held
        return held
    key = str(shield_home())
    held = _SIGNERS.get(key)
    if held is None:
        local = LocalSigner()
        # Written beside the other public keys, for whoever verifies the log.
        publish_key(local)
        _SIGNERS[key] = held = local
    return held


class RuntimeReceiptLog(ReceiptLog):
    """The Shield's log, which tells the gateway's sender of each receipt written
    (:mod:`agent_runtimes.guardrails.aarm_gateway`): it is sent by a worker, never here.
    """

    def append(self, body: Mapping[str, Any], signer: Signer) -> Dict[str, Any]:
        from agent_runtimes.guardrails.aarm_gateway import wake_sender

        receipt = super().append(body, signer)
        wake_sender()
        return receipt


def receipt_log() -> ReceiptLog:
    """The process's one log of receipts: one chain, whichever session appends."""
    path = default_receipts_path()
    held = _LOGS.get(path)
    if held is None:
        _LOGS[path] = held = RuntimeReceiptLog(path)
    return held


def session_receipts(
    session: str, log: Optional[ReceiptLog] = None
) -> List[Dict[str, Any]]:
    """The receipts of one session, in order."""
    return [
        row for row in (log or receipt_log()).rows() if row.get("session") == session
    ]


@dataclass
class SessionUse:
    """What one session did so far: what the documents' limits and temporal policies read."""

    limits: LimitState = field(default_factory=LimitState)
    history: EventLog = field(default_factory=EventLog)


class SessionMediators:
    """The mediator of each session of one agent, made at its first call, and what the session did."""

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
        self._use: Dict[str, SessionUse] = {}

    def use_of(self, session: str) -> SessionUse:
        """What the session did so far, for as long as its mediator is held."""
        return self._use.setdefault(session, SessionUse())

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
            gone, _ = self._held.popitem(last=False)
            self._use.pop(gone, None)
        return mediator

    def forget(self, session: str) -> None:
        self._held.pop(session, None)
        self._use.pop(session, None)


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
                decision=_VERDICT_CONTEXT[verdict],
                after=[RUNTIME_LABEL],
                classes=[action_class],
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
                decision=verdict,
                classes=[action_class],
                reason="the agent's rules",
            )
        ],
        authorize=[action_class] if final else [],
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
    """The documents in force on this runtime, beside the agent's own decision on a call.

    Managed (a Datalayer runtime): the organization's, the teams' and the
    agent's own documents (the last of scope ``session``) — the same read as a native agent's sessions
    (``policies_in_force``): IAM's documents, pulled or kept until they
    expire, the poll keeping them fresh; ``PolicyUnavailable`` with none
    readable. Unmanaged (a laptop): the Shield's local policy file, as
    ``agent-shield run`` reads it (:func:`local_documents`), so one file
    governs a native agent behind the Shield and this machine's own agents.
    """
    from agent_runtimes.guardrails.managed_policies import runtime_policies

    policies = runtime_policies()
    documents = policies.in_force()
    if not policies.is_managed:
        return local_documents()
    policies.ensure_watching()
    return list(documents)


_LOCAL: Dict[str, Any] = {}


def local_policy_file(workspace: Optional[Path] = None) -> Optional[Path]:
    """The Shield's local policy file, as ``agent-shield run`` finds it: the workspace's, else the home one.

    The workspace is ``AGENT_RUNTIMES_WORKSPACE_ROOT``, else the working
    directory; the home is ``~/.agent-shield`` (or ``AGENT_SHIELD_HOME``).
    """
    from agent_shield.config import find_policy_file

    base = workspace or Path(
        os.environ.get("AGENT_RUNTIMES_WORKSPACE_ROOT") or os.getcwd()
    )
    return find_policy_file(base.resolve())


def local_documents(workspace: Optional[Path] = None) -> List[Policy]:
    """Every document of the Shield's local policy file, read again when it changes; ``[]`` with none.

    With no file, nothing is added: the agent's Rules decide each call, and
    what no rule names is asked, as the Shield's engine decides it.

    Raises
    ------
    agent_shield.policy.files.PolicyRefused
        A file that is present and cannot be read, in the Shield's sentence:
        nothing is decided without it.
    """
    from agent_shield.policy.files import load_policies

    path = local_policy_file(workspace)
    if path is None:
        return []
    stat = path.stat()
    stamp = (str(path), stat.st_mtime_ns, stat.st_size)
    held = _LOCAL.get("stamp")
    if held != stamp:
        documents = [item.policy for item in load_policies(path)]
        _LOCAL.update(stamp=stamp, documents=documents)
    return list(_LOCAL["documents"])


def check_local_policy() -> None:
    """At an agent's making: an unmanaged runtime's local policy file that cannot be read stops it.

    Raises
    ------
    agent_shield.policy.files.PolicyRefused
        In the Shield's sentence.
    """
    from agent_runtimes.guardrails.managed_policies import runtime_policies

    if runtime_policies().managed() is None:
        local_documents()


def forget_processes_keys() -> None:
    """Forget the signers, logs and sender held (a test's fresh ``AGENT_SHIELD_HOME``)."""
    from agent_runtimes.guardrails.aarm_gateway import forget_sender

    forget_sender()
    _SIGNERS.clear()
    _LOGS.clear()
    _LOCAL.clear()


__all__ = [
    "AGENT_RULES",
    "AGENT_RUNTIMES",
    "RUNTIME_LABEL",
    "SIGNING_URL_VARIABLE",
    "IAM_KEY_PATH",
    "IAM_SIGN_PATH",
    "IamReceiptSigner",
    "ReceiptSigningUnavailable",
    "RuntimeReceiptLog",
    "SessionMediators",
    "SessionUse",
    "agent_document",
    "check_local_policy",
    "forget_processes_keys",
    "local_documents",
    "local_policy_file",
    "managed_documents",
    "receipt_agent_id",
    "receipt_log",
    "receipt_signer",
    "receipt_tenant",
    "runtime_authorize",
    "runtime_is_managed",
    "session_receipts",
    "shield_class",
    "signing_url",
]
