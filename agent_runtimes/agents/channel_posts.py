# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An agent posts to a channel on its own: `channel_places` and `channel_post`.

An agent installed in Slack, Discord or WhatsApp answers what is asked of it
there. With these two tools it also writes there unasked — a report when its
work is done, an alert, a daily note:

- ``channel_places`` lists where it may post now: each installation, its
  places Datalayer can name, and the limits. It reads.
- ``channel_post`` posts one message, as the agent, to one place. It
  **sends** (`CHANNEL_CLASSES`): with no rule on sending the person is asked
  first, a rule *do it* posts unasked, *leave it to me* never posts. With
  ``notify_everyone`` it **publishes** besides (`CHANNEL_CONDITIONS`, the
  conditions every tool's arguments are read with, `rules.condition_holds`),
  and only then are mentions of a whole channel let through.

Both are tools of the runtime itself, classed where its own tools are
(`plugins._rules`), and decided as every tool call is
(`enforcement.AgentRulesCapability`): nothing here decides anything.

**Who posts.** The runtime asks ai-agents, with the proof that it was
launched for its deployment (`principal.RUNTIME_PROOF_HEADER`) and nothing
else: no token of a person, no secret of Slack, Discord or Meta ever reaches
the runtime. ai-agents checks where this agent may post, and the channel
service posts. A runtime launched for no deployment has no proof: the tools
answer so in a sentence.

**Once.** Each post carries a key made from the tool call's id (`post_key`):
the same call, held for an approval and resumed, or sent again, posts once.
The model never chooses it.

**What the person approves.** The place as Datalayer names it (`shown`, one
read kept ten minutes in this process, `PLACES_KEPT` places at most), never
as the model wrote it, and the whole text.

**Speed.** One request a call, awaited (`httpx.AsyncClient`), `TIMEOUT_SECONDS`
at most, never sent twice by the tool.
"""

from __future__ import annotations

import hashlib
import logging
import re
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple
from urllib.parse import quote

from pydantic_ai import RunContext
from pydantic_ai.capabilities import AbstractCapability

from agent_runtimes.types import ActionConditionSpec

logger = logging.getLogger(__name__)

PLACES_TOOL = "channel_places"
POST_TOOL = "channel_post"

#: What the two tools do, as the rules class a tool (`agents.rules`).
CHANNEL_CLASSES: Mapping[str, List[str]] = {
    PLACES_TOOL: ["read"],
    POST_TOOL: ["send"],
}

#: What an argument makes a post do besides: notifying everyone publishes.
CHANNEL_CONDITIONS: Mapping[str, List[ActionConditionSpec]] = {
    POST_TOOL: [
        ActionConditionSpec(
            argument="notify_everyone", equals=[True], classes=["publish"]
        )
    ],
}

#: Where ai-agents answers a deployment's own runtime about its channels.
PATH = "/api/ai-agents/v1/agents/internal/channels/deployments/{deployment_uid}"

#: How long a request may take.
TIMEOUT_SECONDS = 15.0

#: The platforms an agent is installed in.
KINDS: Tuple[str, ...] = ("slack", "discord", "whatsapp")

#: The longest text a post carries.
TEXT_LIMIT = 2000

#: How long Datalayer's word for a place is kept, and for how many places.
PLACES_KEPT_SECONDS = 600.0
PLACES_KEPT = 256

#: How much of the places is listed to the model.
INSTALLATIONS_LISTED = 20
PLACES_LISTED = 50

#: Said by a runtime that holds no proof for the deployment.
NO_DEPLOYMENT = (
    "Only an agent running as a deployment on Datalayer posts to its channels: "
    "this one does not, so nothing was posted."
)

#: Said when nobody is there to ask and no rule covers sending.
NOBODY_TO_ASK = (
    "Nobody is here to ask, so nothing was posted: for the agent to post on its "
    "own, one of its rules must say “do it” for sending{besides}."
)

#: What an id is — a place's, an installation's: no space and nothing a
#: sentence is written with, so what the model writes there is never read as
#: Datalayer's word for a place.
AN_ID = re.compile(r"^[A-Za-z0-9_=+/.@:-]{1,255}$")

#: Said of a place or an installation that is not an id.
NOT_AN_ID = (
    "A place and an installation are named by their ids, as channel_places lists them."
)

#: A transport standing in for the network (a test); ``None`` for httpx's own.
_TRANSPORT: Optional[Any] = None

#: Datalayer's word for a place, by (deployment, installation, place, kind of place).
_SAID: "OrderedDict[Tuple[str, str, str, str], Tuple[float, str]]" = OrderedDict()

#: The last list of places read, by deployment.
_LISTED: Dict[str, Tuple[float, List[Dict[str, Any]]]] = {}


def use_channels_transport(transport: Optional[Any]) -> None:
    """What the requests go through: an ``httpx`` transport standing in for
    ai-agents in a test; ``None`` puts the network back. What was kept of the
    places is forgotten.
    """
    global _TRANSPORT
    _TRANSPORT = transport
    _SAID.clear()
    _LISTED.clear()


def posts_for(deployment_uid: str) -> bool:
    """Whether this runtime holds the proof that it was launched for that deployment."""
    from agent_runtimes.agents.principal import launched_for

    return bool(deployment_uid) and launched_for() == deployment_uid


def nobody_to_ask(classes: Any) -> str:
    """Why a post was not made in a run with nobody present, in a sentence."""
    besides = " and for publishing" if "publish" in tuple(classes or ()) else ""
    return NOBODY_TO_ASK.format(besides=besides)


def post_key(deployment_uid: str, session: str, tool_call_id: str) -> str:
    """
    The key a post is made under: the same tool call posts once.

    Parameters
    ----------
    deployment_uid : str
        The deployment that posts.
    session : str
        The session the call was made in, or ``""``.
    tool_call_id : str
        The id of the tool call, which a held call keeps when it resumes.

    Returns
    -------
    str
        48 characters of ``[a-z0-9-]``: never the model's to choose.
    """
    digest = hashlib.sha256(
        "\n".join((deployment_uid, session, tool_call_id)).encode("utf-8")
    ).hexdigest()
    return f"call-{digest[:43]}"


def _detail(response: Any) -> str:
    """What ai-agents said, in its sentence; a 429 with the seconds to wait."""
    try:
        body = response.json()
    except ValueError:
        body = {}
    said = body.get("detail") if isinstance(body, dict) else None
    sentence = (
        " ".join(said.split())[:300]
        if isinstance(said, str) and said.strip()
        else f"Datalayer refused it ({response.status_code})."
    )
    if response.status_code == 429:
        seconds = str(response.headers.get("Retry-After") or "").strip()
        if seconds.isdigit():
            sentence = f"{sentence.rstrip('.')}: try again in {seconds} seconds."
    return sentence


class ChannelRefused(Exception):
    """What was refused, in a sentence."""


async def _ask(
    deployment_uid: str,
    method: str,
    path: str,
    *,
    body: Optional[Mapping[str, Any]] = None,
    params: Optional[Mapping[str, str]] = None,
) -> Dict[str, Any]:
    """One request to ai-agents with this runtime's proof: its answer, or
    `ChannelRefused` in a sentence. Sent once.
    """
    import httpx

    from agent_runtimes.agents.principal import _proved, launched_ai_agents_url

    url = launched_ai_agents_url().rstrip("/")
    proved = _proved(deployment_uid, url) if url else {}
    if not proved:
        raise ChannelRefused(NO_DEPLOYMENT)
    try:
        async with httpx.AsyncClient(
            timeout=TIMEOUT_SECONDS, transport=_TRANSPORT
        ) as client:
            response = await client.request(
                method,
                url + PATH.format(deployment_uid=quote(deployment_uid, safe="")) + path,
                json=dict(body) if body is not None else None,
                params=dict(params) if params else None,
                headers=proved,
            )
    except httpx.TimeoutException:
        raise ChannelRefused(
            f"Datalayer did not answer within {int(TIMEOUT_SECONDS)} seconds: it may "
            "or may not have been posted, so read the channel before posting again."
            if method == "POST"
            else f"Datalayer did not answer within {int(TIMEOUT_SECONDS)} seconds."
        ) from None
    except httpx.HTTPError as error:
        raise ChannelRefused(
            f"Datalayer could not be reached ({type(error).__name__}): nothing was posted."
            if method == "POST"
            else f"Datalayer could not be reached ({type(error).__name__})."
        ) from None
    if response.status_code >= 300:
        raise ChannelRefused(_detail(response))
    try:
        answer = response.json()
    except ValueError:
        answer = None
    if not isinstance(answer, dict):
        raise ChannelRefused("Datalayer's answer could not be read.")
    return answer


def _mapping(value: Any) -> Mapping[str, Any]:
    """A part of an answer as a mapping; empty when it is none."""
    return value if isinstance(value, Mapping) else {}


def _place_word(kind: str, place_kind: str) -> str:
    if place_kind == "direct":
        return "chat"
    return "group" if kind == "whatsapp" else "channel"


def _named(place: Mapping[str, Any]) -> str:
    """A place by its name and id, or its id when Datalayer knows no name."""
    place_id = str(place.get("id") or "")
    name = " ".join(str(place.get("name") or "").split())[:80]
    return f"{name} ({place_id})" if name and name != place_id else place_id


async def places(deployment_uid: str) -> Dict[str, Any]:
    """Where the deployment's agent may post now, as ai-agents says: one request."""
    answer = await _ask(deployment_uid, "GET", "/places")
    installations = [
        dict(one)
        for one in answer.get("installations") or []
        if isinstance(one, Mapping)
    ]
    _LISTED[deployment_uid] = (time.monotonic(), installations)
    return {"limits": dict(answer.get("limits") or {}), "installations": installations}


def places_said(answer: Mapping[str, Any]) -> str:
    """The places as the model reads them: a few lines, bounded."""
    installations = list(answer.get("installations") or [])
    if not installations:
        return (
            "This agent is installed in no channel: its owner installs it in Slack, "
            "Discord or WhatsApp first."
        )
    lines = ["Where you may post with channel_post:"]
    for one in installations[:INSTALLATIONS_LISTED]:
        kind = str(one.get("kind") or "")
        listed = [item for item in one.get("places") or [] if isinstance(item, Mapping)]
        said = [
            f"{_place_word(kind, str(item.get('kind') or 'channel'))} {_named(item)}"
            + (
                f", part of session {item.get('session')}"
                if item.get("via") == "session" and item.get("session")
                else ""
            )
            for item in listed[:PLACES_LISTED]
        ]
        if len(listed) > PLACES_LISTED:
            said.append(f"and {len(listed) - PLACES_LISTED} more")
        if one.get("anywhere"):
            said.append(f"any {_place_word(kind, 'channel')} its app is in, by its id")
        if one.get("direct"):
            said.append(
                "a linked person's own chat (direct), within 24 hours of their last message"
            )
        state = (
            " (paused: nothing is posted until it is resumed)"
            if one.get("paused")
            else ""
        )
        lines.append(
            f"- kind {kind}, installation {one.get('host_uid')}"
            f" ({' '.join(str(one.get('name') or '').split())[:80] or one.get('label') or kind}){state}: "
            + ("; ".join(said) if said else "no place yet")
            + "."
        )
    if len(installations) > INSTALLATIONS_LISTED:
        lines.append(
            f"- and {len(installations) - INSTALLATIONS_LISTED} more installations."
        )
    limits = answer.get("limits") or {}
    if limits:
        lines.append(
            f"Limits: {limits.get('text', TEXT_LIMIT)} characters a post, "
            f"{limits.get('per_agent_an_hour', '?')} posts an hour, "
            f"{limits.get('per_place_an_hour', '?')} an hour in one place, "
            f"{limits.get('mentions', '?')} mentions at most."
        )
    return "\n".join(lines)


def _kept(key: Tuple[str, str, str, str]) -> str:
    held = _SAID.get(key)
    if held is None or time.monotonic() - held[0] > PLACES_KEPT_SECONDS:
        _SAID.pop(key, None)
        return ""
    return held[1]


def _keep(key: Tuple[str, str, str, str], said: str) -> str:
    _SAID[key] = (time.monotonic(), said)
    _SAID.move_to_end(key)
    while len(_SAID) > PLACES_KEPT:
        _SAID.popitem(last=False)
    return said


def _of_kind(deployment_uid: str, kind: str) -> Optional[List[Dict[str, Any]]]:
    """The installations of a kind in the list last read, while it is kept; None when none is."""
    held = _LISTED.get(deployment_uid)
    if held is None or time.monotonic() - held[0] > PLACES_KEPT_SECONDS:
        _LISTED.pop(deployment_uid, None)
        return None
    return [one for one in held[1] if one.get("kind") == kind]


async def place_said(
    deployment_uid: str,
    kind: str,
    place_id: str,
    *,
    host_uid: str = "",
    direct: bool = False,
) -> str:
    """
    Say a place this agent may post to in Datalayer's word: "#general in Acme (Slack)".

    One request at most, kept ten minutes: the place itself when its
    installation is known (named, or the one of that kind in the list last
    read), else the list of places, which names the installation.

    Parameters
    ----------
    deployment_uid : str
        The deployment that would post.
    kind : str
        ``slack``, ``discord`` or ``whatsapp``.
    place_id : str
        The place's id.
    host_uid : str
        The installation, when the model named one.
    direct : bool
        Whether the place is a person's own chat (WhatsApp).

    Returns
    -------
    str
        What ai-agents says of the place.

    Raises
    ------
    ChannelRefused
        ai-agents' sentence when the agent may not post there, or no answer.
    """
    place_kind = "direct" if direct else "channel"
    host = host_uid.strip()
    if not host:
        listed = _of_kind(deployment_uid, kind)
        if listed is None:
            await places(deployment_uid)
            listed = _of_kind(deployment_uid, kind) or []
            if len(listed) == 1:
                # The one read of this call: say the place from the list.
                return _keep(
                    (
                        deployment_uid,
                        str(listed[0].get("host_uid") or ""),
                        place_id,
                        place_kind,
                    ),
                    _from_the_list(listed[0], kind, place_id, place_kind),
                )
        if len(listed) != 1:
            raise ChannelRefused(
                f"The agent is installed in {len(listed)} {kind} installations: "
                + (
                    "say which with `installation`."
                    if listed
                    else "nothing to post to."
                )
            )
        host = str(listed[0].get("host_uid") or "")
    key = (deployment_uid, host, place_id, place_kind)
    kept = _kept(key)
    if kept:
        return kept
    answer = await _ask(
        deployment_uid,
        "GET",
        f"/places/{quote(host, safe='')}/{quote(place_id, safe='')}",
        params={"place_kind": place_kind},
    )
    place = _mapping(answer.get("place"))
    said = " ".join(str(place.get("said") or "").split())[:200]
    if not said:
        raise ChannelRefused("Datalayer did not name the place.")
    return _keep(key, said)


def _from_the_list(
    installation: Mapping[str, Any], kind: str, place_id: str, place_kind: str
) -> str:
    """A place as the list of places names it: its name when listed, else its id."""
    found: Mapping[str, Any] = {"id": place_id}
    for item in installation.get("places") or []:
        if isinstance(item, Mapping) and str(item.get("id") or "") == place_id:
            found = item
    home = " ".join(str(installation.get("name") or "").split())[:80]
    label = str(installation.get("label") or kind.title())
    return (
        f"{_place_word(kind, place_kind)} {_named(found)} in "
        f"{home or installation.get('host_uid')} ({label})"
    )


async def shown(deployment_uid: str, args: Mapping[str, Any]) -> Dict[str, Any]:
    """
    What a person is shown of a post before they approve it.

    Parameters
    ----------
    deployment_uid : str
        The deployment that would post.
    args : Mapping
        The arguments of the ``channel_post`` call.

    Returns
    -------
    dict
        ``place`` as Datalayer names it and the whole ``text``; ``notify_everyone``
        when it is asked. When Datalayer does not name the place — it refuses
        the post, or did not answer — ``place`` is the kind, the installation
        and the id as the call gave them, said so, with why in ``note``;
        what is not an id (`AN_ID`) is never shown as it was written.
    """
    kind = str(args.get("kind") or "").strip().lower()
    place_id = str(args.get("place") or "").strip()
    host = str(args.get("installation") or "").strip()
    direct = args.get("direct") is True
    said: Dict[str, Any] = {}
    try:
        if (
            kind not in KINDS
            or not AN_ID.match(place_id)
            or (host and not AN_ID.match(host))
        ):
            # Nothing is asked for it, and nothing of it is shown but its kind.
            raise ChannelRefused(NOT_AN_ID)
        said["place"] = await place_said(
            deployment_uid, kind, place_id, host_uid=host, direct=direct
        )
    except ChannelRefused as refused:
        known = kind if kind in KINDS else "(not a kind)"
        said["place"] = (
            f"{known} {_place_word(kind, 'direct' if direct else 'channel')} "
            + (place_id if AN_ID.match(place_id) else "(not an id)")
            + (f" of installation {host}" if host and AN_ID.match(host) else "")
            + " (as the agent wrote it: Datalayer did not name it)"
        )
        said["note"] = str(refused)
    said["text"] = str(args.get("text") or "")
    if args.get("notify_everyone") is True:
        said["notify_everyone"] = "yes: mentions of a whole channel are let through"
    return said


@dataclass
class AgentChannelsCapability(AbstractCapability[Any]):
    """Gives the agent of a deployment the tools that post to its channels."""

    deployment_uid: str = ""
    """The deployment it runs as: who posts."""

    session: Optional[Callable[[RunContext[Any]], str]] = None
    """The address of the session a run is in; the runtime's own when unsaid."""

    def _session(self, ctx: RunContext[Any]) -> str:
        if self.session is not None:
            return self.session(ctx)
        from agent_runtimes.agents.sessions import session_of

        live = session_of(str(getattr(ctx, "conversation_id", None) or ""))
        return str(getattr(live, "address", "") or "")

    async def channel_places(self) -> str:
        """List where you may post with channel_post: each installation (Slack, Discord, WhatsApp), its places and the limits.

        Call it before a first post, to take the kind, the installation and
        the place's id from it: never guess an id.
        """
        if not posts_for(self.deployment_uid):
            return NO_DEPLOYMENT
        try:
            return places_said(await places(self.deployment_uid))
        except ChannelRefused as refused:
            return str(refused)

    async def channel_post(
        self,
        ctx: RunContext[Any],
        kind: str,
        place: str,
        text: str,
        installation: str = "",
        notify_everyone: bool = False,
        direct: bool = False,
    ) -> str:
        """Post one message, as yourself, to a channel you are installed in.

        A new message of its own, never a reply in a thread, shown with your
        name. Use it to tell people something unasked: a result, an alert, a
        report. Unless one of your rules says otherwise, a person is asked
        first and sees the place and the whole text.

        Args:
            kind: slack, discord or whatsapp.
            place: The id of the channel (Slack, Discord), the group or the person's chat (WhatsApp), as channel_places lists it.
            text: What to post, at most 2000 characters.
            installation: The installation's uid, when you are installed several times for that kind.
            notify_everyone: True to let mentions of a whole channel through (@channel, @here, @everyone, a role, many people); it publishes, and is decided as publishing.
            direct: True when the place is a person's own chat (WhatsApp only).
        """
        if not posts_for(self.deployment_uid):
            return NO_DEPLOYMENT
        kind = str(kind or "").strip().lower()
        place = str(place or "").strip()
        if kind not in KINDS:
            return f"`kind` is one of {', '.join(KINDS)}: nothing was posted."
        if not AN_ID.match(place):
            return "`place` is the place's id, as channel_places lists it: nothing was posted."
        installation = str(installation or "").strip()
        if installation and not AN_ID.match(installation):
            return (
                "`installation` is the installation's uid, as channel_places lists "
                "it: nothing was posted."
            )
        if direct and kind != "whatsapp":
            return (
                "A person's own chat is posted to on WhatsApp only: nothing was posted."
            )
        text = str(text or "")
        if not text.strip():
            return "There is no text: nothing was posted."
        if len(text) > TEXT_LIMIT:
            return (
                f"A post is at most {TEXT_LIMIT} characters and this one is "
                f"{len(text)}: nothing was posted."
            )
        if not ctx.tool_call_id:
            return "This call has no id to post once under: nothing was posted."
        session = self._session(ctx)
        body: Dict[str, Any] = {
            "kind": kind,
            "host_uid": installation,
            "place_id": place,
            "place_kind": "direct" if direct else "channel",
            "text": text,
            "key": post_key(self.deployment_uid, session, str(ctx.tool_call_id or "")),
            # Only a call decided as publishing lets mass mentions through.
            "mass_mentions": notify_everyone is True,
        }
        if session:
            body["session"] = session
        try:
            answer = await _ask(self.deployment_uid, "POST", "/posts", body=body)
        except ChannelRefused as refused:
            return str(refused)
        post = _mapping(answer.get("post"))
        where = _mapping(post.get("place"))
        named = _named(where) if where.get("id") else place
        word = _place_word(kind, str(where.get("kind") or body["place_kind"]))
        if post.get("duplicate"):
            return (
                f"Already posted in {kind} {word} {named} by this same call: "
                f"nothing was posted again (message {post.get('id') or 'unknown'})."
            )
        return f"Posted in {kind} {word} {named}: message {post.get('id')}."

    def get_toolset(self) -> Any:
        """The two tools, for an agent that runs as a deployment; none otherwise."""
        if not self.deployment_uid:
            return None
        from pydantic_ai.toolsets import FunctionToolset

        return FunctionToolset([self.channel_places, self.channel_post], id="channels")


__all__ = [
    "AN_ID",
    "CHANNEL_CLASSES",
    "CHANNEL_CONDITIONS",
    "NOBODY_TO_ASK",
    "NOT_AN_ID",
    "NO_DEPLOYMENT",
    "PATH",
    "PLACES_TOOL",
    "POST_TOOL",
    "AgentChannelsCapability",
    "ChannelRefused",
    "nobody_to_ask",
    "place_said",
    "places",
    "places_said",
    "post_key",
    "posts_for",
    "shown",
    "use_channels_transport",
]
