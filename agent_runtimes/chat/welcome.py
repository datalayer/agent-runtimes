# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The welcome, drawn before anything heavy is imported.

`agent` imports pydantic-ai, the transports, the Datalayer client and every
command group before it can run a command: seconds. The welcome panel needs
none of that — rich, the key on this machine and the name of whoever it is —
so `agent` draws it first (``agent_runtimes.main``), then imports the rest.

Nothing here calls the network before the panel is drawn: the name is the one
remembered from the last start (``~/.datalayer/agent-runtimes/welcome.json``,
for the key it was looked up with), looked up again after the panel for the
next start. Without a remembered name the start draws the panel the long way
(``CliTux.show_welcome``), which looks it up, as it always did.
"""

from __future__ import annotations

import getpass
import hashlib
import json
import os
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

if TYPE_CHECKING:
    from agent_teams.mentions.contract import Mentionable

#: Whether the panel was drawn in this process, here or by ``CliTux``.
drawn = False

#: The pulse under the panel while the command line is imported (`wait_under`),
#: stopped by whatever prints next (`stop_waiting`).
_waiting: Any = None

#: The environment variables a Datalayer key is read from, in the client's
#: order (``agent_runtimes.agent.launch.KEY_ENVIRONMENT``).
KEY_ENVIRONMENT = (
    "DATALAYER_API_KEY",
    "TEST_DATALAYER_API_KEY",
    "DATALAYER_EXTERNAL_TOKEN",
)

#: The IAM a sign-in is kept for when neither the environment nor
#: ``~/.datalayer/url.json`` names one (datalayer_core's default).
DEFAULT_IAM_URL = "https://core1.datalayer.run"


def remembered_path() -> Path:
    """Where the name greeted at the last start is kept."""
    return Path.home() / ".datalayer" / "agent-runtimes" / "welcome.json"


def iam_url() -> str:
    """The IAM the client signs in with, as ``DatalayerURLs.from_environment``
    resolves it: the environment, ``~/.datalayer/url.json``, the default.
    Read without importing datalayer_core (a second, with pydantic-ai).
    """
    named = os.environ.get("DATALAYER_IAM_URL")
    if not named:
        try:
            config = json.loads(
                (Path.home() / ".datalayer" / "url.json").read_text(encoding="utf-8")
            )
            named = config.get("iam_url") if isinstance(config, dict) else None
        except Exception:  # noqa: BLE001 - no config: the default
            named = None
    return str(named or DEFAULT_IAM_URL).rstrip("/")


def key() -> Optional[str]:
    """The key the Datalayer client would use, as it finds it: the
    environment, then the one kept by `datalayer sign in`. Nothing is called.
    """
    for name in KEY_ENVIRONMENT:
        if os.environ.get(name):
            return os.environ[name]
    try:
        import keyring

        return keyring.get_password(iam_url(), "access_token") or None
    except Exception:  # noqa: BLE001 - no keyring: not signed in
        return None


def _fingerprint(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()[:16]


def remembered_name(token: str) -> Optional[str]:
    """The name greeted at the last start, when it was looked up with this key."""
    try:
        kept = json.loads(remembered_path().read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - nothing remembered
        return None
    if not isinstance(kept, dict) or kept.get("key") != _fingerprint(token):
        return None
    name = kept.get("name")
    return name if isinstance(name, str) and name.strip() else None


def remember_name(token: str, name: str) -> None:
    """Keep the name for the next start; a file that cannot be written is let go."""
    try:
        path = remembered_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"key": _fingerprint(token), "name": name}), encoding="utf-8"
        )
    except Exception:  # noqa: BLE001 - the next start looks it up again
        pass


def look_up_name(timeout: float = 1.5) -> Optional[str]:
    """The signed-in person's display name, asked of IAM, time-bounded."""
    import concurrent.futures

    def _lookup() -> Optional[str]:
        try:
            from datalayer_core.client.client import DatalayerClient
            from datalayer_core.utils.handles import format_display_name

            profile = DatalayerClient()._get_profile()
            if not isinstance(profile, dict):
                return None
            user = profile.get("profile")
            if not isinstance(user, dict):
                user = profile
            name = format_display_name(
                user.get("first_name_t") or user.get("first_name"),
                user.get("last_name_t") or user.get("last_name"),
                user.get("handle_s") or user.get("handle"),
            )
            return name if name and name != "unknown" else None
        except Exception:
            return None

    executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    try:
        return executor.submit(_lookup).result(timeout=timeout)
    except Exception:
        return None
    finally:
        executor.shutdown(wait=False)


