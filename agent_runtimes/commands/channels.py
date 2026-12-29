# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Your agents in chat channels: `agent channels slack …`.

An agent of yours on Datalayer answers in Slack through an *installation*:
Datalayer's own Slack app installed in a workspace, or a Slack app you bring
for one agent. ai-agents keeps the installations (`/api/ai-agents/v1/agents/hosts`,
the routes the Studio's Slack card uses); the verbs:

- ``agent channels slack ls``: each installation — its workspace, its app,
  its state, its delivery, when it was connected, where each agent answers,
  and any agent it still names that was taken down;
- ``agent channels slack install AGENT --channel C… | --anywhere``: ship an
  agent (a deployment uid) through Datalayer's app — to the workspace it is
  installed in, else a one-use install link is printed — or, with
  ``--own-app A…``, through your own Slack app (its signing secret and bot
  token read from ``SLACK_SIGNING_SECRET`` and ``SLACK_BOT_TOKEN``, else asked
  without echo: never a flag, so never in your shell's history);
- ``agent channels slack channel INSTALLATION CHANNEL --agent AGENT | --off | --clear``;
- ``agent channels slack pause|resume INSTALLATION``;
- ``agent channels slack uninstall INSTALLATION [--agent AGENT]``;
- ``agent channels slack post "question" --channel C… | --direct``: the
  proof. It posts as you, with your own Slack user token
  (``SLACK_USER_TOKEN``), a message mentioning the installation's bot — the
  very message a person types — and prints the agent's answer in its thread.
  Before posting it checks, from the same read, who answers there and that
  this agent exists and runs: a refusal is said here, not posted.

Every refusal is one sentence, and the command exits 1 on it. Nothing secret
is printed.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import typer

#: ai-agents' routes of the installations and the deployments.
HOSTS_PATH = "/api/ai-agents/v1/agents/hosts"
DEPLOYMENTS_PATH = "/api/ai-agents/v1/agents/deployments"
#: Where Datalayer's Slack service is: its install page and the install of an app you bring.
SLACK_URL_ENV = "DATALAYER_SLACK_URL"
SLACK_URL = "https://slack.datalayer.run"
#: Slack's Web API.
SLACK_API = "https://slack.com/api"

#: What the secrets of an app you bring are read from; never a flag.
SIGNING_SECRET_ENV = "SLACK_SIGNING_SECRET"
BOT_TOKEN_ENV = "SLACK_BOT_TOKEN"
#: Your own Slack user token, for `post`: a message is posted as you.
USER_TOKEN_ENV = "SLACK_USER_TOKEN"

#: What Slack's ids look like.
SLACK_CHANNEL_ID = re.compile(r"^[CG][A-Z0-9]{8,}$")
SLACK_APP_ID = re.compile(r"^A[A-Z0-9]{2,32}$")
SIGNING_SECRET = re.compile(r"^[a-f0-9]{32,128}$")
BOT_TOKEN = re.compile(r"^xoxb-[A-Za-z0-9-]{20,300}$")
USER_TOKEN = re.compile(r"^xoxp-[A-Za-z0-9-]{20,300}$")

#: An httpx transport standing in for ai-agents, the Slack service and Slack in a test.
_TRANSPORT: Optional[Any] = None


def use_transport(transport: Optional[Any]) -> None:
    """What every request of these commands goes through; ``None`` puts the network back."""
    global _TRANSPORT
    _TRANSPORT = transport


class ChannelsRefused(RuntimeError):
    """What was refused, in a sentence."""


# --- what an installation says (pure) -------------------------------------------------


def agent_at(host: Mapping[str, Any], channel_id: str) -> str:
    """The one agent answering in a channel: the one bound to it, else the
    installation's any-channel agent; ``""`` for none (turned off, or none shipped)."""
    for rule in host.get("channels") or []:
        if rule.get("id") == channel_id:
            return "" if rule.get("state") == "deny" else str(rule.get("deployment") or "")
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


def scope_said(host: Mapping[str, Any], uid: str) -> str:
    """Where an agent answers, in words."""
    kind, ids = scope_of(host, uid)
    if kind == "anywhere":
        return "any channel @Datalayer is invited to"
    if kind == "channels":
        return f"{'the channel' if len(ids) == 1 else 'the channels'} {', '.join(ids)}"
    return "direct messages only"


def app_said(host: Mapping[str, Any]) -> str:
    """Which app: Datalayer's, or yours with its app id."""
    if host.get("provider") == "custom":
        return f"your own app {host.get('custom_app_id') or ''}".strip()
    app_id = str(host.get("external_id") or "").split(":")[0]
    return f"Datalayer's app{f' {app_id}' if app_id else ''}"


def team_of(host: Mapping[str, Any]) -> str:
    """The Slack team id an installation was bound in (``app:enterprise:team``)."""
    parts = str(host.get("external_id") or "").split(":")
    return parts[2] if len(parts) == 3 else ""


def delivery_said(host: Mapping[str, Any]) -> str:
    """Whether Datalayer pushes the installation its events, or it reads its outbox."""
    delivery = host.get("delivery") or {}
    if delivery.get("url"):
        return f"pushed to {delivery['url']}"
    return "read from its outbox (no webhook registered)"


def shipped(host: Mapping[str, Any], uid: str, *, channel: str = "", anywhere: bool = False) -> Dict[str, Any]:
    """The change that ships an agent to an installation (``PATCH``): added to
    those it answers as — what it names that was taken down left out — then
    bound to one channel or answering in any channel."""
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
        {"id": rule["id"], "state": rule["state"], "deployment": rule.get("deployment", "") if rule["state"] == "allow" else ""}
        for rule in rules
    ]
    return change


def installation_lines(host: Mapping[str, Any], names: Mapping[str, Mapping[str, Any]]) -> List[str]:
    """An installation, said in lines: what `ls` prints."""
    team = team_of(host)
    state = str(host.get("state") or "")
    head = f"{host.get('name') or 'Slack workspace'}{f' ({team})' if team else ''} — {app_said(host)} — {state}"
    if host.get("paused"):
        head += ", paused"
    lines = [head, f"  installation {host.get('uid')}"]
    if state == "active":
        lines.append(f"  connected {host.get('bound_at') or ''}; deliveries {delivery_said(host)}".rstrip())
    missing = set(host.get("missing") or [])
    for uid in host.get("deployments") or []:
        if uid in missing:
            lines.append(f"  ✗ {uid}: taken down — nothing answers as it; ship another agent")
            continue
        named = names.get(uid) or {}
        label = str(named.get("agentspec_name") or named.get("slug") or uid)
        default = " (default in direct messages)" if uid == host.get("default_deployment") else ""
        running = "" if not named or _running(named) else " — not running: it answers nobody until it runs always on"
        lines.append(f"  {label} [{uid}]{default}: answers in {scope_said(host, uid)}{running}")
    for uid in sorted(missing - set(host.get("deployments") or [])):
        lines.append(f"  ✗ {uid}: named here but taken down")
    off = [str(rule.get("id")) for rule in host.get("channels") or [] if rule.get("state") == "deny"]
    if off:
        lines.append(f"  turned off in {', '.join(off)}")
    return lines


def _running(deployment: Mapping[str, Any]) -> bool:
    record = deployment.get("always_on_record") or {}
    return bool(deployment.get("always_on")) and record.get("state") == "running" and deployment.get("state", "live") == "live"


def preflight(host: Mapping[str, Any], names: Mapping[str, Mapping[str, Any]], *, channel: str = "") -> str:
    """The agent a message there reaches, or the sentence why none does: what
    Datalayer would refuse, said before anything is posted."""
    if host.get("state") != "active":
        raise ChannelsRefused(f"Installation {host.get('uid')} is {host.get('state')}: it answers nobody.")
    if host.get("paused"):
        raise ChannelsRefused(f"Installation {host.get('uid')} is paused: `agent channels slack resume {host.get('uid')}`.")
    if channel:
        uid = agent_at(host, channel)
        if not uid:
            ruled = any(rule.get("id") == channel for rule in host.get("channels") or [])
            raise ChannelsRefused(
                f"It is turned off in {channel}." if ruled else f"No agent was shipped to {channel}: "
                f"`agent channels slack install AGENT --channel {channel}` or `--anywhere`."
            )
    else:
        uid = str(host.get("default_deployment") or "")
        if not uid:
            raise ChannelsRefused("No agent answers in direct messages there: ship one first.")
    if uid in set(host.get("missing") or []) or (names and uid not in names):
        raise ChannelsRefused(
            f"The agent shipped there ({uid}) was taken down: ship another with `agent channels slack install`."
        )
    named = names.get(uid)
    if named is not None and not _running(named):
        raise ChannelsRefused(f"The agent shipped there ({uid}) is not running: keep it always on first.")
    return uid


# --- ai-agents, the Slack service and Slack -------------------------------------------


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
    """ai-agents with your token: the installations and your deployments."""

    def __init__(self, url: str, token: str) -> None:
        if not token:
            raise ChannelsRefused("Your installations are on Datalayer: `datalayer sign in`.")
        self.url = url.rstrip("/")
        self.headers = {"Authorization": f"Bearer {token}"}

    def _ask(self, method: str, path: str, body: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
        import httpx

        try:
            with _client() as client:
                response = client.request(method, f"{self.url}{path}", headers=self.headers, json=body)
        except httpx.HTTPError as error:
            raise ChannelsRefused(f"Datalayer could not be reached at {self.url}: {error}") from None
        if response.status_code >= 300:
            raise ChannelsRefused(_detail(response))
        return dict(response.json() or {})

    def hosts(self) -> List[Dict[str, Any]]:
        return [one for one in self._ask("GET", HOSTS_PATH).get("hosts") or [] if one.get("kind") == "slack"]

    def deployments(self) -> Dict[str, Dict[str, Any]]:
        return {str(one["uid"]): one for one in self._ask("GET", DEPLOYMENTS_PATH).get("deployments") or []}

    def register(self, body: Mapping[str, Any]) -> Dict[str, Any]:
        return self._ask("POST", HOSTS_PATH, body)

    def change(self, uid: str, body: Mapping[str, Any]) -> Dict[str, Any]:
        return dict(self._ask("PATCH", f"{HOSTS_PATH}/{uid}", body).get("host") or {})

    def disconnect(self, uid: str) -> Dict[str, Any]:
        return self._ask("DELETE", f"{HOSTS_PATH}/{uid}")


def connect_own_app(slack_url: str, body: Mapping[str, str]) -> Dict[str, Any]:
    """Datalayer's Slack service takes the app you bring (``POST /slack/apps/install``)."""
    import httpx

    try:
        with _client(60.0) as client:
            response = client.post(f"{slack_url.rstrip('/')}/slack/apps/install", json=dict(body))
    except httpx.HTTPError as error:
        raise ChannelsRefused(f"Datalayer's Slack service could not be reached at {slack_url}: {error}") from None
    if response.status_code >= 300:
        raise ChannelsRefused(_detail(response))
    answer = dict(response.json() or {})
    if answer.get("connected") is not True:
        raise ChannelsRefused("Datalayer's Slack service did not say the app was connected.")
    return answer


class Slack:
    """Slack's Web API, as you (a user token)."""

    def __init__(self, token: str) -> None:
        self.headers = {"Authorization": f"Bearer {token}"}

    def call(self, method: str, **params: Any) -> Dict[str, Any]:
        import httpx

        try:
            with _client() as client:
                response = client.post(f"{SLACK_API}/{method}", headers=self.headers, data=params)
        except httpx.HTTPError as error:
            raise ChannelsRefused(f"Slack could not be reached: {error}") from None
        answer = dict(response.json() or {})
        if not answer.get("ok"):
            raise ChannelsRefused(f"Slack refused {method}: {answer.get('error') or response.status_code}.")
        return answer

    def bot_of(self, app_id: str, pages: int = 10) -> str:
        """The bot user of an app in the workspace: bounded pages of users.list."""
        cursor = ""
        for _ in range(pages):
            answer = self.call("users.list", limit=200, **({"cursor": cursor} if cursor else {}))
            for member in answer.get("members") or []:
                if member.get("is_bot") and (member.get("profile") or {}).get("api_app_id") == app_id and not member.get("deleted"):
                    return str(member["id"])
            cursor = str((answer.get("response_metadata") or {}).get("next_cursor") or "")
            if not cursor:
                break
        raise ChannelsRefused(f"The app {app_id} has no bot in this workspace: is it installed there?")


def answer_in_thread(
    slack: Slack, channel: str, ts: str, bot: str, *, timeout: float, every: float = 2.0, sleep: Any = time.sleep
) -> str:
    """The bot's answer in the thread of a message: polled, returned once it stops changing."""
    deadline = time.monotonic() + timeout
    last, stable = "", 0
    while time.monotonic() < deadline:
        sleep(every)
        replies = slack.call("conversations.replies", channel=channel, ts=ts, limit=50).get("messages") or []
        said = "\n\n".join(
            str(one.get("text") or "") for one in replies if one.get("ts") != ts and (one.get("user") == bot or one.get("bot_id"))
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
slack = typer.Typer(
    name="slack",
    help="Install an agent in Slack, list, post a message and uninstall.",
    no_args_is_help=True,
    pretty_exceptions_show_locals=False,
)
app.add_typer(slack)


def _datalayer() -> Datalayer:
    from agent_runtimes.agent import cloud_sessions
    from agent_runtimes.commands import sessions

    try:
        url = cloud_sessions._ai_agents_url()
    except cloud_sessions.CloudSessionsRefused as refused:
        raise ChannelsRefused(str(refused)) from None
    return Datalayer(url, sessions._token())


def _slack_url() -> str:
    return (os.environ.get(SLACK_URL_ENV) or SLACK_URL).rstrip("/")


def _say(lines: Sequence[str]) -> None:
    for line in lines:
        typer.echo(line)


def _refused(refused: Exception) -> None:
    typer.echo(f"✗ {refused}", err=True)
    raise typer.Exit(1)


def _named(hosts: Sequence[Mapping[str, Any]], named: str, *, active: bool = False) -> Dict[str, Any]:
    """The installation somebody names: its uid, its workspace's name or its Slack team id."""
    asked = named.strip().lower()
    found = [
        one
        for one in hosts
        if one.get("state") != "revoked"
        and (not active or one.get("state") == "active")
        and asked in {str(one.get("uid") or "").lower(), str(one.get("name") or "").lower(), team_of(one).lower()}
    ]
    if len(found) == 1:
        return dict(found[0])
    listed = ", ".join(f"{one.get('name') or '?'} ({one.get('uid')})" for one in hosts if one.get("state") != "revoked")
    if found:
        raise ChannelsRefused(f"{named!r} names more than one installation: {listed}. Say its uid.")
    raise ChannelsRefused(f"No Slack installation of yours is named {named!r}. Yours: {listed or 'none'}.")


def _secret(env: str, label: str, pattern: re.Pattern[str]) -> str:
    """A secret from the environment, else asked without echo; never a flag."""
    value = (os.environ.get(env) or "").strip()
    if not value:
        if not sys.stdin.isatty():
            raise ChannelsRefused(f"Set {env} in the environment: the {label} is never a flag.")
        value = typer.prompt(f"The app's {label}", hide_input=True).strip()
    if not pattern.match(value):
        raise ChannelsRefused(f"That is not a Slack {label}.")
    return value


@slack.command(name="ls", short_help="List your Slack installations and where each agent answers.")
def ls_command(
    agent: str = typer.Option("", "--agent", "-a", help="Only the installations that name this deployment uid."),
    show_all: bool = typer.Option(False, "--all", help="Ended installations too."),
    as_json: bool = typer.Option(False, "--json", help="Print them as JSON."),
) -> None:
    """List your Slack installations.

    Each with its workspace (name and Slack team id), its app (Datalayer's or
    your own, with its app id), its state, when it was connected, where its
    deliveries go, where each agent answers (any channel, channels, or direct
    messages only), the channels it is turned off in, and every agent it still
    names that was taken down (✗: nothing answers as it).
    """
    try:
        datalayer = _datalayer()
        hosts = [one for one in datalayer.hosts() if show_all or one.get("state") != "revoked"]
        if agent:
            hosts = [one for one in hosts if agent in (one.get("deployments") or []) or agent in (one.get("missing") or [])]
        names = datalayer.deployments() if hosts else {}
    except ChannelsRefused as refused:
        _refused(refused)
        return
    if as_json:
        print(json.dumps({"installations": hosts}, indent=1))
        return
    if not hosts:
        _say(["No Slack installation: `agent channels slack install AGENT --anywhere`."])
        return
    for host in hosts:
        _say(installation_lines(host, names))


@slack.command(name="install", short_help="Ship an agent to Slack, through Datalayer's app or your own.")
def install_command(
    agent: str = typer.Argument(..., help="The agent's deployment uid (Studio → the agent → Deploy)."),
    channel: str = typer.Option("", "--channel", "-c", help="Answer in this channel alone (its id, C…)."),
    anywhere: bool = typer.Option(False, "--anywhere", help="Answer in any channel the bot is invited to."),
    workspace: str = typer.Option("", "--workspace", "-w", help="Which installation of Datalayer's app: name, team id or uid."),
    own_app: str = typer.Option("", "--own-app", help="Your own Slack app's id (A…), for this agent alone."),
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
        channel = channel.strip()
        if channel and not SLACK_CHANNEL_ID.match(channel):
            raise ChannelsRefused(f"--channel is a Slack channel's id (C… or G…), not {channel!r}.")
        if channel and anywhere:
            raise ChannelsRefused("Say --channel or --anywhere, not both.")
        datalayer = _datalayer()
        names = datalayer.deployments()
        if agent not in names:
            raise ChannelsRefused(f"{agent} is not one of your deployments: `agent channels slack ls` names them.")
        label = str(names[agent].get("agentspec_name") or agent)
        if own_app:
            if not SLACK_APP_ID.match(own_app.strip()):
                raise ChannelsRefused(f"--own-app is your Slack app's id (A…), not {own_app!r}.")
            signing = _secret(SIGNING_SECRET_ENV, "signing secret", SIGNING_SECRET)
            bot = _secret(BOT_TOKEN_ENV, "bot token", BOT_TOKEN)
            made = datalayer.register(
                {
                    "kind": "slack",
                    "provider": "custom",
                    "custom_app_id": own_app.strip(),
                    "name": label,
                    "deployments": [agent],
                    "anywhere": "" if channel else agent,
                }
            )
            if channel:
                datalayer.change(str(made["host"]["uid"]), {"channels": [{"id": channel, "state": "allow", "deployment": agent}]})
            connected = connect_own_app(
                _slack_url(),
                {"bind_code": made["bind_code"], "app_id": own_app.strip(), "signing_secret": signing, "bot_token": bot},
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
            raise ChannelsRefused("Say where it answers: --channel C… (one channel) or --anywhere (any channel).")
        installed = [one for one in datalayer.hosts() if one.get("provider") == "datalayer" and one.get("state") == "active"]
        if workspace or len(installed) == 1:
            host = _named(installed, workspace) if workspace else installed[0]
            changed = datalayer.change(str(host["uid"]), shipped(host, agent, channel=channel, anywhere=anywhere))
            where = "any channel @Datalayer is invited to" if anywhere else channel
            _say([f"Shipped: {label} answers in {where} of {changed.get('name') or host.get('name')}, from the next mention on."])
            if channel:
                _say([f"Invite @Datalayer to {channel} if it is not there yet."])
            return
        if installed:
            raise ChannelsRefused(
                "Datalayer's app is installed in several workspaces: say which with --workspace "
                f"({', '.join(str(one.get('name') or one.get('uid')) for one in installed)})."
            )
        made = datalayer.register(
            {
                "kind": "slack",
                "provider": "datalayer",
                "name": label,
                "deployments": [agent],
                "anywhere": agent if anywhere else "",
            }
        )
        if channel:
            datalayer.change(str(made["host"]["uid"]), {"channels": [{"id": channel, "state": "allow", "deployment": agent}]})
        from urllib.parse import quote

        _say(
            [
                "Datalayer's app is not installed in a workspace of yours yet. Open this link within ten minutes to install it:",
                f"  {_slack_url()}/slack/install?datalayer_bind={quote(str(made['bind_code']))}",
                f"Then {label} answers in {'any channel' if anywhere else channel}; `agent channels slack ls` says so.",
            ]
        )
    except ChannelsRefused as refused:
        _refused(refused)


@slack.command(name="channel", short_help="Bind a channel to one agent, turn it off, or clear its rule.")
def channel_command(
    installation: str = typer.Argument(..., help="The installation: its uid, its workspace's name or team id."),
    channel: str = typer.Argument(..., help="The channel's id (C…)."),
    agent: str = typer.Option("", "--agent", "-a", help="The agent answering there (a deployment uid)."),
    off: bool = typer.Option(False, "--off", help="Nobody answers there."),
    clear: bool = typer.Option(False, "--clear", help="Remove the channel's rule: the any-channel agent answers."),
) -> None:
    """Set one channel's rule.

    `--agent` binds it to that agent alone (a channel bound to an agent wins over
    the any-channel agent); `--off` turns it off; `--clear` removes its rule.
    """
    try:
        if sum(map(bool, (agent, off, clear))) != 1:
            raise ChannelsRefused("Say one of --agent AGENT, --off or --clear.")
        if not SLACK_CHANNEL_ID.match(channel.strip()):
            raise ChannelsRefused(f"{channel!r} is not a Slack channel's id (C… or G…).")
        datalayer = _datalayer()
        host = _named(datalayer.hosts(), installation)
        rules = [
            {"id": rule["id"], "state": rule["state"], "deployment": rule.get("deployment", "")}
            for rule in host.get("channels") or []
            if rule.get("id") != channel.strip() and rule.get("deployment", "") not in set(host.get("missing") or [])
        ]
        body: Dict[str, Any] = {}
        if agent:
            if agent not in (host.get("deployments") or []):
                body = shipped(host, agent, channel=channel.strip())
            else:
                rules.append({"id": channel.strip(), "state": "allow", "deployment": agent})
        elif off:
            rules.append({"id": channel.strip(), "state": "deny", "deployment": ""})
        datalayer.change(str(host["uid"]), body or {"channels": rules})
    except ChannelsRefused as refused:
        _refused(refused)
        return
    _say([f"{channel.strip()}: {'answered by ' + agent if agent else 'turned off' if off else 'rule removed'}, from the next mention on."])


def _pause(installation: str, paused: bool) -> None:
    try:
        datalayer = _datalayer()
        host = _named(datalayer.hosts(), installation)
        datalayer.change(str(host["uid"]), {"paused": paused})
    except ChannelsRefused as refused:
        _refused(refused)
        return
    _say([f"{host.get('name') or host['uid']}: {'paused, it answers nobody' if paused else 'resumed'}."])


@slack.command(name="pause", short_help="Pause an installation: it answers nobody.")
def pause_command(installation: str = typer.Argument(..., help="The installation: uid, name or team id.")) -> None:
    """Pause an installation until resumed."""
    _pause(installation, True)


@slack.command(name="resume", short_help="Resume a paused installation.")
def resume_command(installation: str = typer.Argument(..., help="The installation: uid, name or team id.")) -> None:
    """Resume a paused installation."""
    _pause(installation, False)


@slack.command(name="uninstall", short_help="Disconnect an installation, or take one agent out of it.")
def uninstall_command(
    installation: str = typer.Argument(..., help="The installation: uid, name or team id."),
    agent: str = typer.Option("", "--agent", "-a", help="Only take this agent out of it; the rest still answer."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Disconnect without asking."),
) -> None:
    """Disconnect an installation, or take one agent out of it.

    Disconnected, its key opens nothing, the Slack accounts linked to it are
    unlinked and its pending deliveries are dropped. With `--agent`, only that
    agent stops answering there.
    """
    try:
        datalayer = _datalayer()
        host = _named(datalayer.hosts(), installation)
        if agent:
            left = [one for one in host.get("deployments") or [] if one != agent and one not in set(host.get("missing") or [])]
            if agent not in (host.get("deployments") or []):
                raise ChannelsRefused(f"{host.get('name') or host['uid']} does not answer as {agent}.")
            if not left:
                raise ChannelsRefused(f"{agent} is the last agent there: disconnect it without --agent.")
            datalayer.change(str(host["uid"]), {"deployments": left})
            _say([f"{agent} no longer answers in {host.get('name') or host['uid']}."])
            return
        if not yes and not typer.confirm(f"Disconnect {host.get('name') or host['uid']}?"):
            raise typer.Exit(1)
        ended = datalayer.disconnect(str(host["uid"]))
    except ChannelsRefused as refused:
        _refused(refused)
        return
    _say([f"Disconnected {host.get('name') or host['uid']}: {ended.get('links', 0)} links ended."])


@slack.command(name="post", short_help="Post a message to an agent in Slack, as you, and print its answer.")
def post_command(
    text: str = typer.Argument(..., help="What to ask."),
    channel: str = typer.Option("", "--channel", "-c", help="The channel to ask in (its id, C…)."),
    direct: bool = typer.Option(False, "--direct", help="Ask in your direct messages with the bot."),
    workspace: str = typer.Option("", "--workspace", "-w", help="The installation, when your token's workspace has several."),
    timeout: float = typer.Option(120.0, "--timeout", help="Seconds to wait for the answer."),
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
        if channel and not SLACK_CHANNEL_ID.match(channel.strip()):
            raise ChannelsRefused(f"--channel is a Slack channel's id (C… or G…), not {channel!r}.")
        token = (os.environ.get(USER_TOKEN_ENV) or "").strip()
        if not USER_TOKEN.match(token):
            raise ChannelsRefused(f"Set {USER_TOKEN_ENV} to your Slack user token (xoxp-…): the message is posted as you.")
        you = Slack(token)
        team = str(you.call("auth.test").get("team_id") or "")
        datalayer = _datalayer()
        hosts = [one for one in datalayer.hosts() if one.get("state") == "active" and (not team or team_of(one) == team)]
        if workspace:
            host = _named(hosts, workspace, active=True)
        elif len(hosts) == 1:
            host = hosts[0]
        else:
            raise ChannelsRefused(
                f"{len(hosts)} active installations in your token's workspace ({team}): "
                + ("say which with --workspace." if hosts else "install one first.")
            )
        uid = preflight(host, datalayer.deployments(), channel=channel.strip())
        app_id = str(host.get("custom_app_id") or "") if host.get("provider") == "custom" else str(host.get("external_id") or "").split(":")[0]
        bot = you.bot_of(app_id)
        where = channel.strip() or str(you.call("conversations.open", users=bot).get("channel", {}).get("id") or "")
        posted = you.call("chat.postMessage", channel=where, text=f"<@{bot}> {text}")
        typer.echo(f"Asked {uid} in {where}; waiting for the answer…", err=True)
        said = answer_in_thread(you, where, str(posted["ts"]), bot, timeout=timeout)
    except ChannelsRefused as refused:
        _refused(refused)
        return
    _say([said])


__all__ = [
    "agent_at",
    "app",
    "answer_in_thread",
    "installation_lines",
    "preflight",
    "scope_of",
    "shipped",
    "use_transport",
]
