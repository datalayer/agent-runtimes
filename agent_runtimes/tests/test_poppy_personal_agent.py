# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A local runtime's personal agent at a PAP company.

``PoppyPersonalAgentCapability`` given the host's PAP reactor, against the SDK's
Manzanita demo world on an in-process network: a signed-out Session, Device
Sign-In approved on the company's page, the same conversation signed in, an
operation proposed and confirmed only once the person approved it on the
host's approval surface. No token, Session JWT or device code in any answer.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from personal_agent_protocol import (
    APPROVAL_SURFACES,
    CLOCKS,
    PAIRWISE_USER_ID_STORES,
    ApprovalRequest,
    SqlitePairwiseUserIdStore,
)
from personal_agent_protocol.company import build_company, company_app
from personal_agent_protocol.demo.kit import (
    AgentIdentity,
    ClockPlugin,
    InProcessNetwork,
    MutableClock,
    PersonalAgentHost,
    personal_agent_reactor,
)
from personal_agent_protocol.demo.manzanita import CONFIG, ManzanitaPlugin, manzanita
from reactor import PluginManifest

from agent_runtimes.poppy import (
    PoppyCapabilityError,
    PoppyPersonalAgentCapability,
    company_domain,
)
from agent_runtimes.protocols.poppy import poppy_protocol_version

DOMAIN = "manzanita.example"


class Pairwise:
    """The host's pairwise identities: one random id per person and company."""

    def __init__(self, folder: Path) -> None:
        self.store = SqlitePairwiseUserIdStore(folder / "pairwise.sqlite")

    def provide_contributions(self, contributions: Any) -> None:
        contributions.contribute(
            PAIRWISE_USER_ID_STORES, self.store, contribution_id="host", order=50
        )


def _host_plugins(folder: Path, surface: Surface | None = None) -> list[Any]:
    plugins: list[Any] = [
        (PluginManifest(name="pairwise", version="1"), Pairwise(folder))
    ]
    if surface is not None:
        plugins.append((PluginManifest(name="approval-surface", version="1"), surface))
    return plugins


class Surface:
    """The host's approval surface: what the person answers."""

    def __init__(self, answer: bool) -> None:
        self.answer = answer
        self.asked: list[ApprovalRequest] = []

    async def approve(self, request: ApprovalRequest) -> bool:
        self.asked.append(request)
        return self.answer

    def provide_contributions(self, contributions: Any) -> None:
        contributions.contribute(
            APPROVAL_SURFACES, self, contribution_id="person", order=50
        )


def _capability(
    surface: Surface | None, folder: Path, config: Any = None
) -> tuple[PoppyPersonalAgentCapability, Any, MutableClock]:
    clock = MutableClock()
    network = InProcessNetwork()
    atlas = AgentIdentity(domain="atlas.example", name="Atlas")
    network.add(atlas.domain, atlas.website())
    shop, _ = manzanita(network, clock, config=CONFIG if config is None else config)
    host = PersonalAgentHost(atlas, clock)
    http = network.client()
    reactor = personal_agent_reactor(
        host, network=network, http_client=http, plugins=_host_plugins(folder, surface)
    )
    capability = PoppyPersonalAgentCapability(
        reactor=reactor, http_client=http, client_id=atlas.client_id, tenant_id="t1"
    )
    return capability, shop, clock


async def _journey(
    surface: Surface | None, folder: Path, config: Any = None
) -> tuple[PoppyPersonalAgentCapability, Any, Any, list[Any]]:
    capability, shop, clock = _capability(surface, folder, config)
    said: list[Any] = []

    signed_out = await capability.ask(
        DOMAIN, "Where is my jacket order?", user_id="ada"
    )
    said.append(signed_out)
    assert signed_out.authorization == {
        "error": "insufficient_scope",
        "scope": "orders:read orders:write",
    }
    started = await capability.sign_in(DOMAIN, user_id="ada")
    said.append(started)
    assert started.status == "waiting_for_the_person"
    assert started.code and started.open and started.open.startswith("https://")
    # Ada approves on Manzanita's own page.
    await shop.approve_device(started.code, account_id="acct_ada")
    clock.advance(10)
    done = await capability.sign_in_status(DOMAIN, user_id="ada")
    said.append(done)
    assert done.status == "signed_in"
    assert set(done.granted_scopes) == {"orders:read", "orders:write"}
    answer = await capability.ask(
        DOMAIN, "Can I exchange it for a warmer one?", user_id="ada"
    )
    said.append(answer)
    assert len(answer.operations) == 1
    return capability, answer.operations[0], shop, said


