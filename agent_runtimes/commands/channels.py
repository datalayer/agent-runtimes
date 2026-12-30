# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Your agents in chat channels: `agent channels slack|discord|whatsapp …`.

An agent of yours on Datalayer answers in Slack, Discord or WhatsApp through
an *installation*: an app you bring for the agent (a Slack app, a Discord
application, a Meta app with a WhatsApp number), connected to Datalayer.
Datalayer has no app of its own to install. ai-agents keeps the installations
(`/api/ai-agents/v1/agents/hosts`, the routes the Studio's channel cards use);
each platform has the same verbs, its places named its own way (a Slack or
Discord channel; a WhatsApp group of the business number, whose 1:1 chats are
its direct messages):

- ``setup AGENT [--name NAME] [--channel ID] [--own-app ID]``: the easy way,
  from nothing to an agent that answers, one numbered step at a time. Each
  step does its part (Slack's app is created here; the agent is shipped as
  ``install`` ships it), or says what to do in the provider's console and
  waits for Enter, or asks one value: an id with echo, checked by its shape
  before anything is called; a secret from its environment variable, else
  without echo. What is known and is no secret is kept in
  ``~/.datalayer/channels/<platform>-<agent>.json``, a file only you read: a
  second run continues at the first step not done, ``--restart`` forgets it.
  It ends on a check of the installation and on what to try. Not in a
  terminal it asks nothing, prints its steps and exits 2. The verbs below are
  its parts, for a script or for a change;
- ``ls``: each installation — its workspace, server or number, its app, its
  state, its delivery, when it was connected, where each agent answers, and
  any agent it still names that was taken down;
- ``app create --name NAME``: make the app you bring. Slack creates it from
  a manifest, with a configuration token read from ``SLACK_CONFIG_TOKEN``;
  its secrets go to a file only you read, and what Slack leaves to a person
  is printed as numbered steps. With no token, or with ``--manual``, every
  step is printed and nothing is created; ``app manifest`` prints the
  manifest, ``app delete`` deletes the app. Discord and Meta let no program
  create an application: there ``app create`` prints the numbered steps a
  person does in their console;
- ``install AGENT --own-app ID [--channel ID | --anywhere]`` (``--group`` on
  WhatsApp): ship an agent (a deployment uid) through that app. Without
  ``--own-app`` it is refused before anything is asked, with ``setup`` and
  the two commands to run. The app's secrets are read from the environment (Slack:
  ``SLACK_SIGNING_SECRET``, ``SLACK_BOT_TOKEN``; Discord:
  ``DISCORD_BOT_TOKEN``; WhatsApp: ``META_APP_SECRET``, ``WHATSAPP_TOKEN``,
  ``WHATSAPP_PIN``, ``WHATSAPP_VERIFY_TOKEN``), else asked without echo: never a flag, so never in your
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
import secrets
import sys
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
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
from urllib.parse import urlencode

import typer
from typer.core import TyperGroup

if TYPE_CHECKING:
    from rich.text import Text

#: ai-agents' routes of the installations and the deployments.
HOSTS_PATH = "/api/ai-agents/v1/agents/hosts"
DEPLOYMENTS_PATH = "/api/ai-agents/v1/agents/deployments"
#: Where Datalayer's Slack service is: the install of an app you bring.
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
#: The webhook verify token of a Meta app you bring: yours, else one made and kept here.
WHATSAPP_VERIFY_TOKEN_ENV = "WHATSAPP_VERIFY_TOKEN"
#: Your own Slack user token, for `post`: a message is posted as you.
USER_TOKEN_ENV = "SLACK_USER_TOKEN"

#: A Slack app configuration token, for `app create`: it makes and deletes apps.
CONFIG_TOKEN_ENV = "SLACK_CONFIG_TOKEN"
CONFIG_TOKEN = re.compile(r"^xoxe\.xoxp-[A-Za-z0-9-]{20,600}$")
#: Where a person manages their Slack apps.
SLACK_APPS = "https://api.slack.com/apps"
#: Where a person manages their Discord applications and their Meta apps.
DISCORD_APPS = "https://discord.com/developers/applications"
META_APPS = "https://developers.facebook.com/apps"
META_BUSINESS = "https://business.facebook.com/settings"
#: What a manifest writes where the app's id goes: Slack gives the id on create.
APP_ID_MARK = "{{APP_ID}}"
#: The bot scopes and events Datalayer's Slack service asks of an app you bring.
OWN_APP_SCOPES = (
    "app_mentions:read",
    "assistant:write",
    "chat:write",
    "im:history",
    "users:read",
)
OWN_APP_EVENTS = (
    "agent_session_stopped",
    "app_home_opened",
    "app_mention",
    "app_uninstalled",
    "assistant_thread_started",
    "message.im",
    "tokens_revoked",
)
#: Slack's longest app name.
SLACK_APP_NAME = 35
#: What Slack says of a configuration token it no longer takes.
CONFIG_TOKEN_REFUSED = frozenset(
    {"invalid_auth", "not_authed", "token_expired", "token_revoked"}
)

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
#: The permissions Datalayer's Discord service asks of the bot you bring.
DISCORD_PERMISSIONS = "309237763136"
#: Meta's ids, a WhatsApp group's id, an app secret, a system user token, a PIN, a webhook verify token.
META_ID = re.compile(r"^\d{1,32}$")
WHATSAPP_GROUP_ID = re.compile(r"^[A-Za-z0-9_=+/.-]{8,255}$")
META_APP_SECRET = re.compile(r"^[A-Za-z0-9]{16,128}$")
WHATSAPP_TOKEN = re.compile(r"^[A-Za-z0-9_|.-]{20,4096}$")
WHATSAPP_PIN = re.compile(r"^\d{6}$")
WHATSAPP_VERIFY_TOKEN = re.compile(r"^[\x21-\x7e]{8,256}$")

#: An httpx transport standing in for ai-agents, the channel services and Slack in a test.
_TRANSPORT: Optional[Any] = None


def use_transport(transport: Optional[Any]) -> None:
    """What every request of these commands goes through; ``None`` puts the network back."""
    global _TRANSPORT
    _TRANSPORT = transport


class ChannelsRefused(RuntimeError):
    """What was refused, in a sentence."""


class SlackRefused(ChannelsRefused):
    """What Slack refused, with its own word for it."""

    def __init__(self, said: str, error: str) -> None:
        super().__init__(said)
        self.error = error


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
    #: The app a person brings (``Slack app``), where it answers (``in Slack``)
    #: and what `install` is told after ``--own-app <app-id>``.
    own_app: str
    where: str
    install_with: str
    #: What became of an installation made through an app Datalayer shared.
    before_said: str = ""

    @property
    def command(self) -> str:
        return f"agent channels {self.name}"

    def setup_said(self, agent: str = "<deployment-uid>") -> str:
        """The one command that puts an agent there, step by step."""
        return f"`{self.command} setup {agent}`"

    def two_commands(self, agent: str = "AGENT") -> str:
        """The two commands that install an agent: the app a person brings, then its install."""
        return (
            f'`{self.command} app create --name "My agent"`, then'
            f" `{self.command} install {agent} --own-app <app-id> {self.install_with}`"
        )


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
    anywhere_said="any channel your app is invited to",
    direct_said="direct messages only",
    home_of=_part(2, 3),
    own_app="Slack app",
    where="in Slack",
    install_with="--channel C…",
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
    own_app="Discord application",
    where="in Discord",
    install_with="--public-key <public-key> --channel <channel-id>",
    before_said=(
        "An agent installed before, through an application Datalayer shared,"
        " is installed again through yours."
    ),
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
    own_app="Meta app",
    where="on WhatsApp",
    install_with="--support <how to reach you> --privacy https://…",
    before_said=(
        "A number connected before, through an app Datalayer shared,"
        " is installed again through yours."
    ),
)
KINDS: Dict[str, Kind] = {one.name: one for one in (SLACK, DISCORD, WHATSAPP)}


# --- what each console teaches: said once, by `setup`, `app create` and `install` alike ---

#: How a person links their Datalayer account in Slack.
SLACK_FIRST_MENTION = (
    "the first mention posts a link that connects your Datalayer account:"
    " it works once, for ten minutes"
)
#: How a Discord channel's id is copied.
DISCORD_CHANNEL_ID_SAID = (
    "in Discord, turn on Developer Mode (User Settings, Advanced), then"
    " right-click the channel and choose Copy Channel ID"
)
#: The number a Meta app answers on, and what Meta checks of it.
WHATSAPP_NUMBER_SAID = (
    "Add your business's number: in the app's WhatsApp setup, with its"
    " display name and the code Meta sends to it, and add a payment method to"
    " the WhatsApp account. Wait for Meta to verify the display name: the"
    " install refuses a number whose name Meta has not verified."
)
#: The shape of a webhook verify token, as WHATSAPP_VERIFY_TOKEN checks it.
VERIFY_TOKEN_SHAPE = "8 to 256 printable characters, with no space"


def slack_request_url_said(app_id: str, url: str = "") -> str:
    """The step that verifies a Slack app's Request URL, on Event Subscriptions."""
    url = url or f"{_slack_url()}/slack/apps/{app_id}/events"
    return (
        f"Verify its Request URL: open {SLACK_APPS}/{app_id}/event-subscriptions ;"
        f" the Request URL is {url} (paste it there if it is not) and Slack says"
        " Verified. If Slack says the URL did not respond, press Retry. Then"
        " Save Changes."
    )


def discord_create_said(name: str) -> str:
    """The step that creates a Discord application, which a person does."""
    return (
        f"Create the Discord application: open {DISCORD_APPS} , choose New"
        f' Application and name it {name} (Discord may ask "Are you human?").'
    )


