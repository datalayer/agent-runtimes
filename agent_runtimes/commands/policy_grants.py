# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Approved in advance: `agent permissions grants …`.

A rule of an agent that says *Do it if I asked* acts without asking only
within what a person approved in advance: one action, whom it reaches, until
when, in their own words. IAM keeps each as a grant of that person
(``/api/iam/v1/oauth/task-grants/approvals``), the runtime reads the standing
ones at the tool call, and the verbs are the agent's page's *Approved in
advance* card:

- ``agent permissions grants AGENT``: what you approved in advance for it,
  the standing ones first;
- ``agent permissions grants add ACTION AGENT --until DAY --words …``
  (``--to`` an address, an ``@domain`` or a ``#channel``, repeated; anyone
  unsaid);
- ``agent permissions grants rm UID``: withdraw one; from then, it asks again.

They are the person's own, given, read and withdrawn with their own token:
nobody approves in advance for somebody else. Every refusal is IAM's sentence,
and the command exits 1 on it.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
from urllib.parse import quote

import typer
from agent_shield.rules import IF_ASKED, classes_of

from agent_runtimes.agents.rules import TABLES
from agent_runtimes.commands.policy_rules import ListByDefault, targets_of

#: Where IAM keeps what a person approved in advance.
APPROVALS_PATH = "/api/iam/v1/oauth/task-grants/approvals"

#: Where IAM keeps what a person lets act in their name.
ACTING_PATH = "/api/iam/v1/oauth/task-grants/acting"

#: The actions that can be approved in advance: reading is done without asking.
IN_ADVANCE_ACTIONS: Tuple[str, ...] = ("send", "buy", "delete", "publish", "write")

#: How far ahead an approval may end, as IAM holds it.
MAX_DAYS = 90

#: An address, everyone at a domain, or a channel, as IAM checks them.
RECIPIENT = re.compile(
    r"^(?:[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}|@[a-z0-9.-]+\.[a-z]{2,}|#[a-z0-9._-]{1,80})$"
)

#: Each state as the card says it.
STATE_WORDS: Dict[str, str] = {
    "standing": "Standing",
    "revoked": "Withdrawn",
    "ended": "Ended",
}


class GrantsRefused(RuntimeError):
    """Why an approval in advance was not read, given or withdrawn, in a sentence."""


def actions_to_approve(spec: Optional[Mapping[str, Any]]) -> List[str]:
    """List the actions an agent's *Do it if I asked* rules cover.

    Parameters
    ----------
    spec : Mapping or None
        The agent's spec.

    Returns
    -------
    list of str
        The actions a person can approve in advance for it; a rule on a tool
        counts for what the tool does.
    """
    found: set[str] = set()
    for rule in (spec or {}).get("rules") or []:
        if not isinstance(rule, Mapping) or rule.get("behaviour") != IF_ASKED:
            continue
        for target in targets_of(rule):
            found.update(
                [target]
                if target in IN_ADVANCE_ACTIONS
                else classes_of(target, tables=TABLES)
            )
    return [action for action in IN_ADVANCE_ACTIONS if action in found]


def recipients_of(given: Sequence[str]) -> List[str]:
    """Read whom an approval reaches: lower-cased, each once.

    Parameters
    ----------
    given : sequence of str
        What was typed after each ``--to``, separated by commas or spaces.

    Returns
    -------
    list of str
        The addresses, ``@domain``s and ``#channel``s.

    Raises
    ------
    GrantsRefused
        One is none of the three.
    """
    found: List[str] = []
    for part in re.split(r"[\s,;]+", " ".join(given)):
        item = part.strip().lower()
        if item and item not in found:
            found.append(item)
    for item in found:
        if not RECIPIENT.match(item):
            raise GrantsRefused(
                f"“{item}” is not an address, a domain (@example.com) or a channel (#support)."
            )
    return found


