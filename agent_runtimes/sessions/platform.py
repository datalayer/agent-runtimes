# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""What a cloud runtime tells the platform of a session's lifecycle, through
Runtimes: the Operator's ``AgentSession`` object.

On Datalayer a session's existence and lifecycle are the Operator's: one
``AgentSession`` object per cloud session, open or paused, reached through
Runtimes' sessions API (``{DATALAYER_RUNTIMES_URL}/api/runtimes/v1/sessions``,
`SESSIONS_PATH`), which names the caller to the Operator. A runtime that
runs on Datalayer (`runtime_locality` says ``cloud``) and knows where Runtimes
is calls it whenever a session of an account is opened, paused, resumed or
ended (`credentials_of`): with the **person's bearer** for a session a person
opened as themselves, with the **runtime's proof** of its deployment
(``X-Datalayer-Runtime-Proof``, `principal.runtime_proof_for_sessions`) for a
session that came **through the deployment** (`THROUGH_THE_DEPLOYMENT`) — the
deployment's principal's (a schedule, an event, another agent) or a host's (a
channel: Slack, Discord, WhatsApp, whose token no service takes for a
person's) — which is the deployment's owner's. A question a person asked
through a client (`sessions.asked`) goes with **both**: its ask token is no
sign-in, and says whose the session is; the proof says it is this runtime, for
that deployment. The platform takes the two together for an opening and a
resume, so the session is the person's own. A local runtime, or a runtime
with no Runtimes URL, does nothing here.

