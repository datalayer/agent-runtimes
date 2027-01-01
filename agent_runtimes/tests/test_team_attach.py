# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A native agent in a session: invite, approve, and the runner's start.

ai-agents is mocked: the invites' routes answer as ai-agents does. The
runner itself (its sign-in to the MCP server, its waits and answers) is in
``test_team_runner``; here the command that starts it is driven with the
runner stood in for.
"""

from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List

import httpx
import pytest
from agent_teams.mentions import invites
from agent_teams.mentions.invites import Grant
from agent_teams.mentions.proofs import MachineKey, verify_attach_assertion
from typer.testing import CliRunner

AGENT = "01JLEAD000000000000000000A"
SESSION = "01JSESSION0000000000000000"
ADDRESS = f"{AGENT}:{SESSION}"
ATTACHED = "01JATTACHED000000000000000"
KEY = MachineKey.generate()


def _answer(token: str = "att-1", exp: float = 0.0) -> Dict[str, Any]:
    """Answer."""
    return {
        "access_token": token,
        "expires_in": 300,
        "exp": exp or time.time() + 300,
        "invite": {
            "uid": "01JINVITE00000000000000000",
            "session": ADDRESS,
            "sponsor": {"uid": "ann", "name": "Ann"},
            "client": "claude-code",
            "mode": "team",
            "agent_uid": ATTACHED,
            "expires": "2030-01-01T00:00:00+00:00",
            "revoked": False,
            "approved": True,
        },
        "agent": {
            "uid": ATTACHED,
            "name": "Claude Code",
            "emoji": "🤖",
            "client": "claude-code",
        },
    }


@pytest.fixture
def ai_agents(monkeypatch: pytest.MonkeyPatch) -> Iterator[List[httpx.Request]]:
    """
    The invites' routes, as ai-agents answers them.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Points the calls at the stand-in.

    Yields
    ------
    list of httpx.Request
        The calls made.
    """
    calls: List[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        """Answer."""
        calls.append(request)
        path = request.url.path
        if path.endswith("/invites") and request.method == "POST":
            return httpx.Response(200, json={"invite": _answer()["invite"]})
        if path.endswith("/attach/token"):
            return httpx.Response(200, json=_answer("att-1"))
        if path.endswith("/attached/codex") and request.method == "PUT":
            return httpx.Response(403, json={"detail": "Not yours."})
        return httpx.Response(404, json={"detail": "No such invite."})

    monkeypatch.setattr(
        "agent_teams.mentions.service.ai_agents_url", lambda: "http://aa"
    )
    invites.use_transport(httpx.MockTransport(answer))
    yield calls
    invites.use_transport(None)


def test_an_invite_is_one_call_and_its_configs_are_paste_ready(ai_agents: Any) -> None:
    """An invite is one call, holds no code, and its configs are paste ready."""
    made = asyncio.run(invites.invite("tok", ADDRESS.lower(), client="codex", hours=2))
    assert set(made) == {"invite"}
    call = ai_agents[0]
    assert call.url.path == f"/api/ai-agents/v1/agents/sessions/{ADDRESS}/invites"
    assert json.loads(call.content) == {
        "client": "codex",
        "sponsor_uid": "",
        "hours": 2,
    }
    assert call.headers["Authorization"] == "Bearer tok"
    # What is pasted into the agent is the MCP server's address: no session, no key.
    from agent_runtimes.commands.session_attach import direct_configs

    url = "https://mcp.datalayer.run/mcp?only=teams"
    assert direct_configs("codex") == {
        "Codex (~/.codex/config.toml)": f'[mcp_servers.datalayer_teams]\nurl = "{url}"'
    }
    assert direct_configs("claude-code") == {
        "Claude Code": f"claude mcp add --scope user --transport http datalayer-teams '{url}'"
    }
    assert json.loads(direct_configs("copilot")["VS Code (.vscode/mcp.json)"]) == {
        "servers": {"datalayer-teams": {"type": "http", "url": url}}
    }
    assert json.loads(direct_configs("opencode")["OpenCode (opencode.json)"]) == {
        "mcp": {"datalayer-teams": {"type": "remote", "url": url}}
    }
    assert json.loads(direct_configs("cursor")["Cursor (mcp.json)"]) == {
        "mcpServers": {"datalayer-teams": {"url": url}}
    }
    assert list(direct_configs("other").values()) == [url]
    # The page says the same words: one file holds both to them.
    said_by_the_page = json.loads(
        (
            Path(__file__).parents[2] / "src" / "portable" / "team-invite-configs.json"
        ).read_text()
    )
    assert said_by_the_page["url"] == url
    assert said_by_the_page["configs"] == {
        client: [list(pair) for pair in direct_configs(client).items()]
        for client in ("claude-code", "codex", "copilot", "opencode", "cursor", "other")
    }
    for config in ("codex", "claude-code", "copilot", "opencode", "cursor", "other"):
        said = "".join(direct_configs(config).values())
        assert ADDRESS not in said and "attach" not in said


def test_a_wrong_client_or_too_long_an_invite_is_refused_before_any_call(
    ai_agents: Any,
) -> None:
    """A wrong client or too long an invite is refused before any call."""
    with pytest.raises(invites.InvitesRefused, match="client is one of"):
        asyncio.run(invites.invite("tok", ADDRESS, client="emacs"))
    with pytest.raises(invites.InvitesRefused, match="168 hours"):
        asyncio.run(invites.invite("tok", ADDRESS, client="codex", hours=500))
    assert ai_agents == []
    with pytest.raises(invites.InvitesRefused, match="Not yours") as refused:
        asyncio.run(invites.set_attached("tok", "codex"))
    assert refused.value.status == 403


def test_the_token_is_asked_with_the_machines_key_and_nobodys_sign_in(
    ai_agents: Any,
) -> None:
    """The token is asked with an assertion by the machine's key: no bearer, no code."""
    session = "01M8P53TTBQCWPW690WYN6S5HM:01M8NTK3FQCP9VVBF92A2ZXVAH"
    grant = asyncio.run(invites.token(KEY, session.lower(), "claude-code"))
    assert grant.token == "att-1" and grant.address == ADDRESS
    call = ai_agents[-1]
    assert call.url.path == "/api/ai-agents/v1/agents/attach/token"
    assert "Authorization" not in call.headers
    said = json.loads(call.content)
    assert set(said) == {"assertion"}
    asserted = verify_attach_assertion(said["assertion"], action="token")
    assert (asserted.jkt, asserted.session, asserted.client) == (
        KEY.jkt,
        session,
        "claude-code",
    )
    # A session that is no address is refused before any call.
    with pytest.raises(invites.InvitesRefused, match="session"):
        asyncio.run(invites.token(KEY, "nowhere", "claude-code"))
    assert len(ai_agents) == 1