def _no_secret(said: list[Any]) -> None:
    text = " ".join(repr(item) + item.model_dump_json() for item in said)
    for secret in (
        "access_token",
        "device_code",
        "refresh_token",
        "Poppy-Session",
    ):
        assert secret not in text, secret
    # A signed token: its header, a dot, its claims. Three letters alone turn up in a random reference.
    assert not re.search(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}", text)


@pytest.mark.asyncio
async def test_signed_in_and_an_operation_confirmed_once_the_person_approves(
    tmp_path: Path,
) -> None:
    surface = Surface(True)
    capability, operation, _, said = await _journey(surface, tmp_path)
    confirmed = await capability.confirm(
        DOMAIN, operation.operation_ref, operation.revision, user_id="ada"
    )
    said.append(confirmed)
    assert confirmed.status == "confirmed"
    assert len(surface.asked) == 1
    asked = surface.asked[0]
    assert asked.arguments == {
        "operation_id": operation.operation_ref,
        "revision": operation.revision,
    }
    # The company's own words and who asks, with the terms and when they end.
    assert asked.summary == operation.summary
    assert asked.company_name == "Manzanita Outfitters"
    assert asked.company_domain == DOMAIN
    assert asked.terms == operation.terms
    assert asked.expires_at is not None
    # What the company said came of it, in its own words: no display, no state of its own.
    assert confirmed.state == "said" and confirmed.result
    session = capability.session_of(DOMAIN, user_id="ada")
    assert session is not None and session["signed_in"] is True
    _no_secret(said)


@pytest.mark.asyncio
async def test_a_confirmed_operation_is_not_confirmed_twice(tmp_path: Path) -> None:
    surface = Surface(True)
    capability, operation, _, _ = await _journey(surface, tmp_path)
    await capability.confirm(
        DOMAIN, operation.operation_ref, operation.revision, user_id="ada"
    )
    with pytest.raises(PoppyCapabilityError) as raised:
        await capability.confirm(
            DOMAIN, operation.operation_ref, operation.revision, user_id="ada"
        )
    assert raised.value.code == "unknown_operation"
    assert len(surface.asked) == 1


@pytest.mark.asyncio
async def test_other_terms_come_back_to_the_person(tmp_path: Path) -> None:
    surface = Surface(True)
    capability, operation, shop, _ = await _journey(surface, tmp_path)
    await shop.revise(
        operation.operation_ref,
        summary="Exchange for the warmer jacket, 5 EUR more",
        terms={**operation.terms, "difference": {"amount": "5", "currency": "EUR"}},
    )
    revised = await capability.confirm(
        DOMAIN, operation.operation_ref, operation.revision, user_id="ada"
    )
    assert revised.status == "new_revision"
    assert revised.operation.revision != operation.revision
    # The person is asked about the new terms, told what changed.
    confirmed = await capability.confirm(
        DOMAIN,
        revised.operation.operation_ref,
        revised.operation.revision,
        user_id="ada",
    )
    assert confirmed.status == "confirmed"
    assert [len(asked.changed) > 0 for asked in surface.asked] == [False, True]
    assert "summary" in surface.asked[1].changed


@pytest.mark.asyncio
async def test_a_declined_approval_says_so_and_is_not_sent_again(
    tmp_path: Path,
) -> None:
    """A company may decline an approval that passes its checks (Operations 6): nothing is
    done, the person is told why in the company's words, and the approval is gone."""
    from personal_agent_protocol.company import Decline

    surface = Surface(True)
    config = replace(
        CONFIG, decline=lambda request: Decline(reason="Not from this account.")
    )
    capability, operation, shop, _ = await _journey(surface, tmp_path, config)
    declined = await capability.confirm(
        DOMAIN, operation.operation_ref, operation.revision, user_id="ada"
    )
    assert declined.status == "declined"
    assert declined.result == "Not from this account."
    assert declined.operation.operation_ref == operation.operation_ref
    record = await shop.operation_record(operation.operation_ref)
    assert (record.status, record.approval) == ("open", None)
    # The same approval is never sent again: the operation is no longer held.
    with pytest.raises(PoppyCapabilityError) as raised:
        await capability.confirm(
            DOMAIN, operation.operation_ref, operation.revision, user_id="ada"
        )
    assert raised.value.code == "unknown_operation"
    assert len(surface.asked) == 1


