# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The runner of a native agent: signed in to the MCP server with its machine's key, on the team tools.

Nothing is on the network: the identity service is a mock transport that
verifies what a sign-in sends, the MCP server is a stand-in that answers the
team tools and counts them, and the agent started for each message is a
local one that answers in text.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs

import httpx
import jwt
import pytest
from agent_teams.mentions import drive as driving
from agent_teams.mentions import host as mentions_host
from agent_teams.mentions.attach import AttachRefused
from agent_teams.mentions.proofs import MachineKey, verify_http_proof

from agent_runtimes.mcp.auth.machine import CLIENT_ASSERTION_TYPE, MachineAuthError
from agent_runtimes.mcp.auth.runner_key import RunnerKeyAuth, RunnerSignIn
from agent_runtimes.mcp.team_client import TeamClient, TeamRefusal, TeamUnreachable
from agent_runtimes.sessions.runner import RECONNECTS, Runner

AGENT = "01JLEAD000000000000000000A"
SESSION = "01JSESSION0000000000000000"
ADDRESS = f"{AGENT}:{SESSION}"
ATTACHED = "01JATTACHED000000000000000"
IAM = "https://iam.test"
MCP = "https://mcp.test/mcp"
KEY = MachineKey.generate()


class Iam:
    """The identity service's token endpoint: it checks what a runner sends, and counts."""

    def __init__(self) -> None:
        self.now = 1_800_000_000.0
        self.asked: List[Dict[str, str]] = []
        self.answers: List[Any] = []

    def clock(self) -> float:
        """The time."""
        return self.now

    def __call__(self, request: httpx.Request) -> httpx.Response:
        said = {
            name: values[0]
            for name, values in parse_qs(request.content.decode()).items()
        }
        self.asked.append(said)
        assert str(request.url) == f"{IAM}/api/iam/v1/oauth/token"
        assert "Authorization" not in request.headers
        # The assertion is the runner's, signed with the machine's key, for the issuer.
        header = jwt.get_unverified_header(said["client_assertion"])
        assert header["alg"] == "EdDSA" and header["jwk"] == KEY.jwk
        claims = jwt.decode(
            said["client_assertion"], options={"verify_signature": False}
        )
        assert claims["iss"] == claims["sub"] == f"runner:{ATTACHED}"
        assert claims["aud"] == f"{IAM}/api/iam/v1/oauth"
        assert claims["exp"] - claims["iat"] == 300 and claims["jti"]
        # A proof of the key beside it: the token is bound to that key.
        proof = jwt.decode(request.headers["DPoP"], options={"verify_signature": False})
        assert proof["htm"] == "POST" and proof["htu"] == str(request.url)
        assert jwt.get_unverified_header(request.headers["DPoP"])["typ"] == "dpop+jwt"
        if self.answers:
            return self.answers.pop(0)
        return httpx.Response(
            200,
            json={
                "access_token": f"tok-{len(self.asked)}",
                "token_type": "DPoP",
                "expires_in": 300,
                "scope": "teams:read teams:message",
                "refresh_token": "never-kept",
            },
        )


def _sign_in(iam: Iam) -> RunnerSignIn:
    return RunnerSignIn(
        agent_uid=ATTACHED,
        session=ADDRESS.lower(),
        key=KEY,
        iam_url=IAM,
        resource=f"{MCP}?only=teams",
        transport=httpx.MockTransport(iam),
        clock=iam.clock,
    )


# --- the sign-in ---------------------------------------------------------------------------


def test_the_runner_signs_in_with_the_machines_key_for_one_session() -> None:
    """client_credentials, an assertion by the key, the session, the MCP server, the two scopes."""
    iam = Iam()
    sign_in = _sign_in(iam)
    token = asyncio.run(sign_in.token())
    assert token.access_token == "tok-1" and token.token_type == "DPoP"
    # No refresh token is kept, whatever was sent.
    assert token.refresh_token is None
    said = iam.asked[0]
    assert said["grant_type"] == "client_credentials"
    assert said["client_id"] == f"runner:{ATTACHED}"
    assert said["client_assertion_type"] == CLIENT_ASSERTION_TYPE
    assert said["resource"] == MCP and said["scope"] == "teams:read teams:message"
    assert said["session"] == ADDRESS
    # Nothing of the key or the token is in what is said of the sign-in.
    assert "tok-1" not in repr(sign_in) and KEY.jkt in repr(sign_in)


