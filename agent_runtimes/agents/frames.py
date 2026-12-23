# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The contexts the agent an agent extends works under.

An agent names its contexts — the Frames of the catalogue, or its
organization's own (``org-…``) — in its ``context``. Its agent is told them
(`agentspecs.frames.render_frames`) after its own prompt and before the
agent's instructions, as the organization reads them: the version its
owners saved in place of the catalogue's, and its own beside.

The organization's Frames are kept by IAM
(``GET /api/iam/v1/organizations/{uid}/frames``) and read with the caller's
token, as the plugins it turned off are. An organization that changed
nothing reads the catalogue's. What cannot be read — no token, IAM
unreachable or refusing, an answer of the wrong shape — is said and stops the
agent: an agent never works under the catalogue's version in place of
its organization's without anybody knowing.

An agent works under the contexts of whom it is billed to (its owner): a
person's own, a team's over its organization's, or an organization's
(`read_owner_frames`). On the platform nobody's token reads them at launch:
the Operator reads what is in force for the owner from IAM, as a platform
service, and its companion hands it to this runtime over the pod's own
channel (`keep_handed_frames`, ``PUT /api/v1/agents/contexts``). What was
handed is what `read_organization_frames` answers, whoever opens the agent —
a collaborator, or nobody for an always-on agent — and a person's contexts are
never read with another person's token.

An organization's owners may disable a context of the catalogue, one by one:
IAM answers those beside the Frames, as ``disabled``, and an IAM that does not
yet answers none. An agent naming a disabled context is not refused: it
runs without it, without what a context it names inherits from it, and that
is said (`frames_left_out`): logged here, kept in the record of each session
(`guards.AgentChecks.preflight`), and reported by `agent specs validate`.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, FrozenSet, List, Mapping, Optional, Sequence, Union

from agentspecs.frames import (
    FrameError,
    compose_frames,
    frame_lineage,
    frames_with_organization,
    is_organization_frame,
    load_raw_frames,
    render_frames,
)

from agent_runtimes.agents.loading import AgentNotRunnable, frame_id_of

logger = logging.getLogger(__name__)

#: Who an agent's contexts belong to: a person, a team, an organization.
OWNER_KINDS = ("user", "team", "organization")

#: Who manages an owner's own context, as the agent is told.
OWNER_WORDS = {
    "user": "the person you work for",
    "team": "your team",
    "organization": "your organization",
}

#: Who manages an organization's own context, as the agent is told.
ORGANIZATION_OWNER = OWNER_WORDS["organization"]

#: IAM's collection of each kind of owner.
_COLLECTIONS = {"user": "users", "team": "teams", "organization": "organizations"}


class FramesUnread(RuntimeError):
    """The owner's contexts could not be read, in a sentence."""


@dataclass(frozen=True)
class OrganizationFrames:
    """The contexts an agent works under, as IAM keeps them for its owner.

    Its owner is whom it is billed to: an organization (`organization_uid`
    alone, as it always was), a team (its organization's contexts under the
    team's) or a person.
    """

    organization_uid: Optional[str] = None
    """The organization, or a team's organization; None for a person's agent or nobody's."""

    versions: Dict[str, Any] = field(default_factory=dict)
    """The owner's versions of the catalogue's contexts, and its own, by id."""

    disabled: FrozenSet[str] = frozenset()
    """The ids of the catalogue's contexts its organization disabled."""

    owner_kind: Optional[str] = None
    """`user`, `team` or `organization`; unsaid for an organization named by its uid alone."""

    owner_uid: Optional[str] = None
    """The person, the team or the organization."""

    @property
    def kind(self) -> Optional[str]:
        """Whose contexts these are; None when the agent's owner was not said."""
        if self.owner_kind:
            return self.owner_kind
        return "organization" if self.organization_uid else None

    @property
    def own(self) -> List[str]:
        """The ids of its own contexts."""
        return [
            identity for identity in self.versions if is_organization_frame(identity)
        ]


#: An agent whose owner was not said: the catalogue's contexts.
NO_ORGANIZATION = OrganizationFrames()


def _frames_of(
    url: str, *, token: str, timeout: float, unread: str
) -> tuple[Dict[str, Any], FrozenSet[str]]:
    """Read IAM's answer at one route: the contexts kept, and the ids disabled."""
    import httpx

    try:
        response = httpx.get(
            url, headers={"Authorization": f"Bearer {token}"}, timeout=timeout
        )
    except httpx.HTTPError as error:
        raise FramesUnread(
            f"{unread}: IAM could not be reached ({type(error).__name__})."
        ) from None
    if response.status_code != 200:
        raise FramesUnread(f"{unread}: IAM answered {response.status_code}.")
    answer = response.json()
    frames = answer.get("frames")
    disabled = answer.get("disabled", {})
    if not isinstance(frames, dict) or not isinstance(disabled, dict):
        raise FramesUnread(f"{unread}: IAM answered no contexts.")
    return frames, frozenset(disabled)