def until_of(day: str, now: Optional[datetime] = None) -> str:
    """Read the last day an approval holds as the moment it ends.

    Parameters
    ----------
    day : str
        ``YYYY-MM-DD``: its last moment, where the person is.
    now : datetime or None
        The present, for a test.

    Returns
    -------
    str
        The moment, ISO 8601 in UTC.

    Raises
    ------
    GrantsRefused
        Not a day, in the past, or further than IAM holds one.
    """
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day or ""):
        raise GrantsRefused("Say until when: --until YYYY-MM-DD.")
    try:
        ends = datetime.strptime(f"{day} 23:59:59", "%Y-%m-%d %H:%M:%S").astimezone()
    except ValueError:
        raise GrantsRefused(f"{day!r} is not a day.") from None
    present = now or datetime.now(timezone.utc)
    if ends <= present:
        raise GrantsRefused("It ends in the future.")
    if ends > present + timedelta(days=MAX_DAYS):
        raise GrantsRefused(f"It ends within {MAX_DAYS} days.")
    return ends.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def checked_words(words: str) -> str:
    """Check the words an approval is recognised by.

    Parameters
    ----------
    words : str
        What the person wrote.

    Returns
    -------
    str
        The words, trimmed.

    Raises
    ------
    GrantsRefused
        None, or more than 200 characters.
    """
    said = words.strip()
    if not said:
        raise GrantsRefused(
            "Say it in your words, so you recognise it later: --words …."
        )
    if len(said) > 200:
        raise GrantsRefused("Say it in 200 characters at most.")
    return said


@dataclass(frozen=True)
class Approval:
    """What a person is about to approve in advance, checked and not given yet."""

    action: str
    to: List[str]
    until: str
    words: str

    def for_agent(self, agent_uid: str, spec: Optional[Mapping[str, Any]]) -> None:
        """Check that a rule of the agent would use it.

        Parameters
        ----------
        agent_uid : str
            The agent's uid.
        spec : Mapping or None
            Its spec.

        Raises
        ------
        GrantsRefused
            No rule of it says *Do it if I asked* on this action.
        """
        if self.action not in actions_to_approve(spec):
            raise GrantsRefused(
                f"No rule of this agent leaves {self.action} to Do it if I asked, so "
                "nothing would use it: `agent permissions rules set "
                f"{self.action} if-asked {agent_uid}` first."
            )


def checked_approval(
    action: str, to: Sequence[str], until: str, words: str
) -> Approval:
    """Check an approval in advance as it was typed.

    Parameters
    ----------
    action : str
        One of :data:`IN_ADVANCE_ACTIONS`.
    to : sequence of str
        Whom it reaches; anyone when empty.
    until : str
        Its last day, ``YYYY-MM-DD``.
    words : str
        The person's words.

    Returns
    -------
    Approval
        What is given to IAM.

    Raises
    ------
    GrantsRefused
        The action, a recipient, the day or the words cannot be.
    """
    wanted = action.strip().lower()
    if wanted not in IN_ADVANCE_ACTIONS:
        raise GrantsRefused(
            f"What is approved in advance is one of {', '.join(IN_ADVANCE_ACTIONS)}, "
            f"not {action!r}."
        )
    return Approval(wanted, recipients_of(to), until_of(until), checked_words(words))


