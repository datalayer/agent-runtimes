# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An agent's computer: what its agent is given of it,
what it holds, and who has it.

Its computer is the sandbox its agent runs on. Three permissions of its
agent spec say what the agent may do there, each off until it is turned on:

- **shell**: run code of its own on it — `execute_code` (Codemode);
- **files**: read and write its files — `list_computer_files`,
  `read_computer_file`, `write_computer_file`, given here
  (`computer_toolset`);
- **browse**: use the browser on it — `open_page`, `read_page`,
  `page_screenshot`, which read, and `click_on_page`, `type_on_page`, which
  act, given here (`browser_toolset`): a headless Chromium in the runtime's
  container (`browser.py`).

A part that is off gives no tool: the agent is never shown one
(`AgentRulesCapability.prepare_tools`, beside what its connections give).

A script of a skill runs on its computer too (`run_skill_script`), and is no
part of its shell: the agent writes none of it. It names a script a skill
declares and gives it arguments, as a command line; agent-skills runs that
file and no other. So the agent is lent it when its agent spec names skills,
its shell on or off (`SKILL_SCRIPT_TOOLS`, `computer_gives`).

A person may **take over** its computer: what runs on it is interrupted, and
every call its agent makes to a tool of its computer waits until they **hand
it back** (`wait_until_handed_back`). Meanwhile the person runs code on it
themselves (`run_as_person`), and clicks and types in its browser
(`ensure_holder`, the routes).

What the person sees of it — its files, read-only, and what was run on it — is
read here too, from its working directory only: a path that leaves it is
refused.
"""

from __future__ import annotations

import asyncio
import functools
import time
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Dict, FrozenSet, List, Mapping, Optional

from agent_runtimes.guardrails.credentials import cut
from agent_runtimes.types import AgentSpec

#: The parts of a computer, in the order a person reads them.
PARTS: tuple[str, ...] = ("browse", "files", "shell")

#: Tools that run code the agent writes on its computer: its shell.
SHELL_TOOLS: FrozenSet[str] = frozenset({"execute_code"})

#: The tool that runs a script a skill declares, with the arguments the agent
#: gives it: never code of the agent's own, so no tool of its shell.
SKILL_SCRIPT_TOOLS: FrozenSet[str] = frozenset({"run_skill_script"})

#: Every tool that runs code on the agent's computer.
CODE_TOOLS: FrozenSet[str] = SHELL_TOOLS | SKILL_SCRIPT_TOOLS

#: The tools of its files, and what each does (by action class).
FILE_CLASSES: Mapping[str, List[str]] = {
    "list_computer_files": ["read"],
    "read_computer_file": ["read"],
    "write_computer_file": ["write"],
}
FILE_TOOLS: FrozenSet[str] = frozenset(FILE_CLASSES)

#: The tools of its browser, and what each does: opening a page and looking
#: at it reads; a click or typing may submit a form, so it acts.
BROWSE_CLASSES: Mapping[str, List[str]] = {
    "open_page": ["read"],
    "read_page": ["read"],
    "page_screenshot": ["read"],
    "click_on_page": ["write"],
    "type_on_page": ["write"],
}
BROWSE_TOOLS: FrozenSet[str] = frozenset(BROWSE_CLASSES)

#: What each tool of its computer that is not code does.
COMPUTER_CLASSES: Mapping[str, List[str]] = {**FILE_CLASSES, **BROWSE_CLASSES}

#: The tools of each part.
PART_TOOLS: Mapping[str, FrozenSet[str]] = {
    "browse": BROWSE_TOOLS,
    "files": FILE_TOOLS,
    "shell": SHELL_TOOLS,
}

#: The most of a file read or downloaded, as a file given to a session.
FILE_LIMIT = 25 * 1024 * 1024

#: The most of a file's text an agent is told.
TEXT_LIMIT = 120_000

#: How often a call waiting for the computer looks again.
WAIT_STEP = 0.2


class ComputerRefused(RuntimeError):
    """Why the computer cannot do what was asked, in a sentence, with a status."""

    def __init__(self, status: int, reason: str):
        """Keep the status and the sentence."""
        super().__init__(reason)
        self.status = status
        self.reason = reason


# --- what it may do --------------------------------------------------------------


def part_of(tool_name: str) -> Optional[str]:
    """The part of the computer a tool uses, or None for a tool of no computer."""
    for part, tools in PART_TOOLS.items():
        if tool_name in tools:
            return part
    return None


def parts_on(app: AgentSpec) -> Dict[str, bool]:
    """Each part of its computer, on or off."""
    computer = app.permissions.computer
    return {part: bool(getattr(computer, part)) for part in PARTS}


def has_computer(app: AgentSpec) -> bool:
    """Whether its agent uses a computer at all: a part of it is on."""
    return any(parts_on(app).values())


def on_its_computer(tool_name: str) -> bool:
    """Whether a tool works on the agent's computer: one of a part, or a skill's script."""
    return part_of(tool_name) is not None or tool_name in SKILL_SCRIPT_TOOLS


def computer_gives(app: AgentSpec, tool_name: str) -> bool:
    """Whether its computer gives the agent a tool.

    Always for a tool of no computer; for one of a part, only when that part
    is on; for the runner of a skill's scripts, when its agent spec names
    skills (or its shell is on, which runs any code).
    """
    if tool_name in SKILL_SCRIPT_TOOLS:
        return bool(app.skills) or parts_on(app)["shell"]
    part = part_of(tool_name)
    return part is None or parts_on(app)[part]


# --- who has it --------------------------------------------------------------------


@dataclass(frozen=True)
class Holder:
    """A person who took an agent's computer over."""

    kind: str
    uid: str
    since: float

    def describe(self) -> Dict[str, Any]:
        """Say it as the routes do."""
        return {"kind": self.kind, "uid": self.uid, "since": self.since}


