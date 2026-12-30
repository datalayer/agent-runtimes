# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A session's channels: `agent sessions channels …`.

A session of an agent on Datalayer declares a channel — a place of another
service: a Slack channel, a Discord channel (`KINDS`) — so what is asked of
the agent there is a turn of the session, said by "<name> in Slack channel
<channel>", and the agent answers there. ai-agents keeps which place is part
of which session (``GET|PUT|DELETE …/sessions/{address}/channels``); the verbs:

- ``agent sessions channels ADDRESS``: the session's channels
  (``--installations``: where its agent is installed, to choose from);
- ``agent sessions channels add ADDRESS --slack WORKSPACE --channel ID``, or
  ``--discord SERVER --channel ID``: exactly one of the two;
- ``agent sessions channels rm ADDRESS CHANNEL``.

A session is part of one channel of each kind: declaring another of the same
kind replaces it.

The agent's owner alone declares and removes the channels of its sessions:
a channel is a place of the workspace or the server the owner installed the
agent in.
Whoever reads the session lists them. Every refusal is a sentence, and the
command exits 1 on it.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Sequence

import typer
from typer.core import TyperGroup

#: What a Slack channel's id looks like: what Slack's channel details show.
SLACK_CHANNEL_ID = re.compile(r"^[CG][A-Z0-9]{2,32}$")

#: What a Discord channel's id looks like: a snowflake.
DISCORD_CHANNEL_ID = re.compile(r"^\d{15,22}$")


@dataclass(frozen=True)
class Kind:
    """One service a session's channel is a place of: how `add` names it."""

    #: The kind at ai-agents, and the option that names its installation.
    name: str
    label: str
    #: What an installation is in: a workspace, a server.
    home: str
    #: A place's id: its shape, in words, and where to copy it from.
    place_id: "re.Pattern[str]"
    id_said: str
    id_hint: str


SLACK = Kind(
    name="slack",
    label="Slack",
    home="workspace",
    place_id=SLACK_CHANNEL_ID,
    id_said="the Slack channel's id (C… or G…)",
    id_hint="copy it from the channel's details in Slack",
)
DISCORD = Kind(
    name="discord",
    label="Discord",
    home="server",
    place_id=DISCORD_CHANNEL_ID,
    id_said="the Discord channel's id (digits)",
    id_hint="copy it with Copy Channel ID in Discord, Developer Mode on",
)

#: The kinds a session's channel is of, by name.
KINDS: Dict[str, Kind] = {one.name: one for one in (SLACK, DISCORD)}


class _ListByDefault(TyperGroup):
    """`channels ADDRESS` is `channels ls ADDRESS`."""

    def parse_args(self, ctx: Any, args: List[str]) -> List[str]:
        """Read the arguments, `ls` first when no verb leads them.

        Returns
        -------
        list of str
            What is left once the group's own options are read.
        """
        if args and not args[0].startswith("-") and args[0] not in self.commands:
            args = ["ls", *args]
        return super().parse_args(ctx, args)


app = typer.Typer(
    name="channels",
    cls=_ListByDefault,
    help="A session's channels (a Slack or a Discord channel): list them, `add` one, `rm` one.",
    no_args_is_help=True,
    pretty_exceptions_show_locals=False,
)


async def session_channels(
    token: str,
    address: str,
    *,
    declare: Optional[Mapping[str, Any]] = None,
    remove: str = "",
) -> Dict[str, Any]:
    """Read a session's channels at ai-agents, declare one or remove one.

    Parameters
    ----------
    token : str
        The person's token.
    address : str
        The session's address (``<AGENT_ULID>:<SESSION_ULID>``).
    declare : Mapping or None
        The channel to declare: ``kind``, ``host_uid``, ``place_id`` and
        ``name``.
    remove : str
        The kind of the channel to remove (``slack``, ``discord``).

    Returns
    -------
    dict
        What ai-agents answers: reading, ``channels``, ``may_change``,
        ``kinds`` and ``installations``; declaring, ``channel``; removing,
        ``removed``.

    Raises
    ------
    CloudSessionsRefused
        The sentence of ai-agents when it refuses, or no answer.
    """
    import httpx

    from agent_runtimes.agent import cloud_sessions

    if not token:
        raise cloud_sessions.CloudSessionsRefused(
            "A session's channels are read with your token: sign in with `datalayer sign in`."
        )
    url = f"{cloud_sessions._ai_agents_url()}{cloud_sessions.KEPT_PATH}/{address.upper()}/channels"
    headers = {"Authorization": f"Bearer {token}"}
    try:
        async with httpx.AsyncClient(
            timeout=20.0, transport=cloud_sessions._TRANSPORT
        ) as client:
            if declare is not None:
                response = await client.put(
                    f"{url}/{declare['kind']}",
                    headers=headers,
                    json={
                        "host_uid": declare["host_uid"],
                        "place_id": declare["place_id"],
                        "name": declare.get("name", ""),
                    },
                )
            elif remove:
                response = await client.delete(f"{url}/{remove}", headers=headers)
            else:
                response = await client.get(url, headers=headers)
    except httpx.HTTPError as error:
        raise cloud_sessions.CloudSessionsRefused(
            f"The channels of {address} could not be reached at {url}: {error}"
        ) from None
    if response.status_code >= 300:
        raise cloud_sessions.CloudSessionsRefused(cloud_sessions._detail_of(response))
    return dict(response.json() or {})


