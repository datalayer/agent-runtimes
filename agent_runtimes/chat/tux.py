# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Terminal UX (TUX) for the Agent assistant."""

import asyncio
import getpass
import json
import signal
import sys
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from prompt_toolkit import PromptSession
from prompt_toolkit.completion import merge_completers
from prompt_toolkit.cursor_shapes import CursorShape
from prompt_toolkit.formatted_text import HTML
from prompt_toolkit.styles import Style as PTStyle
from reactor.repl import build_completer, build_key_bindings
from rich.console import Console
from rich.style import Style
from rich.text import Text

from agent_runtimes.agent import AgentSession, SessionSync, SlashCommandRegistry
from agent_runtimes.agent.session import SESSION_AGUI_PATH, is_session_agui_url
from agent_runtimes.displays.tool_displays import display_of, render_display

from .banner import (
    TOKENS_DOWN,
    TOKENS_UP,
)
from .commands import SlashCommandSpec, build_registry
from .execution import TuxExecutionGateway
from .markdown_stream import MarkdownStream
from .mentions import MentionCompleter
from .output import (
    MACHINE_OUTPUTS,
    default_output,
    dump_turn,
    output_format,
    turn_record,
)
from .welcome import SessionRoster

# Rich styles matching Datalayer brand
# Brand color reference (from BRAND_MANUAL.md):
# - Green brand #16A085 (dark) - Brand accent, icons, dividers, headings
# - Green accent #1ABC9C (medium) - Icons, charts, highlights on dark surfaces
# - Green text #117A65 - Accessible green for text & buttons
# - Green bright #2ECC71 (light) - Highlights and glow on dark backgrounds
# - Gray #59595C - Supporting text, hints, metadata
#
# For dark terminal backgrounds, use brighter greens (#1ABC9C, #2ECC71) for visibility
STYLE_PRIMARY = Style(
    color="rgb(26,188,156)"
)  # Green accent 0x1ABC9C - primary accent in dark mode
STYLE_SECONDARY = Style(
    color="rgb(22,160,133)"
)  # Green brand 0x16A085 - secondary accent
STYLE_ACCENT = Style(color="rgb(46,204,113)")  # Green bright 0x2ECC71 - highlights
STYLE_MUTED = Style(color="rgb(89,89,92)")  # Gray 0x59595C - supporting text
STYLE_WHITE = Style(color="white")  # Primary text in dark mode
STYLE_ERROR = Style(color="red")  # Error states

#: The slash commands that read nothing from the agent's runtime: they run
#: when a cloud runtime does not answer, and every other one is refused then.
RUNS_WITHOUT_RUNTIME = frozenset(
    {
        "help",
        "exit",
        "cls",
        "about",
        "egg-gif",
        "egg-matrix",
        "status",
        "tools-last",
        # Read and settled at ai-agents, not on the runtime.
        "approvals",
        "approve",
        "reject",
        # Read at ai-agents and IAM, not on the runtime.
        "collaborators",
        "channels",
        "policy",
        # How this terminal writes the answers.
        "output",
    }
)

#: What the prompt answers when the chat takes it back to go on with an
#: approved call (`CliTux._free_the_prompt`): no line a person can type.
GO_ON_LINE = "\x00go-on"

#: What the chat sends, in the person's own session, to go on with their own
#: held call once it is approved: the runtime makes the call at the start of
#: that turn, and tells the model what happened (`mcp.held_calls.resume`).
GO_ON_MESSAGE = (
    "The call held for an approval earlier in this conversation was approved: "
    "go on with what I asked."
)

#: What the approvals commands say in a chat that reads none at ai-agents.
NOT_READ_HERE = (
    "  On this machine an approval is asked as the run reaches it; sign in "
    "(`datalayer sign in`) to read here the calls Datalayer holds for this conversation."
)

#: Where a call that waits on an approval was asked, seen from a conversation
#: (`CliTux._approval_place`).
APPROVAL_HERE, APPROVAL_THIS_AGENT, APPROVAL_ELSEWHERE = "here", "agent", "elsewhere"
STYLE_WARNING = Style(color="yellow")  # Warning states

# Context grid symbols
SYMBOL_SYSTEM = "⛁"
SYMBOL_TOOLS = "⛀"
SYMBOL_MESSAGES = "⛁"
SYMBOL_FREE = "⛶"
SYMBOL_BUFFER = "⛝"


@dataclass
class ToolCallInfo:
    """Information about a tool call."""

    tool_call_id: str
    tool_name: str
    args_json: str = ""
    result: Optional[str] = None
    status: str = "in_progress"  # in_progress, complete, error
    expanded: bool = False

    def format_args(self, max_value_len: int = 40) -> str:
        """Format arguments for display."""
        if not self.args_json:
            return ""
        try:
            args = json.loads(self.args_json)
            if isinstance(args, dict):
                # Show key=value pairs with truncated values
                items = list(args.items())[:3]
                parts = []
                for k, v in items:
                    val_str = str(v).replace("\n", " ")
                    if len(val_str) > max_value_len:
                        val_str = val_str[: max_value_len - 3] + "..."
                    parts.append(f"{k}={val_str}")
                summary = ", ".join(parts)
                if len(args) > 3:
                    summary += f" (+{len(args) - 3} more)"
                return summary
            return (
                self.args_json[:60] + "..."
                if len(self.args_json) > 60
                else self.args_json
            )
        except json.JSONDecodeError:
            return (
                self.args_json[:60] + "..."
                if len(self.args_json) > 60
                else self.args_json
            )


@dataclass
class SessionStats:
    """Session statistics for token tracking."""

    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_requests: int = 0
    messages: int = 0
    tool_calls: int = 0

    @property
    def total_tokens(self) -> int:
        return self.total_input_tokens + self.total_output_tokens


