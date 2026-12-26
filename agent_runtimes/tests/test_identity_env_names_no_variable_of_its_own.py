# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A request's identities reach the code a turn runs under listed names only.

The identities come from the request's body: whoever calls names the
provider. Before, a provider not listed became ``<PROVIDER>_TOKEN`` in the
sandbox's environment, so a caller picked the variable it wrote
(``DATALAYER_USER_TOKEN``, ``JUPYTER_TOKEN``, ...).
"""

from __future__ import annotations

from typing import Any

from agent_runtimes.context.identities import (
    IDENTITY_ENV,
    IdentityContextManager,
    get_identity_env,
)


def test_a_listed_provider_is_put_in_its_one_variable() -> None:
    with IdentityContextManager([{"provider": "GitHub", "accessToken": "gh-token"}]):
        assert get_identity_env() == {"GITHUB_TOKEN": "gh-token"}


def test_a_provider_not_listed_names_no_variable_of_its_own() -> None:
    said = [
        {"provider": "datalayer_user", "accessToken": "a-callers-token"},
        {"provider": "jupyter", "accessToken": "a-callers-token"},
        {"provider": "agent_runtimes", "accessToken": "a-callers-token"},
    ]
    with IdentityContextManager(said):
        assert get_identity_env() == {}


def test_an_identity_that_is_not_one_is_left_out() -> None:
    said: list[dict[str, Any]] = [
        {"provider": "github", "accessToken": {"not": "a string"}},
        {"provider": "gitlab"},
        {"accessToken": "nobody's"},
    ]
    with IdentityContextManager(said):
        assert get_identity_env() == {}


def test_every_listed_variable_is_a_token_of_its_provider() -> None:
    assert all(name.endswith("_TOKEN") for name in IDENTITY_ENV.values())
    assert "DATALAYER_USER_TOKEN" not in IDENTITY_ENV.values()
