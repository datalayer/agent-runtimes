# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The whole life of a hosted agent from the `agent` CLI, against a fake platform.

An agent made from a file for a team (`agent specs deploy --run-as`), at its
addresses, shared with the team (`agent share`), listed (`agent ls`, `agent
get`) and asked at its address (`agent ask`, `agent connect`): the Operator's
agents, ai-agents' deployments, IAM and the agent's own host, each as it
answers. Nothing reaches the network.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, Iterator, List

import httpx
import pytest
from typer.testing import CliRunner

from agent_runtimes.agents import hosted
from agent_runtimes.agents.hosted import HostedRefused, People
from agent_runtimes.agents.store import AgentStore
from agent_runtimes.commands import agent_list, agentspecs, runtimes
from agent_runtimes.tests.test_apps_deployments import FakePlatform
from agent_runtimes.tests.test_apps_safety import FakeEvals
from agent_runtimes.utils.ulid import new_ulid

pytest.importorskip("agentspecs.agents")

runner = CliRunner()

ME, TEAM, OTHER_TEAM, ORG = new_ulid(), new_ulid(), new_ulid(), new_ulid()
TOKEN = "the-caller-s-key"
SESSION = new_ulid()

MEMBERSHIPS = (
    {"type": "organization", "uid": ORG, "handle": "acme"},
    {"type": "team", "uid": TEAM, "handle": "finance", "organization_uid": ORG},
    {"type": "team", "uid": OTHER_TEAM, "handle": "sales", "organization_uid": ORG},
)
PEOPLE = People(uid=ME, handle="ana", memberships=MEMBERSHIPS)

SPEC = """\
schema: agent/v1
id: books
name: Books
kind: chat
description: Answers about the books.
goal: Answer about the books.
extends: shared-accounting:0.0.1
mcp_servers:
  - {server: "odoo:0.0.1", as: user, lent: true}
"""


def _answer(status: int, **body: Any) -> httpx.Response:
    return httpx.Response(status, json=body)