class Cli:
    """`agent sessions attach` and its approval, ai-agents and the runner stood in for."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        from agent_runtimes.commands import session_attach
        from agent_runtimes.commands import sessions as sessions_module

        self.app = sessions_module.app
        self.calls: List[str] = []
        #: What ai-agents answers each ask for a token, in turn; the last one again.
        self.tokens: List[Any] = []
        #: The runner the command made: `(session, agent, mode, whose key)`, None for none.
        self.base: Any = None
        #: What the runner was started with.
        self.driven: List[Any] = []
        self.signed_in = "tok"
        self.terminal = False
        cli = self

        async def token(key: Any, address: str, client: str) -> Grant:
            """A token asked with the machine's key."""
            cli.calls.append(f"token {client}")
            said = cli.tokens.pop(0) if len(cli.tokens) > 1 else cli.tokens[0]
            if isinstance(said, Exception):
                raise said
            return Grant.of(said)

        async def ask_to_join(
            key: Any, address: str, client: str, *, label: str = ""
        ) -> Dict[str, Any]:
            """A request to join."""
            cli.calls.append(f"ask {client} {key.jkt == cli.key().jkt}")
            return {"approval_code": "ABCD-EFGH", "expires_in": 600}

        async def asked(token: str, code: str) -> Dict[str, Any]:
            """What a request asks."""
            cli.calls.append(f"asked {token} {code}")
            return {
                "session": ADDRESS,
                "name": "Release notes",
                "client": "claude-code",
                "label": "ann-laptop",
                "fingerprint": "kLmN0pQrStUvWxYz0123456789",
            }

        async def approve(token: str, code: str) -> Dict[str, Any]:
            """An approval."""
            cli.calls.append(f"approve {token} {code}")
            cli.tokens[:] = [_answer() | {"runtime_url": "https://r1/rt"}]
            return {"invite": _answer()["invite"], "agent": _answer()["agent"]}

        def reached(*args: Any, **kwargs: Any) -> Any:
            """Count a lookup of the session's runtime."""
            cli.calls.append("looked up")
            raise sessions_module.SessionsRefused("Looked up.")

        def signed_in() -> str:
            """The person's sign-in, read."""
            cli.calls.append("sign-in read")
            return cli.signed_in

        class Stood:
            """A runner that waits for nothing."""

            async def aclose(self) -> None:
                """Close nothing."""

        def runner_of(grant: Grant, key: Any, mode: str) -> Any:
            """The runner, made from the grant and the machine's key: nothing asked."""
            cli.base = (grant.address, grant.agent["uid"], mode, key.jkt)
            return Stood()

        async def drive(runner: Any, where: Path, **how: Any) -> None:
            """Start no agent."""
            cli.driven.append((type(runner).__name__, how["driver"], how["sandbox"]))

        self.keys = tmp_path / "keys"
        monkeypatch.setattr(
            invites, "key_path", lambda client: self.keys / f"{client}.key"
        )
        monkeypatch.setattr(invites, "token", token)
        monkeypatch.setattr(invites, "ask_to_join", ask_to_join)
        monkeypatch.setattr(invites, "asked", asked)
        monkeypatch.setattr(invites, "approve", approve)
        monkeypatch.setattr(sessions_module, "_token", signed_in)
        monkeypatch.setattr(sessions_module, "reached_session", reached)
        monkeypatch.setattr(session_attach, "on_terminal", lambda: cli.terminal)
        monkeypatch.setattr(session_attach, "APPROVAL_POLL_S", 0.0)
        monkeypatch.setattr(session_attach, "runner_of", runner_of)
        monkeypatch.setattr("agent_teams.mentions.drive.drive", drive)
        monkeypatch.setattr(session_attach.shutil, "which", lambda name: f"/bin/{name}")

    def key(self) -> MachineKey:
        """The key made on this machine for Claude Code."""
        return MachineKey.load(self.keys / "claude-code.key")

    def run(self, *args: str, typed: str = "") -> Any:
        """Run `agent sessions …`."""
        self.calls.clear()
        self.base = None
        return CliRunner().invoke(self.app, list(args), input=typed)


