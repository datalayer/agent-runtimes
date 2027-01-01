# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Your agents on Datalayer: `agent ls`, `agent get`, `agent share`, `agent limits`.

Reads ``GET /api/runtimes/v1/agents`` (`AgentClient.list_agents`), the
Operator's `Agent` objects, and keeps, in one table, yours (the Operator says
`access: owner`) and those shared with you (`update`, `execute` or `view`:
you, a team or an organization of yours named in its sharing, or the team it
runs as): never another account's public one, such as the Operator's
always-on demos (`execute` on a public agent; one also shared with you at
`execute` is not told apart from it, and is left out too). Each with its uid,
name, phase (draft, starting, running, pausing, paused, resuming, failed), your
access (owner, or shared by its owner's handle and at which level, read from
the list itself: no request more), where it runs, who it runs as (and is
billed to), its address when it is deployed and who it is shared with, those
its owner lets you see, and, under its row, the
Operator's reason when it gives one: why an agent is paused with no runtime
(its runtime ended without a pause, its conversation not kept) or why it
failed. ``--phase`` lists one phase only (draft, running, paused, failed). A refusal is a sentence on
standard error and the command exits 1.

`agent get AGENT` says one agent, yours or shared with you (by its uid), and
`agent share AGENT` who may reach it, read or changed by its owner alone. ``AGENT`` is its uid, the slug it is deployed
at, or its address (``https://<slug>.agent.datalayer.ai``). Who it runs as and
who it is shared with are the Operator's object's; its address, always on and
its spend limit are its deployment's, kept by ai-agents
(`agent_runtimes.agents.hosted`).

`agent limits` says how many agents you hold as drafts, running and paused,
each against its limit (``GET /api/runtimes/v1/agents/limits``).
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Tuple

import typer

from agent_runtimes.agents.hosted import (
    LEVELS,
    HostedRefused,
    People,
    addresses_of,
    entity_says,
    principals_of,
    read_people,
    shared_with,
    sharing_says,
    slug_of_address,
)
from agent_runtimes.client.agent_client import AGENT_PHASES, AgentRefusedError
from agent_runtimes.commands.runtimes import (
    _API_KEY,
    _IAM_URL,
    _RUNTIMES_URL,
    _json_option,
    _make_client,
    _markdown_table,
    _print_json,
    _refuse,
    _say,
    console,
)

#: Where the agents' pages are, unless DATALAYER_UI_URL says another.
SITE_URL = "https://datalayer.ai"


def page_of(uid: str) -> str:
    """The agent's page on the site: its run."""
    import os

    base = (os.environ.get("DATALAYER_UI_URL") or SITE_URL).rstrip("/")
    return f"{base}/agents/my/{uid}/run"


def approvals_page(session: str = "", agent: str = "") -> str:
    """
    The page of the site where a person decides the approvals that wait on them.

    The twin of the site's own ``approvalsPathOf`` (the landing's
    ``views/products/server/govern/approvalsModel.ts``): the same address,
    the same parameters, ids only.

    Parameters
    ----------
    session : str
        A session's address, ``<agent ULID>:<session ULID>``: the page keeps
        the approvals asked in it (``?session=``).
    agent : str
        An agent's ULID, when no session is said: the page keeps the
        approvals that agent asked (``?agent=``).

    Returns
    -------
    str
        The page's address.
    """
    import os
    from urllib.parse import urlencode

    base = (os.environ.get("DATALAYER_UI_URL") or SITE_URL).rstrip("/")
    kept = {"session": session} if session else {"agent": agent} if agent else {}
    return f"{base}/agent-server/approvals" + (f"?{urlencode(kept)}" if kept else "")


#: What the Operator says a caller who is not its owner may do with an agent shared with them.
SHARED_ACCESSES = ("update", "execute", "view")


def billed_to(agent: Mapping[str, Any]) -> str:
    """Who an agent runs as and is billed to, in words: its handle (or uid) and the kind of account."""
    entity = (agent.get("launch") or {}).get("billing_entity") or {}
    who = str(entity.get("handle") or entity.get("uid") or "")
    kind = str(entity.get("type") or "")
    return f"{who} ({kind})" if who and kind else who


def phase_said(
    agent: Mapping[str, Any], deployment: Optional[Mapping[str, Any]] = None
) -> str:
    """The agent's phase as a person reads it.

    An always-on agent its keeper holds (its spend limit for today, a
    back-off) has a runtime with no pod, which the Operator says
    ``starting``: it is ``waiting``, as its always-on record says.
    """
    phase = str(agent.get("phase") or "")
    record = (deployment or {}).get("always_on_record") or {}
    if phase == "starting" and str(record.get("state") or "") == "waiting":
        return "waiting"
    return phase


def row_of(
    agent: Mapping[str, Any],
    deployment: Optional[Mapping[str, Any]] = None,
    people: Optional[People] = None,
) -> Dict[str, Any]:
    """An agent as `agent ls` says it, with where it is deployed when it is."""
    launch = agent.get("launch") or {}
    sharing = agent.get("sharing") or {}
    slug = str((deployment or {}).get("slug") or "")
    access = str(agent.get("access") or "")
    # Whom it is shared with to talk to or view sees no sharing lists: nothing to say then.
    seen = "access" in sharing or access in ("", "owner")
    return {
        "uid": str(agent.get("uid") or ""),
        "name": str(agent.get("name") or ""),
        "phase": phase_said(agent, deployment),
        "engine": str((launch.get("engine") or {}).get("name") or ""),
        "billed_to": billed_to(agent),
        "runs_as": dict(launch.get("billing_entity") or {}),
        "always_on": bool(agent.get("always_on")),
        "access": access,
        "owner_handle": str(agent.get("owner_handle") or ""),
        "slug": slug,
        "address": _address(slug, bool((deployment or {}).get("addresses"))),
        "shared_with": sharing_says(sharing, people)
        if seen
        else ("everyone" if sharing.get("public") is True else ""),
        "sharing": dict(sharing),
        # Why it waits, in its keeper's words, when the Operator gives no reason of its own.
        "reason": str(agent.get("reason") or "")
        or (
            " ".join(
                str(
                    ((deployment or {}).get("always_on_record") or {}).get("why") or ""
                ).split()
            )
            if phase_said(agent, deployment) == "waiting"
            else ""
        ),
    }


def _address(slug: str, addresses: bool) -> str:
    """Where an agent is opened: its agent address when it answers there, else its page on the site."""
    import os

    if not slug:
        return ""
    if addresses:
        return addresses_of(slug)["agent"]
    base = (os.environ.get("DATALAYER_UI_URL") or SITE_URL).rstrip("/")
    return f"{base}/agents/{slug}"


def _hosted_by(client: Any) -> Any:
    """The caller's deployments and the HTTP client that reads them; a test's to replace."""
    import logging

    from agent_runtimes.agents.deployments import Deployments

    logging.getLogger("httpx").setLevel(logging.WARNING)
    return Deployments(
        client.urls.spacer_url,
        client._get_api_key(),
        ai_agents_url=client.urls.ai_agents_url,
        runtimes_url=client.urls.runtimes_url,
    )


def own_agents(agents: list[Dict[str, Any]]) -> list[Dict[str, Any]]:
    """The agents the caller owns, as the Operator says it (`access: owner`)."""
    return [agent for agent in agents if agent.get("access") == "owner"]


def is_shared_with_you(agent: Mapping[str, Any]) -> bool:
    """Whether the caller reaches an agent they do not own because it is shared with them.

    `update` and `view` are given by a sharing alone; `execute` by a sharing,
    the team it runs as, or its being public: an `execute` on a public agent
    is another account's public one (a demo), never listed.
    """
    access = agent.get("access")
    if access not in SHARED_ACCESSES:
        return False
    return not (
        access == "execute" and (agent.get("sharing") or {}).get("public") is True
    )


def listed_agents(agents: list[Dict[str, Any]]) -> list[Dict[str, Any]]:
    """The agents `agent ls` lists: the caller's own, then those shared with them, as the Operator orders them."""
    return [
        agent
        for agent in agents
        if agent.get("access") == "owner" or is_shared_with_you(agent)
    ]


def access_says(row: Mapping[str, Any]) -> str:
    """The caller's access, in words: ``owner``, or ``shared by @jo (execute)``."""
    access = str(row.get("access") or "")
    if access in ("", "owner"):
        return access
    handle = str(row.get("owner_handle") or "")
    return f"shared by @{handle} ({access})" if handle else f"shared ({access})"


#: Each phase's colour in the table: on, waiting, stopped.
PHASE_STYLES = {
    "running": "green",
    "starting": "cyan",
    "pending": "cyan",
    "waiting": "yellow",
    "resuming": "cyan",
    "pausing": "yellow",
    "paused": "yellow",
    "failed": "red",
}


#: The longest address a terminal's table shows: the whole one is its link.
ADDRESS_SHOWN = 24


def address_said(address: str) -> str:
    """An address as a terminal's table shows it: without its scheme, cut to :data:`ADDRESS_SHOWN`."""
    shown = address.removeprefix("https://").removeprefix("http://")
    return (
        shown if len(shown) <= ADDRESS_SHOWN else shown[: ADDRESS_SHOWN - 1] + "\u2026"
    )


def print_rows(rows: list[Dict[str, Any]]) -> None:
    """The agents as a table; in a terminal each UID opens the agent's page, and its address, cut short, opens it.

    An agent the Operator gives a reason for (waiting, paused with no runtime,
    or failed) has it under the table, on a line of its own. Piped, the table
    keeps its full width, its whole addresses and no colour, so a script reads
    whole cells.
    """
    from rich import box
    from rich.table import Table
    from rich.text import Text

    table = Table(box=box.ROUNDED, header_style="bold", show_lines=False)
    table.add_column("UID", style="cyan", no_wrap=True)
    table.add_column("Name")
    table.add_column("Phase", no_wrap=True)
    table.add_column("Access")
    table.add_column("Engine", no_wrap=True)
    table.add_column("Run as")
    table.add_column("Address", no_wrap=True)
    table.add_column("Shared with")
    for row in rows:
        uid = str(row["uid"])
        phase = str(row["phase"])
        address = str(row["address"])
        table.add_row(
            Text(uid, style=f"link {page_of(uid)}"),
            Text(str(row["name"])),
            Text(phase, style=PHASE_STYLES.get(phase, "dim")),
            Text(access_says(row)),
            Text(str(row["engine"])),
            Text(str(row["billed_to"])),
            Text(address_said(address), style=f"underline link {address}")
            if address and console.is_terminal
            else Text(address),
            Text(str(row["shared_with"])),
        )
    reasons = [
        Text.assemble(
            (str(row["name"]) or str(row["uid"]), "bold"),
            f" is {row['phase']}: {row['reason']}",
        )
        for row in rows
        if row.get("reason")
    ]
    if console.is_terminal:
        console.print(table)
        for reason in reasons:
            console.print(reason)
        return
    # Piped: as wide as its widest cells, whatever the console's width.
    from rich.console import Console

    whole = console.measure(table, options=console.options.update_width(10_000))
    wide = Console(file=console.file, width=whole.maximum)
    wide.print(table)
    for reason in reasons:
        wide.print(reason, soft_wrap=True)


def list_agents_command(
    phase: Optional[str] = typer.Option(
        None,
        "--phase",
        help="Only the agents in this phase: draft, running (starting and resuming too), paused (pausing too) or failed.",
    ),
    as_json: bool = _json_option("the agents"),
    token: Optional[str] = _API_KEY,
    iam_url: Optional[str] = _IAM_URL,
    runtimes_url: Optional[str] = _RUNTIMES_URL,
) -> None:
    """Your agents and those shared with you: uid, name, phase, your access, engine, who each runs as, its address, who it is shared with.

    One table, yours first: the access is owner, or shared by its owner and at
    which level (update, execute or view). Other accounts' public agents, the
    demos among them, are not listed. Who one runs as is
    billed for it, and its policies apply. The phase is the
    Operator's: draft (never launched), starting, running, pausing, paused,
    resuming or failed. Every stop is a pause: a paused agent resumes its
    runtime, or is launched again when it has none. Under the table, why an
    agent waits, is paused with no runtime, or failed. With --phase, one
    phase only: draft, running, paused or failed.
    """
    said = str(phase or "").strip().lower()
    if said and said not in AGENT_PHASES:
        _refuse(f"An agent's phase is one of {', '.join(AGENT_PHASES)}.")
        return
    try:
        client = _make_client(token=token, iam_url=iam_url, runtimes_url=runtimes_url)
        agents = client.list_agents(phase=said or None)
    except AgentRefusedError as refused:
        _refuse(f"Your agents could not be listed: {refused.reason}")
        return
    listed = listed_agents(agents)
    deployed, people = _where_and_who(client, listed) if listed else ({}, None)
    rows = [
        row_of(agent, deployed.get(str(agent.get("uid") or "")), people)
        for agent in listed
    ]
    if as_json:
        _print_json({"agents": rows})
        return
    if not rows:
        console.print(
            f"No agent of yours or shared with you is {said}."
            if said
            else "No agent of yours or shared with you on Datalayer.",
            markup=False,
        )
        return
    print_rows(rows)


#: The kinds `agent limits` says, in order.
LIMIT_KINDS = ("drafts", "running", "paused")


def limits_command(
    as_json: bool = _json_option("the limits"),
    token: Optional[str] = _API_KEY,
    iam_url: Optional[str] = _IAM_URL,
    runtimes_url: Optional[str] = _RUNTIMES_URL,
) -> None:
    """Show how many agents you hold as drafts, running and paused, against each limit.

    Counted by the Operator: a limit reached refuses one more of that kind
    (a draft, a launch, a pause) with its sentence, said under the table.
    """
    try:
        client = _make_client(token=token, iam_url=iam_url, runtimes_url=runtimes_url)
        limits = client.agent_limits()
    except AgentRefusedError as refused:
        _refuse(f"Your agent limits could not be read: {refused.reason}")
        return
    if as_json:
        _print_json({"limits": limits})
        return
    kinds = [kind for kind in LIMIT_KINDS if kind in limits] + sorted(
        kind for kind in limits if kind not in LIMIT_KINDS
    )
    cells = [
        (
            kind,
            str(limits[kind].get("count", "")),
            str(limits[kind].get("max", "")),
            "yes" if limits[kind].get("reached") else "no",
        )
        for kind in kinds
    ]
    for line in _markdown_table(("Agents", "Count", "Max", "Reached"), cells):
        console.print(line, markup=False, highlight=False)
    for kind in kinds:
        if limits[kind].get("reached") and limits[kind].get("message"):
            console.print(limits[kind]["message"], markup=False, highlight=False)


def to_remove(
    agents: List[Dict[str, Any]], named: List[str], phase: Optional[str]
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """The caller's own agents to delete, and the names said that are none of them.

    By uid (any case), or every agent of ``phase``: never one shared with the
    caller, nor a demo.
    """
    mine = own_agents(agents)
    if phase:
        return [a for a in mine if str(a.get("phase") or "") == phase], []
    by_uid = {str(a.get("uid") or "").upper(): a for a in mine}
    chosen: List[Dict[str, Any]] = []
    unknown: List[str] = []
    for said in named:
        agent = by_uid.get(said.strip().upper())
        if agent is None:
            unknown.append(said)
        elif agent not in chosen:
            chosen.append(agent)
    return chosen, unknown


def remove_agents_command(
    agents: List[str] = typer.Argument(
        None, help="The agents to delete, by uid (`agent ls` lists them)."
    ),
    phase: Optional[str] = typer.Option(
        None,
        "--phase",
        help="Every agent of yours in this phase instead: draft, running, paused or failed.",
    ),
    yes: bool = typer.Option(
        False, "--yes", "-y", help="Delete without asking: there is no undo."
    ),
    token: Optional[str] = _API_KEY,
    iam_url: Optional[str] = _IAM_URL,
    runtimes_url: Optional[str] = _RUNTIMES_URL,
) -> None:
    """Delete agents of yours, as the Studio's Delete: their runtimes end, their definition goes.

    By uid, or every agent of one phase with --phase (``agent rm --phase
    draft`` removes your drafts). Yours only: an agent shared with you, or a
    demo, is never deleted. Asks once for all of them, unless --yes.

    A uid that names no agent any more while deployments of yours still name
    it (a delete whose answer was lost) takes those deployments down, which
    frees the address they hold.
    """
    said = str(phase or "").strip().lower()
    if said and said not in AGENT_PHASES:
        _refuse(f"An agent's phase is one of {', '.join(AGENT_PHASES)}.")
        return
    named = list(agents or [])
    if bool(said) == bool(named):
        _refuse("Name the agents by uid, or give --phase: one or the other.")
        return
    try:
        client = _make_client(token=token, iam_url=iam_url, runtimes_url=runtimes_url)
        listed = client.list_agents(phase=said or None)
        chosen, unknown = to_remove(listed, named, said or None)
    except AgentRefusedError as refused:
        _refuse(f"Your agents could not be listed: {refused.reason}")
        return
    # A uid that names no agent any more, and deployments of yours that still
    # name it: what a deleted agent left behind (its address still held). The
    # delete is asked again, which takes them down.
    left = left_behind(client, unknown, listed) if unknown else {}
    unknown = [uid for uid in unknown if uid not in left]
    chosen += [
        {
            "uid": uid,
            "name": "a deleted agent's deployment"
            + ("s" if len(found) > 1 else "")
            + " "
            + ", ".join(str(one.get("slug") or one.get("uid")) for one in found),
            "phase": "deleted",
            "left_behind": True,
        }
        for uid, found in left.items()
    ]
    if unknown:
        _refuse(
            f"None of your agents has the uid {', '.join(unknown)}: `agent ls` lists them."
        )
        return
    if not chosen:
        console.print(f"No agent of yours is {said}.", markup=False)
        return
    for agent in chosen:
        console.print(
            f"  {agent.get('uid')}  {agent.get('name') or ''}  ({agent.get('phase') or ''})",
            markup=False,
            highlight=False,
        )
    if not yes and not typer.confirm(
        f"Delete these {len(chosen)} agent(s)? There is no undo.", default=False
    ):
        raise typer.Exit(1)
    failed = 0
    for agent in chosen:
        uid = str(agent.get("uid") or "")
        try:
            client.delete_agent(uid)
        except AgentRefusedError as refused:
            if agent.get("left_behind"):
                failed += 1
                _say(
                    f"What agent {uid} left behind could not be taken down: {_reason_of(refused)}"
                )
                continue
            # A delete Runtimes did not confirm may have been done all the
            # same (the Operator went on after Runtimes stopped waiting):
            # read once, and say what is true now.
            if _gone(client, uid):
                console.print(
                    f"Deleted {agent.get('name') or uid} ({uid}); Runtimes did "
                    f"not confirm it ({_reason_of(refused)}).",
                    markup=False,
                    highlight=False,
                )
                continue
            failed += 1
            _say(f"{uid} could not be deleted: {_reason_of(refused)}")
            continue
        console.print(
            f"Took down {agent['name']} ({uid}): its address is free."
            if agent.get("left_behind")
            else f"Deleted {agent.get('name') or uid} ({uid}).",
            markup=False,
            highlight=False,
        )
    if failed:
        raise typer.Exit(1)


def left_behind(
    client: Any, uids: List[str], agents: List[Dict[str, Any]]
) -> Dict[str, List[Dict[str, Any]]]:
    """The deployments of yours that name an agent that is no more, by that
    agent's uid: what a delete whose answer was lost left behind. Only for a
    uid that names no agent you see (yours or shared with you); one read of
    your deployments, made only when a uid named none of your agents. Empty
    when they cannot be read.
    """
    seen = {str(agent.get("uid") or "").upper() for agent in agents}
    wanted = [uid for uid in uids if uid.upper() not in seen]
    if not wanted:
        return {}
    try:
        records = _hosted_by(client).records()
    except Exception:  # noqa: BLE001 - unread: the uid is said to name no agent
        return {}
    found: Dict[str, List[Dict[str, Any]]] = {}
    for record in records:
        named = str(record.get("agent_uid") or "").upper()
        for uid in wanted:
            if uid.upper() == named:
                found.setdefault(uid, []).append(dict(record))
    return found


def _reason_of(refused: Any) -> str:
    """Why a call was refused, in the service's words; said plainly when it gave none."""
    reason = " ".join(str(getattr(refused, "reason", "") or "").split())
    if not reason or reason.endswith(":"):
        return f"{reason} no reason was given".strip()
    return reason


def _gone(client: Any, uid: str) -> bool:
    """Whether an agent is no longer among the caller's: one read. False when it could not be read."""
    try:
        return all(str(agent.get("uid") or "") != uid for agent in client.list_agents())
    except AgentRefusedError:
        return False


def _where_and_who(
    client: Any, agents: List[Dict[str, Any]]
) -> Tuple[Dict[str, Dict[str, Any]], Optional[People]]:
    """Each agent's hosted deployment by its uid, and who the caller knows by name.

    What could not be read is said on standard error, and the list goes on
    without it: addresses left out, principals named by their uids.
    """
    import httpx

    from agent_runtimes.agents.deployments import DeployRefused

    hosted = _hosted_by(client)
    deployed: Dict[str, Dict[str, Any]] = {}
    people: Optional[People] = None
    try:
        for one in hosted.records():
            if one.get("target") == "hosted":
                deployed.setdefault(str(one.get("agent_uid") or ""), one)
    except (DeployRefused, httpx.HTTPError) as refused:
        _say(
            f"Their addresses are left out, and an agent that waits is said starting. {refused}"
        )
    if any(principals_of(agent.get("sharing") or {}) for agent in agents):
        try:
            people = read_people(hosted.http, client.urls.iam_url)
        except (HostedRefused, httpx.HTTPError) as refused:
            _say(f"Who they are shared with is said by uid. {refused}")
    return deployed, people


def _found(hosted: Any, agent: str) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
    """The agent ``agent`` names and its hosted deployment, when it has one.

    Raises
    ------
    HostedRefused
        When a slug or an address is not one of the caller's agents.
    """
    from agent_runtimes.utils.ulid import is_ulid

    said = agent.strip()
    records = [d for d in hosted.records() if d.get("target") == "hosted"]
    if is_ulid(said.upper()):
        uid = said.upper()
        deployment = next((d for d in records if d.get("agent_uid") == uid), None)
    else:
        slug = slug_of_address(said) if "://" in said else said
        deployment = next((d for d in records if d.get("slug") == slug), None)
        if deployment is None:
            raise HostedRefused(
                f"None of your agents is deployed at “{said}”: `agent ls` lists them,"
                " and names one shared with you by its uid."
            )
        uid = str(deployment.get("agent_uid") or "")
    return dict(hosted.app(uid).view), deployment


def always_on_says(always_on: bool, spend_limit: Any, record: Any) -> str:
    """What `agent get` says of an always-on agent: its limit a day, and, when
    its record does not say it runs, its state and why (an agent that spent
    its limit is ``waiting``, while its phase still says ``starting``).

    Parameters
    ----------
    always_on : bool
        Whether the agent is always-on.
    spend_limit : float or None
        The most it may spend in a day, in credits.
    record : dict or None
        Its deployment's always-on record: ``{state, why, …}``.

    Returns
    -------
    str
        ``no``, or ``yes, at most 50.0 credits a day (waiting: It has spent …)``.
    """
    if not always_on:
        return "no"
    said = f"yes, at most {spend_limit} credits a day"
    kept = record if isinstance(record, dict) else {}
    state = str(kept.get("state") or "").strip()
    why = " ".join(str(kept.get("why") or "").split())
    if state and state != "running":
        said += f" ({state}{': ' + why if why else ''})"
    return said


def spent_says(now_on: Mapping[str, Any]) -> str:
    """What `agent get` says an always-on agent spent today.

    Parameters
    ----------
    now_on : dict
        What ai-agents answers of an always-on deployment: ``spent_today``
        (credits) and ``spend_counted_from`` (seconds; the moment its owner
        lowered its limit today, ``None`` otherwise).

    Returns
    -------
    str
        ``12.34 credits``, or ``2.10 credits since 14:05 UTC`` when its spend
        counts from a moment of the day.
    """
    from datetime import datetime, timezone

    said = f"{float(now_on.get('spent_today') or 0.0):.2f} credits"
    since = now_on.get("spend_counted_from")
    if since:
        at = datetime.fromtimestamp(float(since), tz=timezone.utc)
        said += f" since {at:%H:%M} UTC"
    return said


def get_agent_command(
    agent: str = typer.Argument(
        ..., help="The agent: its uid, its slug, or its address."
    ),
    as_json: bool = _json_option("the agent"),
    token: Optional[str] = _API_KEY,
    iam_url: Optional[str] = _IAM_URL,
    runtimes_url: Optional[str] = _RUNTIMES_URL,
) -> None:
    """Show one agent, yours or shared with you: your access, who it runs as, its addresses, who it is shared with.

    One shared with you is named by its uid, and shows what its owner lets you see.
    """
    import httpx

    from agent_runtimes.agents.deployments import DeployRefused

    try:
        client = _make_client(token=token, iam_url=iam_url, runtimes_url=runtimes_url)
        hosted = _hosted_by(client)
        view, deployment = _found(hosted, agent)
        people = read_people(hosted.http, client.urls.iam_url)
        deployed = deployment or {}
        # What it spent today is read for an always-on agent of the caller's alone: one call.
        now_on = (
            hosted.always_on(str(deployed["uid"]))
            if deployed.get("always_on") and view.get("access") in (None, "", "owner")
            else {}
        )
    except (DeployRefused, HostedRefused, httpx.HTTPError, ValueError) as refused:
        _refuse(refused)
        return
    row = {
        **row_of(view, deployment, people),
        "deployment_uid": str(deployed.get("uid") or ""),
        "version": deployed.get("version"),
        "state": str(deployed.get("state") or ""),
        "spend_limit": deployed.get("spend_limit"),
        # What its always-on record says now, and why when it does not run.
        "always_on_state": str(
            (deployed.get("always_on_record") or {}).get("state") or ""
        ),
        "always_on_why": str((deployed.get("always_on_record") or {}).get("why") or ""),
        "spent_today": now_on.get("spent_today"),
        "spend_counted_from": now_on.get("spend_counted_from"),
        "addresses": addresses_of(deployed["slug"])
        if deployed.get("addresses")
        else {},
    }
    if as_json:
        _print_json(row)
        return
    lines = [
        ("Agent", f"{row['name']} ({row['uid']})"),
        ("Phase", row["phase"] + (f": {row['reason']}" if row["reason"] else "")),
        ("Access", access_says(row)),
        ("Run as", entity_says(row["runs_as"])),
        ("Shared with", row["shared_with"]),
    ]
    if row["access"] not in ("", "owner"):
        # Its deployment is its owner's: what it does not show is left out, not said empty.
        lines = [(label, value) for label, value in lines if value]
    elif deployment:
        lines += [
            ("Deployed", f"version {row['version']}, {row['state']}"),
            (
                "Always on",
                always_on_says(
                    bool(row["always_on"]),
                    row["spend_limit"],
                    deployed.get("always_on_record"),
                ),
            ),
            *([("Spent today", spent_says(now_on))] if now_on else []),
            ("Page", _address(row["slug"], False)),
            *((kind, url) for kind, url in row["addresses"].items()),
        ]
    else:
        lines.append(("Deployed", f"no: agent specs deploy {row['uid']} --slug <slug>"))
    for label, value in lines:
        console.print(f"{label + ':':<13}{value}", markup=False, highlight=False)


def share_command(
    agent: str = typer.Argument(
        ..., help="The agent: its uid, its slug, or its address."
    ),
    team: List[str] = typer.Option(
        [], "--team", "-t", help="A team of yours, by uid or handle. Repeatable."
    ),
    organization: List[str] = typer.Option(
        [],
        "--organization",
        "-o",
        help="An organization of yours, by uid or handle. Repeatable.",
    ),
    user: List[str] = typer.Option(
        [], "--user", "-u", help="A person, by uid or handle. Repeatable."
    ),
    level: str = typer.Option(
        "execute",
        "--level",
        "-l",
        help="What they may do: view (open its page), execute (talk to it) or update.",
    ),
    remove: bool = typer.Option(
        False, "--remove", help="Share it with them no more, at any level."
    ),
    show: bool = typer.Option(
        False, "--show", help="Show who it is shared with, and change nothing."
    ),
    as_json: bool = _json_option("who it is shared with"),
    token: Optional[str] = _API_KEY,
    iam_url: Optional[str] = _IAM_URL,
    runtimes_url: Optional[str] = _RUNTIMES_URL,
) -> None:
    """Share a deployed agent with a team, an organization or a person.

    Yours alone to say, and private until you do. Naming nobody shows who it
    is shared with. They reach it while it runs: an always-on agent always.
    Each is at one level: naming them again moves them. Open to everyone is
    said when it is deployed (--visibility public).
    """
    import httpx

    from agent_runtimes.agents.deployments import DeployRefused

    asked = [("team", t) for t in team]
    asked += [("organization", o) for o in organization]
    asked += [("user", u) for u in user]
    if level not in LEVELS:
        _refuse(f"--level is view, execute or update, not {level!r}.")
        return
    if show and (asked or remove):
        _refuse("--show changes nothing: say it alone.")
        return
    if remove and not asked:
        _refuse("Say who it is shared with no more: --team, --organization or --user.")
        return
    try:
        client = _make_client(token=token, iam_url=iam_url, runtimes_url=runtimes_url)
        hosted = _hosted_by(client)
        view, deployment = _found(hosted, agent)
        if str(view.get("access") or "") not in ("", "owner"):
            owner = str(view.get("owner_handle") or "")
            raise HostedRefused(
                f"{view.get('name')} is shared with you"
                + (f" by @{owner}" if owner else "")
                + ": only its owner says who it is shared with."
            )
        if deployment is None:
            raise HostedRefused(
                f"{view.get('name')} is at no address yet: `agent specs deploy {view.get('uid')} "
                "--slug <slug>` first, then share it."
            )
        iam = client.urls.iam_url
        people = read_people(hosted.http, iam)
        kept = hosted.sharing(deployment["uid"])
        if asked:
            named = [
                (kind, _principal(hosted.http, iam, people, kind, who, kept, remove))
                for kind, who in asked
            ]
            said = shared_with(kept["sharing"], level, named, remove=remove)
            kept = hosted.sharing(deployment["uid"], said)
    except (DeployRefused, HostedRefused, httpx.HTTPError, ValueError) as refused:
        _refuse(refused)
        return
    sharing = kept.get("sharing") or {}
    if as_json:
        _print_json(
            {
                "agent_uid": view.get("uid"),
                "deployment_uid": deployment["uid"],
                "slug": deployment.get("slug"),
                "audience": kept.get("audience"),
                "running": bool(kept.get("running")),
                "sharing": sharing,
            }
        )
        return
    console.print(
        f"{view.get('name')} is shared with: {sharing_says(sharing, people)}.",
        markup=False,
        highlight=False,
    )
    if principals_of(sharing) and not kept.get("running"):
        console.print(
            "It is not running now: they reach it while it runs.", markup=False
        )


def run_as_command(
    agent: str = typer.Argument(
        ..., help="The agent: its uid, its slug, or its address."
    ),
    who: str = typer.Argument(
        ...,
        metavar="ACCOUNT",
        help="@me, or an organization's or a team's handle you are a member of "
        "(organization:<handle> or team:<handle> when both are named so).",
    ),
    as_json: bool = _json_option("the account it is moved to"),
    token: Optional[str] = _API_KEY,
    iam_url: Optional[str] = _IAM_URL,
    runtimes_url: Optional[str] = _RUNTIMES_URL,
) -> None:
    """Run an agent of yours as another account: yours, an organization or a team.

    It is billed to that account and held to its policies. What runs now goes
    on as it is: the change applies at its next launch or resume (`agent
    runtimes pause`, then `agent runtimes resume`, on its runtime). Its
    sessions and conversations stay. Who it is shared with has to hold within
    that account: change its sharing first (`agent share`) when it names a
    team or an organization of another. `agent specs create` and `agent specs
    deploy` take --run-as for a new agent, and `agent --run-as` for a launch.
    """
    import httpx

    from agent_runtimes.agents.deployments import DeployRefused
    from agent_runtimes.agents.hosted import run_as

    try:
        client = _make_client(token=token, iam_url=iam_url, runtimes_url=runtimes_url)
        hosted = _hosted_by(client)
        view, _ = _found(hosted, agent)
        if str(view.get("access") or "") not in ("", "owner"):
            raise HostedRefused(
                f"{view.get('name')} is shared with you: only its owner says whom it runs as."
            )
        entity = run_as(who, read_people(hosted.http, client.urls.iam_url))
        uid = str(view.get("uid") or "")
        kept = client.set_billing_entity(uid, entity)
    except (
        DeployRefused,
        HostedRefused,
        AgentRefusedError,
        httpx.HTTPError,
        ValueError,
    ) as refused:
        _refuse(getattr(refused, "reason", None) or refused)
        return
    if as_json:
        _print_json({"agent_uid": uid, "runs_as": kept})
        return
    running = [
        str(r.get("runtime_uid") or "")
        for r in view.get("runtimes") or []
        if r.get("phase") == "running" and r.get("runtime_uid")
    ]
    now = (
        f": `agent runtimes pause {running[0]}`, then `agent runtimes resume {running[0]}`, applies it now."
        if running
        else "."
    )
    console.print(
        f"{view.get('name')} runs as {entity_says(kept)} from its next launch or resume{now}",
        markup=False,
        highlight=False,
    )


def _principal(
    http: Any,
    iam_url: str,
    people: People,
    kind: str,
    who: str,
    kept: Mapping[str, Any],
    remove: bool,
) -> str:
    """The uid of who an agent is shared with, or no more with."""
    said = who.strip().lstrip("@")
    if remove and any(
        uid == said for _, held, uid in principals_of(kept["sharing"]) if held == kind
    ):
        # Named by the uid it is shared under: a team left since is one of nobody's memberships.
        return said
    if kind != "user":
        return str(people.member(kind, said)["uid"])
    return _user_uid(http, iam_url, said)


def _user_uid(http: Any, iam_url: str, said: str) -> str:
    """The uid of a person on Datalayer, by their uid or handle."""
    from urllib.parse import quote

    for path in (f"by-uid/{quote(said, safe='')}", quote(said, safe="")):
        answered = http.get(f"{iam_url.rstrip('/')}/api/iam/v1/users/public/{path}")
        if answered.status_code in (404, 422):
            continue
        if answered.status_code >= 300:
            raise HostedRefused(
                f"IAM did not say who {said} is ({answered.status_code})."
            )
        profile = answered.json().get("profile") or {}
        if profile.get("uid"):
            return str(profile["uid"])
    raise HostedRefused(f"Nobody on Datalayer is “{said}”.")
