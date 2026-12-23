# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Who may call an agent's routes."""

from __future__ import annotations

import asyncio
import time
from typing import Any, Dict, List, Optional, Tuple

import jwt
import pytest
from fastapi.testclient import TestClient
from reactor import PluginPlatform

from agent_runtimes.agents import callers, plugins
from agent_runtimes.agents.callers import (
    AGENT_EMBED_AUDIENCE,
    CallerRefused,
    CallerVerifier,
    bearer_of,
    is_loopback,
    origin_allowed,
)
from agent_runtimes.routes import agentspecs as routes

pytest.importorskip("agentspecs.agents")

# Signed with a key the runtime never has: it asks the platform instead.
SECRET = "a-secret-only-the-platform-holds-long-enough"


def token(**claims: Any) -> str:
    return jwt.encode(
        {"exp": int(time.time()) + 3600, **claims}, SECRET, algorithm="HS256"
    )


class Platform:
    """IAM and Spacer, as the runtime sees them: an answer per address,
    IAM's whoami with the person's ``profile``.
    """

    def __init__(self, status: int = 200, profile: Optional[Dict[str, Any]] = None):
        self.status = status
        self.profile = profile or {}
        self.asked: List[str] = []

    async def __call__(self, url: str, bearer: str) -> Tuple[int, Dict[str, Any]]:
        self.asked.append(url)
        if self.status != 200 or not url.endswith("/whoami"):
            return self.status, {}
        return self.status, {"success": True, "profile": dict(self.profile)}


