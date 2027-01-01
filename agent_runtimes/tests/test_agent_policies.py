# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A runtime launched for an Agent reads what applies to that agent, and nothing else.

``DATALAYER_AGENT_UID`` names the Operator's Agent: the Shield's documents
are pulled from ``/mcp-policies/shield/agents/{agent_uid}`` and the skills
and guards layers from ``/mcp-policies/agent-permissions/agents/{agent_uid}``;
without it, the account's routes, as before. A refusal of the agent's route
is an outage (the copy held until it expires, then refused), never a read of
the account's route. The agent's own layer only narrows. A push for another
agent is not a reason to read IAM. And ``agent permissions`` reads and sets
the agent level. Every IAM here is a loopback port or a stand-in.
"""

from __future__ import annotations

import base64
import json
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from typing import Any, Dict, Iterator, List, Optional, Tuple

import pytest
from agent_shield.saas import ManagedPolicies, PolicyUnavailable
from agent_shield.saas.permissions import (
    PermissionsUnavailable,
    effective_permissions,
    read_layers,
)
from typer.testing import CliRunner

from agent_runtimes.commands import permissions as command
from agent_runtimes.guardrails import managed_policies
from agent_runtimes.guardrails.agent_permissions import (
    agent_permissions,
    use_permissions_source,
)
from agent_runtimes.guardrails.managed_policies import runtime_policies

OWNER = "01OWNER0000000000000000000"
AGENT = "01AGENT0000000000000000000"
OTHER_AGENT = "01OTHERAGENT00000000000000"
ORG = "01ORGANIZATION"
TEAM = "01TEAM"

SHIELD_ACCOUNT = "/api/iam/v1/mcp-policies/shield/accounts/"
SHIELD_AGENT = "/api/iam/v1/mcp-policies/shield/agents/"
PERMISSIONS_ACCOUNT = "/api/iam/v1/mcp-policies/agent-permissions/accounts/"
PERMISSIONS_AGENT = "/api/iam/v1/mcp-policies/agent-permissions/agents/"
AGENT_LAYER = "/api/iam/v1/mcp-policies/agent/"


def jwt_of(uid: str) -> str:
    payload = (
        base64.urlsafe_b64encode(json.dumps({"user": {"uid": uid}}).encode())
        .decode()
        .rstrip("=")
    )
    return f"header.{payload}.signature"


def document(scope: str, subject: str, version: int, expires: datetime) -> dict:
    return {
        "scope": scope,
        "version": version,
        "subject": subject,
        "rules": [],
        "expires": expires.isoformat(),
    }


class Iam:
    """IAM over HTTP: what each path answers, and every request it was asked."""

    def __init__(self) -> None:
        self.asked: List[Tuple[str, str, Optional[Any]]] = []
        #: path prefix → (status, body); the first prefix that matches answers.
        self.answers: Dict[str, Tuple[int, Any]] = {}
        iam = self

        class Handler(BaseHTTPRequestHandler):
            def _answer(self, method: str) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                sent = json.loads(self.rfile.read(length)) if length else None
                iam.asked.append((method, self.path, sent))
                status, body = next(
                    (
                        answer
                        for prefix, answer in iam.answers.items()
                        if self.path.startswith(prefix)
                    ),
                    (404, {"detail": "no route"}),
                )
                raw = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self) -> None:  # noqa: N802 - the handler's name
                self._answer("GET")

            def do_PUT(self) -> None:  # noqa: N802 - the handler's name
                self._answer("PUT")

            def log_message(self, *args: Any) -> None:
                return None

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def paths(self) -> List[str]:
        return [path for _, path, _ in self.asked]

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def iam(monkeypatch: pytest.MonkeyPatch) -> Iterator[Iam]:
    served = Iam()
    monkeypatch.setenv("DATALAYER_IAM_URL", served.url)
    monkeypatch.setenv("DATALAYER_USER_TOKEN", jwt_of(OWNER))
    monkeypatch.delenv("DATALAYER_API_KEY", raising=False)
    monkeypatch.delenv("DATALAYER_AI_AGENTS_URL", raising=False)
    monkeypatch.delenv("DATALAYER_AGENT_UID", raising=False)
    managed_policies.use_source(None)
    use_permissions_source(None)
    yield served
    managed_policies.use_source(None)
    served.close()


def served_documents(*documents: dict, expires: datetime) -> Tuple[int, Dict[str, Any]]:
    return 200, {
        "success": True,
        "policies": list(documents),
        "expires": expires.isoformat(),
    }


class TestTheShieldsDocuments:
    def test_a_runtime_for_an_agent_reads_the_agents_route(
        self, iam: Iam, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("DATALAYER_AGENT_UID", AGENT)
        expires = datetime.now(timezone.utc) + timedelta(minutes=5)
        iam.answers[SHIELD_AGENT] = served_documents(
            document("organization", ORG, 3, expires),
            document("team", TEAM, 2, expires),
            document("session", AGENT, 1, expires),
            expires=expires,
        )
        policies = runtime_policies().in_force()
        assert [p.scope for p in policies] == ["organization", "team", "session"]
        assert iam.paths() == [f"{SHIELD_AGENT}{AGENT}"]
        assert runtime_policies().agent_uid == AGENT

    def test_a_runtime_for_no_agent_reads_the_accounts_route(self, iam: Iam) -> None:
        expires = datetime.now(timezone.utc) + timedelta(minutes=5)
        iam.answers[SHIELD_ACCOUNT] = served_documents(
            document("organization", ORG, 3, expires), expires=expires
        )
        assert [p.scope for p in runtime_policies().in_force()] == ["organization"]
        assert iam.paths() == [f"{SHIELD_ACCOUNT}{OWNER}"]
        assert runtime_policies().agent_uid == ""

    @pytest.mark.parametrize("status", [403, 404, 503])
    def test_a_refusal_keeps_the_copy_until_it_expires_then_refuses_never_the_accounts_route(
        self, iam: Iam, monkeypatch: pytest.MonkeyPatch, status: int
    ) -> None:
        monkeypatch.setenv("DATALAYER_AGENT_UID", AGENT)
        expires = datetime.now(timezone.utc) + timedelta(minutes=5)
        iam.answers[SHIELD_AGENT] = served_documents(
            document("organization", ORG, 3, expires), expires=expires
        )
        # The account's route would answer, and must never be asked.
        iam.answers[SHIELD_ACCOUNT] = served_documents(expires=expires)
        managed = runtime_policies().managed()
        assert managed is not None
        assert [p.scope for p in managed.pull()] == ["organization"]

        iam.answers[SHIELD_AGENT] = (status, {"detail": "refused"})
        # The copy held is honoured while it lasts.
        assert [p.scope for p in managed.pull()] == ["organization"]
        # Expired, the next pull refuses in IAM's sentence.
        monkeypatch.setattr(managed, "clock", lambda: expires + timedelta(seconds=1))
        with pytest.raises(PolicyUnavailable, match=f"answered {status} to"):
            managed.pull()
        assert set(iam.paths()) == {f"{SHIELD_AGENT}{AGENT}"}

    def test_nothing_held_and_the_agents_route_refused_is_the_shields_refusal(
        self, iam: Iam, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("DATALAYER_AGENT_UID", AGENT)
        iam.answers[SHIELD_AGENT] = (503, {"detail": "agents unreachable"})
        with pytest.raises(PolicyUnavailable, match="holds no copy"):
            runtime_policies().in_force()
        assert iam.paths() == [f"{SHIELD_AGENT}{AGENT}"]


def proof_of(agent: str = "") -> str:
    """A launch proof as the Operator mints it, naming its Agent when one is said."""
    import jwt

    claims = {"sub": "runtime-1", "deployment_uid": "01DEPLOYMENT"}
    if agent:
        claims["agent_uid"] = agent
    return jwt.encode(claims, "signed-by-the-operator", algorithm="HS256")


class TestTheAgentTheProofNames:
    """A runtime taken from the pool is told its Agent by the proof of its launch."""

    @pytest.fixture(autouse=True)
    def no_proof(self, iam: Iam, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
        from agent_runtimes.agents.principal import forget_runtime_proof

        monkeypatch.setenv("DATALAYER_AI_AGENTS_URL", "https://ai-agents.test")
        monkeypatch.setenv("DATALAYER_MCP_SERVER_URL", "https://mcp.test/mcp")
        forget_runtime_proof()
        yield
        forget_runtime_proof()

    def test_the_proofs_agent_is_the_runtimes_and_signs_in(self, iam: Iam) -> None:
        from agent_runtimes.agents.principal import give_runtime_proof, launched_agent
        from agent_runtimes.mcp.auth.agent_key import sign_in_of_this_runtime

        assert managed_policies.agent_of_runtime() == ""
        assert sign_in_of_this_runtime() is None
        give_runtime_proof(proof_of(AGENT.lower()), "the-pods-secret")
        assert launched_agent() == AGENT
        assert managed_policies.agent_of_runtime() == AGENT
        sign_in = sign_in_of_this_runtime()
        assert sign_in is not None and sign_in.client_id == f"agent:{AGENT}"

    def test_documents_first_read_after_the_proof_are_the_agents(
        self, iam: Iam
    ) -> None:
        from agent_runtimes.agents.principal import give_runtime_proof

        expires = datetime.now(timezone.utc) + timedelta(minutes=5)
        iam.answers[SHIELD_AGENT] = served_documents(
            document("session", AGENT, 1, expires), expires=expires
        )
        iam.answers[PERMISSIONS_AGENT] = (200, {"layers": []})
        give_runtime_proof(proof_of(AGENT), "the-pods-secret")
        assert [p.scope for p in runtime_policies().in_force()] == ["session"]
        agent_permissions()
        assert iam.paths() == [
            f"{SHIELD_AGENT}{AGENT}",
            f"{PERMISSIONS_AGENT}{AGENT}",
        ]

    @pytest.mark.asyncio
    async def test_documents_read_for_the_account_are_read_again_for_the_agent(
        self, iam: Iam
    ) -> None:
        import asyncio

        from agent_runtimes.agents.principal import give_runtime_proof

        expires = datetime.now(timezone.utc) + timedelta(minutes=5)
        iam.answers[SHIELD_ACCOUNT] = served_documents(
            document("organization", ORG, 3, expires), expires=expires
        )
        iam.answers[SHIELD_AGENT] = served_documents(
            document("team", TEAM, 2, expires),
            document("session", AGENT, 1, expires),
            expires=expires,
        )
        policies = runtime_policies()
        assert [p.scope for p in policies.in_force()] == ["organization"]
        told: List[List[str]] = []
        stop = policies.listen(
            lambda changed: told.append([p.scope for p in changed]), lambda _: None
        )
        try:
            give_runtime_proof(proof_of(AGENT), "the-pods-secret")
            # At once: nothing more is decided with the account's documents.
            assert policies.agent_uid == AGENT
            managed = policies.managed()
            assert managed is not None and managed.kept is None
            for _ in range(200):
                if told:
                    break
                await asyncio.sleep(0.01)
            # Pulled off the call, and told to who listens.
            assert told == [["team", "session"]]
            assert iam.paths()[:2] == [
                f"{SHIELD_ACCOUNT}{OWNER}",
                f"{SHIELD_AGENT}{AGENT}",
            ]
            assert f"{SHIELD_ACCOUNT}{OWNER}" not in iam.paths()[1:]
            # The same proof given again reads nothing again.
            assert policies.read_for_agent() is False
        finally:
            stop()
            from agent_runtimes.mcp.auth import agent_key

            for task in list(agent_key._WARMING):
                task.cancel()

    def test_the_agents_route_refused_after_the_proof_is_never_the_accounts(
        self, iam: Iam
    ) -> None:
        from agent_runtimes.agents.principal import give_runtime_proof

        expires = datetime.now(timezone.utc) + timedelta(minutes=5)
        iam.answers[SHIELD_ACCOUNT] = served_documents(
            document("organization", ORG, 3, expires), expires=expires
        )
        iam.answers[SHIELD_AGENT] = (403, {"detail": "refused"})
        assert [p.scope for p in runtime_policies().in_force()] == ["organization"]
        give_runtime_proof(proof_of(AGENT), "the-pods-secret")
        with pytest.raises(PolicyUnavailable, match="holds no copy"):
            runtime_policies().in_force()
        assert iam.paths() == [f"{SHIELD_ACCOUNT}{OWNER}", f"{SHIELD_AGENT}{AGENT}"]

    def test_a_proof_naming_another_agent_than_the_environment_is_refused(
        self, iam: Iam, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from agent_runtimes.agents.principal import (
            give_runtime_proof,
            holds_a_pod_secret,
            launched_for,
        )

        monkeypatch.setenv("DATALAYER_AGENT_UID", AGENT)
        with pytest.raises(ValueError, match=f"names the agent {OTHER_AGENT}"):
            give_runtime_proof(proof_of(OTHER_AGENT), "the-pods-secret")
        # Nothing of it is kept.
        assert launched_for() == "" and not holds_a_pod_secret()
        assert managed_policies.agent_of_runtime() == AGENT
        # The same Agent in both, whatever the case, is kept.
        give_runtime_proof(proof_of(AGENT.lower()), "the-pods-secret")
        assert launched_for() == "01DEPLOYMENT"

    def test_a_proof_that_names_no_agent_changes_nothing(
        self, iam: Iam, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from agent_runtimes.agents.principal import give_runtime_proof, launched_agent
        from agent_runtimes.mcp.auth.agent_key import sign_in_of_this_runtime

        expires = datetime.now(timezone.utc) + timedelta(minutes=5)
        iam.answers[SHIELD_ACCOUNT] = served_documents(
            document("organization", ORG, 3, expires), expires=expires
        )
        assert [p.scope for p in runtime_policies().in_force()] == ["organization"]
        assert give_runtime_proof(proof_of(), "the-pods-secret") == "01DEPLOYMENT"
        assert launched_agent() == "" and managed_policies.agent_of_runtime() == ""
        assert sign_in_of_this_runtime() is None
        assert runtime_policies().read_for_agent() is False
        assert [p.scope for p in runtime_policies().in_force()] == ["organization"]
        assert iam.paths() == [f"{SHIELD_ACCOUNT}{OWNER}"]
        # With the Agent in the environment, as a runtime made for it has it.
        monkeypatch.setenv("DATALAYER_AGENT_UID", AGENT)
        assert managed_policies.agent_of_runtime() == AGENT


class TestPushes:
    @pytest.fixture
    def pulls(self, monkeypatch: pytest.MonkeyPatch) -> List[int]:
        counted: List[int] = []

        async def refresh(_: ManagedPolicies) -> None:
            counted.append(1)

        # Told of a change, the Shield's copy pulls IAM (`ManagedPolicies.hold_socket`).
        monkeypatch.setattr(ManagedPolicies, "refresh", refresh)
        return counted

    def test_a_push_for_this_agent_concerns_it_another_agents_does_not(
        self, iam: Iam, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("DATALAYER_AGENT_UID", AGENT)
        expires = datetime.now(timezone.utc) + timedelta(minutes=5)
        iam.answers[SHIELD_AGENT] = served_documents(expires=expires)
        policies = runtime_policies()
        policies.in_force()
        managed = policies.managed()
        assert managed is not None
        concerns = managed.source.concerns
        assert concerns({"scope": "agent", "subject_uid": AGENT})
        assert not concerns({"scope": "agent", "subject_uid": OTHER_AGENT})
        # An entity's document may be what applies here: IAM decides, so it pulls.
        assert concerns({"scope": "team", "subject_uid": TEAM})
        assert concerns({"scope": "organization", "subject_uid": ORG})

    def test_an_agents_push_on_a_runtime_for_no_agent_does_not_concern_it(
        self, iam: Iam
    ) -> None:
        expires = datetime.now(timezone.utc) + timedelta(minutes=5)
        iam.answers[SHIELD_ACCOUNT] = served_documents(expires=expires)
        policies = runtime_policies()
        policies.in_force()
        managed = policies.managed()
        assert managed is not None
        concerns = managed.source.concerns
        assert not concerns({"scope": "agent", "subject_uid": AGENT})
        assert concerns({"scope": "team", "subject_uid": TEAM})

    async def test_over_the_socket_another_agents_push_is_ignored(
        self, iam: Iam, monkeypatch: pytest.MonkeyPatch, pulls: List[int]
    ) -> None:
        import asyncio
        import socket as sockets

        from websockets.asyncio.server import ServerConnection, serve

        with sockets.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        monkeypatch.setenv("DATALAYER_AGENT_UID", AGENT)
        monkeypatch.setenv("DATALAYER_AI_AGENTS_URL", f"http://127.0.0.1:{port}")
        expires = datetime.now(timezone.utc) + timedelta(minutes=5)
        iam.answers[SHIELD_AGENT] = served_documents(expires=expires)
        told = asyncio.Event()

        async def push(connection: ServerConnection) -> None:
            for scope, subject in (
                ("agent", OTHER_AGENT),
                ("agent", AGENT),
                ("team", TEAM),
            ):
                await connection.send(
                    json.dumps(
                        {
                            "event": "shield_policy_changed",
                            "data": {
                                "scope": scope,
                                "subject_uid": subject,
                                "version": 2,
                            },
                        }
                    )
                )
            told.set()
            await connection.wait_closed()

        policies = runtime_policies()
        before = policies.pushed
        async with serve(push, "127.0.0.1", port):
            policies.in_force()
            stop = policies.listen(lambda _: None, lambda _: None)
            try:
                await asyncio.wait_for(told.wait(), 5)
                for _ in range(300):
                    if len(pulls) >= 2:
                        break
                    await asyncio.sleep(0.01)
                await asyncio.sleep(0.05)
            finally:
                stop()
                policies.use_socket(None)
        # This agent's push and the team's pulled; the other agent's did not.
        assert len(pulls) == 2
        assert policies.pushed - before == 2


def layer(scope: str, subject: str, **rules: Any) -> dict:
    return {"scope": scope, "subject": subject, **rules}


class TestTheAgentsOwnLayer:
    def test_it_narrows_and_never_widens(self) -> None:
        effective = effective_permissions(
            [
                layer(
                    "agent",
                    AGENT,
                    skills={"deny": ["pdf"], "allow": ["github", "pdf", "slack"]},
                ),
                layer(
                    "organization",
                    ORG,
                    skills={"deny": ["slack"], "allow": ["github", "slack"]},
                ),
                layer(
                    "team",
                    TEAM,
                    guards={"required": ["sensitive-data-guard"], "disabled": []},
                ),
            ]
        )
        # Folded last, after its entity's layers.
        assert [item.scope for item in effective.layers] == [
            "organization",
            "team",
            "agent",
        ]
        # The agent's allow list names pdf: the organization's still leaves it out.
        assert effective.skill_refusal("pdf") is not None
        # The organization's deny stands although the agent allows slack.
        assert "the organization" in (effective.skill_refusal("slack") or "")
        assert effective.skill_refusal("github") is None
        assert effective.denied == {
            "slack": [f"the organization {ORG}"],
            "pdf": [f"the agent {AGENT}"],
        }

    def test_it_cannot_turn_off_a_guard_its_entity_requires(self) -> None:
        effective = effective_permissions(
            [
                layer(
                    "team",
                    TEAM,
                    guards={"required": ["sensitive-data-guard"], "disabled": []},
                ),
                layer(
                    "agent",
                    AGENT,
                    guards={"required": [], "disabled": ["sensitive-data-guard"]},
                ),
            ]
        )
        assert effective.required == {"sensitive-data-guard": [f"the team {TEAM}"]}
        assert effective.disabled == {}

    def test_a_runtime_for_an_agent_reads_the_agents_layers(
        self, iam: Iam, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("DATALAYER_AGENT_UID", AGENT)
        iam.answers[PERMISSIONS_AGENT] = (
            200,
            {
                "success": True,
                "layers": [
                    layer("organization", ORG, version=2),
                    layer(
                        "agent",
                        AGENT,
                        version=1,
                        skills={"deny": ["github"], "allow": None},
                    ),
                ],
            },
        )
        assert agent_permissions().denied == {"github": [f"the agent {AGENT}"]}
        assert iam.paths() == [f"{PERMISSIONS_AGENT}{AGENT}"]

    def test_a_runtime_for_no_agent_reads_the_accounts_layers(self, iam: Iam) -> None:
        iam.answers[PERMISSIONS_ACCOUNT] = (200, {"success": True, "layers": []})
        assert agent_permissions().layers == ()
        assert iam.paths() == [f"{PERMISSIONS_ACCOUNT}{OWNER}"]

    def test_the_agents_route_refused_refuses_and_never_reads_the_accounts(
        self, iam: Iam, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("DATALAYER_AGENT_UID", AGENT)
        iam.answers[PERMISSIONS_AGENT] = (503, {"detail": "agents unreachable"})
        iam.answers[PERMISSIONS_ACCOUNT] = (200, {"success": True, "layers": []})
        with pytest.raises(PermissionsUnavailable, match="answered 503"):
            agent_permissions()
        assert iam.paths() == [f"{PERMISSIONS_AGENT}{AGENT}"]

    def test_read_layers_names_the_agent_in_the_path(self, iam: Iam) -> None:
        iam.answers[PERMISSIONS_AGENT] = (200, {"success": True, "layers": []})
        assert read_layers(iam.url, jwt_of(OWNER), agent=AGENT) == []
        assert iam.paths() == [f"{PERMISSIONS_AGENT}{AGENT}"]


@pytest.fixture
def signed_in(iam: Iam, monkeypatch: pytest.MonkeyPatch) -> Iam:
    client = SimpleNamespace(urls=SimpleNamespace(iam_url=iam.url))
    monkeypatch.setattr(
        "agent_runtimes.agent.launch.make_client", lambda: (client, jwt_of(OWNER))
    )
    return iam


class TestTheCommandsAgentLevel:
    def test_show_agent_prints_what_applies_to_that_agent(self, signed_in: Iam) -> None:
        expires = datetime.now(timezone.utc) + timedelta(minutes=5)
        signed_in.answers[SHIELD_AGENT] = served_documents(
            document("organization", ORG, 3, expires),
            document("session", AGENT, 1, expires),
            expires=expires,
        )
        signed_in.answers[PERMISSIONS_AGENT] = (
            200,
            {
                "success": True,
                "layers": [
                    layer("agent", AGENT, skills={"deny": ["github"], "allow": None})
                ],
            },
        )
        result = CliRunner().invoke(command.app, ["show", "--agent", AGENT])
        assert result.exit_code == 0, result.output
        assert f"in force for the agent {AGENT}:" in result.output
        assert f"organization/{ORG} (version 3)" in result.output
        assert f"session/{AGENT} (version 1)" in result.output
        assert f"github: denied by the agent {AGENT}" in result.output
        assert set(signed_in.paths()) == {
            f"{SHIELD_AGENT}{AGENT}",
            f"{PERMISSIONS_AGENT}{AGENT}",
        }
        as_json = json.loads(
            CliRunner().invoke(command.app, ["show", "--agent", AGENT, "--json"]).output
        )
        assert as_json["agent"] == AGENT
        assert as_json["shield"][1] == {"document": f"session/{AGENT}", "version": 1}

    def test_show_agent_refused_says_so(self, signed_in: Iam) -> None:
        signed_in.answers[PERMISSIONS_AGENT] = (403, {"detail": "not yours"})
        result = CliRunner().invoke(command.app, ["show", "--agent", AGENT])
        assert result.exit_code == 1
        assert "answered 403" in result.output

    def test_tools_at_the_agent_level_reads_iams_layer_route(
        self, signed_in: Iam
    ) -> None:
        signed_in.answers[AGENT_LAYER] = (
            200,
            {
                "version": 4,
                "toolDenylist": ["send_gmail"],
                "approvalPolicy": {"read_drive": "ask"},
            },
        )
        result = CliRunner().invoke(
            command.app, ["tools", "--level", "agent", "--agent", AGENT]
        )
        assert result.exit_code == 0, result.output
        assert signed_in.paths() == [f"{AGENT_LAYER}{AGENT}"]
        assert f"The agent level {AGENT} (version 4):" in result.output
        assert "send_gmail: deny (toolDenylist)" in result.output
        assert "read_drive: ask (approvalPolicy)" in result.output
        unnamed = CliRunner().invoke(command.app, ["tools", "--level", "agent"])
        assert unnamed.exit_code == 2 and "--agent" in unnamed.output

    def test_set_at_the_agent_level_is_the_change_of_policy_tool(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from agent_runtimes.commands import policy_changes
        from agent_runtimes.commands.policy_view import PolicyRefused

        asked: List[Any] = []

        def planned(agent: str, words: Any) -> Any:
            asked.append((agent, words))
            if words[2] == "deny":
                raise PolicyRefused("Only the owner of Desk changes its policy.")
            return policy_changes.Change(
                "Desk", "read_drive: Allow → Ask first", "", lambda: "Saved."
            )

        monkeypatch.setattr(policy_changes, "planned", planned)
        result = CliRunner().invoke(
            command.app,
            ["set", "read_drive", "ask", "--level", "agent", "--agent", AGENT],
        )
        assert result.exit_code == 0, result.output
        assert asked == [(AGENT, ("tool", "read_drive", "ask"))]
        assert result.output == "read_drive: Allow → Ask first\nSaved.\n"
        result = CliRunner().invoke(
            command.app,
            ["set", "read_drive", "deny", "--level", "agent", "--agent", AGENT],
        )
        assert result.exit_code == 1
        assert "Only the owner of Desk changes its policy." in result.output
        unnamed = CliRunner().invoke(
            command.app, ["set", "read_drive", "deny", "--level", "agent"]
        )
        assert unnamed.exit_code == 2 and "--agent" in unnamed.output