def channel_said(channel: Mapping[str, Any]) -> str:
    """Say a channel in a line: "Slack channel #general (C0123ABCD)".

    Returns
    -------
    str
        The kind's label, what a place of it is called, and the place.
    """
    place_id = str(channel.get("place_id") or "")
    name = str(channel.get("place_name") or "")
    label = str(channel.get("label") or channel.get("kind") or "")
    place = str(channel.get("place") or "channel")
    sigil = str(channel.get("sigil") or "")
    named = f"{sigil}{name} ({place_id})" if name and name != place_id else place_id
    return f"{label} {place} {named}"


def installation_said(installation: Mapping[str, Any]) -> str:
    """Say an installation in a line: "Slack workspace Acme (uid)".

    Returns
    -------
    str
        Its kind, its name and its uid.
    """
    kind = str(installation.get("kind") or "")
    name = str(installation.get("name") or installation.get("external_id") or "")
    return f"{kind} {name} ({installation.get('uid')})".strip()


def installation_named(
    installations: Sequence[Mapping[str, Any]], kind: str, named: str
) -> Mapping[str, Any]:
    """Find the installation somebody names, by its uid, its name or its id at the host.

    Returns
    -------
    Mapping
        The one installation of that kind so named.

    Raises
    ------
    ValueError
        Nothing, or more than one, is named so: the sentence says which are.
    """
    of_kind = [one for one in installations if one.get("kind") == kind]
    home = KINDS[kind].home if kind in KINDS else "installation"
    asked = named.strip().lower()
    found = [
        one
        for one in of_kind
        if asked
        in {
            str(one.get("uid") or "").lower(),
            str(one.get("name") or "").lower(),
            str(one.get("external_id") or "").lower(),
        }
        or asked in str(one.get("external_id") or "").lower().split(":")
    ]
    if len(found) == 1:
        return found[0]
    listed = ", ".join(installation_said(one) for one in of_kind)
    if not of_kind:
        raise ValueError(
            f"This session's agent is installed in no {kind} {home}: install it "
            "from Datalayer (Settings, or the agent's Deploy tab) first."
        )
    if found:
        raise ValueError(f"{named!r} names more than one of: {listed}. Say its uid.")
    raise ValueError(
        f"The agent is not installed in a {kind} {home} named {named!r}. It is in: {listed}."
    )


def _read(address: str) -> Dict[str, Any]:
    from agent_runtimes.commands import sessions

    token = sessions._token()
    if not token:
        raise sessions.SessionsRefused(
            "A session's channels are on Datalayer: `datalayer sign in`."
        )
    return dict(sessions._cloud(session_channels(token, address)))


def _print(lines: Sequence[str]) -> None:
    from agent_runtimes.commands import sessions

    for line in lines:
        sessions.console.print(line, markup=False, highlight=False)


@app.command(name="ls")
def ls(
    address: str = typer.Argument(
        ..., help="The session's address, <agent>:<session>."
    ),
    installations: bool = typer.Option(
        False,
        "--installations",
        help="List where the session's agent is installed: what `add` chooses from.",
    ),
    as_json: bool = typer.Option(False, "--json", help="Print them as JSON."),
) -> None:
    """List the channels a session is part of.

    Whoever reads the session lists them; `--installations` lists the Slack
    workspaces and the Discord servers its agent is installed in, for whoever
    may declare a channel.
    """
    from agent_runtimes.commands import sessions

    sessions._quiet()
    try:
        kept = _read(address)
    except sessions.SessionsRefused as refused:
        sessions._exit(refused)
        return
    channels = list(kept.get("channels") or [])
    installed = list(kept.get("installations") or [])
    if as_json:
        said: Dict[str, Any] = {
            "address": address.upper(),
            "channels": channels,
            "may_change": bool(kept.get("may_change")),
        }
        if installations:
            said["installations"] = installed
        print(json.dumps(said, indent=1))
        return
    if installations:
        if not kept.get("may_change"):
            _print(
                [
                    "The agent's owner sees where it is installed, and links its channels."
                ]
            )
        elif not installed:
            _print(["Its agent is installed in no workspace or server."])
        else:
            _print(
                ["Its agent is installed in:"]
                + [f"  {installation_said(one)}" for one in installed]
            )
        return
    if not channels:
        _print([f"Session {address.upper()} is part of no channel."])
        return
    _print(
        [f"Session {address.upper()} is part of:"]
        + [f"  {channel_said(one)}" for one in channels]
    )


