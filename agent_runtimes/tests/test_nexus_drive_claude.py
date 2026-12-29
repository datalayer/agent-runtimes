# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""``agent sessions attach --drive claude-code``: Claude Code answers the mentions.

Claude Code is a stand-in script taking ``claude -p``'s arguments: it prints
one JSON result (its ``session_id``, a new one or the one resumed) and
records what it was given. A session named in ``FAKE_CLAUDE_BROKEN`` cannot
be resumed.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

import pytest

from agent_runtimes.nexus import drive as driving
from agent_runtimes.nexus.attach import AttachRefused
from agent_runtimes.tests.test_nexus_drive_codex import (
    LIMIT_S,
    Session,
    _bridge,
    _mention,
    _posts,
    _until,
)

FAKE_CLAUDE = """#!{python}
import json, os, sys, uuid
args = sys.argv[1:]
resumed = args[args.index("--resume") + 1] if "--resume" in args else None
prompt = sys.stdin.read()
log = os.environ["FAKE_CLAUDE_LOG"]
if resumed and resumed in os.environ.get("FAKE_CLAUDE_BROKEN", "").split(","):
    print(json.dumps({{"type": "result", "is_error": True, "result": "No conversation found"}}))
    sys.exit(1)
session = resumed or str(uuid.uuid4())
with open(log, "a") as f:
    f.write(json.dumps({{
        "args": args,
        "prompt": prompt,
        "env": sorted(k for k in os.environ if "DATALAYER" in k or k == "ANTHROPIC_API_KEY"),
        "cwd": os.getcwd(),
        "resumed": resumed,
        "session": session,
    }}) + "\\n")
print(json.dumps({{"type": "result", "is_error": False, "session_id": session,
                   "result": "Claude says " + str(len(prompt))}}))
"""


@pytest.fixture
def claude(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A stand-in ``claude`` on disk; its log next to it."""
    script = tmp_path / "claude"
    script.write_text(FAKE_CLAUDE.format(python=sys.executable))
    script.chmod(0o755)
    monkeypatch.setenv("FAKE_CLAUDE_LOG", str(tmp_path / "log.jsonl"))
    monkeypatch.setenv("DATALAYER_API_KEY", "dl-secret")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-own")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    return script


def _runs(claude: Path) -> List[Dict[str, Any]]:
    log = claude.parent / "log.jsonl"
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text().splitlines()]


async def _drive(bridge: Any, cwd: Path, claude: Path, check: Any) -> None:
    task = asyncio.ensure_future(
        driving.drive(
            bridge,
            cwd,
            program=str(claude),
            state=cwd / "attached",
            driver="claude-code",
        )
    )
    try:
        await _until(check)
    finally:
        bridge.stopped = "Attached no more."
        bridge._arrived.set()
        with pytest.raises(AttachRefused):
            await asyncio.wait_for(task, 5.0)


def test_claude_code_answers_then_resumes_its_session(
    claude: Path, tmp_path: Path
) -> None:
    """The first mention starts a Claude Code session, the next resumes it; no Datalayer variable reaches it."""
    runtime = Session()

    async def run() -> None:
        bridge = _bridge(runtime)
        assert bridge.heard(_mention("a" * 32))
        await _drive(bridge, tmp_path, claude, lambda: len(_posts(runtime)) == 1)
        bridge = _bridge(runtime)
        runtime.say("x9", "and now?")
        assert bridge.heard(_mention("b" * 32))
        await _drive(bridge, tmp_path, claude, lambda: len(_posts(runtime)) == 2)

    asyncio.run(asyncio.wait_for(run(), LIMIT_S))
    first, second = _posts(runtime)
    assert first["external_event_id"] == "a" * 32
    assert first["text"].startswith("Claude says ")
    one, two = _runs(claude)
    assert one["args"] == [
        "-p",
        "--output-format",
        "json",
        "--permission-mode",
        "default",
        "--strict-mcp-config",
    ]
    assert one["env"] == ["ANTHROPIC_API_KEY"]
    assert one["cwd"] == str(tmp_path)
    assert two["resumed"] == one["session"]
    assert "and now?" in two["prompt"]
    [kept] = list((tmp_path / "attached").glob("*.claude-code.json"))
    assert json.loads(kept.read_text())["thread"] == one["session"]


def test_a_session_claude_code_cannot_resume_starts_anew(
    claude: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A resume refused before any turn starts a new Claude Code session, and the answer still lands."""
    runtime = Session()
    state = tmp_path / "attached"
    state.mkdir()
    bridge = _bridge(runtime)
    driving._keep(
        driving.codex_state_path(bridge.address, state, "claude-code"),
        bridge.address,
        tmp_path,
        "gone-session",
        "x1",
    )
    monkeypatch.setenv("FAKE_CLAUDE_BROKEN", "gone-session")

    async def run() -> None:
        assert bridge.heard(_mention("c" * 32))
        await _drive(bridge, tmp_path, claude, lambda: _posts(runtime))

    asyncio.run(asyncio.wait_for(run(), LIMIT_S))
    [posted] = _posts(runtime)
    assert posted["text"].startswith("Claude says ")
    [ran] = _runs(claude)
    assert ran["resumed"] is None


def test_workspace_write_accepts_edits() -> None:
    """workspace-write runs Claude Code in acceptEdits; a sandbox not offered is refused."""
    assert "acceptEdits" in driving.claude_command("claude", "workspace-write")
    assert driving.claude_command("claude", "read-only", "abc")[-2:] == [
        "--resume",
        "abc",
    ]
    with pytest.raises(ValueError):
        driving.claude_command("claude", "danger-full-access")