@pytest.fixture
def cli(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Cli]:
    """
    Stand in for ai-agents and the runner behind `agent sessions attach`.

    Yields
    ------
    Cli
        The command, as a test runs it.
    """
    yield Cli(monkeypatch, tmp_path)


# --- the invites listed -------------------------------------------------------------------


def test_the_list_says_an_invite_past_its_time_has_expired(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`until` is for an invite that stands: one whose time passed is said expired."""
    from agent_runtimes.commands import session_attach
    from agent_runtimes.commands import sessions as sessions_module

    row = {
        "uid": "01JINVITE00000000000000000",
        "client": "codex",
        "sponsor": {"uid": "ann", "name": "Ann"},
        "approved": False,
    }
    at = datetime(2027, 1, 2, 12, 0, tzinfo=timezone.utc).timestamp()
    state = session_attach.invite_state
    assert state({"expires": "2027-01-02T11:59:59+00:00"}, at) == (
        "expired 2027-01-02T11:59:59+00:00"
    )
    assert state({"expires": "2027-01-02T11:00:00Z"}, at) == (
        "expired 2027-01-02T11:00:00Z"
    )
    assert state({"expires": "2027-01-02T18:00:00+00:00"}, at) == (
        "until 2027-01-02T18:00:00+00:00"
    )
    # What ended it first is what is said.
    assert state({"expires": "2027-01-02T11:00:00Z", "revoked": True}, at) == "revoked"
    assert state({"expires": "2027-01-02T11:00:00Z", "ended": True}, at) == (
        "session ended"
    )
    assert state({"expires": "soon"}, at) == "until soon"

    async def listed(token: str, address: str) -> List[Dict[str, Any]]:
        return [
            {**row, "expires": "2020-01-02T18:00:00+00:00"},
            {
                **row,
                "uid": "01JINVITE00000000000000001",
                "expires": "2999-01-02T18:00:00+00:00",
            },
        ]

    monkeypatch.setattr(invites, "invites", listed)
    monkeypatch.setattr(sessions_module, "_token", lambda: "tok")
    said = CliRunner().invoke(sessions_module.app, ["invite", ADDRESS, "--list"])
    assert said.exit_code == 0, said.stderr
    past, standing = said.stdout.splitlines()
    assert past.endswith("expired 2020-01-02T18:00:00+00:00") and "until" not in past
    assert standing.endswith("until 2999-01-02T18:00:00+00:00")


NOT_APPROVED = invites.InvitesRefused(
    "No key of this machine is approved for this session.", 404
)
PENDING = invites.InvitesRefused("Its sponsor has not approved yet.", 409)
ATTACH = ("attach", ADDRESS, "--drive", "claude-code")


def test_the_runner_starts_with_the_key_alone_and_looks_up_no_runtime(cli: Cli) -> None:
    """The machine's key asked once, and nothing else: no sign-in read, no runtime looked up."""
    for said in ("https://r1/rt", "", None):
        # Whether a runtime holds the session is not the runner's to know: it reaches the MCP server.
        cli.tokens = [{**_answer(), "runtime_url": said}]
        done = cli.run(*ATTACH)
        assert done.exit_code == 0, done.stderr
        assert cli.calls == ["token claude-code"]
        assert cli.base == (ADDRESS, ATTACHED, "team", cli.key().jkt)
    assert cli.driven[-1] == ("Stood", "claude-code", "read-only")
    assert "Joined session" in done.stderr and "as Claude Code" in done.stderr
    assert "reads the messages addressed to it" in " ".join(done.stderr.split())
    assert done.stdout == ""
    # The key was made on the machine, in a file only its owner reads.
    kept = cli.keys / "claude-code.key"
    assert kept.stat().st_mode & 0o777 == 0o600
    assert cli.keys.stat().st_mode & 0o777 == 0o700
    # Session mode is said as what it is: the whole session is read.
    answer = _answer()
    answer["invite"]["mode"] = "session"
    cli.tokens = [answer]
    done = cli.run(*ATTACH)
    assert cli.base[2] == "session"
    assert "reads the whole session" in " ".join(done.stderr.split())
    # An invite that says no mode is never read as team mode.
    answer = _answer()
    del answer["invite"]["mode"]
    cli.tokens = [answer]
    done = cli.run(*ATTACH)
    assert done.exit_code == 1 and "says no mode" in " ".join(done.stderr.split())
    assert cli.base is None


def test_attach_is_the_runner_and_nothing_else(cli: Cli) -> None:
    """With no --drive nothing is served: a native agent with its person connects by itself."""
    for args in (("attach", ADDRESS), ("attach", ADDRESS, "--client", "claude-code")):
        done = cli.run(*args)
        said = " ".join(done.stderr.split())
        assert done.exit_code == 1 and "--drive codex, claude-code, agent" in said
        assert "connects to the Datalayer MCP server by itself" in said
        assert cli.calls == [] and not cli.keys.exists() and cli.driven == []
    done = cli.run("attach", ADDRESS, "--drive", "emacs")
    assert done.exit_code == 1 and "not emacs" in done.stderr
    # No local server, no socket and no hook are left to ask for.
    assert cli.run("wait").exit_code == 2
    assert cli.run("attach", ADDRESS, "--server", "http://rt").exit_code == 2


def test_a_key_file_others_can_read_is_refused_and_left(cli: Cli) -> None:
    """A key file that is not its owner's alone is refused, in a sentence, and never replaced."""
    cli.tokens = [{**_answer(), "runtime_url": "https://r1/rt"}]
    assert cli.run(*ATTACH).exit_code == 0
    kept = cli.keys / "claude-code.key"
    before = kept.read_bytes()
    kept.chmod(0o644)
    done = cli.run(*ATTACH)
    assert done.exit_code == 1 and "chmod 600" in done.stderr
    assert cli.calls == [] and kept.read_bytes() == before
    # Nothing of the key is said.
    assert before.hex() not in done.stderr
    kept.chmod(0o600)
    kept.write_text("no key")
    kept.chmod(0o600)
    done = cli.run(*ATTACH)
    assert done.exit_code == 1 and "move it away" in done.stderr
    assert kept.read_text() == "no key"


def test_a_machine_not_approved_started_by_an_agent_says_the_code_and_stops(
    cli: Cli,
) -> None:
    """Started with no terminal: the request is made, its code said on stderr, nothing served."""
    cli.tokens = [NOT_APPROVED]
    done = cli.run(*ATTACH)
    assert done.exit_code == 1 and cli.base is None and cli.driven == []
    assert "agent attached approve ABCD-EFGH" in done.stderr
    assert "not approved for session" in done.stderr and done.stdout == ""
    # Asked with this machine's key; nobody's sign-in read, nothing approved.
    assert cli.calls == ["token claude-code", "ask claude-code True"]


def test_wait_holds_until_the_sponsor_approved_elsewhere(cli: Cli) -> None:
    """--wait asks again until the approval given elsewhere, then attaches."""
    cli.tokens = [
        NOT_APPROVED,
        PENDING,
        PENDING,
        _answer() | {"runtime_url": "https://r1/rt"},
    ]
    done = cli.run(*ATTACH, "--wait")
    assert done.exit_code == 0, done.stderr
    assert cli.base[:2] == (ADDRESS, ATTACHED)
    assert cli.calls == [
        "token claude-code",
        "ask claude-code True",
        "token claude-code",
        "token claude-code",
        "token claude-code",
    ]
    # A refusal while waiting (the request expired, the invite revoked) stops it.
    cli.tokens = [NOT_APPROVED, PENDING, NOT_APPROVED]
    done = cli.run(*ATTACH, "--wait")
    assert done.exit_code == 1 and cli.base is None
    assert "No key of this machine is approved" in done.stderr


def test_on_a_terminal_the_sponsor_is_shown_the_request_and_approves_it(
    cli: Cli,
) -> None:
    """On a terminal: what will read the session is shown, asked, approved with the sign-in."""
    cli.terminal = True
    cli.tokens = [NOT_APPROVED]
    done = cli.run(*ATTACH, typed="y\n")
    assert done.exit_code == 0, done.stderr
    assert (
        "Claude Code on ann-laptop (key kLmN0pQrStUvWxYz) will read all of session "
        f"Release notes ({ADDRESS}) and post in it as your agent." in done.stderr
    )
    assert cli.base[:2] == (ADDRESS, ATTACHED)
    assert cli.calls == [
        "token claude-code",
        "sign-in read",
        "ask claude-code True",
        "asked tok ABCD-EFGH",
        "approve tok ABCD-EFGH",
        "token claude-code",
    ]
    # Declined (the default): nothing approved, nothing served.
    for typed in ("n\n", "\n"):
        cli.tokens = [NOT_APPROVED]
        done = cli.run(*ATTACH, typed=typed)
        assert done.exit_code == 1 and "Not approved" in done.stderr
        assert cli.base is None and not any("approve" in c for c in cli.calls)
    # Signed out: said before anything is asked of ai-agents.
    cli.signed_in, cli.tokens = "", [NOT_APPROVED]
    done = cli.run(*ATTACH, typed="y\n")
    assert done.exit_code == 1 and "datalayer sign in" in done.stderr
    assert cli.calls == ["token claude-code", "sign-in read"]


def test_setup_approves_this_machines_key_and_writes_nothing(
    cli: Cli, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """`agent sessions setup <address>`: the key approved by its sponsor, for the runner."""
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "home"))
    # Not on a terminal and not sure: refused, nothing asked.
    done = cli.run("setup", ADDRESS, "--client", "codex")
    assert done.exit_code == 1 and "--yes" in done.stderr
    assert cli.calls == ["sign-in read"]
    done = cli.run("setup", ADDRESS, "--client", "codex", "--yes")
    assert done.exit_code == 0, done.stderr
    assert cli.calls == [
        "sign-in read",
        "ask codex False",
        "asked tok ABCD-EFGH",
        "approve tok ABCD-EFGH",
    ]
    assert "key is approved for session" in done.stdout
    # Each client has its own key on the machine, and no config of any agent is written.
    assert (cli.keys / "codex.key").stat().st_mode & 0o777 == 0o600
    assert not (tmp_path / "home").exists()
    assert cli.run("setup", ADDRESS, "--no-config").exit_code == 2