@app.command(name="add")
def add(
    address: str = typer.Argument(
        ..., help="The session's address, <agent>:<session>."
    ),
    slack: str = typer.Option(
        "",
        "--slack",
        help="The Slack workspace the agent is installed in: its name, its Slack team id or its installation uid.",
    ),
    discord: str = typer.Option(
        "",
        "--discord",
        help="The Discord server the agent is installed in: its name, its server id or its installation uid.",
    ),
    channel: str = typer.Option(
        ...,
        "--channel",
        "-c",
        help="The channel's id: Slack's (C… or G…, in the channel's details) or Discord's (digits, Copy Channel ID).",
    ),
    name: str = typer.Option(
        "", "--name", "-n", help="A label for it in the session's list: general."
    ),
    as_json: bool = typer.Option(False, "--json", help="Print the channel as JSON."),
) -> None:
    """Declare a Slack or a Discord channel as part of a session.

    Say exactly one of `--slack WORKSPACE` and `--discord SERVER`. From then
    on, what is asked of the agent's app in that channel is a turn of this
    session, said by "<name> in Slack channel <channel>" (or "in Discord
    channel"), and the agent answers there, in a thread. Only the agent's
    owner declares it; a channel is part of one session, and a session of
    one channel of each kind (declaring another Slack channel replaces its
    Slack channel).
    """
    from agent_runtimes.commands import sessions

    sessions._quiet()
    try:
        named = {SLACK.name: slack.strip(), DISCORD.name: discord.strip()}
        said = [kind for kind, value in named.items() if value]
        if len(said) != 1:
            raise sessions.SessionsRefused(
                "Say exactly one of --slack WORKSPACE and --discord SERVER."
            )
        kind = KINDS[said[0]]
        place_id = channel.strip()
        if not kind.place_id.match(place_id):
            raise sessions.SessionsRefused(
                f"--channel is {kind.id_said}, not {channel!r}: "
                f"{kind.id_hint} (--name is a label of your own)."
            )
        kept = _read(address)
        if not kept.get("may_change"):
            raise sessions.SessionsRefused(
                "Only the agent's owner links a channel to a session of it."
            )
        try:
            installation = installation_named(
                kept.get("installations") or [], kind.name, named[kind.name]
            )
        except ValueError as refused:
            raise sessions.SessionsRefused(str(refused)) from None
        answered = sessions._cloud(
            session_channels(
                sessions._token(),
                address,
                declare={
                    "kind": kind.name,
                    "host_uid": installation["uid"],
                    "place_id": place_id,
                    "name": name.strip().lstrip("#"),
                },
            )
        )
    except sessions.SessionsRefused as refused:
        sessions._exit(refused)
        return
    declared = dict(answered.get("channel") or {})
    if as_json:
        print(json.dumps({"address": address.upper(), "channel": declared}, indent=1))
        return
    _print(
        [
            f"Session {address.upper()} is now part of {channel_said(declared)}, "
            f"of {installation_said(installation)}."
        ]
    )


@app.command(name="rm")
def rm(
    address: str = typer.Argument(
        ..., help="The session's address, <agent>:<session>."
    ),
    channel: str = typer.Argument(
        ...,
        help="The channel to remove: its kind (slack, discord), its id or its name.",
    ),
    as_json: bool = typer.Option(
        False, "--json", help="Print what was removed as JSON."
    ),
) -> None:
    """Remove a channel from a session.

    From then on nothing asked there reaches the session. The agent's owner
    alone removes it.
    """
    from agent_runtimes.commands import sessions

    sessions._quiet()
    try:
        kept = _read(address)
        asked = channel.strip().lstrip("#").lower()
        found = [
            one
            for one in kept.get("channels") or []
            if asked
            in {
                str(one.get("kind") or "").lower(),
                str(one.get("place_id") or "").lower(),
                str(one.get("place_name") or "").lower(),
            }
        ]
        if not found:
            raise sessions.SessionsRefused(
                f"Session {address.upper()} is part of no channel named {channel!r}."
            )
        removed = found[0]
        sessions._cloud(
            session_channels(sessions._token(), address, remove=str(removed["kind"]))
        )
    except sessions.SessionsRefused as refused:
        sessions._exit(refused)
        return
    if as_json:
        print(json.dumps({"address": address.upper(), "removed": removed}, indent=1))
        return
    _print([f"Session {address.upper()} is no longer part of {channel_said(removed)}."])


__all__ = [
    "DISCORD",
    "KINDS",
    "SLACK",
    "app",
    "channel_said",
    "installation_named",
    "installation_said",
    "session_channels",
]