class CliTux:
    """Terminal UX for the Agent assistant."""

    #: How often ai-agents is asked which approvals a cloud run waits on.
    APPROVALS_POLL_SECONDS = 2.0
    #: How often ai-agents is asked which approvals wait, while its live line
    #: (`approvals_feed`) is lost: during a turn (`APPROVALS_POLL_SECONDS`), and
    #: at the prompt, when no turn of this terminal runs.
    APPROVALS_IDLE_POLL_SECONDS = 5.0
    #: How often the list is read again while the live line is up: what
    #: ai-agents does not push to this person (their own call an organization
    #: holds, an organization's channel it does not grant).
    APPROVALS_REREAD_SECONDS = 30.0

    def __init__(
        self,
        agent_url: str,
        server_url: str = "http://127.0.0.1:8000",
        agent_id: str = "chat",
        eggs: bool = False,
        jupyter_url: Optional[str] = None,
        extra_suggestions: Optional[list[str]] = None,
        startup_message: Optional[str] = None,
        where: Optional[str] = None,
        voice: bool = False,
        speak: bool = False,
        cloud_runtime: Optional[str] = None,
        output: Optional[str] = None,
    ):
        """Initialize the TUX.

        Args:
            agent_url: URL of the AG-UI agent endpoint
            server_url: Base URL of the agent-runtimes server
            agent_id: Agent ID for API calls
            eggs: Enable Easter egg commands
            jupyter_url: Jupyter server URL (only set when sandbox is jupyter)
            extra_suggestions: Additional suggestions provided via --suggestions flag
            startup_message: Optional startup summary line shown right after banner
            where: Where the agent runs when it is not this machine, in words
            voice: Listen with this machine's microphone, Ctrl+T to start and stop
            speak: Say the answers through this machine's speaker
                (a cloud runtime on Datalayer, reached through ``server_url``)
            cloud_runtime: The Datalayer runtime the agent runs on: its tool calls
                that wait on an approval are read from ai-agents, said, and waited for
            output: How the answers are written (`chat.output`): markdown, plain,
                json or yaml; markdown on a terminal and plain elsewhere when not given
        """
        self.agent_url = agent_url
        # `server_url` is the one address every slash command reads and acts
        # on. On Datalayer it is the local relay to the cloud runtime, which
        # carries the person's token: commands do not know the difference,
        # and nothing falls back to this machine.
        self.where = where
        self.server_url = server_url.rstrip("/")
        self.agent_id = agent_id
        self.eggs = eggs
        self.jupyter_url = jupyter_url
        self.extra_suggestions: list[str] = extra_suggestions or []
        #: Whether the lines come from ``agent --prompt`` rather than a person:
        #: a command then asks nothing (the next line is the next prompt).
        self.scripted = False
        #: The Datalayer runtime the agent runs on, when it is not this machine.
        self.cloud_runtime = cloud_runtime
        #: The approvals a run of this agent waits on now: while any is, a
        #: silent run is not a run that stopped answering.
        self._approvals_waiting: set[str] = set()
        # What waits on an approval, as ai-agents says it with the person's
        # sign-in (`_approvals_round`): its client and whose it is, what was
        # said (the call and its place), what was asked, what could not be
        # read at the last read, and what waits elsewhere.
        self._approvals_client: Any = None
        self._approvals_refused = False
        self._approvals_me = ""
        self._approvals_said: dict[str, tuple[Any, str]] = {}
        self._approvals_asked: set[str] = set()
        self._approvals_unread: set[str] = set()
        self._approvals_elsewhere: set[str] = set()
        self._approvals_lock = asyncio.Lock()
        self._approvals_follower: Optional["asyncio.Task[None]"] = None
        #: ai-agents' live line, opened once for the chat (`approvals_feed.ApprovalsFeed`).
        self._approvals_feed: Any = None
        #: Whether a chat with an agent on this machine reads ai-agents' approvals; None until asked.
        self._approvals_local: Optional[bool] = None
        #: Whether an approved call of this person's own makes the chat go on by
        #: itself: at the interactive prompt (`chat_loop`), never on prompt lines.
        self.goes_on = False
        #: This person's own held calls of this conversation that were approved,
        #: each with what it became: the chat goes on with them (`_go_on_now`).
        self._go_on: list[tuple[Any, Any]] = []
        # Piped or redirected, what is printed is not wrapped at a guessed
        # width, so an answer stays one greppable line per line it has.
        self.console = Console(soft_wrap=not sys.stdout.isatty())
        self._stderr_console = Console(stderr=True, soft_wrap=True)
        #: How the answers are written (``--output``, ``/output``): one of
        #: `output.OUTPUT_FORMATS`; an unknown name is refused here.
        self.output = (
            output_format(output) if output else default_output(sys.stdout.isatty())
        )
        #: Why the last line run did not run, in a sentence, or None. A slash
        #: command that refuses what it is asked (a model the runtime does
        #: not serve) has run: it is not an error.
        self.last_error: Optional[str] = None
        self.stats = SessionStats()
        self.running = False
        self.model_name: str = "unknown"
        self.context_window: int = 128000
        self.tool_calls: list[ToolCallInfo] = []  # Track tool calls from last response
        self._agui_client: Optional[Any] = (
            None  # Persistent AG-UI client for conversation history
        )
        self._executor = TuxExecutionGateway(agent_id, server_url=self.server_url)
        self.startup_message = startup_message
        #: A paused session to resume before the first prompt, by its uid.
        self.resume_at_start: Optional[str] = None
        # Voice at the terminal: the microphone on Ctrl+T,
        # the answers said with --speak; made on first use.
        self.voice = voice
        self.speak = speak
        self._voice_session: Any = None
        # How the next message was said, sent with it.
        self._spoken_line: Optional[Dict[str, str]] = None
        # The answer being drawn, when a turn is under way (`MarkdownStream`).
        self._answer: Optional[MarkdownStream] = None

        # Initialize slash commands. The registry is the source of truth —
        # built-ins plus whatever the installed plugins contributed — and
        # `self.commands` stays the name-and-alias mapping this UI reads.
        self.command_registry: SlashCommandRegistry = build_registry(
            self, eggs=eggs, jupyter_url=jupyter_url
        )
        self.commands: dict[str, SlashCommandSpec] = self.command_registry.as_mapping()
        # Whether the session's agent decides, as its runtime said it: the
        # runtime and agent it was read for, and its decisions or None
        # (`commands.decisions.refresh`). /decisions is offered only then.
        self.decisions: Optional[tuple[tuple[str, str], Optional[Dict[str, Any]]]] = (
            None
        )

        # What a command is allowed to know about the session it runs in, so a
        # command can be written against the session rather than against this
        # terminal (and can therefore also run in the browser workspace).
        self.session = AgentSession(
            server_url=self.server_url,
            agent_id=agent_id,
            owns_server=False,
        )

        # `/browser` hands this session to a page, and both ends stay attached
        # to it. The sandbox and the agent are shared by construction — one
        # server holds them — but each front-end renders only what it saw
        # happen, so this watches the shared history and shows what the other
        # end did.
        self.sync = SessionSync(server_url=self.server_url, agent_id=agent_id)
        # What the others in its session say, read live (`follow_session_said`).
        self._said_follower: Optional["asyncio.Task[None]"] = None
        self._said_follower_of = ""
        # Who is in its session now, as its ui socket last told it
        # (`sessions.presence`): what `/who` and `/collaborators` show.
        self.session_presence: List[Dict[str, Any]] = []
        # The agents ``@`` mentions in its session, read once as it is
        # followed (`chat.mentions`); and who is in it, for the chat's head.
        self.mentions = MentionCompleter()
        self.roster = SessionRoster()

        # Initialize prompt session with slash command completer
        # Style for the completion menu matching Datalayer brand colors
        self.prompt_style = PTStyle.from_dict(
            {
                "prompt": "#1ABC9C bold",  # Green accent
                "completion-menu.completion": "bg:#2d2d2d #ffffff",
                "completion-menu.completion.current": "bg:#16A085 #ffffff bold",
                "completion-menu.meta.completion": "bg:#2d2d2d #59595C",
                "completion-menu.meta.completion.current": "bg:#16A085 #ffffff",
                "scrollbar.background": "bg:#444444",
                "scrollbar.button": "bg:#16A085",
            }
        )
        self.prompt_session: Optional[PromptSession] = None

    @property
    def status_console(self) -> Console:
        """Where progress and errors go: the terminal, else standard error.

        Read from a terminal, everything is one conversation on one screen.
        Piped, standard output carries only the answers and what the slash
        commands print, and the rest goes to standard error. With the ``json``
        and ``yaml`` outputs, standard output carries the turns alone.
        """
        if self.console.is_terminal and self.output not in MACHINE_OUTPUTS:
            return self.console
        return self._stderr_console

    @property
    def preamble_console(self) -> Console:
        """Where the welcome, the start's lines and a stopped turn's line go:
        standard output, but standard error with the ``json`` and ``yaml``
        outputs, whose standard output carries the turns alone.
        """
        if self.output in MACHINE_OUTPUTS:
            return self._stderr_console
        return self.console

    @property
    def display_console(self) -> Console:
        """Where the tools' displays are drawn: the console, without colour
        with the ``plain`` output (read as it is now: ``/output`` switches it).
        """
        if self.output != "plain":
            return self.console
        colourless = Console(
            file=self.console.file,
            color_system=None,
            width=self.console.width,
            soft_wrap=self.console.soft_wrap,
            highlight=False,
        )
        return colourless

    def _failed(self, problem: str) -> None:
        """Say why the line did not run, and keep it as the line's error."""
        self.last_error = problem
        self.status_console.print(problem, style=STYLE_ERROR, markup=False)

    @property
    def agent_session(self) -> AgentSession:
        """Return this session, with the terminal's live values folded in.

        `CliTux` mutates `agent_id` and `server_url` as the session goes on —
        `/agents use` switches agent, a reconnect changes the URL — so the
        session is refreshed on read rather than left to drift from the terminal
        it describes. Commands should read this, not the attributes.
        """
        self.session.server_url = self.server_url
        self.session.agent_id = self.agent_id or self.session.agent_id
        return self.session

    def _format_tokens(self, tokens: int) -> str:
        """Format token count with K suffix for thousands."""
        if tokens >= 1000:
            return f"{tokens / 1000:.1f}k"
        return str(tokens)

    async def _animate_waiting_dot(self, stop_event: asyncio.Event) -> None:
        """Animate a pulsing green activity dot until ``stop_event`` is set.

        Uses Rich ``Live`` so the color/redraw is handled reliably across
        terminals (manual ``\\r`` reprints could drop the color escape and
        render as plain text on light backgrounds).
        """
        from agent_runtimes.chat.spinners import spinning

        # The model's answer is awaited under the session's spinner.
        try:
            with spinning(console=self.console):
                await stop_event.wait()
        except Exception:
            # Never let the indicator break the response flow.
            pass

    async def _handle_sandbox_shell(self, command: str) -> None:
        """Run a shell command (prefix ``!``) in the agent's sandbox and print its output."""
        if not command.strip():
            self._failed("Empty shell command.")
            return

        self.console.print(f"$ {command}", style=STYLE_PRIMARY)
        result = await self._executor.run_sandbox_shell(command)

        if result.stdout:
            self.console.print(result.stdout.rstrip("\n"), markup=False)
        if result.stderr:
            self.console.print(
                result.stderr.rstrip("\n"), style=STYLE_ERROR, markup=False
            )

        status_style = STYLE_ACCENT if result.success else STYLE_ERROR
        self.console.print(f"exit: {result.exit_code}", style=status_style)
        self.console.print()
        if not result.success:
            self.last_error = f"The shell command exited with {result.exit_code}."

    async def _handle_sandbox_code(self, code: str) -> None:
        """Execute sandbox Python code (prefix ``!!``) and print output."""
        if not code.strip():
            self._failed("Empty sandbox code.")
            return

        self.console.print("sandbox python:", style=STYLE_PRIMARY)
        self.console.print(code, style=STYLE_MUTED, markup=False)

        result = await self._executor.run_sandbox_python(code)

        if result.stdout:
            self.console.print(result.stdout.rstrip("\n"), markup=False)
        if result.stderr:
            self.console.print(
                result.stderr.rstrip("\n"), style=STYLE_ERROR, markup=False
            )
        if result.result is not None:
            self.console.print(str(result.result), style=STYLE_MUTED, markup=False)

        status_text = "ok" if result.success else "error"
        status_style = STYLE_ACCENT if result.success else STYLE_ERROR
        self.console.print(f"sandbox: {status_text}", style=status_style)
        self.console.print()
        if not result.success:
            self.last_error = "The sandbox code failed."

    def _get_username(self) -> str:
        """Get the current username."""
        return getpass.getuser()

    def _get_cwd(self) -> str:
        """Get current working directory, shortened if needed."""
        from .welcome import short_cwd

        return short_cwd()

    @staticmethod
    def _truncate_middle(text: str, max_len: int) -> str:
        """Truncate ``text`` to ``max_len`` chars, keeping both ends."""
        from .welcome import truncate_middle

        return truncate_middle(text, max_len)

    @staticmethod
    def _extract_tokens_from_payload(
        payload: Any,
    ) -> tuple[Optional[int], Optional[int]]:
        """Best-effort extraction of input/output tokens from AG-UI event payloads.

        Handles snake_case/camelCase fields and common nesting patterns like
        ``usage`` and ``contextSnapshot.turnUsage``.
        """

        def _as_int(value: Any) -> Optional[int]:
            try:
                if value is None:
                    return None
                return int(value)
            except Exception:
                return None

        def _from_dict(d: dict[str, Any]) -> tuple[Optional[int], Optional[int]]:
            # Direct fields
            in_tok = _as_int(d.get("input_tokens"))
            out_tok = _as_int(d.get("output_tokens"))
            if in_tok is None:
                in_tok = _as_int(d.get("inputTokens"))
            if out_tok is None:
                out_tok = _as_int(d.get("outputTokens"))

            # Nested usage objects
            usage = d.get("usage")
            if isinstance(usage, dict):
                if in_tok is None:
                    in_tok = _as_int(usage.get("input_tokens"))
                if out_tok is None:
                    out_tok = _as_int(usage.get("output_tokens"))
                if in_tok is None:
                    in_tok = _as_int(usage.get("inputTokens"))
                if out_tok is None:
                    out_tok = _as_int(usage.get("outputTokens"))

            # Snapshot/delta path used by monitoring payloads
            context_snapshot = d.get("contextSnapshot")
            if isinstance(context_snapshot, dict):
                turn_usage = context_snapshot.get("turnUsage")
                if isinstance(turn_usage, dict):
                    if in_tok is None:
                        in_tok = _as_int(turn_usage.get("inputTokens"))
                    if out_tok is None:
                        out_tok = _as_int(turn_usage.get("outputTokens"))

            # Also support top-level turnUsage payloads
            turn_usage = d.get("turnUsage")
            if isinstance(turn_usage, dict):
                if in_tok is None:
                    in_tok = _as_int(turn_usage.get("inputTokens"))
                if out_tok is None:
                    out_tok = _as_int(turn_usage.get("outputTokens"))

            return in_tok, out_tok

        if isinstance(payload, dict):
            return _from_dict(payload)
        return None, None

    @staticmethod
    def _welcome_lines(display_name: str) -> list[str]:
        """Who the terminal greets: by name when signed in (`/whoami` says
        where the key comes from); signed out, the greeting alone.
        """
        from agent_runtimes.agent.launch import key_source

        from .welcome import welcome_lines

        return welcome_lines(key_source() is not None, display_name)

    def _get_display_name(self) -> str:
        """Resolve a friendly display name for the welcome banner.

        The name greeted at the last start with this key, else the
        authenticated Datalayer profile's full name (looked up, time-bounded,
        and remembered for the next start), else a friendly form of the OS
        username.
        """
        from datalayer_core.utils.handles import format_friendly_handle

        from . import welcome

        token = welcome.key()
        name = welcome.remembered_name(token) if token else None
        if name and token:
            welcome.refresh_name_later(token)
            return name
        name = self._resolve_datalayer_name()
        if name and token:
            welcome.remember_name(token, name)
        if name:
            return name
        return format_friendly_handle(self._get_username())

    def _resolve_datalayer_name(self) -> Optional[str]:
        """Look up the logged-in Datalayer user's display name (best-effort)."""
        from .welcome import look_up_name

        return look_up_name()

    #: Whether the welcome was drawn in this process: the start draws it
    #: before its questions, and neither the launch nor the prompt draws it
    #: again below what was said since.
    _welcome_drawn = False

    def show_welcome(self) -> None:
        """Display the welcome banner, once in this process.

        The start draws it before its questions, again before a launch and
        again as the prompt opens: only the first is drawn.
        """
        from . import welcome

        if CliTux._welcome_drawn or welcome.drawn:
            return
        CliTux._welcome_drawn = True
        self._draw_welcome()
        self._play_welcome_animations()

    #: The animations asked for at the start (``--preamble-matrix``, ``--preamble-gif``), by
    #: name, played once under the welcome panel.
    welcome_animations: tuple[str, ...] = ()

    def _play_welcome_animations(self) -> None:
        """Play what the start asked for, under the welcome panel: the Matrix
        rain (``--preamble-matrix``), the black hole (``--preamble-gif``). Nothing where no
        terminal draws them; an animation that fails is skipped.
        """
        if not CliTux.welcome_animations:
            return
        # Drawn where the welcome is: standard error with json and yaml.
        console = self.preamble_console
        if not (sys.stderr if self.output in MACHINE_OUTPUTS else sys.stdout).isatty():
            return
        import asyncio
        import threading

        from .animations import gif_animation, rain_animation

        known = {"matrix": rain_animation, "gif": gif_animation}

        def play() -> None:
            for name in CliTux.welcome_animations:
                try:
                    asyncio.run(known[name](console))
                except Exception:  # noqa: BLE001 - an easter egg never stops the start
                    pass

        # Its own thread and loop: the welcome is drawn from inside a running
        # loop as well as outside one.
        player = threading.Thread(target=play, daemon=True)
        player.start()
        player.join()

    def _draw_welcome(self) -> None:
        """Draw the welcome banner, and how to sign in under it when signed out."""
        from agent_runtimes.agent.launch import key_source

        from .welcome import SIGN_IN_NOTE, draw, resumes, resuming_of

        draw(
            self.preamble_console,
            self._welcome_lines(self._get_display_name()),
            self._get_cwd(),
            "" if key_source() is not None else SIGN_IN_NOTE,
            resuming_of(sys.argv[1:]),
            resumes(sys.argv[1:]),
        )

    async def _show_foreign_turns(self) -> None:
        """Print anything the browser did since we last looked.

        Before the prompt rather than during it: interrupting a half-typed line
        to announce someone else's turn would be worse than showing it a moment
        later.
        """
        try:
            turns = await self.sync.poll()
        except Exception:  # noqa: BLE001
            # Silent by design: the two ends being briefly out of step is not
            # something to interrupt a prompt over, and the next poll fixes it.
            return

        for turn in turns:
            self.console.print()
            who = "you, in the browser" if turn.role == "user" else "the agent"
            self.console.print(f"  ↔ {who}", style=STYLE_MUTED)
            self.console.print(f"  {turn.content}", style=STYLE_MUTED)
        if turns:
            self.console.print()

    def follow_session_said(self) -> None:
        """On a session (`is_session_agui_url`), print what the others in it
        say as they say it: the agent's owner who joined it, or its opener
        when this is the owner — each person's message led by their emoji
        (else their handle), the agent's answers to them, and what an agent
        mentioned in it posts, as ``🔬 Researcher (agent) › …``
        (`sessions.said`). One reader per session, started once its uid is
        known (after its first turn, or a resume); a new session's replaces
        the last's. Printed above the prompt, never into a half-typed line.

        As it starts, the agents ``@`` mentions there are read, once
        (`chat.mentions`), and who is in the session is said at the chat's
        head as the socket first tells it (`welcome.SessionRoster`).
        """
        if not is_session_agui_url(self.agent_url):
            return
        from .commands.sessions_shared import current_uid, signing_headers

        uid = current_uid(self) or ""
        if not uid or self._said_follower_of == uid:
            return
        if self._said_follower is not None:
            self._said_follower.cancel()
        headers = signing_headers(self)
        token = headers.get("Authorization", "").removeprefix("Bearer ")
        base = self.agent_url.split(SESSION_AGUI_PATH, 1)[0]
        self._said_follower_of = uid
        self._said_follower = asyncio.create_task(
            self._follow_said(base, token, uid, headers)
        )

    async def _read_mentionable(self, session_uid: str, headers: Dict[str, str]) -> str:
        """Feed ``@`` with the agents one may mention in the session, in one
        call; why it could not, in a sentence, else ``""``.
        """
        from .commands.sessions_shared import sessions_base
        from .mentions import MentionsRefused, mentionable_url, read_mentionable

        try:
            url = mentionable_url(sessions_base(self), session_uid)
            agents = await asyncio.to_thread(read_mentionable, url, headers)
        except (MentionsRefused, RuntimeError) as refused:
            return str(refused)
        self.mentions.feed(agents)
        self.roster.mentionable = list(agents)
        return ""

    async def _follow_said(
        self,
        base: str,
        token: str,
        session_uid: str,
        headers: Optional[Dict[str, str]] = None,
    ) -> None:
        """Read a session's said ops (`sessions.said.listen`) and print each
        line `said_line` writes, above the prompt; why it stopped is said once.
        A message to an agent that comes to wait for somebody is said once,
        in a quiet line, and kept for ``/approvals`` (`SessionRoster.waiting`).
        With the ``json`` and ``yaml`` outputs, each message is printed as a
        record, its author as the runtime stamped it (`said_record`).
        """
        from agent_teams.mentions.contract import WORKING_OP
        from prompt_toolkit.application import run_in_terminal

        from agent_runtimes.sessions.presence import PRESENCE_KEY, presence_changes
        from agent_runtimes.sessions.said import (
            TASK_KEY,
            SaidRefused,
            listen,
            posts_of,
            said_line,
            said_record,
            uid_of_token,
            working_line,
        )

        me = uid_of_token(token)
        self.session_presence = []
        self.roster = SessionRoster(me)
        plain = self.output == "plain"
        # Read while the socket connects: the head names whom ``@`` mentions.
        mentionable = asyncio.create_task(
            self._read_mentionable(session_uid, headers or {})
        )
        headed = False

        def show(line: str) -> None:
            self.status_console.print(
                line,
                style=None if plain else STYLE_MUTED,
                markup=False,
                highlight=False,
            )

        def show_said(body: Dict[str, Any], line: str) -> None:
            if self.output in MACHINE_OUTPUTS:
                self.console.print(
                    dump_turn(said_record(body), self.output),
                    markup=False,
                    highlight=False,
                    soft_wrap=True,
                )
                return
            self.console.print(
                line,
                style=None if plain else STYLE_MUTED,
                markup=False,
                highlight=False,
            )

        async def head() -> None:
            # Who is in the session, once, as the socket first tells it.
            try:
                why = await asyncio.wait_for(asyncio.shield(mentionable), 3.0)
            except asyncio.TimeoutError:
                why = ""
            await run_in_terminal(
                lambda: self.roster.say(self.status_console, plain=plain)
            )
            if why:
                await run_in_terminal(lambda: show(why))

        try:
            async for body in listen(
                base,
                token,
                session_uid,
                channel="cli",
                posts=posts_of(
                    base,
                    token,
                    str(getattr(self.session, "agent_uid", "") or ""),
                    session_uid,
                ),
            ):
                waited = set(self.roster.waiting)
                self.roster.heard(body)
                if TASK_KEY in body:
                    # Who a message to an agent waits for, said once as it comes to wait.
                    came = (
                        []
                        if body.get("replayed") or set(self.roster.waiting) <= waited
                        else self.roster.waiting_lines()[-1:]
                    )
                    for waiting in came:
                        await run_in_terminal(lambda waiting=waiting: show(waiting))
                    continue
                if PRESENCE_KEY in body:
                    # Who came or left, in a quiet line; who was there as it
                    # connected is said once, at the chat's head.
                    people = list(body[PRESENCE_KEY])
                    changes = (
                        []
                        if body.get("replayed")
                        else presence_changes(self.session_presence, people, me)
                    )
                    self.session_presence = people
                    if not headed:
                        headed = True
                        await head()
                        continue
                    for change in changes:
                        await run_in_terminal(lambda change=change: show(change))
                    continue
                if WORKING_OP in body:
                    working = None if body.get("replayed") else working_line(body)
                    if working:
                        await run_in_terminal(lambda working=working: show(working))
                    continue
                line = said_line(body, me)
                if line:
                    await run_in_terminal(
                        lambda body=body, line=line: show_said(body, line)
                    )
        except SaidRefused as refused:
            stopped = str(refused)
            await run_in_terminal(lambda: show(stopped))
        finally:
            mentionable.cancel()

    def voice_session(self) -> Any:
        """Voice for this session, made on first use."""
        if self._voice_session is None:
            from agent_runtimes.voice.cli import Hearing, Speaker, VoiceSession

            # On Datalayer (`--cloud`), heard and said there.
            on_datalayer = bool(self.where)
            self._voice_session = VoiceSession(
                hearing=Hearing(on_datalayer=on_datalayer),
                speaker=Speaker(on_datalayer=on_datalayer) if self.speak else None,
            )
        return self._voice_session

    async def show_prompt(self) -> str:
        """Display the prompt and get user input with slash command completion."""
        # Whether this agent decides: /decisions is offered only when it does.
        from .commands import decisions as _decisions_cmd

        await _decisions_cmd.refresh(self)
        # Initialize prompt session lazily (after commands are registered)
        if self.prompt_session is None:
            # The reactor's REPL machinery, over the same registry: the slash
            # menu, per-argument completion, and one binding per shortcut.
            # And ``@``: the agents one may mention in the session.
            completer = merge_completers(
                [build_completer(self.command_registry), self.mentions]
            )
            key_bindings = build_key_bindings(self.command_registry)

            # In the prompt's raw mode Ctrl-Z is a key, not SIGTSTP: it leaves
            # `agent` as Ctrl-C does, with the goodbye.
            @key_bindings.add("c-z")
            def _leave(event: Any) -> None:
                event.app.exit(exception=KeyboardInterrupt())

            self.prompt_session = PromptSession(
                completer=completer,
                style=self.prompt_style,
                complete_while_typing=True,
                complete_in_thread=True,
                key_bindings=key_bindings,
                cursor=CursorShape.BLINKING_BLOCK,
            )

        try:
            # Use prompt_toolkit's async prompt method
            # What the microphone heard goes on the prompt line, to edit or send.
            heard = self._voice_session.take_prefill() if self._voice_session else None
            line = (
                await self.prompt_session.prompt_async(
                    HTML("<ansicyan>❯ </ansicyan>"),
                    complete_while_typing=True,
                    default=heard or "",
                )
            ).strip()
            # Said, then sent: the words may have been edited, they were
            # still said — the message carries how.
            self._spoken_line = (
                dict(self._voice_session.metadata)
                if heard and line and not line.startswith(("/", "!"))
                else None
            )
            return line
        except (EOFError, KeyboardInterrupt):
            # Ctrl-D, Ctrl-C and Ctrl-Z (bound below) leave with the goodbye.
            return "/exit"

    async def handle_command(self, user_input: str) -> Optional[str]:
        """Handle a slash command.

        Returns:
            None if no command matched or the command produced no follow-up.
            A non-empty string when a command returns a prompt to send to the agent
            (e.g. /suggestions returns the chosen suggestion text).
            The empty string "" signals the command was handled but has no follow-up.
        """
        if not user_input.startswith("/"):
            return None

        parts = user_input[1:].split(maxsplit=1)
        cmd_name = parts[0].lower() if parts else ""
        args = parts[1].strip() if len(parts) > 1 else ""

        if cmd_name in self.commands:
            cmd = self.commands[cmd_name]
            if cmd.handler and self.where and cmd.name not in RUNS_WITHOUT_RUNTIME:
                problem = await self.runtime_problem()
                if problem:
                    self._failed(problem)
                    return ""
            if cmd.handler:
                result = await cmd.handler(args)
                # Commands may return a string to use as the next prompt
                if result:
                    return result
            return ""  # Command handled, no follow-up
        else:
            # Unknown command - show error with hint
            self._failed(f"Unknown command: /{cmd_name}")
            self.status_console.print(
                "/help to see available commands, or start typing / to see suggestions.",
                style=STYLE_MUTED,
            )
            return ""  # Handled (error shown)

    async def runtime_problem(self) -> Optional[str]:
        """Why the cloud runtime cannot be read now, in a sentence, or None."""
        import httpx

        try:
            async with httpx.AsyncClient() as client:
                response = await client.get(f"{self.server_url}/health", timeout=10.0)
        except httpx.HTTPError as error:
            return f"The relay to {self.where} is gone ({type(error).__name__}): restart agent."
        status = response.status_code
        problem = f"{self.where} does not answer (status {status}): nothing was run, here or there."
        return None if status == 200 else problem

    def _approvals_ws_url(self) -> str:
        """Build the tool-approvals websocket URL for this agent."""
        base = self.server_url
        if base.startswith("https://"):
            base = "wss://" + base[len("https://") :]
        elif base.startswith("http://"):
            base = "ws://" + base[len("http://") :]
        url = f"{base}/api/v1/tool-approvals/ws?agent_id={self.agent_id}"
        # A websocket carries the local runtime's token in its query.
        import os
        from urllib.parse import quote

        from .runtime_auth import RUNTIME_TOKEN_ENV

        token = (os.environ.get(RUNTIME_TOKEN_ENV) or "").strip()
        return f"{url}&token={quote(token, safe='')}" if token else url

    async def _prompt_tool_approval(
        self, tool_name: str, tool_args: dict[str, Any]
    ) -> bool:
        """Prompt the user in the terminal to approve or deny a tool call.

        Returns ``True`` when approved, ``False`` when denied.
        """
        self.console.print()
        self.console.print(
            f"  🔒 Tool '{tool_name}' requires your approval",
            style=STYLE_WARNING,
        )
        from agent_runtimes.commands.tool_approvals import stands_line

        preview = self._approval_preview(tool_args)
        if preview:
            self.console.print(f"    ({preview})", style=STYLE_MUTED)
        standing = stands_line(tool_args)
        if standing:
            self.console.print(f"    {standing}", style=STYLE_MUTED, markup=False)

        approved = await self._ask_approve(for_conversation=bool(standing))
        if approved:
            self.console.print("    ✓ Approved", style=STYLE_ACCENT)
        else:
            self.console.print("    ✗ Denied", style=STYLE_ERROR)
        return approved

    def _can_ask(self) -> bool:
        """Whether a person is here to answer: never on ``agent --prompt`` lines."""
        try:
            return not self.scripted and sys.stdin.isatty()
        except Exception:
            return False

    @staticmethod
    def _approval_preview(tool_args: Any, width: int = 50) -> str:
        if not isinstance(tool_args, dict) or not tool_args:
            return ""
        from agent_runtimes.commands.tool_approvals import STANDS

        parts: list[str] = []
        for key, value in tool_args.items():
            if key == STANDS:
                # Said apart, in a sentence (`stands_line`).
                continue
            text = str(value)
            if len(text) > width:
                text = text[:width] + "…"
            parts.append(f"{key}={text}")
        return ", ".join(parts)

    def _say_approval_waiting(
        self, approval: dict[str, Any], *, decide_with: str
    ) -> None:
        """Say which tool call waits on the person, and how to decide it."""
        out = self.status_console
        approval_id = str(approval.get("uid") or "")
        tool_name = approval.get("tool_name") or approval.get("toolName") or "A tool"
        out.print()
        out.print(
            f"  🔒 {tool_name} waits on your approval ({approval_id})",
            style=STYLE_WARNING,
            markup=False,
        )
        preview = self._approval_preview(
            approval.get("tool_args") or approval.get("toolArgs")
        )
        if preview:
            out.print(f"    ({preview})", style=STYLE_MUTED, markup=False)
        from agent_runtimes.commands.tool_approvals import stands_line

        standing = stands_line(approval.get("tool_args") or approval.get("toolArgs"))
        if standing:
            out.print(f"    {standing}", style=STYLE_MUTED, markup=False)
        out.print(f"    {decide_with}", style=STYLE_MUTED, markup=False)
        out.print("    Waiting for your decision…", style=STYLE_MUTED)

    def _say_approval_decided(
        self, approval: dict[str, Any], status: str, note: str = ""
    ) -> None:
        tool_name = (
            approval.get("tool_name") or approval.get("toolName") or "The tool call"
        )
        if status == "approved":
            self.status_console.print(
                f"    ✓ {tool_name} approved", style=STYLE_ACCENT, markup=False
            )
        else:
            said = f": {note}" if note else ""
            self.status_console.print(
                f"    ✗ {tool_name} {status or 'decided'}{said}",
                style=STYLE_ERROR,
                markup=False,
            )

    def reads_approvals(self) -> bool:
        """Whether this chat reads what waits on an approval at ai-agents.

        A chat with an agent on Datalayer does. A chat with an agent on this
        machine does once signed in, for a conversation that is a session:
        the calls Datalayer's gateway holds for it, and the deferrals filed
        for it (the tool approvals of its own runs are asked by the runtime
        itself, as the run reaches them).
        """
        if self.cloud_runtime:
            return True
        if self._approvals_local is None:
            from agent_runtimes.commands.tool_approvals import _resolve_token

            self._approvals_local = is_session_agui_url(self.agent_url) and bool(
                _resolve_token(None)
            )
        return self._approvals_local

    def _approval_place(self, entry: Any) -> str:
        """Where a call that waits was asked, seen from this conversation.

        :data:`APPROVAL_HERE` for the session this chat is connected to (and,
        when the call names no session, for this agent's runtime);
        :data:`APPROVAL_THIS_AGENT` for another session of this agent, which
        its owner is also asked about, said as such; else
        :data:`APPROVAL_ELSEWHERE`: another agent's or conversation's, never
        said as this one's.
        """
        from .commands.sessions_shared import current_uid

        # A call the gateway holds names no runtime: the agent that asked it,
        # when its token named one.
        agent = str(getattr(self.session, "agent_uid", "") or "")
        of_this_agent = (
            bool(self.cloud_runtime) and entry.runtime == self.cloud_runtime
        ) or (bool(agent) and entry.agent_uid == agent)
        if not entry.session:
            return APPROVAL_HERE if of_this_agent else APPROVAL_ELSEWHERE
        if entry.session == (current_uid(self) or ""):
            return APPROVAL_HERE
        return APPROVAL_THIS_AGENT if of_this_agent else APPROVAL_ELSEWHERE

    def _approval_lines(
        self, entry: Any, place: str, decide_with: str
    ) -> list[tuple[str, Style]]:
        """Say a call that waits: on whom, its arguments, who asked and where, whose rule holds it, until when, and how it is decided."""
        from agent_runtimes.commands.tool_approvals import card_lines

        from .commands.sessions_shared import current_uid

        tool = entry.tool or "A tool"
        if entry.settles:
            head = f"  🔒 {tool} waits on your approval ({entry.uid})"
        else:
            head = f"  🔒 {tool} waits on an approval that is not yours to give ({entry.uid})"
        lines: list[tuple[str, Style]] = [("", STYLE_MUTED), (head, STYLE_WARNING)]
        if not entry.settles:
            lines.append((f"    It waits on {entry.waits_on}.", STYLE_MUTED))
        lines += [
            (f"    {line}", STYLE_MUTED)
            for line in card_lines(
                entry, me=self._approvals_me, here=current_uid(self) or ""
            )
        ]
        if place == APPROVAL_THIS_AGENT:
            lines.append(
                (
                    "    That is another session of this agent, not this conversation.",
                    STYLE_MUTED,
                )
            )
        if entry.held:
            lines.append(
                (
                    "    Datalayer holds the call and the turn that asked has ended: "
                    "nothing ran yet.",
                    STYLE_MUTED,
                )
            )
        if decide_with:
            lines.append((f"    {decide_with}", STYLE_MUTED))
        if not entry.held:
            lines.append(
                (
                    "    Waiting for your decision…"
                    if entry.settles
                    else "    Waiting for their decision…",
                    STYLE_MUTED,
                )
            )
        return lines

    def _goes_on_by_itself(self, entry: Any, place: str) -> bool:
        """Whether an approved call is this person's own held call of this conversation, at a prompt that can go on.

        The chat then makes the turn go on (`_go_on_now`). Never for a call
        somebody else asked — an owner deciding for a member sends nothing in
        the member's name — nor on ``agent --prompt`` lines, whose next line
        is the person's to write.
        """
        from agent_runtimes.commands.tool_approvals import (
            APPROVAL_SOURCE,
            LEVEL_ASKED,
        )

        own = entry.level == LEVEL_ASKED or entry.source == APPROVAL_SOURCE
        return self.goes_on and entry.held and own and place == APPROVAL_HERE

    def _approval_decided_lines(
        self, entry: Any, place: str, became: Any
    ) -> list[tuple[str, Style]]:
        """Say what a call that waited became, who decided, and how it goes on."""
        from agent_runtimes.commands.tool_approvals import (
            APPROVAL_SOURCE,
            LEVEL_ASKED,
        )

        tool = entry.tool or "The tool call"
        who = became.by_words(self._approvals_me)
        by = f" by {who}" if who else ""
        if became.status == "approved":
            lines = [(f"    ✓ {tool} approved{by}", STYLE_ACCENT)]
            if entry.held and not self._goes_on_by_itself(entry, place):
                # The asker's own call (theirs the organization holds, or a
                # step-up of their own): made again at their next turn.
                own = entry.level == LEVEL_ASKED or entry.source == APPROVAL_SOURCE
                whose = "your next message" if own else "the asker's next message"
                where = (
                    "in this session" if place == APPROVAL_HERE else "in its session"
                )
                lines.append(
                    (
                        f"    The turn that asked has ended: it runs once, with the "
                        f"same arguments, at {whose} {where}.",
                        STYLE_MUTED,
                    )
                )
            return lines
        said = f": {became.note}" if became.note else ""
        lines = [(f"    ✗ {tool} {became.status or 'decided'}{by}{said}", STYLE_ERROR)]
        if entry.held and became.status in ("rejected", "expired"):
            lines.append(
                ("    It did not run, and nothing was changed.", STYLE_MUTED),
            )
        return lines

    async def _say_now(self, lines: list[tuple[str, Style]]) -> None:
        """Print lines as a turn runs: nothing is being typed."""
        for text, style in lines:
            self.status_console.print(text, style=style, markup=False, highlight=False)

    async def _say_above_prompt(self, lines: list[tuple[str, Style]]) -> None:
        """Print lines above the prompt, never into a half-typed line."""
        from prompt_toolkit.application import run_in_terminal

        def show() -> None:
            for text, style in lines:
                self.status_console.print(
                    text, style=style, markup=False, highlight=False
                )

        await run_in_terminal(show)

    async def _approvals_ready(self, say: Any) -> bool:
        """Open ai-agents' approvals with the person's sign-in, once; why not is said once."""
        if self._approvals_client is not None:
            return True
        if self._approvals_refused:
            return False
        from agent_runtimes.commands import approvals_feed
        from agent_runtimes.commands.tool_approvals import (
            ApprovalsClient,
            _resolve_base_url,
            _resolve_token,
        )

        try:
            base_url, token = _resolve_base_url(None), _resolve_token(None)
            client = ApprovalsClient(base_url, token)
        except Exception as error:  # noqa: BLE001 - said once, the chat goes on
            self._approvals_refused = True
            if self.cloud_runtime:
                await say(
                    [
                        (
                            f"  The approvals this conversation may wait on cannot be read: {error}",
                            STYLE_MUTED,
                        )
                    ]
                )
            return False
        # Who reads, as IAM says it: what tells a call they settle from one
        # they only asked. Asked once for the chat.
        self._approvals_me = await asyncio.to_thread(lambda: str(client.me))
        if self._approvals_feed is None:
            self._approvals_feed = approvals_feed.ApprovalsFeed(
                base_url,
                token,
                channels=lambda: [
                    approvals_feed.organization_channel(org)
                    for org in client.owned_organizations()
                ],
            )
        self._approvals_client = client
        return True

    def _decided(self, entry: Any, place: str, became: Any) -> None:
        """Remember an approved call of this person's own, held in this conversation: the chat goes on with it."""
        if became.status == "approved" and self._goes_on_by_itself(entry, place):
            self._go_on.append((entry, became))

    async def _approvals_round(self, *, ask: bool, say: Any) -> None:
        """Read once what waits, and say what is new, asked or decided.

        What is read is everything the person's sign-in reads at ai-agents
        (`ApprovalsClient.waiting`): the approvals that wait on them, the
        deferrals whose policy names them, the calls the gateway holds for
        them, their own calls an organization holds for its owners, and the
        held calls of the organizations they own, which they settle. A
        call of this conversation, or of another session of this agent, is
        said once: one the person settles is asked with ``ask`` (a turn is
        running, and somebody is at the terminal), else said with how it is
        decided; one they may not settle is said with whom it waits on, and
        never asked. What waits elsewhere is counted, never said as this
        conversation's. A route that refuses is said once, in its own words.
        """
        from agent_runtimes.commands.tool_approvals import (
            APPROVAL_SOURCE,
            ApprovalsError,
            Became,
            stands_of,
        )

        client = self._approvals_client
        entries, unread = await asyncio.to_thread(client.waiting, self._approvals_me)
        # Said when it starts, not at every read while it lasts.
        for sentence in unread:
            if sentence not in self._approvals_unread:
                await say([(f"  {sentence}", STYLE_MUTED)])
        self._approvals_unread = set(unread)
        elsewhere: set[str] = set()
        pending: set[str] = set()
        for entry in entries:
            pending.add(entry.uid)
            if (
                not self.cloud_runtime
                and entry.source == APPROVAL_SOURCE
                and entry.kind == "tool"
                and not entry.held
            ):
                # An agent on this machine asks its own tool approvals as its
                # run reaches them (`_watch_approvals`): not twice.
                continue
            place = self._approval_place(entry)
            if place == APPROVAL_ELSEWHERE:
                if entry.settles:
                    elsewhere.add(entry.uid)
                continue
            first = entry.uid not in self._approvals_said
            self._approvals_said[entry.uid] = (entry, place)
            if place == APPROVAL_HERE and not entry.held:
                # A run of this conversation is silent until it is decided.
                self._approvals_waiting.add(entry.uid)
            asks = ask and entry.settles and entry.uid not in self._approvals_asked
            if first or asks:
                await say(
                    self._approval_lines(
                        entry, place, self._approval_decide_with(entry, asks)
                    )
                )
            if not asks:
                continue
            self._approvals_asked.add(entry.uid)
            approved = await self._ask_approve(
                for_conversation=bool(stands_of(entry.args))
            )
            try:
                status = await asyncio.to_thread(
                    client.settle, entry, approve=approved, note=None
                )
            except ApprovalsError as error:
                # Decided meanwhile elsewhere, or refused: what it became is said below.
                await say([(f"    {error}", STYLE_MUTED)])
                continue
            self._approvals_said.pop(entry.uid, None)
            self._approvals_waiting.discard(entry.uid)
            pending.discard(entry.uid)
            became = Became(status, by=self._approvals_me)
            self._decided(entry, place, became)
            await say(self._approval_decided_lines(entry, place, became))
        if not unread:
            # Decided since, by anyone it waits on: said, and no longer waited on.
            for approval_id in [i for i in self._approvals_said if i not in pending]:
                entry, place = self._approvals_said.pop(approval_id)
                self._approvals_waiting.discard(approval_id)
                became = await asyncio.to_thread(client.became, entry)
                self._decided(entry, place, became)
                await say(self._approval_decided_lines(entry, place, became))
        if elsewhere - self._approvals_elsewhere:
            count = len(elsewhere)
            await say(
                [
                    (
                        f"  {count} more call{'s wait' if count > 1 else ' waits'} on your "
                        "approval elsewhere (another agent or conversation, not this "
                        "one): `agent approvals ls`, or Approvals on datalayer.ai.",
                        STYLE_MUTED,
                    )
                ]
            )
        self._approvals_elsewhere = elsewhere

    def _approval_decide_with(self, entry: Any, asks: bool) -> str:
        """How a call that waits is decided, from where the person is."""
        if not entry.settles:
            return ""
        if asks:
            return "Answer here, or on datalayer.ai."
        if self._can_ask():
            return (
                f"Decide here: /approve {entry.uid} or /reject {entry.uid} "
                "(the start of its id is enough), or on datalayer.ai."
            )
        elsewhere = (
            f"Approve: agent approvals approve {entry.uid}   "
            f"Reject: agent approvals reject {entry.uid}"
        )
        return elsewhere

    async def _follow_feed(
        self,
        *,
        ask: Any,
        say: Any,
        lost_every: float,
        stop: Optional[asyncio.Event] = None,
    ) -> None:
        """Read what waits when ai-agents' live line says something changed (`approvals_feed.follow`).

        The list is read at once, at each connection, at each change, and at
        a modest interval for what is not pushed to this person; every
        ``lost_every`` seconds while the line is lost, which is said once,
        as is its coming back.
        """
        from agent_runtimes.commands.approvals_feed import follow

        async def read() -> None:
            async with self._approvals_lock:
                await self._approvals_round(ask=ask(), say=say)
            self._free_the_prompt()

        async def said(sentence: str) -> None:
            await say([(f"  {sentence}", STYLE_MUTED)])

        await follow(
            self._approvals_feed,
            read,
            said,
            live_every=self.APPROVALS_REREAD_SECONDS,
            lost_every=lost_every,
            stop=stop,
            refused=self._approvals_client.not_an_owner_of,
        )

    async def _watch_cloud_approvals(self, stop_event: asyncio.Event) -> None:
        """Background task of a turn: what waits on an approval, from ai-agents.

        Each call of this conversation that waits is said once
        (`_approvals_round`). A person at the terminal is asked about the ones
        they settle, and the decision goes to ai-agents, which tells the run;
        ``agent --prompt`` lines ask nothing: the call is said with the
        commands that decide it, and waited for, and its decision is said when
        it comes — from ``agent approvals``, the approvals page of
        datalayer.ai, or anyone it waits on. Once the turn is over, what it
        left held is read a last time on those lines, which have no prompt
        to read it at.
        """
        if not await self._approvals_ready(self._say_now):
            return
        await self._follow_feed(
            ask=self._can_ask,
            say=self._say_now,
            lost_every=self.APPROVALS_POLL_SECONDS,
            stop=stop_event,
        )
        if not self.goes_on:
            async with self._approvals_lock:
                await self._approvals_round(ask=False, say=self._say_now)

    async def _watch_turn_approvals(self, stop_event: asyncio.Event) -> None:
        """Watch, for a turn, what waits on an approval: on this machine's runtime, and at ai-agents."""
        watchers = []
        if not self.cloud_runtime:
            watchers.append(self._watch_approvals(stop_event))
        if self.reads_approvals():
            watchers.append(self._watch_cloud_approvals(stop_event))
        await asyncio.gather(*watchers)

    def follow_approvals(self) -> None:
        """At the prompt, keep reading what waits (`_follow_approvals`).

        A call may come to wait while nobody here is in a turn: another
        person's turn in a session of the agent this person owns, a deferral
        whose policy names them, a call of theirs the organization's owner
        settled meanwhile. One reader, started once and again after each turn
        (a turn reads for itself, and asks).
        """
        if self.scripted or not self.reads_approvals():
            return
        if self._approvals_follower is None or self._approvals_follower.done():
            self._approvals_follower = asyncio.create_task(self._follow_approvals())

    async def _follow_approvals(self) -> None:
        """Say above the prompt what comes to wait, and what is decided; decided with ``/approve`` and ``/reject``."""
        if not await self._approvals_ready(self._say_above_prompt):
            return
        await self._follow_feed(
            ask=lambda: False,
            say=self._say_above_prompt,
            lost_every=self.APPROVALS_IDLE_POLL_SECONDS,
        )

    async def _stop_following_approvals(self) -> None:
        """A turn starts: its own watcher reads from here on."""
        follower, self._approvals_follower = self._approvals_follower, None
        if follower is not None:
            follower.cancel()
            await asyncio.gather(follower, return_exceptions=True)

    def _free_the_prompt(self) -> None:
        """Hand the prompt back when the chat has a held call to go on with, and nothing is being typed.

        A line being typed is left alone: sent, it is this person's next
        turn of the session, which makes the approved call by itself.
        """
        if not self._go_on:
            return
        app = getattr(self.prompt_session, "app", None)
        if app is None or not app.is_running or app.current_buffer.text:
            return
        app.exit(result=GO_ON_LINE)

    async def _go_on_now(self) -> None:
        """Go on with this person's own held calls that were approved: say by whom, and send the next turn.

        The runtime makes each approved call once, with the same arguments,
        at the start of the asker's next turn of the session
        (`mcp.held_calls.resume`): this is that turn, sent in the person's own
        session by their own terminal, and said as such.
        """
        settled, self._go_on = self._go_on, []
        who = list(
            dict.fromkeys(
                became.by_words(self._approvals_me) or "who settles it"
                for _, became in settled
            )
        )
        tools = ", ".join(
            dict.fromkeys(entry.tool or "the call" for entry, _ in settled)
        )
        self.status_console.print(
            f"● Approved by {' and '.join(who)}: going on. ({tools})",
            style=STYLE_ACCENT,
            markup=False,
            highlight=False,
        )
        await self.run_turn(GO_ON_MESSAGE)

    async def approvals_now(self) -> bool:
        """Read again what waits, for ``/approvals``, ``/approve`` and ``/reject``; whether it was read."""
        if not await self._approvals_ready(self._say_now):
            return False
        async with self._approvals_lock:
            await self._approvals_round(ask=False, say=self._say_now)
        return True

    async def settle_waiting(
        self, ref: str, *, approve: bool, note: Optional[str] = None
    ) -> None:
        """``/approve`` and ``/reject``: settle the one call of this conversation that ``ref`` names.

        ``ref`` is an id or its start; none is needed when one call waits.
        Only what the person settles is offered: a call that waits on somebody
        else says on whom. ``note`` is kept with the decision, and told to
        whoever asked.
        """
        from agent_runtimes.commands.tool_approvals import ApprovalsError, Became

        if not self.reads_approvals():
            self.status_console.print(NOT_READ_HERE, style=STYLE_MUTED, markup=False)
            return
        if not await self.approvals_now():
            return
        ref = ref.strip()
        named = [
            (entry, place)
            for entry, place in self._approvals_said.values()
            if not ref or entry.uid == ref or entry.uid.startswith(ref)
        ]
        mine = [(entry, place) for entry, place in named if entry.settles]
        say = self.status_console.print
        if not mine:
            for entry, _ in named:
                say(
                    f"  {entry.tool or 'The call'} ({entry.uid}) is not yours to settle: "
                    f"it waits on {entry.waits_on}.",
                    style=STYLE_MUTED,
                    markup=False,
                )
            if not named:
                what = f"'{ref}' names no call" if ref else "No call"
                say(
                    f"  {what} waiting on your approval in this conversation "
                    "(`agent approvals ls` lists every one of yours).",
                    style=STYLE_MUTED,
                    markup=False,
                )
            return
        if len(mine) > 1:
            say(
                f"  {len(mine)} calls wait on your approval: name one by the start of its id.",
                style=STYLE_MUTED,
                markup=False,
            )
            for entry, _ in mine:
                say(f"    {entry.uid}  {entry.tool}", style=STYLE_MUTED, markup=False)
            return
        entry, place = mine[0]
        async with self._approvals_lock:
            try:
                status = await asyncio.to_thread(
                    self._approvals_client.settle, entry, approve=approve, note=note
                )
            except ApprovalsError as error:
                say(f"  {error}", style=STYLE_MUTED, markup=False)
                return
            self._approvals_said.pop(entry.uid, None)
            self._approvals_waiting.discard(entry.uid)
            became = Became(status, note or "", by=self._approvals_me)
            self._decided(entry, place, became)
            await self._say_now(self._approval_decided_lines(entry, place, became))

    async def _ask_approve(self, *, for_conversation: bool = False) -> bool:
        """Ask whether to approve the tool call, ``No`` by default.

        ``for_conversation`` says the approval stands for its tool in this
        conversation (`commands.tool_approvals.stands_of`): the question
        says so.

        Read on the event loop (prompt_toolkit's ``prompt_async``), not in a
        thread: when Ctrl+C stops the turn, cancelling it closes the question,
        and no reader is left behind on stdin to swallow the next line.
        """
        from prompt_toolkit import PromptSession

        try:
            answer = await PromptSession().prompt_async(
                "  Approve for this conversation? [y/N] "
                if for_conversation
                else "  Approve? [y/N] "
            )
        except (KeyboardInterrupt, EOFError):
            # Ctrl+C or Ctrl+D at the question: a key to prompt_toolkit, not a
            # signal; the call is refused, as No.
            return False
        return answer.strip().lower() in ("y", "yes")

    async def _watch_approvals(self, stop_event: asyncio.Event) -> None:
        """Background task: surface pending tool approvals during a run.

        Connects to the server's tool-approvals websocket, watches monitoring
        snapshots for pending approvals, prompts the user to approve or deny
        each one in the terminal, and relays the decision back over the socket
        so the (blocked) run can continue.
        """
        try:
            from websockets.asyncio.client import connect as ws_connect
        except Exception:
            return

        handled: set[str] = set()
        try:
            async with ws_connect(self._approvals_ws_url()) as ws:
                while not stop_event.is_set():
                    try:
                        raw = await asyncio.wait_for(ws.recv(), timeout=0.5)
                    except asyncio.TimeoutError:
                        continue
                    except Exception:
                        break
                    try:
                        msg = json.loads(raw)
                    except Exception:
                        msg = None
                    if not isinstance(msg, dict):
                        continue
                    payload = msg.get("payload") or {}
                    approvals = payload.get("approvals") or []
                    if not isinstance(approvals, list):
                        continue
                    by_id = {
                        a["uid"]: a
                        for a in approvals
                        if isinstance(a, dict) and isinstance(a.get("uid"), str)
                    }
                    # Decided since: said, and no longer waited on.
                    for waiting_id in list(self._approvals_waiting):
                        entry = by_id.get(waiting_id)
                        if entry is not None and entry.get("status") != "pending":
                            self._approvals_waiting.discard(waiting_id)
                            self._say_approval_decided(
                                entry,
                                str(entry.get("status") or "decided"),
                                str(entry.get("note") or ""),
                            )
                    for appr in approvals:
                        if not isinstance(appr, dict):
                            continue
                        approval_id = appr.get("uid")
                        status = appr.get("status")
                        if status != "pending" or not isinstance(approval_id, str):
                            continue
                        if approval_id in handled:
                            continue
                        handled.add(approval_id)
                        if not self._can_ask():
                            # ``agent --prompt`` asks nothing, and a line read
                            # from no terminal is no answer: said, and waited for.
                            self._approvals_waiting.add(approval_id)
                            self._say_approval_waiting(
                                appr,
                                decide_with="Decide it on the runtime (its approvals page).",
                            )
                            continue
                        tool_name = (
                            appr.get("tool_name") or appr.get("toolName") or "tool"
                        )
                        tool_args = appr.get("tool_args") or appr.get("toolArgs") or {}
                        tool_call_id = appr.get("tool_call_id") or appr.get(
                            "toolCallId"
                        )
                        approved = await self._prompt_tool_approval(
                            tool_name,
                            tool_args if isinstance(tool_args, dict) else {},
                        )
                        decision: dict[str, Any] = {
                            "type": "tool_approval_decision",
                            "approvalId": approval_id,
                            "approved": approved,
                        }
                        if isinstance(tool_call_id, str) and tool_call_id:
                            decision["toolCallId"] = tool_call_id
                        try:
                            await ws.send(json.dumps(decision))
                        except Exception:
                            return
        except Exception:
            return

    async def send_message(self, message: str) -> None:
        """Send a message to the agent and stream the response."""
        from ag_ui.core import EventType

        from agent_runtimes.transports.clients import AGUIClient

        self.stats.messages += 1
        self.tool_calls = []  # Reset tool calls for this response
        current_tool_call: Optional[ToolCallInfo] = None
        turn_start = time.monotonic()
        # What the turn's record says (`output.turn_record`), started before
        # anything connects: a turn that fails is said too, with what came.
        # A turn said as JSON or YAML is the only thing on standard output.
        said_whole = self.output in MACHINE_OUTPUTS
        response_text = ""
        turn_input_tokens = 0
        turn_output_tokens = 0
        # What the tools showed (cards, Reactor displays), for json/yaml.
        displays: list[dict[str, Any]] = []
        run_error: Optional[str] = None
        stopped = False

        try:
            # Create or reuse the AG-UI client for conversation history
            if self._agui_client is None:
                from .runtime_auth import runtime_headers

                # The local runtime's token (none for a runtime elsewhere).
                headers: dict[str, str] = runtime_headers()
                if is_session_agui_url(self.agent_url):
                    # A session's turns are signed as the session commands
                    # are: its record is written in the person's name.
                    from agent_runtimes.sessions.presence import CHANNEL_HEADER

                    from .commands.sessions_shared import signing_headers

                    # Said from the terminal: the others see it in its presence.
                    headers = {**signing_headers(self), CHANNEL_HEADER: "cli"}
                self._agui_client = AGUIClient(self.agent_url, headers=headers)
                await self._agui_client.connect()

            client = self._agui_client
            if is_session_agui_url(self.agent_url):
                # The thread is a session of the agent from this message on:
                # what `/pause`, `/swap` and the `/sessions` family act on.
                self.session.session_uid = client.thread_id
                self.session.conversation_id = client.thread_id
                if self.cloud_runtime:
                    # Said with `agent --connect <uid>` if the runtime is
                    # left running when the prompt ends.
                    from agent_runtimes.agent.launch import session_open

                    session_open(self.cloud_runtime, client.thread_id)

            # Show thinking indicator: on a terminal only, nothing animates
            # into a pipe.
            animated = self.console.is_terminal and not said_whole
            if animated:
                from agent_runtimes.chat.spinners import spinning

                with spinning("Thinking…", self.console):
                    # Small delay to let status appear
                    await asyncio.sleep(0.1)
                self.console.print()
            waiting_stop = asyncio.Event()
            waiting_task: Optional[asyncio.Task[None]] = (
                asyncio.create_task(self._animate_waiting_dot(waiting_stop))
                if animated
                else None
            )
            waiting_cleared = False

            async def _clear_waiting_indicator(show_bullet: bool = False) -> None:
                nonlocal waiting_cleared
                if waiting_cleared:
                    return
                waiting_stop.set()
                if waiting_task is not None:
                    try:
                        await waiting_task
                    except Exception:
                        pass
                waiting_cleared = True
                if show_bullet:
                    self.console.print("● ", style=STYLE_PRIMARY, end="")

            stream_input_tokens: Optional[int] = None
            stream_output_tokens: Optional[int] = None
            run_finished = False

            # Watch for pending tool approvals in the background and prompt the
            # user in the terminal. The run blocks server-side until a decision
            # is relayed, so this keeps the terminal interactive during approval.
            approval_stop = asyncio.Event()
            # The reader of the prompt stops: this turn's reads, and asks.
            await self._stop_following_approvals()
            self._approvals_waiting.clear()
            # This turn is the asker's next one: the runtime makes, at its
            # start, the held calls approved before it.
            self._go_on.clear()
            approval_task = asyncio.create_task(
                self._watch_turn_approvals(approval_stop)
            )

            # The answer's text, drawn as Markdown while it streams; held on
            # the instance so that whatever ends the turn closes it.
            answer = self._answer = MarkdownStream(self.console, self.output)
            spoken, self._spoken_line = self._spoken_line, None
            try:
                async for event in client.run(
                    message,
                    forwarded_props={"voice": spoken} if spoken else None,
                    # A run waiting on an approval says nothing until it is decided.
                    keep_waiting=lambda: bool(self._approvals_waiting),
                ):
                    # Extract token usage directly from AG-UI events when available.
                    in_tok, out_tok = self._extract_tokens_from_payload(event.data)
                    if in_tok is not None:
                        stream_input_tokens = in_tok
                    if out_tok is not None:
                        stream_output_tokens = out_tok

                    # The server appends an authoritative ``usage`` event (derived
                    # from pydantic-ai's ``result.usage()``) *after* RUN_FINISHED.
                    # Once that trailing event has been consumed, stop reading.
                    if run_finished and (in_tok is not None or out_tok is not None):
                        break

                    if event.type == EventType.TEXT_MESSAGE_CONTENT:
                        await _clear_waiting_indicator(show_bullet=False)
                        content = event.delta or ""
                        response_text += content
                        # Markdown on a terminal, the text as it comes elsewhere.
                        answer.write(content)

                    elif event.type == EventType.TOOL_CALL_START:
                        await _clear_waiting_indicator(show_bullet=False)
                        answer.end()
                        # Start of a new tool call
                        # Use event properties which handle both camelCase and snake_case
                        tool_call_id = event.tool_call_id or ""
                        tool_name = event.tool_name or "tool"
                        current_tool_call = ToolCallInfo(
                            tool_call_id=tool_call_id,
                            tool_name=tool_name,
                            status="in_progress",
                        )
                        self.tool_calls.append(current_tool_call)
                        tool_num = len(self.tool_calls)
                        self.stats.tool_calls += 1
                        # Show tool call indicator inline with number
                        self.status_console.print()
                        self.status_console.print(
                            f"  ⚙ [{tool_num}] {tool_name}",
                            style=STYLE_SECONDARY,
                            end="",
                            markup=False,
                        )

                    elif event.type == EventType.TOOL_CALL_ARGS:
                        # Accumulate tool arguments
                        if current_tool_call:
                            delta = event.tool_args or ""
                            current_tool_call.args_json += delta

                    elif event.type == EventType.TOOL_CALL_END:
                        # Tool call arguments complete, now executing
                        if current_tool_call:
                            args_summary = current_tool_call.format_args(
                                max_value_len=50
                            )
                            if args_summary:
                                self.status_console.print(
                                    f"({args_summary})",
                                    style=STYLE_MUTED,
                                    end="",
                                    markup=False,
                                )
                            self.status_console.print(" ...", style=STYLE_MUTED)

                    elif event.type == EventType.TOOL_CALL_RESULT:
                        # Tool execution result
                        tool_call_id = event.tool_call_id or ""
                        result = event.tool_result or ""
                        # Find the matching tool call
                        for tc in self.tool_calls:
                            if tc.tool_call_id == tool_call_id:
                                tc.result = str(result) if result else ""
                                tc.status = "complete"
                                # What it shows (a card, a Reactor display) is
                                # drawn here, as the web chat draws it.
                                shown = display_of(tc.result)
                                # Show completion
                                result_preview = (
                                    f"shown: {shown.kind}"
                                    if shown is not None
                                    else tc.result[:80] + "..."
                                    if len(tc.result) > 80
                                    else tc.result
                                )
                                result_preview = result_preview.replace("\n", " ")
                                self.status_console.print(
                                    f"    ✓ {result_preview}",
                                    style=STYLE_ACCENT,
                                    markup=False,
                                )
                                if shown is not None:
                                    displays.append(
                                        {
                                            "tool_call_id": tc.tool_call_id,
                                            "tool_name": tc.tool_name,
                                            **shown.to_dict(),
                                        }
                                    )
                                    if not said_whole:
                                        self.display_console.print(
                                            render_display(shown)
                                        )
                                break
                        current_tool_call = None

                    elif event.type == EventType.RUN_FINISHED:
                        await _clear_waiting_indicator(show_bullet=False)
                        answer.end()
                        # Do not break immediately: the server emits a trailing
                        # ``usage`` event (authoritative pydantic-ai
                        # ``result.usage()``) right after RUN_FINISHED. Mark the run
                        # finished and keep draining so that event is consumed. The
                        # loop stops once the usage tokens are captured (see the
                        # top of the loop) or the SSE stream closes.
                        run_finished = True
                        continue

                    elif event.type == EventType.RUN_ERROR:
                        await _clear_waiting_indicator(show_bullet=False)
                        answer.end()
                        if current_tool_call:
                            current_tool_call.status = "error"
                        if not said_whole:
                            self.console.print()
                        run_error = str(event.error or "")
                        self._failed(f"Error: {event.error}")
                        break
            except asyncio.CancelledError:
                # Ctrl+C stopped the turn (`run_turn`): what it drew is put away
                # before the prompt comes back — the waiting indicator, the
                # approval watcher (and the approval it may be asking), the answer.
                waiting_stop.set()
                approval_stop.set()
                for task in (waiting_task, approval_task):
                    if task is not None:
                        task.cancel()
                await asyncio.gather(
                    *(t for t in (waiting_task, approval_task) if t is not None),
                    return_exceptions=True,
                )
                answer.end()
                raise

            await _clear_waiting_indicator(show_bullet=False)
            answer.end()

            # Stop the approval watcher now that the run is complete: it is
            # left a moment to say what the turn left held, then put away.
            approval_stop.set()
            try:
                await asyncio.wait_for(approval_task, timeout=2.0)
            except (asyncio.TimeoutError, asyncio.CancelledError, Exception):
                pass

            if not said_whole:
                # The answer's last line ends on standard output.
                self.console.print()

            # Show tool calls summary if any occurred
            if self.tool_calls:
                self._show_tool_calls_summary()

            # Fetch updated usage stats
            try:
                from agent_runtimes.context.session import get_agent_context_snapshot

                def _to_int(value: Any, default: int = 0) -> int:
                    try:
                        if value is None:
                            return default
                        return int(value)
                    except Exception:
                        return default

                snapshot = get_agent_context_snapshot(self.agent_id)
                if snapshot is not None:
                    data = snapshot.to_dict()
                    turn_usage = data.get("turnUsage") or {}
                    session_usage = data.get("sessionUsage") or {}

                    # Prefer explicit per-turn usage (most accurate for the footer).
                    turn_input_tokens = _to_int(turn_usage.get("inputTokens"), 0)
                    turn_output_tokens = _to_int(turn_usage.get("outputTokens"), 0)

                    # Highest-priority source: stream events from this exact turn.
                    if stream_input_tokens is not None:
                        turn_input_tokens = stream_input_tokens
                    if stream_output_tokens is not None:
                        turn_output_tokens = stream_output_tokens

                    # Session totals for /status and aggregate tracking.
                    sum_input_tokens = _to_int(data.get("sumResponseInputTokens"), 0)
                    sum_output_tokens = _to_int(data.get("sumResponseOutputTokens"), 0)
                    if sum_input_tokens == 0 and sum_output_tokens == 0:
                        sum_input_tokens = _to_int(
                            session_usage.get("inputTokens"),
                            self.stats.total_input_tokens,
                        )
                        sum_output_tokens = _to_int(
                            session_usage.get("outputTokens"),
                            self.stats.total_output_tokens,
                        )

                    # Fallbacks when turnUsage is not populated by the provider.
                    if turn_input_tokens == 0 and turn_output_tokens == 0:
                        model_input_tokens = _to_int(data.get("modelInputTokens"), 0)
                        model_output_tokens = _to_int(data.get("modelOutputTokens"), 0)
                        if model_input_tokens > 0 or model_output_tokens > 0:
                            turn_input_tokens = model_input_tokens
                            turn_output_tokens = model_output_tokens
                        else:
                            turn_input_tokens = max(
                                0, sum_input_tokens - self.stats.total_input_tokens
                            )
                            turn_output_tokens = max(
                                0, sum_output_tokens - self.stats.total_output_tokens
                            )

                    input_tokens = sum_input_tokens
                    output_tokens = sum_output_tokens
                    self.model_name = (
                        data.get("modelName", self.model_name) or self.model_name
                    )
                    self.context_window = data.get("contextWindow", self.context_window)
                else:
                    input_tokens = self.stats.total_input_tokens
                    output_tokens = self.stats.total_output_tokens
            except Exception:
                input_tokens = self.stats.total_input_tokens
                output_tokens = self.stats.total_output_tokens

            # Final stream fallback if snapshot retrieval failed or was stale.
            if stream_input_tokens is not None:
                turn_input_tokens = stream_input_tokens
            if stream_output_tokens is not None:
                turn_output_tokens = stream_output_tokens

            # Update stats
            self.stats.total_input_tokens = input_tokens
            self.stats.total_output_tokens = output_tokens

            # What this end just showed is not news from the other end: the
            # session sync reads the same history back, and without this the
            # reply the reader has watched arrive is announced to them a
            # second time as something the browser did.
            self.sync.note_local(response_text)

            # Said through this machine's speaker (--speak); a refusal
            # is a sentence, the answer stays written.
            if self.speak and response_text:
                await self._say(response_text)

            # Show token usage line
            usage_line = Text()
            usage_line.append("─" * 80, style=STYLE_MUTED)
            self.status_console.print(usage_line)

            total = turn_input_tokens + turn_output_tokens
            elapsed = time.monotonic() - turn_start
            if elapsed < 60:
                time_str = f"{elapsed:.1f}s"
            else:
                minutes, secs = divmod(elapsed, 60)
                time_str = f"{int(minutes)}m {secs:.0f}s"
            self.status_console.print(
                f"  {self._format_tokens(total)} tokens used · "
                f"{TOKENS_UP} {self._format_tokens(turn_input_tokens)} / "
                f"{TOKENS_DOWN} {self._format_tokens(turn_output_tokens)} · "
                f"{time_str}",
                style=STYLE_MUTED,
            )
            self.status_console.print()

        except asyncio.CancelledError:
            # Stopped (Ctrl+C): no turn to say, the prompt comes back.
            stopped = True
            raise
        except ConnectionRefusedError:
            run_error = "Could not connect to agent server"
            self._failed(f"Error: {run_error}")
        except Exception as e:
            # An HTTP error, a connection that failed, a timeout: the turn is
            # still said, with the text that came before it.
            run_error = str(e) or type(e).__name__
            self._failed(f"Error: {e}")
        finally:
            if said_whole and not stopped:
                # The turn, whole, in the format asked: one object on stdout.
                self.console.print(
                    dump_turn(
                        turn_record(
                            message=message,
                            text=response_text,
                            tool_calls=self.tool_calls,
                            displays=displays,
                            input_tokens=turn_input_tokens,
                            output_tokens=turn_output_tokens,
                            seconds=time.monotonic() - turn_start,
                            model=self.model_name,
                            error=run_error,
                        ),
                        self.output,
                    ),
                    markup=False,
                    highlight=False,
                    soft_wrap=True,
                )
            # An answer cut short (an error, an interrupt) is still closed and drawn.
            if self._answer is not None:
                self._answer.end()
                self._answer = None
            # Ensure the approval watcher is always torn down.
            _appr_task = locals().get("approval_task")
            _appr_stop = locals().get("approval_stop")
            if _appr_stop is not None:
                _appr_stop.set()
            if _appr_task is not None and not _appr_task.done():
                _appr_task.cancel()
                try:
                    await _appr_task
                except (asyncio.CancelledError, Exception):
                    pass

    def _show_tool_calls_summary(self) -> None:
        """Show a brief summary line of tool calls made."""
        if not self.tool_calls:
            return

        completed = sum(1 for tc in self.tool_calls if tc.status == "complete")
        total = len(self.tool_calls)
        tool_names = [tc.tool_name for tc in self.tool_calls[:3]]
        tools_str = ", ".join(tool_names)
        if len(self.tool_calls) > 3:
            tools_str += f" (+{len(self.tool_calls) - 3} more)"

        self.status_console.print(
            f"  ⚙ {completed}/{total} tools executed: {tools_str}",
            style=STYLE_MUTED,
            markup=False,
        )

    async def _say(self, text: str) -> None:
        from agent_runtimes.voice.cli import VoiceRefused

        speaker = self.voice_session().speaker
        if speaker is None:
            return
        try:
            await asyncio.to_thread(speaker.say, text)
        except VoiceRefused as refused:
            self._failed(str(refused))
        except Exception as error:  # noqa: BLE001 - the speaker's own words
            self._failed(f"The answer could not be said: {error}")

    async def run_turn(self, line: str) -> bool:
        """Run one line from the prompt; Ctrl+C stops it and the chat goes on.

        At the prompt Ctrl+C leaves, as /exit does. While the agent thinks or
        answers, it stops the turn: the line's task is cancelled (its stream
        closed, so the answer stops coming) and the prompt comes back. The
        process's own Ctrl+C handler is put back once the turn is over.

        A slash command keeps the process's Ctrl+C: some ask with a blocking
        ``input()`` (``/suggestions``), which holds the event loop, so a loop
        handler could not run until another line unblocked it.

        Returns
        -------
        bool
            False when the line errored or was stopped.
        """
        if line.lstrip().startswith("/"):
            return await self.run_line(line)
        loop = asyncio.get_running_loop()
        turn = asyncio.ensure_future(self.run_line(line))
        stopped = False

        def stop() -> None:
            nonlocal stopped
            if not turn.done():
                stopped = True
                turn.cancel()

        leave = signal.getsignal(signal.SIGINT)
        try:
            loop.add_signal_handler(signal.SIGINT, stop)
        except (NotImplementedError, RuntimeError):
            # No loop signal handlers here (Windows): Ctrl+C keeps leaving.
            return await turn
        try:
            return await turn
        except asyncio.CancelledError:
            if not stopped:
                raise
            # Not a turn: off standard output with json and yaml.
            said = self.preamble_console
            said.print()
            said.print(
                "● Stopped. The agent's answer was cut short.", style=STYLE_MUTED
            )
            return False
        finally:
            loop.remove_signal_handler(signal.SIGINT)
            signal.signal(signal.SIGINT, leave)

    async def run_line(self, line: str) -> bool:
        """Run one line as typed at the prompt: whether it ran without error.

        ``!!code`` runs as Python in the sandbox, ``!command`` in its shell,
        ``/command`` is that slash command (and a prompt it answers is sent),
        and anything else is a message to the agent, whose answer streams to
        the console. The interactive prompt and ``agent --prompt`` both run
        their lines here.

        Parameters
        ----------
        line : str
            The line, as typed.

        Returns
        -------
        bool
            False when the line errored: an unknown command, a runtime that
            does not answer, or an agent whose answer was an error.
        """
        self.last_error = None
        line = line.strip()
        if not line:
            return True
        if line.startswith("!!"):
            await self._handle_sandbox_code(line[2:].lstrip())
        elif line.startswith("!"):
            await self._handle_sandbox_shell(line[1:].lstrip())
        elif line.startswith("/"):
            result = await self.handle_command(line)
            # If a command returned a prompt string, send it to the agent
            if result:
                self.sync.note_local(result)
                await self.send_message(result)
        else:
            self.sync.note_local(line)
            await self.send_message(line)
        return self.last_error is None

    async def run(self) -> None:
        """Run the main TUX loop."""
        self.running = True

        # Fetch initial model info
        try:
            from agent_runtimes.context.session import get_agent_context_snapshot

            snapshot = get_agent_context_snapshot(self.agent_id)
            if snapshot is not None:
                data = snapshot.to_dict()
                model_name = data.get("modelName")
                if model_name:
                    self.model_name = model_name
                self.context_window = data.get("contextWindow", 128000)
        except Exception:
            pass

        # The models the runtime lists, for /models <id> to complete.
        from .commands import models as _models_cmd

        await _models_cmd.prefetch(self)

        self.show_welcome()
        if self.voice:
            # No microphone, no voice: said once, in a sentence.
            problem = self.voice_session().problem()
            if problem:
                self._failed(problem)
            else:
                from agent_runtimes.voice.cli import microphone_name

                self.preamble_console.print(
                    f"● Voice: Ctrl+T to listen with {microphone_name()}, heard "
                    f"{'on this machine' if self.voice_session().hearing.where == 'local' else 'on Datalayer’s servers'}"
                    + (
                        "; answers said aloud "
                        + (
                            "on this machine"
                            if self.voice_session().speaker.where == "local"
                            else "by Datalayer’s speech service"
                        )
                        if self.speak and self.voice_session().speaker is not None
                        else ""
                    )
                    + ".",
                    style=STYLE_MUTED,
                )
                speaker = self.voice_session().speaker
                if speaker is not None and speaker.not_here:
                    # Kokoro is installed but could not speak here.
                    self.preamble_console.print(
                        f"● {speaker.not_here}", style=STYLE_MUTED
                    )
        if self.startup_message:
            # The message carries raw ANSI color codes; parse them so Rich
            # renders the colors instead of printing the escape sequences.
            self.preamble_console.print(Text.from_ansi(self.startup_message))
            self.preamble_console.print()
        if self.resume_at_start:
            # The paused session picked at the start: its conversation
            # loaded, so the first message goes on with it.
            await self.run_line(f"/resume {self.resume_at_start}")

        await self.chat_loop()

    async def chat_loop(self) -> None:
        """Prompt, run the line, again, until the chat is left.

        Ctrl-C and Ctrl-D at the prompt leave, as /exit does. A line that
        fails (a command's own error) is said, in a sentence, and the prompt
        comes back: one broken command does not end the chat, nor ask to
        pause the agent as leaving does.
        """
        self.goes_on = True
        while self.running:
            try:
                if self._go_on:
                    # This person's own held call was approved: the chat goes on.
                    await self._go_on_now()
                    continue
                # Both ends stay live: whatever happened in the browser since
                # the last prompt is shown before this one is drawn.
                await self._show_foreign_turns()
                # What the others in its session say, as they say it.
                self.follow_session_said()
                # What comes to wait on an approval while nobody here is in a turn.
                self.follow_approvals()
                user_input = await self.show_prompt()
                if user_input == GO_ON_LINE:
                    continue

                await self.run_turn(user_input)

            except KeyboardInterrupt:
                self.console.print()
                from .commands import exit as _exit_cmd

                await _exit_cmd.execute(self)
            except EOFError:
                from .commands import exit as _exit_cmd

                await _exit_cmd.execute(self)
            except Exception as error:  # noqa: BLE001 - said, and the chat goes on
                self.console.print(
                    f"● That did not run: {type(error).__name__}: {error}",
                    style=STYLE_WARNING,
                    markup=False,
                )