@pytest.mark.asyncio
async def test_the_approval_says_the_person_approved(tmp_path: Path) -> None:
    """Every approval names its approver (Operations 6): the person, asked on the host's
    own surface."""
    surface = Surface(True)
    capability, operation, shop, _ = await _journey(surface, tmp_path)
    confirmed = await capability.confirm(
        DOMAIN, operation.operation_ref, operation.revision, user_id="ada"
    )
    assert confirmed.status == "confirmed"
    record = await shop.operation_record(operation.operation_ref)
    assert record.approval is not None and record.approval["approver"] == "user"


@pytest.mark.asyncio
async def test_a_standing_permission_approves_as_the_agent(tmp_path: Path) -> None:
    """A standing permission the person gave, with terms its check covers, approves
    without asking: `approver: agent`, with a new random `reference` (Operations 5)."""
    from personal_agent_protocol import AgentInstruction

    surface = Surface(True)
    capability, operation, shop, _ = await _journey(surface, tmp_path)
    instruction = AgentInstruction(
        text="Go ahead with any exchange at Manzanita.", covers=lambda revision: True
    )
    confirmed = await capability.confirm(
        DOMAIN,
        operation.operation_ref,
        operation.revision,
        user_id="ada",
        instruction=instruction,
    )
    assert confirmed.status == "confirmed"
    assert confirmed.approver == "agent"
    assert confirmed.reference and confirmed.reference.startswith("apr_")
    assert surface.asked == []
    record = await shop.operation_record(operation.operation_ref)
    assert record.approval is not None
    assert record.approval["approver"] == "agent"
    assert record.approval["reference"] == confirmed.reference


@pytest.mark.asyncio
async def test_a_permission_that_does_not_cover_the_terms_asks_the_person(
    tmp_path: Path,
) -> None:
    """Any doubt goes to the person: a check that says anything but `True` asks, and the
    approval is the person's, with its own `reference`."""
    from personal_agent_protocol import AgentInstruction

    surface = Surface(True)
    capability, operation, shop, _ = await _journey(surface, tmp_path)
    instruction = AgentInstruction(
        text="Only exchanges under 1 EUR.", covers=lambda revision: None
    )
    confirmed = await capability.confirm(
        DOMAIN,
        operation.operation_ref,
        operation.revision,
        user_id="ada",
        instruction=instruction,
    )
    assert confirmed.status == "confirmed"
    assert confirmed.approver == "user"
    assert confirmed.reference and confirmed.reference.startswith("apr_")
    assert len(surface.asked) == 1


@pytest.mark.asyncio
async def test_an_expired_revision_is_not_asked(tmp_path: Path) -> None:
    surface = Surface(True)
    capability, operation, _, _ = await _journey(surface, tmp_path)
    assert capability._reactor is not None
    clock = capability._reactor.get_contributions(CLOCKS)[0].value
    clock.advance(24 * 3600)
    expired = await capability.confirm(
        DOMAIN, operation.operation_ref, operation.revision, user_id="ada"
    )
    assert expired.status == "not_decided"
    assert surface.asked == []


@pytest.mark.asyncio
async def test_a_session_is_named_one_way_from_its_sid(tmp_path: Path) -> None:
    capability, _, _, _ = await _journey(Surface(True), tmp_path)
    session = capability._links[("ada", DOMAIN)].session
    assert session is not None
    sid = session.sid
    shown = capability.session_of(DOMAIN, user_id="ada")
    assert shown == {
        "ref": hashlib.sha256(sid.encode()).hexdigest()[:12],
        "signed_in": True,
    }
    assert sid not in str(shown)
    assert capability.session_of("other.example", user_id="ada") is None


@pytest.mark.asyncio
async def test_nothing_is_confirmed_when_the_person_says_no(tmp_path: Path) -> None:
    surface = Surface(False)
    capability, operation, _, said = await _journey(surface, tmp_path)
    refused = await capability.confirm(
        DOMAIN, operation.operation_ref, operation.revision, user_id="ada"
    )
    assert refused.status == "not_approved"
    assert refused.operation.revision == operation.revision
    _no_secret([*said, refused])


@pytest.mark.asyncio
async def test_without_an_approval_surface_nothing_is_sent(tmp_path: Path) -> None:
    capability, operation, _, _ = await _journey(None, tmp_path)
    with pytest.raises(PoppyCapabilityError) as raised:
        await capability.confirm(
            DOMAIN, operation.operation_ref, operation.revision, user_id="ada"
        )
    assert raised.value.code == "no_approval_surface"


