# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""``agent approvals``: list, show, follow, approve and reject the calls that wait on an approval.

An agent whose tool call needs a person's approval asks ai-agents, and the run
waits until that person decides. Each approval says its kind: ``tool``, a
question to you, or ``deferral``, a call the agent's policy deferred until a
person it names settles it, with the reason the policy gives. A call the MCP
gateway holds (a tool that changed since it was approved, a call an
organization's rules hold for its owners) is read the same way, by whoever
asked it and by whoever settles it. These commands read and decide them with
your own token, the way the approvals page of datalayer.ai does: ai-agents
tells the waiting run first, so it goes on (or is refused) as soon as you
decide. ``watch`` and the terminal chat hear them on ai-agents' live line
(:mod:`agent_runtimes.commands.approvals_feed`).

An id may be given whole, or as the start of one: a prefix names the one
call that starts with it, and is refused when it names none or several.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import httpx
import typer
from rich.console import Console
from rich.table import Table

app = typer.Typer(
    name="approvals",
    help="List, approve and reject what waits on your approval: tool calls and deferred calls.",
    invoke_without_command=True,
    pretty_exceptions_show_locals=False,
)

console = Console()

API_PATH = "/api/ai-agents/v1/tool-approvals"

#: The calls the MCP gateway holds (step-ups and deferrals), as ai-agents lists and settles them.
HOLDS_PATH = "/api/ai-agents/v1/server/approvals"


#: Where something that waits is read and settled: ai-agents' tool approvals, or the gateway's holds.
APPROVAL_SOURCE, HOLD_SOURCE = "approval", "hold"

#: The levels a person's own sign-in reads the gateway's holds at: their own,
#: their own calls an organization holds for its owners (read, never settled),
#: and the held calls of an organization they own, named by its uid (``?org=``):
#: ai-agents asks IAM whether they own it now, and refuses anybody else.
LEVEL_PERSONAL, LEVEL_ASKED, LEVEL_ORGANIZATION = "personal", "asked", "organization"

#: Where IAM says the organizations a person belongs to, and who a token is.
MEMBERSHIPS_PATH = "/api/iam/v1/memberships"
WHOAMI_PATH = "/api/iam/v1/whoami"

#: How long an organization ai-agents refused a person as an owner of is left
#: unasked: somebody made an owner meanwhile reads its held calls after it.
NOT_OWNED_RETRY_SECONDS = 300.0

#: The rule of a tool whose definition changed since the person approved it.
CHANGED_TOOL_RULE = "definitionChanged"

#: The layer whose rule holds a call, in words.
LAYER_WORDS = {
    "organization": "the organization's rules",
    "team": "the team's rules",
    "personal": "your own rules",
    "agent": "the agent's own policy",
}


class ApprovalsError(Exception):
    """An approval could not be read or decided; the message says why, ``status`` the answer's code (0 for none)."""

    def __init__(self, message: str, *, status: int = 0) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Waiting:
    """One call that waits for a person, wherever it waits.

    An approval of ai-agents (``tool``, the agent's own question, the face of
    a step-up of the gateway included; ``deferral``, a call the agent's policy
    deferred on its runtime) or a call the MCP gateway holds (``step_up``,
    ``deferral``). ``settles`` says whether the person reading may decide it;
    ``held`` that the gateway holds it, so the turn that asked has ended and
    the call is made again at the asker's next turn of its session.
    """

    uid: str
    source: str
    kind: str
    tool: str
    args: Dict[str, Any]
    reason: str
    agent: str
    runtime: str
    session: str
    resolvers: Tuple[str, ...]
    settles: bool
    held: bool
    #: Held for an organization's owners.
    organization: bool = False
    #: The level a hold was read at, and for an organization's its uid, to read it again once settled.
    level: str = ""
    org: str = ""
    #: When it was asked, as its store says it.
    created: str = ""
    #: The agent a held call was asked by, by its uid, when its token named one.
    agent_uid: str = ""
    #: The person whose call it is, by uid, when it is not whom it waits on.
    asker: str = ""
    #: Whose rule holds it: ``organization``, ``team``, ``personal`` or ``agent``.
    layer: str = ""
    #: When nobody can decide it any more, as its store says it; ``""`` for none.
    expires: str = ""
    #: The person it waits on, by uid (an organization's uid for its hold).
    owner: str = ""
    #: What it is now (``pending``, ``approved``, ``rejected``, ``expired``), who decided and the note left.
    status: str = "pending"
    decided_by: str = ""
    note: str = ""
    #: The rule whose word holds it (``definitionChanged`` for a tool that
    #: changed since it was approved) and what the Shield said of it, when the
    #: gateway kept them.
    rule: str = ""
    sentence: str = ""
    #: The handle of the person whose call it is, when the gateway kept it.
    asker_handle: str = ""
    #: Who may settle it, in the service's own sentence, when it says one.
    settled_by: str = ""

    @property
    def waits_on(self) -> str:
        """Whom it waits on, in words, for a person who may not settle it."""
        named = [entry for entry in self.resolvers if entry != "organization_owner"]
        if self.organization or "organization_owner" in self.resolvers:
            return "an owner of the organization" + (
                f", or {', '.join(named)}" if named else ""
            )
        if named:
            return ", ".join(named)
        return "nobody its policy names (it is denied when its time runs out)"


def session_of_hold(hold: Dict[str, Any]) -> str:
    """The agent session a hold was asked in (``agent:<person>:<session>``), or ``""``."""
    kind, _, rest = str(hold.get("session") or "").partition(":")
    return rest.partition(":")[2] if kind == "agent" else ""


def _named(me: str, resolvers: Tuple[str, ...]) -> bool:
    return bool(me) and (me in resolvers or f"user:{me}" in resolvers)


def waiting_of_approval(
    record: Dict[str, Any], me: str, holds_by_task: Dict[str, Dict[str, Any]]
) -> Waiting:
    """A tool approval of ai-agents as a :class:`Waiting`, for the person ``me`` (a uid, ``""`` unknown)."""
    kind = str(record.get("kind") or "tool")
    resolvers = tuple(str(entry) for entry in record.get("resolvers") or [])
    hold = holds_by_task.get(str(record.get("task_id") or "")) or {}
    return Waiting(
        uid=str(record.get("uid") or ""),
        source=APPROVAL_SOURCE,
        kind=kind,
        tool=str(record.get("tool_name") or ""),
        args=dict(record.get("tool_args") or {}),
        reason=str(record.get("reason") or ""),
        agent=str(record.get("agent_id") or ""),
        runtime=str(record.get("runtime_name") or ""),
        session=str(record.get("session_uid") or "") or session_of_hold(hold),
        resolvers=resolvers,
        # A deferral is settled by whom its policy names, and nobody else; any
        # other approval listed for a person waits on them.
        settles=_named(me, resolvers) if kind == "deferral" else True,
        held=bool(hold),
        created=str(record.get("created_at") or ""),
        asker=str(record.get("asked_by") or ""),
        # A step-up of the gateway is the person's own layer's; anything else
        # the agent asked itself (its tool's approval, its policy's deferral).
        layer="personal" if hold else "agent",
        expires=str(record.get("expires_at") or ""),
        owner=str(record.get("requester_uid") or ""),
        status=str(record.get("status") or "pending"),
        decided_by=str(record.get("resolved_by") or ""),
        note=str(record.get("note") or ""),
        # Why the gateway asked, as its hold keeps it (a changed tool's rule and sentence).
        rule=str(hold.get("rule") or ""),
        sentence=str(hold.get("sentence") or ""),
    )


def waiting_of_hold(
    hold: Dict[str, Any], me: str, level: str, org: str = ""
) -> Waiting:
    """A call the gateway holds as a :class:`Waiting`, read at ``level`` by the person ``me``.

    At ``organization`` it was read as an owner of ``org``, who settles it:
    all but their own call, which no asker settles.
    """
    step_up = str(hold.get("kind") or "") == "step_up"
    resolvers = tuple(str(entry) for entry in hold.get("resolvers") or [])
    became = status_of_hold(hold)
    own_call = bool(me) and str(hold.get("askerUid") or "") == me
    if level == LEVEL_ASKED or own_call:
        # The person whose call an organization holds never settles it.
        settles = False
    elif level == LEVEL_ORGANIZATION:
        settles = True
    elif step_up:
        settles = bool(me) and str(hold.get("userUid") or "") == me
    else:
        settles = _named(me, resolvers) or (
            not resolvers
            and not hold.get("orgUid")
            and bool(me)
            and str(hold.get("userUid") or "") == me
        )
    return Waiting(
        uid=str(hold.get("id") or ""),
        source=HOLD_SOURCE,
        kind="step_up" if step_up else "deferral",
        tool=str(hold.get("tool") or hold.get("title") or ""),
        # As the gateway kept them, redacted; none on a hold made before it did.
        args=dict(hold.get("arguments") or {}),
        reason="" if step_up else str(hold.get("reason") or ""),
        agent=str(hold.get("agentName") or hold.get("agentUid") or ""),
        runtime="",
        session=session_of_hold(hold),
        resolvers=resolvers,
        settles=settles,
        held=True,
        organization=level != LEVEL_PERSONAL or own_call,
        level=level,
        org=org,
        created=str(hold.get("createdAt") or ""),
        agent_uid=str(hold.get("agentUid") or ""),
        asker=str(hold.get("askerUid") or ""),
        # The layer whose word made it ask, as the gateway kept it; else whose the hold is.
        layer=str(hold.get("layer") or "")
        or (
            "team"
            if hold.get("teamUid")
            else "organization"
            if hold.get("orgUid") or level != LEVEL_PERSONAL
            else "personal"
        ),
        expires=str(hold.get("expiresAt") or ""),
        owner=str(hold.get("userUid") or ""),
        rule=str(hold.get("rule") or ""),
        sentence=str(hold.get("sentence") or ""),
        asker_handle=str(hold.get("askerHandle") or ""),
        settled_by=str(hold.get("settledBy") or ""),
        status=became.status,
        decided_by=became.by,
        note=became.note,
    )


@dataclass(frozen=True)
class Became:
    """What a call that waited became: its status, the note left with it, and who decided (``""`` unknown)."""

    status: str
    note: str = ""
    by: str = ""

    def by_words(self, me: str = "") -> str:
        """Who decided, in words: ``you``, ``an owner of the organization``, else as the record names them."""
        kind, _, uid = self.by.rpartition(":")
        if me and uid == me:
            return "you"
        if kind == "organization_owner":
            return "an owner of the organization"
        return self.by


def status_of_hold(hold: Dict[str, Any]) -> Became:
    """What a hold became, as an approval reads (``approved``, ``rejected``, ``expired``, ``pending``)."""
    resolution = dict(hold.get("resolution") or {})
    if not resolution:
        return Became(
            "pending" if str(hold.get("status") or "") == "pending" else "decided"
        )
    note, by = str(resolution.get("note") or ""), str(resolution.get("by") or "")
    if resolution.get("outcome") == "allow":
        return Became("approved", note, by)
    return Became(
        "expired" if resolution.get("method") == "timeout" else "rejected", note, by
    )


def relative(instant: str, *, now: Optional[datetime] = None) -> str:
    """An instant as a time from now, in words (``in 4 min``, ``3 h ago``); ``""`` when it cannot be read."""
    try:
        then = datetime.fromisoformat(str(instant).replace("Z", "+00:00"))
    except ValueError:
        return ""
    if then.tzinfo is None:
        then = then.replace(tzinfo=timezone.utc)
    seconds = (then - (now or datetime.now(timezone.utc))).total_seconds()
    amount = abs(seconds)
    if amount < 90:
        said = f"{int(amount)} s"
    elif amount < 5400:
        said = f"{round(amount / 60)} min"
    elif amount < 129600:
        said = f"{round(amount / 3600)} h"
    else:
        said = f"{round(amount / 86400)} days"
    return f"in {said}" if seconds >= 0 else f"{said} ago"


#: The private argument of a call whose approval stands (`agents.switches.STANDS`).
STANDS = "_stands"


def stands_of(args: Any) -> str:
    """What an approval of a call stands for in its conversation, as the call says it: a tool's full name, its server first, or ``skill:<id>``; ``""`` when it covers that call alone."""
    said = args.get(STANDS) if isinstance(args, dict) else None
    return said.strip() if isinstance(said, str) else ""


def stands_line(args: Any) -> str:
    """What approving a call does beyond it, in a sentence; ``""`` when nothing."""
    stands = stands_of(args)
    if not stands:
        return ""
    return (
        f"Approving approves {stands} for this conversation: "
        "it runs without asking again there."
    )


def argument_lines(args: Any, *, width: int = 160, most: int = 12) -> List[str]:
    """A call's arguments to read: one a line, whole when short, cut with how much is left out when not; what its approval stands for is said apart (`stands_line`)."""
    if not isinstance(args, dict) or not args:
        return []
    args = {name: value for name, value in args.items() if name != STANDS}
    lines: List[str] = []
    for name, value in list(args.items())[:most]:
        text = (
            value
            if isinstance(value, str)
            else json.dumps(value, ensure_ascii=False, default=str)
        )
        text = " ".join(text.split())
        if len(text) > width:
            text = f"{text[:width]}… (+{len(text) - width} characters)"
        lines.append(f"{name}: {text}")
    if len(args) > most:
        lines.append(f"… and {len(args) - most} more arguments")
    return lines


def card_lines(entry: Waiting, *, me: str = "", here: str = "") -> List[str]:
    """What is said of a call that waits, under its heading: its arguments, who asked, where, whose rule holds it and why, and until when.

    ``here`` is the session the reader is connected to: a call of it says so.
    """
    lines = argument_lines(entry.args)
    standing = stands_line(entry.args)
    if standing:
        lines.append(standing)
    asked = []
    if entry.agent:
        asked.append(f"the agent {entry.agent}")
    if entry.asker:
        named = (
            f"{entry.asker_handle} ({entry.asker})"
            if entry.asker_handle
            else entry.asker
        )
        asked.append("you" if me and entry.asker == me else named)
    elif entry.held and entry.source == APPROVAL_SOURCE:
        asked.append("you")
    if asked:
        lines.append(f"Asked by: {', for '.join(asked)}")
    if entry.session:
        where = " (this conversation)" if here and entry.session == here else ""
        lines.append(f"Session: {entry.session}{where}")
    held_by = (
        "the tool changed since it was approved"
        if entry.rule == CHANGED_TOOL_RULE
        else LAYER_WORDS.get(entry.layer, "")
    )
    if held_by:
        rule = (
            f" (rule {entry.rule})"
            if entry.rule and entry.rule != CHANGED_TOOL_RULE
            else ""
        )
        why = entry.sentence or entry.reason
        lines.append(f"Held by: {held_by}{rule}{f': {why}' if why else ''}")
    if entry.settled_by:
        lines.append(f"Settled by: {entry.settled_by}")
    until = relative(entry.expires) if entry.expires else ""
    if until:
        lines.append(
            f"Expires: {until}" if until.startswith("in ") else f"Expired: {until}"
        )
    return lines


def _resolve_token(token: Optional[str]) -> str:
    if token:
        return token
    env_token = os.environ.get("DATALAYER_API_KEY")
    if env_token:
        return env_token
    try:
        from agent_runtimes.client import AgentClient

        return AgentClient()._get_api_key() or ""
    except Exception:
        return ""


def _uid_of(token: str) -> str:
    from agent_runtimes.sessions.said import uid_of_token

    return uid_of_token(token)


def _resolve_iam_url() -> str:
    from datalayer_core.utils.urls import DatalayerURLs

    return str(DatalayerURLs.from_environment().iam_url).rstrip("/")


def _resolve_base_url(ai_agents_url: Optional[str]) -> str:
    from datalayer_core.utils.urls import DatalayerURLs

    urls = DatalayerURLs.from_environment(ai_agents_url=ai_agents_url)
    return str(urls.ai_agents_url).rstrip("/")


class ApprovalsClient:
    """The tool approvals of ai-agents, as the person the token names."""

    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        transport: httpx.BaseTransport | None = None,
        iam_url: Optional[str] = None,
    ) -> None:
        #: Where IAM is (the environment's when not said), asked on first use.
        self._iam_url = iam_url
        #: The organizations IAM says the person belongs to, read once; those
        #: ai-agents refused them as an owner of are not asked for again.
        self._organizations: Optional[List[str]] = None
        #: When each was refused (`time.monotonic`): asked again after `NOT_OWNED_RETRY_SECONDS`.
        self._not_owned: Dict[str, float] = {}
        self._token = token
        self._me: Optional[str] = None
        self.base_url = base_url
        if not token:
            raise ApprovalsError(
                "Not signed in: pass --api-key, set DATALAYER_API_KEY, or run 'datalayer sign in'."
            )
        self._client = httpx.Client(
            base_url=base_url,
            headers={"Authorization": f"Bearer {token}"},
            timeout=30.0,
            transport=transport,
        )

    def _request(
        self, method: str, path: str, *, base: str = API_PATH, **kwargs: Any
    ) -> dict[str, Any]:
        try:
            response = self._client.request(method, f"{base}{path}", **kwargs)
        except httpx.HTTPError as exc:
            raise ApprovalsError(f"ai-agents did not answer: {exc}") from exc
        if response.status_code >= 400:
            try:
                detail = response.json().get("detail")
            except Exception:
                detail = None
            raise ApprovalsError(
                f"ai-agents answered {response.status_code}: {detail or response.text[:200]}",
                status=response.status_code,
            )
        return response.json()

    @property
    def token(self) -> str:
        """The bearer this client signs with: what its live line signs with too."""
        return self._token

    @property
    def me(self) -> str:
        """Whose the token is, by uid: asked of IAM once (``GET /whoami``), as the welcome line asks who signs in.

        What tells a call the person settles from one they asked; ai-agents
        decides who may. When IAM does not say, what the token says of itself
        (``""`` for a key that says nobody).
        """
        if self._me is None:
            try:
                self._me = self.whoami()
            except ApprovalsError:
                self._me = _uid_of(self._token)
        return self._me

    def _iam(self) -> str:
        if self._iam_url is None:
            self._iam_url = _resolve_iam_url()
        return self._iam_url

    def whoami(self) -> str:
        """The uid of the person the token is, as IAM says it."""
        try:
            response = self._client.get(f"{self._iam()}{WHOAMI_PATH}")
        except httpx.HTTPError as exc:
            raise ApprovalsError(f"IAM did not answer: {exc}") from exc
        if response.status_code != 200:
            raise ApprovalsError(
                f"IAM answered {response.status_code}", status=response.status_code
            )
        try:
            uid = str(((response.json() or {}).get("profile") or {}).get("uid") or "")
        except (ValueError, AttributeError, TypeError) as exc:
            raise ApprovalsError("IAM said a profile that cannot be read") from exc
        if not uid:
            raise ApprovalsError("IAM named nobody for this token")
        return uid

    def not_an_owner_of(self, org: str) -> None:
        """Note that ai-agents refused this person an organization's held calls: left unasked for a while."""
        self._not_owned[org] = time.monotonic()

    def owned_organizations(self) -> List[str]:
        """The organizations whose held calls this person is not known to be refused: those their live line asks for."""
        try:
            return [org for org in self.organizations() if org not in self._not_owned]
        except ApprovalsError:
            return []

    def organizations(self) -> List[str]:
        """The organizations the person belongs to, by uid, as IAM says them; read once."""
        if self._organizations is not None:
            return self._organizations
        try:
            response = self._client.get(f"{self._iam()}{MEMBERSHIPS_PATH}")
        except httpx.HTTPError as exc:
            raise ApprovalsError(f"IAM did not answer: {exc}") from exc
        if response.status_code != 200:
            raise ApprovalsError(
                f"IAM answered {response.status_code}", status=response.status_code
            )
        try:
            memberships = list((response.json() or {}).get("memberships") or [])
        except (ValueError, AttributeError, TypeError) as exc:
            raise ApprovalsError("IAM said memberships that cannot be read") from exc
        self._organizations = [
            str(entry.get("uid"))
            for entry in memberships
            if isinstance(entry, dict)
            and entry.get("type") == "organization"
            and entry.get("uid")
        ]
        return self._organizations

    def list(
        self,
        *,
        status: Optional[str] = "pending",
        agent_id: Optional[str] = None,
        tool_name: Optional[str] = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"limit": limit}
        if status:
            params["status"] = status
        if agent_id:
            params["agent_id"] = agent_id
        if tool_name:
            params["tool_name"] = tool_name
        return list(self._request("GET", "", params=params).get("approvals") or [])

    def get(self, approval_id: str) -> dict[str, Any]:
        """One approval, decided or not."""
        data = self._request("GET", f"/{approval_id}")
        return dict(data.get("approval") or data)

    def resolve_id(self, ref: str) -> str:
        """The whole id of what waits that *ref* names (itself or its start): an approval, or a held call."""
        ref = ref.strip()
        if not ref:
            raise ApprovalsError("Name an approval by its id.")
        ids = [entry.uid for entry in self.waiting(self.me)[0]]
        if ref in ids:
            return ref
        matches = [i for i in ids if i.startswith(ref)]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            raise ApprovalsError(
                f"'{ref}' starts {len(matches)} pending approvals: give more of its id."
            )
        # Not pending (or not a prefix): ai-agents says what it is.
        return ref

    def decide(
        self, approval_id: str, *, approve: bool, note: Optional[str]
    ) -> dict[str, Any]:
        verb = "approve" if approve else "reject"
        body = {"note": note} if note else {}
        return dict(
            self._request("POST", f"/{approval_id}/{verb}", json=body).get("approval")
            or {}
        )

    def holds(
        self,
        *,
        level: str,
        status: Optional[str] = "pending",
        limit: int = 50,
        org: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """The calls the gateway holds that this token reads at a level (``personal``, ``asked``, or ``organization`` with the ``org`` the person owns)."""
        params: dict[str, Any] = {"level": level, "limit": limit}
        if org:
            params["org"] = org
        if status:
            params["status"] = status
        return list(
            self._request("GET", "", base=HOLDS_PATH, params=params).get("items") or []
        )

    def hold(self, hold_id: str, *, level: str, org: str = "") -> Dict[str, Any]:
        """One hold as it stands now, settled or not, read at the level it was listed at; ``{}`` when not found."""
        return next(
            (
                dict(item)
                for item in self.holds(
                    level=level, status=None, limit=200, org=org or None
                )
                if str(item.get("id")) == hold_id
            ),
            {},
        )

    def organization_holds(
        self, status: Optional[str] = "pending"
    ) -> Tuple[List[Tuple[str, Dict[str, Any]]], List[str]]:
        """The held calls of the organizations the person owns (pending, or all with ``status=None``), each with its organization, and what could not be read.

        The person's organizations are IAM's to say; ai-agents answers the
        held calls of one they own and refuses (403) one they do not, which
        is then no longer asked for. Anything else (IAM or ai-agents not
        answering) is said, and asked again at the next read.
        """
        try:
            organizations = self.organizations()
        except ApprovalsError as refused:
            return [], [
                f"The organizations you own could not be read ({refused}): "
                "the calls they hold for their owners are not listed."
            ]
        found: List[Tuple[str, Dict[str, Any]]] = []
        unread: List[str] = []
        for org in organizations:
            refused_at = self._not_owned.get(org)
            if refused_at is not None:
                if time.monotonic() - refused_at < NOT_OWNED_RETRY_SECONDS:
                    continue
                # Asked again: they may have been made an owner since.
                del self._not_owned[org]
            try:
                holds = self.holds(
                    level=LEVEL_ORGANIZATION, status=status, limit=200, org=org
                )
            except ApprovalsError as refused:
                if refused.status == 403:
                    # A member's, not an owner's: nothing of it is theirs to settle.
                    self._not_owned[org] = time.monotonic()
                else:
                    unread.append(
                        f"The calls the organization {org} holds could not be read: {refused}"
                    )
                continue
            found += [(org, hold) for hold in holds]
        return found, unread

    def _held(
        self, me: str, status: Optional[str] = "pending"
    ) -> Tuple[List[Waiting], Dict[str, Dict[str, Any]], List[str]]:
        """The held calls this token reads, the holds by their task, and what could not be read."""
        unread: List[str] = []

        def read(what: str, level: str) -> List[Dict[str, Any]]:
            try:
                return self.holds(level=level, status=status, limit=200)
            except ApprovalsError as refused:
                unread.append(f"{what} could not be read: {refused}")
                return []

        asked = read("Your calls an organization holds for its owners", LEVEL_ASKED)
        personal = read("The calls the gateway holds for you", LEVEL_PERSONAL)
        owned, not_read = self.organization_holds(status)
        unread += not_read
        found: List[Waiting] = []
        seen: set[str] = set()
        for level, holds in (
            # Their own calls first: one an organization they own holds is
            # theirs to read, never to settle.
            (LEVEL_ASKED, [("", hold) for hold in asked]),
            (LEVEL_PERSONAL, [("", hold) for hold in personal]),
            (LEVEL_ORGANIZATION, owned),
        ):
            for org, hold in holds:
                uid = str(hold.get("id") or "")
                if not uid or uid in seen:
                    continue
                if level == LEVEL_PERSONAL and hold.get("kind") == "step_up":
                    # A person's own step-up is the tool approval that asks
                    # it: listed once, as that. Its hold still reads pending
                    # once answered, until the call is made again.
                    continue
                seen.add(uid)
                found.append(waiting_of_hold(hold, me, level, org))
        by_task = {
            str(hold.get("taskId")): hold
            for hold in (*personal, *asked)
            if hold.get("taskId")
        }
        return found, by_task, unread

    def held(
        self, me: str, status: Optional[str] = "pending"
    ) -> Tuple[List[Waiting], List[str]]:
        """The calls the gateway holds that this token reads (pending, or all with ``status=None``), and what it could not read, in sentences.

        The person's own (``level=personal``), their own calls an
        organization holds for its owners (``level=asked``, read and never
        settled), and the held calls of the organizations they own
        (``level=organization&org=``), which they settle.
        """
        found, _, unread = self._held(me, status)
        return found, unread

    def waiting(
        self, me: str, status: Optional[str] = "pending"
    ) -> Tuple[List[Waiting], List[str]]:
        """Everything pending that this token reads (or, with ``status=None``, decided too), and what it could not read, in sentences.

        The person's tool approvals and the deferrals whose policy names them
        (``GET /tool-approvals``), and the calls the gateway holds
        (:meth:`held`). A step-up of the person's own is listed once, as the
        tool approval that asks it, and knows its session by its hold. A
        route that refuses is said, never raised: the others are still read.
        """
        held, by_task, unread = self._held(me, status)
        try:
            approvals = self.list(status=status, limit=200)
        except ApprovalsError as refused:
            approvals = []
            unread.insert(
                0, f"The approvals that wait on you could not be read: {refused}"
            )
        found = [waiting_of_approval(record, me, by_task) for record in approvals]
        seen = {entry.uid for entry in found}
        found += [entry for entry in held if entry.uid not in seen]
        return [entry for entry in found if entry.uid], unread

    def settle(self, entry: Waiting, *, approve: bool, note: Optional[str]) -> str:
        """Settle what waits; what it became (``approved``, ``rejected``).

        One door for both (``/tool-approvals/{id}/approve|reject``): ai-agents
        settles an approval or a held call by its id, and says who may.
        """
        decided = self.decide(entry.uid, approve=approve, note=note)
        return str(decided.get("status") or ("approved" if approve else "rejected"))

    def became(self, entry: Waiting) -> Became:
        """What a call that waited became, the note left with it and who decided; ``decided`` when it cannot be read."""
        try:
            if entry.source == HOLD_SOURCE:
                found = self.hold(entry.uid, level=entry.level, org=entry.org)
                return status_of_hold(found) if found else Became("decided")
            record = self.get(entry.uid)
        except ApprovalsError:
            return Became("decided")
        return Became(
            str(record.get("status") or "decided"),
            str(record.get("note") or ""),
            str(record.get("resolved_by") or ""),
        )

    def resolve_hold(
        self, hold_id: str, *, approve: bool, note: Optional[str]
    ) -> dict[str, Any]:
        """Settle a call the gateway holds: ai-agents says whether this token may."""
        return self._request(
            "POST",
            f"/{hold_id}/resolve",
            base=HOLDS_PATH,
            json={"outcome": "allow" if approve else "deny", "note": note or ""},
        )


def _args_summary(args: Any, width: int = 60) -> str:
    if not args:
        return ""
    text = (
        json.dumps(args, sort_keys=True, ensure_ascii=False)
        if not isinstance(args, str)
        else args
    )
    return text if len(text) <= width else text[: width - 1] + "…"


def _render(approvals: list[dict[str, Any]], *, out: Console) -> None:
    """The approvals as a table that reads in a terminal of ordinary width.

    The id is what the person copies to decide, so it is never folded; what
    is asked (the reason, else the arguments) folds in the last column. The
    status, the kind and who decided are columns only when a row has one
    worth reading (a decided approval, a deferred call), and the two commands
    that decide are said under the table while something is still pending.
    """
    if not approvals:
        out.print("No tool approvals.")
        return
    decided = any(str(a.get("status") or "pending") != "pending" for a in approvals)
    kinds = any(str(a.get("kind") or "tool") != "tool" for a in approvals)
    by = any(a.get("resolved_by") for a in approvals)
    table = Table(show_header=True, header_style="bold")
    table.add_column("Id", no_wrap=True)
    if decided:
        table.add_column("Status", no_wrap=True)
    if by:
        table.add_column("By", overflow="fold")
    if kinds:
        table.add_column("Kind", no_wrap=True)
    table.add_column("Tool", overflow="fold")
    table.add_column("Agent", overflow="fold")
    table.add_column("Asked", no_wrap=True)
    table.add_column("What", overflow="fold")
    for a in approvals:
        table.add_row(
            str(a.get("uid", "")),
            *([str(a.get("status", ""))] if decided else []),
            *([str(a.get("resolved_by") or "")] if by else []),
            *([str(a.get("kind") or "tool")] if kinds else []),
            str(a.get("tool_name", "")),
            str(a.get("agent_id", "")),
            str(a.get("created_at", ""))[:16].replace("T", " "),
            str(a.get("reason") or "") or _args_summary(a.get("tool_args")),
        )
    out.print(table)
    if any(str(a.get("status") or "pending") == "pending" for a in approvals):
        out.print(
            "Decide: `agent approvals approve <id>` or `agent approvals reject <id>` "
            "(the start of an id is enough); `agent approvals show <id>` says the whole call."
        )


def _record_of_held(entry: Waiting) -> Dict[str, Any]:
    """A call the gateway holds as the list shows it: who settles it said where an approval says its arguments."""
    if entry.status != "pending":
        what = entry.note
    elif not entry.settles:
        what = f"waits on {entry.waits_on}: not yours to settle"
    elif entry.org:
        what = f"held for the organization {entry.org}: yours to settle, as an owner"
    else:
        what = entry.reason or "held for you"
    return {
        "uid": entry.uid,
        "status": entry.status,
        "kind": entry.kind,
        "source": HOLD_SOURCE,
        "tool_name": entry.tool,
        "tool_args": entry.args,
        "agent_id": entry.agent,
        "session_uid": entry.session,
        "org_uid": entry.org,
        "asker_uid": entry.asker,
        "asker_handle": entry.asker_handle,
        "layer": entry.layer,
        "rule": entry.rule,
        "settled_by": entry.settled_by,
        "note": entry.note,
        "created_at": entry.created,
        "expires_at": entry.expires,
        "resolved_by": entry.decided_by,
        "settles": entry.settles,
        "reason": what,
    }


def record_of(entry: Waiting, *, me: str = "") -> Dict[str, Any]:
    """Everything known of a call that waits or waited, as ``--json`` prints it."""
    return {
        **asdict(entry),
        "resolvers": list(entry.resolvers),
        "waits_on": "you" if entry.settles else entry.waits_on,
        "expires_in": relative(entry.expires) if entry.expires else "",
        "layer_words": LAYER_WORDS.get(entry.layer, ""),
        "asked_by_you": bool(me) and entry.asker == me,
    }


def state_line(entry: Waiting, *, me: str = "") -> str:
    """Where a call stands, in a sentence: on whom it waits, or what it became and by whom."""
    if entry.status == "pending":
        return (
            "Waits on your approval."
            if entry.settles
            else f"Waits on {entry.waits_on}: not yours to settle."
        )
    by = Became(entry.status, entry.note, entry.decided_by).by_words(me)
    said = f" by {by}" if by else ""
    note = f": {entry.note}" if entry.note else ""
    return f"{entry.status.capitalize()}{said}{note}"


def matches(entry: Waiting, *, session: Optional[str], agent: Optional[str]) -> bool:
    """Whether a call is of the session and the agent asked for (each by its uid; an agent also by its name)."""
    if session and entry.session != session:
        return False
    return not agent or agent in (entry.agent, entry.agent_uid, entry.runtime)


def _client(api_key: Optional[str], ai_agents_url: Optional[str]) -> ApprovalsClient:
    return ApprovalsClient(_resolve_base_url(ai_agents_url), _resolve_token(api_key))


API_KEY_OPTION = typer.Option(
    None,
    "--api-key",
    help="Your Datalayer token (default: DATALAYER_API_KEY, then the token `datalayer sign in` keeps).",
)
AI_AGENTS_URL_OPTION = typer.Option(
    None,
    "--ai-agents-url",
    help="ai-agents' address (default: DATALAYER_AI_AGENTS_URL).",
)


@app.callback()
def tool_approvals_callback(ctx: typer.Context) -> None:
    """List, approve and reject the tool calls waiting on your approval."""
    if ctx.invoked_subcommand is None:
        typer.echo(ctx.get_help())


SESSION_OPTION = typer.Option(
    None, "--session", help="Only the calls asked in this session, by its uid."
)
AGENT_OPTION = typer.Option(
    None, "--agent", "-a", help="Only this agent's, by its id, uid or name."
)


@app.command(name="ls")
def tool_approvals_list(
    status: str = typer.Option(
        "pending",
        "--status",
        "-s",
        help="pending (default), approved, rejected, expired, or all.",
    ),
    everything: bool = typer.Option(
        False, "--all", help="Decided ones too, held calls included, with who decided."
    ),
    agent_id: Optional[str] = AGENT_OPTION,
    session: Optional[str] = SESSION_OPTION,
    tool_name: Optional[str] = typer.Option(
        None, "--tool", "-t", help="Only this tool's."
    ),
    limit: int = typer.Option(50, "--limit", "-n", min=1, max=200),
    as_json: bool = typer.Option(False, "--json", help="Print the records as JSON."),
    api_key: Optional[str] = API_KEY_OPTION,
    ai_agents_url: Optional[str] = AI_AGENTS_URL_OPTION,
) -> None:
    """List the calls that wait on an approval, yours and those you may settle."""
    unread: List[str] = []
    if everything:
        status = "all"
    try:
        client = _client(api_key, ai_agents_url)
        approvals = [
            record
            for record in client.list(
                status=None if status == "all" else status,
                # An agent's uid or name is matched on the held calls, below.
                tool_name=tool_name,
                limit=limit,
            )
            if (not session or record.get("session_uid") == session)
            and (
                not agent_id
                or agent_id in (record.get("agent_id"), record.get("runtime_name"))
            )
        ]
        if status == "pending" or everything:
            held, unread = client.held(client.me, None if everything else "pending")
            approvals += [
                _record_of_held(entry)
                for entry in held
                if (not tool_name or entry.tool == tool_name)
                and matches(entry, session=session, agent=agent_id)
            ]
    except ApprovalsError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1) from exc
    if as_json:
        typer.echo(json.dumps(approvals, indent=2, default=str))
        for sentence in unread:
            typer.echo(sentence, err=True)
        return
    _render(approvals, out=console)
    for sentence in unread:
        console.print(sentence, style="yellow", markup=False, highlight=False)