@pytest.fixture(autouse=True)
def platform_urls(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATALAYER_IAM_URL", "http://iam")
    monkeypatch.setenv("DATALAYER_SPACER_URL", "http://spacer")
    monkeypatch.delenv("DATALAYER_UI_URL", raising=False)
    monkeypatch.delenv("DATALAYER_RUN_URL", raising=False)


def test_a_person_is_whom_iam_accepts_and_is_asked_once() -> None:
    platform = Platform()
    verifier = CallerVerifier(fetch=platform)
    person = token(sub="u1")
    caller = asyncio.run(verifier.verify(person))
    assert (caller.kind, caller.uid) == ("person", "u1")
    asyncio.run(verifier.verify(person))
    assert platform.asked == ["http://iam/api/iam/v1/whoami"]


def test_a_persons_emoji_is_what_iams_whoami_says_of_them() -> None:
    """Their token carries no emoji: IAM's whoami, asked as the token is
    verified, says the one they chose (``profile.emoji_s``), none as ``""``."""
    chose = CallerVerifier(fetch=Platform(profile={"uid": "u1", "emoji_s": "🦊"}))
    assert asyncio.run(chose.verify(token(sub="u1"))).emoji == "🦊"
    none = CallerVerifier(fetch=Platform(profile={"uid": "u2"}))
    assert asyncio.run(none.verify(token(sub="u2"))).emoji == ""
    # A token's own claim is never read for it.
    claimed = token(sub="u3", user={"handle": "u3", "emoji": "🐍"})
    assert asyncio.run(none.verify(claimed)).emoji == ""


def test_a_principals_own_token_is_a_principal_never_a_person() -> None:
    """A deployment's principal is verified at IAM as anybody, and is
    then a principal: a route for a person refuses it."""
    platform = Platform()
    verifier = CallerVerifier(fetch=platform)
    caller = asyncio.run(
        verifier.verify(token(sub="01P", agent_uid="01P", agentspec_uid="01APP"))
    )
    assert (caller.kind, caller.uid, caller.agentspec_uid) == (
        "principal",
        "01P",
        "01APP",
    )
    assert platform.asked == ["http://iam/api/iam/v1/whoami"]
    # A person's token acting through an agent stays the person's.
    through = asyncio.run(verifier.verify(token(sub="u1", agent_uid="01P")))
    assert (through.kind, through.uid) == ("person", "u1")


class Grants:
    """IAM's task-grant route: its status, and whether the grant stands."""

    def __init__(self, status: int = 200, live: bool = True):
        self.status, self.live = status, live
        self.asked: List[str] = []

    async def __call__(self, url: str, bearer: str) -> tuple:
        self.asked.append(url)
        return self.status, self.live


def test_a_task_grants_token_is_verified_where_iam_takes_it() -> None:
    """IAM's whoami refuses a run's token (narrowed tokens fail closed): it is
    verified at the task grant's own route, and only
    while its grant stands."""
    whoami, grants = Platform(), Grants()
    verifier = CallerVerifier(fetch=whoami, fetch_live=grants)
    caller = asyncio.run(verifier.verify(token(sub="u1", task_grant_uid="g1")))
    assert (caller.kind, caller.uid) == ("person", "u1")
    assert grants.asked == ["http://iam/api/iam/v1/oauth/task-grants/live"]
    assert whoami.asked == []
    principal = asyncio.run(
        verifier.verify(
            token(
                sub="01P", agent_uid="01P", agentspec_uid="01APP", task_grant_uid="g2"
            )
        )
    )
    assert (principal.kind, principal.uid) == ("principal", "01P")


def test_a_task_grants_token_is_refused_once_its_grant_no_longer_stands() -> None:
    revoked = CallerVerifier(fetch=Platform(), fetch_live=Grants(live=False))
    with pytest.raises(CallerRefused) as refused:
        asyncio.run(revoked.verify(token(sub="u1", task_grant_uid="g1")))
    assert refused.value.status == 401 and "no longer stands" in refused.value.reason
    unknown = CallerVerifier(
        fetch=Platform(), fetch_live=Grants(status=403, live=False)
    )
    with pytest.raises(CallerRefused) as refused:
        asyncio.run(unknown.verify(token(sub="u1", task_grant_uid="g1")))
    assert refused.value.status == 401


def test_an_embed_token_is_whom_spacer_accepts_for_its_application() -> None:
    platform = Platform()
    verifier = CallerVerifier(fetch=platform)
    embed = token(
        sub="owner", aud=AGENT_EMBED_AUDIENCE, agentspec_uid="web-investigator"
    )
    caller = asyncio.run(verifier.verify(embed, "web-investigator"))
    assert (caller.kind, caller.agentspec_uid) == ("embed", "web-investigator")
    assert platform.asked == [
        "http://spacer/api/spacer/v1/agents/web-investigator/embedded"
    ]
    with pytest.raises(CallerRefused, match="another agent"):
        asyncio.run(verifier.verify(embed, "inbox-triage"))


def test_an_embed_token_says_its_visit_and_what_it_may_do() -> None:
    """The visit its owner's server issued it for, kept across the
    tokens renewed for it — else the token's own id — and its scope."""
    verifier = CallerVerifier(fetch=Platform())
    claims = {
        "sub": "owner",
        "aud": AGENT_EMBED_AUDIENCE,
        "agentspec_uid": "web-investigator",
    }
    named = token(**claims, jti="t-1", visit="v-9", scope="read decide session")
    caller = asyncio.run(verifier.verify(named, "web-investigator"))
    assert (caller.visit, caller.scopes) == ("v-9", ("read", "decide", "session"))
    unnamed = token(**claims, jti="t-2")
    caller = asyncio.run(verifier.verify(unnamed, "web-investigator"))
    assert (caller.visit, caller.scopes) == ("t-2", ())


def test_what_the_platform_refuses_or_cannot_say_is_refused() -> None:
    with pytest.raises(CallerRefused) as refused:
        asyncio.run(CallerVerifier(fetch=Platform(401)).verify(token(sub="u1")))
    assert refused.value.status == 401
    with pytest.raises(CallerRefused) as unavailable:
        asyncio.run(CallerVerifier(fetch=Platform(500)).verify(token(sub="u1")))
    assert unavailable.value.status == 503
    with pytest.raises(CallerRefused, match="expired"):
        asyncio.run(CallerVerifier(fetch=Platform()).verify(token(sub="u1", exp=1)))
    with pytest.raises(CallerRefused, match="not one this platform issues"):
        asyncio.run(CallerVerifier(fetch=Platform()).verify("not-a-token"))


def test_a_runtime_that_does_not_know_iam_refuses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DATALAYER_IAM_URL")
    with pytest.raises(CallerRefused) as refused:
        asyncio.run(CallerVerifier(fetch=Platform()).verify(token(sub="u1")))
    assert refused.value.status == 503


def test_the_platform_names_its_origins(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "AGENT_RUNTIMES_APP_ORIGINS", "https://datalayer.ai, https://datalayer.app/"
    )
    monkeypatch.setenv("DATALAYER_RUN_URL", "https://run1.datalayer.run/api")
    assert callers.platform_origins() == (
        "https://datalayer.ai",
        "https://datalayer.app",
        "https://run1.datalayer.run",
    )


def test_what_is_remembered_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(callers, "CACHE_SIZE", 3)
    clock = [0.0]
    verifier = CallerVerifier(fetch=Platform(), clock=lambda: clock[0])
    for index in range(5):
        asyncio.run(verifier.verify(token(sub=f"u{index}")))
    assert len(verifier._verified) == 3
    # What has expired goes first.
    clock[0] = callers.CACHE_SECONDS + 1
    asyncio.run(verifier.verify(token(sub="late")))
    assert len(verifier._verified) == 1


def test_a_verified_token_is_trusted_for_minutes_not_for_its_life() -> None:
    platform = Platform()
    clock = [0.0]
    verifier = CallerVerifier(fetch=platform, clock=lambda: clock[0])
    person = token(sub="u1")
    asyncio.run(verifier.verify(person))
    clock[0] = callers.CACHE_SECONDS + 1
    asyncio.run(verifier.verify(person))
    assert len(platform.asked) == 2


def test_the_small_rules() -> None:
    assert is_loopback("127.0.0.1") and is_loopback("::1") and is_loopback("localhost")
    assert (
        not is_loopback("10.0.0.4")
        and not is_loopback("testclient")
        and not is_loopback(None)
    )
    assert (
        bearer_of("Bearer abc ") == "abc"
        and bearer_of("Basic abc") == ""
        and bearer_of(None) == ""
    )
    assert origin_allowed(None, ("https://a.example",))
    # A supplied origin is named, or refused: an empty list names nobody.
    assert not origin_allowed("https://b.example", ())
    assert origin_allowed("https://a.example/", ("https://a.example",))
    assert not origin_allowed("https://b.example", ("https://a.example",))
    # A page this machine serves is a developer's.
    assert origin_allowed("http://localhost:3063", ())
    assert origin_allowed("http://127.0.0.1:8765", ())


WEB_INVESTIGATOR = {
    "schema": "agent/v1",
    "id": "web-investigator",
    "name": "Web research",
    "kind": "chat",
    "extends": "crawler:0.0.1",
    "emoji": "\U0001f50e",
    "mcp_servers": [{"server": "tavily:0.0.1"}],
}


@pytest.fixture
def remote(monkeypatch: pytest.MonkeyPatch) -> Any:
    """The runtime's routes, called from elsewhere, with a fake platform."""
    from agent_runtimes.app import create_app

    platform = Platform()
    monkeypatch.setattr(callers, "VERIFIER", CallerVerifier(fetch=platform))
    monkeypatch.setattr(routes, "VERIFIER", callers.VERIFIER)
    monkeypatch.setattr(plugins, "PLATFORM", PluginPlatform())
    routes._RUNNING.clear()
    with TestClient(create_app(), client=("10.0.0.4", 50000)) as client:
        client.platform = platform
        yield client
    routes._RUNNING.clear()


def run(app: dict) -> None:
    from agent_runtimes.agents.loading import load_agent

    loaded = load_agent(app)
    plugins.register_app(loaded)
    routes._RUNNING["default"] = loaded.id


def test_a_remote_call_without_a_token_is_refused(remote: Any) -> None:
    run(WEB_INVESTIGATOR)
    for method, path in (
        ("post", "/api/v1/agents/configure"),
        ("get", "/api/v1/agents"),
        ("get", "/api/v1/agents/current"),
    ):
        response = getattr(remote, method)(
            path, **({"json": {"app": WEB_INVESTIGATOR}} if method == "post" else {})
        )
        assert response.status_code == 401, path
    assert remote.platform.asked == []


def test_a_person_reads_and_an_embed_cannot_configure(remote: Any) -> None:
    run(WEB_INVESTIGATOR)
    person = {"Authorization": f"Bearer {token(sub='u1')}"}
    assert (
        remote.get("/api/v1/agents/current", headers=person).json()["id"]
        == "web-investigator"
    )
    embed = {
        "Authorization": f"Bearer {token(sub='u1', aud=AGENT_EMBED_AUDIENCE, agentspec_uid='web-investigator')}"
    }
    assert (
        remote.post(
            "/api/v1/agents/decide", headers=embed, json={"tool": "tavily_search"}
        ).status_code
        == 200
    )
    assert (
        remote.post(
            "/api/v1/agents/configure",
            headers=embed,
            json={"agentspec": WEB_INVESTIGATOR},
        ).status_code
        == 403
    )


def test_a_page_elsewhere_cannot_reach_a_local_runtime_through_the_browser(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent_runtimes.app import create_app

    monkeypatch.setattr(plugins, "PLATFORM", PluginPlatform())
    routes._RUNNING.clear()
    with TestClient(create_app(), client=("127.0.0.1", 50000)) as local:
        hostile = {"Origin": "https://evil.example"}
        response = local.post(
            "/api/v1/agents/configure",
            headers=hostile,
            json={"agentspec": WEB_INVESTIGATOR},
        )
        assert response.status_code == 403
        assert (
            local.get(
                "/api/v1/agents", headers={"Origin": "http://localhost:3063"}
            ).status_code
            == 200
        )
    routes._RUNNING.clear()


def test_an_application_configured_while_a_token_is_checked_is_not_answered_for(
    remote: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from agent_runtimes.agents.loading import load_agent

    run(WEB_INVESTIGATOR)
    other = load_agent({**WEB_INVESTIGATOR, "id": "other-app", "name": "Another"})
    verify = callers.VERIFIER.verify

    async def slow(token: str, agentspec_uid: str = "") -> Any:
        # Another agent is configured while the platform is asked.
        plugins.register_app(other)
        routes._RUNNING["default"] = other.id
        return await verify(token, agentspec_uid)

    monkeypatch.setattr(callers.VERIFIER, "verify", slow)
    embed = {
        "Authorization": f"Bearer {token(sub='u1', aud=AGENT_EMBED_AUDIENCE, agentspec_uid='web-investigator')}"
    }
    assert (
        remote.get("/api/v1/agents/current", headers=embed).json()["id"]
        == "web-investigator"
    )


def test_a_public_application_answers_nobody_without_a_token(
    remote: Any,
) -> None:
    """Signed out, a visitor talks to it on the runtime it runs on, with a
    visitor's token: no runtime answers a caller who says nobody."""
    run(
        {
            **WEB_INVESTIGATOR,
            "deployment": {
                "hosted": {"visibility": "public"},
                "embedded": {"origins": ["https://shop.example"]},
            },
        }
    )
    refused = remote.get("/api/v1/agents/current")
    assert refused.status_code == 401
    assert refused.json()["detail"] == "Who is calling is not said: send a token."
    assert (
        remote.get(
            "/api/v1/agents/current", headers={"Origin": "https://evil.example"}
        ).status_code
        == 403
    )
    assert (
        remote.post(
            "/api/v1/agents/configure", json={"agentspec": WEB_INVESTIGATOR}
        ).status_code
        == 401
    )