def refresh_name_later(token: str) -> None:
    """Look the name up again behind the start, for the next one."""

    def refresh() -> None:
        name = look_up_name(timeout=10.0)
        if name:
            remember_name(token, name)

    threading.Thread(target=refresh, daemon=True, name="welcome-name").start()


#: Said under the welcome to a reader signed out.
SIGN_IN_NOTE = (
    "Run `datalayer sign in` to authenticate; until then, agents run on this machine."
)


def welcome_lines(signed_in: bool, display_name: str) -> list[str]:
    """Who the terminal greets: by name when signed in. Signed out, the
    greeting alone: how to sign in is said under it (`SIGN_IN_NOTE`).
    """
    if not signed_in:
        return ["Welcome!"]
    return [f"Welcome back {display_name}!"]


def short_cwd() -> str:
    """The working directory, under ``~`` when it is in the home folder."""
    cwd = Path.cwd()
    try:
        return f"~/{cwd.relative_to(Path.home())}"
    except ValueError:
        return str(cwd)


def truncate_middle(text: str, max_len: int) -> str:
    """Truncate ``text`` to ``max_len`` chars, keeping both ends."""
    if max_len <= 1 or len(text) <= max_len:
        return text
    keep = max_len - 1  # room for the ellipsis
    head = (keep + 1) // 2
    tail = keep - head
    return f"{text[:head]}…{text[-tail:]}" if tail else f"{text[:keep]}…"


#: The slash commands named under the welcome, with what each does.
TIPS = (
    ("/context", "context usage"),
    ("/status", "connection"),
    ("/clear", "start fresh"),
    ("/exit", "leave"),
)


def resuming_of(arguments: list[str]) -> str:
    """What `agent` was asked to go on with: the word after ``--connect``
    or ``--resume`` (a session's address, or an agent's ULID), or ``""``
    when it starts anew or opens the picker.
    """
    for index, word in enumerate(arguments):
        if word in ("--connect", "--resume") and index + 1 < len(arguments):
            return arguments[index + 1].strip()
        if word.startswith(("--connect=", "--resume=")):
            return word.split("=", 1)[1].strip()
    return ""


def resumes(arguments: list[str]) -> bool:
    """Whether `agent` was asked to resume a paused session (``--resume``)
    and not to connect to one that runs (``--connect``).
    """
    return any(word == "--resume" or word.startswith("--resume=") for word in arguments)


def _tail(uid: str, keep: int = 6) -> str:
    """The end of a ULID, enough to tell it from its neighbours."""
    return uid if len(uid) <= keep else f"…{uid[-keep:]}"


def resuming_words(resuming: str, paused: bool = False) -> tuple[str, str]:
    """What going on with ``resuming`` is called, and which: a session of an
    agent for an address (``<agent>:<session>``), connected to when it runs
    and resumed when it is ``paused``; a new session on an agent for
    an agent's ULID alone. The ULIDs are shortened to their ends: the whole
    address is on the line above, in the command.
    """
    agent, _, session = resuming.partition(":")
    if session:
        return (
            "Resuming" if paused else "Connecting",
            f"session {_tail(session)} of agent {_tail(agent)}",
        )
    return "Opening", f"a new session on agent {_tail(agent)}"


def session_card(row: Any, now: Any = None) -> list[tuple[str, str]]:
    """The session gone on with, once it is read, as the parts of one line and
    each part's weight (``title``, ``state``, ``detail``): its title, whether it
    is open or paused, its mode, its age, its turns, its agent, where it runs.
    """
    from agent_runtimes.agent.session_table import age

    name = " ".join(str(getattr(row, "name", "") or "").split()) or "Unnamed session"
    parts: list[tuple[str, str]] = [(name, "title")]
    state = str(getattr(row, "state", "") or "")
    if state:
        parts.append((state, "state"))
    mode = str(getattr(row, "mode", "") or "")
    if mode:
        # What an invited agent reads there: said as the session is connected.
        parts.append((f"{mode} mode", "detail"))
    old = age(str(getattr(row, "started_at", "") or ""), now)
    if old:
        parts.append((old, "detail"))
    turns = int(getattr(row, "turns", 0) or 0)
    if turns:
        parts.append((f"{turns} turn{'s' if turns != 1 else ''}", "detail"))
    agent = str(getattr(row, "agentspec_name", "") or getattr(row, "agent", "") or "")
    if agent:
        parts.append((agent, "detail"))
    where = {"cloud": "on Datalayer", "local": "on this machine"}.get(
        str(getattr(row, "where", "") or "")
    )
    if where:
        parts.append((where, "detail"))
    return parts


