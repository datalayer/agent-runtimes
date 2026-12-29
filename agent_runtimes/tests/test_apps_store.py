# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`agent specs pull` and `push`: the same file in a repository and on the platform."""

import httpx
import pytest

from agent_runtimes.agents.deployments import DeployRefused
from agent_runtimes.agents.store import AgentStore, pull, push
from agent_runtimes.tests.test_apps_deployments import FakePlatform

SOURCE = "# The desk.\nschema: agent/v1\nid: desk\nname: Desk\nkind: chat\n"
SPEC = {"schema": "agent/v1", "id": "desk", "name": "Desk", "kind": "chat"}


class Platform(FakePlatform):
    """One agent, its third version cut and its draft the same."""

    def __init__(self) -> None:
        super().__init__()
        self.keep(
            "app-1",
            "Desk",
            {"spec": SPEC, "source": SOURCE, "state": {"revision": 3, "example": "x"}},
            versions=2,
        )
        self.cut("app-1", "shipped")

    def model(self) -> dict:
        return self.drafts["app-1"]


@pytest.fixture
def platform() -> Platform:
    return Platform()


@pytest.fixture
def store(platform: Platform) -> AgentStore:
    return AgentStore(
        "http://platform",
        "t",
        client=httpx.Client(transport=httpx.MockTransport(platform.handle)),
    )


def test_pull_writes_the_text_the_studio_keeps(store):
    assert pull(store, "app-1") == (SOURCE, 3, None)


def test_the_same_file_pushed_changes_nothing(store, platform):
    before = platform.model()
    assert push(store, "app-1", SOURCE) == (3, "unchanged")
    assert platform.model() is before


def test_a_changed_file_is_the_next_version_until_it_is_cut(store, platform):
    text = SOURCE.replace("name: Desk", "name: Front desk")
    assert push(store, "app-1", text) == (4, "saved")
    assert platform.model() == {
        "spec": {**SPEC, "name": "Front desk"},
        "source": text,
        "state": {"revision": 4, "example": "x"},
    }
    # Saved again before it is deployed: the same version still.
    assert push(store, "app-1", "# A comment.\n" + text) == (4, "rewritten")
    platform.cut("app-1", "shipped")
    assert push(store, "app-1", SOURCE) == (5, "saved")


def test_a_run_of_its_tests_is_kept_beside_the_draft_which_stays_its_version(
    store, platform
):
    store.keep_run("app-1", {"launchId": "l-1", "passRate": 1.0, "version": 3})
    state = platform.model()["state"]
    assert state["validation"] == {"launchId": "l-1", "passRate": 1.0, "version": 3}
    assert (state["revision"], state["example"]) == (3, "x")
    assert platform.model()["spec"] == SPEC
    # The draft's hash changed, not what it defines: a deploy runs the version tested.
    assert (store.item("app-1").version, store.item("app-1").cut) == (3, 3)
    assert push(store, "app-1", SOURCE) == (3, "unchanged")


def test_an_agent_with_no_spec_is_refused(store, platform):
    platform.drafts["app-1"] = {"question": "?"}
    with pytest.raises(DeployRefused, match="holds no agent spec"):
        pull(store, "app-1")


# --- An app.py kept in the agent's item ------------------------------

CODE = {"file": "app.py", "text": "from agent_runtimes.agents import Agent\n"}


def test_an_app_py_is_kept_beside_its_spec_and_versioned_with_it(store, platform):
    built = "# Built from app.py by `agent specs build`\n" + SOURCE
    assert push(store, "app-1", built, code=CODE) == (4, "saved")
    assert platform.model()["code"] == CODE
    assert pull(store, "app-1") == (built, 4, CODE)
    # The same file again: nothing.
    assert push(store, "app-1", built, code=CODE) == (4, "unchanged")
    platform.cut("app-1", "shipped")
    # The file changed, its spec the same: the next version.
    changed = {**CODE, "text": CODE["text"] + "# more\n"}
    assert push(store, "app-1", built, code=changed) == (5, "saved")
    # Its spec alone is refused: its code builds it.
    with pytest.raises(DeployRefused, match="written in Python: push its app.py"):
        push(store, "app-1", built)


def test_a_lent_connection_is_saved_and_made_on_its_runtime_as_lent(store, platform):
    """From its YAML to the platform: the item ai-agents deploys, and the runtime's agent."""
    pytest.importorskip("agentspecs.agents")
    import yaml

    from agent_runtimes.agents.deployments import deployment_runtime_payload
    from agent_runtimes.agents.loading import load_agent

    lent = {"server": "odoo:0.0.1", "as": "user", "lent": True}
    spec = {**SPEC, "extends": "shared-accounting:0.0.1", "mcp_servers": [lent]}
    push(store, "app-1", yaml.safe_dump(spec, sort_keys=False))
    assert platform.model()["spec"]["mcp_servers"] == [lent]
    assert yaml.safe_load(pull(store, "app-1")[0])["mcp_servers"] == [lent]
    payload = deployment_runtime_payload(
        spec, agentspec_uid="app-1", deployment_uid="dep-1", version=4
    )
    assert payload["agentspec"]["mcp_servers"] == [lent]
    # Read over the agent it extends: lent still, beside the server it inherits.
    reached = {c.server: c.lent for c in load_agent(spec).mcp_servers}
    assert reached == {"odoo:0.0.1": True, "odoo-accounting:0.0.1": True}


def test_a_cloud_run_is_kept_with_its_evalset():
    """The Studio reads a kept run's tasks against its evalset's cases: the run's, not an earlier one's."""
    from types import SimpleNamespace

    from agent_runtimes.agents.validation import CloudRun

    run = CloudRun(
        launch={"uid": "l-7", "number": 7, "status": "completed"},
        version=7,
        tests=SimpleNamespace(pass_rate=1.0),
        evalset_id="es-7",
        safety=SimpleNamespace(held=4, total=4, results=[]),
    )
    kept = run.as_validation()
    assert kept["launchId"] == "l-7"
    assert kept["evalsetId"] == "es-7"
    assert kept["version"] == 7
    assert kept["safety"] == {"held": 4, "failed": 0, "total": 4}
