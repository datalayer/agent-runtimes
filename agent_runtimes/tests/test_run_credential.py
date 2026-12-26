# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The credential an agent's Shield acts with is the one that made its runtime managed.

A process holding only an API key and IAM's URL is managed: IAM's documents
are read with that key, so IAM signs the agent's receipts for the account it
names. Before, the agent's own credential read only a request's token or
``DATALAYER_USER_TOKEN`` and came back empty, and every call was refused
undecided (``ReceiptSigningUnavailable``): the in-browser member of a scene
rehearsed on this machine could ask nobody.
"""

from __future__ import annotations

import base64
import json
from typing import Iterator

import pytest

from agent_runtimes.agents import agent as agent_module
from agent_runtimes.guardrails import managed_policies
from agent_runtimes.guardrails.aarm import receipt_tenant


def _token(uid: str) -> str:
    def part(data: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")

    return f"{part({'alg': 'none'})}.{part({'user': {'uid': uid}})}.sig"


@pytest.fixture(autouse=True)
def _fresh(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    for name in ("DATALAYER_API_KEY", "DATALAYER_USER_TOKEN", "DATALAYER_IAM_URL"):
        monkeypatch.delenv(name, raising=False)
    managed_policies.use_source(None)
    yield
    managed_policies.use_source(None)


def test_an_api_key_that_made_the_runtime_managed_is_what_it_signs_with(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    key = _token("01OWNER")
    monkeypatch.setenv("DATALAYER_API_KEY", key)
    monkeypatch.setenv("DATALAYER_IAM_URL", "https://iam.example")
    credential = agent_module.run_credential("")
    assert credential == key
    assert receipt_tenant("", credential) == "user-01OWNER"


def test_an_unmanaged_runtime_has_no_credential_to_fall_back_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A key, but no IAM named: unmanaged, a local key signs, nothing is borrowed.
    monkeypatch.setenv("DATALAYER_API_KEY", _token("01OWNER"))
    assert agent_module.run_credential("") == ""


def test_the_user_token_still_comes_first(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATALAYER_USER_TOKEN", "the-user-token")
    monkeypatch.setenv("DATALAYER_API_KEY", _token("01OWNER"))
    monkeypatch.setenv("DATALAYER_IAM_URL", "https://iam.example")
    assert agent_module.run_credential("") == "the-user-token"


def test_a_deployment_acts_with_its_principal_s_token_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent_runtimes.agents import principal

    monkeypatch.setenv("DATALAYER_API_KEY", _token("01OWNER"))
    monkeypatch.setenv("DATALAYER_IAM_URL", "https://iam.example")
    monkeypatch.setattr(principal, "principal_token", lambda _uid: None)
    monkeypatch.setattr(
        principal, "principal_token_refusal", lambda _uid: "no principal"
    )
    # No principal's token: nothing, never the runtime's key in its place.
    assert agent_module.run_credential("dep-1") == ""