def say_session(console: Any, row: Any) -> None:
    """Say the session gone on with under the welcome, on one line: its title
    in ink, its state in the accent, the rest muted, cut at the terminal's width.
    """
    from rich.padding import Padding
    from rich.style import Style
    from rich.text import Text

    styles = {
        "title": Style(color="white", bold=True),
        "state": Style(color="rgb(46,204,113)"),
        "detail": Style(color="rgb(89,89,92)"),
    }
    line = Text(no_wrap=True, overflow="ellipsis")
    line.append("● ", style=styles["state"])
    for index, (said, weight) in enumerate(session_card(row)):
        if index:
            line.append(" · ", style=styles["detail"])
        line.append(said, style=styles[weight])
    console.print(Padding(line, (0, 0, 0, 2)))
    console.print()


class SessionRoster:
    """Who is in a session, people and agents, for the head of its chat.

    Fed by what the session's ui socket says (`sessions.said.listen`): who
    is connected (its presence), each message's author, the agents at work
    on a mention, the messages to agents that wait for somebody; and by the
    agents one may mention, read once. Nothing is asked of the network here.

    Parameters
    ----------
    me : str
        The reader's uid: said as ``(you)``.
    """

    def __init__(self, me: str = "") -> None:
        self.me = me
        #: Who is connected now, as the socket last said (`SessionPresence.people`).
        self.people: list[dict[str, Any]] = []
        #: Who wrote in the session while it was read, by uid.
        self.authors: dict[str, dict[str, Any]] = {}
        #: The agents at work on a mention now, by uid (`AgentWorking`).
        self.working: dict[str, dict[str, Any]] = {}
        #: The agents one may mention (`Mentionable`).
        self.mentionable: list[Mentionable] = []
        #: The messages to agents that wait for somebody now, by task: each
        #: as the socket last told it (`mcp.displays.task_told`).
        self.waiting: dict[str, dict[str, Any]] = {}

    def heard(self, body: Any) -> None:
        """Keep what one of `listen`'s bodies says of who is in the session.

        Parameters
        ----------
        body : dict
            ``{presence}``, ``{agent_working, uid}``, ``{mcp_task}``, or
            ``{said, by}``.
        """
        from agent_teams.mentions.contract import WORKING_OP

        from agent_runtimes.sessions.said import PRESENCE_KEY, SAID_KEY, TASK_KEY

        if not isinstance(body, dict):
            return
        if isinstance(body.get(PRESENCE_KEY), list):
            self.people = [one for one in body[PRESENCE_KEY] if isinstance(one, dict)]
        elif WORKING_OP in body:
            working = body[WORKING_OP]
            if isinstance(working, dict) and working.get("uid"):
                self.working[str(working["uid"])] = working
            else:
                self.working.pop(str(body.get("uid") or ""), None)
        elif isinstance(body.get(TASK_KEY), dict):
            # A message to an agent that waits is kept, its latest word; one
            # that goes on or ended leaves.
            task = body[TASK_KEY]
            waits = (
                bool(str(task.get("waits_for") or "").strip())
                or task.get("status") == "input_required"
            )
            if task.get("to") and waits:
                self.waiting[str(task.get("task_id") or "")] = task
            else:
                self.waiting.pop(str(task.get("task_id") or ""), None)
        elif isinstance(body.get(SAID_KEY), dict):
            self.saw(body[SAID_KEY].get("author"))

    def saw(self, author: Any) -> None:
        """Keep a message's author among who is in the session.

        Parameters
        ----------
        author : dict or None
            The message's author (`sessions.authors`, `AgentAuthor`).
        """
        if isinstance(author, dict) and author.get("uid"):
            self.authors[str(author["uid"])] = author

    def members(self) -> list[dict[str, Any]]:
        """Who is in the session: the people, then the agents, each once.

        Returns
        -------
        list of dict
            ``{uid, said, agent, present, working, you}``: those connected
            or at work are present; who wrote in it and has gone is not.
        """
        from agent_teams.mentions.contract import AGENT

        from agent_runtimes.sessions.presence import who_of
        from agent_runtimes.sessions.said import agent_lead, lead_of

        people: dict[str, dict[str, Any]] = {}
        agents: dict[str, dict[str, Any]] = {}

        def add(uid: str, said: str, agent: bool, present: bool) -> None:
            into = agents if agent else people
            known = into.get(uid)
            if known is None:
                into[uid] = {
                    "uid": uid,
                    "said": said,
                    "agent": agent,
                    "present": present,
                    "working": uid in self.working,
                    "you": bool(self.me) and uid == self.me,
                }
            elif present:
                known["present"] = True

        for one in self.people:
            uid = str(one.get("uid") or "")
            if one.get("kind") == AGENT:
                add(uid, agent_lead({**one, "kind": AGENT}), True, True)
            elif uid:
                add(uid, who_of(one), False, True)
        for uid, working in self.working.items():
            add(uid, agent_lead({**working, "kind": AGENT}), True, True)
        for uid, author in self.authors.items():
            if author.get("kind") == AGENT:
                add(uid, agent_lead(author), True, False)
            else:
                add(uid, lead_of(author), False, False)
        return [*people.values(), *agents.values()]

    def agent_named(self, uid: str) -> str:
        """An agent of the session as it is named: ``@researcher``.

        Parameters
        ----------
        uid : str
            The agent's uid.

        Returns
        -------
        str
            Its mention, as one types it; else its name as the session told
            it (at work, or an author); else its uid.
        """
        from agent_teams.mentions.contract import AGENT

        from agent_runtimes.sessions.said import agent_lead

        from .mentions import mention_of

        uid = str(uid).upper()
        for agent in self.mentionable:
            if str(agent.get("agent_uid") or "").upper() == uid:
                return mention_of(agent)
        for known in (self.working, self.authors):
            for held, told in known.items():
                if held.upper() == uid:
                    return agent_lead({**told, "kind": AGENT})
        return uid

    def waiting_lines(self, now: Optional[float] = None) -> list[str]:
        """The messages to agents that wait for somebody, a line each.

        Parameters
        ----------
        now : float, optional
            The wall clock, in seconds.

        Returns
        -------
        list of str
            What `commands.session_board.task_line` says of each, as
            `agent sessions request` does, then since when it waits:
            ``@researcher waits for Ann to answer an approval
            (input_required): its time to answer does not run meanwhile.
            For 12m.``
        """
        from agent_runtimes.commands.session_board import task_line
        from agent_runtimes.sessions.presence import since_said

        lines = []
        for task in self.waiting.values():
            line = task_line(
                {"task": "input_required", "waits_for": task.get("waits_for")},
                self.agent_named(str(task.get("to") or "")),
            )
            since = since_said(str(task.get("since") or ""), now)
            if since:
                line += " Since just now." if since == "now" else f" For {since}."
            lines.append(line)
        return lines

    def header(self, plain: bool = False) -> Any:
        """The line at the head of the chat: who is in the session, present ones bright.

        Parameters
        ----------
        plain : bool
            No styling (the ``plain`` output); ``●`` and ``○`` still say who is present.

        Returns
        -------
        rich.text.Text
            ``In this session  ● 🦊 @ada (you) · ○ @carol · ● 🔬 Researcher (agent) working``.
        """
        from rich.style import Style
        from rich.text import Text

        def styled(style: Style) -> Optional[Style]:
            return None if plain else style

        bright = styled(Style(color="white", bold=True))
        accent = styled(Style(color="rgb(46,204,113)"))
        muted = styled(Style(color="rgb(89,89,92)"))
        line = Text(no_wrap=True, overflow="ellipsis")
        line.append("In this session  ", style=muted)
        members = self.members()
        if not members:
            line.append("nobody else yet", style=muted)
        for index, member in enumerate(members):
            if index:
                line.append(" · ", style=muted)
            present = bool(member["present"])
            line.append("● " if present else "○ ", style=accent if present else muted)
            line.append(member["said"], style=bright if present else muted)
            if member["you"]:
                line.append(" (you)", style=muted)
            if member["working"]:
                line.append(" working", style=accent)
        return line

    def mention_hint(self, plain: bool = False, shown: int = 6) -> Any:
        """The agents one may mention, after ``@``; ``None`` for none.

        Parameters
        ----------
        plain : bool
            No styling.
        shown : int
            How many are named; the rest are counted.

        Returns
        -------
        rich.text.Text or None
            ``@ to mention  @researcher @writer +3``.
        """
        if not self.mentionable:
            return None
        from rich.style import Style
        from rich.text import Text

        from .mentions import mention_of

        primary = None if plain else Style(color="rgb(26,188,156)")
        muted = None if plain else Style(color="rgb(89,89,92)")
        line = Text(no_wrap=True, overflow="ellipsis")
        line.append("@ to mention  ", style=muted)
        line.append(
            " ".join(mention_of(agent) for agent in self.mentionable[:shown]),
            style=primary,
        )
        more = len(self.mentionable) - shown
        if more > 0:
            line.append(f" +{more}", style=muted)
        return line

    def say(self, console: Any, plain: bool = False) -> None:
        """Print the head of the chat: who is in the session, and whom ``@`` mentions.

        Parameters
        ----------
        console : rich.console.Console
            Where it is printed.
        plain : bool
            No styling.
        """
        from rich.padding import Padding

        console.print(Padding(self.header(plain), (0, 0, 0, 2)))
        hint = self.mention_hint(plain)
        if hint is not None:
            console.print(Padding(hint, (0, 0, 0, 2)))