- **Opened** (`open_on_platform`): ``POST …/sessions`` with what the
  Operator's opening wants (`opening_of`): ``session_uid``, ``agent_uid``,
  ``runs {kind: agent, agentspecUid, deploymentUid, agentSpecId, harness}``,
  ``placement {engine: datalayer, runtimeUid}``, ``opened_by``, ``purpose``,
  ``mode`` (``team`` or ``session``, fixed for the session's life), ``name``. One that came through the deployment says ``opened_by:
  principal:<uid>`` or ``host:<the person's uid>`` and ``owner:
  {principalUid}`` (the principal it runs as); the Operator, which verifies
  the proof, names the deployment's owner as the session's. Awaited before the session's
  first run, so no event of the session reaches ai-agents before the
  Operator knows it; a refusal or a failure is one warning, never an error
  of the session.
- **Forked** (`fork_opening`, `post_opening`): a fork is a session like any
  other, opened with its source's agent, runs, place and opener under its
  own uid and name, awaited before it is answered: the Operator lists it,
  renames and ends it, and keeps its conversation as it keeps the others'.
- **Paused, resumed, renamed** (`report`, `report_with`): ``PATCH
  …/sessions/{session_uid}`` with ``{state: paused | open}`` or ``{name}``,
  fire-and-forget as the session events are.
- **Ended** (`end_on_platform`): ``PATCH …/sessions/{session_uid}
  {state: ended, why}``, awaited: the Operator exports the conversation from
  this runtime by calling its ``DELETE …/sessions/{session_uid}`` with the
  runtime's own token, keeps it as an ended conversation and deletes its
  object; the caller is answered what the Operator answered. One writer of
  the ended conversation: a ``DELETE`` on a cloud runtime by anybody but the
  platform goes through here, the platform's deletes locally.

Who goes through here (`credentials_of`): a person with their bearer; a
deployment's principal and a host with the proof of the runtime launched for
that deployment. One of these on a runtime that holds no proof of its
deployment is told in one warning and has no object: nothing stands in for
the proof. A visitor (a host's too) and an embed's visitor are nobody's account and have no
object of the Operator's; the platform itself (the pod, the runtime's own
token) is the Operator calling back.
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Any, Dict, Mapping, Optional, Set, Tuple

from agent_runtimes.sessions.addresses import CLOUD
from agent_runtimes.sessions.capability import kept_mode

logger = logging.getLogger(__name__)

#: The variable that names the platform's Runtimes service: unset, nothing is sent.
RUNTIMES_URL_VARIABLE = "DATALAYER_RUNTIMES_URL"

#: The variable that names this runtime to the platform (`placement.runtimeUid`).
RUNTIME_ID_VARIABLE = "DATALAYER_RUNTIME_ID"

#: Runtimes' sessions API, under its URL: the Operator's ``AgentSession`` objects.
SESSIONS_PATH = "/api/runtimes/v1/sessions"

#: How long an opening is waited for before the session runs anyway.
OPEN_TIMEOUT_SECONDS = 10.0

#: How long a pause's or a resume's report may take before it is let go.
REPORT_TIMEOUT_SECONDS = 5.0

#: How long an end is waited for: the Operator exports the conversation from
#: this runtime meanwhile (its own export waits up to 120 s).
END_TIMEOUT_SECONDS = 150.0

#: The caller whose sessions the Operator keeps objects of by their bearer.
PERSON = "person"

#: The callers whose sessions came through a deployment, and are the
#: Operator's by the proof of the runtime launched for it: the deployment's
#: principal, and a host (a channel's installation, for its linked person).
THROUGH_THE_DEPLOYMENT = ("principal", "host")

#: What the runtime says of a person's session by its proof alone.
COUNTS = frozenset({"turns", "usage", "active"})

#: A transport standing in for the network (a test); ``None`` for httpx's own.
_TRANSPORT: Optional[Any] = None

#: The reports in flight, held so that none is collected before it is done.
_REPORTING: Set["asyncio.Task[Any]"] = set()


class PlatformUnreachable(RuntimeError):
    """Runtimes did not answer, said in a sentence."""


class PlatformRefused(RuntimeError):
    """The Operator refused a session this runtime holds, said in a sentence."""


def use_platform_transport(transport: Optional[Any]) -> None:
    """What the calls go through: an ``httpx`` transport standing in for
    Runtimes in a test; ``None`` puts the network back.
    """
    global _TRANSPORT
    _TRANSPORT = transport


def runtimes_url() -> str:
    """Where the platform's Runtimes is, as configured; ``""`` when none is."""
    return (os.environ.get(RUNTIMES_URL_VARIABLE) or "").strip().rstrip("/")


def runtime_uid() -> str:
    """The uid of this runtime as the platform names it; ``""`` on a machine."""
    return (os.environ.get(RUNTIME_ID_VARIABLE) or "").strip()


def on_platform() -> bool:
    """Whether this runtime's sessions are the Operator's: a cloud runtime
    that knows where Runtimes is.
    """
    from agent_runtimes.sessions.agents import runtime_locality

    return bool(runtimes_url()) and runtime_locality() == CLOUD


def _headers(bearer: str) -> Dict[str, str]:
    return {
        "Authorization": bearer
        if bearer.lower().startswith("bearer ")
        else f"Bearer {bearer}"
    }


def credentials_of(
    caller: Any, bearer: str, deployment_uid: str = ""
) -> Dict[str, str]:
    """What a caller's call on a session goes through Runtimes with, as
    headers; ``{}`` when it does not go through Runtimes.

    On the platform: a person's bearer; for a deployment's principal and for
    a host, the proof of the runtime launched for that deployment
    (`principal.runtime_proof_for_sessions`), which the Operator verifies and
    reads the deployment's owner from — ``{}`` when this runtime holds none
    for it. The platform itself (the pod, the runtime's own token: the
    Operator calling back), a visitor and an embed's visitor act on this
    runtime alone.
    """
    if not on_platform():
        return {}
    from agent_runtimes.agents.principal import runtime_proof_for_sessions
    from agent_runtimes.sessions.asked import is_ask_token

    kind = getattr(caller, "kind", "")
    if kind == PERSON and is_ask_token(bearer):
        proof = runtime_proof_for_sessions(deployment_uid, runtimes_url())
        if not proof:
            logger.warning(
                "A question asked through a client is not told to the platform: this runtime holds no proof of the deployment %s.",
                deployment_uid or "(none)",
            )
            return {}
        return {**_headers(bearer), **proof}
    if kind == PERSON:
        return _headers(bearer) if bearer else {}
    if kind in THROUGH_THE_DEPLOYMENT:
        return runtime_proof_for_sessions(deployment_uid, runtimes_url())
    return {}


def credentials_of_call(live: Any, caller: Any, bearer: str) -> Dict[str, str]:
    """What a caller's call on a session this runtime holds goes through
    Runtimes with: the proof, for a session that came through the deployment
    and a caller who is a person, its principal or a host (`credentials_of_session`);
    else what the caller's own call goes with (`credentials_of`) — nothing for
    the platform itself, whose call acts here.
    """
    opened = getattr(live.opened_by, "kind", "")
    if opened in THROUGH_THE_DEPLOYMENT and getattr(caller, "kind", "") in (
        PERSON,
        *THROUGH_THE_DEPLOYMENT,
    ):
        return credentials_of_session(live, bearer)
    return credentials_of(caller, bearer, str(live.deployment_uid or ""))


def through_runtimes(caller: Any, bearer: str, deployment_uid: str = "") -> bool:
    """Whether a caller's call on a session goes through Runtimes
    (`credentials_of` says with what).
    """
    return bool(credentials_of(caller, bearer, deployment_uid))


def is_team_turn(live: Any) -> bool:
    """Whether a session was started by a turn of an agent team: it runs a
    member's turns in the team's session (``runs_on.kind`` is
    `agent_teams.mentions.contract.RELAYED`). Its poster is a person whose
    mention ai-agents signed: no sign-in of theirs ever reaches this runtime.
    """
    from agent_teams.mentions.contract import RELAYED

    runs_on = getattr(live, "runs_on", None) or {}
    return isinstance(runs_on, Mapping) and runs_on.get("kind") == RELAYED


def off_the_platform(live: Any) -> bool:
    """Whether a session a team's turn started is kept on this runtime alone:
    the runtime holds no proof of the deployment the session is of (an
    agent its owner runs with no deployment, a runtime not given its proof
    yet), so the Operator has no object for it and ai-agents would refuse
    its events (404). Nothing of it is sent to the platform; its owner
    reads it from the runtime, as any session held there.
    """
    return is_team_turn(live) and on_platform() and not credentials_of_session(live, "")


def credentials_of_session(live: Any, bearer: str) -> Dict[str, str]:
    """What a call on a session this runtime holds goes through Runtimes
    with, by who opened it: the proof for one that came through the
    deployment, whoever of its callers acts on it now (a host's linked
    person, signed in on the web, as the host); the proof too for one a
    team's turn started (`is_team_turn`: its poster's sign-in is not here,
    and it runs as its deployment's principal); else the bearer given, the
    person's who opened it.
    """
    deployment_uid = str(live.deployment_uid or "")
    if is_team_turn(live):
        if not on_platform():
            return {}
        from agent_runtimes.agents.principal import runtime_proof_for_sessions

        return runtime_proof_for_sessions(deployment_uid, runtimes_url())
    return credentials_of(live.opened_by, bearer, deployment_uid)


def opening_of(live: Any) -> Dict[str, Any]:
    """What the Operator's opening takes (`agent_sessions.spec_of`), of a
    session this runtime holds: its uids, what it runs, where it runs, who
    opened it, its purpose, its mode and its name.
    """
    instance: Mapping[str, Any] = getattr(live, "instance", None) or {}
    runs: Dict[str, Any] = {"kind": "agent", "agentSpecId": str(live.agent_spec or "")}
    agentspec_uid = str(instance.get("agentspec_uid") or "")
    if agentspec_uid:
        runs["agentspecUid"] = agentspec_uid
    if live.deployment_uid:
        runs["deploymentUid"] = live.deployment_uid
    harness = live.harness
    if harness:
        runs["harness"] = harness
    opened_by = getattr(live.opened_by, "uid", "") or ""
    kind = getattr(live.opened_by, "kind", "")
    acts_as: Mapping[str, Any] = getattr(live, "acts_as", None) or {}
    team_turn = is_team_turn(live)
    through = kind in THROUGH_THE_DEPLOYMENT or team_turn
    if team_turn:
        # A team's turn runs as its deployment's principal, whoever wrote the
        # message it answers: the session is the deployment's owner's, never
        # the poster's own.
        opened_by = "principal:" + (
            str(acts_as.get("uid") or "") if acts_as.get("kind") == "principal" else ""
        )
    elif through:
        # Who opened it, said with how: no person's uid alone, which reads as a person's own.
        opened_by = f"{kind}:{opened_by}"
    body: Dict[str, Any] = {
        "session_uid": live.uid,
        "agent_uid": live.agent_uid,
        "runs": runs,
        "placement": {"engine": "datalayer", "runtimeUid": runtime_uid()},
        "opened_by": opened_by,
        "purpose": str(instance.get("purpose") or ""),
        "mode": live.info.mode,
    }
    if through:
        # Whose it is, is the Operator's to say, from the proof's deployment:
        # here, the principal it runs as.
        principal = (
            str(acts_as.get("uid") or "") if acts_as.get("kind") == "principal" else ""
        )
        if not principal and kind == "principal":
            principal = getattr(live.opened_by, "uid", "") or ""
        body["owner"] = {"principalUid": principal}
    if live.name:
        body["name"] = live.name
    return body


def opening_of_kept(
    agent_uid: str, session_uid: str, details: Mapping[str, Any], name: str = ""
) -> Dict[str, Any]:
    """What the Operator's opening takes, of a session this runtime keeps
    in its store and does not hold (a fork of one, say): read from the
    details it keeps (`LiveSession._kept_details`) — its agent, its
    instance, who opened it — as `opening_of` reads a held one's.
    """
    instance: Mapping[str, Any] = details.get("instance") or {}
    runs: Dict[str, Any] = {
        "kind": "agent",
        "agentSpecId": str(details.get("agent") or ""),
    }
    if instance.get("agentspec_uid"):
        runs["agentspecUid"] = str(instance["agentspec_uid"])
    if instance.get("deployment_uid"):
        runs["deploymentUid"] = str(instance["deployment_uid"])
    if details.get("harness"):
        runs["harness"] = str(details["harness"])
    opener: Mapping[str, Any] = details.get("opened_by") or {}
    kind, uid = str(opener.get("kind") or ""), str(opener.get("uid") or "")
    through = kind in THROUGH_THE_DEPLOYMENT
    body: Dict[str, Any] = {
        "session_uid": session_uid,
        "agent_uid": agent_uid,
        "runs": runs,
        "placement": {"engine": "datalayer", "runtimeUid": runtime_uid()},
        "opened_by": f"{kind}:{uid}" if through else uid,
        "purpose": str(instance.get("purpose") or details.get("purpose") or ""),
        "mode": kept_mode(details.get("mode"), f"{agent_uid}:{session_uid}"),
    }
    if through:
        body["owner"] = {"principalUid": uid if kind == "principal" else ""}
    if name:
        body["name"] = name
    return body


def fork_opening(source: Mapping[str, Any], forked: Any) -> Dict[str, Any]:
    """The opening of a fork, from its source's (`opening_of`, `opening_of_kept`):
    the same agent, runs, place and opener, under the fork's uid, name and mode.
    """
    body = {
        **dict(source),
        "session_uid": forked.session_uid,
        "mode": forked.mode,
    }
    body.pop("name", None)
    if forked.name:
        body["name"] = forked.name
    return body


async def post_opening(
    address: str, body: Mapping[str, Any], headers: Mapping[str, str]
) -> bool:
    """``POST …/sessions`` with an opening, with what the call goes with
    (`credentials_of`, `credentials_of_session`). Whether the Operator took
    it; a refusal or a failure is one warning, never an error of the session.
    """
    import httpx

    try:
        async with httpx.AsyncClient(
            timeout=OPEN_TIMEOUT_SECONDS, transport=_TRANSPORT
        ) as client:
            answered = await client.post(
                runtimes_url() + SESSIONS_PATH, json=dict(body), headers=dict(headers)
            )
    except Exception as error:  # noqa: BLE001 - said once; the session runs anyway
        logger.warning(
            "Session %s: the platform was not told it opened: %s", address, error
        )
        return False
    if answered.status_code >= 300:
        logger.warning(
            "Session %s: the platform refused its opening (%s): %s",
            address,
            answered.status_code,
            answered.text[:200],
        )
        return False
    return True


async def open_on_platform(live: Any, bearer: str) -> bool:
    """The Operator told of a session opened on this runtime, before its
    first run: ``POST …/sessions`` as the person, or with the runtime's proof
    for one that came through its deployment. Whether it took it; a refusal
    or a failure is one warning, as is such a session on a runtime that holds
    no proof of its deployment. Nothing is sent, and ``False``
    answered, when the session is nobody's account's on the platform.
    """
    headers = credentials_of_session(live, bearer)
    if not headers:
        if off_the_platform(live):
            # Kept here alone, and said nowhere: nothing of it is reported.
            return False
        if (
            on_platform()
            and getattr(live.opened_by, "kind", "") in THROUGH_THE_DEPLOYMENT
        ):
            logger.warning(
                "Session %s: the platform was not told it opened: this runtime holds no proof of the deployment %s.",
                live.address,
                live.deployment_uid or "(none)",
            )
        return False
    return await post_opening(live.address, opening_of(live), headers)


async def send_report(
    session_uid: str, credentials: Mapping[str, str], **changes: Any
) -> bool:
    """Report a change of a session to the Operator, now: ``PATCH
    …/sessions/{session_uid}`` with the changes (``state``, ``why``, ``name``,
    ``active``…), with what the call goes with (`credentials_of`). Whether it
    was taken; a failure is one warning.
    """
    import httpx

    try:
        async with httpx.AsyncClient(
            timeout=REPORT_TIMEOUT_SECONDS, transport=_TRANSPORT
        ) as client:
            answered = await client.patch(
                f"{runtimes_url()}{SESSIONS_PATH}/{session_uid}",
                json=dict(changes),
                headers=dict(credentials),
            )
    except Exception as error:  # noqa: BLE001 - said once; a session never waits on a report
        logger.warning(
            "Session %s: the platform was not told %s: %s", session_uid, changes, error
        )
        return False
    if answered.status_code >= 300:
        logger.warning(
            "Session %s: the platform refused %s (%s): %s",
            session_uid,
            changes,
            answered.status_code,
            answered.text[:200],
        )
        return False
    return True


async def resumed_on_platform(live: Any, bearer: str) -> None:
    """
    Tell the Operator a session held again from this runtime's store is open.

    One awaited ``PATCH …/sessions/{session_uid} {state: open}``. When the
    Operator has no session of that uid (404: one imported onto this runtime
    and never opened there), it is opened there, once, with the name it keeps
    (``POST …/sessions``, `opening_of`): the next resume finds it. Nothing is
    sent when the session is nobody's account's on the platform.

    Parameters
    ----------
    live : LiveSession
        The session, held again and not yet resumed.
    bearer : str
        The token of the person who resumes it.

    Raises
    ------
    PlatformRefused
        When the Operator could not be told: it did not answer, it refused
        the resume, or it has no such session and does not take its opening.
        Resumed here all the same, the session might be listed by nobody,
        and no later resume would open it there: the session stays paused
        in the store, and the next resume asks again.
    """
    import httpx

    headers = credentials_of_session(live, bearer)
    if not headers:
        return
    try:
        async with httpx.AsyncClient(
            timeout=REPORT_TIMEOUT_SECONDS, transport=_TRANSPORT
        ) as client:
            answered = await client.patch(
                f"{runtimes_url()}{SESSIONS_PATH}/{live.uid}",
                json={"state": "open"},
                headers=dict(headers),
            )
    except Exception as error:  # noqa: BLE001 - whatever kept Runtimes from answering
        logger.warning(
            "Session %s: the platform was not told it resumed: %s", live.uid, error
        )
        raise PlatformRefused(
            f"Session {live.address} is kept on this runtime and Datalayer could not "
            f"be told it resumed ({type(error).__name__}): it was not resumed, since "
            "nobody might list it. Try again."
        ) from None
    if answered.status_code == 404:
        if not await post_opening(live.address, opening_of(live), headers):
            raise PlatformRefused(
                f"Session {live.address} is kept on this runtime and unknown to "
                "Datalayer, which did not take its opening: it was not resumed, "
                "since nobody would list it. Try again."
            )
        return
    if answered.status_code >= 300:
        logger.warning(
            "Session %s: the platform refused its resume (%s): %s",
            live.uid,
            answered.status_code,
            answered.text[:200],
        )
        raise PlatformRefused(
            f"Session {live.address} is kept on this runtime and Datalayer did not "
            f"take its resume ({answered.status_code}): it was not resumed, since "
            "nobody might list it. Try again."
        )


def report(live: Any, bearer: str, **changes: Any) -> None:
    """Report a change of a session — paused, resumed — in a task of its
    own, fire-and-forget: the session goes on at once. A person's goes with
    the bearer given, one that came through the deployment with the runtime's
    proof (`credentials_of_session`). A person's counts, in a turn asked
    through a client, go with the proof alone: the turn may outlive its ask
    token, and counts are the runtime's to say. Nothing is sent
    when the session is nobody's account's on the platform.
    """
    from agent_runtimes.sessions.asked import is_ask_token

    credentials = credentials_of_session(live, bearer)
    if credentials and is_ask_token(bearer) and set(changes) <= COUNTS:
        credentials.pop("Authorization", None)
    report_with(live.uid, credentials, **changes)


def report_with(
    session_uid: str, credentials: Mapping[str, str], **changes: Any
) -> None:
    """Report a change of a session in a task of its own, fire-and-forget,
    with what the call goes with (`credentials_of`): a session this runtime
    keeps and does not hold (renamed in its store, say). Nothing is sent
    without credentials: the session is nobody's account's on the platform.
    """
    if not credentials:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    task = loop.create_task(send_report(session_uid, credentials, **changes))
    _REPORTING.add(task)
    task.add_done_callback(_REPORTING.discard)


async def end_on_platform(
    session_uid: str, credentials: Mapping[str, str], why: str
) -> Tuple[int, Any]:
    """An end of a session by anybody but the platform, through Runtimes, with
    what the call goes with (`credentials_of`, `credentials_of_session`): ``PATCH …/sessions/{session_uid}
    {state: ended, why}``, awaited. The Operator exports the conversation from
    this runtime (its ``DELETE`` with the runtime's own token) and keeps it;
    answered as the Operator answered: the status and the JSON body.

    Raises
    ------
    PlatformUnreachable
        When Runtimes did not answer.
    """
    import httpx

    try:
        async with httpx.AsyncClient(
            timeout=END_TIMEOUT_SECONDS, transport=_TRANSPORT
        ) as client:
            answered = await client.patch(
                f"{runtimes_url()}{SESSIONS_PATH}/{session_uid}",
                json={"state": "ended", "why": why},
                headers=dict(credentials),
            )
    except Exception as error:  # noqa: BLE001 - one sentence to the person
        raise PlatformUnreachable(
            f"The platform did not answer the end of session {session_uid}: {error}"
        ) from None
    try:
        body: Any = answered.json() if answered.content else {}
    except ValueError:
        body = {"detail": answered.text[:300]}
    return answered.status_code, body


async def settled() -> None:
    """Wait for the reports in flight on this loop (a test, a runtime stopping)."""
    loop = asyncio.get_running_loop()
    ours = [task for task in _REPORTING if task.get_loop() is loop]
    _REPORTING.difference_update(
        task for task in _REPORTING if task.get_loop() is not loop
    )
    if ours:
        await asyncio.gather(*ours, return_exceptions=True)


__all__ = [
    "END_TIMEOUT_SECONDS",
    "OPEN_TIMEOUT_SECONDS",
    "PERSON",
    "PlatformRefused",
    "THROUGH_THE_DEPLOYMENT",
    "REPORT_TIMEOUT_SECONDS",
    "RUNTIMES_URL_VARIABLE",
    "RUNTIME_ID_VARIABLE",
    "SESSIONS_PATH",
    "PlatformUnreachable",
    "credentials_of",
    "credentials_of_call",
    "credentials_of_session",
    "is_team_turn",
    "off_the_platform",
    "end_on_platform",
    "fork_opening",
    "on_platform",
    "open_on_platform",
    "opening_of",
    "opening_of_kept",
    "post_opening",
    "report",
    "report_with",
    "resumed_on_platform",
    "runtime_uid",
    "runtimes_url",
    "send_report",
    "settled",
    "through_runtimes",
    "use_platform_transport",
]
