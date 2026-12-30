# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Who administers an organization: its owners and its admins, as IAM says them now."""

import asyncio
from typing import Any, Dict, List

import pytest

from agent_runtimes.agents import principal

ORG = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
OTHER = "01ARZ3NDEKTSV4RRFFQ69G5FAW"


def _membership(uid: str, *roles: str, kind: str = "organization") -> Dict[str, Any]:
    return {
        "uid": uid,
        "type": kind,
        "handle": "acme",
        "name": "Acme",
        "roles_ss": list(roles),
    }


def _administers() -> bool:
    return asyncio.run(principal.administers(ORG, "a-token"))


@pytest.fixture
def held():
    """
    The memberships IAM answers for the caller's token, set by the test.

    Yields
    ------
    dict
        Where the test sets the memberships.
    """
    said: Dict[str, List[Dict[str, Any]]] = {"memberships": []}

    async def ask(bearer: str) -> List[Dict[str, Any]]:
        return said["memberships"]

    principal.use_memberships_asker(ask)
    yield said
    principal.use_memberships_asker(None)


def test_an_owner_administers_the_organization(held):
    held["memberships"] = [
        _membership(ORG, "organization_owner", "organization_member")
    ]
    assert _administers() is True


def test_an_admin_administers_the_organization(held):
    held["memberships"] = [
        _membership(ORG, "organization_admin", "organization_member")
    ]
    assert _administers() is True


@pytest.mark.parametrize(
    "roles",
    [
        ("organization_member",),
        ("organization_security_auditor", "organization_member"),
        ("organization_usage_reviewer", "organization_member"),
        ("team_owner",),
        (),
    ],
)
def test_any_other_role_does_not(held, roles):
    held["memberships"] = [_membership(ORG, *roles)]
    assert _administers() is False


def test_an_admin_of_another_organization_does_not(held):
    held["memberships"] = [
        _membership(OTHER, "organization_admin", "organization_member"),
        _membership(ORG, "organization_member"),
    ]
    assert _administers() is False


def test_the_role_removed_is_gone_on_the_next_read(held):
    held["memberships"] = [
        _membership(ORG, "organization_admin", "organization_member")
    ]
    assert _administers() is True
    held["memberships"] = [_membership(ORG, "organization_member")]
    assert _administers() is False


def test_the_administrators_are_the_owners_and_the_admins():
    assert principal.ORGANIZATION_ADMINISTRATORS == frozenset(
        {"organization_owner", "organization_admin"}
    )