def resuming_line(resuming: str, paused: bool = False) -> Any:
    """The line that says what is gone on with (`resuming_words`): the verb in
    the accent, which session of which agent muted.
    """
    from rich.style import Style
    from rich.text import Text

    primary = Style(color="rgb(26,188,156)")
    verb, which = resuming_words(resuming, paused)
    line = Text(no_wrap=True, overflow="ellipsis")
    line.append("↻ ", style=primary)
    line.append(verb, style=primary + Style(bold=True))
    line.append(f" {which}", style=Style(color="rgb(89,89,92)"))
    return line


def draw_gone_on(console: Any, resuming: str = "", paused: bool = False) -> None:
    """Say what is new under a welcome already on the screen, once in this process.

    `agent` drew its welcome, asked its question, and goes on with the pick as
    `agent <arguments> --welcomed` (`commands.sessions._run_loop`): the mark,
    the greeting, the folder and the commands are above, and are not drawn
    again. Only the line saying what is gone on with (``resuming``, the word
    after ``--connect`` or ``--resume``) is new; with nothing resumed,
    nothing is drawn.
    """
    global drawn
    if drawn:
        return
    drawn = True
    if not resuming:
        return
    from rich.padding import Padding

    console.print(Padding(resuming_line(resuming, paused), (0, 0, 0, 2)))
    console.print()


