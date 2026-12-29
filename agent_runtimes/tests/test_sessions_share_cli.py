# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Sharing a session from a terminal: `agent sessions share`, and what
somebody it is shared with does there at their level.

ai-agents (stubbed) keeps who a session is shared with and says who it may
be shared with — the agent's collaborators, each with the most a session
gives them — and refuses anybody else in its own sentence. The verb reads
the sharing, names people by uid or handle (IAM, stubbed), says the sharing
anew, whole, and prints who it is shared with and who it may be. A session
shared to read is listed and printed with its level, and `join` posts
nothing in it.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Dict, Iterator, List

import httpx
import pytest
from typer.testing import CliRunner

from agent_runtimes.agent import cloud_sessions
from agent_runtimes.commands import sessions as command
from agent_runtimes.sessions.places import RuntimePlace
from agent_runtimes.utils.ulid import new_ulid

runner = CliRunner()

AGENT_UID, SESSION_UID = new_ulid(), new_ulid()
ADDRESS = f"{AGENT_UID}:{SESSION_UID}"
SHARING = f"/api/ai-agents/v1/agents/sessions/{ADDRESS}/sharing"

#: Who the agent's owner made its collaborators, with the most a session gives each.
COLLABORATORS = [
    {"kind": "user", "uid": "carol-uid", "level": "execute"},
    {"kind": "team", "uid": "team-support", "level": "execute"},
    {"kind": "user", "uid": "viv-uid", "level": "view"},
]

#: The people IAM knows by handle.
HANDLES = {"carol": "carol-uid", "viv": "viv-uid", "zed": "zed-uid"}

NOT_A_COLLABORATOR = (
    "The person zed-uid is not a collaborator of this agent, so no session of it is shared with them: "
    "the agent's owner first shares the agent with them, then its sessions can be."
)
ABOVE_THE_AGENT = (
    "The person viv-uid may see this agent, not talk to it, so a session of it is shared with them to read only: "
    "the agent's owner first lets them talk to the agent, then they can write in its sessions."
)


def _empty() -> Dict[str, Any]:
    lists: Dict[str, List[str]] = {
        "userUids": [],
        "teamUids": [],
        "organizationUids": [],
        "agentUids": [],
    }
    return {
        "public": False,
        "access": {
            level: copy.deepcopy(lists) for level in ("view", "update", "execute")
        },
    }


class _Answered:
    def __init__(self, status: int, body: Any) -> None:
        self.status_code = status
        self._body = body

    def json(self) -> Any:
        return self._body


class Iam:
    """IAM, as far as naming who a session is shared with asks: the caller's
    memberships, and a person's public profile by handle or uid.
    """

    def get(self, url: str) -> _Answered:
        if url.endswith("/api/iam/v1/memberships"):
            return _Answered(
                200,
                {
                    "success": True,
                    "profile": {"uid": "bob-uid", "handle_s": "bob"},
                    "memberships": [
                        {"type": "team", "uid": "team-support", "handle": "support"}
                    ],
                },
            )
        said = url.rsplit("/", 1)[1]
        for handle, uid in HANDLES.items():
            if said in (handle, uid):
                return _Answered(200, {"profile": {"uid": uid, "handle": handle}})
        return _Answered(404, {"detail": "Nobody."})


