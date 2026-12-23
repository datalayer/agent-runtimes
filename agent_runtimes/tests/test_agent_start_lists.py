# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`agent`, signed in, starts with your sessions and your agents, as the web
lists them (the user, 21 December 2026): the open and paused sessions (yours,
and your collaborators' with your published agents, read only), then your
own agents by state, each with whose it is and where its agent runs
(personal, a team, an organization). An open session picked is opened, a
paused one resumed; a running agent picked opens a new session, a paused one
is resumed. A list that cannot be read is a refusal in a sentence.

More than six sessions are cut to the first three, a row for the ones
between (the sessions picker) and the last three; a running always-on agent
starts a new session at its address (the user, 23 December 2026).
"""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Dict, List

import httpx
import pytest

from agent_runtimes.agent import cloud_sessions, launch
from agent_runtimes.agent.launch import LAUNCH_DEFAULT, LAUNCH_NEW, CloudRefused
from agent_runtimes.agent.paused import SEPARATOR
from agent_runtimes.agent.start_lists import (
    ALWAYS_ON_WHY,
    DRAFT_WHY,
    MORE_SESSIONS,
    NEW_SESSION,
    READ_ONLY,
    START_QUESTION,
    GoOnWith,
    StartLists,
    choose_at_start,
    read_start_lists,
    runs_for_said,
    start_choices_of,
    start_lists_of,
)
from agent_runtimes.client.agent_client import AgentRefusedError

ME = "01JV1VE1T5VG22Z05F6EFBMW8E"
NOW = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)


def _entity(kind: str, handle: str, uid: str = ME) -> Dict[str, Any]:
    return {"type": kind, "handle": handle, "uid": uid}


def _agent(
    uid: str,
    name: str,
    phase: str,
    entity: Dict[str, Any],
    runtimes: List[Dict[str, Any]],
    access: str = "owner",
    **more: Any,
) -> Dict[str, Any]:
    return {
        "uid": uid,
        "name": name,
        "phase": phase,
        "access": access,
        "owner_uid": ME if access == "owner" else "01DEMOOWNER",
        "launch": {"billing_entity": entity},
        "runtimes": runtimes,
        **more,
    }


AGENTS = [
    _agent(
        "01AAA",
        "Assistant",
        "running",
        _entity("user", "eric"),
        [{"object": "runtime-01raaa", "phase": "running"}],
    ),
    _agent(
        "01BBB",
        "Bills Reviewer",
        "paused",
        _entity("team", "finance", "01TEAM"),
        [{"object": "runtime-01rbbb", "phase": "paused"}],
    ),
    _agent(
        "01CCC", "Website helper", "draft", _entity("organization", "acme", "01ORG"), []
    ),
    _agent(
        "01DDD",
        "Crawler",
        "failed",
        _entity("user", "eric"),
        [],
        reason="The image could not be pulled.",
    ),
    _agent(
        "01EEE",
        "Support desk",
        "running",
        _entity("organization", "acme", "01ORG"),
        [{"object": "deployment-d1", "runtime_uid": "01reee", "phase": "running"}],
        always_on=True,
    ),
    # Shared with you: a demo. Never listed among your agents.
    _agent(
        "01FFF",
        "Data Analyst Demo",
        "running",
        _entity("user", "datalayer-demo", "01DEMOOWNER"),
        [],
        access="execute",
    ),
]

OWN: List[Dict[str, Any]] = [
    {
        "uid": "S1",
        "agent_uid": "01AAA",
        "address": "01AAA:S1",
        "state": "open",
        "title": "Quarterly numbers",
        "agent": "assistant",
        "last_activity_at": "2026-12-21T11:55:00+00:00",
        "runs_on": {"kind": "runtime", "uid": "01raaa"},
        "opened_by": ME,
    },
    {
        "uid": "S2",
        "agent_uid": "01BBB",
        "address": "01BBB:S2",
        "state": "paused",
        "title": "Close November",
        "agent": "accountant",
        "last_activity_at": "2026-12-21T09:00:00+00:00",
        "runs_on": {"kind": "runtime", "uid": "01rbbb"},
        "opened_by": ME,
    },
    {
        "uid": "S4",
        "agent_uid": "01FFF",
        "address": "01FFF:S4",
        "state": "paused",
        "title": "Sales by region",
        "agent": "data-analyst",
        "last_activity_at": "2026-12-18T12:00:00+00:00",
        "runs_on": {"kind": "runtime", "uid": "01rgone"},
        "opened_by": ME,
    },
    # A test's: the web lists real use only.
    {
        "uid": "S9",
        "agent_uid": "01AAA",
        "address": "01AAA:S9",
        "state": "open",
        "purpose": "test",
        "last_activity_at": "2026-12-21T12:00:00+00:00",
    },
    # Ended: nobody's to go on with.
    {"uid": "S0", "agent_uid": "01AAA", "state": "ended"},
]

COLLABORATORS: List[Dict[str, Any]] = [
    {
        "uid": "S3",
        "agent_uid": "01EEE",
        "address": "01EEE:S3",
        "state": "paused",
        "title": "Where is my refund?",
        "agent": "support",
        "last_activity_at": 1797760000,
        "runs_on": {"kind": "runtime", "uid": "01reee"},
        "owner_uid": "01KX7Q2ZB0BQ",
        "yours": False,
    }
]

RUNNING = [
    SimpleNamespace(runtime_name="01raaa", kind="agent", environment="ai-agents-env"),
    SimpleNamespace(runtime_name="01rbbb", kind="agent", environment="ai-agents-env"),
    SimpleNamespace(
        runtime_name="01reee",
        kind="agent",
        environment="ai-agents-env",
        deployment_uid="d1",
    ),
]


def _lists() -> StartLists:
    return start_lists_of(AGENTS, OWN, COLLABORATORS, ME)


def test_where_an_agent_runs_in_a_few_words() -> None:
    assert runs_for_said(_entity("user", "eric"), ME) == "personal"
    assert runs_for_said(_entity("team", "finance", "01T"), ME) == "team finance"
    assert (
        runs_for_said(_entity("organization", "acme", "01O"), ME) == "organization acme"
    )
    # Somebody else's personal agent names them.
    assert (
        runs_for_said(_entity("user", "datalayer-demo", "01X"), ME)
        == "personal, @datalayer-demo"
    )
    assert runs_for_said({}, ME) == "—"


def test_the_sessions_are_the_web_s_newest_first_with_whose_and_where() -> None:
    lists = _lists()
    assert [row.uid for row in lists.sessions] == ["S1", "S2", "S3", "S4"]
    by_uid = {row.uid: row for row in lists.sessions}
    assert by_uid["S1"].yours and by_uid["S1"].runs_for == "personal"
    assert by_uid["S1"].agent == "Assistant"
    assert by_uid["S2"].runs_for == "team finance"
    # A collaborator's, on your always-on agent: theirs, read only.
    assert not by_uid["S3"].yours and by_uid["S3"].held_by == "01KX7Q2ZB0BQ"
    assert by_uid["S3"].runs_for == "organization acme"
    # Yours on a demo shared with you: where it runs is its owner's.
    assert by_uid["S4"].runs_for == "personal, @datalayer-demo"


def test_a_visitor_s_session_on_your_agent_is_not_yours_to_go_on_with() -> None:
    visitor = {**OWN[0], "uid": "S7", "address": "01AAA:S7", "opened_by": "01VISITOR"}
    [row] = [r for r in start_lists_of(AGENTS, [visitor], [], ME).sessions]
    assert not row.yours and row.held_by == "01VISITOR"


def test_the_agents_are_yours_only_by_state() -> None:
    lists = _lists()
    assert [(row.name, row.state) for row in lists.agents] == [
        ("Assistant", "running"),
        ("Support desk", "running"),
        ("Bills Reviewer", "paused"),
        ("Website helper", "draft"),
        ("Crawler", "failed"),
    ]
    assert lists.agents[0].runtime == "01raaa"
    assert lists.agents[1].runtime == "01reee"
    assert lists.phases["01rbbb"] == "paused"
    # A phase under way is grouped with its state.
    starting = _agent("01GGG", "New one", "starting", _entity("user", "eric"), [])
    [row] = [
        r for r in start_lists_of([starting], [], [], ME).agents if r.uid == "01GGG"
    ]
    assert row.state == "running" and row.phase == "starting"


def test_the_screen_shows_both_groups_and_greys_what_a_terminal_does_not_open() -> None:
    choices, picks = start_choices_of(
        _lists(), RUNNING, default="🧾 Accountant", width=140, now=NOW
    )
    titles = [title for title, _ in choices]
    assert titles[0].startswith("── Sessions · 4 ")
    assert any(title.startswith("── Agents · 5 ") for title in titles)
    assert any(title.startswith("── New ") for title in titles)
    header = choices[1][0]
    for column in ("STATE", "AGENT", "TITLE", "AGE", "WHOSE", "WHERE IT RUNS"):
        assert column in header
    # Picked: your sessions, the running and the paused agents.
    assert sorted(picks) == [
        "agent:01AAA",
        "agent:01BBB",
        "session:01AAA:S1",
        "session:01BBB:S2",
        "session:01FFF:S4",
    ]
    greyed = [title for title, value in choices if value == SEPARATOR]
    # A collaborator's session, a draft, a failed agent and an always-on one
    # are drawn, never picked, each saying why.
    assert any("Where is my refund?" in t and READ_ONLY in t for t in greyed)
    assert any("Website helper" in t and DRAFT_WHY in t for t in greyed)
    assert any(
        "Crawler" in t and "failed: The image could not be pulled." in t for t in greyed
    )
    # Always-on with no agent address: its sessions are the web's.
    assert any("Support desk" in t and ALWAYS_ON_WHY in t for t in greyed)
    # Each row says its state, owner and where its agent runs.
    [s1] = [t for t, v in choices if v == "session:01AAA:S1"]
    assert "● open" in s1 and "you" in s1 and "personal" in s1 and "5m" in s1
    [b] = [t for t, v in choices if v == "agent:01BBB"]
    assert "◐ paused" in b and "team finance" in b
    assert "resume it" in b
    [a] = [t for t, v in choices if v == "agent:01AAA"]
    assert NEW_SESSION in a
    # The launches last, then what the greyed rows are.
    values = [value for _, value in choices]
    assert values.index(LAUNCH_DEFAULT) < values.index(LAUNCH_NEW)
    assert any("Read only" in t for t in greyed[-4:])
    assert any("A draft has never run" in t for t in greyed[-4:])
    # Columns line up: a picked row and a greyed one start their columns alike
    # (a picked row carries the two spaces questionary gives a separator).
    assert s1.startswith("  ● open")
    assert choices[1][0].startswith("STATE")


def test_rows_fit_the_terminal() -> None:
    choices, _ = start_choices_of(_lists(), RUNNING, width=80, now=NOW)
    for title, value in choices:
        assert len(title) <= 80 - 6 + 2, title


def _ask(answer: str, seen: List[Any]):
    def ask(question: str, choices: list, default: str) -> str:
        seen.append((question, choices, default))
        return answer

    return ask


def test_an_open_session_is_opened_and_a_paused_one_resumed_on_its_runtime() -> None:
    seen: List[Any] = []
    picked = choose_at_start(
        _lists(), RUNNING, can_ask=True, ask=_ask("session:01AAA:S1", seen)
    )
    assert picked == launch.SessionPick("01raaa", "S1", "01AAA")
    assert picked.state == "open"
    question, _, default = seen[0]
    assert question == START_QUESTION and default == "session:01AAA:S1"
    picked = choose_at_start(
        _lists(), RUNNING, can_ask=True, ask=_ask("session:01BBB:S2", [])
    )
    assert picked == launch.SessionPick("01rbbb", "S2", "01BBB")
    assert picked.state == "paused"


def test_a_session_on_a_runtime_not_reached_goes_on_as_resume_does() -> None:
    with pytest.raises(GoOnWith) as going:
        choose_at_start(
            _lists(), RUNNING, can_ask=True, ask=_ask("session:01FFF:S4", [])
        )
    assert going.value.arguments == ["--resume", "01FFF:S4"]


def test_a_running_agent_opens_a_new_session_and_a_paused_one_is_resumed() -> None:
    picked = choose_at_start(
        _lists(), RUNNING, can_ask=True, ask=_ask("agent:01AAA", [])
    )
    assert picked is RUNNING[0]
    picked = choose_at_start(
        _lists(), RUNNING, can_ask=True, ask=_ask("agent:01BBB", [])
    )
    # Its runtime: the launch resumes it, as the phases say it is paused.
    assert picked is RUNNING[1] and _lists().phases["01rbbb"] == "paused"
    # A running agent whose runtime is not listed: a new session where it lives.
    with pytest.raises(GoOnWith) as going:
        choose_at_start(
            _lists(), RUNNING[1:], can_ask=True, ask=_ask("agent:01AAA", [])
        )
    assert going.value.arguments == ["--resume", "01AAA"]


SUPPORT_ADDRESS = "https://support-desk.agent.datalayer.ai"


def _with_address() -> StartLists:
    return start_lists_of(AGENTS, OWN, COLLABORATORS, ME, {"01EEE": SUPPORT_ADDRESS})


def test_a_running_always_on_agent_starts_a_new_session_at_its_address() -> None:
    lists = _with_address()
    [support] = [row for row in lists.agents if row.uid == "01EEE"]
    assert support.address == SUPPORT_ADDRESS
    choices, picks = start_choices_of(lists, RUNNING, width=140, now=NOW)
    [row] = [t for t, v in choices if v == "agent:01EEE"]
    assert "Support desk" in row and NEW_SESSION in row
    assert ALWAYS_ON_WHY not in row
    assert picks["agent:01EEE"] == ("agent", support)
    # Picked: a new session in this terminal, at its address (`agent connect`).
    with pytest.raises(GoOnWith) as going:
        choose_at_start(lists, RUNNING, can_ask=True, ask=_ask("agent:01EEE", []))
    assert going.value.arguments == ["connect", SUPPORT_ADDRESS]
    # Paused and draft rows are as they were.
    assert picks["agent:01BBB"][1].state == "paused"
    assert "agent:01CCC" not in picks


def _sessions(count: int) -> List[Dict[str, Any]]:
    return [
        {
            "uid": f"S{index:02d}",
            "agent_uid": "01AAA",
            "address": f"01AAA:S{index:02d}",
            "state": "open",
            "title": f"Question {index:02d}",
            "last_activity_at": f"2026-12-{20 - index:02d}T12:00:00+00:00",
            "runs_on": {"kind": "runtime", "uid": "01raaa"},
            "opened_by": ME,
        }
        for index in range(count)
    ]


def test_six_sessions_or_fewer_are_listed_whole() -> None:
    lists = start_lists_of(AGENTS, _sessions(6), [], ME)
    choices, picks = start_choices_of(lists, RUNNING, width=140, now=NOW)
    assert choices[0][0].startswith("── Sessions · 6 ")
    assert [v for _, v in choices if str(v).startswith("session:")] == [
        f"session:01AAA:S{index:02d}" for index in range(6)
    ]
    assert MORE_SESSIONS not in [v for _, v in choices]


def test_more_than_six_sessions_are_cut_to_the_first_three_and_the_last_three() -> None:
    lists = start_lists_of(AGENTS, _sessions(15), [], ME)
    choices, picks = start_choices_of(lists, RUNNING, width=140, now=NOW)
    # The count is of them all.
    assert choices[0][0].startswith("── Sessions · 15 ")
    values = [v for _, v in choices]
    shown = [v for v in values if str(v).startswith("session:")]
    assert shown == [f"session:01AAA:S{index:02d}" for index in (0, 1, 2, 12, 13, 14)]
    # Between them, one row says how many are not shown.
    at = values.index(MORE_SESSIONS)
    assert values[at - 1] == "session:01AAA:S02"
    assert values[at + 1] == "session:01AAA:S12"
    [more] = [t for t, v in choices if v == MORE_SESSIONS]
    assert more.startswith("  … 9 more sessions")
    # Picked, it opens them all in the sessions picker: `agent --resume` alone.
    with pytest.raises(GoOnWith) as going:
        choose_at_start(lists, RUNNING, can_ask=True, ask=_ask(MORE_SESSIONS, []))
    assert going.value.arguments == ["--resume"]
    # Seven: one between.
    lists = start_lists_of(AGENTS, _sessions(7), [], ME)
    choices, _ = start_choices_of(lists, RUNNING, width=140, now=NOW)
    [more] = [t for t, v in choices if v == MORE_SESSIONS]
    assert more.startswith("  … 1 more session:")


def test_the_launches_and_nothing_to_ask() -> None:
    assert (
        choose_at_start(_lists(), RUNNING, can_ask=True, ask=_ask(LAUNCH_NEW, []))
        == LAUNCH_NEW
    )
    empty = StartLists([], [])
    assert choose_at_start(empty, [], can_ask=True, ask=_ask(LAUNCH_NEW, [])) is None
    assert choose_at_start(_lists(), RUNNING, can_ask=False) is None

    def left(question: str, choices: list, default: str) -> None:
        return None

    with pytest.raises(KeyboardInterrupt):
        choose_at_start(_lists(), RUNNING, can_ask=True, ask=left)


# --- reading: each list whole, or a refusal ------------------------------------


class Client:
    def __init__(self, agents: Any) -> None:
        self.agents = agents

    def list_agents(self, phase: Any = None) -> Any:
        if isinstance(self.agents, Exception):
            raise self.agents
        return self.agents


@pytest.fixture()
def datalayer(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Stand in for runtimes and ai-agents with one transport, recording each call."""
    monkeypatch.setenv("DATALAYER_RUNTIMES_URL", "http://runtimes.test")
    monkeypatch.setenv("DATALAYER_AI_AGENTS_URL", "http://ai-agents.test")
    world: Dict[str, Any] = {
        "calls": [],
        "sessions": [],
        "deployments": [],
        "everyone": {},
        "deployments_status": 200,
    }

    def answer(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.headers["authorization"] == "Bearer the-token"
        world["calls"].append(
            (request.url.host, request.url.path, dict(request.url.params))
        )
        if request.url.path == "/api/runtimes/v1/sessions":
            return httpx.Response(200, json={"sessions": world["sessions"]})
        if request.url.path == "/api/ai-agents/v1/agents/deployments":
            return httpx.Response(
                world["deployments_status"],
                json={"deployments": world["deployments"], "detail": "IAM is away."},
            )
        if request.url.path == "/api/ai-agents/v1/agents/sessions":
            status, body = world["everyone"][request.url.params["agentspec_uid"]]
            return httpx.Response(status, json=body)
        return httpx.Response(404, json={"detail": "no route"})

    cloud_sessions.use_operator_transport(httpx.MockTransport(answer))
    try:
        yield world
    finally:
        cloud_sessions.use_operator_transport(None)


def test_the_lists_are_read_from_the_operator_and_the_owner_s_listing(
    datalayer: Any,
) -> None:
    datalayer["sessions"] = [
        {
            "session_uid": "S1",
            "agent_uid": "01AAA",
            "state": "open",
            "title": "Quarterly numbers",
            "runs": {"kind": "agent", "agentSpecId": "assistant"},
            "placement": {"engine": "datalayer", "runtimeUid": "01raaa"},
            "owner": {"userUid": ME},
            "opened_by": ME,
            "purpose": "",
            "last_activity_at": 1797840000,
        }
    ]
    datalayer["deployments"] = [
        {
            "uid": "d1",
            "agentspec_uid": "app-support",
            "agent_uid": "01eee",
            "slug": "support-desk",
            "addresses": {"agent": "support-desk"},
            "target": "hosted",
        },
        {"uid": "d2", "agentspec_uid": "app-preview", "target": "preview"},
        {"uid": "d3", "agentspec_uid": "app-other", "target": "embedded"},
    ]
    datalayer["everyone"] = {
        "app-support": (
            200,
            {"sessions": [{**COLLABORATORS[0]}, {**OWN[0], "yours": True}]},
        ),
        # Not the owner's after all: passed over, as the web passes it over.
        "app-other": (403, {"detail": "Only the agent's owner sees everyone's."}),
    }
    lists = read_start_lists(Client(AGENTS), "the-token")
    assert [row.uid for row in lists.sessions] == ["S1", "S3"]
    assert lists.sessions[0].yours and not lists.sessions[1].yours
    # The hosted deployment's agent address, on its agent: a new session there.
    [support] = [row for row in lists.agents if row.uid == "01EEE"]
    assert support.address.startswith("https://support-desk.agent.")
    asked = [
        params for host, path, params in datalayer["calls"] if "everyone" in params
    ]
    # A preview is not published: its sessions are not asked for.
    assert [params["agentspec_uid"] for params in asked] == ["app-support", "app-other"]
    assert all(params["everyone"] == "true" for params in asked)


def test_a_list_that_cannot_be_read_is_a_refusal_in_a_sentence(datalayer: Any) -> None:
    with pytest.raises(
        CloudRefused, match="Your agents on Datalayer could not be listed: away"
    ):
        read_start_lists(Client(AgentRefusedError(503, "away")), "the-token")

    datalayer["deployments_status"] = 502
    with pytest.raises(
        CloudRefused, match=r"Your deployments could not be read .*\(502\)"
    ):
        read_start_lists(Client(AGENTS), "the-token")

    datalayer["deployments_status"] = 200
    datalayer["deployments"] = [{"agentspec_uid": "app-support", "target": "hosted"}]
    datalayer["everyone"] = {"app-support": (500, {"detail": "Solr is away."})}
    with pytest.raises(CloudRefused, match="Solr is away"):
        read_start_lists(Client(AGENTS), "the-token")


def test_with_no_agent_of_yours_no_collaborator_is_asked_for(datalayer: Any) -> None:
    lists = read_start_lists(Client([AGENTS[-1]]), "the-token")
    assert lists.agents == [] and lists.sessions == []
    assert all(host != "ai-agents.test" for host, _, _ in datalayer["calls"])


def test_the_operator_away_is_a_refusal(
    datalayer: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def away(token: str, state: str = "") -> list:
        raise cloud_sessions.CloudSessionsRefused(
            "Datalayer refused to list your sessions (503): The Operator is away."
        )

    monkeypatch.setattr(cloud_sessions, "live_sessions", away)
    with pytest.raises(CloudRefused, match="The Operator is away"):
        read_start_lists(Client(AGENTS), "the-token")


def test_a_bare_agent_starts_with_the_lists_and_goes_on_with_a_pick(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`launch_cloud` for a bare `agent`: the lists read, the question asked,
    a session whose runtime the start does not reach handed to `--resume`."""
    lists = _lists()
    monkeypatch.setattr(launch, "make_client", lambda: (Client(AGENTS), "the-token"))
    monkeypatch.setattr(
        "agent_runtimes.agent.start_lists.read_start_lists", lambda client, token: lists
    )
    monkeypatch.setattr(
        launch, "_select", lambda question, choices, default: "session:01FFF:S4"
    )
    offer = launch.CloudOffer(environments=[], running=list(RUNNING))
    with pytest.raises(GoOnWith) as going:
        launch.launch_cloud(None, offer=offer, can_ask=True, pick_agent=lambda: "x")
    assert going.value.arguments == ["--resume", "01FFF:S4"]


def test_two_agents_of_one_name_are_told_apart() -> None:
    twins = [
        _agent(
            "01M95727WKAS7V92AXK2YVBR4J",
            "Assistant",
            "paused",
            _entity("user", "eric"),
            [],
        ),
        _agent(
            "01M9573P3Z9GT7ADP4BYTCJW2V",
            "Assistant",
            "paused",
            _entity("user", "eric"),
            [],
        ),
    ]
    choices, _ = start_choices_of(start_lists_of(twins, [], [], ME), [], width=120)
    titles = [title for title, _ in choices]
    assert any("Assistant ·VBR4J" in title for title in titles)
    assert any("Assistant ·CJW2V" in title for title in titles)