#: The mark's rows: Datalayer's three bars on their feet, lit from the left.
_MARK = (("▄▄", "▄▄▄▄"), ("▄▄▄", "▄▄▄"), ("▄▄▄▄", "▄▄"), ("▀", "    ▀"))


def draw(
    console: Any,
    lines: list[str],
    cwd: str,
    note: str = "",
    resuming: str = "",
    paused: bool = False,
) -> None:
    """Draw the welcome, with no box around it: the mark with, beside it, the
    greeting on its second row and the title on its last; under the mark what Datalayer is
    a thin rule, and the folder; then the slash commands on one line; then ``note`` (how to
    sign in, to a reader signed out).

    Going on with a session (``resuming``, the word after ``--connect`` or
    ``--resume``), the line under the mark says so in place of what Datalayer is, which somebody
    coming back knows: which session, of which agent. Its title, its state and
    its age follow once it is read (`say_session`).
    """
    from rich.padding import Padding
    from rich.style import Style
    from rich.table import Table
    from rich.text import Text

    from .banner import agent_heading

    primary = Style(color="rgb(26,188,156)")
    secondary = Style(color="rgb(22,160,133)")
    accent = Style(color="rgb(46,204,113)")
    muted = Style(color="rgb(89,89,92)")
    white = Style(color="white")

    indent, gap = 2, 3
    mark_width = max(len(lit) + len(shade) for lit, shade in _MARK)
    beside = max(10, console.width - indent - mark_width - gap)

    about = Text(no_wrap=True, overflow="ellipsis")
    about.append("AI agents for teams", style=muted)
    about.append(" · ", style=muted)
    about.append(
        "https://datalayer.ai",
        style=primary + Style(underline=True, link="https://datalayer.ai"),
    )
    # Beside the mark two rows only, a row apart: the greeting, then the title on
    # the mark's last row. What it is and where it runs come under the mark.
    blank = Text("")
    rows = [
        blank,
        Text(
            " ".join(lines),
            style=white + Style(bold=True),
            no_wrap=True,
            overflow="ellipsis",
        ),
        blank,
        Text(
            agent_heading(by=True),
            style=primary + Style(bold=True),
            no_wrap=True,
            overflow="ellipsis",
        ),
    ]
    below = max(10, console.width - indent)
    # The working directory, truncated (keeping both ends) only if it overflows.
    where = Text(truncate_middle(cwd, below), style=muted, no_wrap=True)

    grid = Table.grid(padding=(0, gap, 0, 0), pad_edge=False)
    grid.add_column(
        width=indent + mark_width, min_width=indent + mark_width, no_wrap=True
    )
    grid.add_column(max_width=beside, no_wrap=True, overflow="ellipsis")
    for (lit, shade), row in zip(_MARK, rows):
        mark = Text(" " * indent)
        mark.append(lit, style=accent)
        mark.append(shade, style=secondary)
        grid.add_row(mark, row)

    # The commands on one line when it holds them, each kept whole where it does not.
    pairs = [*TIPS, ("/", "all commands")]
    room = max(20, console.width - indent)
    tips = Text()
    used = 0
    for command, does in pairs:
        width = len(command) + 1 + len(does)
        if used and used + 3 + width > room:
            tips.append("\n")
            used = 0
        elif used:
            tips.append("   ")
            used += 3
        tips.append(command, style=primary)
        tips.append(f" {does}", style=muted)
        used += width

    console.print()
    console.print(grid)
    console.print()
    if resuming:
        about = resuming_line(resuming, paused)
    console.print(Padding(about, (0, 0, 0, indent)))
    # A thin rule between what it is (or what is resumed) and the folder.
    console.print(Padding(Text("─" * room, style=muted), (0, 0, 0, indent)))
    console.print(Padding(where, (0, 0, 0, indent)))
    console.print()
    console.print(Padding(tips, (0, 0, 0, indent)))
    if note:
        console.print(Padding(Text(note, style=muted), (0, 0, 0, indent)))
    console.print()