#: The computers taken over, by agent id.
_HELD: Dict[str, Holder] = {}


def holder_of(agent_id: str) -> Optional[Holder]:
    """Who has taken an agent's computer over, or None while its agent has it."""
    return _HELD.get(agent_id)


def take_over(agent_id: str, kind: str, uid: str) -> Dict[str, Any]:
    """A person takes an agent's computer: what runs on it is interrupted.

    Raises
    ------
    ComputerRefused
        When somebody else has it.
    """
    held = _HELD.get(agent_id)
    if held is not None and (held.kind, held.uid) != (kind, uid):
        raise ComputerRefused(409, "Somebody else has taken this computer over.")
    holder = held or Holder(kind=kind, uid=uid, since=time.time())
    _HELD[agent_id] = holder
    return {"held": holder.describe(), "interrupted": _interrupt(agent_id)}


def hand_back(agent_id: str, kind: str, uid: str) -> None:
    """Give an agent its computer back: its waiting calls go on.

    Raises
    ------
    ComputerRefused
        When somebody else has it; a computer nobody took is already its agent's.
    """
    held = _HELD.get(agent_id)
    if held is None:
        return
    if kind != "local" and (held.kind, held.uid) != (kind, uid):
        raise ComputerRefused(409, "Somebody else has taken this computer over.")
    _HELD.pop(agent_id, None)


def forget_holders() -> None:
    """Every computer back to its agent (a runtime restarting, a test)."""
    _HELD.clear()


async def wait_until_handed_back(agent_id: Optional[str]) -> None:
    """Wait while a person has the agent's computer."""
    if not agent_id:
        return
    while agent_id in _HELD:
        await asyncio.sleep(WAIT_STEP)


# --- the sandbox ---------------------------------------------------------------------


def _manager() -> Any:
    """The runtime's sandbox manager."""
    from agent_runtimes.services.code_sandbox_manager import get_code_sandbox_manager

    return get_code_sandbox_manager()


def sandbox_of(agent_id: str) -> Any:
    """The sandbox an agent runs its code in: its own, else the runtime's."""
    manager = _manager()
    return manager.get_agent_sandbox(agent_id) or manager.get_managed_sandbox()


def started(agent_id: str) -> bool:
    """Whether the agent's computer is running, without starting it."""
    manager = _manager()
    if manager.get_agent_sandbox(agent_id) is not None:
        return True
    return bool(manager.get_managed_sandbox().is_started)


def _interrupt(agent_id: str) -> bool:
    """Interrupt what runs on the agent's computer; whether something was."""
    if not started(agent_id):
        return False
    sandbox = sandbox_of(agent_id)
    if not sandbox.is_executing:
        return False
    return bool(sandbox.interrupt())


def inside(path: str) -> str:
    """A path of its working directory, as given; refused when it leaves it.

    Raises
    ------
    ComputerRefused
        For an absolute path, or one that goes up out of it.
    """
    text = (path or ".").strip() or "."
    pure = PurePosixPath(text)
    if pure.is_absolute() or ".." in pure.parts:
        raise ComputerRefused(
            400, f"{text} is not in its working directory: give a path inside it."
        )
    return str(pure)