def test_attached_approve_shows_the_request_and_approves_as_the_sponsor(
    cli: Cli,
) -> None:
    """`agent attached approve <code>`: shown, asked, approved with the sponsor's sign-in."""
    from agent_runtimes.commands.attached import app as attached_app

    def run(*args: str) -> Any:
        cli.calls.clear()
        return CliRunner().invoke(attached_app, ["approve", *args])

    done = run("ABCD-EFGH")
    assert done.exit_code == 1 and "--yes" in done.stderr
    assert "will read all of session Release notes" in done.stderr
    assert cli.calls == ["sign-in read", "asked tok ABCD-EFGH"]
    done = run("ABCD-EFGH", "--yes")
    assert done.exit_code == 0, done.stderr
    assert cli.calls[-1] == "approve tok ABCD-EFGH"
    assert f"Approved for session {ADDRESS}" in done.stdout
    assert "--revoke 01JINVITE00000000000000000" in done.stdout


def test_a_revoke_says_what_became_of_the_agents_connection(
    cli: Cli, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A revoke says what ai-agents answered of the connection: closed, none held, or not told."""
    from agent_runtimes.commands import session_attach

    for closed, said in (
        (True, "connection was closed"),
        (False, "held no connection"),
        (None, "within 5 minutes"),
    ):

        async def revoke(
            token: str, address: str, uid: str, closed: Any = closed
        ) -> Dict[str, Any]:
            """A revoked invite."""
            return {**_answer()["invite"], "revoked": True, "closed": closed}

        monkeypatch.setattr(invites, "revoke", revoke)
        done = cli.run("invite", ADDRESS, "--revoke", "01JINVITE00000000000000000")
        assert done.exit_code == 0, done.stderr
        assert said in done.stdout.replace("\n", " ")
    assert session_attach.CLOSED[None] in done.stdout.replace("\n", " ")
