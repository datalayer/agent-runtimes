# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`agent-runtimes benchmarks`: ls, show, create, update, rm, import, publish, download."""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import requests
from typer.testing import CliRunner

from agent_runtimes.__main__ import app
from agent_runtimes.commands import evals as evals_commands
from agent_runtimes.mixins.evals import EvalsMixin

runner = CliRunner(env={"NO_COLOR": "1", "TERM": "dumb"})
ARCHIVE = b"the source"
DIGEST = hashlib.sha256(ARCHIVE).hexdigest()
HEADERS = {
    "x-content-sha256": DIGEST,
    "content-disposition": 'attachment; filename="../fixture.tar.gz"',
}


class Client:
    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []
        self.status = "ready"

    def evals_inspect_source(self, **kwargs):
        self.calls.append(("inspect", kwargs))
        return {
            "inspection": {
                "id": "i1",
                "status": self.status,
                "digest": "a" * 64,
                "error": "no task",
            }
        }

    def evals_import_external(self, **kwargs):
        self.calls.append(("import", kwargs))
        return {"evalset": {"id": "e1", "name": "Drill", "cases": [{}, {}]}}

    def evals_set_public(self, evalset_id, *, public):
        self.calls.append(("public", (evalset_id, public)))
        return {}

    def evals_download_source(self, evalset_id, *, version=None, public=False):
        self.calls.append(("download", (evalset_id, version, public)))
        return ARCHIVE, "../fixture.tar.gz", DIGEST

    def evals_list_evals(self, **kwargs):
        self.calls.append(("list", kwargs))
        return {"total": 1, "evalsets": [BENCHMARK]}

    def evals_get_eval(self, evalset_id, **kwargs):
        self.calls.append(("get", (evalset_id, kwargs)))
        return {"evalset": BENCHMARK}

    def evals_create_eval(self, **kwargs):
        self.calls.append(("create", kwargs))
        return {"evalset": {"id": "e2", "name": kwargs["name"], "cases": []}}

    def evals_import_eval(self, **kwargs):
        self.calls.append(("import-spec", kwargs))
        return {
            "evalset": {"id": "e3", "name": kwargs["spec"]["name"], "cases": [{}]},
            "unsupported_evaluators": ["Judge"],
        }

    def evals_update_eval(self, evalset_id, **kwargs):
        self.calls.append(("update", (evalset_id, kwargs)))
        return {"evalset": dict(BENCHMARK, **kwargs["changes"])}

    def evals_delete_eval(self, evalset_id, **kwargs):
        self.calls.append(("delete", (evalset_id, kwargs)))
        return {
            "cascade": {"experiments_deleted": 2, "runs_deleted": 3, "cases_deleted": 4}
        }


BENCHMARK = {
    "id": "e1",
    "name": "Drill",
    "description": "Reads a table.",
    "kind": "batch",
    "run_environment": "sdk",
    "version": 2,
    "is_public": True,
    "tags": ["data"],
    "evalset_evaluators": [{"name": "Contains"}],
    "cases": [{"id": "c1", "name": "first"}, {"id": "c2", "name": "second"}],
    "updated_at": "2026-12-23T10:00:00Z",
}


@pytest.fixture
def client(monkeypatch):
    fake = Client()
    monkeypatch.setattr(evals_commands, "_make_client", lambda **_: fake)
    return fake


def test_a_source_is_inspected_and_imported_in_one_command(client, tmp_path):
    source = tmp_path / "fixture.tar.gz"
    source.write_bytes(ARCHIVE)
    answered = runner.invoke(
        app,
        [
            "benchmarks",
            "import",
            "inspect-ai",
            str(source),
            "--model",
            "alibaba:qwen-max",
            "--scorer",
            "includes",
            "--limit",
            "1",
        ],
    )
    assert answered.exit_code == 0, answered.output
    assert "Benchmark e1 Drill: 2 tasks" in answered.output
    (_, inspected), (_, imported) = client.calls
    assert base64.b64decode(inspected["content_base64"])
    assert imported == {
        "inspection_id": "i1",
        "selection": {
            "models": ["alibaba:qwen-max"],
            "aggregation": {"scorer": "includes"},
            "limit": 1,
        },
    }


