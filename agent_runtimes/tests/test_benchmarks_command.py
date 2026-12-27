# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`agent benchmarks`: the suites, their tasks, versions, comparisons,
publications and leaderboard, the eval catalogue, live events, and the one
line an HTTP failure becomes.
"""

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
from agent_runtimes.commands.benchmarks import group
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
                "uid": "i1",
                "status": self.status,
                "digest": "a" * 64,
                "error": "no task",
            }
        }

    def evals_import_external(self, **kwargs):
        self.calls.append(("import", kwargs))
        return {"evalset": {"uid": "e1", "name": "Drill", "cases": [{}, {}]}}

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
        return {"evalset": {"uid": "e2", "name": kwargs["name"], "cases": []}}

    def evals_import_eval(self, **kwargs):
        self.calls.append(("import-spec", kwargs))
        return {
            "evalset": {"uid": "e3", "name": kwargs["spec"]["name"], "cases": [{}]},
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
    "uid": "e1",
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
    monkeypatch.setattr(group, "make_client", lambda **_: fake)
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
    published = runner.invoke(app, ["benchmarks", "publish", "e1"])
    assert published.exit_code == 0, published.output
    assert "agent benchmarks publications create e1" in published.output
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
    assert "Evals: Contains" in answered.output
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


def test_create_from_a_spec_imports_it(client, tmp_path):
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
    ((name, sent),) = client.calls
    assert name == "import-spec"
    assert sent["spec"]["name"] == "Renamed"
    assert sent["run_environment"] == "sdk"


@pytest.mark.parametrize(
    ("case", "named"),
    [
        (
            {"name": "one", "inputs": {}, "evaluators": [{"name": "is-instance"}]},
            "is-instance",
        ),
        (
            {
                "name": "refusal",
                "inputs": {},
                "evaluators": [{"name": "equals_expected"}],
            },
            "refusal",
        ),
        (
            {"name": "anything", "inputs": {}, "evaluators": [{"name": "contains"}]},
            "anything",
        ),
    ],
)
def test_create_refuses_a_spec_it_cannot_grade_before_asking(
    client, tmp_path, case, named
):
    spec = tmp_path / "drill.evalset.json"
    spec.write_text(json.dumps({"name": "From spec", "cases": [case]}))
    answered = runner.invoke(app, ["benchmarks", "create", str(spec)])
    assert answered.exit_code == 1
    assert named in answered.output
    assert client.calls == [], "nothing is imported from a refused spec"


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


class Recording:
    """Any `evals_*` call recorded, answered from `answers` by its name."""

    def __init__(self, answers: dict[str, Any]) -> None:
        self.answers = answers
        self.calls: list[tuple[str, tuple, dict]] = []

    def __getattr__(self, name: str):
        if not name.startswith("evals_"):
            raise AttributeError(name)

        def call(*args, **kwargs):
            self.calls.append((name, args, kwargs))
            answer = self.answers.get(name, {})
            if isinstance(answer, Exception):
                raise answer
            return answer

        return call


@pytest.fixture
def recording(monkeypatch):
    fake = Recording({})
    monkeypatch.setattr(group, "make_client", lambda **_: fake)
    return fake


def test_help_groups_the_commands_by_job():
    answered = runner.invoke(app, ["benchmarks", "--help"])
    assert answered.exit_code == 0, answered.output
    headings = [
        line.split("─ ")[1].split(" ")[0]
        for line in answered.output.splitlines()
        if line.startswith("╭─ ")
    ]
    assert headings == [
        "Options",
        "Suites",
        "Run",
        "Compare",
        "Publish",
        "Evals",
        "Live",
    ]


def test_evals_is_no_command_of_its_own():
    answered = runner.invoke(app, ["evals", "ls"])
    assert answered.exit_code != 0
    assert "No such command" in answered.output


def test_no_command_takes_raw():
    from typer.main import get_command

    def options(command, path):
        for name, child in (getattr(command, "commands", None) or {}).items():
            yield from options(child, f"{path} {name}")
        for param in getattr(command, "params", []):
            yield path, param.opts

    for path, opts in options(get_command(group.app), "benchmarks"):
        assert "--raw" not in opts, path


def test_an_http_failure_is_one_line(recording):
    recording.answers["evals_get_eval"] = RuntimeError(
        "Failed to request the URL https://x/evalsets/e1 "
        '(status=403, body={"detail": "Not yours."})'
    )
    answered = runner.invoke(app, ["benchmarks", "show", "e1"])
    assert answered.exit_code == 1
    assert answered.output.strip() == "403: Not yours."
    assert answered.exception is None or isinstance(answered.exception, SystemExit)


def test_a_refused_package_says_each_reason(recording):
    body = {
        "detail": {
            "message": "This package cannot be published.",
            "problems": [{"code": "secret", "detail": "names OPENAI_KEY", "uid": "x"}],
        }
    }
    recording.answers["evals_publish_package"] = RuntimeError(
        f"Failed to request the URL u (status=422, body={json.dumps(body)})"
    )
    answered = runner.invoke(app, ["benchmarks", "publications", "create", "e1"])
    assert answered.exit_code == 1
    assert (
        answered.output.strip()
        == "422: This package cannot be published. secret: names OPENAI_KEY"
    )


def test_another_failure_is_not_hidden(recording):
    recording.answers["evals_get_eval"] = RuntimeError("boom")
    answered = runner.invoke(app, ["benchmarks", "show", "e1"])
    assert isinstance(answered.exception, RuntimeError)


def test_clone_compare_leaderboard_and_versions(recording):
    recording.answers.update(
        evals_clone_eval={"evalset": {"uid": "e9", "name": "Copy", "cases": [{}]}},
        evals_compare_launches={
            "comparison": {
                "launches": [
                    {"launch_id": "l1", "number": 1, "pass_rate": 0.5},
                    {"launch_id": "l2", "number": 2, "pass_rate": 0.75},
                ],
                "subjects": [
                    {"label": "a", "pass_rates": {"l1": 0.5, "l2": 0.75}, "delta": 0.25}
                ],
                "tasks": [{"name": "t1", "regressed": True}],
                "regressions": 1,
                "fixes": 0,
            }
        },
        evals_get_public_leaderboard={
            "leaderboard": {
                "rows": [{"place": 1, "label": "a", "best_pass_rate": 0.9, "runs": 2}],
                "counted_runs": 2,
                "published_runs": 2,
            }
        },
        evals_list_versions={"total": 1, "versions": [{"version": 3, "cases": [{}]}]},
    )
    cloned = runner.invoke(app, ["benchmarks", "clone", "e1", "--compare"])
    assert cloned.exit_code == 0, cloned.output
    assert "Benchmark e9 Copy taken from e1" in cloned.output
    compared = runner.invoke(app, ["benchmarks", "compare", "e1", "l1", "l2"])
    assert compared.exit_code == 0, compared.output
    assert "+25.0" in compared.output and "regressed" in compared.output
    board = runner.invoke(app, ["benchmarks", "leaderboard", "e1"])
    assert board.exit_code == 0, board.output and "90.0%" in board.output
    versions = runner.invoke(app, ["benchmarks", "versions", "ls", "e1", "--json"])
    assert json.loads(versions.output) == [{"version": 3, "cases": [{}]}]
    assert [(name, args) for name, args, _ in recording.calls] == [
        ("evals_clone_eval", ("e1",)),
        ("evals_compare_launches", ("e1",)),
        ("evals_get_public_leaderboard", ("e1",)),
        ("evals_list_versions", ("e1",)),
    ]
    assert recording.calls[0][2]["derivation"] == "compare"
    assert recording.calls[1][2]["launch_ids"] == ["l1", "l2"]


def test_cases_are_added_changed_and_removed(recording):
    recording.answers["evals_create_case"] = {"case": {"id": "c9", "name": "dup"}}
    added = runner.invoke(
        app,
        [
            "benchmarks",
            "cases",
            "add",
            "e1",
            "dup",
            "--inputs",
            '{"prompt": "Find them."}',
            "--expected",
            "314",
            "--eval",
            '{"name": "contains"}',
        ],
    )
    assert added.exit_code == 0, added.output
    assert recording.calls[-1][2] == {
        "name": "dup",
        "inputs": {"prompt": "Find them."},
        "expected_output": "314",
        "evaluators": [{"name": "contains"}],
        "metadata": None,
        "account_uid": None,
    }
    changed = runner.invoke(
        app, ["benchmarks", "cases", "update", "e1", "c9", "--expected-json", "[1]"]
    )
    assert changed.exit_code == 0, changed.output
    assert recording.calls[-1][2]["changes"] == {"expected_output": [1]}
    assert (
        runner.invoke(
            app, ["benchmarks", "cases", "rm", "e1", "c9"], input="n\n"
        ).exit_code
        == 1
    )
    assert (
        runner.invoke(app, ["benchmarks", "cases", "rm", "e1", "c9", "--yes"]).exit_code
        == 0
    )
    assert recording.calls[-1][:2] == ("evals_delete_case", ("e1", "c9"))


def test_a_package_is_published_and_withdrawn(recording):
    recording.answers["evals_publish_package"] = {
        "publication": {"uid": "p1", "evalset_version": 2, "launch_ids": ["l1"]}
    }
    published = runner.invoke(
        app,
        [
            "benchmarks",
            "publications",
            "create",
            "e1",
            "--launch",
            "l1",
            "--note",
            "Q4",
        ],
    )
    assert published.exit_code == 0, published.output
    assert "Package p1 of e1 published" in published.output
    assert recording.calls[-1][2]["launch_ids"] == ["l1"]
    assert recording.calls[-1][2]["note"] == "Q4"
    withdrawn = runner.invoke(
        app, ["benchmarks", "publications", "rm", "e1", "p1", "-y"]
    )
    assert withdrawn.exit_code == 0, withdrawn.output
    assert recording.calls[-1][:2] == ("evals_withdraw_publication", ("e1", "p1"))


def test_experiments_and_runs_are_removed_and_cancelled(recording):
    recording.answers["evals_cancel_run"] = {
        "run": {"uid": "r1"},
        "execution_stopped": True,
    }
    assert (
        runner.invoke(app, ["benchmarks", "experiments", "rm", "x1", "--yes"]).exit_code
        == 0
    )
    assert (
        runner.invoke(app, ["benchmarks", "runs", "rm", "r1", "--yes"]).exit_code == 0
    )
    cancelled = runner.invoke(app, ["benchmarks", "runs", "cancel", "r1"])
    assert "its execution stopped" in cancelled.output
    assert [name for name, _, _ in recording.calls] == [
        "evals_delete_experiment",
        "evals_delete_run",
        "evals_cancel_run",
    ]


def test_a_live_event_is_emitted_and_read(recording):
    recording.answers["evals_create_live_event"] = {
        "event": {"uid": "v1", "passed": False},
        "alerts": [{"kind": "failure_spike", "message": "3 of the last 5 failed"}],
    }
    emitted = runner.invoke(
        app,
        [
            "benchmarks",
            "live",
            "emit",
            "agent-1",
            "--eval",
            "contains",
            "--failed",
            "--attribute",
            'output="nope"',
            "--experiment-id",
            "x1",
        ],
    )
    assert emitted.exit_code == 0, emitted.output
    assert "Event v1 of agent-1 recorded: failed." in emitted.output
    assert "failure_spike" in emitted.output
    sent = recording.calls[-1][2]
    assert sent["passed"] is False and sent["attributes"] == {"output": "nope"}
    assert sent["experiment_id"] == "x1" and sent["evaluator_name"] == "contains"
    recording.answers["evals_list_live_alerts"] = {"alerts": []}
    assert "No alert" in runner.invoke(app, ["benchmarks", "live", "alerts"]).output
    recording.answers["evals_list_live_events"] = {"events": [{"uid": "v1"}]}
    events = runner.invoke(app, ["benchmarks", "live", "events", "agent-1", "--json"])
    assert json.loads(events.output) == [{"uid": "v1"}]


def test_the_eval_catalogue_is_listed_and_shown():
    listed = runner.invoke(app, ["benchmarks", "evals", "ls", "--json"])
    assert listed.exit_code == 0, listed.output
    ids = [item["id"] for item in json.loads(listed.output)]
    assert "contains" in ids and "llm-judge" in ids
    shown = runner.invoke(app, ["benchmarks", "evals", "show", "llm-judge"])
    assert shown.exit_code == 0, shown.output
    assert "Requires:" in shown.output and "Default config:" in shown.output
    assert runner.invoke(app, ["benchmarks", "evals", "show", "nope"]).exit_code == 1