def read_owner_frames(
    kind: str,
    uid: str,
    *,
    iam_url: str,
    token: Optional[str],
    organization_uid: Optional[str] = None,
    timeout: float = 10.0,
) -> OrganizationFrames:
    """The contexts in force for an owner, read from IAM with the caller's token.

    A person's are their own, and IAM answers them to that person alone. A
    team's are read over its organization's: where the team changed a context,
    or wrote one of its own, the team's comes first. An organization's are
    its own.

    Parameters
    ----------
    kind : str
        ``user``, ``team`` or ``organization``.
    uid : str
        The person, the team or the organization.
    iam_url : str
        IAM's address.
    token : str or None
        The caller's token.
    organization_uid : str, optional
        A team's organization; required for a team.
    timeout : float
        Seconds to wait for IAM.

    Returns
    -------
    OrganizationFrames
        The contexts in force, and the ones disabled.

    Raises
    ------
    FramesUnread
        When they cannot be read.
    ValueError
        For a kind that keeps no contexts.
    """
    if kind not in OWNER_KINDS:
        raise ValueError(f"{kind!r} keeps no contexts: {', '.join(OWNER_KINDS)} do.")
    whose = {
        "user": f"The contexts of the person {uid}",
        "team": f"The contexts of team {uid}",
        "organization": f"The contexts of organization {uid}",
    }[kind]
    unread = f"{whose} were not read"
    if not token:
        raise FramesUnread(
            f"{unread}: nobody signed in, so the agent cannot keep to them."
        )
    base = f"{iam_url.rstrip('/')}/api/iam/v1"
    if kind == "team" and not organization_uid:
        raise FramesUnread(f"{unread}: the team's organization was not said.")
    frames, disabled = _frames_of(
        f"{base}/{_COLLECTIONS[kind]}/{uid}/frames",
        token=token,
        timeout=timeout,
        unread=unread,
    )
    if kind == "organization":
        return OrganizationFrames(uid, frames, disabled)
    if kind == "user":
        return OrganizationFrames(None, frames, disabled, "user", uid)
    under, _ = _frames_of(
        f"{base}/organizations/{organization_uid}/frames",
        token=token,
        timeout=timeout,
        unread=unread,
    )
    return OrganizationFrames(
        organization_uid, {**under, **frames}, disabled, "team", uid
    )


# What the platform handed this runtime at its launch: the contexts in force
# for whom its agent is billed to, or why they were not read. One runtime is
# launched for one owner; kept in memory, read back by nobody.
_handed: Optional[Union[OrganizationFrames, FramesUnread]] = None


def keep_handed_frames(contexts: Mapping[str, Any]) -> Optional[str]:
    """Keep the contexts the Operator read for the agent's owner at launch.

    Parameters
    ----------
    contexts : mapping
        ``{"owner": {"kind", "uid", "organization_uid"}, "frames": {...},
        "disabled": {...}}``, or ``{"owner": {...}, "unread": "<why>"}`` when
        the Operator could not read them: the agent then starts only if it
        names no context.

    Returns
    -------
    str or None
        The owner's kind, or None for an owner that was not said.

    Raises
    ------
    ValueError
        For a shape that is not one of the two: nothing is kept.
    """
    global _handed
    if not isinstance(contexts, Mapping):
        raise ValueError("The contexts handed over are an object.")
    owner = contexts.get("owner")
    if not isinstance(owner, Mapping) or owner.get("kind") not in OWNER_KINDS:
        raise ValueError(
            "The contexts handed over say whose they are: owner.kind is one of "
            f"{', '.join(OWNER_KINDS)}."
        )
    kind = str(owner["kind"])
    uid = str(owner.get("uid") or "").strip()
    if not uid:
        raise ValueError("The contexts handed over say whose they are: owner.uid.")
    organization_uid = str(owner.get("organization_uid") or "").strip() or None
    if kind == "organization":
        organization_uid = uid
    unread = contexts.get("unread")
    if unread:
        _handed = FramesUnread(str(unread))
        return kind
    frames = contexts.get("frames")
    disabled = contexts.get("disabled", {})
    if not isinstance(frames, Mapping) or not isinstance(disabled, Mapping):
        raise ValueError(
            "The contexts handed over hold 'frames' and 'disabled', two objects."
        )
    _handed = OrganizationFrames(
        organization_uid, dict(frames), frozenset(disabled), kind, uid
    )
    return kind


def handed_frames() -> Optional[Union[OrganizationFrames, FramesUnread]]:
    """What the platform handed this runtime, if anything."""
    return _handed


def forget_handed_frames() -> None:
    """Hold nothing handed any more (tests)."""
    global _handed
    _handed = None