def in_order(approvals: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Order approvals as the card does: standing first, the newest first within each.

    Parameters
    ----------
    approvals : sequence of Mapping
        As IAM answers them.

    Returns
    -------
    list of dict
        The same, ordered.
    """
    rank = {"standing": 0, "ended": 1, "revoked": 2}
    newest = sorted(
        (dict(item) for item in approvals),
        key=lambda item: str(item.get("given_at") or ""),
        reverse=True,
    )
    return sorted(newest, key=lambda item: rank.get(str(item.get("state")), 1))


class Approvals:
    """What a person approved in advance, at IAM with their own token.

    Parameters
    ----------
    http : httpx.Client
        A client that signs as the person.
    iam_url : str
        IAM's address.
    """

    def __init__(self, http: Any, iam_url: str) -> None:
        self.http = http
        self.url = f"{iam_url.rstrip('/')}{APPROVALS_PATH}"

    def _answer(self, response: Any, failure: str) -> Dict[str, Any]:
        try:
            body = response.json()
        except ValueError:
            body = {}
        if not isinstance(body, dict):
            body = {}
        if response.status_code >= 300 or body.get("success") is False:
            said = body.get("detail") or body.get("message") or response.status_code
            raise GrantsRefused(f"{failure}: {said}")
        return body

    def _ask(
        self, method: str, url: str, failure: str, **kwargs: Any
    ) -> Dict[str, Any]:
        import httpx

        try:
            return self._answer(self.http.request(method, url, **kwargs), failure)
        except httpx.HTTPError as error:
            raise GrantsRefused(f"{failure}: IAM did not answer ({error}).") from None

    def of(self, agent_uid: str) -> List[Dict[str, Any]]:
        """List what the person approved in advance for one agent.

        Parameters
        ----------
        agent_uid : str
            The agent's uid.

        Returns
        -------
        list of dict
            Each approval, the standing ones first.
        """
        body = self._ask(
            "GET",
            self.url,
            "What you approved in advance could not be read",
            params={"agentspec_uid": agent_uid},
        )
        return in_order(
            [item for item in body.get("approvals") or [] if isinstance(item, Mapping)]
        )

    def give(
        self, agent_uid: str, action: str, to: Sequence[str], until: str, words: str
    ) -> Dict[str, Any]:
        """Approve in advance, for one agent.

        Parameters
        ----------
        agent_uid : str
            The agent's uid.
        action : str
            What it may do.
        to : sequence of str
            Whom it reaches; anyone when empty.
        until : str
            When it ends, ISO 8601.
        words : str
            The person's words.

        Returns
        -------
        dict
            The approval as IAM keeps it.
        """
        body = self._ask(
            "POST",
            self.url,
            "It was not approved",
            json={
                "agentspec_uid": agent_uid,
                "action": action,
                "to": list(to),
                "until": until,
                "words": words,
            },
        )
        return dict(body.get("approval") or {})

    def withdraw(self, uid: str) -> Dict[str, Any]:
        """Withdraw an approval: from now, the agent asks again.

        Parameters
        ----------
        uid : str
            The approval's uid.

        Returns
        -------
        dict
            The approval, withdrawn.
        """
        body = self._ask(
            "POST", f"{self.url}/{quote(uid, safe='')}/revoke", "It was not withdrawn"
        )
        return dict(body.get("approval") or {})


#: Each state of what acts in a person's name, as *Settings → In your name* says it.
ACTING_WORDS: Dict[str, str] = {
    "standing": "Acts in your name",
    "paused": "Paused by its builder",
    "expired": "Its 90 days passed",
    "ended": "Ended",
}


class Acting(Approvals):
    """What a person lets act in their name, at IAM with their own token.

    Parameters
    ----------
    http : httpx.Client
        A client that signs as the person.
    iam_url : str
        IAM's address.
    """

    def __init__(self, http: Any, iam_url: str) -> None:
        self.http = http
        self.url = f"{iam_url.rstrip('/')}{ACTING_PATH}"

    def all(self) -> List[Dict[str, Any]]:
        """List every agent the person let act in their name: one read.

        Returns
        -------
        list of dict
            Each as IAM answers it, the standing ones first.
        """
        body = self._ask(
            "GET", self.url, "What agents may do in your name could not be read"
        )
        rank = {"standing": 0, "paused": 1, "expired": 2}
        newest = sorted(
            (
                dict(item)
                for item in body.get("acting") or []
                if isinstance(item, Mapping)
            ),
            key=lambda item: str(item.get("given_at") or ""),
            reverse=True,
        )
        return sorted(newest, key=lambda item: rank.get(str(item.get("state")), 3))

    def end(self, uid: str) -> Dict[str, Any]:
        """End one: from now, the agent does nothing in the person's name.

        Parameters
        ----------
        uid : str
            Its uid, as the list shows it.

        Returns
        -------
        dict
            It, ended.
        """
        body = self._ask(
            "POST", f"{self.url}/{quote(uid, safe='')}/end", "It was not ended"
        )
        return dict(body.get("acting") or {})


def acting_named(found: Sequence[Mapping[str, Any]], named: str) -> Dict[str, Any]:
    """Find the one an agent's name or uid says, among those that act now.

    Parameters
    ----------
    found : sequence of Mapping
        As `Acting.all` answers them.
    named : str
        The agent's name (case ignored), its uid, its deployment's, or the
        uid the list shows.

    Returns
    -------
    dict
        The one that stands (or is paused) for it.

    Raises
    ------
    GrantsRefused
        None acts in the person's name by that name, or more than one does.
    """
    said = named.strip()
    live = [
        dict(item)
        for item in found
        if str(item.get("state")) in ("standing", "paused")
        and (
            said.lower() == str(item.get("agentspec_name") or "").lower()
            or said.upper()
            in (
                str(item.get("agentspec_uid") or "").upper(),
                str(item.get("deployment_uid") or "").upper(),
                str(item.get("uid") or "").upper(),
            )
        )
    ]
    if not live:
        raise GrantsRefused(f"{said} does not act in your name: nothing to end.")
    if len(live) > 1:
        raise GrantsRefused(
            f"{said} names {len(live)} of your agents: end one by its uid "
            f"({', '.join(str(item.get('uid')) for item in live)})."
        )
    return live[0]


def draw_acting(out: Any, found: Sequence[Mapping[str, Any]]) -> None:
    """Draw what a person lets act in their name.

    Parameters
    ----------
    out : Console
        Where it is drawn: a table in a terminal, a markdown table piped.
    found : sequence of Mapping
        As `Acting.all` answers them.
    """
    from agent_runtimes.commands.policy_view import _say, _table

    if not found:
        _say(out, "No agent may act in your name.", "bold")
        return
    styles = {"standing": "green", "paused": "yellow"}
    _table(
        out,
        f"In your name ({len(found)})",
        ("Agent", "State", "Until", "Reaches", "Uid"),
        [
            (
                str(item.get("agentspec_name") or item.get("agentspec_uid") or ""),
                ACTING_WORDS.get(str(item.get("state")), "Ended"),
                str(item.get("until") or "")[:10],
                ", ".join(
                    str(connection.get("server") or "")
                    for connection in item.get("connections") or []
                    if isinstance(connection, Mapping)
                )
                or "-",
                str(item.get("uid") or ""),
            )
            for item in found
        ],
        [styles.get(str(item.get("state"))) for item in found],
    )
    _say(
        out,
        "  Each is yours alone, for 90 days: `agent permissions in-my-name end AGENT` "
        "ends one, --in-my-name lets it again.",
    )


def approval_line(approval: Mapping[str, Any]) -> str:
    """Say an approval back: *send to @example.com, until 2026-10-09*.

    Parameters
    ----------
    approval : Mapping
        As IAM answers it.

    Returns
    -------
    str
        The sentence.
    """
    to = ", ".join(str(item) for item in approval.get("to") or []) or "anyone"
    return f"{approval.get('action')} to {to}, until {str(approval.get('until') or '')[:10]}"


def _terms_words(approval: Mapping[str, Any]) -> str:
    terms = approval.get("terms")
    if not isinstance(terms, Mapping):
        return "-"
    limits = [
        f"{limit.get('path')} at most {limit['maximum']}"
        if "maximum" in limit
        else f"{limit.get('path')} one of {', '.join(map(str, limit.get('allowed') or []))}"
        for limit in terms.get("limits") or []
        if isinstance(limit, Mapping)
    ]
    return "; ".join(
        [
            f"at {terms.get('company')}",
            *limits,
            f"{terms.get('uses')} uses at most, {approval.get('uses_left')} left",
        ]
    )


def draw_approvals(
    out: Any, agent_uid: str, approvals: Sequence[Mapping[str, Any]]
) -> None:
    """Draw what a person approved in advance for an agent.

    Parameters
    ----------
    out : Console
        Where it is drawn: a table in a terminal, a markdown table piped.
    agent_uid : str
        The agent's uid.
    approvals : sequence of Mapping
        As `Approvals.of` answers them.
    """
    from agent_runtimes.commands.policy_view import _say, _table

    if not approvals:
        _say(out, f"Approved in advance for {agent_uid}: nothing", "bold")
    else:
        styles = {"standing": "green", "revoked": "red"}
        _table(
            out,
            f"Approved in advance for {agent_uid} ({len(approvals)})",
            ("Uid", "State", "What", "To", "Until", "In your words", "Its limits"),
            [
                (
                    str(item.get("uid") or ""),
                    STATE_WORDS.get(str(item.get("state")), "Ended"),
                    str(item.get("action") or ""),
                    ", ".join(str(to) for to in item.get("to") or []) or "anyone",
                    str(item.get("until") or "")[:10],
                    str(item.get("words") or ""),
                    _terms_words(item),
                )
                for item in approvals
            ],
            [styles.get(str(item.get("state"))) for item in approvals],
        )
    _say(
        out,
        "  A rule that says Do it if I asked acts without asking only within these; "
        "they are yours alone.",
    )


# --- the verbs ------------------------------------------------------------------------

app = typer.Typer(
    name="grants",
    cls=ListByDefault,
    help="What you approved in advance for an agent: list it, `add` one, `rm` one.",
    no_args_is_help=True,
    pretty_exceptions_show_locals=False,
)


def _refuse(refused: Exception) -> typer.Exit:
    typer.echo(str(refused), err=True)
    return typer.Exit(1)


def _approvals() -> Approvals:
    """Reach IAM's approvals in advance, signed as the person, or exit saying why."""
    import httpx

    from agent_runtimes.agent.launch import NotSignedIn, make_client

    try:
        client, token = make_client()
    except NotSignedIn as error:
        typer.echo(f"{error} Sign in with `datalayer sign in`.", err=True)
        raise typer.Exit(1) from None
    return Approvals(
        httpx.Client(headers={"Authorization": f"Bearer {token}"}, timeout=20.0),
        str(client.urls.iam_url),
    )


def _acting() -> Acting:
    """Reach IAM's *in your name*, signed as the person, or exit saying why."""
    reach = _approvals()
    return Acting(reach.http, reach.url.removesuffix(APPROVALS_PATH))


def _spec_of(agent_uid: str) -> Optional[Mapping[str, Any]]:
    """The agent's spec, as its draft holds it, or the platform's sentence."""
    from agent_runtimes.agents.deployments import DeployRefused
    from agent_runtimes.commands.policy_rules import _agent_store

    try:
        spec = _agent_store().item(agent_uid).model.get("spec")
    except DeployRefused as refused:
        raise GrantsRefused(str(refused)) from None
    return spec if isinstance(spec, Mapping) else None


def _out() -> Any:
    import sys

    from rich.console import Console

    return Console(soft_wrap=not sys.stdout.isatty())


@app.command("ls")
def grants_ls(
    agent: str = typer.Argument(..., help="The agent's uid."),
    as_json: bool = typer.Option(False, "--json", help="Print them as JSON."),
) -> None:
    """List what you approved in advance for an agent, the standing ones first."""
    uid = agent.strip().upper()
    try:
        found = _approvals().of(uid)
    except GrantsRefused as refused:
        raise _refuse(refused) from None
    if as_json:
        typer.echo(json.dumps({"agent": uid, "approvals": found}, indent=2))
        return
    draw_approvals(_out(), uid, found)


@app.command("add")
def grants_add(
    action: str = typer.Argument(..., help="send, buy, delete, publish or write."),
    agent: str = typer.Argument(..., help="The agent's uid."),
    until: str = typer.Option(
        ...,
        "--until",
        metavar="YYYY-MM-DD",
        help="The last day it holds, 90 days at most.",
    ),
    words: str = typer.Option(
        ..., "--words", help="It in your words, so you recognise it later."
    ),
    to: List[str] = typer.Option(
        [], "--to", help="An address, an @domain or a #channel; repeat. Unsaid: anyone."
    ),
    as_json: bool = typer.Option(False, "--json", help="Print the approval as JSON."),
) -> None:
    """Approve in advance what a rule that says Do it if I asked may do without asking."""
    uid = agent.strip().upper()
    try:
        wanted = checked_approval(action, to, until, words)
        wanted.for_agent(uid, _spec_of(uid))
        given = _approvals().give(
            uid, wanted.action, wanted.to, wanted.until, wanted.words
        )
    except GrantsRefused as refused:
        raise _refuse(refused) from None
    if as_json:
        typer.echo(json.dumps(given, indent=2))
        return
    typer.echo(f"✓ Approved in advance: {approval_line(given)} ({given.get('uid')}).")


@app.command("rm")
def grants_rm(
    uid: str = typer.Argument(..., help="The approval's uid, as the list shows it."),
    as_json: bool = typer.Option(False, "--json", help="Print the approval as JSON."),
) -> None:
    """Withdraw an approval given in advance: from now, the agent asks again."""
    try:
        gone = _approvals().withdraw(uid.strip())
    except GrantsRefused as refused:
        raise _refuse(refused) from None
    if as_json:
        typer.echo(json.dumps(gone, indent=2))
        return
    typer.echo(f"✓ Withdrawn: {approval_line(gone)}. From now, it asks you again.")


# --- in your name -----------------------------------------------------------------------

in_my_name_app = typer.Typer(
    name="in-my-name",
    help="What you let act in your name: list it (agent, until when), `end` one.",
    invoke_without_command=True,
    pretty_exceptions_show_locals=False,
)


@in_my_name_app.callback()
def in_my_name(ctx: typer.Context) -> None:
    """List the agents you let act in your name, or `end` one.

    An agent reaches some servers in the name of whoever talks to it, only
    once that person lets it (--in-my-name, or *Let it act in my name*), for
    90 days. Yours alone: nobody gives or ends it for somebody else.
    """
    if ctx.invoked_subcommand is None:
        in_my_name_ls(as_json=False)


@in_my_name_app.command("ls")
def in_my_name_ls(
    as_json: bool = typer.Option(False, "--json", help="Print them as JSON."),
) -> None:
    """List what you let act in your name: the agent, its state, until when, what it reaches."""
    try:
        found = _acting().all()
    except GrantsRefused as refused:
        raise _refuse(refused) from None
    if as_json:
        typer.echo(json.dumps({"acting": found}, indent=2))
        return
    draw_acting(_out(), found)


@in_my_name_app.command("end")
def in_my_name_end(
    agent: str = typer.Argument(
        ..., help="The agent: its name, its uid, or the uid the list shows."
    ),
    as_json: bool = typer.Option(False, "--json", help="Print it, ended, as JSON."),
) -> None:
    """End what an agent may do in your name: from now, it does nothing in your name."""
    try:
        reach = _acting()
        one = acting_named(reach.all(), agent)
        gone = reach.end(str(one.get("uid") or ""))
    except GrantsRefused as refused:
        raise _refuse(refused) from None
    if as_json:
        typer.echo(json.dumps(gone, indent=2))
        return
    name = str(one.get("agentspec_name") or one.get("agentspec_uid") or agent)
    typer.echo(
        f"✓ Ended: {name} does nothing in your name from now. "
        "--in-my-name lets it again."
    )


__all__ = [
    "ACTING_PATH",
    "ACTING_WORDS",
    "APPROVALS_PATH",
    "Acting",
    "Approval",
    "Approvals",
    "GrantsRefused",
    "IN_ADVANCE_ACTIONS",
    "acting_named",
    "actions_to_approve",
    "app",
    "approval_line",
    "checked_approval",
    "checked_words",
    "draw_acting",
    "draw_approvals",
    "in_my_name_app",
    "in_order",
    "recipients_of",
    "until_of",
]