def list_files(agent_id: str, path: str = ".") -> List[Dict[str, Any]]:
    """What a directory of the agent's computer holds, directories first."""
    where = inside(path)
    if not started(agent_id):
        return []
    try:
        found = sandbox_of(agent_id).files.list(where)
    except FileNotFoundError:
        raise ComputerRefused(404, f"There is no directory {where}.") from None
    entries = [
        {
            "name": info.name,
            "path": str(PurePosixPath(where) / info.name),
            "type": "directory" if info.is_directory else "file",
            "size": int(info.size),
            "modified": float(info.modified),
        }
        for info in found
    ]
    return sorted(entries, key=lambda item: (item["type"] != "directory", item["name"]))


def read_file(agent_id: str, path: str) -> bytes:
    """A file of the agent's computer, whole, up to the limit.

    Raises
    ------
    ComputerRefused
        When there is no such file, or it is too large.
    """
    where = inside(path)
    if where == "." or not started(agent_id):
        raise ComputerRefused(404, f"There is no file {where}.")
    files = sandbox_of(agent_id).files
    if not files.exists(where):
        raise ComputerRefused(404, f"There is no file {where}.")
    try:
        content = files.read_bytes(where)
    except OSError:
        # A directory, a file it may not open, or one removed since it was looked for.
        raise ComputerRefused(404, f"{where} cannot be read.") from None
    if len(content) > FILE_LIMIT:
        raise ComputerRefused(
            413, f"{where} is larger than {FILE_LIMIT // (1024 * 1024)} MB."
        )
    return bytes(content)


def ensure_holder(agent_id: str, kind: str, uid: str) -> None:
    """Refuse anybody but the person who took the computer over.

    Raises
    ------
    ComputerRefused
        When they have not taken it over.
    """
    held = _HELD.get(agent_id)
    if held is None or (held.kind, held.uid) != (kind, uid):
        raise ComputerRefused(409, "Take the computer over first: its agent has it.")


def run_as_person(agent_id: str, kind: str, uid: str, code: str) -> Dict[str, Any]:
    """Code a person who took the computer over runs on it, and what it said.

    Raises
    ------
    ComputerRefused
        When they have not taken it over.
    """
    ensure_holder(agent_id, kind, uid)
    result = sandbox_of(agent_id).run_code(code)
    error = ""
    if not result.execution_ok:
        error = str(result.execution_error or "It did not run.")
    elif result.code_error is not None:
        error = str(result.code_error)
    return {
        "stdout": result.logs.stdout_text,
        "stderr": result.logs.stderr_text,
        "error": error,
    }


# --- what its agent is given ---------------------------------------------------------


def computer_toolset(app: AgentSpec, agent_id: Optional[str]) -> Any:
    """The tools of its files, when its files are on; None otherwise."""
    if not parts_on(app)["files"] or not agent_id:
        return None
    from pydantic_ai.toolsets import FunctionToolset

    def answering(tool: Callable[..., str]) -> Callable[..., str]:
        """Answer why it was refused, which the agent goes on from: raised, it ends the turn."""

        @functools.wraps(tool)
        def answered(*args: Any, **kwargs: Any) -> str:
            try:
                return tool(*args, **kwargs)
            except ComputerRefused as refused:
                return refused.reason

        return answered

    def list_computer_files(path: str = ".") -> str:
        """List a directory of your computer's working directory (`.` for its top)."""
        entries = list_files(agent_id, path)
        if not entries:
            return f"{inside(path)} is empty."
        return "\n".join(
            f"{entry['path']}/"
            if entry["type"] == "directory"
            else f"{entry['path']} ({entry['size']:,} bytes)"
            for entry in entries
        )

    def read_computer_file(path: str) -> str:
        """Read a text file of your computer's working directory."""
        content = read_file(agent_id, path)
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError:
            return f"{inside(path)} is not a text file."
        if len(text) > TEXT_LIMIT:
            return (
                cut(text, TEXT_LIMIT)
                + f"\n… ({len(text) - TEXT_LIMIT:,} characters more)"
            )
        return text

    def write_computer_file(path: str, content: str) -> str:
        """Write a text file in your computer's working directory."""
        where = inside(path)
        if where == ".":
            raise ComputerRefused(400, "Name the file to write.")
        try:
            sandbox_of(agent_id).files.write(where, content)
        except OSError as error:
            raise ComputerRefused(409, f"Not written: {where} ({error}).") from None
        return f"Written: {where} ({len(content.encode('utf-8')):,} bytes)."

    return FunctionToolset(
        [
            answering(list_computer_files),
            answering(read_computer_file),
            answering(write_computer_file),
        ],
        id="computer",
    )