def find(client: ApprovalsClient, ref: str) -> Waiting:
    """The one call ``ref`` names (its id or its start), waiting first, then decided."""
    ref = ref.strip()
    if not ref:
        raise ApprovalsError("Name a call by its id.")
    for status in ("pending", None):
        entries, unread = client.waiting(client.me, status)
        named = [e for e in entries if e.uid == ref] or [
            e for e in entries if e.uid.startswith(ref)
        ]
        if len(named) == 1:
            return named[0]
        if len(named) > 1:
            raise ApprovalsError(
                f"'{ref}' starts {len(named)} calls: give more of its id."
            )
    why = f" ({'; '.join(unread)})" if unread else ""
    raise ApprovalsError(f"No call '{ref}' among those you read{why}.")


@app.command(name="show")
def tool_approvals_show(
    approval_id: str = typer.Argument(..., help="The call's id, or the start of it."),
    as_json: bool = typer.Option(False, "--json", help="Print the record as JSON."),
    api_key: Optional[str] = API_KEY_OPTION,
    ai_agents_url: Optional[str] = AI_AGENTS_URL_OPTION,
) -> None:
    """Show one call that waits, or waited, and who settles it."""
    try:
        client = _client(api_key, ai_agents_url)
        entry = find(client, approval_id)
    except ApprovalsError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1) from exc
    if as_json:
        typer.echo(json.dumps(record_of(entry, me=client.me), indent=2, default=str))
        return
    say = console.print
    say(f"{entry.tool or 'A call'} ({entry.uid})", style="bold", markup=False)
    say(f"  {state_line(entry, me=client.me)}", markup=False, highlight=False)
    say(f"  Kind: {entry.kind}", markup=False, highlight=False)
    for line in card_lines(entry, me=client.me):
        say(f"  {line}", markup=False, highlight=False)
    if entry.created:
        say(f"  Asked: {relative(entry.created)}", markup=False, highlight=False)
    if entry.held and entry.status == "pending":
        say(
            "  The turn that asked has ended: approved, the call runs at the asker's "
            "next message in its session.",
            markup=False,
        )