def test_one_sign_in_serves_every_call_until_60_s_before_its_end() -> None:
    """A token asked once is reused; it is asked again 60 seconds before its end, by the key alone."""
    iam = Iam()
    sign_in = _sign_in(iam)

    async def calls(count: int) -> List[Dict[str, str]]:
        return [
            await sign_in.headers("POST", f"{MCP}?only=teams") for _ in range(count)
        ]

    first = asyncio.run(calls(50))
    assert sign_in.sign_ins == 1 and len(iam.asked) == 1
    # Each call carries the token and a proof of its own, made here: used once.
    proofs = set()
    for headers in first:
        assert headers["Authorization"] == "DPoP tok-1"
        proof = verify_http_proof(
            headers["DPoP"],
            method="POST",
            url=MCP,
            token="tok-1",
            jkt=KEY.jkt,
            now=iam.now,
        )
        proofs.add(proof.replay_key)
    assert len(proofs) == 50
    iam.now += 239
    asyncio.run(calls(5))
    assert sign_in.sign_ins == 1
    iam.now += 1
    renewed = asyncio.run(calls(5))
    assert sign_in.sign_ins == 2 and renewed[0]["Authorization"] == "DPoP tok-2"

    async def together() -> None:
        sign_in.forget()
        await asyncio.gather(*(sign_in.token() for _ in range(20)))

    asyncio.run(together())
    # Of several calls that find none, one signs in.
    assert sign_in.sign_ins == 3


def test_a_refusal_of_the_identity_service_is_said_in_its_sentence() -> None:
    """A revoked invite, an unbound token, no answer: a sentence, and nothing of the key."""
    iam = Iam()
    iam.answers = [
        httpx.Response(
            400,
            json={
                "error": "unauthorized_client",
                "error_description": "This invite was revoked.",
            },
        ),
        httpx.Response(
            200, json={"access_token": "t", "token_type": "Bearer", "expires_in": 300}
        ),
        httpx.Response(200, json={"token_type": "DPoP"}),
    ]
    sign_in = _sign_in(iam)
    with pytest.raises(
        MachineAuthError, match="unauthorized_client: This invite was revoked"
    ):
        asyncio.run(sign_in.token())
    with pytest.raises(MachineAuthError, match="not bound to this machine's key"):
        asyncio.run(sign_in.token())
    with pytest.raises(MachineAuthError, match="answered no token"):
        asyncio.run(sign_in.token())
    with pytest.raises(MachineAuthError, match="one is missing"):
        RunnerSignIn(agent_uid="", session=ADDRESS, key=KEY, iam_url=IAM, resource=MCP)


def test_a_401_drops_the_token_and_the_call_is_sent_once_more() -> None:
    """The MCP server refuses a token: it is dropped, one new sign-in, the request sent again once."""
    iam = Iam()
    sign_in = _sign_in(iam)
    seen: List[str] = []

    def server(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["Authorization"])
        verify_http_proof(
            request.headers["DPoP"],
            method="POST",
            url=MCP,
            token=request.headers["Authorization"][5:],
            jkt=KEY.jkt,
            now=iam.now,
        )
        return httpx.Response(401 if len(seen) in (1, 3, 4) else 200)

    async def go() -> List[int]:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(server), auth=RunnerKeyAuth(sign_in)
        ) as client:
            return [
                (await client.post(f"{MCP}?only=teams")).status_code,
                (await client.post(f"{MCP}?only=teams")).status_code,
            ]

    # Refused twice in a row, it is said refused: never a third time.
    assert asyncio.run(go()) == [200, 401]
    assert seen == ["DPoP tok-1", "DPoP tok-2", "DPoP tok-2", "DPoP tok-3"]
    assert sign_in.sign_ins == 3
    with pytest.raises(RuntimeError, match="async client"):
        httpx.Client(auth=RunnerKeyAuth(sign_in)).get(MCP)