@pytest.mark.asyncio
async def test_only_a_proposed_revision_is_confirmed(tmp_path: Path) -> None:
    capability, operation, _, _ = await _journey(Surface(True), tmp_path)
    with pytest.raises(PoppyCapabilityError) as raised:
        await capability.confirm(
            DOMAIN, operation.operation_ref, "another", user_id="ada"
        )
    assert raised.value.code == "unknown_operation"


@pytest.mark.asyncio
async def test_scopes_beyond_the_offer_are_not_asked(tmp_path: Path) -> None:
    clock = MutableClock()
    network = InProcessNetwork()
    atlas = AgentIdentity(domain="atlas.example", name="Atlas")
    network.add(atlas.domain, atlas.website())
    manzanita(network, clock, config=CONFIG)
    http = network.client()
    reactor = personal_agent_reactor(
        PersonalAgentHost(atlas, clock),
        network=network,
        http_client=http,
        plugins=_host_plugins(tmp_path),
    )
    capability = PoppyPersonalAgentCapability(
        reactor=reactor, http_client=http, client_id=atlas.client_id
    )
    beyond = await capability.sign_in(DOMAIN, user_id="ada", scopes=("admin",))
    assert beyond.status == "unavailable"
    assert "orders:read" in (beyond.reason or "")


@pytest.mark.asyncio
async def test_a_company_that_binds_its_tokens_is_used_with_proofs(
    tmp_path: Path,
) -> None:
    """Its issuer lists ES256: the sign-in proves, and each request after it (§4.5)."""
    config = replace(CONFIG, dpop_binding="required", dpop_nonces=True)
    capability, operation, _, said = await _journey(Surface(True), tmp_path, config)
    link = capability._links[("ada", DOMAIN)]
    assert link.token is not None and link.token.token_type == "DPoP"
    assert operation.summary
    _no_secret(said)


@pytest.mark.asyncio
async def test_a_company_with_no_issuer_is_reached_signed_out_under_its_domain(
    tmp_path: Path,
) -> None:
    """Its identifier is its HTTPS domain (§3.2), and it offers no sign-in."""
    config = replace(CONFIG, oauth=False, mediated_fields=(), operations=False)
    capability, _, _ = _capability(None, tmp_path, config)

    answer = await capability.ask(DOMAIN, "Do you sell jackets?", user_id="ada")
    assert answer.replies
    session = capability._links[("ada", DOMAIN)].session
    assert session is not None and session.issuer == f"https://{DOMAIN}"
    assert (await capability.discover_company(DOMAIN)).issuer is None
    started = await capability.sign_in(DOMAIN, user_id="ada")
    assert started.status == "unavailable"
    assert "offers no Device Sign-In" in str(started.reason)


@pytest.mark.asyncio
async def test_a_company_that_changes_its_issuer_or_has_none_any_more_is_refused(
    tmp_path: Path,
) -> None:
    """The same identifier with no issuer behind it is another company to its tokens."""
    capability, _, _ = _capability(None, tmp_path)
    await capability.ask(DOMAIN, "Where is my jacket order?", user_id="ada")
    link = capability._links[("ada", DOMAIN)]
    link.company = link.company.model_copy(update={"oauth_metadata": None})
    assert link.company.identifier == f"https://{DOMAIN}"

    with pytest.raises(PoppyCapabilityError) as refused:
        await capability.ask(DOMAIN, "Where is my order?", user_id="ada")
    assert refused.value.code == "issuer_changed"


@pytest.mark.asyncio
async def test_public_metadata_only_without_a_host() -> None:
    capability = PoppyPersonalAgentCapability()
    with pytest.raises(PoppyCapabilityError) as raised:
        await capability.ask(DOMAIN, "hello", user_id="ada")
    assert raised.value.code == "no_host"
    await capability.aclose()
    with pytest.raises(ValueError):
        PoppyPersonalAgentCapability(client_id="https://atlas.example/agent.json")