async def run_tux(
    agent_url: str,
    server_url: str = "http://127.0.0.1:8000",
    agent_id: str = "chat",
    eggs: bool = False,
    jupyter_url: Optional[str] = None,
    extra_suggestions: Optional[list[str]] = None,
    startup_message: Optional[str] = None,
    where: Optional[str] = None,
    voice: bool = False,
    speak: bool = False,
    cloud_runtime: Optional[str] = None,
    resume: Optional[str] = None,
    output: Optional[str] = None,
) -> None:
    """Run the Agent assistant TUX.

    Args:
        agent_url: URL of the AG-UI agent endpoint
        server_url: Base URL of the agent-runtimes server
        agent_id: Agent ID for API calls
        eggs: Enable Easter egg commands
        jupyter_url: Jupyter server URL (only set when sandbox is jupyter)
        extra_suggestions: Additional suggestions provided via --suggestions flag
        startup_message: Optional startup summary line shown right after banner
        where: Where the agent runs when it is not this machine, in words
        output: How the answers are written (`chat.output`)
    """
    tux = CliTux(
        agent_url,
        server_url,
        agent_id,
        eggs=eggs,
        jupyter_url=jupyter_url,
        extra_suggestions=extra_suggestions,
        startup_message=startup_message,
        where=where,
        voice=voice,
        speak=speak,
        cloud_runtime=cloud_runtime,
        output=output,
    )
    # A paused session picked as `agent` started: resumed before the first prompt.
    tux.resume_at_start = resume
    await tux.run()