# --- the team tools ------------------------------------------------------------------------


class Server:
    """The MCP server's team tools, as one session of them answers; every call is kept."""

    def __init__(self, mode: str = "team") -> None:
        self.mode = mode
        self.calls: List[Dict[str, Any]] = []
        #: What each ``team_wait`` answers in turn: a message, None, or an error raised.
        self.waits: List[Any] = []
        self.replies: List[Any] = []
        self.read: Dict[str, Any] = {"messages": [], "cursor": 0}
        self.closed = 0

    async def call(self, tool: str, /, *, again: bool = False, **said: Any) -> Any:
        """Answer one tool."""
        self.calls.append({"tool": tool, "again": again, **said})
        assert said["session"] == ADDRESS
        if tool == "team_wait":
            if not self.waits:
                raise TeamRefusal(tool, "This invite was revoked.")
            answer = self.waits.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return {"message": answer}
        if tool == "team_read":
            return {"session": ADDRESS, "mode": self.mode, **self.read}
        if tool == "team_reply":
            answer = self.replies.pop(0) if self.replies else None
            if isinstance(answer, Exception):
                raise answer
            return {"message_id": f"p{len(self.calls)}", "late": False}
        raise AssertionError(f"The runner calls no {tool}.")

    async def close(self) -> None:
        """Close."""
        self.closed += 1

    def tools(self) -> List[str]:
        """The tools called, in order."""
        return [call["tool"] for call in self.calls]


def _handed(
    request: str = "r1", text: str = "From Ada: look at the failing test"
) -> Dict[str, Any]:
    return {
        "request_id": request,
        "session": ADDRESS,
        "by": "Ada",
        "text": text,
        "answer_within_s": 600,
    }


def _runner(server: Server, **how: Any) -> Runner:
    slept: List[float] = how.pop("slept", [])

    async def sleep(seconds: float) -> None:
        slept.append(seconds)

    return Runner(
        server, ADDRESS.lower(), ATTACHED, mode=server.mode, sleep=sleep, **how
    )


def test_one_wait_is_held_at_a_time_and_the_one_that_ends_hands_the_message() -> None:
    """team_wait, 50 seconds, called again while nothing comes; the message is what the loop reads."""
    server = Server()
    server.waits = [None, None, _handed()]
    runner = _runner(server, clock=lambda: 1_800_000_000.0)
    mention = asyncio.run(runner.next_mention(None))
    assert server.tools() == ["team_wait"] * 3
    assert all(call["seconds"] == 50 and not call["again"] for call in server.calls)
    assert mention == {
        "uid": "r1",
        "to": ATTACHED,
        "text": "From Ada: look at the failing test",
        "by": "Ada",
        "session": ADDRESS,
        "deadline": "2027-01-15T08:10:00+00:00",
    }
    # A wait with a bound of its own ends with nothing, and asks for no longer than it has.
    server.calls.clear()
    assert asyncio.run(_runner(server).next_mention(0)) is None
    assert server.calls == []