def read_organization_frames(
    organization_uid: Optional[str],
    *,
    iam_url: str,
    token: Optional[str],
    timeout: float = 10.0,
) -> OrganizationFrames:
    """The contexts an agent of this runtime works under.

    On the platform, the ones the Operator read for the agent's owner and
    handed over at launch (`keep_handed_frames`), whatever organization and
    token are said here: nobody's token reads them. Anywhere else — a
    terminal, a runtime nothing was handed to — an organization's, read from
    IAM with the caller's token.

    Parameters
    ----------
    organization_uid : str or None
        The organization the agent belongs to; none is read without one.
    iam_url : str
        IAM's address.
    token : str or None
        The caller's token.
    timeout : float
        Seconds to wait for IAM.

    Returns
    -------
    OrganizationFrames
        The owner's versions, its own contexts and the ones disabled; none
        for no organization where nothing was handed.

    Raises
    ------
    FramesUnread
        When there is an owner and its contexts cannot be read.
    """
    if _handed is not None:
        if isinstance(_handed, FramesUnread):
            raise FramesUnread(str(_handed))
        return _handed
    if not organization_uid:
        return NO_ORGANIZATION
    return read_owner_frames(
        "organization", organization_uid, iam_url=iam_url, token=token, timeout=timeout
    )


def no_own_context(ref: str, organization: OrganizationFrames) -> str:
    """Why a context of an owner's own cannot be named, in a sentence without its full stop.

    One sentence for the launch's refusal and for the Required Frame Guard:
    whose the agent is says who has no such context.
    """
    kind = organization.kind
    if kind is None:
        return (
            f"{ref!r} is a context of its owner's own — a person's, a team's or "
            "an organization's — and whom the agent is billed to was not said"
        )
    if frame_id_of(ref) in organization.versions:
        return ""
    if kind == "user":
        return f"Its owner has no context named {ref!r}"
    if kind == "team":
        return (
            f"Neither its team nor its team's organization has a context named {ref!r}"
        )
    return f"Its organization has no context named {ref!r}"


def frames_left_out(
    context: Sequence[str], organization: OrganizationFrames
) -> List[str]:
    """What an agent runs without because its organization disabled it, in sentences.

    Parameters
    ----------
    context : sequence of str
        The agent's ``context``.
    organization : OrganizationFrames
        The contexts of the organization it belongs to.

    Returns
    -------
    list of str
        One sentence for each context it names that is disabled, and for each
        disabled one that a context it names builds on; none when there is none.
    """
    said: List[str] = []
    for ref in context:
        identity = frame_id_of(ref)
        if identity in organization.disabled:
            said.append(
                f"Its organization disabled the context {ref!r}: "
                "the agent runs without it."
            )
            continue
        said.extend(
            f"Its organization disabled the context {parent!r}, which {ref!r} "
            "builds on: the agent runs without what that one brings."
            for parent in frame_lineage(identity)
            if parent in organization.disabled
        )
    return said


def _catalogue_without(disabled: FrozenSet[str]) -> Dict[str, Dict[str, Any]]:
    """The catalogue with no context building on a disabled one: each builds on the nearest that is not."""
    catalogue = load_raw_frames()

    def builds_on(frame: Dict[str, Any]) -> Any:
        ref = frame.get("extends")
        while ref and frame_id_of(str(ref)) in disabled:
            ref = catalogue[frame_id_of(str(ref))].get("extends")
        return ref

    return {
        identity: {**frame, "extends": builds_on(frame)}
        for identity, frame in catalogue.items()
    }


def frames_problems(
    context: Sequence[str], organization: OrganizationFrames
) -> List[str]:
    """What an agent's contexts name that its owner does not have, in sentences."""
    problems: List[str] = []
    for ref in context:
        if not is_organization_frame(ref):
            continue
        problem = no_own_context(ref, organization)
        if problem:
            problems.append(f"{problem}.")
    return problems


def frames_instructions(
    context: Sequence[str], organization: OrganizationFrames
) -> str:
    """What the agent is told of the contexts an agent works under; empty for none.

    Parameters
    ----------
    context : sequence of str
        The agent's ``context``.
    organization : OrganizationFrames
        The contexts of the organization it belongs to.

    Returns
    -------
    str
        The contexts as the organization reads them, in Markdown, without
        the ones it disabled.

    Raises
    ------
    AgentNotRunnable
        When it names a context its organization does not have, or one of
        the organization's contexts cannot be read.
    """
    for sentence in frames_left_out(context, organization):
        logger.warning(
            "%s %s: %s",
            organization.kind or "organization",
            organization.owner_uid or organization.organization_uid,
            sentence,
        )
    kept = [ref for ref in context if frame_id_of(ref) not in organization.disabled]
    if not kept:
        return ""
    problems = frames_problems(kept, organization)
    if problems:
        raise AgentNotRunnable(problems)
    try:
        frames = frames_with_organization(
            organization.versions,
            owner=OWNER_WORDS[organization.kind or "organization"],
            frames=_catalogue_without(organization.disabled)
            if organization.disabled
            else None,
        )
        return render_frames(compose_frames(kept, frames))
    except FrameError as error:
        raise AgentNotRunnable([str(error)]) from None
