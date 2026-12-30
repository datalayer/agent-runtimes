# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Your agents in chat channels: `agent channels slack|discord|whatsapp …`.

An agent of yours on Datalayer answers in Slack, Discord or WhatsApp through
an *installation*: Datalayer's own app added to a Slack workspace or a Discord
server, or an app you bring for one agent (on WhatsApp always yours: Datalayer
has no Meta app). ai-agents keeps the installations
(`/api/ai-agents/v1/agents/hosts`, the routes the Studio's channel cards use);
each platform has the same verbs, its places named its own way (a Slack or
Discord channel; a WhatsApp group of the business number, whose 1:1 chats are
its direct messages):

- ``ls``: each installation — its workspace, server or number, its app, its
  state, its delivery, when it was connected, where each agent answers, and
  any agent it still names that was taken down;
- ``install AGENT --channel ID | --anywhere`` (``--group`` on WhatsApp): ship
  an agent (a deployment uid) through Datalayer's app — to the workspace or
  server it is in, else a one-use install link is printed — or, with
  ``--own-app ID``, through your own app, its secrets read from the
  environment (Slack: ``SLACK_SIGNING_SECRET``, ``SLACK_BOT_TOKEN``; Discord:
  ``DISCORD_BOT_TOKEN``; WhatsApp: ``META_APP_SECRET``, ``WHATSAPP_TOKEN``,
  ``WHATSAPP_PIN``), else asked without echo: never a flag, so never in your
  shell's history;
- ``channel INSTALLATION ID --agent AGENT | --off | --clear`` (``group`` on WhatsApp);
- ``pause|resume INSTALLATION``;
- ``uninstall INSTALLATION [--agent AGENT]``;
- ``say "text" --channel ID --agent AGENT`` (``--group ID`` or ``--to PERSON``
  on WhatsApp): post a message **as the agent**, by your hand — a new
  message of the channel, shown with the agent's name, the very post the
  agent makes on its own with its `channel_post` tool. You are its owner, so
  nobody is asked; ``--notify-everyone`` lets mentions of a whole channel
  through. Nothing is asked of the agent and no session opens. Each run
  posts under a key of its own; ``--key`` names one, and the same key posts
  once;
- ``post "question" --channel ID | --direct``: the proof. On Slack it posts
  as you, with your own Slack user token (``SLACK_USER_TOKEN``), a message
  mentioning the installation's bot — the very message a person types — and
  prints the agent's answer in its thread. Discord lets no program post as a
  person (a user token is against its terms) and WhatsApp's API sends only as
  the business number: there ``post`` posts nothing, and says what Datalayer
  would answer there and the exact message to send yourself. Before anything,
  it checks, from the same read, who answers there and that this agent exists
  and runs: a refusal is said here, not posted.

Every refusal is one sentence, and the command exits 1 on it. Nothing secret
is printed.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import (
    TYPE_CHECKING,
    Any,
    Callable,
    Dict,
    List,
    Mapping,
    Optional,
    Sequence,
    Tuple,
)
from urllib.parse import quote

import typer

if TYPE_CHECKING:
    from rich.text import Text

#: ai-agents' routes of the installations and the deployments.
HOSTS_PATH = "/api/ai-agents/v1/agents/hosts"
DEPLOYMENTS_PATH = "/api/ai-agents/v1/agents/deployments"
#: Where Datalayer's Slack service is: its install page and the install of an app you bring.
SLACK_URL_ENV = "DATALAYER_SLACK_URL"
SLACK_URL = "https://slack.datalayer.run"
#: Where Datalayer's Discord and WhatsApp services are.
DISCORD_URL_ENV = "DATALAYER_DISCORD_URL"
DISCORD_URL = "https://discord.datalayer.run"
WHATSAPP_URL_ENV = "DATALAYER_WHATSAPP_URL"
WHATSAPP_URL = "https://whatsapp.datalayer.run"
#: Slack's Web API.
SLACK_API = "https://slack.com/api"

#: What the secrets of an app you bring are read from; never a flag.
SIGNING_SECRET_ENV = "SLACK_SIGNING_SECRET"
BOT_TOKEN_ENV = "SLACK_BOT_TOKEN"
DISCORD_BOT_TOKEN_ENV = "DISCORD_BOT_TOKEN"
META_APP_SECRET_ENV = "META_APP_SECRET"
WHATSAPP_TOKEN_ENV = "WHATSAPP_TOKEN"
WHATSAPP_PIN_ENV = "WHATSAPP_PIN"
#: Your own Slack user token, for `post`: a message is posted as you.
USER_TOKEN_ENV = "SLACK_USER_TOKEN"

#: What Slack's ids look like.
SLACK_CHANNEL_ID = re.compile(r"^[CG][A-Z0-9]{8,}$")
SLACK_APP_ID = re.compile(r"^A[A-Z0-9]{2,32}$")
SIGNING_SECRET = re.compile(r"^[a-f0-9]{32,128}$")
BOT_TOKEN = re.compile(r"^xoxb-[A-Za-z0-9-]{20,300}$")
USER_TOKEN = re.compile(r"^xoxp-[A-Za-z0-9-]{20,300}$")
#: Discord's ids (snowflakes), an application's public key and a bot token.
SNOWFLAKE = re.compile(r"^\d{17,20}$")
DISCORD_PUBLIC_KEY = re.compile(r"^[0-9a-fA-F]{64}$")
DISCORD_BOT_TOKEN = re.compile(r"^[A-Za-z0-9_.-]{50,120}$")
#: The permissions Datalayer's own Discord bot asks, asked of yours too.
DISCORD_PERMISSIONS = "309237763136"
#: Meta's ids, a WhatsApp group's id, an app secret, a system user token, a PIN, a webhook key.
META_ID = re.compile(r"^\d{1,32}$")
WHATSAPP_GROUP_ID = re.compile(r"^[A-Za-z0-9_=+/.-]{8,255}$")
META_APP_SECRET = re.compile(r"^[A-Za-z0-9]{16,128}$")
WHATSAPP_TOKEN = re.compile(r"^[A-Za-z0-9_|.-]{20,4096}$")
WHATSAPP_PIN = re.compile(r"^\d{6}$")
WEBHOOK_KEY = re.compile(r"^[A-Za-z0-9_-]{24}$")

#: An httpx transport standing in for ai-agents, the channel services and Slack in a test.
_TRANSPORT: Optional[Any] = None


def use_transport(transport: Optional[Any]) -> None:
    """What every request of these commands goes through; ``None`` puts the network back."""
    global _TRANSPORT
    _TRANSPORT = transport


class ChannelsRefused(RuntimeError):
    """What was refused, in a sentence."""


class ChannelsUnanswered(ChannelsRefused):
    """Datalayer did not answer: what was asked may or may not have been done."""


#: The key a post is made under: the same key posts once.
POST_KEY = re.compile(r"^[A-Za-z0-9_-]{8,128}$")


@dataclass(frozen=True)
class Kind:
    """One platform: how its installations and places are named."""

    #: The host kind at ai-agents, and the command group's name.
    name: str
    label: str
    #: What a place is (``channel``, or ``group`` on WhatsApp), its id's shape and how to find it.
    place: str
    place_id: "re.Pattern[str]"
    place_hint: str
    #: What an installation is in (a workspace, a server, a number).
    home: str
    #: Where the any-channel agent answers, and where an agent kept to direct messages does.
    anywhere_said: str
    direct_said: str
    #: The installation's place in the platform, from its external id.
    home_of: Callable[[str], str]

    @property
    def command(self) -> str:
        return f"agent channels {self.name}"


def _part(index: int, count: int) -> Callable[[str], str]:
    def of(external_id: str) -> str:
        parts = str(external_id or "").split(":")
        return parts[index] if len(parts) == count else ""

    return of


SLACK = Kind(
    name="slack",
    label="Slack",
    place="channel",
    place_id=SLACK_CHANNEL_ID,
    place_hint="a Slack channel's id (C… or G…)",
    home="workspace",
    anywhere_said="any channel @Datalayer is invited to",
    direct_said="direct messages only",
    home_of=_part(2, 3),
)
DISCORD = Kind(
    name="discord",
    label="Discord",
    place="channel",
    place_id=SNOWFLAKE,
    place_hint="a Discord channel's id (Copy Channel ID, with Developer Mode on)",
    home="server",
    anywhere_said="any channel of the server the bot reads",
    direct_said="direct messages only",
    home_of=_part(1, 2),
)
WHATSAPP = Kind(
    name="whatsapp",
    label="WhatsApp",
    place="group",
    place_id=WHATSAPP_GROUP_ID,
    place_hint="a WhatsApp group's id (from `agent channels whatsapp ls`, or the card's Groups)",
    home="number",
    anywhere_said="any group of the number",
    direct_said="1:1 chats only",
    home_of=_part(1, 2),
)
KINDS: Dict[str, Kind] = {one.name: one for one in (SLACK, DISCORD, WHATSAPP)}


# --- what an installation says (pure) -------------------------------------------------


def agent_at(host: Mapping[str, Any], channel_id: str) -> str:
    """The one agent answering in a channel: the one bound to it, else the
    installation's any-channel agent; ``""`` for none (turned off, or none shipped).
    """
    for rule in host.get("channels") or []:
        if rule.get("id") == channel_id:
            return (
                "" if rule.get("state") == "deny" else str(rule.get("deployment") or "")
            )
    return str(host.get("anywhere") or "")


def scope_of(host: Mapping[str, Any], uid: str) -> Tuple[str, List[str]]:
    """Where an agent answers in an installation: ``anywhere``, ``channels`` (with their ids) or ``direct``."""
    if host.get("anywhere") == uid:
        return "anywhere", []
    ids = [
        str(rule.get("id"))
        for rule in host.get("channels") or []
        if rule.get("state") == "allow" and rule.get("deployment") == uid
    ]
    return ("channels", ids) if ids else ("direct", [])


def scope_said(host: Mapping[str, Any], uid: str, kind: Kind = SLACK) -> str:
    """Where an agent answers, in words."""
    scope, ids = scope_of(host, uid)
    if scope == "anywhere":
        return kind.anywhere_said
    if scope == "channels":
        return f"{'the ' + kind.place if len(ids) == 1 else 'the ' + kind.place + 's'} {', '.join(ids)}"
    return kind.direct_said


def app_said(host: Mapping[str, Any]) -> str:
    """Which app: Datalayer's, or yours with its app id."""
    if host.get("provider") == "custom":
        return f"your own app {host.get('custom_app_id') or ''}".strip()
    app_id = str(host.get("external_id") or "").split(":")[0]
    return f"Datalayer's app{f' {app_id}' if app_id else ''}"


def team_of(host: Mapping[str, Any], kind: Kind = SLACK) -> str:
    """Where an installation was bound: a Slack team id, a Discord server id, a WhatsApp number id."""
    return kind.home_of(str(host.get("external_id") or ""))


def delivery_said(host: Mapping[str, Any]) -> str:
    """Whether Datalayer pushes the installation its events, or it reads its outbox."""
    delivery = host.get("delivery") or {}
    if delivery.get("url"):
        return f"pushed to {delivery['url']}"
    return "read from its outbox (no webhook registered)"


def shipped(
    host: Mapping[str, Any], uid: str, *, channel: str = "", anywhere: bool = False
) -> Dict[str, Any]:
    """The change that ships an agent to an installation (``PATCH``): added to
    those it answers as — what it names that was taken down left out — then
    bound to one channel or answering in any channel.
    """
    gone = set(host.get("missing") or [])
    deployments = [one for one in host.get("deployments") or [] if one not in gone]
    if uid not in deployments:
        deployments.append(uid)
    default = host.get("default_deployment") or ""
    change: Dict[str, Any] = {
        "deployments": deployments,
        "default_deployment": default if default in deployments else deployments[0],
    }
    rules = [
        dict(rule)
        for rule in host.get("channels") or []
        if rule.get("state") == "deny" or rule.get("deployment") in deployments
    ]
    if anywhere:
        change["anywhere"] = uid
    elif host.get("anywhere") in gone:
        change["anywhere"] = ""
    if channel:
        rules = [rule for rule in rules if rule.get("id") != channel] + [
            {"id": channel, "state": "allow", "deployment": uid}
        ]
    change["channels"] = [
        {
            "id": rule["id"],
            "state": rule["state"],
            "deployment": rule.get("deployment", "")
            if rule["state"] == "allow"
            else "",
        }
        for rule in rules
    ]
    return change


#: How an installation's state is drawn: its dot and its word.
STATE_STYLES = {"active": "green", "pending": "yellow", "revoked": "dim"}

_LABEL = 14


def connected_said(at: str) -> str:
    """When an installation was connected: `30 Dec 2026, 06:42 UTC`."""
    stamp = datetime.fromisoformat(at.replace("Z", "+00:00")).astimezone(timezone.utc)
    return f"{stamp.day} {stamp:%b %Y, %H:%M} UTC"


def installation_shown(
    host: Mapping[str, Any], names: Mapping[str, Mapping[str, Any]], kind: Kind = SLACK
) -> "Text":
    """An installation as `ls` draws it: a dot and a word for its state, then
    a row for each thing known of it — the agents last, each with where it
    answers. An ended one is a single dim line.
    """
    from rich.text import Text

    home = team_of(host, kind)
    state = str(host.get("state") or "")
    paused = bool(host.get("paused"))
    ended = state == "revoked"
    style = "yellow" if paused else STATE_STYLES.get(state, "dim")
    shown = Text(no_wrap=True)
    shown.append("○ " if ended else "● ", style=style)
    shown.append(
        str(host.get("name") or f"{kind.label} {kind.home}"),
        style="dim" if ended else "bold",
    )
    shown.append(f"  {state}{', paused' if paused else ''}", style=style)
    if ended:
        shown.append(f"  {home + ' · ' if home else ''}{host.get('uid')}", style="dim")
        return shown

    def row(label: str, *parts: Tuple[str, str]) -> None:
        shown.append(f"\n  {label:<{_LABEL}}", style="dim")
        for said, how in parts:
            shown.append(said, style=how)

    def under(*parts: Tuple[str, str]) -> None:
        row("", ("  ", ""), *parts)

    if home:
        row(kind.home, (home, "cyan"))
    row("app", (app_said(host), ""))
    row("installation", (str(host.get("uid")), "cyan"))
    if state == "active":
        if host.get("bound_at"):
            row("connected", (connected_said(str(host["bound_at"])), ""))
        row("deliveries", (delivery_said(host), ""))
    missing = set(host.get("missing") or [])
    label = "agents"
    for uid in host.get("deployments") or []:
        if uid in missing:
            row(label, ("✗ ", "red"), (uid, "cyan"))
            under(("taken down — nothing answers as it; ship another agent", "red"))
            label = ""
            continue
        named = names.get(uid) or {}
        runs = not named or _running(named)
        row(
            label,
            ("● ", "green" if runs else "red"),
            (str(named.get("agentspec_name") or named.get("slug") or uid), "bold"),
            (f"  {uid}", "cyan"),
        )
        default = (
            f" · default in {kind.direct_said.replace(' only', '')}"
            if uid == host.get("default_deployment")
            else ""
        )
        under((f"answers in {scope_said(host, uid, kind)}{default}", ""))
        if not runs:
            under(("not running: it answers nobody until it runs always on", "red"))
        label = ""
    for uid in sorted(missing - set(host.get("deployments") or [])):
        row(label, ("✗ ", "red"), (uid, "cyan"), ("  named here but taken down", "red"))
        label = ""
    off = [
        str(rule.get("id"))
        for rule in host.get("channels") or []
        if rule.get("state") == "deny"
    ]
    if off:
        row("turned off in", (", ".join(off), "yellow"))
    return shown


def _show(drawn: Sequence[Any]) -> None:
    """Draw on the terminal: colours on a terminal, plain words in a pipe, no line cut."""
    from rich.console import Console

    console = Console(highlight=False)
    for one in drawn:
        console.print(one, soft_wrap=True)


def _running(deployment: Mapping[str, Any]) -> bool:
    record = deployment.get("always_on_record") or {}
    return (
        bool(deployment.get("always_on"))
        and record.get("state") == "running"
        and deployment.get("state", "live") == "live"
    )


def preflight(
    host: Mapping[str, Any],
    names: Mapping[str, Mapping[str, Any]],
    *,
    channel: str = "",
    kind: Kind = SLACK,
) -> str:
    """The agent a message there reaches, or the sentence why none does: what
    Datalayer would refuse, said before anything is posted.
    """
    if host.get("state") != "active":
        raise ChannelsRefused(
            f"Installation {host.get('uid')} is {host.get('state')}: it answers nobody."
        )
    if host.get("paused"):
        raise ChannelsRefused(
            f"Installation {host.get('uid')} is paused: `{kind.command} resume {host.get('uid')}`."
        )
    if channel:
        uid = agent_at(host, channel)
        if not uid:
            ruled = any(
                rule.get("id") == channel for rule in host.get("channels") or []
            )
            raise ChannelsRefused(
                f"It is turned off in {channel}."
                if ruled
                else f"No agent was shipped to {channel}: "
                f"`{kind.command} install AGENT --{kind.place} {channel}` or `--anywhere`."
            )
    else:
        uid = str(host.get("default_deployment") or "")
        if not uid:
            raise ChannelsRefused(
                f"No agent answers in {kind.direct_said.replace(' only', '')} there: ship one first."
            )
    if uid in set(host.get("missing") or []) or (names and uid not in names):
        raise ChannelsRefused(
            f"The agent shipped there ({uid}) was taken down: ship another with `{kind.command} install`."
        )
    named = names.get(uid)
    if named is not None and not _running(named):
        raise ChannelsRefused(
            f"The agent shipped there ({uid}) is not running: keep it always on first."
        )
    return uid


# --- ai-agents, the channel services and Slack ------------------------------------------


def _client(timeout: float = 20.0) -> Any:
    import httpx

    return httpx.Client(timeout=timeout, transport=_TRANSPORT)


def _detail(response: Any) -> str:
    try:
        body = response.json() or {}
    except ValueError:
        body = {}
    said = body.get("detail") or body.get("error") if isinstance(body, dict) else None
    return str(said or f"HTTP {response.status_code}")[:300]


class Datalayer:
    """The ai-agents service with your token: the installations and your deployments."""

    def __init__(self, url: str, token: str) -> None:
        if not token:
            raise ChannelsRefused(
                "Your installations are on Datalayer: `datalayer sign in`."
            )
        self.url = url.rstrip("/")
        self.headers = {"Authorization": f"Bearer {token}"}

    def _ask(
        self, method: str, path: str, body: Optional[Mapping[str, Any]] = None
    ) -> Dict[str, Any]:
        import httpx

        try:
            with _client() as client:
                response = client.request(
                    method, f"{self.url}{path}", headers=self.headers, json=body
                )
        except httpx.HTTPError as error:
            raise ChannelsUnanswered(
                f"Datalayer could not be reached at {self.url}: {error}"
            ) from None
        if response.status_code >= 300:
            said = _detail(response)
            seconds = str(response.headers.get("Retry-After") or "").strip()
            if response.status_code == 429 and seconds.isdigit():
                said = f"{said.rstrip('.')}: try again in {seconds} seconds."
            raise ChannelsRefused(said)
        return dict(response.json() or {})

    def hosts(self, kind: str = "slack") -> List[Dict[str, Any]]:
        """Your installations of one platform: one read of them all."""
        return [
            one
            for one in self._ask("GET", HOSTS_PATH).get("hosts") or []
            if one.get("kind") == kind
        ]

    def deployments(self) -> Dict[str, Dict[str, Any]]:
        return {
            str(one["uid"]): one
            for one in self._ask("GET", DEPLOYMENTS_PATH).get("deployments") or []
        }

    def register(self, body: Mapping[str, Any]) -> Dict[str, Any]:
        return self._ask("POST", HOSTS_PATH, body)

    def change(self, uid: str, body: Mapping[str, Any]) -> Dict[str, Any]:
        return dict(self._ask("PATCH", f"{HOSTS_PATH}/{uid}", body).get("host") or {})

    def disconnect(self, uid: str) -> Dict[str, Any]:
        return self._ask("DELETE", f"{HOSTS_PATH}/{uid}")

    def say(self, uid: str, body: Mapping[str, Any]) -> Dict[str, Any]:
        """Post as an agent of the installation, by its owner's hand: the post."""
        return dict(
            self._ask("POST", f"{HOSTS_PATH}/{uid}/posts", body).get("post") or {}
        )


def _service(
    kind: Kind, url: str, path: str, body: Mapping[str, Any], *, connected: bool = True
) -> Dict[str, Any]:
    """One of Datalayer's channel services answers a request of the install of an app you bring."""
    import httpx

    try:
        with _client(60.0) as client:
            response = client.post(f"{url.rstrip('/')}{path}", json=dict(body))
    except httpx.HTTPError as error:
        raise ChannelsRefused(
            f"Datalayer's {kind.label} service could not be reached at {url}: {error}"
        ) from None
    if response.status_code >= 300:
        raise ChannelsRefused(_detail(response))
    answer = dict(response.json() or {})
    if connected and answer.get("connected") is not True:
        raise ChannelsRefused(
            f"Datalayer's {kind.label} service did not say the app was connected."
        )
    return answer


def connect_own_app(slack_url: str, body: Mapping[str, str]) -> Dict[str, Any]:
    """Hand the app you bring to Datalayer's Slack service (``POST /slack/apps/install``)."""
    return _service(SLACK, slack_url, "/slack/apps/install", body)


class Slack:
    """Slack's Web API, as you (a user token)."""

    def __init__(self, token: str) -> None:
        self.headers = {"Authorization": f"Bearer {token}"}

    def call(self, method: str, **params: Any) -> Dict[str, Any]:
        import httpx

        try:
            with _client() as client:
                response = client.post(
                    f"{SLACK_API}/{method}", headers=self.headers, data=params
                )
        except httpx.HTTPError as error:
            raise ChannelsRefused(f"Slack could not be reached: {error}") from None
        answer = dict(response.json() or {})
        if not answer.get("ok"):
            raise ChannelsRefused(
                f"Slack refused {method}: {answer.get('error') or response.status_code}."
            )
        return answer

    def bot_of(self, app_id: str, pages: int = 10) -> str:
        """The bot user of an app in the workspace: bounded pages of users.list."""
        cursor = ""
        for _ in range(pages):
            answer = self.call(
                "users.list", limit=200, **({"cursor": cursor} if cursor else {})
            )
            for member in answer.get("members") or []:
                if (
                    member.get("is_bot")
                    and (member.get("profile") or {}).get("api_app_id") == app_id
                    and not member.get("deleted")
                ):
                    return str(member["id"])
            cursor = str(
                (answer.get("response_metadata") or {}).get("next_cursor") or ""
            )
            if not cursor:
                break
        raise ChannelsRefused(
            f"The app {app_id} has no bot in this workspace: is it installed there?"
        )


def answer_in_thread(
    slack: Slack,
    channel: str,
    ts: str,
    bot: str,
    *,
    timeout: float,
    every: float = 2.0,
    sleep: Any = time.sleep,
) -> str:
    """The bot's answer in the thread of a message: polled, returned once it stops changing."""
    deadline = time.monotonic() + timeout
    last, stable = "", 0
    while time.monotonic() < deadline:
        sleep(every)
        replies = (
            slack.call("conversations.replies", channel=channel, ts=ts, limit=50).get(
                "messages"
            )
            or []
        )
        said = "\n\n".join(
            str(one.get("text") or "")
            for one in replies
            if one.get("ts") != ts and (one.get("user") == bot or one.get("bot_id"))
        )
        if said and said == last:
            stable += 1
            # Unchanged over three reads: the answer stopped streaming.
            if stable >= 2:
                return said
        else:
            stable = 0
        last = said
    if last:
        return last
    raise ChannelsRefused(
        f"No answer in {int(timeout)} s. A refusal is said to you privately in Slack (only you see it); "
        "`agent channels slack ls` says who answers where."
    )


# --- the commands -----------------------------------------------------------------------


app = typer.Typer(
    name="channels",
    help="Ship your agents to chat channels and prove they answer.",
    no_args_is_help=True,
    pretty_exceptions_show_locals=False,
)


def _group(kind: Kind, help_text: str) -> typer.Typer:
    group = typer.Typer(
        name=kind.name,
        help=help_text,
        no_args_is_help=True,
        pretty_exceptions_show_locals=False,
    )
    app.add_typer(group)
    return group


slack = _group(
    SLACK, "Install an agent in Slack, list, post as it, ask it and uninstall."
)
discord = _group(
    DISCORD,
    "Install an agent in Discord, list, post as it, prove it answers and uninstall.",
)
whatsapp = _group(
    WHATSAPP,
    "Install an agent on a WhatsApp number, list, post as it, prove it answers, uninstall.",
)


def _datalayer() -> Datalayer:
    from agent_runtimes.agent import cloud_sessions
    from agent_runtimes.commands import sessions

    try:
        url = cloud_sessions._ai_agents_url()
    except cloud_sessions.CloudSessionsRefused as refused:
        raise ChannelsRefused(str(refused)) from None
    return Datalayer(url, sessions._token())


def _url(env: str, default: str) -> str:
    return (os.environ.get(env) or default).rstrip("/")


def _slack_url() -> str:
    return _url(SLACK_URL_ENV, SLACK_URL)


def _say(lines: Sequence[str]) -> None:
    for line in lines:
        typer.echo(line)


def _refused(refused: Exception) -> None:
    typer.echo(f"✗ {refused}", err=True)
    raise typer.Exit(1)


def _named(
    hosts: Sequence[Mapping[str, Any]],
    named: str,
    *,
    active: bool = False,
    kind: Kind = SLACK,
) -> Dict[str, Any]:
    """The installation somebody names: its uid, its name or its workspace's, server's or number's id."""
    asked = named.strip().lower()
    found = [
        one
        for one in hosts
        if one.get("state") != "revoked"
        and (not active or one.get("state") == "active")
        and asked
        in {
            str(one.get("uid") or "").lower(),
            str(one.get("name") or "").lower(),
            team_of(one, kind).lower(),
        }
    ]
    if len(found) == 1:
        return dict(found[0])
    listed = ", ".join(
        f"{one.get('name') or '?'} ({one.get('uid')})"
        for one in hosts
        if one.get("state") != "revoked"
    )
    if found:
        raise ChannelsRefused(
            f"{named!r} names more than one installation: {listed}. Say its uid."
        )
    raise ChannelsRefused(
        f"No {kind.label} installation of yours is named {named!r}. Yours: {listed or 'none'}."
    )


def _secret(
    env: str, label: str, pattern: "re.Pattern[str]", platform: str = "Slack"
) -> str:
    """A secret from the environment, else asked without echo; never a flag."""
    value = (os.environ.get(env) or "").strip()
    if not value:
        if not sys.stdin.isatty():
            raise ChannelsRefused(
                f"Set {env} in the environment: the {label} is never a flag."
            )
        value = typer.prompt(f"The app's {label}", hide_input=True).strip()
    if not pattern.match(value):
        raise ChannelsRefused(f"That is not a {platform} {label}.")
    return value


def _place(kind: Kind, value: str, option: str) -> str:
    """A place's id as given, checked: a channel's, or a WhatsApp group's."""
    value = value.strip()
    if value and not kind.place_id.match(value):
        raise ChannelsRefused(f"{option} is {kind.place_hint}, not {value!r}.")
    return value


def _agent(
    datalayer: Datalayer, kind: Kind, agent: str
) -> Tuple[Dict[str, Dict[str, Any]], str]:
    """Your deployments, and the name of the one shipped: refused when it is not yours."""
    names = datalayer.deployments()
    if agent not in names:
        raise ChannelsRefused(
            f"{agent} is not one of your deployments: `{kind.command} ls` names them."
        )
    return names, str(names[agent].get("agentspec_name") or agent)


def _register_own(
    datalayer: Datalayer, kind: Kind, app_id: str, label: str, agent: str, channel: str
) -> Dict[str, Any]:
    """The pending installation of an app you bring: the agent answering in the one
    channel (or group) named, else in any; its one-use bind code.
    """
    made = datalayer.register(
        {
            "kind": kind.name,
            "provider": "custom",
            "custom_app_id": app_id,
            "name": label,
            "deployments": [agent],
            "anywhere": "" if channel else agent,
        }
    )
    if channel:
        datalayer.change(
            str(made["host"]["uid"]),
            {"channels": [{"id": channel, "state": "allow", "deployment": agent}]},
        )
    return made


def _ship_with_datalayer_app(
    datalayer: Datalayer,
    kind: Kind,
    *,
    agent: str,
    label: str,
    channel: str,
    anywhere: bool,
    home: str,
    install_url: str,
) -> None:
    """Ship through Datalayer's app: to the one workspace or server it is in (or the
    one named), else register a pending installation and print its install link.
    """
    installed = [
        one
        for one in datalayer.hosts(kind.name)
        if one.get("provider") == "datalayer" and one.get("state") == "active"
    ]
    if home or len(installed) == 1:
        host = _named(installed, home, kind=kind) if home else installed[0]
        changed = datalayer.change(
            str(host["uid"]), shipped(host, agent, channel=channel, anywhere=anywhere)
        )
        where = kind.anywhere_said if anywhere else channel
        _say(
            [
                f"Shipped: {label} answers in {where} of {changed.get('name') or host.get('name')}, from the next mention on."
            ]
        )
        if channel:
            _say([f"Invite @Datalayer to {channel} if it is not there yet."])
        return
    if installed:
        raise ChannelsRefused(
            f"Datalayer's app is installed in several {kind.home}s: say which with --{kind.home} "
            f"({', '.join(str(one.get('name') or one.get('uid')) for one in installed)})."
        )
    made = datalayer.register(
        {
            "kind": kind.name,
            "provider": "datalayer",
            "name": label,
            "deployments": [agent],
            "anywhere": agent if anywhere else "",
        }
    )
    if channel:
        datalayer.change(
            str(made["host"]["uid"]),
            {"channels": [{"id": channel, "state": "allow", "deployment": agent}]},
        )
    _say(
        [
            f"Datalayer's app is not in a {kind.home} of yours yet. Open this link within ten minutes to add it:",
            f"  {install_url}?datalayer_bind={quote(str(made['bind_code']))}",
            f"Then {label} answers in {kind.anywhere_said if anywhere else channel}; `{kind.command} ls` says so.",
        ]
    )


def _where(kind: Kind, channel: str, anywhere: bool) -> None:
    if channel and anywhere:
        raise ChannelsRefused(f"Say --{kind.place} or --anywhere, not both.")


# The verbs every platform has, made once for each: ls, say, channel (group), pause, resume, uninstall.


def _host_verbs(kind: Kind, group: typer.Typer) -> None:
    place = kind.place

    @group.command(
        name="ls",
        short_help=f"List your {kind.label} installations and where each agent answers.",
    )
    def ls_command(
        agent: str = typer.Option(
            "",
            "--agent",
            "-a",
            help="Only the installations that name this deployment uid.",
        ),
        show_all: bool = typer.Option(False, "--all", help="Ended installations too."),
        as_json: bool = typer.Option(False, "--json", help="Print them as JSON."),
    ) -> None:
        """List your installations.

        Each with where it is (its name and id), its app (Datalayer's or your
        own, with its app id), its state, when it was connected, where its
        deliveries go, where each agent answers (anywhere, its channels or
        groups, or direct messages only), where it is turned off, and every
        agent it still names that was taken down (✗: nothing answers as it).
        A green dot is an active installation, or an agent that runs; yellow
        is paused or pending; red answers nobody. Ended installations are
        counted, and drawn dim with --all.
        Two reads, whatever the number of installations.
        """
        try:
            datalayer = _datalayer()
            every = datalayer.hosts(kind.name)
            hosts = [one for one in every if show_all or one.get("state") != "revoked"]
            ended = len(every) - len(hosts)
            if agent:
                hosts = [
                    one
                    for one in hosts
                    if agent in (one.get("deployments") or [])
                    or agent in (one.get("missing") or [])
                ]
            names = datalayer.deployments() if hosts else {}
        except ChannelsRefused as refused:
            _refused(refused)
            return
        if as_json:
            print(json.dumps({"installations": hosts}, indent=1))
            return
        from rich.text import Text

        live = [one for one in hosts if one.get("state") != "revoked"]
        drawn: List[Any] = []
        for host in live:
            drawn += [installation_shown(host, names, kind), ""]
        drawn += [
            installation_shown(host, names, kind) for host in hosts if host not in live
        ]
        if not hosts:
            drawn.append(
                f"No {kind.label} installation: `{kind.command} install AGENT --anywhere`."
            )
        if ended and not agent:
            drawn.append(
                Text(
                    f"{ended} ended installation{'s' if ended > 1 else ''}: --all shows {'them' if ended > 1 else 'it'}",
                    style="dim",
                )
            )
        _show(drawn[:-1] if drawn and drawn[-1] == "" else drawn)

    @group.command(
        name="say",
        short_help=f"Post a message as the agent (not as you) in a {place}.",
    )
    def say_command(
        text: str = typer.Argument(..., help="What the agent says."),
        channel: str = typer.Option(
            "",
            f"--{place}",
            f"-{place[0]}",
            help=f"The {place} to post in (its id).",
        ),
        to: str = typer.Option(
            "",
            "--to",
            help="A linked person's own chat: their WhatsApp id (within 24 hours of their last message).",
            hidden=kind is not WHATSAPP,
        ),
        agent: str = typer.Option(
            "",
            "--agent",
            "-a",
            help="The agent that says it (a deployment uid); implied when the installation has one.",
        ),
        home: str = typer.Option(
            "",
            f"--{kind.home}",
            f"-{kind.home[0]}",
            help="The installation, when you have several: its uid, its name or its id there.",
        ),
        notify_everyone: bool = typer.Option(
            False,
            "--notify-everyone",
            help="Let mentions of a whole channel through (@channel, @here, @everyone, a role, many people).",
        ),
        key: str = typer.Option(
            "",
            "--key",
            help="A key of your own (8 to 128 letters, digits, - or _): the same key posts once, however often the command runs.",
        ),
        as_json: bool = typer.Option(False, "--json", help="Print the post as JSON."),
    ) -> None:
        """Post a message AS THE AGENT, not as you.

        A new message of the channel (never a reply in a thread), shown with
        the agent's name: the post the agent makes on its own with its
        `channel_post` tool, made here by its owner's hand. You are the
        approval, so nobody is asked; Datalayer records that you posted it.
        Nothing is asked of the agent: no turn runs and no session opens
        (`post` asks it a question, as you). Refused in a sentence when the
        agent may not post there: a channel bound to another agent or turned
        off, a paused installation, an app that is not in the channel, a
        WhatsApp chat outside its 24 hours, or too many posts this hour.

        Each run posts under a key of its own, so running the command twice
        posts twice. A script that may run twice says `--key`: the same key
        posts once. A run Datalayer did not answer says its key, to run it
        again with.
        """
        try:
            key = key.strip()
            if key and not POST_KEY.match(key):
                raise ChannelsRefused(
                    f"--key is 8 to 128 letters, digits, - or _, not {key!r}."
                )
            key = key or f"say-{uuid.uuid4().hex}"
            if to and kind is not WHATSAPP:
                raise ChannelsRefused(
                    f"--to is a person's own chat, on WhatsApp only: say --{place} ID."
                )
            if bool(channel) == bool(to):
                raise ChannelsRefused(
                    f"Say --{place} ID or --to PERSON."
                    if kind is WHATSAPP
                    else f"Say --{place} ID."
                )
            channel = _place(kind, channel, f"--{place}")
            to = to.strip()
            if to and not META_ID.match(to):
                raise ChannelsRefused(
                    f"--to is the person's WhatsApp id (digits), not {to!r}."
                )
            if not text.strip():
                raise ChannelsRefused("There is nothing to say.")
            datalayer = _datalayer()
            hosts = [
                one
                for one in datalayer.hosts(kind.name)
                if one.get("state") == "active"
            ]
            if home:
                host = _named(hosts, home, active=True, kind=kind)
            elif len(hosts) == 1:
                host = hosts[0]
            else:
                raise ChannelsRefused(
                    f"{len(hosts)} active {kind.label} installations: "
                    + (
                        f"say which with --{kind.home}."
                        if hosts
                        else "install one first."
                    )
                )
            shipped_there = [
                one
                for one in host.get("deployments") or []
                if one not in set(host.get("missing") or [])
            ]
            if not agent and len(shipped_there) == 1:
                agent = str(shipped_there[0])
            if not agent:
                raise ChannelsRefused(
                    f"{host.get('name') or host['uid']} has {len(shipped_there)} agents: "
                    "say which one speaks with --agent."
                )
            if agent not in shipped_there:
                raise ChannelsRefused(
                    f"{agent} is not installed in {host.get('name') or host['uid']}: "
                    f"`{kind.command} ls` says where it is."
                )
            try:
                posted = datalayer.say(
                    str(host["uid"]),
                    {
                        "deployment_uid": agent,
                        "place_id": to or channel,
                        "place_kind": "direct" if to else "channel",
                        "text": text,
                        "mass_mentions": notify_everyone,
                        "key": key,
                    },
                )
            except ChannelsUnanswered as unanswered:
                raise ChannelsRefused(
                    f"{unanswered} It may or may not have been posted: run it "
                    f"again with --key {key}, which posts it once."
                ) from None
        except ChannelsRefused as refused:
            _refused(refused)
            return
        if as_json:
            print(json.dumps({"post": posted}, indent=1))
            return
        where = posted.get("place") or {}
        place_id = str(where.get("id") or to or channel)
        name = str(where.get("name") or "")
        named = f"{name} ({place_id})" if name and name != place_id else place_id
        _say(
            [
                f"Posted as {posted.get('agent') or agent} (the agent, not you) in "
                f"{'the chat of' if to else place} {named} of {host.get('name') or host['uid']}: "
                + (
                    "it was already posted, nothing was posted again."
                    if posted.get("duplicate")
                    else f"message {posted.get('id')}."
                )
            ]
        )

    @group.command(
        name=place,
        short_help=f"Bind a {place} to one agent, turn it off, or clear its rule.",
    )
    def channel_command(
        installation: str = typer.Argument(
            ..., help="The installation: its uid, its name or its id there."
        ),
        channel: str = typer.Argument(..., help=f"The {place}'s id."),
        agent: str = typer.Option(
            "", "--agent", "-a", help="The agent answering there (a deployment uid)."
        ),
        off: bool = typer.Option(False, "--off", help="Nobody answers there."),
        clear: bool = typer.Option(
            False,
            "--clear",
            help=f"Remove the {place}'s rule: the any-{place} agent answers.",
        ),
    ) -> None:
        """Set one channel's (or group's) rule.

        `--agent` binds it to that agent alone (bound to an agent wins over the
        any-channel agent); `--off` turns it off; `--clear` removes its rule.
        """
        try:
            if sum(map(bool, (agent, off, clear))) != 1:
                raise ChannelsRefused("Say one of --agent AGENT, --off or --clear.")
            channel = channel.strip()
            if not kind.place_id.match(channel):
                raise ChannelsRefused(f"{channel!r} is not {kind.place_hint}.")
            datalayer = _datalayer()
            host = _named(datalayer.hosts(kind.name), installation, kind=kind)
            rules = [
                {
                    "id": rule["id"],
                    "state": rule["state"],
                    "deployment": rule.get("deployment", ""),
                }
                for rule in host.get("channels") or []
                if rule.get("id") != channel
                and rule.get("deployment", "") not in set(host.get("missing") or [])
            ]
            body: Dict[str, Any] = {}
            if agent:
                if agent not in (host.get("deployments") or []):
                    body = shipped(host, agent, channel=channel)
                else:
                    rules.append({"id": channel, "state": "allow", "deployment": agent})
            elif off:
                rules.append({"id": channel, "state": "deny", "deployment": ""})
            datalayer.change(str(host["uid"]), body or {"channels": rules})
        except ChannelsRefused as refused:
            _refused(refused)
            return
        _say(
            [
                f"{channel}: {'answered by ' + agent if agent else 'turned off' if off else 'rule removed'}, from the next message on."
            ]
        )

    def _pause(installation: str, paused: bool) -> None:
        try:
            datalayer = _datalayer()
            host = _named(datalayer.hosts(kind.name), installation, kind=kind)
            datalayer.change(str(host["uid"]), {"paused": paused})
        except ChannelsRefused as refused:
            _refused(refused)
            return
        _say(
            [
                f"{host.get('name') or host['uid']}: {'paused, it answers nobody' if paused else 'resumed'}."
            ]
        )

    @group.command(name="pause", short_help="Pause an installation: it answers nobody.")
    def pause_command(
        installation: str = typer.Argument(
            ..., help="The installation: uid, name or id there."
        ),
    ) -> None:
        """Pause an installation until resumed."""
        _pause(installation, True)

    @group.command(name="resume", short_help="Resume a paused installation.")
    def resume_command(
        installation: str = typer.Argument(
            ..., help="The installation: uid, name or id there."
        ),
    ) -> None:
        """Resume a paused installation."""
        _pause(installation, False)

    @group.command(
        name="uninstall",
        short_help="Disconnect an installation, or take one agent out of it.",
    )
    def uninstall_command(
        installation: str = typer.Argument(
            ..., help="The installation: uid, name or id there."
        ),
        agent: str = typer.Option(
            "",
            "--agent",
            "-a",
            help="Only take this agent out of it; the rest still answer.",
        ),
        yes: bool = typer.Option(
            False, "--yes", "-y", help="Disconnect without asking."
        ),
    ) -> None:
        """Disconnect an installation, or take one agent out of it.

        Disconnected, its key opens nothing, the accounts linked to it are
        unlinked and its pending deliveries are dropped. With `--agent`, only
        that agent stops answering there.
        """
        try:
            datalayer = _datalayer()
            host = _named(datalayer.hosts(kind.name), installation, kind=kind)
            if agent:
                left = [
                    one
                    for one in host.get("deployments") or []
                    if one != agent and one not in set(host.get("missing") or [])
                ]
                if agent not in (host.get("deployments") or []):
                    raise ChannelsRefused(
                        f"{host.get('name') or host['uid']} does not answer as {agent}."
                    )
                if not left:
                    raise ChannelsRefused(
                        f"{agent} is the last agent there: disconnect it without --agent."
                    )
                datalayer.change(str(host["uid"]), {"deployments": left})
                _say(
                    [f"{agent} no longer answers in {host.get('name') or host['uid']}."]
                )
                return
            if not yes and not typer.confirm(
                f"Disconnect {host.get('name') or host['uid']}?"
            ):
                raise typer.Exit(1)
            ended = datalayer.disconnect(str(host["uid"]))
        except ChannelsRefused as refused:
            _refused(refused)
            return
        _say(
            [
                f"Disconnected {host.get('name') or host['uid']}: {ended.get('links', 0)} links ended."
            ]
        )


for _kind, _typer in ((SLACK, slack), (DISCORD, discord), (WHATSAPP, whatsapp)):
    _host_verbs(_kind, _typer)


def _proven_here(
    kind: Kind, home: str, *, channel: str, direct: bool
) -> Tuple[Dict[str, Any], str]:
    """The installation a `post` names and the agent Datalayer would run there,
    or the sentence why none: one read of the installations, one of the deployments.
    """
    if bool(channel) == direct:
        raise ChannelsRefused(f"Say --{kind.place} ID or --direct.")
    datalayer = _datalayer()
    hosts = [one for one in datalayer.hosts(kind.name) if one.get("state") == "active"]
    if home:
        host = _named(hosts, home, active=True, kind=kind)
    elif len(hosts) == 1:
        host = hosts[0]
    else:
        raise ChannelsRefused(
            f"{len(hosts)} active {kind.label} installations: "
            + (f"say which with --{kind.home}." if hosts else "install one first.")
        )
    return host, preflight(host, datalayer.deployments(), channel=channel, kind=kind)


# --- Slack ---------------------------------------------------------------------------------


@slack.command(
    name="install",
    short_help="Ship an agent to Slack, through Datalayer's app or your own.",
)
def install_command(
    agent: str = typer.Argument(
        ..., help="The agent's deployment uid (Studio → the agent → Deploy)."
    ),
    channel: str = typer.Option(
        "", "--channel", "-c", help="Answer in this channel alone (its id, C…)."
    ),
    anywhere: bool = typer.Option(
        False, "--anywhere", help="Answer in any channel the bot is invited to."
    ),
    workspace: str = typer.Option(
        "",
        "--workspace",
        "-w",
        help="Which installation of Datalayer's app: name, team id or uid.",
    ),
    own_app: str = typer.Option(
        "", "--own-app", help="Your own Slack app's id (A…), for this agent alone."
    ),
) -> None:
    """Ship an agent to Slack.

    Through Datalayer's app: to the workspace it is installed in (`--workspace`
    when there are several), bound to one channel (`--channel C…`) or answering
    in any channel (`--anywhere`, replacing the agent answering there now). With
    none installed yet, a one-use install link is printed (ten minutes).

    Through your own app (`--own-app A…`): its signing secret and bot token are
    read from SLACK_SIGNING_SECRET and SLACK_BOT_TOKEN, else asked without echo,
    and sent to Datalayer's Slack service, which keeps them encrypted. The
    Request URL to set in your app is printed.
    """
    try:
        channel = _place(SLACK, channel, "--channel")
        _where(SLACK, channel, anywhere)
        datalayer = _datalayer()
        _, label = _agent(datalayer, SLACK, agent)
        if own_app:
            if not SLACK_APP_ID.match(own_app.strip()):
                raise ChannelsRefused(
                    f"--own-app is your Slack app's id (A…), not {own_app!r}."
                )
            signing = _secret(SIGNING_SECRET_ENV, "signing secret", SIGNING_SECRET)
            bot = _secret(BOT_TOKEN_ENV, "bot token", BOT_TOKEN)
            made = _register_own(
                datalayer, SLACK, own_app.strip(), label, agent, channel
            )
            connected = connect_own_app(
                _slack_url(),
                {
                    "bind_code": made["bind_code"],
                    "app_id": own_app.strip(),
                    "signing_secret": signing,
                    "bot_token": bot,
                },
            )
            _say(
                [
                    f"Connected: {label} answers through your app {own_app.strip()} in {connected.get('name') or 'your workspace'}.",
                    f"Request URL (Event Subscriptions and Interactivity): {connected.get('request_url')}",
                    f"Bot events: {', '.join(connected.get('bot_events') or [])}",
                ]
            )
            return
        if not channel and not anywhere:
            raise ChannelsRefused(
                "Say where it answers: --channel C… (one channel) or --anywhere (any channel)."
            )
        _ship_with_datalayer_app(
            datalayer,
            SLACK,
            agent=agent,
            label=label,
            channel=channel,
            anywhere=anywhere,
            home=workspace,
            install_url=f"{_slack_url()}/slack/install",
        )
    except ChannelsRefused as refused:
        _refused(refused)


@slack.command(
    name="post",
    short_help="Post a message to an agent in Slack, as you, and print its answer.",
)
def post_command(
    text: str = typer.Argument(..., help="What to ask."),
    channel: str = typer.Option(
        "", "--channel", "-c", help="The channel to ask in (its id, C…)."
    ),
    direct: bool = typer.Option(
        False, "--direct", help="Ask in your direct messages with the bot."
    ),
    workspace: str = typer.Option(
        "",
        "--workspace",
        "-w",
        help="The installation, when your token's workspace has several.",
    ),
    timeout: float = typer.Option(
        120.0, "--timeout", help="Seconds to wait for the answer."
    ),
) -> None:
    """Post a message to an agent in Slack, as you, and print its answer.

    Your Slack user token (SLACK_USER_TOKEN, xoxp-…, with chat:write and the
    history scope of where you ask) posts the very message a person types —
    a mention of the installation's bot — then the answer is read in its
    thread. Before anything is posted, the installation is read: a channel
    turned off, no agent shipped there, an agent taken down or not running is
    said here. Being linked to Datalayer is yours to do once, in Slack.
    """
    try:
        if bool(channel) == direct:
            raise ChannelsRefused("Say --channel C… or --direct.")
        channel = _place(SLACK, channel, "--channel")
        token = (os.environ.get(USER_TOKEN_ENV) or "").strip()
        if not USER_TOKEN.match(token):
            raise ChannelsRefused(
                f"Set {USER_TOKEN_ENV} to your Slack user token (xoxp-…): the message is posted as you."
            )
        you = Slack(token)
        team = str(you.call("auth.test").get("team_id") or "")
        datalayer = _datalayer()
        hosts = [
            one
            for one in datalayer.hosts("slack")
            if one.get("state") == "active" and (not team or team_of(one) == team)
        ]
        if workspace:
            host = _named(hosts, workspace, active=True)
        elif len(hosts) == 1:
            host = hosts[0]
        else:
            raise ChannelsRefused(
                f"{len(hosts)} active installations in your token's workspace ({team}): "
                + ("say which with --workspace." if hosts else "install one first.")
            )
        uid = preflight(host, datalayer.deployments(), channel=channel)
        app_id = (
            str(host.get("custom_app_id") or "")
            if host.get("provider") == "custom"
            else str(host.get("external_id") or "").split(":")[0]
        )
        bot = you.bot_of(app_id)
        where = channel or str(
            you.call("conversations.open", users=bot).get("channel", {}).get("id") or ""
        )
        posted = you.call("chat.postMessage", channel=where, text=f"<@{bot}> {text}")
        typer.echo(f"Asked {uid} in {where}; waiting for the answer…", err=True)
        said = answer_in_thread(you, where, str(posted["ts"]), bot, timeout=timeout)
    except ChannelsRefused as refused:
        _refused(refused)
        return
    _say([said])


# --- Discord -------------------------------------------------------------------------------


def _discord_url() -> str:
    return _url(DISCORD_URL_ENV, DISCORD_URL)


@discord.command(
    name="install",
    short_help="Ship an agent to Discord, through Datalayer's app or your own.",
)
def discord_install_command(
    agent: str = typer.Argument(
        ..., help="The agent's deployment uid (Studio → the agent → Deploy)."
    ),
    channel: str = typer.Option(
        "", "--channel", "-c", help="Answer in this channel alone (its id)."
    ),
    anywhere: bool = typer.Option(
        False, "--anywhere", help="Answer in any channel of the server."
    ),
    server: str = typer.Option(
        "",
        "--server",
        "-s",
        help="Which server: an installation's name, server id or uid; with --own-app, the server's id.",
    ),
    own_app: str = typer.Option(
        "", "--own-app", help="Your own Discord application's id, for this agent alone."
    ),
    public_key: str = typer.Option(
        "",
        "--public-key",
        help="With --own-app: its Public Key (General Information; public).",
    ),
) -> None:
    """Ship an agent to Discord.

    Through Datalayer's app: to the server it is in (`--server` when there are
    several), bound to one channel (`--channel ID`) or answering in any channel
    (`--anywhere`, replacing the agent answering there now). With it in no
    server of yours yet, a one-use link adding it is printed (ten minutes).

    Through your own application (`--own-app ID --public-key KEY`): add its bot
    to your server with the link printed, then its bot token is read from
    DISCORD_BOT_TOKEN, else asked without echo, and sent to Datalayer's Discord
    service, which keeps it encrypted. The Interactions Endpoint URL to set in
    your application is printed.
    """
    try:
        channel = _place(DISCORD, channel, "--channel")
        _where(DISCORD, channel, anywhere)
        if own_app:
            own_app = own_app.strip()
            if not SNOWFLAKE.match(own_app):
                raise ChannelsRefused(
                    f"--own-app is your Discord application's id (digits), not {own_app!r}."
                )
            if not DISCORD_PUBLIC_KEY.match(public_key.strip()):
                raise ChannelsRefused(
                    "--public-key is your application's Public Key (64 hex characters, General Information)."
                )
            if server and not SNOWFLAKE.match(server.strip()):
                raise ChannelsRefused(
                    f"With --own-app, --server is the server's id (digits), not {server!r}."
                )
        datalayer = _datalayer()
        _, label = _agent(datalayer, DISCORD, agent)
        if own_app:
            token = _secret(
                DISCORD_BOT_TOKEN_ENV, "bot token", DISCORD_BOT_TOKEN, "Discord"
            )
            typer.echo(
                "Your bot must be in your server first: "
                f"https://discord.com/oauth2/authorize?client_id={own_app}&integration_type=0"
                f"&permissions={DISCORD_PERMISSIONS}&scope=bot%20applications.commands",
                err=True,
            )
            made = _register_own(datalayer, DISCORD, own_app, label, agent, channel)
            body = {
                "bind_code": made["bind_code"],
                "application_id": own_app,
                "public_key": public_key.strip().lower(),
                "bot_token": token,
                **({"guild_id": server.strip()} if server else {}),
            }
            connected = _service(DISCORD, _discord_url(), "/discord/apps/install", body)
            _say(
                [
                    f"Connected: {label} answers through your application {own_app} in {connected.get('name') or 'your server'}.",
                    f"Interactions Endpoint URL (General Information): {connected.get('interactions_url')}",
                ]
            )
            return
        if not channel and not anywhere:
            raise ChannelsRefused(
                "Say where it answers: --channel ID (one channel) or --anywhere (any channel)."
            )
        _ship_with_datalayer_app(
            datalayer,
            DISCORD,
            agent=agent,
            label=label,
            channel=channel,
            anywhere=anywhere,
            home=server,
            install_url=f"{_discord_url()}/discord/install",
        )
    except ChannelsRefused as refused:
        _refused(refused)


@discord.command(
    name="post",
    short_help="Say who answers a message there, and the exact message to send.",
)
def discord_post_command(
    text: str = typer.Argument(..., help="What to ask."),
    channel: str = typer.Option(
        "", "--channel", "-c", help="The channel to ask in (its id)."
    ),
    direct: bool = typer.Option(
        False, "--direct", help="Ask in your direct messages with the bot."
    ),
    server: str = typer.Option(
        "", "--server", "-s", help="The installation, when you have several."
    ),
) -> None:
    """Prove where an agent answers in Discord, without posting as you.

    Discord lets no program post as a person (driving your account with its
    token is against Discord's terms), and the bot's own messages are not
    questions. So nothing is posted: the installation is read, and what
    Datalayer would answer is said — a channel turned off, no agent shipped
    there, an agent taken down or not running is a refusal here — then the
    exact message to send yourself. The answer comes in a thread started on
    your message; its session is then listed by `agent sessions ls --cloud`.
    """
    try:
        channel = _place(DISCORD, channel, "--channel")
        host, uid = _proven_here(DISCORD, server, channel=channel, direct=direct)
    except ChannelsRefused as refused:
        _refused(refused)
        return
    bot = "@Datalayer" if host.get("provider") != "custom" else "your bot"
    where = (
        f"channel {channel} of server {team_of(host, DISCORD) or host.get('name')}"
        if channel
        else f"a direct message with {bot}"
    )
    _say(
        [
            f"{uid} answers there. Discord lets no program post as you: nothing was posted.",
            f"In {where}, send:",
            f"  {bot} {text}" if channel else f"  {text}",
            f"or: /ask question:{text}",
            "The answer comes in a thread on your message (a refusal is said to you alone);"
            " `agent sessions ls --cloud` then lists its session.",
        ]
    )


# --- WhatsApp ------------------------------------------------------------------------------


def _whatsapp_url() -> str:
    return _url(WHATSAPP_URL_ENV, WHATSAPP_URL)


@whatsapp.command(
    name="install",
    short_help="Ship an agent to a WhatsApp number, through your own Meta app.",
)
def whatsapp_install_command(
    agent: str = typer.Argument(
        ..., help="The agent's deployment uid (Studio → the agent → Deploy)."
    ),
    app_id: str = typer.Option(
        ..., "--app-id", help="Your Meta app's id (App settings → Basic)."
    ),
    support: str = typer.Option(
        ...,
        "--support",
        help="How a person reaches a human of yours (an address, a number).",
    ),
    privacy: str = typer.Option(
        ..., "--privacy", help="Your privacy policy's address (https://…)."
    ),
    group: str = typer.Option(
        "",
        "--group",
        "-g",
        help="Answer in this group of the number alone (its id); else in any.",
    ),
    phone_number_id: str = typer.Option(
        "", "--phone-number-id", help="Which number, when the token reaches several."
    ),
    waba_id: str = typer.Option(
        "",
        "--waba-id",
        help="The WhatsApp business account, when the token's grant names none.",
    ),
    webhook_key: str = typer.Option(
        "",
        "--webhook-key",
        help="The key of a webhook address printed before, already set in the app.",
    ),
) -> None:
    """Ship an agent to a WhatsApp number.

    Datalayer has no Meta app: the number answers through yours. First the
    webhook address and verify token to put in your app's WhatsApp
    configuration are printed; once Meta verified it (Enter, or run again
    with `--webhook-key KEY`), the app's secret and a system user token with
    both WhatsApp permissions are read from META_APP_SECRET and WHATSAPP_TOKEN
    (else asked without echo; the number's PIN from WHATSAPP_PIN when it has
    one) and sent to Datalayer's WhatsApp service, which keeps them
    encrypted. The agent answers in the number's 1:1 chats, and in any group
    of the number, or only in the group `--group` names.
    """
    try:
        group = _place(WHATSAPP, group, "--group")
        for option, value in (
            ("--app-id", app_id),
            ("--phone-number-id", phone_number_id),
            ("--waba-id", waba_id),
        ):
            if value and not META_ID.match(value.strip()):
                raise ChannelsRefused(f"{option} is a Meta id (digits), not {value!r}.")
        if webhook_key and not WEBHOOK_KEY.match(webhook_key.strip()):
            raise ChannelsRefused(
                "--webhook-key is the 24-character key of an address printed before."
            )
        if not privacy.strip().startswith("https://"):
            raise ChannelsRefused(
                "--privacy is your privacy policy's https:// address."
            )
        datalayer = _datalayer()
        _, label = _agent(datalayer, WHATSAPP, agent)
        if not webhook_key:
            address = _service(
                WHATSAPP,
                _whatsapp_url(),
                "/whatsapp/install/webhook",
                {},
                connected=False,
            )
            _say(
                [
                    "In your Meta app, WhatsApp → Configuration → Webhook, set:",
                    f"  Callback URL: {address.get('callback_url')}",
                    f"  Verify token: {address.get('verify_token')}",
                    f"  and subscribe to: {', '.join(address.get('fields') or [])}",
                ]
            )
            if not sys.stdin.isatty():
                _say([f"Then run again with --webhook-key {address.get('key')}."])
                return
            typer.prompt(
                "Press Enter once Meta verified it", default="", show_default=False
            )
            webhook_key = str(address.get("key") or "")
        secret = _secret(META_APP_SECRET_ENV, "app secret", META_APP_SECRET, "Meta")
        token = _secret(WHATSAPP_TOKEN_ENV, "system user token", WHATSAPP_TOKEN, "Meta")
        pin = (os.environ.get(WHATSAPP_PIN_ENV) or "").strip()
        if pin and not WHATSAPP_PIN.match(pin):
            raise ChannelsRefused(f"{WHATSAPP_PIN_ENV} is the number's six-digit PIN.")
        made = _register_own(datalayer, WHATSAPP, app_id.strip(), label, agent, group)
        body = {
            "bind_code": made["bind_code"],
            "webhook_key": webhook_key.strip(),
            "app_id": app_id.strip(),
            "app_secret": secret,
            "token": token,
            **({"phone_number_id": phone_number_id.strip()} if phone_number_id else {}),
            **({"waba_id": waba_id.strip()} if waba_id else {}),
            **({"pin": pin} if pin else {}),
            "support": support.strip(),
            "privacy": privacy.strip(),
        }
        connected = _service(WHATSAPP, _whatsapp_url(), "/whatsapp/install", body)
    except ChannelsRefused as refused:
        _refused(refused)
        return
    where = f"the group {group}" if group else WHATSAPP.anywhere_said
    _say(
        [
            f"Connected: {label} answers on {connected.get('name') or 'your number'}, in its 1:1 chats and in {where}."
        ]
    )


@whatsapp.command(
    name="post",
    short_help="Say who answers a message there, and the exact message to send.",
)
def whatsapp_post_command(
    text: str = typer.Argument(..., help="What to ask."),
    group: str = typer.Option(
        "", "--group", "-g", help="The group to ask in (its id)."
    ),
    direct: bool = typer.Option(
        False, "--direct", help="Ask in your own 1:1 chat with the number."
    ),
    number: str = typer.Option(
        "", "--number", "-n", help="The installation, when you have several."
    ),
) -> None:
    """Prove where an agent answers on WhatsApp, without posting as you.

    WhatsApp's Cloud API sends only as the business number, never as a person:
    nothing is posted. The installation is read and what Datalayer would answer
    is said — a group turned off, no agent shipped there, an agent taken down
    or not running is a refusal here — then the exact message to send from your
    phone. Its session is then listed by `agent sessions ls --cloud`.
    """
    try:
        group = _place(WHATSAPP, group, "--group")
        host, uid = _proven_here(WHATSAPP, number, channel=group, direct=direct)
    except ChannelsRefused as refused:
        _refused(refused)
        return
    name = str(host.get("name") or "the number")
    _say(
        [
            f"{uid} answers there. WhatsApp sends only as the business number, never as you: nothing was posted.",
            f"In group {group}, send (naming it, or @-mentioning the number):"
            if group
            else f"In your 1:1 chat with {name}, send:",
            f"  {name} {text}" if group else f"  {text}",
            "Write `link` there first if your Datalayer account is not linked yet;"
            " `agent sessions ls --cloud` then lists the session your message opened.",
        ]
    )


__all__ = [
    "DISCORD",
    "KINDS",
    "SLACK",
    "WHATSAPP",
    "agent_at",
    "app",
    "answer_in_thread",
    "installation_shown",
    "preflight",
    "scope_of",
    "shipped",
    "use_transport",
]