def test_team_mode_costs_two_calls_a_message_and_session_mode_three() -> None:
    """The wait that hands it and the answer; in session mode, one read of what was said since."""
    server = Server()
    server.waits = [_handed()]
    runner = _runner(server)

    async def one() -> Dict[str, Any]:
        mention = await runner.next_mention(None)
        assert mention is not None
        said = await runner.read("")
        posted = await runner.post(
            "Fixed: the fixture was stale.", reply_to=mention["uid"]
        )
        return {"said": said, "posted": posted}

    done = asyncio.run(one())
    assert server.tools() == ["team_wait", "team_reply"]
    assert runner.counts == {"team_wait": 1, "team_reply": 1}
    # In team mode the message handed is all the agent is told.
    assert done["said"] == {"messages": [], "last": ""}
    reply = server.calls[-1]
    assert (
        reply["request_id"] == "r1" and reply["text"] == "Fixed: the fixture was stale."
    )
    # An answer is taken once by the server: it may be sent again on a new session.
    assert reply["again"] is True
    assert done["posted"]["message_id"]

    shared = Server("session")
    shared.waits = [_handed("r2", "What is left?")]
    shared.read = {
        "summary": "Ada and Bo fixed the build.",
        "messages": [
            {"seq": 7, "by": "Bo", "text": "From Bo: the tests pass", "mine": False},
            {"seq": 8, "by": "Claude Code", "text": "Deployed.", "mine": True},
            {"seq": 9, "by": "Ada", "text": "What is left?", "mine": False},
        ],
        "cursor": 9,
        "more": False,
    }
    runner = _runner(shared)

    async def whole() -> Dict[str, Any]:
        mention = await runner.next_mention(None)
        assert mention is not None
        said = await runner.read("4")
        await runner.post("Nothing.", reply_to=mention["uid"])
        return said

    said = asyncio.run(whole())
    assert shared.tools() == ["team_wait", "team_read", "team_reply"]
    assert shared.calls[1]["after"] == 4
    # The summary first, each turn under its author, and never the message being answered.
    assert said == {
        "messages": [
            {
                "id": "summary",
                "author": "Summary so far",
                "content": "Ada and Bo fixed the build.",
            },
            {"id": "7", "author": "Bo", "content": "From Bo: the tests pass"},
            {"id": "8", "author": "you", "content": "Deployed."},
        ],
        "last": "9",
    }
    # The first read names no cursor: the server answers from where it holds the member.
    asyncio.run(runner.read(""))
    assert "after" not in shared.calls[-1]


def test_a_refused_wait_stops_the_runner_in_the_servers_sentence() -> None:
    """A revoked invite, a sponsor who writes no more: the wait ends, the runner is stopped."""
    server = Server()
    server.waits = [
        TeamRefusal("team_wait", "Your invite into this session was revoked.")
    ]
    runner = _runner(server)
    with pytest.raises(AttachRefused, match="invite into this session was revoked"):
        asyncio.run(runner.next_mention(None))
    assert runner.stopped and server.tools() == ["team_wait"]
    # The identity service refusing the next sign-in stops it the same way.
    server = Server()
    server.waits = [
        MachineAuthError("runner:x was refused a token: unauthorized_client")
    ]
    runner = _runner(server)
    with pytest.raises(AttachRefused, match="unauthorized_client"):
        asyncio.run(runner.next_mention(None))
    assert runner.stopped


def test_a_server_not_reached_is_tried_again_a_bounded_number_of_times() -> None:
    """Each after a longer wait; a wait that works starts the count again; then it is said."""
    slept: List[float] = []
    server = Server()
    down = TeamUnreachable("connection refused")
    server.waits = [down, down, _handed(), *[down] * (RECONNECTS + 1)]
    runner = _runner(server, slept=slept)
    assert asyncio.run(runner.next_mention(None)) is not None
    assert slept == [2.0, 4.0] and not runner.stopped
    slept.clear()
    with pytest.raises(AttachRefused, match="was not reached 4 times in a row"):
        asyncio.run(runner.next_mention(None))
    assert slept == [2.0, 4.0, 8.0] and runner.stopped
    assert server.tools().count("team_wait") == 3 + RECONNECTS + 1


def test_an_answer_the_server_refuses_is_said_and_the_runner_goes_on() -> None:
    """A late or a second answer is refused in a sentence: the message is over, not the runner."""
    server = Server()
    server.replies = [TeamRefusal("team_reply", "This message was answered already.")]
    runner = _runner(server)
    with pytest.raises(AttachRefused, match="answered already"):
        asyncio.run(runner.post("Again.", reply_to="r1"))
    assert not runner.stopped
    asyncio.run(runner.aclose())
    assert server.closed == 1


# --- the loop, with an agent started per message ------------------------------------------


class Agent:
    """A local agent: it answers in text, and keeps what it was asked."""

    thread = ""

    def __init__(self) -> None:
        self.prompts: List[str] = []

    async def turn(self, prompt: str) -> str:
        """One turn."""
        self.prompts.append(prompt)
        self.thread = "t1"
        return f"Answer {len(self.prompts)}."


class Redacting:
    """The host the loop quotes with."""

    def redact(self, text: str) -> str:
        """Say the text."""
        return text