def test_a_source_that_cannot_be_read_imports_nothing(client, tmp_path):
    client.status = "failed"
    source = tmp_path / "fixture.tar.gz"
    source.write_bytes(ARCHIVE)
    answered = runner.invoke(app, ["benchmarks", "import", "inspect-ai", str(source)])
    assert answered.exit_code == 1
    assert "no task" in answered.output
    assert [name for name, _ in client.calls] == ["inspect"]


def test_publishing_and_taking_back(client):
    assert runner.invoke(app, ["benchmarks", "publish", "e1"]).exit_code == 0
    assert runner.invoke(app, ["benchmarks", "unpublish", "e1"]).exit_code == 0
    assert client.calls == [("public", ("e1", True)), ("public", ("e1", False))]


def test_a_download_stays_in_the_folder_it_is_asked_in(client, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    answered = runner.invoke(app, ["benchmarks", "download", "e1", "--public"])
    assert answered.exit_code == 0, answered.output
    assert (tmp_path / "fixture.tar.gz").read_bytes() == ARCHIVE
    assert client.calls == [("download", ("e1", None, True))]


class Mixin(EvalsMixin):
    urls = SimpleNamespace(ai_agents_url="https://service")

    def __init__(self, answer):
        self.answer = answer
        self.fetched: list[str] = []

    def _fetch(self, url, **kwargs):
        self.fetched.append(url)
        return self.answer


def test_public_asks_with_no_credential_at_all(monkeypatch):
    asked: list[tuple[str, dict]] = []

    def get(url, **kwargs):
        asked.append((url, kwargs))
        return SimpleNamespace(
            content=ARCHIVE, headers=HEADERS, raise_for_status=lambda: None
        )

    monkeypatch.setattr(requests, "get", get)
    mixin = Mixin(None)
    assert mixin.evals_download_source("e1", public=True) == (
        ARCHIVE,
        "../fixture.tar.gz",
        DIGEST,
    )
    assert asked == [
        (
            "https://service/api/ai-agents/v1/evals/public/evalsets/e1/external-source",
            {"timeout": 120},
        )
    ]
    assert mixin.fetched == []


def test_bytes_that_are_not_the_digest_are_refused():
    answer = SimpleNamespace(content=b"something else", headers=HEADERS)
    with pytest.raises(ValueError, match="does not match"):
        Mixin(answer).evals_download_source("e1")


def test_a_path_is_never_taken_from_the_service(client, tmp_path, monkeypatch):
    nested = tmp_path / "here"
    nested.mkdir()
    monkeypatch.chdir(nested)
    assert runner.invoke(app, ["benchmarks", "download", "e1"]).exit_code == 0
    assert not (tmp_path / "fixture.tar.gz").exists()
    assert Path("fixture.tar.gz").exists()


def test_ls_lists_the_benchmarks(client):
    answered = runner.invoke(app, ["benchmarks", "ls", "--q", "dri", "--limit", "5"])
    assert answered.exit_code == 0, answered.output
    assert "e1" in answered.output and "Drill" in answered.output
    assert client.calls == [
        (
            "list",
            {
                "q": "dri",
                "kind": None,
                "run_environment": None,
                "limit": 5,
                "offset": 0,
                "account_uid": None,
            },
        )
    ]


def test_ls_json_is_the_list(client):
    answered = runner.invoke(app, ["benchmarks", "ls", "--json"])
    assert answered.exit_code == 0, answered.output
    assert json.loads(answered.output) == [BENCHMARK]


def test_show_reads_one(client):
    answered = runner.invoke(app, ["benchmarks", "show", "e1"])
    assert answered.exit_code == 0, answered.output
    assert "Drill" in answered.output
    assert "2 tasks." in answered.output
    assert "Evaluators: Contains" in answered.output
    assert client.calls == [("get", ("e1", {"account_uid": None}))]
    answered = runner.invoke(app, ["benchmarks", "show", "e1", "--json"])
    assert json.loads(answered.output) == BENCHMARK


def test_create_with_a_name_makes_an_empty_benchmark(client):
    answered = runner.invoke(
        app, ["benchmarks", "create", "--name", "Fresh", "--tag", "data"]
    )
    assert answered.exit_code == 0, answered.output
    assert "Benchmark e2 Fresh created: 0 tasks." in answered.output
    assert client.calls == [
        (
            "create",
            {
                "name": "Fresh",
                "description": "",
                "run_environment": "sdk",
                "kind": "batch",
                "tags": ["data"],
                "account_uid": None,
            },
        )
    ]


def test_create_without_a_name_or_a_spec_is_refused(client):
    answered = runner.invoke(app, ["benchmarks", "create"])
    assert answered.exit_code == 1
    assert "--name" in answered.output
    assert client.calls == []


def test_create_from_a_spec_imports_it_and_names_what_was_dropped(client, tmp_path):
    spec = tmp_path / "drill.evalset.json"
    spec.write_text(
        json.dumps(
            {
                "name": "From spec",
                "cases": [{"name": "one", "inputs": {"prompt": "hi"}}],
            }
        )
    )
    answered = runner.invoke(
        app, ["benchmarks", "create", str(spec), "--name", "Renamed"]
    )
    assert answered.exit_code == 0, answered.output
    assert "Benchmark e3 Renamed created: 1 tasks." in answered.output
    assert "Judge" in answered.output
    ((name, sent),) = client.calls
    assert name == "import-spec"
    assert sent["spec"]["name"] == "Renamed"
    assert sent["run_environment"] == "sdk"


def test_create_from_a_spec_that_is_not_one_is_refused(client, tmp_path):
    spec = tmp_path / "bad.evalset.json"
    spec.write_text("[]")
    answered = runner.invoke(app, ["benchmarks", "create", str(spec)])
    assert answered.exit_code == 1
    assert "The spec cannot be read" in answered.output
    assert client.calls == []


def test_update_sends_only_what_is_given(client):
    answered = runner.invoke(
        app,
        ["benchmarks", "update", "e1", "--name", "Renamed", "--tag", "a", "--tag", "b"],
    )
    assert answered.exit_code == 0, answered.output
    assert "Benchmark e1 updated: name, tags." in answered.output
    assert client.calls == [
        (
            "update",
            (
                "e1",
                {
                    "changes": {"name": "Renamed", "tags": ["a", "b"]},
                    "account_uid": None,
                },
            ),
        )
    ]


def test_update_with_nothing_to_change_is_refused(client):
    answered = runner.invoke(app, ["benchmarks", "update", "e1"])
    assert answered.exit_code == 1
    assert client.calls == []


def test_rm_asks_first(client):
    answered = runner.invoke(app, ["benchmarks", "rm", "e1"], input="n\n")
    assert answered.exit_code == 1
    assert client.calls == []
    answered = runner.invoke(app, ["benchmarks", "rm", "e1", "--yes"])
    assert answered.exit_code == 0, answered.output
    assert "2 experiments, 3 runs and 4 tasks" in answered.output
    assert client.calls == [("delete", ("e1", {"account_uid": None}))]


def test_there_is_no_delete_command(client):
    assert runner.invoke(app, ["benchmarks", "delete", "e1"]).exit_code != 0


def test_the_update_is_a_patch_of_the_evalset():
    sent: list[tuple[str, dict]] = []

    class Patching(EvalsMixin):
        urls = SimpleNamespace(ai_agents_url="https://service")

        def _fetch(self, url, **kwargs):
            sent.append((url, kwargs))
            return SimpleNamespace(json=lambda: {"evalset": {}})

    Patching().evals_update_eval("e1", changes={"name": "N"})
    ((url, kwargs),) = sent
    assert url == "https://service/api/ai-agents/v1/evals/evalsets/e1"
    assert kwargs["method"] == "PATCH"
    assert kwargs["json"] == {"name": "N"}