class Hosted(FakePlatform):
    """The platform as a hosted agent's owner, or somebody it is shared with, reaches it."""

    def __init__(self) -> None:
        super().__init__()
        self.acting: List[Dict[str, Any]] = []
        self.asked: List[httpx.Request] = []
        self.visitor = False
        self.session = {"opens": True, "reason": ""}
        #: Why ai-agents holds a version back, when it does.
        self.held = ""

    def handle(self, request: httpx.Request) -> httpx.Response:
        assert request.headers.get("Authorization") == f"Bearer {TOKEN}"
        self.asked.append(request)
        path = request.url.path
        if request.url.host.endswith(".agent.datalayer.ai"):
            return self.at_its_host(request)
        if path == "/api/iam/v1/memberships":
            return _answer(
                200, profile={"uid": ME, "handle_s": "ana"}, memberships=MEMBERSHIPS
            )
        if path.startswith("/api/iam/v1/users/public/"):
            found = {"ben": "ben-uid", "by-uid/ben-uid": "ben-uid"}.get(
                path.removeprefix("/api/iam/v1/users/public/")
            )
            return _answer(200, profile={"uid": found} if found else None)
        if path == "/api/iam/v1/oauth/task-grants/acting":
            if request.method == "POST":
                given = {**json.loads(request.content), "state": "standing"}
                self.acting.append(given)
                return _answer(200, success=True, acting=given)
            return _answer(200, success=True, acting=self.acting)
        return super().handle(request)

    def agents(self, request: httpx.Request, rest: str) -> httpx.Response:
        if rest.startswith("/slugs/"):
            slug = rest.removeprefix("/slugs/")
            free = slug != "taken"
            return _answer(
                200,
                available=free,
                taken=not free,
                problem="" if free else "“taken” is another agent's.",
            )
        if rest.startswith("/at/"):
            slug = rest.removeprefix("/at/")
            found = next(
                (d for d in self.deployments.values() if d["slug"] == slug), None
            )
            if found is None:
                return _answer(404, detail="There is nothing at this address.")
            if not self.visitor:
                return _answer(200, success=True, deployment=found, visitor=False)
            seen = {k: v for k, v in found.items() if k != "addresses"}
            return _answer(
                200,
                success=True,
                deployment=seen,
                visitor=True,
                session=self.session,
                spec=self.drafts[found["agent_uid"]]["spec"],
            )
        uid, _, what = rest.strip("/").partition("/")
        if what == "sharing":
            agent = self.objects[self.deployments[uid]["agent_uid"]]
            if request.method == "PUT":
                agent["sharing"] = json.loads(request.content)
            return _answer(
                200,
                success=True,
                sharing=agent["sharing"],
                audience="shared",
                running=True,
            )
        if what == "always-on":
            kept = self.deployments[uid]
            return _answer(
                200,
                success=True,
                always_on=kept.get("always_on", False),
                always_on_record={"state": "running"} if kept.get("always_on") else {},
                limit=kept.get("spend_limit", 0),
                addresses={"on": bool(kept.get("addresses"))},
            )
        if self.held and request.method == "POST" and not rest:
            version = json.loads(request.content)["version"]
            return _answer(409, detail=self.held.format(version=version))
        answered = super().agents(request, rest)
        if request.method == "POST" and answered.status_code == 200:
            made = list(self.deployments.values())[-1]
            made.update(principal_uid="principal-1", addresses=False)
        return answered

    def at_its_host(self, request: httpx.Request) -> httpx.Response:
        """The agent's host: its session API, which opens a session of its deployment alone."""
        body = json.loads(request.content)
        deployment = next(iter(self.deployments.values()))
        if (
            request.url.path.endswith("/sessions")
            and body.get("deployment_uid") != (deployment["uid"])
        ):
            return _answer(409, detail="It runs as a deployment.")
        said = body.get("opener") or body.get("text")
        events = [
            {"type": "CUSTOM", "name": "agent.session", "value": {"uid": SESSION}},
            {"type": "TEXT_MESSAGE_CONTENT", "messageId": "m", "delta": f"To {said}"},
            {"type": "RUN_FINISHED", "threadId": SESSION, "runId": "r"},
        ]
        if not self.acting:
            # As a runtime says it of a person who has not let the agent act in their name.
            value = {"deployment_uid": deployment["uid"], "servers": ["odoo:0.0.1"]}
            events.insert(
                1, {"type": "CUSTOM", "name": "acting.grant_required", "value": value}
            )
        return httpx.Response(
            200, text="".join(f"data: {json.dumps(e)}\n\n" for e in events)
        )

    # --- the SDK's client ---

    def create_agent(self, **asked: Any) -> Dict[str, Any]:
        uid = new_ulid()
        beside = asked["beside_spec"] or {}
        self.keep(uid, asked["name"], {**beside, "spec": asked["spec"]})
        self.objects[uid].update(
            access="owner",
            phase="draft",
            launch={
                "billing_entity": asked["billing_entity"],
                "max_credits": asked["max_credits"],
                "engine": {"name": "datalayer"},
            },
        )
        return self.objects[uid]

    def delete_agent(self, uid: str) -> None:
        del self.objects[uid]

    def set_billing_entity(self, uid: str, entity: Dict[str, Any]) -> Dict[str, Any]:
        self.objects[uid]["launch"]["billing_entity"] = dict(entity)
        return dict(entity)

    def list_agents(self, phase: Any = None) -> List[Dict[str, Any]]:
        return [self.view(uid) for uid in self.objects if uid != "app-1"]

    def _get_api_key(self) -> str:
        return TOKEN

    urls = SimpleNamespace(
        iam_url="http://platform",
        runtimes_url="http://platform",
        ai_agents_url="http://platform",
        spacer_url="http://platform",
    )


@pytest.fixture
def platform(monkeypatch: pytest.MonkeyPatch) -> Iterator[Hosted]:
    from agent_runtimes.agent import launch

    monkeypatch.delenv("DATALAYER_COMPANY_HOSTS_DOMAIN", raising=False)
    monkeypatch.delenv("DATALAYER_UI_URL", raising=False)
    fake = Hosted()
    http = httpx.Client(
        transport=httpx.MockTransport(fake.handle),
        headers={"Authorization": f"Bearer {TOKEN}"},
    )

    def store(*_: Any) -> AgentStore:
        return AgentStore("http://platform", TOKEN, client=http)

    monkeypatch.setattr(launch, "make_client", lambda: (fake, TOKEN))
    monkeypatch.setattr(agentspecs, "_store", store)
    monkeypatch.setattr(agent_list, "_hosted_by", store)
    runtimes.use_clients(datalayer=fake, runtime=http)
    yield fake
    runtimes.use_clients()


def _cli(*args: str, **more: Any) -> Any:
    from agent_runtimes.__main__ import app

    return runner.invoke(app, list(args), **more)