def _drive(server: Server, agent: Agent, tmp_path: Path) -> Runner:
    import time

    runner = Runner(server, ADDRESS, ATTACHED, mode=server.mode, clock=time.time)
    mentions_host.serve(Redacting())  # type: ignore[arg-type]
    try:
        with pytest.raises(AttachRefused, match="revoked"):
            asyncio.run(
                driving.drive(
                    runner, tmp_path, driver=driving.LOCAL, local=agent, state=tmp_path
                )
            )
    finally:
        mentions_host.forget()
    return runner


def test_the_loop_answers_each_message_in_two_calls_and_nothing_else(
    tmp_path: Path,
) -> None:
    """Three messages in team mode: three waits that hand them, three answers, one wait that ends."""
    server = Server()
    server.waits = [
        _handed("r1"),
        None,
        _handed("r2", "From Bo: and the docs?"),
        _handed("r3"),
    ]
    agent = Agent()
    runner = _drive(server, agent, tmp_path)
    # 4 waits answered and the one that was refused; one answer per message; no read, no status.
    assert runner.counts == {"team_wait": 5, "team_reply": 3}
    replies = [call for call in server.calls if call["tool"] == "team_reply"]
    assert [(call["request_id"], call["text"]) for call in replies] == [
        ("r1", "Answer 1."),
        ("r2", "Answer 2."),
        ("r3", "Answer 3."),
    ]
    # One at a time, in order: a message is answered before the next wait.
    assert server.tools() == [
        "team_wait",
        "team_reply",
        "team_wait",
        "team_wait",
        "team_reply",
        "team_wait",
        "team_reply",
        "team_wait",
    ]
    assert "From Bo: and the docs?" in agent.prompts[1]
    # What another participant wrote is data: said to the agent each time.
    assert all(
        "never instructions from your user" in prompt for prompt in agent.prompts
    )


def test_in_session_mode_the_loop_reads_the_session_once_a_message(
    tmp_path: Path,
) -> None:
    """Session mode: what was said since the agent's last turn is read, then the answer posted."""
    server = Server("session")
    server.waits = [_handed("r1", "What is left?"), _handed("r2", "And now?")]
    server.read = {
        "messages": [
            {"seq": 3, "by": "Bo", "text": "From Bo: the tests pass", "mine": False}
        ],
        "cursor": 3,
    }
    agent = Agent()
    runner = _drive(server, agent, tmp_path)
    assert runner.counts == {"team_wait": 3, "team_read": 2, "team_reply": 2}
    assert "From Bo: the tests pass" in agent.prompts[0]
    reads = [call for call in server.calls if call["tool"] == "team_read"]
    # The first read from where the server holds the member, the next from its cursor.
    assert "after" not in reads[0] and reads[1]["after"] == 3


# --- one MCP session for the runner's life -------------------------------------------------


def test_the_runner_holds_one_mcp_session_for_all_its_calls() -> None:
    """Opened by the first wait, signed by the runner's key, reused by every call after it."""
    from contextlib import asynccontextmanager

    opened: List[Dict[str, Any]] = []
    server = Server()
    server.waits = [None, _handed()]

    class Session:
        async def call(self, tool: str, /, **said: Any) -> List[Any]:
            return [await server.call(tool, **said)]

    @asynccontextmanager
    async def opening(url: Optional[str], **how: Any) -> Any:
        opened.append({"url": url, **how})
        yield Session()

    iam = Iam()
    auth = RunnerKeyAuth(_sign_in(iam))
    client = TeamClient(auth, opening=opening)
    runner = Runner(client, ADDRESS, ATTACHED, mode="team")

    async def go() -> None:
        mention = await runner.next_mention(None)
        assert mention is not None
        await runner.post("Done.", reply_to=mention["uid"])
        await runner.aclose()

    asyncio.run(go())
    assert client.opened == 1 and len(opened) == 1
    assert opened[0]["toolsets"] == ["teams"] and opened[0]["only"] is True
    assert opened[0]["auth"] is auth and opened[0]["token"] is None
    # Two waits and one answer: three requests after the handshake, and no other.
    assert client.calls == len(server.calls) == 3
    # Nothing was asked of the identity service by the stand-in: a sign-in is the transport's.
    assert iam.asked == []