@pytest.fixture()
def platform(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Iterator[Dict[str, Any]]:
    """Signed in as bob, whose session it is: ai-agents keeps its sharing
    (``sharing``), says the agent's collaborators, and refuses who is none.

    Yields
    ------
    dict
        ``sharing``: what is kept; ``asked``: the requests; ``status``: a
        status ai-agents answers every request with instead, when set.
    """
    state: Dict[str, Any] = {"sharing": _empty(), "asked": [], "status": None}
    monkeypatch.setenv("DATALAYER_AI_AGENTS_URL", "http://ai-agents.test")
    monkeypatch.setenv("AGENT_RUNTIMES_SESSIONS_PATH", str(tmp_path / "sessions"))
    monkeypatch.setattr(command, "_token", lambda: "bob-token")
    monkeypatch.setattr(command, "_iam", lambda token: (Iam(), "http://iam.test"))

    def answer(request: httpx.Request) -> httpx.Response:
        state["asked"].append(request)
        assert request.headers["authorization"] == "Bearer bob-token"
        if state["status"]:
            status, detail = state["status"]
            return httpx.Response(status, json={"detail": detail})
        if request.url.path != SHARING:
            return httpx.Response(
                404, json={"detail": f"No session is at {request.url.path}."}
            )
        if request.method == "PUT":
            said = json.loads(request.content)
            for level, most in (
                ("execute", ("execute",)),
                ("view", ("execute", "view")),
            ):
                for uid in said["access"][level]["userUids"]:
                    known = {c["uid"]: c["level"] for c in COLLABORATORS}
                    if uid not in known:
                        return httpx.Response(422, json={"detail": NOT_A_COLLABORATOR})
                    if known[uid] not in most:
                        return httpx.Response(422, json={"detail": ABOVE_THE_AGENT})
            state["sharing"] = said
        named = any(
            state["sharing"]["access"][level][kind]
            for level in ("view", "execute")
            for kind in ("userUids", "teamUids", "organizationUids")
        )
        return httpx.Response(
            200,
            json={
                "success": True,
                "sharing": state["sharing"],
                "owners": [{"uid": "bob-uid", "type": "user"}],
                "audience": "shared" if named else "private",
                "shared_by_uid": "bob-uid" if named else "",
                "collaborators": COLLABORATORS,
                "everyone": False,
                **({"names": state["names"]} if state.get("names") else {}),
            },
        )

    cloud_sessions.use_operator_transport(httpx.MockTransport(answer))
    try:
        yield state
    finally:
        cloud_sessions.use_operator_transport(None)


def _share(*arguments: str) -> Any:
    return runner.invoke(command.app, ["share", ADDRESS, *arguments])


def test_naming_nobody_shows_who_it_is_shared_with_and_who_it_may_be(
    platform: Dict[str, Any],
) -> None:
    for arguments in ((), ("--show",)):
        shown = _share(*arguments)
        assert shown.exit_code == 0, shown.output
        assert f"Session {ADDRESS} is shared with: private." in shown.stdout
        assert (
            "It may be shared with: user carol-uid (up to execute), "
            "team @support (up to execute), user viv-uid (up to view)."
        ) in shown.stdout
    # Nothing was said: read only.
    assert {request.method for request in platform["asked"]} == {"GET"}
    said = json.loads(_share("--json").stdout)
    assert said["address"] == ADDRESS and said["audience"] == "private"
    assert said["collaborators"] == COLLABORATORS and said["everyone"] is False


def test_show_says_people_and_teams_by_the_names_ai_agents_gives(
    platform: Dict[str, Any],
) -> None:
    """ai-agents names every principal of the answer (`names`): a person by name and handle, a
    team by its name; one it does not know by uid."""
    platform["names"] = {
        "carol-uid": {"uid": "carol-uid", "handle": "carol", "name": "Carol Ann"},
        "team-support": {
            "uid": "team-support",
            "kind": "team",
            "handle": "support",
            "name": "Support desk",
        },
    }
    shown = _share("--show")
    assert shown.exit_code == 0, shown.output
    assert (
        "It may be shared with: user Carol Ann (@carol) (up to execute), "
        "team Support desk (up to execute), user viv-uid (up to view)."
    ) in shown.stdout


def test_a_collaborator_is_named_at_a_level_moved_and_removed(
    platform: Dict[str, Any],
) -> None:
    # By handle, to read.
    read = _share("--user", "@carol", "--level", "view")
    assert read.exit_code == 0, read.output
    assert "is shared with: user carol-uid (view)." in read.stdout
    assert platform["sharing"]["access"]["view"]["userUids"] == ["carol-uid"]
    # Named again, she moves: to write (the level unsaid), each at one level.
    written = _share("-u", "carol-uid", "-t", "support")
    assert written.exit_code == 0, written.output
    assert platform["sharing"]["access"]["view"]["userUids"] == []
    assert platform["sharing"]["access"]["execute"]["userUids"] == ["carol-uid"]
    assert platform["sharing"]["access"]["execute"]["teamUids"] == ["team-support"]
    assert "team @support (execute)" in written.stdout
    # The whole sharing is said, with a PUT, as the person.
    put = [request for request in platform["asked"] if request.method == "PUT"][-1]
    assert put.url.path == SHARING
    assert json.loads(put.content)["public"] is False
    # Removed, at whatever level.
    removed = _share("--user", "carol", "--remove", "--json")
    assert removed.exit_code == 0, removed.output
    said = json.loads(removed.stdout)
    assert said["sharing"]["access"]["execute"]["userUids"] == []
    assert said["sharing"]["access"]["execute"]["teamUids"] == ["team-support"]
    again = _share("--user", "carol", "--remove")
    assert (
        again.exit_code == 1
        and "It is not shared with the user carol-uid" in again.output
    )


def test_who_is_no_collaborator_and_more_than_the_agent_gives_are_refused_in_a_sentence(
    platform: Dict[str, Any],
) -> None:
    outsider = _share("--user", "zed")
    assert outsider.exit_code == 1 and NOT_A_COLLABORATOR in outsider.output.replace(
        "\n", ""
    )
    above = _share("--user", "viv")
    assert above.exit_code == 1 and ABOVE_THE_AGENT in above.output.replace("\n", "")
    assert platform["sharing"] == _empty()
    # To read is what the agent gives viv.
    assert _share("--user", "viv", "--level", "view").exit_code == 0
    assert platform["sharing"]["access"]["view"]["userUids"] == ["viv-uid"]
    # Nobody IAM knows; a team that is none of yours nor a collaborator by that uid.
    unknown = _share("--user", "ghost")
    assert unknown.exit_code == 1 and "Nobody on Datalayer is “ghost”" in unknown.output
    team = _share("--team", "sales")
    assert team.exit_code == 1 and "not a member of the team" in team.output


def test_what_the_verb_refuses_before_asking(platform: Dict[str, Any]) -> None:
    for arguments, sentence in (
        (("--user", "carol", "--level", "update"), "--level is view or execute"),
        (("--show", "--user", "carol"), "--show changes nothing"),
        (("--remove",), "Say who it is shared with no more"),
    ):
        refused = _share(*arguments)
        assert refused.exit_code == 1 and sentence in refused.output, arguments
    assert platform["asked"] == []


def test_the_services_refusal_is_said_as_it_is(
    platform: Dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    sentence = "Only the person who opened a session and the agent's owner say who it is shared with."
    platform["status"] = (403, sentence)
    refused = _share("--user", "carol")
    assert refused.exit_code == 1 and sentence in refused.output.replace("\n", "")
    platform["status"] = (404, f"No session is at {ADDRESS}.")
    absent = _share()
    assert absent.exit_code == 1 and "No session is at" in absent.output
    # Signed out: nothing is asked.
    platform["asked"].clear()
    monkeypatch.setattr(command, "_token", lambda: "")
    signed_out = _share()
    assert signed_out.exit_code == 1 and "datalayer sign in" in signed_out.output
    assert platform["asked"] == []


# --- what somebody it is shared with does at their level --------------------------


def _thread(level: str) -> Dict[str, Any]:
    return {
        "address": ADDRESS,
        "state": "open",
        "owner_uid": "bob-uid",
        "joinable": True,
        "messages": [],
        "shared": True,
        "shared_by_uid": "bob-uid",
        "shared_level": level,
    }


class Posting:
    """The runtime that holds the session, recording what is posted in it."""

    def __init__(self) -> None:
        self.said: List[str] = []
        self.base = "http://runtime.test"

    async def say(self, text: str, session_uid: str) -> Dict[str, Any]:
        self.said.append(text)
        return {"status": "done", "answer": "Noted.", "failure_cause": ""}


@pytest.fixture()
def joined(monkeypatch: pytest.MonkeyPatch) -> Iterator[Dict[str, Any]]:
    """Signed in as somebody the session is shared with, at ``level``: the
    runtime that holds it is reached, and says what it is shared at.

    Yields
    ------
    dict
        ``level``: what a test shares it at; ``place``: what was posted.
    """
    place = object.__new__(RuntimePlace)
    posting = Posting()
    place.__dict__.update(
        base=posting.base, say=posting.say, agent_uid=AGENT_UID, headers={}
    )
    state: Dict[str, Any] = {"level": "view", "place": posting}
    monkeypatch.setattr(command, "_token", lambda: "carol-token")
    monkeypatch.setattr(command, "reached_session", lambda *a, **kw: (place, None))
    monkeypatch.setattr(
        command, "thread_of", lambda address, place, kept: _thread(state["level"])
    )
    yield state


def test_join_posts_in_a_session_shared_to_write_and_refuses_one_shared_to_read(
    joined: Dict[str, Any],
) -> None:
    read = runner.invoke(command.app, ["join", ADDRESS, "--say", "Hello"])
    assert read.exit_code == 1, read.output
    said = read.output.replace("\n", "")
    assert (
        f"Session {ADDRESS} is shared with you to read: you post nothing in it." in said
    )
    assert "shared with you to read" in read.stdout
    assert joined["place"].said == []
    # With nothing to say, it is printed, and why nothing is posted.
    printed = runner.invoke(command.app, ["join", ADDRESS])
    assert printed.exit_code == 0 and "you post nothing in it" in printed.stdout
    joined["level"] = "execute"
    written = runner.invoke(command.app, ["join", ADDRESS, "--say", "Hello"])
    assert written.exit_code == 0, written.output
    assert "shared with you to read and write" in written.stdout
    assert "agent: Noted." in written.stdout and joined["place"].said == ["Hello"]


def test_messages_and_the_listing_say_the_level(
    joined: Dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    read = runner.invoke(command.app, ["messages", ADDRESS])
    assert read.exit_code == 0 and "shared with you to read" in read.stdout
    as_json = json.loads(
        runner.invoke(command.app, ["messages", ADDRESS, "--json"]).stdout
    )
    assert (as_json["shared"], as_json["shared_level"]) == (True, "view")
    row = command.whose_row(
        {
            "address": ADDRESS,
            "state": "open",
            "owner_uid": "bob-uid",
            "shared": True,
            "shared_by_uid": "bob-uid",
            "shared_level": "view",
            "joinable": True,
        }
    )
    assert (row["shared_by_uid"], row["shared_level"]) == ("bob-uid", "view")
    monkeypatch.setattr(
        command,
        "shared_rows",
        lambda agent="": [row, {**row, "shared_level": "execute"}],
    )
    table = runner.invoke(command.app, ["ls", "--shared"])
    assert table.exit_code == 0, table.output
    lines = [line for line in table.stdout.splitlines() if ADDRESS in line]
    assert "| read " in lines[0] and "| read and write " in lines[1]
    assert "| You " in table.stdout
    # A conversation Datalayer keeps says it too, to `show`.
    kept = command.session_of_kept(
        {
            "address": ADDRESS,
            "kind": "ended",
            "owner_uid": "bob-uid",
            "shared": True,
            "shared_by_uid": "bob-uid",
            "shared_level": "view",
        }
    )
    assert (kept["shared"], kept["shared_level"]) == (True, "view")


def test_a_shared_session_is_reached_at_its_agents_address_not_its_owners_runtime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Somebody a session is shared with may not read its owner's runtime:
    ai-agents names where its agent runs for the session (its address when
    it names none)."""

    def nowhere(*args: Any, **kwargs: Any) -> Any:
        raise command.SessionsRefused("No session of yours.")

    def unreadable(token: str, runtime_uid: str) -> str:
        raise AssertionError("the owner's runtime is not read")

    row = {
        "address": ADDRESS,
        "state": "open",
        "shared": True,
        "shared_level": "view",
        "agent_slug": "tea-shop",
        "runs_on": {"kind": "runtime", "uid": "01runtime"},
    }
    reached: Dict[str, Any] = {}

    def place(base: str, agent_uid: str, token: str) -> Any:
        reached.update(base=base, agent_uid=agent_uid, token=token)
        return "the place"

    monkeypatch.setattr(command, "place_of_address", nowhere)
    monkeypatch.setattr(command, "_on_a_runtime", lambda server: False)
    monkeypatch.setattr(command, "others_session", lambda token, address, agent: row)
    monkeypatch.setattr(command, "_runtime_base_of", unreadable)
    monkeypatch.setattr(command, "runtime_place", place)
    monkeypatch.setattr(cloud_sessions, "_ai_agents_url", lambda: "https://ai")
    asked: List[str] = []
    answers: Dict[str, Any] = {"runtime": {}}

    def at(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        if answers.get("refused"):
            return httpx.Response(404, json={"detail": answers["refused"]})
        return httpx.Response(
            200,
            json={"success": True, "visitor": True, "shared_session": True}
            | ({"runtime": answers["runtime"]} if answers["runtime"] else {}),
        )

    cloud_sessions.use_operator_transport(httpx.MockTransport(at))
    try:
        # ai-agents names no runtime (a collaborator who only reads it): its address.
        found = command.reached_session(ADDRESS, token="their-token", live=True)
        assert found == ("the place", None)
        assert reached == {
            "base": "https://tea-shop.agent.datalayer.ai",
            "agent_uid": AGENT_UID,
            "token": "their-token",
        }
        assert asked == [
            f"https://ai/api/ai-agents/v1/agents/deployments/at/tea-shop?session={ADDRESS.replace(':', '%3A')}"
        ]
        # The runtime ai-agents names for the session: reached whether or not
        # the agent answers at its four addresses (deployed without --addresses).
        answers["runtime"] = {
            "url": "https://r1/agent-runtimes/pool/rt-1/",
            "agent_id": "x",
        }
        command.reached_session(ADDRESS, token="their-token", live=True)
        assert reached["base"] == "https://r1/agent-runtimes/pool/rt-1"
        # Refused: ai-agents' sentence, never a bare 404 page.
        answers["refused"] = "No session is at that address."
        with pytest.raises(
            command.SessionsRefused, match="No session is at that address."
        ):
            command.reached_session(ADDRESS, token="their-token", live=True)
    finally:
        cloud_sessions.use_operator_transport(None)