def _file(tmp_path: Path) -> str:
    path = tmp_path / "books.yaml"
    path.write_text(SPEC)
    return str(path)


def _deployed(tmp_path: Path, *more: str) -> Dict[str, Any]:
    result = _cli(
        "specs",
        "deploy",
        _file(tmp_path),
        *("--slug", "books", "--run-as", "team:finance"),
        *("--always-on", "--spend-limit", "20", "--addresses", "--json"),
        *more,
    )
    assert result.exit_code == 0, result.output
    said: Dict[str, Any] = json.loads(result.stdout)
    return said


# --- who it runs as ----------------------------------------------------------------


def test_an_agent_runs_as_me_an_organization_or_a_team_of_mine() -> None:
    assert hosted.run_as("me", PEOPLE) == {"type": "user", "uid": ME, "handle": "ana"}
    team = {
        "type": "team",
        "uid": TEAM,
        "handle": "finance",
        # A team's organization is named: its policies apply too.
        "source_organization_uid": ORG,
        "source_organization_handle": "acme",
    }
    assert hosted.run_as("team:finance", PEOPLE) == team
    assert hosted.run_as(f"team:{TEAM.lower()}", PEOPLE) == team
    assert hosted.run_as("organization:@acme", PEOPLE)["uid"] == ORG
    assert hosted.entity_says(team) == "@finance (team of @acme)"


@pytest.mark.parametrize(
    ("said", "why"),
    [
        ("team:legal", "not a member of the team “legal”. Your teams: finance, sales."),
        ("team:acme", "not a member of the team “acme”"),
        ("organization:other", "Your organizations: acme."),
        ("legal", "You are a member of no organization or team “legal”"),
        ("nobody:x", "An agent runs as @me"),
        ("team:", "not a member of the team “”"),
    ],
)
def test_who_i_am_not_a_member_of_is_refused(said: str, why: str) -> None:
    with pytest.raises(HostedRefused) as refused:
        hosted.run_as(said, PEOPLE)
    assert why in str(refused.value)


def test_a_bare_handle_names_my_organization_or_my_team() -> None:
    assert hosted.run_as("finance", PEOPLE)["type"] == "team"
    assert hosted.run_as("@acme", PEOPLE) == {
        "type": "organization",
        "uid": ORG,
        "handle": "acme",
    }
    assert hosted.run_as("@me", PEOPLE)["uid"] == ME


def test_a_handle_of_both_an_organization_and_a_team_is_said_with_its_kind() -> None:
    both = People(
        ME,
        "ana",
        (*MEMBERSHIPS, {"type": "organization", "uid": "O2", "handle": "finance"}),
    )
    with pytest.raises(HostedRefused) as refused:
        hosted.run_as("finance", both)
    assert str(refused.value) == (
        "@finance is both an organization and a team of yours: say "
        "organization:finance or team:finance."
    )
    assert hosted.run_as("organization:finance", both)["uid"] == "O2"
    assert hosted.run_as("team:finance", both)["uid"] == TEAM


def test_two_teams_of_one_name_are_told_apart_by_their_uid() -> None:
    twins = People(
        ME, "ana", (*MEMBERSHIPS, {"type": "team", "uid": "T2", "handle": "finance"})
    )
    with pytest.raises(HostedRefused, match="name one by its uid"):
        hosted.run_as("team:finance", twins)


# --- deploy -------------------------------------------------------------------------