def browser_toolset(app: AgentSpec, agent_id: Optional[str]) -> Any:
    """The tools of its browser, when browse is on; None otherwise."""
    if not parts_on(app)["browse"] or not agent_id:
        return None
    from pydantic_ai import BinaryContent, ToolReturn
    from pydantic_ai.toolsets import FunctionToolset

    from agent_runtimes.agents.browser import HEIGHT, WIDTH, PageSeen, browser_of

    def said(page: PageSeen, done: str = "") -> str:
        head = f"{done}{page.title or 'Untitled'} — {page.url}"
        return f"{head}\n\n{page.text}" if page.text else head

    async def open_page(url: str) -> str:
        """Open a web page (an http or https address) in your computer's
        browser, and read its title and text.
        """
        return said(await (await browser_of(agent_id)).open(url), "Opened: ")

    async def read_page() -> str:
        """Read the page open in your computer's browser: its address, title
        and text.
        """
        return said(await (await browser_of(agent_id)).read())

    async def page_screenshot():  # type: ignore[no-untyped-def]
        """Take a screenshot of the page open in your computer's browser."""
        browser = await browser_of(agent_id)
        page = await browser.read()
        png = await browser.screenshot()
        return ToolReturn(
            return_value=(
                f"Screenshot of {page.title or 'Untitled'} — {page.url} "
                f"({WIDTH}×{HEIGHT}, {len(png):,} bytes)."
            ),
            content=[BinaryContent(data=png, media_type="image/png")],
        )

    async def click_on_page(selector: str) -> str:
        """Click what a CSS selector finds on the page open in your computer's
        browser (a link, a button), and read the page after.
        """
        browser = await browser_of(agent_id)
        return said(await browser.click(selector), "Clicked; now: ")

    async def type_on_page(selector: str, text: str, submit: bool = False) -> str:
        """Type text in the field a CSS selector finds on the page open in your
        computer's browser; `submit` presses Enter after it.
        """
        browser = await browser_of(agent_id)
        return said(await browser.type(selector, text, submit), "Typed; now: ")

    return FunctionToolset(
        [open_page, read_page, page_screenshot, click_on_page, type_on_page],
        id="computer-browser",
    )


__all__ = [
    "BROWSE_CLASSES",
    "BROWSE_TOOLS",
    "CODE_TOOLS",
    "COMPUTER_CLASSES",
    "FILE_CLASSES",
    "FILE_TOOLS",
    "PARTS",
    "PART_TOOLS",
    "SHELL_TOOLS",
    "SKILL_SCRIPT_TOOLS",
    "ComputerRefused",
    "Holder",
    "browser_toolset",
    "computer_gives",
    "computer_toolset",
    "ensure_holder",
    "forget_holders",
    "hand_back",
    "has_computer",
    "holder_of",
    "inside",
    "list_files",
    "on_its_computer",
    "part_of",
    "parts_on",
    "read_file",
    "run_as_person",
    "sandbox_of",
    "started",
    "take_over",
    "wait_until_handed_back",
]


# --- the repository it is lent ------------------------------------------------------

#: How long a `git` command asked about the workspace may take.
GIT_TIMEOUT = 30.0


def _git(root: Path, *args: str) -> str:
    """A `git` command on the workspace, its output; refused when it fails."""
    import subprocess

    try:
        done = subprocess.run(
            ["git", "-c", f"safe.directory={root}", "-C", str(root), *args],
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ComputerRefused(
            503, f"git did not answer about {root}: {error}."
        ) from None
    if done.returncode != 0:
        raise ComputerRefused(
            409,
            f"The workspace ({root}) is not a checkout of the repository it is lent: "
            f"{cut((done.stderr or done.stdout).strip(), 200)}",
        )
    return done.stdout


def repository_state(app: AgentSpec, workspace: Path) -> Dict[str, Any]:
    """The repository an agent is lent, as its workspace holds it now.

    Its URL and pinned revision, the workspace's HEAD, whether HEAD is that
    revision, and the lines of ``git status --porcelain`` — what changed and
    what is new, by path; never what a file holds.

    Raises
    ------
    ComputerRefused
        404 when it is lent no repository; 409 when the workspace is not a
        checkout; 503 when git does not answer.
    """
    repository = app.permissions.computer.repository
    if repository is None:
        raise ComputerRefused(404, f"{app.name} is lent no repository.")
    root = workspace.resolve()
    if not (root / ".git").exists():
        raise ComputerRefused(
            409,
            f"The workspace ({root}) is not a checkout of the repository it is lent.",
        )
    head = _git(root, "rev-parse", "HEAD").strip()
    status = _git(root, "status", "--porcelain=v1")
    return {
        "url": repository.url,
        "revision": repository.revision,
        "head": head,
        "atRevision": head == repository.revision,
        "changes": [line for line in status.splitlines() if line.strip()],
    }