def wait_under(console: Any) -> None:
    """Spin under the panel while the command line is imported (the session's
    spinner), on a terminal only, gone without a line.
    """
    global _waiting
    if not console.is_terminal or _waiting is not None:
        return
    import atexit

    from .spinners import spinning

    _waiting = spinning("Starting…", console)
    _waiting.start()
    atexit.register(stop_waiting)


def stop_waiting() -> None:
    """Stop the spinner under the panel, if it runs; before anything is printed."""
    global _waiting
    if _waiting is not None:
        waiting, _waiting = _waiting, None
        waiting.stop()


def draw_first(welcomed: bool = False) -> bool:
    """Draw the panel now, before the heavy imports, when nothing has to be
    asked of the network for it; say whether it was drawn.

    ``welcomed`` says the panel is already on the screen, drawn by the `agent`
    this one goes on from (``--welcomed``): only what is new is said
    (`draw_gone_on`), and the name is not looked up again.
    """
    global drawn
    if welcomed:
        import sys

        from rich.console import Console

        console = Console()
        draw_gone_on(console, resuming_of(sys.argv[1:]), resumes(sys.argv[1:]))
        wait_under(console)
        return True
    token = key()
    name: Optional[str] = None
    if token:
        name = remembered_name(token)
        if name is None:
            # Never greeted with this key: the long way looks the name up.
            return False
    import sys

    from rich.console import Console

    console = Console()
    draw(
        console,
        welcome_lines(bool(token), name or getpass.getuser()),
        short_cwd(),
        "" if token else SIGN_IN_NOTE,
        resuming_of(sys.argv[1:]),
        resumes(sys.argv[1:]),
    )
    drawn = True
    wait_under(console)
    if token:
        refresh_name_later(token)
    return True