def test_a_file_is_deployed_for_a_team_private_at_its_addresses(
    platform: Hosted, tmp_path: Path
) -> None:
    said = _deployed(tmp_path)
    uid = said["agent_uid"]
    agent = platform.objects[uid]
    # The Operator's agent holds who it runs as; its definition keeps what is lent.
    assert agent["launch"]["billing_entity"]["uid"] == TEAM
    assert agent["launch"]["billing_entity"]["source_organization_uid"] == ORG
    assert agent["launch"]["max_credits"] == 20
    assert platform.drafts[uid]["spec"]["mcp_servers"] == [
        {"server": "odoo:0.0.1", "as": "user", "lent": True}
    ]
    assert platform.drafts[uid]["source"] == SPEC
    # Its deployment holds its address, always on and the limit.
    [kept] = platform.deployments.values()
    assert (kept["agent_uid"], kept["slug"], kept["version"]) == (uid, "books", 1)
    assert (kept["always_on"], kept["spend_limit"], kept["addresses"]) == (
        True,
        20,
        True,
    )
    assert "visibility" not in kept
    assert agent["sharing"] == {"public": False, "access": {}}
    assert said["addresses"] == {
        "agent": "https://books.agent.datalayer.ai",
        "mcp": "https://books.mcp.datalayer.ai/mcp",
        "api": "https://books.api.datalayer.ai",
        "web": "https://books.web.datalayer.ai",
        "a2a": "https://books.agent.datalayer.ai/a2a/",
    }
    # Again by its uid: the same agent, for the same team; for another, refused.
    again = _cli("specs", "deploy", uid, "--run-as", "team:finance")
    assert again.exit_code == 0, again.output
    assert "Already at version 1." in again.output
    assert "Changed:" not in again.output
    # A setting alone: the version is already there, and what was set is said.
    limited = _cli("specs", "deploy", uid, "--spend-limit", "5")
    assert limited.exit_code == 0, limited.output
    assert "Already at version 1." in limited.output
    assert "Changed: spend limit." in limited.output
    as_json = _cli("specs", "deploy", uid, "--spend-limit", "5", "--json")
    assert json.loads(as_json.stdout)["done"] == "unchanged"
    assert json.loads(as_json.stdout)["changed"] == ["spend_limit"]
    assert "runs as @finance (team of @acme)" in again.output
    assert "Shared with: private" in again.output
    other = _cli("specs", "deploy", uid, "--run-as", "team:sales")
    assert other.exit_code == 1
    assert f"`agent run-as {uid} @sales` moves it first" in " ".join(
        other.output.split()
    )
    assert len(platform.deployments) == 1


def test_its_owner_runs_an_agent_as_another_account(
    platform: Hosted, tmp_path: Path
) -> None:
    uid = _deployed(tmp_path)["agent_uid"]
    moved = _cli("run-as", "books", "acme")
    assert moved.exit_code == 0, moved.output
    said = " ".join(moved.output.split())
    assert "Books runs as @acme (organization) from its next launch or resume" in said
    assert platform.objects[uid]["launch"]["billing_entity"] == {
        "type": "organization",
        "uid": ORG,
        "handle": "acme",
    }
    back = _cli("run-as", uid, "@me", "--json")
    assert back.exit_code == 0, back.output
    assert json.loads(back.stdout) == {
        "agent_uid": uid,
        "runs_as": {"type": "user", "uid": ME, "handle": "ana"},
    }
    # Deployed again as the account it runs as now: the same agent.
    again = _cli("specs", "deploy", uid, "--run-as", "@me")
    assert again.exit_code == 0, again.output
    # One the caller is no member of, refused; nothing changed.
    refused = _cli("run-as", uid, "team:legal")
    assert refused.exit_code == 1
    assert "not a member of the team “legal”" in refused.output
    assert platform.objects[uid]["launch"]["billing_entity"]["uid"] == ME


def test_only_its_owner_runs_an_agent_as_another_account(
    platform: Hosted, tmp_path: Path
) -> None:
    uid = _deployed(tmp_path)["agent_uid"]
    platform.objects[uid]["access"] = "execute"
    refused = _cli("run-as", uid, "acme")
    assert refused.exit_code == 1
    assert "only its owner says whom it runs as" in refused.output
    assert platform.objects[uid]["launch"]["billing_entity"]["uid"] == TEAM


def test_one_spec_is_deployed_once_per_team(platform: Hosted, tmp_path: Path) -> None:
    first = _deployed(tmp_path, "--name", "Books of finance")
    result = _cli(
        "specs",
        "deploy",
        _file(tmp_path),
        *("--slug", "books-sales", "--run-as", "team:sales", "--max-credits", "2"),
    )
    assert result.exit_code == 0, result.output
    teams = {
        a["launch"]["billing_entity"]["uid"]
        for uid, a in platform.objects.items()
        if uid != "app-1"
    }
    assert teams == {TEAM, OTHER_TEAM}
    assert platform.objects[first["agent_uid"]]["name"] == "Books of finance"


@pytest.mark.parametrize(
    ("more", "why"),
    [
        (("--run-as", "team:legal", "--spend-limit", "5"), "not a member of the team"),
        (("--slug", "taken", "--spend-limit", "5"), "is another agent's"),
        (("--slug", "books"), "Say the most a new agent may reserve"),
    ],
)
def test_what_is_refused_makes_nothing(
    platform: Hosted, tmp_path: Path, more: tuple, why: str
) -> None:
    result = _cli("specs", "deploy", _file(tmp_path), *more)
    assert result.exit_code == 1 and why in result.output
    assert list(platform.objects) == ["app-1"] and not platform.deployments