async def watch(
    client: ApprovalsClient,
    feed: Any,
    emit: Any,
    *,
    session: Optional[str] = None,
    agent: Optional[str] = None,
    stop: Optional[Any] = None,
    live_every: float = 30.0,
    lost_every: float = 5.0,
) -> None:
    """
    Say each call as it comes to wait, and what each becomes, until stopped.

    Parameters
    ----------
    client : ApprovalsClient
        Reads the list, with the person's own sign-in.
    feed : ApprovalsFeed
        The person's live line: the list is read when it says something changed.
    emit : Callable[[str, Waiting, Optional[Became]], None]
        Told ``waiting`` with a call that came to wait, its status with the
        call and what it became once decided, and ``note`` with a sentence
        (the live line lost or back, something that could not be read).
    session : str, optional
        Only the calls of this session.
    agent : str, optional
        Only this agent's.
    stop : asyncio.Event, optional
        Ends the watch when set.
    live_every : float
        The seconds between two reads while the line is live.
    lost_every : float
        The seconds between two reads while the line is lost.
    """
    import asyncio

    from agent_runtimes.commands.approvals_feed import follow

    known: Dict[str, Waiting] = {}
    unread_said: set[str] = set()

    async def read() -> None:
        nonlocal unread_said
        entries, unread = await asyncio.to_thread(client.waiting, client.me)
        for sentence in unread:
            if sentence not in unread_said:
                emit("note", sentence, None)
        unread_said = set(unread)
        pending = {
            entry.uid: entry
            for entry in entries
            if matches(entry, session=session, agent=agent)
        }
        for uid, entry in pending.items():
            if uid not in known:
                emit("waiting", entry, None)
            known[uid] = entry
        if unread:
            return
        for uid in [uid for uid in known if uid not in pending]:
            entry = known.pop(uid)
            became = await asyncio.to_thread(client.became, entry)
            emit(became.status, entry, became)

    async def say(sentence: str) -> None:
        emit("note", sentence, None)

    await follow(
        feed,
        read,
        say,
        live_every=live_every,
        lost_every=lost_every,
        stop=stop,
        refused=client.not_an_owner_of,
    )