def discord_private_said(app_id: str) -> str:
    """The step that makes a Discord application private, in the order Discord takes."""
    page = f"{DISCORD_APPS}/{app_id}"
    return (
        f"Make it private: open {page}/installation , set Install Link to"
        f" None and save; then open {page}/bot , turn Public Bot off and save."
        " In that order: Discord refuses the second before the first"
        ' ("Private application cannot have a default authorization link").'
    )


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
    """Which app answers: the one you brought, with its id."""
    return f"your app {host.get('custom_app_id') or ''}".strip()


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
                f"`{kind.command} {kind.place} {host.get('uid')} {channel} --agent AGENT`."
            )
    else:
        uid = str(host.get("default_deployment") or "")
        if not uid:
            raise ChannelsRefused(
                f"No agent answers in {kind.direct_said.replace(' only', '')} there: ship one first."
            )
    if uid in set(host.get("missing") or []) or (names and uid not in names):
        raise ChannelsRefused(
            f"The agent shipped there ({uid}) was taken down: ship another with"
            f" `{kind.command} {kind.place} {host.get('uid')} {kind.place.upper()} --agent AGENT`."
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
    """Slack's Web API, as you (a user token, or a configuration token)."""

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
        try:
            answer = dict(response.json() or {})
        except ValueError:
            answer = {}
        if not answer.get("ok"):
            word = str(answer.get("error") or response.status_code)
            # Why a manifest is refused: Slack's sentence and where in the manifest.
            why = "; ".join(
                f"{one.get('message')} at {one.get('pointer')}"
                for one in (answer.get("errors") or [])[:5]
                if isinstance(one, dict)
            )
            raise SlackRefused(
                f"Slack refused {method}: {word}{f' ({why})' if why else ''}.", word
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


class _SetupFirst(TyperGroup):
    """A channel's commands as `--help` lists them: `setup`, the easy way, first."""

    def list_commands(self, ctx: Any) -> List[str]:
        return sorted(super().list_commands(ctx), key=lambda name: name != "setup")


def _group(kind: Kind, help_text: str) -> typer.Typer:
    group = typer.Typer(
        name=kind.name,
        cls=_SetupFirst,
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


def _interactive() -> bool:
    """Whether a person is at the keyboard: a question is asked of a terminal alone."""
    return sys.stdin.isatty()


def _hidden(prompt: str) -> str:
    """One value asked without echo: every secret a person types comes through here."""
    return str(typer.prompt(prompt, hide_input=True)).strip()


def _secret(
    env: str,
    label: str,
    pattern: "re.Pattern[str]",
    platform: str = "Slack",
    *,
    again: bool = False,
    prompt: str = "",
) -> str:
    """A secret from the environment, else asked without echo; never a flag.
    With ``again``, one typed with the wrong shape is asked again.
    """
    value = (os.environ.get(env) or "").strip()
    typed = not value
    while True:
        if typed:
            if not _interactive():
                raise ChannelsRefused(
                    f"Set {env} in the environment: the {label} is never a flag."
                )
            value = _hidden(prompt or f"The app's {label}")
        if pattern.match(value):
            return value
        if not (typed and again):
            raise ChannelsRefused(f"That is not a {platform} {label}.")
        typer.echo(f"    That is not a {platform} {label}: asked again.")


def _place(kind: Kind, value: str, option: str) -> str:
    """A place's id as given, checked: a channel's, or a WhatsApp group's.
    With no option named, it is an answer somebody typed.
    """
    value = value.strip()
    if value and not kind.place_id.match(value):
        raise ChannelsRefused(
            f"{option} is {kind.place_hint}, not {value!r}."
            if option
            else f"{value!r} is not {kind.place_hint}."
        )
    return value


#: What the id of an app a person brings looks like, and how it is said.
_APP_IDS: Dict[str, Tuple["re.Pattern[str]", str]] = {
    "slack": (SLACK_APP_ID, "your Slack app's id (A…)"),
    "discord": (SNOWFLAKE, "your Discord application's id (digits)"),
    "whatsapp": (META_ID, "a Meta id (digits)"),
}


def _app_id(kind: Kind, value: str, option: str = "--own-app") -> str:
    """The id of the app a person brings, checked by its shape before any call."""
    value = value.strip()
    pattern, said = _APP_IDS[kind.name]
    if not pattern.match(value):
        raise ChannelsRefused(
            f"{option} is {said}, not {value!r}."
            if option
            else f"{value!r} is not {said}."
        )
    return value


def _public_key(value: str, option: str = "--public-key") -> str:
    """A Discord application's Public Key, as Datalayer's Discord service takes it."""
    value = value.strip().lower()
    if not DISCORD_PUBLIC_KEY.match(value):
        raise ChannelsRefused(
            f"{option or 'That'} is{'' if option else ' not'} your application's"
            " Public Key (64 hex characters, General Information)."
        )
    return value


def _privacy(value: str, option: str = "--privacy") -> str:
    """A privacy policy's address, which Meta requires of a WhatsApp number."""
    value = value.strip()
    if not value.startswith("https://"):
        raise ChannelsRefused(
            f"{option or 'That'} is{'' if option else ' not'} your privacy policy's"
            " https:// address."
        )
    return value


def _pin() -> str:
    """A WhatsApp number's two-step PIN, from the environment when it has one."""
    pin = (os.environ.get(WHATSAPP_PIN_ENV) or "").strip()
    if pin and not WHATSAPP_PIN.match(pin):
        raise ChannelsRefused(f"{WHATSAPP_PIN_ENV} is the number's six-digit PIN.")
    return pin


def _agent(
    datalayer: Datalayer, kind: Kind, agent: str
) -> Tuple[Dict[str, Dict[str, Any]], str]:
    """Your deployments, and the name of the one shipped: refused when it is not yours."""
    names = datalayer.deployments()
    if agent not in names:
        yours = ", ".join(
            f"{uid} ({one.get('slug') or one.get('agentspec_name') or 'unnamed'})"
            for uid, one in names.items()
        )
        raise ChannelsRefused(
            f"{agent} is not one of your deployments, which are named by their uid: "
            f"{yours or 'you have none (`agent specs deploy` makes one)'}."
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


def _own_app(kind: Kind, own_app: str, agent: str) -> str:
    """The id of the app a person brings, as `--own-app` gave it: with none, the
    install is refused here, before anything is asked, with the two commands to run.
    """
    own_app = own_app.strip()
    if not own_app:
        raise ChannelsRefused(
            f"Installing an agent {kind.where} takes a {kind.own_app} of your own:"
            f" {kind.setup_said(agent)} does it step by step; or run"
            f" {kind.two_commands(agent)}."
            + (f" {kind.before_said}" if kind.before_said else "")
        )
    return own_app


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

        Each with where it is (its name and id), the app you brought (its
        id), its state, when it was connected, where its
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
                f"No {kind.label} installation: {kind.setup_said()} sets one up step"
                f" by step; or run {kind.two_commands()}."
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


# --- Slack: an app of your own, made from a manifest ---------------------------------------


def own_app_manifest(name: str, slack_url: str) -> Dict[str, Any]:
    """The manifest of a Slack app you bring for an agent: the scopes and events
    Datalayer's Slack service asks, its Request URL written with the mark where
    the app's id goes. No redirect URL and no token rotation: its bot token is
    the one *Install to Workspace* gives.
    """
    events = f"{slack_url}/slack/apps/{APP_ID_MARK}/events"
    return {
        "_metadata": {"major_version": 2},
        "display_information": {
            "name": name,
            "description": "An agent of yours on Datalayer, answering in Slack.",
            "background_color": "#24292f",
        },
        "features": {
            "app_home": {
                "home_tab_enabled": True,
                "messages_tab_enabled": True,
                "messages_tab_read_only_enabled": False,
            },
            # Slack takes `agent_view` alone from a new app (`assistant_view` is an older app's).
            "agent_view": {
                "agent_description": "Ask your agent on Datalayer. It answers in the thread."
            },
            "bot_user": {"display_name": name, "always_online": True},
        },
        "oauth_config": {"scopes": {"bot": list(OWN_APP_SCOPES)}},
        "settings": {
            "event_subscriptions": {
                "request_url": events,
                "bot_events": list(OWN_APP_EVENTS),
            },
            "interactivity": {"is_enabled": True, "request_url": events},
            "org_deploy_enabled": False,
            "socket_mode_enabled": False,
            "token_rotation_enabled": False,
        },
    }


def manifest_of(manifest: Mapping[str, Any], app_id: str = "") -> Dict[str, Any]:
    """A manifest for the app of that id; with none yet, without the settings
    that name it (its events and its interactivity), which Slack is given once
    the app has an id.
    """
    if app_id:
        return dict(json.loads(json.dumps(manifest).replace(APP_ID_MARK, app_id)))
    staged = dict(json.loads(json.dumps(manifest)))
    settings = dict(staged.get("settings") or {})
    for part in ("event_subscriptions", "interactivity"):
        if APP_ID_MARK in json.dumps(settings.get(part)):
            del settings[part]
    if settings or "settings" in staged:
        staged["settings"] = settings
    if APP_ID_MARK in json.dumps(staged):
        raise ChannelsRefused(
            f"{APP_ID_MARK} is read in a manifest's event_subscriptions and interactivity alone."
        )
    return staged


def _manifest(name: str, file: str) -> Dict[str, Any]:
    """The manifest an app is made from: Datalayer's, or the JSON file named, under that name."""
    name = name.strip()
    if not name or len(name) > SLACK_APP_NAME:
        raise ChannelsRefused(
            f"--name is the app's name in Slack, 1 to {SLACK_APP_NAME} characters."
        )
    if not file:
        return own_app_manifest(name, _slack_url())
    try:
        manifest = json.loads(Path(file).read_text())
    except (OSError, ValueError):
        manifest = None
    if not isinstance(manifest, dict):
        raise ChannelsRefused(f"{file} is not a JSON manifest.")
    manifest["display_information"] = {
        **(manifest.get("display_information") or {}),
        "name": name,
    }
    bot = (manifest.get("features") or {}).get("bot_user")
    if isinstance(bot, dict):
        bot["display_name"] = name
    return manifest


def _apps_home(kind: Kind = SLACK) -> Path:
    return Path.home() / ".datalayer" / kind.name


def _keep(path: Path, record: Mapping[str, Any]) -> Path:
    """Write a record in a file only its owner reads, in a folder only they open."""
    home = path.parent
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    home.chmod(0o700)
    written = json.dumps(dict(record), indent=2)
    beside = path.with_name(f".{path.name}.{os.getpid()}")
    descriptor = os.open(beside, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(descriptor, "w") as file:
            file.write(written)
        os.replace(beside, path)
    finally:
        beside.unlink(missing_ok=True)
    path.chmod(0o600)
    return path


def _keep_file(kind: Kind, app_id: str, record: Mapping[str, Any]) -> Path:
    """Keep what is known of an app you bring in a file only its owner reads."""
    return _keep(_apps_home(kind) / f"{app_id}.json", record)


def _kept_app(app_id: str) -> Dict[str, Any]:
    """What `app create` kept of an app: its name and its secrets; nothing when it kept none."""
    try:
        return dict(json.loads((_apps_home() / f"{app_id}.json").read_text()))
    except (OSError, ValueError):
        return {}


def _keep_app(app_id: str, name: str, credentials: Mapping[str, Any]) -> Path:
    """Keep an app's secrets in a file only its owner reads: Slack answers them once."""
    return _keep_file(
        SLACK,
        app_id,
        {
            "app_id": app_id,
            "name": name,
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            **{
                key: str(credentials.get(key) or "")
                for key in (
                    "client_id",
                    "client_secret",
                    "signing_secret",
                    "verification_token",
                )
            },
        },
    )


def _own_signing(app_id: str, *, again: bool = False, prompt: str = "") -> str:
    """The signing secret of an app you bring: the environment's, else the one
    `app create` kept, else asked without echo.
    """
    kept = str(_kept_app(app_id).get("signing_secret") or "")
    if kept and not (os.environ.get(SIGNING_SECRET_ENV) or "").strip():
        if not SIGNING_SECRET.match(kept):
            raise ChannelsRefused(
                f"{_apps_home() / f'{app_id}.json'} holds no Slack signing secret."
            )
        return kept
    return _secret(
        SIGNING_SECRET_ENV,
        "signing secret",
        SIGNING_SECRET,
        again=again,
        prompt=prompt,
    )


def _configuring(token: str = "") -> Slack:  # nosec B107
    """Slack, with a configuration token: the one given (asked without echo),
    else the environment's; never a flag, never said.
    """
    token = token or (os.environ.get(CONFIG_TOKEN_ENV) or "").strip()
    if not token:
        raise ChannelsRefused(
            f"Set {CONFIG_TOKEN_ENV}, a configuration token made at {SLACK_APPS}"
            " (Your App Configuration Tokens): it is never a flag."
        )
    if not CONFIG_TOKEN.match(token):
        raise ChannelsRefused(
            f"{CONFIG_TOKEN_ENV} is not a Slack configuration token (xoxe.xoxp-…)."
        )
    return Slack(token)


def _configure(slack: Slack, method: str, **params: Any) -> Dict[str, Any]:
    """One request of Slack's manifest API; a token Slack no longer takes is said as such."""
    try:
        return slack.call(method, **params)
    except SlackRefused as refused:
        if refused.error not in CONFIG_TOKEN_REFUSED:
            raise
        raise ChannelsRefused(
            f"Slack did not take the configuration token ({refused.error}):"
            f" create a new one at {SLACK_APPS} and set {CONFIG_TOKEN_ENV}."
        ) from None


_STEP_PARTS = re.compile(r"(`[^`]+`|https://[^\s,;)]+|\([^()]*\))")


def steps_shown(steps: Sequence[str], start: int = 1) -> "Text":
    """Numbered steps as they are drawn: the number and what the step is in
    bold, then what to do on a line of its own — an address underlined, a
    command (written between backticks, which are not printed) in green, an
    aside in parentheses dim.
    """
    from rich.text import Text

    shown = Text()
    for index, step in enumerate(steps):
        title, _, body = step.partition(": ")
        if index:
            shown.append("\n\n")
        shown.append(f"{start + index:>2}  ", style="bold cyan")
        if not body:
            title, body = "", title
        shown.append(title, style="bold")
        if title and body:
            shown.append("\n    ")
        for part in _STEP_PARTS.split(body):
            if part.startswith("`"):
                shown.append(part[1:-1], style="green")
            elif part.startswith("https://"):
                shown.append(part, style="underline blue")
            elif part.startswith("("):
                shown.append(part, style="dim")
            else:
                shown.append(part)
    return shown


def _app_name(name: str, platform: str) -> str:
    name = name.strip()
    if not name:
        raise ChannelsRefused(f"--name is the app's name at {platform}.")
    return name


def _by_hand(kind: Kind, name: str, why: str, steps: Sequence[str]) -> None:
    """The steps a person does in a browser to make the app they bring, drawn
    as Slack's `--manual` draws them: nothing is created, nothing is asked.
    """
    from rich.text import Text

    _show(
        [
            Text.assemble(
                (f"By hand, in a browser, for the {kind.own_app} {name}", "bold"),
                (f"  ({why})", "dim"),
            ),
            "",
            steps_shown(steps),
            "",
            _easy_way(kind),
        ]
    )


def _easy_way(kind: Kind, flags: str = "") -> "Text":
    """The line that names `setup`: the same steps, asked and done one at a time."""
    from rich.text import Text

    return Text.assemble(
        ("The easy way, step by step: ", "dim"),
        (f"{kind.command} setup <deployment-uid>{flags}", "green"),
    )


class EventsNotSet(ChannelsRefused):
    """A Slack app was created, but not given its events: its id is known."""

    def __init__(self, said: str, app_id: str) -> None:
        super().__init__(said)
        self.app_id = app_id


def _slack_app_created(
    slack_api: Slack, name: str, whole: Mapping[str, Any], said: str
) -> Tuple[str, Path]:
    """Create a Slack app from its manifest, in three requests: the manifest is
    checked, the app is created, then it is given its events under its own
    Request URL. Its id, and the file its secrets are kept in. What
    `app create` and `setup` both run.
    """
    staged = manifest_of(whole)
    home = _apps_home()
    for kept in sorted(home.glob("A*.json")) if home.is_dir() else []:
        if _kept_app(kept.stem).get("name") == name:
            raise ChannelsRefused(
                f"An app named {name} was created here already ({kept.stem}):"
                f" `agent channels slack app delete {kept.stem}` deletes it, or say another --name."
            )
    _configure(
        slack_api,
        "apps.manifest.validate",
        manifest=json.dumps(manifest_of(whole, "A0000000000")),
    )
    made = _configure(slack_api, "apps.manifest.create", manifest=json.dumps(staged))
    app_id = str(made.get("app_id") or "")
    credentials = made.get("credentials") or {}
    if not SLACK_APP_ID.match(app_id) or not credentials.get("signing_secret"):
        raise ChannelsRefused(
            "Slack answered no app id or no signing secret: look for the app at"
            f" {SLACK_APPS} before running this again."
        )
    path = _keep_app(app_id, name, credentials)
    if staged != whole:
        try:
            _configure(
                slack_api,
                "apps.manifest.update",
                app_id=app_id,
                manifest=json.dumps(manifest_of(whole, app_id)),
            )
        except ChannelsRefused as refused:
            raise EventsNotSet(
                f"The app {app_id} was created and its secrets are kept in {path},"
                f" but its events were not set ({str(refused).rstrip('.')}):"
                f" paste what `agent channels slack app manifest {said} --app {app_id}`"
                f" prints at {SLACK_APPS}/{app_id}/app-manifest.",
                app_id,
            ) from None
    return app_id, path


def _slack_shipped(
    datalayer: Datalayer,
    *,
    label: str,
    agent: str,
    own_app: str,
    channel: str,
    signing: str,
    bot: str,
) -> Dict[str, Any]:
    """Ship an agent through a Slack app you bring: its pending installation at
    ai-agents, then the app handed to Datalayer's Slack service. What `install`
    and `setup` both run.
    """
    made = _register_own(datalayer, SLACK, own_app, label, agent, channel)
    return connect_own_app(
        _slack_url(),
        {
            "bind_code": made["bind_code"],
            "app_id": own_app,
            "signing_secret": signing,
            "bot_token": bot,
        },
    )


def _connected(
    label: str,
    app_id: str,
    where: str,
    rows: Sequence[Tuple[str, str, str]],
    steps: Sequence[str],
) -> None:
    """An install that connected, as it is drawn: a green dot and *Connected*,
    the agent in bold, the app's id and where it answers; a dim-labelled row
    for each thing to know (its value styled as given); then what is left to
    the person, numbered. Colours on a terminal, plain words in a pipe.
    """
    from rich.text import Text

    width = max((len(name) for name, _, _ in rows), default=0)
    _show(
        [
            Text.assemble(
                ("● Connected", "green"),
                ("  ", ""),
                (label, "bold"),
                ("  ", ""),
                (app_id, "cyan"),
                (f"  {where}", ""),
            ),
            *(
                Text.assemble((f"  {name:<{width}}  ", "dim"), (value, style))
                for name, value, style in rows
            ),
            "",
            Text("Left to you", style="bold"),
            "",
            steps_shown(steps),
        ]
    )


def _left_to_you(app_id: str, name: str, *, signing: bool = False) -> List[str]:
    """What Slack leaves to a person once the app exists, each with its address or command."""
    page = f"{SLACK_APPS}/{app_id}"
    secrets = (
        f"Copy its Signing Secret from {page}/general (App Credentials) and its Bot"
        f" User OAuth Token (xoxb-…) from {page}/oauth, then give them without echo with"
        f" `read -rs {SIGNING_SECRET_ENV} && export {SIGNING_SECRET_ENV}` and"
        f" `read -rs {BOT_TOKEN_ENV} && export {BOT_TOKEN_ENV}`"
        if signing
        else f"Copy its Bot User OAuth Token: open {page}/oauth, copy the token (xoxb-…),"
        f" then give it without echo with `read -rs {BOT_TOKEN_ENV} && export {BOT_TOKEN_ENV}`"
    )
    return [
        f"Install it in your workspace: open {page}/install-on-team and choose Allow.",
        secrets,
        f"Ship an agent through it: `{SLACK.command} install <deployment-uid> --own-app {app_id} {SLACK.install_with}`",
        f"{slack_request_url_said(app_id)} Datalayer answers Slack once the agent is"
        " shipped, the step before.",
        f"Invite it to the channel, in Slack: `/invite @{name}`",
    ]


slack_app = typer.Typer(
    name="app",
    help="A Slack app of your own, for one agent: create it from a manifest, delete it.",
    no_args_is_help=True,
    pretty_exceptions_show_locals=False,
)
slack.add_typer(slack_app)

_NAME = typer.Option(..., "--name", "-n", help="The app's name in Slack.")
_MANIFEST = typer.Option(
    "",
    "--manifest",
    help="A JSON manifest of yours, in place of Datalayer's; {{APP_ID}} is the app's id.",
)


@slack_app.command(
    name="create", short_help="Create a Slack app of your own from a manifest."
)
def app_create_command(
    name: str = _NAME,
    manifest: str = _MANIFEST,
    manual: bool = typer.Option(
        False,
        "--manual",
        help="Create nothing: print the manifest and the steps in a browser.",
    ),
) -> None:
    """Create a Slack app of your own, for an agent, from a manifest.

    Slack creates the app with a configuration token of yours, read from
    SLACK_CONFIG_TOKEN (made at api.slack.com/apps, Your App Configuration
    Tokens; it lives 12 hours): never a flag, never printed. Three requests:
    the manifest is checked, the app is created, then it is given its events
    under its own Request URL at Datalayer. Its secrets are kept in a file only
    you read (~/.datalayer/slack/<app id>.json), where `install --own-app`
    reads its signing secret. What Slack leaves to a person is then printed as
    numbered steps.

    Before you run it, give this shell a configuration token:

    \b
    1. Open https://api.slack.com/apps and, under Your App Configuration
       Tokens, choose Generate Token and your workspace.
    2. Copy the access token (xoxe.xoxp-…) and give it without echo:
       read -rs SLACK_CONFIG_TOKEN && export SLACK_CONFIG_TOKEN
    3. Run: agent channels slack app create --name "My App"

    With no token, these steps and the ones after the creation are printed
    and nothing is created. With `--manual`, the manifest and the steps to
    create the app in a browser are printed.
    """
    try:
        whole = _manifest(name, manifest)
        name = name.strip()
        staged = manifest_of(whole)
        said = f'--name "{name}"' + (f" --manifest {manifest}" if manifest else "")
        if manual:
            link = f"{SLACK_APPS}?{urlencode({'new_app': 1, 'manifest_json': json.dumps(staged, separators=(',', ':'))})}"
            first = [f"Open {link} , choose your workspace and Create."]
            if staged != whole:
                first.append(
                    "Copy its App ID (A…) from Basic Information, then paste what"
                    f" `agent channels slack app manifest {said} --app <app-id>` prints at"
                    f" {SLACK_APPS}/<app-id>/app-manifest and save."
                )
            from rich.text import Text

            _show(
                [
                    Text(
                        f"By hand, in a browser, for the Slack app {name}", style="bold"
                    ),
                    "",
                    steps_shown(
                        [*first, *_left_to_you("<app-id>", name, signing=True)]
                    ),
                    "",
                    Text("The manifest, as the link of step 1 carries it", style="dim"),
                ]
            )
            print(json.dumps(staged, indent=2))
            return
        if not (os.environ.get(CONFIG_TOKEN_ENV) or "").strip():
            from rich.text import Text

            by_hand = Text("Or create it by hand in a browser: ", style="dim")
            by_hand.append(
                f"agent channels slack app create {said} --manual", style="green"
            )
            _show(
                [
                    Text.assemble(
                        ("○ Nothing was created", "yellow"),
                        ("  The Slack app ", ""),
                        (name, "bold"),
                        (", step by step", ""),
                    ),
                    "",
                    steps_shown(
                        [
                            f"Create a configuration token: open {SLACK_APPS} and, under"
                            " Your App Configuration Tokens, choose Generate Token and your"
                            " workspace; copy the access token (xoxe.xoxp-…, good for 12 hours)",
                            f"Give it to this shell without echo: `read -rs {CONFIG_TOKEN_ENV} && export {CONFIG_TOKEN_ENV}`",
                            f"Run this again: `agent channels slack app create {said}`",
                            *_left_to_you("<app-id>", name),
                        ]
                    ),
                    "",
                    by_hand,
                    _easy_way(SLACK),
                ]
            )
            raise ChannelsRefused(f"{CONFIG_TOKEN_ENV} is not set: no app was created.")
        app_id, path = _slack_app_created(_configuring(), name, whole, said)
        from rich.text import Text

        _show(
            [
                Text.assemble(
                    ("● Slack app created", "green"),
                    ("  ", ""),
                    (name, "bold"),
                    ("  ", ""),
                    (app_id, "cyan"),
                ),
                Text.assemble(
                    ("  secrets  ", "dim"),
                    (str(path), ""),
                    ("  (only you read it; none is printed)", "dim"),
                ),
                "",
                Text.assemble(
                    ("Left to you", "bold"),
                    ("  (Slack lets no program do it)", "dim"),
                ),
                "",
                steps_shown(_left_to_you(app_id, name)),
                "",
                _easy_way(SLACK, f" --own-app {app_id}"),
            ]
        )
    except ChannelsRefused as refused:
        _refused(refused)


@slack_app.command(
    name="manifest",
    short_help="Print the manifest a Slack app of your own is made from.",
)
def app_manifest_command(
    name: str = _NAME,
    manifest: str = _MANIFEST,
    own_app: str = typer.Option(
        "",
        "--app",
        help="The app's id (A…): its events and Request URL are in the manifest.",
    ),
) -> None:
    """Print the manifest of a Slack app of your own, as JSON; nothing is asked of Slack.

    With `--app A…`, the whole manifest of that app, its Request URL included:
    paste it on the app's App Manifest page. Without, what the app is created
    from, before it has an id.
    """
    try:
        if own_app and not SLACK_APP_ID.match(own_app.strip()):
            raise ChannelsRefused(f"--app is a Slack app's id (A…), not {own_app!r}.")
        typer.echo(
            json.dumps(
                manifest_of(_manifest(name, manifest), own_app.strip()), indent=2
            )
        )
    except ChannelsRefused as refused:
        _refused(refused)


@slack_app.command(name="delete", short_help="Delete a Slack app of your own at Slack.")
def app_delete_command(
    own_app: str = typer.Argument(..., help="The app's id (A…)."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Delete without asking."),
) -> None:
    """Delete a Slack app of your own at Slack, and the secrets kept of it here.

    With the configuration token of SLACK_CONFIG_TOKEN. The app leaves every
    workspace it is installed in; its installation at Datalayer is ended with
    `agent channels slack uninstall`.
    """
    try:
        app_id = own_app.strip()
        if not SLACK_APP_ID.match(app_id):
            raise ChannelsRefused(f"A Slack app's id is A…, not {own_app!r}.")
        slack_api = _configuring()
        label = str(_kept_app(app_id).get("name") or app_id)
        if not yes and not typer.confirm(f"Delete the Slack app {label} at Slack?"):
            raise typer.Exit(1)
        _configure(slack_api, "apps.manifest.delete", app_id=app_id)
        (_apps_home() / f"{app_id}.json").unlink(missing_ok=True)
        _say([f"Deleted: the Slack app {app_id}, and the secrets kept of it here."])
    except ChannelsRefused as refused:
        _refused(refused)


@slack.command(
    name="install",
    short_help="Ship an agent to Slack, through a Slack app of your own.",
)
def install_command(
    agent: str = typer.Argument(
        ..., help="The agent's deployment uid (Studio → the agent → Deploy)."
    ),
    own_app: str = typer.Option(
        "",
        "--own-app",
        help="Your Slack app's id (A…), as `app create` printed it. Required.",
    ),
    channel: str = typer.Option(
        "", "--channel", "-c", help="Answer in this channel alone (its id, C…)."
    ),
    anywhere: bool = typer.Option(
        False,
        "--anywhere",
        help="Answer in any channel the app is invited to (so without --channel).",
    ),
) -> None:
    """Ship an agent to Slack, through a Slack app of your own.

    Datalayer has no Slack app to install: the agent answers through the app
    you bring for it, made by `agent channels slack app create --name "…"`.
    `--own-app A…` names it; without it nothing is asked and the two commands
    to run are said. The agent answers in the one channel `--channel C…`
    names, else in any channel the app is invited to.

    The app's signing secret and bot token are read from SLACK_SIGNING_SECRET
    and SLACK_BOT_TOKEN, else asked without echo (the signing secret of an app
    `app create` made is read from what it kept), and sent to Datalayer's
    Slack service, which keeps them encrypted. The Request URL of the app is
    printed.
    """
    try:
        own_app = _app_id(SLACK, _own_app(SLACK, own_app, agent))
        channel = _place(SLACK, channel, "--channel")
        _where(SLACK, channel, anywhere)
        datalayer = _datalayer()
        _, label = _agent(datalayer, SLACK, agent)
        signing = _own_signing(own_app)
        bot = _secret(BOT_TOKEN_ENV, "bot token", BOT_TOKEN)
        connected = _slack_shipped(
            datalayer,
            label=label,
            agent=agent,
            own_app=own_app,
            channel=channel,
            signing=signing,
            bot=bot,
        )
    except ChannelsRefused as refused:
        _refused(refused)
        return
    name = str(_kept_app(own_app).get("name") or "<your app's name>")
    _connected(
        label,
        own_app,
        f"in {connected.get('name') or 'your workspace'}",
        [
            ("answers in", channel or SLACK.anywhere_said, ""),
            ("request URL", str(connected.get("request_url") or ""), "underline blue"),
            ("bot events", ", ".join(connected.get("bot_events") or []), ""),
        ],
        [
            slack_request_url_said(own_app, str(connected.get("request_url") or "")),
            f"Invite it to {'the channel' if channel else 'a channel'}, in Slack: `/invite @{name}`",
            f"Link your Datalayer account, in Slack: mention `@{name}` in that channel"
            f" ({SLACK_FIRST_MENTION}).",
            f"Ask it, in that channel: `@{name} what can you do?`",
        ],
    )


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
        bot = you.bot_of(str(host.get("custom_app_id") or ""))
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


def _discord_add_url(app_id: str) -> str:
    """Where a person adds the bot of their application to their server."""
    return (
        f"https://discord.com/oauth2/authorize?client_id={app_id}&integration_type=0"
        f"&permissions={DISCORD_PERMISSIONS}&scope=bot%20applications.commands"
    )


discord_app = typer.Typer(
    name="app",
    help="A Discord application of your own, for one agent: the steps that create it.",
    no_args_is_help=True,
    pretty_exceptions_show_locals=False,
)
discord.add_typer(discord_app)


@discord_app.command(
    name="create",
    short_help="Say each step that creates a Discord application of your own.",
)
def discord_app_create_command(
    name: str = typer.Option(
        ..., "--name", "-n", help="The application's name in Discord."
    ),
) -> None:
    """Say each step that creates a Discord application of your own, for an agent.

    Discord lets no program create an application: a person does it on the
    developer portal. Nothing is asked of Discord or of Datalayer; the steps
    are printed, numbered, each with its address or its command.
    """
    try:
        name = _app_name(name, "Discord")
    except ChannelsRefused as refused:
        _refused(refused)
        return
    _by_hand(
        DISCORD,
        name,
        "Discord lets no program create an application",
        [
            discord_create_said(name),
            "Copy its Application ID and its Public Key: both are on its General Information page (neither is a secret).",
            discord_private_said("<app-id>"),
            f"Make its bot token: open {DISCORD_APPS}/<app-id>/bot , choose Reset Token, then give"
            f" the token without echo with `read -rs {DISCORD_BOT_TOKEN_ENV} && export {DISCORD_BOT_TOKEN_ENV}`",
            f"Add its bot to your server: open {_discord_add_url('<app-id>')} , choose the server and Authorize.",
            f"Copy the channel's id: {DISCORD_CHANNEL_ID_SAID}.",
            f"Ship an agent through it: `{DISCORD.command} install <deployment-uid> --own-app <app-id> {DISCORD.install_with}`",
            "Set its Interactions Endpoint URL: paste the address the step before printed on the"
            " General Information page and save (Discord verifies it at once).",
        ],
    )


def _discord_shipped(
    datalayer: Datalayer,
    *,
    label: str,
    agent: str,
    own_app: str,
    public_key: str,
    channel: str,
    token: str,
    server: str = "",
) -> Dict[str, Any]:
    """Ship an agent through a Discord application you bring: its pending
    installation at ai-agents, then the application handed to Datalayer's
    Discord service. What `install` and `setup` both run.
    """
    made = _register_own(datalayer, DISCORD, own_app, label, agent, channel)
    return _service(
        DISCORD,
        _discord_url(),
        "/discord/apps/install",
        {
            "bind_code": made["bind_code"],
            "application_id": own_app,
            "public_key": public_key,
            "bot_token": token,
            **({"guild_id": server} if server else {}),
        },
    )


@discord.command(
    name="install",
    short_help="Ship an agent to Discord, through a Discord application of your own.",
)
def discord_install_command(
    agent: str = typer.Argument(
        ..., help="The agent's deployment uid (Studio → the agent → Deploy)."
    ),
    own_app: str = typer.Option(
        "",
        "--own-app",
        help="Your Discord application's id (General Information). Required.",
    ),
    public_key: str = typer.Option(
        "",
        "--public-key",
        help="Its Public Key (General Information; not a secret).",
    ),
    channel: str = typer.Option(
        "", "--channel", "-c", help="Answer in this channel alone (its id)."
    ),
    anywhere: bool = typer.Option(
        False,
        "--anywhere",
        help="Answer in any channel of the server (so without --channel).",
    ),
    server: str = typer.Option(
        "",
        "--server",
        "-s",
        help="The server's id, when your application's bot is in several.",
    ),
) -> None:
    """Ship an agent to Discord, through a Discord application of your own.

    Datalayer has no Discord application to add: the agent answers through
    the one you bring for it (`agent channels discord app create --name "…"`
    says each step). `--own-app ID --public-key KEY` name it; without
    `--own-app` nothing is asked and the two commands to run are said. The
    agent answers in the one channel `--channel ID` names, else in any channel
    of the server. An agent installed before, through an application Datalayer
    shared, is installed again through yours.

    Add the application's bot to your server with the link printed. Its bot
    token is read from DISCORD_BOT_TOKEN, else asked without echo, and sent to
    Datalayer's Discord service, which keeps it encrypted. The Interactions
    Endpoint URL of the application is printed.
    """
    try:
        own_app = _app_id(DISCORD, _own_app(DISCORD, own_app, agent))
        public_key = _public_key(public_key)
        if server and not SNOWFLAKE.match(server.strip()):
            raise ChannelsRefused(
                f"--server is the server's id (digits), not {server!r}."
            )
        channel = _place(DISCORD, channel, "--channel")
        _where(DISCORD, channel, anywhere)
        datalayer = _datalayer()
        _, label = _agent(datalayer, DISCORD, agent)
        token = _secret(
            DISCORD_BOT_TOKEN_ENV, "bot token", DISCORD_BOT_TOKEN, "Discord"
        )
        typer.echo(
            f"Your bot must be in your server first: {_discord_add_url(own_app)}",
            err=True,
        )
        connected = _discord_shipped(
            datalayer,
            label=label,
            agent=agent,
            own_app=own_app,
            public_key=public_key,
            channel=channel,
            token=token,
            server=server.strip(),
        )
    except ChannelsRefused as refused:
        _refused(refused)
        return
    _connected(
        label,
        own_app,
        f"in {connected.get('name') or 'your server'}",
        [
            ("answers in", channel or DISCORD.anywhere_said, ""),
            (
                "interactions URL",
                str(connected.get("interactions_url") or ""),
                "underline blue",
            ),
        ],
        [
            f"Set its Interactions Endpoint URL: open {DISCORD_APPS}/{own_app}/information ,"
            " paste the interactions URL above and save (Discord verifies it at once).",
            "Link your Datalayer account, in Discord: `/datalayer link`",
            "Ask it, in Discord: `/ask question:What can you do?`",
        ],
    )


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
    bot = "your bot"
    where = (
        f"channel {channel} of server {team_of(host, DISCORD) or host.get('name')}"
        if channel
        else f"a direct message with {bot}"
    )
    _say(
        [
            f"{uid} answers there. Discord lets no program post as you: nothing was posted.",
            f"In {where}, send:",
            f"  @<your bot> {text}" if channel else f"  {text}",
            f"or: /ask question:{text}",
            "The answer comes in a thread on your message (a refusal is said to you alone);"
            " `agent sessions ls --cloud` then lists its session.",
        ]
    )


# --- WhatsApp ------------------------------------------------------------------------------


def _whatsapp_url() -> str:
    return _url(WHATSAPP_URL_ENV, WHATSAPP_URL)


whatsapp_app = typer.Typer(
    name="app",
    help="A Meta app of your own, for one agent: the steps that create it.",
    no_args_is_help=True,
    pretty_exceptions_show_locals=False,
)
whatsapp.add_typer(whatsapp_app)


@whatsapp_app.command(
    name="create",
    short_help="Say each step that creates a Meta app of your own, with its number.",
)
def whatsapp_app_create_command(
    name: str = typer.Option(..., "--name", "-n", help="The app's name at Meta."),
) -> None:
    """Say each step that creates a Meta app of your own, for an agent.

    Meta lets no program create an app: a person does it in Meta's app
    dashboard, under their business portfolio. Nothing is asked of Meta or of
    Datalayer; the steps are printed, numbered, each with its address or its
    command.
    """
    try:
        name = _app_name(name, "Meta")
    except ChannelsRefused as refused:
        _refused(refused)
        return
    _by_hand(
        WHATSAPP,
        name,
        "Meta lets no program create an app",
        [
            f"Create the app: open {META_APPS}/creation/ , under your business portfolio,"
            f" name it {name}, and add the WhatsApp product to it.",
            WHATSAPP_NUMBER_SAID,
            f"Make a system user's token: open {META_BUSINESS} and, under System users, add a"
            " system user with full control of the app and of the WhatsApp account, then choose"
            " Generate new token with whatsapp_business_messaging, whatsapp_business_management"
            " and business_management and no expiry, and give it without echo with"
            f" `read -rs {WHATSAPP_TOKEN_ENV} && export {WHATSAPP_TOKEN_ENV}`",
            "Give the app's secret: copy the App ID and the App secret from the app's basic settings,"
            f" then give the secret without echo with `read -rs {META_APP_SECRET_ENV} && export {META_APP_SECRET_ENV}`",
            f"Choose a webhook verify token, if you want your own: {VERIFY_TOKEN_SHAPE}, given"
            f" without echo with `read -rs {WHATSAPP_VERIFY_TOKEN_ENV} && export {WHATSAPP_VERIFY_TOKEN_ENV}`"
            " (with none, the next step makes one and keeps it in a file only you read)",
            f"Ship an agent through it: `{WHATSAPP.command} install <deployment-uid> --own-app <app-id> {WHATSAPP.install_with}`",
            "Save its webhook: the step before prints the callback URL and the webhook fields; in the"
            " app's dashboard, under WhatsApp, Configuration, enter the callback URL and the verify"
            " token, then subscribe the fields.",
        ],
    )


def _verify_token(app_id: str) -> Tuple[str, Optional[Path]]:
    """The webhook verify token of a Meta app you bring, and where it is kept:
    the environment's (kept nowhere), else the one kept for that app, else one
    made here and kept in a file only its owner reads. Never printed.
    """
    given = (os.environ.get(WHATSAPP_VERIFY_TOKEN_ENV) or "").strip()
    if given:
        if not WHATSAPP_VERIFY_TOKEN.match(given):
            raise ChannelsRefused(
                f"{WHATSAPP_VERIFY_TOKEN_ENV} is {VERIFY_TOKEN_SHAPE}."
            )
        return given, None
    path = _apps_home(WHATSAPP) / f"{app_id}.json"
    try:
        kept = str(json.loads(path.read_text()).get("verify_token") or "")
    except (OSError, ValueError, AttributeError):
        kept = ""
    if WHATSAPP_VERIFY_TOKEN.match(kept):
        return kept, path
    made = secrets.token_hex(24)
    return made, _keep_file(
        WHATSAPP,
        app_id,
        {
            "app_id": app_id,
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "verify_token": made,
        },
    )


def _whatsapp_shipped(
    datalayer: Datalayer,
    *,
    label: str,
    agent: str,
    own_app: str,
    group: str,
    secret: str,
    token: str,
    pin: str,
    verify: str,
    support: str,
    privacy: str,
    phone_number_id: str = "",
    waba_id: str = "",
) -> Dict[str, Any]:
    """Ship an agent through a Meta app you bring: its pending installation at
    ai-agents, then the app handed to Datalayer's WhatsApp service. What
    `install` and `setup` both run.
    """
    made = _register_own(datalayer, WHATSAPP, own_app, label, agent, group)
    return _service(
        WHATSAPP,
        _whatsapp_url(),
        "/whatsapp/install",
        {
            "bind_code": made["bind_code"],
            "verify_token": verify,
            "app_id": own_app,
            "app_secret": secret,
            "token": token,
            **({"phone_number_id": phone_number_id} if phone_number_id else {}),
            **({"waba_id": waba_id} if waba_id else {}),
            **({"pin": pin} if pin else {}),
            "support": support,
            "privacy": privacy,
        },
    )


@whatsapp.command(
    name="install",
    short_help="Ship an agent to a WhatsApp number, through a Meta app of your own.",
)
def whatsapp_install_command(
    agent: str = typer.Argument(
        ..., help="The agent's deployment uid (Studio → the agent → Deploy)."
    ),
    own_app: str = typer.Option(
        "",
        "--own-app",
        help="Your Meta app's id (App settings → Basic). Required.",
    ),
    support: str = typer.Option(
        "",
        "--support",
        help="How a person reaches a human of yours (an address, a number). Required.",
    ),
    privacy: str = typer.Option(
        "", "--privacy", help="Your privacy policy's address (https://…). Required."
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
) -> None:
    """Ship an agent to a WhatsApp number.

    Datalayer has no Meta app: the number answers through the one you bring
    for the agent (`agent channels whatsapp app create --name "…"` says each
    step). `--own-app ID` names it; without it nothing is asked and the two
    commands to run are said. The app's secret and a system user token with
    both WhatsApp permissions are read from META_APP_SECRET and WHATSAPP_TOKEN
    (else asked without echo; the number's PIN from WHATSAPP_PIN when it has
    one) and sent to Datalayer's WhatsApp service, which keeps them
    encrypted. The webhook's verify token is yours, read from
    WHATSAPP_VERIFY_TOKEN; with none, one is made and kept in a file only you
    read (~/.datalayer/whatsapp/<app id>.json), never printed. The agent
    answers in the number's 1:1 chats, and in any group of the number, or only
    in the group `--group` names. A number connected before, through an app
    Datalayer shared, is installed again through yours.

    Once connected, the callback URL and the webhook fields are printed: you
    save them, with the verify token, in the app's dashboard at Meta.
    """
    try:
        app_id = _own_app(WHATSAPP, own_app, agent)
        group = _place(WHATSAPP, group, "--group")
        for option, value in (
            ("--own-app", app_id),
            ("--phone-number-id", phone_number_id),
            ("--waba-id", waba_id),
        ):
            if value and not META_ID.match(value.strip()):
                raise ChannelsRefused(f"{option} is a Meta id (digits), not {value!r}.")
        if not support.strip():
            raise ChannelsRefused(
                "Say --support: how a person reaches a human of yours (an address, a number)."
            )
        privacy = _privacy(privacy)
        datalayer = _datalayer()
        _, label = _agent(datalayer, WHATSAPP, agent)
        secret = _secret(META_APP_SECRET_ENV, "app secret", META_APP_SECRET, "Meta")
        token = _secret(WHATSAPP_TOKEN_ENV, "system user token", WHATSAPP_TOKEN, "Meta")
        pin = _pin()
        verify, kept = _verify_token(app_id)
        connected = _whatsapp_shipped(
            datalayer,
            label=label,
            agent=agent,
            own_app=app_id,
            group=group,
            secret=secret,
            token=token,
            pin=pin,
            verify=verify,
            support=support.strip(),
            privacy=privacy,
            phone_number_id=phone_number_id.strip(),
            waba_id=waba_id.strip(),
        )
    except ChannelsRefused as refused:
        _refused(refused)
        return
    number = str(connected.get("name") or "your number")
    token_said = _verify_said(kept)
    _connected(
        label,
        app_id,
        f"on {number}",
        [
            (
                "answers in",
                f"its 1:1 chats and {f'the group {group}' if group else WHATSAPP.anywhere_said}",
                "",
            ),
            (
                "callback URL",
                str(connected.get("callback_url") or ""),
                "underline blue",
            ),
            ("webhook fields", ", ".join(connected.get("fields") or []), ""),
            ("verify token", token_said, ""),
        ],
        [
            "Save its webhook: in the app's dashboard at Meta, under WhatsApp, Configuration"
            " (Use cases, Customize, Configuration for an app made from a use case), enter the"
            " callback URL above and the verify token; Meta calls the address at once and saves.",
            "Subscribe its webhook fields: on the same page, subscribe each webhook field above.",
            f"Link your Datalayer account, from your phone: write `link` to {number}.",
            f"Ask it: write to {number}, or name it in {'the group' if group else 'a group'}.",
        ],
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


# --- setup: one agent on one channel, step by step ------------------------------------------

#: A deployment uid, as it names the file a setup is kept in.
SETUP_AGENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
#: What a setup keeps between two runs: what is known and is no secret.
SETUP_KEPT = (
    "channel",
    "agent",
    "agent_name",
    "name",
    "app_id",
    "brought",
    "public_key",
    "place",
    "support",
    "privacy",
    "phone_number_id",
    "waba_id",
    "home",
    "url",
    "fields",
    "verify_at",
    "done",
)
#: The secrets each platform's setup reads from the environment, else asks.
SETUP_SECRETS: Dict[str, Tuple[Tuple[str, str, "re.Pattern[str]", str], ...]] = {
    "slack": (
        (CONFIG_TOKEN_ENV, "configuration token", CONFIG_TOKEN, "Slack"),
        (SIGNING_SECRET_ENV, "signing secret", SIGNING_SECRET, "Slack"),
        (BOT_TOKEN_ENV, "bot token", BOT_TOKEN, "Slack"),
    ),
    "discord": ((DISCORD_BOT_TOKEN_ENV, "bot token", DISCORD_BOT_TOKEN, "Discord"),),
    "whatsapp": (
        (WHATSAPP_TOKEN_ENV, "system user token", WHATSAPP_TOKEN, "Meta"),
        (META_APP_SECRET_ENV, "app secret", META_APP_SECRET, "Meta"),
        (WHATSAPP_PIN_ENV, "number's six-digit PIN", WHATSAPP_PIN, "WhatsApp"),
        (
            WHATSAPP_VERIFY_TOKEN_ENV,
            f"webhook verify token ({VERIFY_TOKEN_SHAPE})",
            WHATSAPP_VERIFY_TOKEN,
            "Meta",
        ),
    ),
}


def _typed(prompt: str) -> str:
    """One value asked with echo: an id, an address, never a secret."""
    return str(typer.prompt(f"    {prompt}")).strip()


def _entered() -> None:
    """Wait for the person to do, in the provider's console, what the step says."""
    typer.prompt("    Press Enter once it is done", default="", show_default=False)


def _asked(prompt: str, check: Callable[[str], str]) -> str:
    """An answer of the right shape: a wrong one is said in a sentence and asked again."""
    while True:
        try:
            return check(_typed(prompt))
        except ChannelsRefused as refused:
            typer.echo(f"    {refused}")


def _said(value: str, what: str) -> str:
    """A typed answer that says something: an empty one is asked again."""
    if not value.strip():
        raise ChannelsRefused(f"{what} is needed: nothing was typed.")
    return value.strip()


def _given_by(env: str) -> str:
    """How a secret came, said without it."""
    return (
        f"read from {env}"
        if (os.environ.get(env) or "").strip()
        else "typed: it is held for this run alone and kept nowhere"
    )


@dataclass
class _Step:
    """One step of a setup: what it says, and what it does."""

    #: Its name in the file the setup is kept in.
    key: str
    #: What it says, as `steps_shown` draws it: its title, then what to do.
    said: Callable[[], str]
    #: What it does or asks, and the sentence of what it did; with none, it
    #: waits for the person to do what it says.
    run: Optional[Callable[[], str]] = None
    #: Whether what it learns is kept: a secret is not, so its step is done
    #: again by the run that installs.
    kept: bool = True
    #: The check: made by every run.
    every_run: bool = False


class _Setup:
    """One run of `setup`: what is known of an agent's way to a channel. What
    is no secret is kept in a file only its owner reads, so the next run
    continues; a secret is held here, for this run alone.
    """

    def __init__(self, kind: Kind, agent: str) -> None:
        self.kind, self.agent = kind, agent
        self.path = (
            Path.home() / ".datalayer" / "channels" / f"{kind.name}-{agent}.json"
        )
        self.state: Dict[str, Any] = {"channel": kind.name, "agent": agent, "done": []}
        self.held: Dict[str, str] = {}
        self.names: Dict[str, Dict[str, Any]] = {}
        self.again = kind.setup_said(agent)
        self._platform: Optional[Datalayer] = None

    def load(self) -> None:
        """What an earlier run kept, when one did."""
        try:
            kept = json.loads(self.path.read_text())
        except OSError:
            return
        except ValueError:
            kept = None
        if not isinstance(kept, dict) or not isinstance(kept.get("done"), list):
            raise ChannelsRefused(
                f"{self.path} is not what a setup keeps: `{self.kind.command} setup"
                f" {self.agent} --restart` starts over."
            )
        self.state.update({key: kept[key] for key in SETUP_KEPT if key in kept})

    def take(self, given: Mapping[str, str], done: Mapping[str, str]) -> None:
        """What the command line says: refused when it contradicts what the
        setup was begun with; what it answers is a step done.
        """
        for key, value in given.items():
            if not value:
                continue
            begun = self.state.get(key)
            settled = (
                key == "app_id"
                or "install" in self.state["done"]
                or (key == "name" and "app" in self.state["done"])
            )
            if begun and begun != value and settled:
                raise ChannelsRefused(
                    f"This setup was begun with {begun}, not {value}: run"
                    f" {self.again} without it, or with `--restart` to start over."
                )
            self.state[key] = value
            step = done.get(key)
            if step and step not in self.state["done"]:
                self.state["done"].append(step)
                if key == "app_id":
                    self.state["brought"] = True

    def known(self, key: str, unknown: str = "") -> str:
        return str(self.state.get(key) or unknown)

    def keep(self, **known: Any) -> None:
        self.state.update(known)
        _keep(self.path, self.state)

    def finish(self, key: str) -> None:
        if key not in self.state["done"]:
            self.state["done"].append(key)
        self.keep()

    def is_done(self, step: _Step) -> bool:
        if step.every_run:
            return False
        if not step.kept:
            return "install" in self.state["done"]
        return step.key in self.state["done"]

    def datalayer(self) -> Datalayer:
        if self._platform is None:
            self._platform = _datalayer()
        return self._platform

    def secret(self, index: int, prompt: str) -> str:
        """One of the platform's secrets: the environment's, else asked without echo."""
        env, label, pattern, platform = SETUP_SECRETS[self.kind.name][index]
        return _secret(
            env, label, pattern, platform, again=True, prompt=f"    {prompt}"
        )


def _verify_said(kept: Optional[Path]) -> str:
    """Where a webhook's verify token is, said without it."""
    return (
        f"kept in {kept} (only you read it; it is not printed)"
        if kept
        else f"the one you gave in {WHATSAPP_VERIFY_TOKEN_ENV}"
    )


def _said_at_the_end(setup: _Setup, tries: Sequence[str]) -> str:
    """The check a setup ends on: the installation, read once as `ls` reads it,
    is active and answers as the agent; then what to try.
    """
    from rich.text import Text

    kind, app_id = setup.kind, setup.known("app_id")
    mine = [
        one
        for one in setup.datalayer().hosts(kind.name)
        if str(one.get("custom_app_id") or "") == app_id
        and setup.agent in (one.get("deployments") or [])
        and one.get("state") != "revoked"
    ]
    active = [one for one in mine if one.get("state") == "active"]
    if not active:
        raise ChannelsRefused(
            f"The installation of your app {app_id} is"
            f" {mine[0].get('state') if mine else 'not listed'}, not active"
            f" (`{kind.command} ls` lists it)"
        )
    host = active[0]
    if host.get("paused"):
        raise ChannelsRefused(
            f"The installation is paused: `{kind.command} resume {host.get('uid')}`"
            " resumes it"
        )
    if setup.agent in set(host.get("missing") or []):
        raise ChannelsRefused(
            f"The deployment {setup.agent} is no longer one the installation can run"
            f" (`{kind.command} ls` says why)"
        )
    place = setup.known("place")
    if kind is not WHATSAPP and place and agent_at(host, place) != setup.agent:
        raise ChannelsRefused(
            f"The agent no longer answers in {place}: the channel was given to"
            f" another agent or turned off (`{kind.command} ls` shows it)"
        )
    _show(
        [
            "",
            installation_shown(host, setup.names, kind),
            "",
            Text("Try it", style="bold"),
            "",
            steps_shown(tries),
        ]
    )
    return ""


def _set_up(
    kind: Kind,
    agent: str,
    given: Mapping[str, str],
    done: Mapping[str, str],
    restart: bool,
    steps_of: Callable[[_Setup], List[_Step]],
) -> None:
    """Run a setup: each step not done yet, in order, one at a time."""
    from rich.text import Text

    try:
        agent = agent.strip()
        if not SETUP_AGENT.match(agent):
            raise ChannelsRefused(
                f"{agent!r} is not a deployment uid (Studio → the agent → Deploy)."
            )
        setup = _Setup(kind, agent)
        interactive = _interactive()
        try:
            setup.load()
        except ChannelsRefused:
            if not (restart and interactive):
                raise
        if restart and interactive:
            created = setup.known("app_id")
            if kind is SLACK and created and not setup.state.get("brought"):
                raise ChannelsRefused(
                    f"This setup created the Slack app {created} already: run"
                    f" {setup.again} to continue with it, or delete it first with"
                    f" `agent channels slack app delete {created}`."
                )
            setup.path.unlink(missing_ok=True)
            setup = _Setup(kind, agent)
        continuing = bool(setup.state["done"])
        setup.take(given, done)
        steps = steps_of(setup)
        if not interactive:
            typer.echo(
                f"✗ `{kind.command} setup` asks its questions in a terminal:"
                " run it in one. Its steps:",
                err=True,
            )
            _show(["", steps_shown([step.said() for step in steps])])
            raise typer.Exit(2)
        for env, label, pattern, platform in SETUP_SECRETS[kind.name]:
            value = (os.environ.get(env) or "").strip()
            if value and not pattern.match(value):
                raise ChannelsRefused(f"{env} is not a {platform} {label}.")
        if not setup.known("agent_name"):
            setup.names, label = _agent(setup.datalayer(), kind, agent)
            setup.state["agent_name"] = label
        if not setup.known("name"):
            setup.state["name"] = str(
                (kind is SLACK and _kept_app(setup.known("app_id")).get("name"))
                or setup.known("agent_name")
            )
        setup.keep()
    except ChannelsRefused as refused:
        _refused(refused)
        return

    def first() -> int:
        return next(
            index for index, step in enumerate(steps, 1) if not setup.is_done(step)
        )

    drawn: List[Any] = [
        Text.assemble(
            ("Setting up", "bold"),
            (f"  {setup.known('agent_name')} {kind.where}, through a", ""),
            (f" {kind.own_app} of your own", ""),
            (
                f"  ({len(steps)} steps; Ctrl-C stops, the same command continues)",
                "dim",
            ),
        )
    ]
    named = setup.names.get(agent)
    if named is not None and not _running(named):
        drawn.append(
            Text(
                f"○ {setup.known('agent_name')} is not running: it answers nobody"
                " until it runs always-on.",
                style="yellow",
            )
        )
    if continuing:
        drawn.append(Text(f"Continuing at step {first()}", style="bold"))
    _show(drawn)
    number = 0
    try:
        for number, step in enumerate(steps, 1):
            if setup.is_done(step):
                continue
            _show(["", steps_shown([step.said()], start=number)])
            did = ""
            if step.run:
                did = step.run()
            else:
                _entered()
            if step.kept and not step.every_run:
                setup.finish(step.key)
            if did:
                _show([Text(f"    ✓ {did}", style="green")])
    except ChannelsRefused as refused:
        typer.echo(
            f"✗ {str(refused).rstrip('.')}: run {setup.again} again, it continues"
            f" at step {first()}.",
            err=True,
        )
        raise typer.Exit(1) from None
    except (typer.Abort, KeyboardInterrupt):
        typer.echo(
            f"\nStopped at step {number}: {setup.again} continues at step {first()}.",
            err=True,
        )
        raise typer.Exit(130) from None


def _place_step(setup: _Setup, how: str) -> _Step:
    """The step that asks where the agent answers: a channel's id."""
    kind = setup.kind

    def ask() -> str:
        setup.keep(
            place=_asked(
                "Channel ID",
                lambda value: _place(kind, _said(value, "The channel's id"), ""),
            )
        )
        return ""

    return _Step(
        "place",
        lambda: (
            f"Name the {kind.place} it answers in: {setup.known('place')}"
            if setup.known("place")
            else f"Name the {kind.place} it answers in: its id, {how}"
        ),
        ask,
    )


def _slack_steps(setup: _Setup) -> List[_Step]:
    """Slack: the app is created here; Slack leaves four things to a person."""
    known, agent = setup.known, setup.agent

    def page() -> str:
        return f"{SLACK_APPS}/{known('app_id', '<app-id>')}"

    def name() -> str:
        return known("name", "<app name>")

    def create() -> str:
        whole = _manifest(name(), "")
        slack_api = _configuring(setup.secret(0, "Configuration token (not shown)"))
        try:
            app_id, path = _slack_app_created(
                slack_api, name(), whole, f'--name "{name()}"'
            )
        except EventsNotSet as half:
            # The app exists: it is kept, never created twice.
            setup.keep(app_id=half.app_id)
            setup.finish("app")
            raise
        setup.keep(app_id=app_id)
        return (
            f"Created {name()} ({app_id}), its secrets kept in {path}, which only you"
            f" read. The configuration token was {_given_by(CONFIG_TOKEN_ENV)}."
        )

    def tokens() -> str:
        setup.held["signing"] = _own_signing(
            known("app_id"), again=True, prompt="    Signing Secret (not shown)"
        )
        setup.held["bot"] = setup.secret(2, "Bot User OAuth Token (not shown)")
        return f"The bot token was {_given_by(BOT_TOKEN_ENV)}."

    def install() -> str:
        connected = _slack_shipped(
            setup.datalayer(),
            label=known("agent_name"),
            agent=agent,
            own_app=known("app_id"),
            channel=known("place"),
            signing=setup.held["signing"],
            bot=setup.held["bot"],
        )
        setup.keep(
            home=str(connected.get("name") or "your workspace"),
            url=str(connected.get("request_url") or ""),
        )
        return (
            f"Connected: {known('agent_name')} answers in {known('place')}"
            f" of {known('home')}."
        )

    def check() -> str:
        return _said_at_the_end(
            setup,
            [
                f"Mention it, in {known('place')}: `@{name()} what can you do?`"
                f" ({SLACK_FIRST_MENTION})",
                "Or post as the agent, by your hand:"
                f' `{SLACK.command} say "Hello from {name()}" --channel {known("place")}'
                f" --agent {agent}`",
            ],
        )

    return [
        _Step(
            "app",
            lambda: (
                f"Your Slack app {known('app_id')}: named with --own-app, nothing is created."
                if known("brought")
                else f"Create the Slack app {name()}: it is created here, from Datalayer's"
                f" manifest, with a configuration token of yours. Open {SLACK_APPS} and,"
                " under Your App Configuration Tokens, choose Generate Token and your"
                " workspace, then copy the access token (xoxe.xoxp-…, good for 12 hours)."
                f" It is read from {CONFIG_TOKEN_ENV} when set, else asked without echo."
            ),
            create,
        ),
        _Step(
            "workspace",
            lambda: (
                f"Install it in your workspace: open {page()}/install-on-team and choose Allow."
            ),
        ),
        _Step(
            "token",
            lambda: (
                f"Give its Bot User OAuth Token: open {page()}/oauth and copy the"
                f" token (xoxb-…). It is read from {BOT_TOKEN_ENV} when set, else asked"
                " without echo. The Signing Secret of an app that was not created here"
                f" ( {page()}/general , App Credentials) is read from {SIGNING_SECRET_ENV},"
                " else asked the same way."
            ),
            tokens,
            kept=False,
        ),
        _place_step(
            setup,
            "C…: in Slack, open the channel's details; the Channel ID is at the bottom of About",
        ),
        _Step(
            "install",
            lambda: (
                f"Ship the agent through the app: done here, as"
                f" `{SLACK.command} install {agent} --own-app {known('app_id', '<app-id>')}"
                f" --channel {known('place', '<channel-id>')}` does it."
            ),
            install,
        ),
        _Step(
            "request-url",
            lambda: slack_request_url_said(known("app_id", "<app-id>"), known("url")),
        ),
        _Step(
            "invite",
            lambda: f"Invite it to the channel, in Slack: `/invite @{name()}`",
        ),
        _Step(
            "check",
            lambda: (
                "Check, and try it: the installation is read; then mention"
                f" @{name()} in the channel ({SLACK_FIRST_MENTION})."
            ),
            check,
            every_run=True,
        ),
    ]


def _discord_steps(setup: _Setup) -> List[_Step]:
    """Discord: no program creates an application; a person does, step by step."""
    known, agent = setup.known, setup.agent

    def page() -> str:
        return f"{DISCORD_APPS}/{known('app_id', '<app-id>')}"

    def name() -> str:
        return known("name", "<app name>")

    def app_id() -> str:
        setup.keep(
            app_id=_asked("Application ID", lambda value: _app_id(DISCORD, value, ""))
        )
        return ""

    def public_key() -> str:
        setup.keep(
            public_key=_asked("Public Key", lambda value: _public_key(value, ""))
        )
        return ""

    def token() -> str:
        setup.held["token"] = setup.secret(0, "Bot token (not shown)")
        return f"The bot token was {_given_by(DISCORD_BOT_TOKEN_ENV)}."

    def install() -> str:
        connected = _discord_shipped(
            setup.datalayer(),
            label=known("agent_name"),
            agent=agent,
            own_app=known("app_id"),
            public_key=known("public_key"),
            channel=known("place"),
            token=setup.held["token"],
            server="",
        )
        setup.keep(
            home=str(connected.get("name") or "your server"),
            url=str(connected.get("interactions_url") or ""),
        )
        return (
            f"Connected: {known('agent_name')} answers in {known('place')}"
            f" of {known('home')}."
        )

    def check() -> str:
        return _said_at_the_end(
            setup,
            [
                "Link your Datalayer account, in Discord: `/datalayer link`",
                f"Mention it, in the channel {known('place')}: `@{name()} what can you do?`,"
                " or `/ask question:What can you do?`",
                "Or post as the agent, by your hand:"
                f' `{DISCORD.command} say "Hello from {name()}" --channel {known("place")}'
                f" --agent {agent}`",
            ],
        )

    return [
        _Step(
            "app",
            lambda: (
                f"Your Discord application {known('app_id')}: named with --own-app,"
                " its id is not asked."
                if known("brought")
                else f"{discord_create_said(name())}"
                " Then copy its Application ID, on its General Information page."
            ),
            app_id,
        ),
        _Step(
            "public-key",
            lambda: (
                f"Give its Public Key: it is on {page()}/information , under the"
                " Application ID (it is not a secret)."
            ),
            public_key,
        ),
        _Step(
            "private",
            lambda: discord_private_said(known("app_id", "<app-id>")),
        ),
        _Step(
            "token",
            lambda: (
                f"Give its bot token: on {page()}/bot , choose Reset Token and copy"
                f" it. It is read from {DISCORD_BOT_TOKEN_ENV} when set, else asked"
                " without echo."
            ),
            token,
            kept=False,
        ),
        _Step(
            "server",
            lambda: (
                "Add its bot to your server: open"
                f" {_discord_add_url(known('app_id', '<app-id>'))} , choose the server"
                " and Authorize."
            ),
        ),
        _place_step(
            setup,
            f"digits: {DISCORD_CHANNEL_ID_SAID}",
        ),
        _Step(
            "install",
            lambda: (
                f"Ship the agent through the application: done here, as"
                f" `{DISCORD.command} install {agent} --own-app {known('app_id', '<app-id>')}"
                f" --public-key {known('public_key', '<public-key>')}"
                f" --channel {known('place', '<channel-id>')}` does it."
            ),
            install,
        ),
        _Step(
            "endpoint",
            lambda: (
                f"Set its Interactions Endpoint URL: open {page()}/information ,"
                f" paste {known('url', 'the address the step before says')} in Interactions"
                " Endpoint URL and save (Discord verifies it at once)."
            ),
        ),
        _Step(
            "check",
            lambda: (
                "Check, and try it: the installation is read; then link your"
                f" Datalayer account in Discord with `/datalayer link` and mention @{name()}"
                " in the channel."
            ),
            check,
            every_run=True,
        ),
    ]


def _whatsapp_steps(setup: _Setup) -> List[_Step]:
    """WhatsApp: no program creates a Meta app; the install comes before the
    webhook is saved at Meta, which needs the address the install answers.
    """
    known, agent = setup.known, setup.agent

    def name() -> str:
        return known("name", "<app name>")

    def group() -> str:
        return known("place")

    def app_id() -> str:
        setup.keep(app_id=_asked("App ID", lambda value: _app_id(WHATSAPP, value, "")))
        return ""

    def token() -> str:
        setup.held["token"] = setup.secret(0, "System user token (not shown)")
        return f"The token was {_given_by(WHATSAPP_TOKEN_ENV)}."

    def secret() -> str:
        setup.held["secret"] = setup.secret(1, "App secret (not shown)")
        return f"The app secret was {_given_by(META_APP_SECRET_ENV)}."

    def support() -> str:
        setup.keep(
            support=_asked(
                "How a person reaches a human of yours",
                lambda value: _said(value, "A way to reach a human of yours"),
            )
        )
        return ""

    def privacy() -> str:
        setup.keep(
            privacy=_asked(
                "Privacy policy (https://…)", lambda value: _privacy(value, "")
            )
        )
        return ""

    def install() -> str:
        pin = _pin()
        verify, kept = _verify_token(known("app_id"))
        connected = _whatsapp_shipped(
            setup.datalayer(),
            label=known("agent_name"),
            agent=agent,
            own_app=known("app_id"),
            group=group(),
            secret=setup.held["secret"],
            token=setup.held["token"],
            pin=pin,
            verify=verify,
            support=known("support"),
            privacy=known("privacy"),
            phone_number_id=known("phone_number_id"),
            waba_id=known("waba_id"),
        )
        setup.keep(
            home=str(connected.get("name") or "your number"),
            url=str(connected.get("callback_url") or ""),
            fields=[str(one) for one in connected.get("fields") or []],
            verify_at=_verify_said(kept),
        )
        return (
            f"Connected: {known('agent_name')} answers on {known('home')}, in its 1:1"
            f" chats and {f'the group {group()}' if group() else WHATSAPP.anywhere_said}."
        )

    def check() -> str:
        number = known("home", "the number")
        return _said_at_the_end(
            setup,
            [
                f"Link your Datalayer account, from your phone: write `link` to {number}.",
                f"Ask it: write to {number}, or name it in"
                f" {'the group' if group() else 'a group'}.",
                "Or post as the agent, by your hand:"
                f' `{WHATSAPP.command} say "Hello from {name()}"'
                f" {f'--group {group()}' if group() else '--to <your WhatsApp id>'}"
                f" --agent {agent}`",
            ],
        )

    return [
        _Step(
            "app",
            lambda: (
                f"Your Meta app {known('app_id')}: named with --own-app, its id is not asked."
                if known("brought")
                else f"Create the Meta app: open {META_APPS}/creation/ and, under your"
                f" business portfolio, name it {name()} and add the WhatsApp product to"
                " it. Then copy its App ID, in the app's basic settings."
            ),
            app_id,
        ),
        _Step(
            "number",
            lambda: WHATSAPP_NUMBER_SAID,
        ),
        _Step(
            "token",
            lambda: (
                f"Give a system user's token: open {META_BUSINESS} and, under System"
                " users, add a system user with full control of the app and of the WhatsApp"
                " account, then choose Generate new token with whatsapp_business_messaging,"
                " whatsapp_business_management and business_management and no expiry."
                f" It is read from {WHATSAPP_TOKEN_ENV} when set, else asked without echo."
            ),
            token,
            kept=False,
        ),
        _Step(
            "secret",
            lambda: (
                "Give the app's secret: App secret, in the app's basic settings."
                f" It is read from {META_APP_SECRET_ENV} when set, else asked without echo."
            ),
            secret,
            kept=False,
        ),
        _Step(
            "support",
            lambda: (
                f"Say how a person reaches a human of yours: {known('support')}"
                if known("support")
                else "Say how a person reaches a human of yours: an address or a"
                " number, which Meta requires of a business number; `--support` says it too."
            ),
            support,
        ),
        _Step(
            "privacy",
            lambda: (
                f"Give your privacy policy's address: {known('privacy')}"
                if known("privacy")
                else "Give your privacy policy's address: an https:// address, which"
                " Meta requires too; `--privacy` says it too."
            ),
            privacy,
        ),
        _Step(
            "install",
            lambda: (
                "Ship the agent through the app: done here, as"
                f" `{WHATSAPP.command} install {agent} --own-app {known('app_id', '<app-id>')}"
                f" --support … --privacy https://…` does it. A number with a two-step PIN"
                f" has it read from {WHATSAPP_PIN_ENV}; the webhook's verify token is yours,"
                f" read from {WHATSAPP_VERIFY_TOKEN_ENV}, else one is made and kept in a"
                " file only you read."
            ),
            install,
        ),
        _Step(
            "webhook",
            lambda: (
                "Save its webhook, at Meta: in the app's dashboard, under WhatsApp,"
                " Configuration (Use cases, Customize, Configuration for an app made from a"
                " use case), enter the Callback URL"
                f" {known('url', 'the step before says')} and the Verify token,"
                f" {known('verify_at', 'which the step before says where to read')};"
                " Meta calls the address at once and saves. Then subscribe the webhook"
                f" fields {', '.join(setup.state.get('fields') or []) or 'the step before names'}."
            ),
        ),
        _Step(
            "check",
            lambda: (
                "Check, and try it: the installation is read; then write `link`"
                " to the number from your phone, and ask it."
            ),
            check,
            every_run=True,
        ),
    ]


_SETUP_HELP = """Put one agent {where}, from nothing to an agent that answers.

One numbered step at a time: each step does its part and says what it did,
or says what to do in {console} (with the address of your own app) and
waits for Enter, or asks one value. {creates}

An id is asked with echo and checked by its shape before anything is called.
A secret is read from its environment variable ({secrets}) when set, else
asked without echo: never a flag, never printed, never kept.

What is known and is no secret is kept in
~/.datalayer/channels/{name}-<deployment-uid>.json, a file only you read:
run the command again and it continues at the first step not done.
`--restart` forgets it. Ctrl-C stops; nothing is lost.

It ends on a check (the installation is active, read as `ls` reads it) and
on what to try. Not in a terminal, it asks nothing: it prints its steps and
exits 2.
"""


def _setup_help(kind: Kind, console: str, creates: str) -> str:
    return _SETUP_HELP.format(
        where=kind.where,
        console=console,
        creates=creates,
        name=kind.name,
        secrets=", ".join(env for env, _, _, _ in SETUP_SECRETS[kind.name]),
    )


_AGENT = typer.Argument(
    ..., help="The agent's deployment uid (Studio → the agent → Deploy)."
)
_RESTART = typer.Option(
    False, "--restart", help="Forget what an earlier run kept, and start at step 1."
)


def _setup_verb(
    kind: Kind,
    group: typer.Typer,
    steps_of: Callable[[_Setup], List[_Step]],
    console: str,
    creates: str,
    own_app_said: str,
) -> None:
    @group.command(
        name="setup",
        short_help=f"Put an agent {kind.where}, step by step: the easy way.",
        help=_setup_help(kind, console, creates),
    )
    def setup_command(
        agent: str = _AGENT,
        name: str = typer.Option(
            "",
            "--name",
            "-n",
            help=f"The app's name {kind.where}; the agent's name when not said.",
        ),
        channel: str = typer.Option(
            "",
            "--channel",
            "-c",
            help="The channel the agent answers in (its id): not asked then.",
        ),
        own_app: str = typer.Option(
            "",
            "--own-app",
            help=f"A {kind.own_app} that exists already (its id): {own_app_said}.",
        ),
        restart: bool = _RESTART,
    ) -> None:
        try:
            given = {
                "name": _app_name(name, kind.label) if name else "",
                "app_id": _app_id(kind, own_app) if own_app else "",
                "place": _place(kind, channel, "--channel"),
            }
        except ChannelsRefused as refused:
            _refused(refused)
            return
        _set_up(
            kind, agent, given, {"app_id": "app", "place": "place"}, restart, steps_of
        )


_setup_verb(
    SLACK,
    slack,
    _slack_steps,
    "Slack's pages",
    "The Slack app is created here, from Datalayer's manifest, with a"
    " configuration token of yours.",
    "none is created",
)
_setup_verb(
    DISCORD,
    discord,
    _discord_steps,
    "Discord's developer portal",
    "Discord lets no program create an application: the first steps say how"
    " you create it.",
    "its id is not asked",
)


@whatsapp.command(
    name="setup",
    short_help="Put an agent on a WhatsApp number, step by step: the easy way.",
    help=_setup_help(
        WHATSAPP,
        "Meta's dashboard",
        "Meta lets no program create an app: the first steps say how you create"
        " it. The agent answers in the number's 1:1 chats and in any group of the"
        " number, or only in the group `--group` names: no group is asked. The"
        " install comes before the webhook is saved at Meta.",
    ),
)
def whatsapp_setup_command(
    agent: str = _AGENT,
    name: str = typer.Option(
        "",
        "--name",
        "-n",
        help="The app's name at Meta; the agent's name when not said.",
    ),
    group: str = typer.Option(
        "",
        "--group",
        "-g",
        help="Answer in this group of the number alone (its id); else in any.",
    ),
    own_app: str = typer.Option(
        "",
        "--own-app",
        help="A Meta app that exists already (its id): its id is not asked.",
    ),
    support: str = typer.Option(
        "",
        "--support",
        help="How a person reaches a human of yours: not asked then.",
    ),
    privacy: str = typer.Option(
        "", "--privacy", help="Your privacy policy's address: not asked then."
    ),
    phone_number_id: str = typer.Option(
        "", "--phone-number-id", help="Which number, when the token reaches several."
    ),
    waba_id: str = typer.Option(
        "",
        "--waba-id",
        help="The WhatsApp business account, when the token's grant names none.",
    ),
    restart: bool = _RESTART,
) -> None:
    try:
        given = {
            "name": _app_name(name, "Meta") if name else "",
            "app_id": _app_id(WHATSAPP, own_app) if own_app else "",
            "place": _place(WHATSAPP, group, "--group"),
            "support": support.strip(),
            "privacy": _privacy(privacy) if privacy else "",
        }
        for option, value in (
            ("--phone-number-id", phone_number_id),
            ("--waba-id", waba_id),
        ):
            if value and not META_ID.match(value.strip()):
                raise ChannelsRefused(f"{option} is a Meta id (digits), not {value!r}.")
            given[option[2:].replace("-", "_")] = value.strip()
    except ChannelsRefused as refused:
        _refused(refused)
        return
    _set_up(
        WHATSAPP,
        agent,
        given,
        {"app_id": "app", "support": "support", "privacy": "privacy"},
        restart,
        _whatsapp_steps,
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
    "manifest_of",
    "own_app_manifest",
    "preflight",
    "scope_of",
    "shipped",
    "use_transport",
]
