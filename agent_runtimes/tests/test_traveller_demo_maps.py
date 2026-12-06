# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The Traveller's demo reaches Google Maps read only, in its owner's account.

``traveller-demo`` connects to ``google-maps`` read only, in its owner's account, and
optional. It is an always-on agent like any other: on the runtime of its own that the
demo account keeps running, the server is started with the secret its owner declares
(``GOOGLE_MAPS_API_KEY``, from the demo account's Vault, as for every always-on agent),
and left out, with nothing said about Maps beyond what every optional connection says,
when the account holds none. Its visitors only read.

The agent is read from the agentspecs checkout beside this package, so the test
follows the spec the next release ships.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

DEMO_TRAVELLER = (
    Path(__file__).resolve().parents[2]
    / "agentspecs"
    / "agentspecs"
    / "apps"
    / "traveller-demo.yaml"
)


def _demo_traveller() -> dict:
    if not DEMO_TRAVELLER.exists():
        pytest.skip("the agentspecs checkout is not beside agent-runtimes")
    return yaml.safe_load(DEMO_TRAVELLER.read_text())


def test_the_demo_names_google_maps_optional_and_read_only_in_its_owners_account() -> (
    None
):
    connections = {c["server"]: c for c in _demo_traveller()["connections"]}
    maps = connections["google-maps:0.0.1"]
    assert maps.get("optional") is True
    assert maps.get("access") == "read" and maps.get("as") == "owner"