@app.command(name="watch")
def tool_approvals_watch(
    agent_id: Optional[str] = AGENT_OPTION,
    session: Optional[str] = SESSION_OPTION,
    as_json: bool = typer.Option(False, "--json", help="Print one JSON record a line."),
    api_key: Optional[str] = API_KEY_OPTION,
    ai_agents_url: Optional[str] = AI_AGENTS_URL_OPTION,
) -> None:
    """Follow live the calls that come to wait, and what each becomes."""
    import asyncio

    from agent_runtimes.commands.approvals_feed import (
        ApprovalsFeed,
        organization_channel,
    )

    try:
        client = _client(api_key, ai_agents_url)
    except ApprovalsError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1) from exc
    me = client.me

    def emit(event: str, what: Any, became: Optional[Became]) -> None:
        # Piped or redirected, the output is block-buffered: each event is
        # written out as it is said, or a follower reads nothing for minutes.
        try:
            _emit(event, what, became)
        finally:
            console.file.flush()

    def _emit(event: str, what: Any, became: Optional[Became]) -> None:
        if as_json:
            record = (
                {"event": "note", "note": what}
                if event == "note"
                else {
                    "event": event,
                    **record_of(what, me=me),
                    **(
                        {"decided_by": became.by, "note": became.note} if became else {}
                    ),
                }
            )
            typer.echo(json.dumps(record, default=str))
            return
        if event == "note":
            console.print(what, style="yellow", markup=False, highlight=False)
            return
        if event == "waiting":
            console.print(
                f"🔒 {what.tool or 'A call'} ({what.uid})", style="bold", markup=False
            )
            console.print(f"  {state_line(what, me=me)}", markup=False, highlight=False)
            for line in card_lines(what, me=me):
                console.print(f"  {line}", markup=False, highlight=False)
            return
        by = became.by_words(me) if became else ""
        note = f": {became.note}" if became and became.note else ""
        console.print(
            f"{'✓' if event == 'approved' else '✗'} {what.tool or 'A call'} ({what.uid}) "
            f"{event}{f' by {by}' if by else ''}{note}",
            markup=False,
            highlight=False,
        )

    feed = ApprovalsFeed(
        client.base_url,
        client.token,
        channels=lambda: [
            organization_channel(org) for org in client.owned_organizations()
        ],
    )

    async def run() -> None:
        try:
            await watch(client, feed, emit, session=session, agent=agent_id)
        finally:
            await feed.close()

    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass


def _decide(
    ref: str,
    *,
    approve: bool,
    note: Optional[str],
    api_key: Optional[str],
    ai_agents_url: Optional[str],
) -> None:
    try:
        client = _client(api_key, ai_agents_url)
        approval_id = client.resolve_id(ref)
        record = client.decide(approval_id, approve=approve, note=note)
    except ApprovalsError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1) from exc
    console.print(
        f"{'Approved' if approve else 'Rejected'} {record.get('tool_name') or 'the tool call'}"
        f" ({approval_id}) for {record.get('agent_id') or 'the agent'}."
    )


@app.command(name="approve")
def tool_approvals_approve(
    approval_id: str = typer.Argument(
        ..., help="The approval's id, or the start of it."
    ),
    note: Optional[str] = typer.Option(
        None, "--note", help="A note kept with the decision."
    ),
    api_key: Optional[str] = API_KEY_OPTION,
    ai_agents_url: Optional[str] = AI_AGENTS_URL_OPTION,
) -> None:
    """Approve a call that waits on you, so that its run goes on."""
    _decide(
        approval_id,
        approve=True,
        note=note,
        api_key=api_key,
        ai_agents_url=ai_agents_url,
    )


@app.command(name="reject")
def tool_approvals_reject(
    approval_id: str = typer.Argument(
        ..., help="The approval's id, or the start of it."
    ),
    note: Optional[str] = typer.Option(
        None, "--note", help="A note kept with the decision (the agent is told it)."
    ),
    api_key: Optional[str] = API_KEY_OPTION,
    ai_agents_url: Optional[str] = AI_AGENTS_URL_OPTION,
) -> None:
    """Reject a call that waits on you, so that its run is refused it."""
    _decide(
        approval_id,
        approve=False,
        note=note,
        api_key=api_key,
        ai_agents_url=ai_agents_url,
    )
