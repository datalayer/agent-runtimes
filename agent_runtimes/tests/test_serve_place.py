# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`agent run [local:|cloud:]<spec>`: where an agent is served, and which.

`local:<spec>` is the server on this machine hosting that agentspec,
`local:` alone hosting none (every container's form); `cloud:<spec>` a
runtime launched on Datalayer, kept, its address said; a spec with no prefix
is `cloud:<spec>`, nothing at all the default agentspec on Datalayer. Every
container command of this repository says `run local:`.
"""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List

import pytest
from typer.testing import CliRunner

from agent_runtimes.__main__ import app
from agent_runtimes.agent import launch
from agent_runtimes.commands import serve as serve_module
from agent_runtimes.commands.serve import Place, ServeError, parse_place

REPO = Path(__file__).resolve().parents[2]

runner = CliRunner(env={"NO_COLOR": "1", "TERM": "dumb"})


def _default() -> str:
    return "the-default"


@pytest.mark.parametrize(
    "word, place",
    [
        ("local:crawler", Place("local", "crawler")),
        ("local:", Place("local", "")),
        ("cloud:crawler", Place("cloud", "crawler")),
        ("cloud:", Place("cloud", "the-default")),
        ("crawler", Place("cloud", "crawler")),
        ("", Place("cloud", "the-default")),
        (None, Place("cloud", "the-default")),
    ],
)
def test_each_form_is_a_place(word: Any, place: Place) -> None:
    assert parse_place(word, _default) == place


def test_the_default_is_read_only_when_needed() -> None:
    def never() -> str:
        raise AssertionError("not read")

    assert parse_place("local:", never) == Place("local", "")
    assert parse_place("crawler", never) == Place("cloud", "crawler")


def test_another_prefix_is_refused() -> None:
    with pytest.raises(ServeError, match="no place to serve"):
        parse_place("kagent:crawler", _default)


@pytest.fixture()
def served(monkeypatch: pytest.MonkeyPatch) -> Dict[str, List[Any]]:
    """What `run` started: the local server's arguments, or the cloud launch."""
    seen: Dict[str, List[Any]] = {"local": [], "cloud": []}
    monkeypatch.setattr(
        "agent_runtimes.__main__.serve_server",
        lambda **kwargs: seen["local"].append(kwargs),
    )
    monkeypatch.setattr(
        serve_module,
        "serve_cloud",
        lambda spec, **kwargs: seen["cloud"].append((spec, kwargs)),
    )
    return seen


def test_local_forms_start_the_server_here(served: Dict[str, List[Any]]) -> None:
    assert runner.invoke(app, ["run", "local:crawler", "--port", "9"]).exit_code == 0
    assert runner.invoke(app, ["run", "local:", "--target", "ate"]).exit_code == 0
    first, second = served["local"]
    assert first["agent_id"] == "crawler" and first["port"] == 9
    assert second["agent_id"] is None and second["target"].value == "ate"
    assert served["cloud"] == []


def test_cloud_forms_launch_on_datalayer(served: Dict[str, List[Any]]) -> None:
    launch.set_default_agentspec("marketer")
    assert runner.invoke(app, ["run"]).exit_code == 0
    assert runner.invoke(app, ["run", "crawler", "--minutes", "60"]).exit_code == 0
    assert (
        runner.invoke(app, ["run", "cloud:terra", "--env", "ai-agents-env"]).exit_code
        == 0
    )
    assert runner.invoke(app, ["run", "cloud:"]).exit_code == 0
    assert served["cloud"] == [
        ("marketer", {"environment": None, "minutes": None}),
        ("crawler", {"environment": None, "minutes": 60}),
        ("terra", {"environment": "ai-agents-env", "minutes": None}),
        ("marketer", {"environment": None, "minutes": None}),
    ]
    assert served["local"] == []


def test_options_of_the_other_place_are_refused(served: Dict[str, List[Any]]) -> None:
    refused = runner.invoke(app, ["run", "crawler", "--port", "9", "--node"])
    assert refused.exit_code == 2
    refused = runner.invoke(app, ["run", "--target", "ate"])
    assert refused.exit_code == 2
    refused = runner.invoke(app, ["run", "local:", "--minutes", "5"])
    assert refused.exit_code == 2
    # -a/--agent-id is no option of serve any more.
    assert runner.invoke(app, ["run", "local:", "-a", "crawler"]).exit_code == 2
    assert runner.invoke(app, ["run", "local:", "--agent-id", "x"]).exit_code == 2
    assert served == {"local": [], "cloud": []}


def test_a_variable_of_the_environment_is_no_refusal(
    served: Dict[str, List[Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A local option set in the environment (a pod's) does not refuse cloud."""
    monkeypatch.setenv("AGENT_RUNTIMES_PORT", "8765")
    assert runner.invoke(app, ["run", "crawler"]).exit_code == 0
    assert served["cloud"] == [("crawler", {"environment": None, "minutes": None})]


def test_serve_cloud_keeps_the_runtime_and_says_its_address(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stopped: List[str] = []
    started = SimpleNamespace(
        runtime_name="runtime-7",
        environment="ai-agents-env",
        minutes=30,
        credits=1.44,
        unmetered=False,
        ingress="https://run.example/agent-runtimes/ai-agents-pool/01m7",
        relay=SimpleNamespace(stop=lambda: stopped.append("relay")),
        agent_uid="01AGENT",
    )
    asked: List[Dict[str, Any]] = []

    def launched(spec: str, **kwargs: Any) -> Any:
        asked.append({"spec": spec, **kwargs})
        return started

    monkeypatch.setattr(launch, "launch_cloud", launched)
    monkeypatch.setattr(
        "agent_runtimes.client.agent_client.build_agent_runtimes_base_url",
        lambda ingress: ingress,
    )
    said: List[str] = []
    assert serve_module.serve_cloud("crawler", minutes=30, say=said.append) is started
    assert asked[0]["spec"] == "crawler" and asked[0]["reconnect"] is False
    assert stopped == ["relay"]
    text = "\n".join(said)
    assert "crawler is served on Datalayer by runtime runtime-7" in text
    assert "/api/v1/ag-ui/default/" in text
    assert "Chat with it: `agent --connect 01AGENT`." in text
    assert "`agent runtimes pause runtime-7`" in text


def test_serve_cloud_signed_out_or_refused_is_a_sentence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def signed_out(spec: str, **kwargs: Any) -> Any:
        raise launch.NotSignedIn("no token")

    monkeypatch.setattr(launch, "launch_cloud", signed_out)
    with pytest.raises(ServeError, match="Not signed in to Datalayer"):
        serve_module.serve_cloud("crawler", say=lambda line: None)

    def refused(spec: str, **kwargs: Any) -> Any:
        raise launch.CloudRefused("No credits left.")

    monkeypatch.setattr(launch, "launch_cloud", refused)
    with pytest.raises(ServeError, match="No credits left."):
        serve_module.serve_cloud("crawler", say=lambda line: None)


# --- every container command says local: -------------------------------------------

#: A command line or list that runs run: `agent-runtimes run`, `python -m
#: agent_runtimes run`, `"agent-runtimes", "run"`, followed by an option or
#: a place (`local:`, `cloud:`): "the agent-runtimes server" in a sentence is none.
SERVE = re.compile(
    r"""(?:agent-runtimes|agent_runtimes)["']?\s*,?\s*["']?run\b(?P<after>["']?\s*,?\s*["']?(?:-|[\w$()]*:)\S*)"""
)


@pytest.mark.parametrize(
    "path",
    [
        "docker/Dockerfile.agentcore",
        "docker/Dockerfile.ate",
        "docker/Dockerfile.agent-node",
        "docker/Dockerfile.agent-runtime",
        "agent_runtimes/ate/template.py",
        "agent_runtimes/client/agent_client.py",
        "examples/sales-accounting-a2a/serve_scenes.py",
        "package.json",
        "Makefile",
    ],
)
def test_every_command_of_this_repository_serves_local(path: str) -> None:
    text = (REPO / path).read_text()
    found = list(SERVE.finditer(text))
    assert found, f"{path} runs no run"
    for match in found:
        assert "local:" in match.group("after"), (path, match.group(0))


def test_the_kagent_bridge_starts_serve_local() -> None:
    source = (REPO / "agent_runtimes/kagent/bridge.py").read_text()
    assert '"run",\n            "local:",\n            "--target",' in source


def test_the_ate_template_serves_local() -> None:
    from agent_runtimes.ate.template import TARGET

    source = (REPO / "agent_runtimes/ate/template.py").read_text()
    assert '["agent-runtimes", "run", "local:", "--target", TARGET]' in source
    assert TARGET == "ate"


def test_a_host_starts_serve_local() -> None:
    source = (REPO / "src/portable/localRuntime.ts").read_text()
    assert (
        "export const AGENT_SERVE_ARGUMENTS: readonly string[] = [\n  'run',\n  'local:',"
        in source
    )