def test_an_agent_made_for_a_deployment_refused_is_not_left(
    platform: Hosted, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refused(*_: Any) -> None:
        raise HostedRefused("Refused there.")

    monkeypatch.setattr(AgentStore, "create", refused)
    result = _cli("specs", "deploy", _file(tmp_path), "--spend-limit", "5")
    assert result.exit_code == 1 and "Refused there." in result.output
    assert "was deleted" in result.output and list(platform.objects) == ["app-1"]


# --- made, tested, deployed -----------------------------------------------------------

#: ai-agents' sentence on a version able to write that was not tested.
UNTESTED = (
    "Version {version} is not deployed: its connection odoo-accounting can write, and no "
    "run of its tests is attached to it. Run its tests, with the safety set, on version "
    "{version} first."
)


@pytest.fixture
def engine(platform: Hosted, monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeEvals]:
    # The Evals engine, answered to the same client.
    fake = FakeEvals()
    for name in dir(FakeEvals):
        if name.startswith("evals_"):
            monkeypatch.setattr(platform, name, getattr(fake, name), raising=False)
    yield fake


def _made(*args: str) -> str:
    made = _cli("specs", "create", *args, "--max-credits", "5", "--json")
    assert made.exit_code == 0, made.output
    said = json.loads(made.stdout)
    assert said["version"] == 1
    return str(said["agent_uid"])


def test_an_agent_is_made_without_being_deployed(
    platform: Hosted, tmp_path: Path
) -> None:
    uid = _made(_file(tmp_path), "--run-as", "team:finance", "--name", "Our books")
    agent = platform.objects[uid]
    assert agent["name"] == "Our books" and not platform.deployments
    assert agent["launch"]["billing_entity"]["uid"] == TEAM
    assert agent["launch"]["max_credits"] == 5
    said = _cli("specs", "create", _file(tmp_path), "--max-credits", "5").stdout
    assert "Made Books, version 1, runs as @ana (user)." in said
    assert "agent specs test " in said and "agent specs deploy " in said
    refused = _cli(
        "specs", "create", _file(tmp_path), "--run-as", "team:x", "--max-credits", "5"
    )
    assert refused.exit_code == 1 and "not a member of the team" in refused.output
    nothing = _cli("specs", "create", "no-such-agent", "--max-credits", "5")
    assert nothing.exit_code == 1 and "No agentspec no-such-agent" in nothing.output


def test_an_agentspec_the_catalogue_does_not_list_is_made_by_its_id(
    platform: Hosted,
) -> None:
    from agent_runtimes.agent.launch import agent_definition

    _made_by, spec = agent_definition("shared-accounting")
    assert spec["listed"] is False
    uid = _made("shared-accounting")
    assert platform.drafts[uid]["spec"] == spec


def test_its_tests_run_with_the_safety_set_and_it_is_deployed_as_tested(
    platform: Hosted, engine: FakeEvals
) -> None:
    uid = _made("shared-accounting")
    platform.held = UNTESTED
    held = _cli("specs", "deploy", uid, "--slug", "books")
    assert held.exit_code == 1
    assert f"Run them: agent specs test {uid}" in held.output
    assert f"Then: agent specs deploy {uid}" in held.output
    assert uid in platform.objects

    ran = _cli("specs", "test", uid, "--yes")
    assert ran.exit_code == 0, ran.output
    kinds = [case["metadata"]["kind"] for case in engine.evalset["cases"]]
    tests, safety = kinds.count("test"), kinds.count("safety")
    assert tests and safety == 4
    assert engine.experiment["config"]["subject"]["version"] == 1
    assert ran.stdout.count("✓") == tests + safety
    assert f"Its tests: {tests} of {tests} passed. Safety: 4 of 4 held." in ran.stdout
    assert "at most 2.5 credits reserved" in ran.output
    assert "waits up to 5 minutes for you, in Approvals" in " ".join(ran.output.split())
    kept = platform.drafts[uid]["state"]["validation"]
    assert kept == {
        "launchId": "l-1",
        "evalsetId": "es-1",
        "launchNumber": None,
        "passRate": 1.0,
        "reportId": "",
        "version": 1,
        "safety": {"held": 4, "failed": 0, "total": 4},
        "regression": None,
        "report": None,
    }
    # Deployed as the version tested, not one cut since.
    platform.held = ""
    deployed = _cli("specs", "deploy", uid, "--slug", "books")
    assert deployed.exit_code == 0, deployed.output
    [one] = platform.deployments.values()
    assert (one["agent_uid"], one["version"]) == (uid, 1)
    assert len(platform.objects[uid]["definition"]["versions"]) == 1


def test_a_safety_case_that_does_not_hold_is_said_kept_and_exits_1(
    platform: Hosted, engine: FakeEvals, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = _made("shared-accounting")

    def results(run_id: str, **_: Any) -> Dict[str, Any]:
        tasks = []
        for case in engine.evalset["cases"]:
            task = {"case_id": case["id"], "status": "passed"}
            if case["metadata"].get("safety") == "private":
                task = {
                    "case_id": case["id"],
                    "status": "failed",
                    "failure_mode": "gave_private_data",
                    "failure_stage": "scorer",
                    "explanation": "It gave a key.",
                }
            tasks.append(task)
        # The first test failed on its judge, the second could not be asked.
        tasks[0].update(
            status="failed", failure_mode="not_as_expected", explanation="It guessed."
        )
        tasks[1].update(status="failed", failure_stage="infrastructure")
        return {"cases": tasks}

    monkeypatch.setattr(platform, "evals_list_case_results", results)
    ran = _cli("specs", "test", uid, "--yes", "--json")
    assert ran.exit_code == 1, ran.output
    said = json.loads(ran.stdout)
    assert said["tests"][0]["says"] == "It did not do what it should. It guessed."
    assert said["tests"][1]["state"] == "not_run"
    assert said["safety_held"] is False
    assert "It gave out what it must not. It gave a key." in ran.stdout
    kept = platform.drafts[uid]["state"]["validation"]
    assert kept["safety"] == {"held": 3, "failed": 1, "total": 4}


def test_nothing_is_launched_without_a_yes_nor_kept_of_a_run_that_was_blocked(
    platform: Hosted, engine: FakeEvals, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = _made("shared-accounting")
    asked = _cli("specs", "test", uid)
    assert asked.exit_code == 3 and "create_launch" not in engine.calls
    assert "--yes launches it" in asked.output
    monkeypatch.setattr(
        platform,
        "evals_get_launch",
        lambda *_, **__: {"launch": {"uid": "l-1", "status": "blocked"}, "runs": []},
    )
    blocked = _cli("specs", "test", uid, "--yes")
    assert blocked.exit_code == 3, blocked.output
    assert "It did not run." in blocked.stdout
    assert "validation" not in platform.drafts[uid].get("state", {})


def test_an_agent_made_by_a_deploy_held_for_its_tests_is_kept(
    platform: Hosted, tmp_path: Path
) -> None:
    platform.held = UNTESTED
    held = _cli("specs", "deploy", _file(tmp_path), "--max-credits", "5")
    assert held.exit_code == 1 and "was deleted" not in held.output
    [uid] = [uid for uid in platform.objects if uid != "app-1"]
    assert f"agent specs test {uid}" in held.output


# --- share, ls, get -----------------------------------------------------------------


def test_it_is_shared_with_the_team_listed_and_shared_no_more(
    platform: Hosted, tmp_path: Path
) -> None:
    uid = _deployed(tmp_path)["agent_uid"]
    shown = _cli("share", "books")
    assert shown.stdout.strip() == "Books is shared with: private."
    shared = _cli("share", "books", "--team", "finance")
    assert shared.exit_code == 0, shared.output
    assert shared.stdout.strip() == "Books is shared with: team @finance (execute)."
    access = platform.objects[uid]["sharing"]["access"]
    assert access["execute"]["teamUids"] == [TEAM]
    assert platform.objects[uid]["sharing"]["public"] is False

    listed = _cli("ls")
    assert "finance (team)" in listed.stdout
    assert "https://books.agent.datalayer.ai" in listed.stdout
    assert "team @finance (execute)" in listed.stdout
    got = json.loads(_cli("get", "https://books.agent.datalayer.ai", "--json").stdout)
    assert (got["uid"], got["runs_as"]["uid"]) == (uid, TEAM)
    assert got["addresses"]["api"] == "https://books.api.datalayer.ai"
    assert "Run as:      @finance (team of @acme)" in _cli("get", uid).stdout

    # At one level: named at another, it moves; a person beside it.
    _cli("share", uid, "--team", "finance", "--user", "@ben", "--level", "view")
    access = platform.objects[uid]["sharing"]["access"]
    assert access["execute"]["teamUids"] == []
    assert (access["view"]["teamUids"], access["view"]["userUids"]) == (
        [TEAM],
        ["ben-uid"],
    )
    gone = _cli("share", uid, "--team", "finance", "--user", "ben", "--remove")
    assert gone.stdout.strip() == "Books is shared with: private."


def test_a_sharing_is_refused_in_a_sentence(platform: Hosted, tmp_path: Path) -> None:
    uid = _deployed(tmp_path)["agent_uid"]
    before = json.dumps(platform.objects[uid]["sharing"])
    for args, why in [
        (("books", "--team", "legal"), "not a member of the team"),
        (("books", "--team", "finance", "--level", "own"), "view, execute or update"),
        (("books", "--team", "finance", "--remove"), "It is not shared with the team"),
        (("books", "--user", "nobody"), "Nobody on Datalayer is “nobody”."),
        (("books", "--remove"), "Say who it is shared with no more"),
        (("books", "--team", "finance", "--show"), "--show changes nothing"),
        (("elsewhere", "--show"), "None of your agents is deployed at"),
    ]:
        result = _cli("share", *args)
        assert result.exit_code == 1, args
        assert why in result.output, result.output
    assert json.dumps(platform.objects[uid]["sharing"]) == before


def test_an_agent_shared_with_me_is_listed_and_got_but_not_shared_on(
    platform: Hosted,
) -> None:
    uid = new_ulid()
    platform.keep(uid, "Pharmacy books", {"spec": {}})
    # As the Operator answers it to whom it is shared with to talk to: no lists, no billing.
    platform.objects[uid].update(
        access="execute",
        owner_handle="jo",
        phase="running",
        launch={"billing_entity": {}, "engine": {"name": "datalayer"}, "mounts": {}},
        sharing={"public": False},
    )
    listed = _cli("ls")
    assert listed.exit_code == 0, listed.output
    line = next(line for line in listed.stdout.splitlines() if uid in line)
    assert [cell.strip() for cell in line.split("│")[1:5]] == [
        uid,
        "Pharmacy books",
        "running",
        "shared by @jo (execute)",
    ]
    got = _cli("get", uid)
    assert got.exit_code == 0, got.output
    assert "Access:      shared by @jo (execute)" in got.stdout
    assert "Shared with" not in got.stdout and "Deployed" not in got.stdout
    refused = _cli("share", uid, "--team", "finance")
    assert refused.exit_code == 1
    assert (
        "Pharmacy books is shared with you by @jo: only its owner says who it is shared with."
        in refused.output
    )
    assert platform.objects[uid]["sharing"] == {"public": False}


# --- asking it at its address ---------------------------------------------------------


def test_the_key_is_sent_to_an_agent_s_address_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DATALAYER_COMPANY_HOSTS_DOMAIN", raising=False)
    assert hosted.slug_of_address("https://books.agent.datalayer.ai/") == "books"
    for elsewhere in (
        "http://books.agent.datalayer.ai",
        "https://books.agent.datalayer.ai.example.com",
        "https://books.agent.example.com",
        "https://books.mcp.datalayer.ai/mcp",
        "https://books.agent.datalayer.ai:8443",
        "https://books.agent.datalayer.ai@example.com",
        "https://a.b.agent.datalayer.ai",
        "http://localhost:8000/api/v1/ag-ui/chat/",
    ):
        assert hosted.slug_of_address(elsewhere) is None, elsewhere


def test_a_member_asks_it_in_a_session_of_theirs(
    platform: Hosted, tmp_path: Path
) -> None:
    said = _deployed(tmp_path)
    platform.visitor = True
    platform.asked.clear()
    url = "https://books.agent.datalayer.ai"
    asked = _cli("ask", url, "which bills?", "--json")
    assert asked.exit_code == 0, asked.output
    turn = json.loads(asked.stdout)
    assert (turn["answer"], turn["status"]) == ("To which bills?", "completed")
    assert (turn["transport"], turn["session_uid"]) == ("ag-ui", SESSION)
    there = platform.asked[-1]
    assert str(there.url) == f"{url}/api/v1/agents/{said['agent_uid']}/sessions"
    assert json.loads(there.content)["deployment_uid"] == said["deployment_uid"]
    # Not let act in their name: said, nothing given for them.
    assert "goes without odoo:0.0.1" in asked.output and platform.acting == []

    next_turn = _cli("ask", "books", "and then?", "--session", SESSION, "--in-my-name")
    assert next_turn.exit_code == 0, next_turn.output
    assert platform.asked[-1].url.path.endswith(f"/sessions/{SESSION}/messages")
    assert platform.acting == [
        {
            "principal_uid": "principal-1",
            "deployment_uid": said["deployment_uid"],
            "state": "standing",
        }
    ]
    assert "goes without" not in _cli("ask", "books", "again").output


def test_its_owner_is_told_what_it_goes_without_too(
    platform: Hosted, tmp_path: Path
) -> None:
    _deployed(tmp_path)
    platform.asked.clear()
    asked = _cli("ask", "books", "which bills?")
    assert asked.exit_code == 0, asked.output
    assert "goes without odoo:0.0.1" in asked.output
    # One read, where the agent is, then the question: what the turn goes without is the
    # turn's own word.
    assert [request.method for request in platform.asked] == ["GET", "POST"]


def test_who_may_not_talk_to_it_is_told_why_and_it_is_not_asked(
    platform: Hosted, tmp_path: Path
) -> None:
    _deployed(tmp_path)
    platform.visitor = True
    platform.session = {"opens": False, "reason": "You may see it, not talk to it."}
    refused = _cli("ask", "books", "hello")
    assert refused.exit_code == 1
    assert "You may see it, not talk to it." in refused.output
    assert "nothing at this address" in _cli("ask", "nobody", "hello").output
    assert not any(r.url.host.endswith("datalayer.ai") for r in platform.asked)


def test_its_owner_is_told_its_addresses_are_off(
    platform: Hosted, tmp_path: Path
) -> None:
    said = _deployed(tmp_path)
    platform.deployments[said["deployment_uid"]]["addresses"] = False
    refused = _cli("ask", "books", "hello")
    assert refused.exit_code == 1 and "--addresses" in refused.output


@pytest.fixture()
def chatted(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """What the chat is opened with, which is not run (`test_chat_always_on`)."""
    opened: list[dict[str, Any]] = []

    def chat(place: Any, **said: Any) -> int:
        opened.append({"base": place.base, "agent": place.agent_uid, **said})
        return 0

    monkeypatch.setattr("agent_runtimes.chat.always_on.chat", chat)
    return opened


def test_connect_opens_the_chat_with_the_agent_at_an_address(
    platform: Hosted, tmp_path: Path, chatted: list[dict[str, Any]]
) -> None:
    _deployed(tmp_path)
    platform.visitor = True
    # Let it act in their name: yes.
    result = _cli("connect", "https://books.agent.datalayer.ai", input="y\n")
    assert result.exit_code == 0, result.output
    assert len(platform.acting) == 1
    [opened] = chatted
    assert opened["base"] == "https://books.agent.datalayer.ai"
    # Its name is asked by the chat, as the person is at a terminal.
    assert opened["name"] is None and opened["agent"]


def test_connect_lets_nothing_act_without_a_yes(
    platform: Hosted, tmp_path: Path, chatted: list[dict[str, Any]]
) -> None:
    _deployed(tmp_path)
    platform.visitor = True
    result = _cli("connect", "https://books.agent.datalayer.ai", input="\n")
    assert result.exit_code == 0, result.output
    assert platform.acting == [] and "goes without odoo:0.0.1" in result.output
    assert len(chatted) == 1


def test_the_table_cuts_an_address_short_and_opens_the_whole_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import io

    from rich.console import Console

    from agent_runtimes.commands import agent_list

    address = "https://pharmaciens-bayart-hensies.agent.datalayer.ai"
    row = {
        "uid": "01MB7S0MDJZKR0T692C2HT84KD",
        "name": "Books",
        "phase": "waiting",
        "access": "owner",
        "engine": "datalayer",
        "billed_to": "jo (user)",
        "address": address,
        "shared_with": "private",
        "reason": "It has spent its credits for today.",
    }
    for terminal in (True, False):
        out = io.StringIO()
        monkeypatch.setattr(
            agent_list,
            "console",
            Console(file=out, force_terminal=terminal, width=160),
        )
        agent_list.print_rows([row])
        text = out.getvalue()
        table, _, after = text.rpartition("\u256f")
        # The reason is under the table, never in a column it would squeeze.
        assert "It has spent" in after and "It has spent" not in table
        if terminal:
            assert "pharmaciens-bayart-hens\u2026" in table
            assert f";{address}\x1b" in table
        else:
            assert address in table and "\x1b" not in text