@pytest.mark.asyncio
async def test_what_it_says_is_sent_as_the_agents_words(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PAP-7.8-01: never as the person's own words."""
    from personal_agent_protocol.demo.manzanita import ManzanitaAgent

    authors: list[str] = []
    respond = ManzanitaAgent.respond

    async def spy(self: Any, turn: Any) -> Any:
        authors.append(turn.author)
        return await respond(self, turn)

    monkeypatch.setattr(ManzanitaAgent, "respond", spy)
    _, _, _, said = await _journey(Surface(True), tmp_path)
    assert authors and set(authors) == {"agent"}
    # And the company's words come back with who wrote them (draft 0.3 §7.4).
    replies = [
        reply
        for answer in said
        if hasattr(answer, "replies")
        for reply in answer.replies
    ]
    assert replies and {reply.author for reply in replies} == {"agent"}


@pytest.mark.asyncio
async def test_it_speaks_the_newest_version_alone(tmp_path: Path) -> None:
    """The 1.0 draft, the newest the SDK has: its Session says it; a company on 0.4 alone is
    refused at discovery, naming the version spoken, and nothing is sent."""
    assert poppy_protocol_version() == "1.0"
    capability, _, _ = _capability(None, tmp_path)
    summary = await capability.discover_company(DOMAIN)
    assert summary.protocol_version == "1.0"
    assert summary.label == f"Manzanita Outfitters ({DOMAIN})"
    answer = await capability.ask(DOMAIN, "Do you sell jackets?", user_id="ada")
    assert answer.company == summary.label
    session = capability._links[("ada", DOMAIN)].session
    assert session is not None and session.protocol_version == "1.0"

    older, _, _ = _capability(
        None, tmp_path / "older", replace(CONFIG, protocol_versions=("0.4",))
    )
    with pytest.raises(PoppyCapabilityError) as refused:
        await older.discover_company(DOMAIN)
    assert refused.value.code == "unsupported_protocol_version"
    assert "PAP 1.0" in str(refused.value)


def test_a_datalayer_agent_is_discovered_at_its_agent_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A name is the agent's host under the configured domain; its HTTPS origin is that
    host; any other domain is itself."""
    monkeypatch.delenv("DATALAYER_COMPANY_HOSTS_DOMAIN", raising=False)
    assert company_domain("shop") == "shop.agent.datalayer.ai"
    assert (
        company_domain("https://shop.agent.datalayer.ai/") == "shop.agent.datalayer.ai"
    )
    assert company_domain("Manzanita.Example.") == DOMAIN
    monkeypatch.setenv("DATALAYER_COMPANY_HOSTS_DOMAIN", "example.test")
    assert (
        company_domain("marketer-01hxk3v9q8m2c4r7t5w6y8z0ab")
        == "marketer-01hxk3v9q8m2c4r7t5w6y8z0ab.agent.example.test"
    )
    for refused in (
        "http://shop.agent.datalayer.ai",
        "https://shop.agent.datalayer.ai/poppy",
        "https://shop.agent.datalayer.ai/?q=1",
        "not_a_label",
        "",
    ):
        with pytest.raises(ValueError):
            company_domain(refused)


@pytest.mark.asyncio
async def test_a_company_named_by_its_agent_name_is_one_company(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``shop``, its address and its host reach the same company, with one Session."""
    monkeypatch.delenv("DATALAYER_COMPANY_HOSTS_DOMAIN", raising=False)
    host = "shop.agent.datalayer.ai"
    clock = MutableClock()
    network = InProcessNetwork()
    atlas = AgentIdentity(domain="atlas.example", name="Atlas")
    network.add(atlas.domain, atlas.website())
    shop = build_company(
        replace(CONFIG, domain=host),
        http_client=network.client(),
        address_resolver=network.resolve,
        plugins=[
            (PluginManifest(name="manzanita", version="1"), ManzanitaPlugin()),
            (PluginManifest(name="clock", version="1"), ClockPlugin(clock)),
        ],
    )
    network.add(host, company_app(shop))
    http = network.client()
    reactor = personal_agent_reactor(
        PersonalAgentHost(atlas, clock),
        network=network,
        http_client=http,
        plugins=_host_plugins(tmp_path),
    )
    capability = PoppyPersonalAgentCapability(
        reactor=reactor, http_client=http, client_id=atlas.client_id, tenant_id="t1"
    )
    summary = await capability.discover_company("shop")
    assert summary.domain == host and summary.protocol_version == "1.0"
    await capability.ask("shop", "Do you sell jackets?", user_id="ada")
    await capability.ask(f"https://{host}", "And gloves?", user_id="ada")
    assert list(capability._links) == [("ada", host)]
    assert capability.session_of("shop", user_id="ada") == capability.session_of(
        host, user_id="ada"
    )
