# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Pytest configuration for agent_runtimes unit tests."""

import os

# Ensure AWS_DEFAULT_REGION is set so that agent specs referencing Bedrock
# models can be imported without raising pydantic_ai.exceptions.UserError
# during test collection.  The region is never used for actual API calls
# in unit tests.
os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")

# Same reason for OpenAI: building an agent from an `openai:` model string
# constructs the provider, which refuses to exist without a key. No unit test
# reaches the API, so a placeholder is all this needs.
os.environ.setdefault("OPENAI_API_KEY", "test-openai-key-not-used")

# The protocol state store (A2A tasks, ACP sessions) is a SQLite file in the
# person's home by default, the one their running servers write: tests sharing
# it met "database is locked" and read each other's tasks. Each test process
# keeps its own, whatever the shell says.
import tempfile  # noqa: E402

os.environ["AGENT_RUNTIMES_PROTOCOL_STATE_PATH"] = os.path.join(
    tempfile.mkdtemp(prefix="agent-runtimes-tests-"), "protocol-state.sqlite"
)
# Sessions are kept in a file store of the test process's own: no
# test reads or writes the platform's record, whatever the shell's
# DATALAYER_* say; a test of the record store installs its fake.
os.environ["AGENT_RUNTIMES_SESSION_STORE"] = "file"
os.environ["AGENT_RUNTIMES_SESSIONS_PATH"] = os.path.join(
    tempfile.mkdtemp(prefix="agent-runtimes-tests-"), "sessions"
)

# A runtime's lock refuses whoever proves nothing unless it is told `log`
# (`agents.own_routes.access_mode`). The tests of other routes call them
# without proving the runtime theirs, as a log-mode runtime serves them; the
# tests of the lock set its mode themselves, and the default's own test
# unsets it.
os.environ["AGENT_RUNTIMES_ACCESS_MODE"] = "log"

# A machine with the platform's magic key launches unmetered: no credits asked,
# a reservation that never ends. The tests of launching expect a metered one;
# the test of the key sets it itself.
os.environ.pop("DATALAYER_MAGIC_API_KEY", None)

from collections.abc import Iterator, Mapping  # noqa: E402
from typing import Any, Dict, List, Optional, Tuple  # noqa: E402

import pytest  # noqa: E402


def _rehearsal_records() -> Dict[str, int]:
    """The installed agentspecs' kept rehearsals, by path: their modification times."""
    try:
        import agentspecs
    except ImportError:  # pragma: no cover - agentspecs is a dependency
        return {}
    from pathlib import Path

    scenes = Path(agentspecs.__file__).parent / "scenes"
    return {
        str(path): path.stat().st_mtime_ns for path in scenes.glob("*/rehearsal.json")
    }


def _records_changed(before: Dict[str, int], after: Dict[str, int]) -> List[str]:
    """The records written, removed or changed between two readings: every path of either."""
    return sorted(
        path for path in set(before) | set(after) if before.get(path) != after.get(path)
    )


@pytest.fixture(autouse=True)
def _no_test_leaves_the_runtime_assigned() -> Iterator[None]:
    """No test leaves this runtime assigned to an account for the next one.

    A runtime is told whose it is once (`routes.agents._take_owner` writes
    ``DATALAYER_USER_UID`` into the process environment): a test that made
    one assigned left every later test on a runtime of that account, whose
    sessions another person is refused (found in a full run).

    Yields
    ------
    None
        While the test runs.
    """
    held = os.environ.get("DATALAYER_USER_UID")
    yield
    if held is None:
        os.environ.pop("DATALAYER_USER_UID", None)
    else:
        os.environ["DATALAYER_USER_UID"] = held


@pytest.fixture(autouse=True)
def _no_test_leaves_the_worker_transports_patched() -> Iterator[None]:
    """No test leaves httpx instrumented for the next one.

    `monitoring.otel.instrument_worker_transports` patches httpx globally the
    first time an orchestration attempt's span records, and remembers it in a
    module flag. A test that made one record and did not put both back left
    every later test in the session with a client that carries a
    ``traceparent`` (found in CI: the ACP adapter's no-trace test and the
    tracing module's not-patched test failed after the full suite before them).

    Yields
    ------
    None
        The test runs; httpx is put back after it.
    """
    yield
    from agent_runtimes.monitoring import otel

    if otel._worker_transports_instrumented:
        try:
            from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor

            HTTPXClientInstrumentor().uninstrument()
        except Exception:  # noqa: BLE001 - nothing installed is nothing patched
            pass
        otel._worker_transports_instrumented = False


@pytest.fixture(autouse=True)
def _environment_prices_of_the_test_s_own(tmp_path: Any, monkeypatch: Any) -> None:
    """Each test keeps the environment prices it lists in a file of its own.

    `AgentClient.create_runtime` prices a launch from a listing of the last
    hour, kept under the user's cache directory: a test must neither read the
    person's prices nor be priced by another test's listing.
    """
    from agent_runtimes.client import environment_prices

    monkeypatch.setattr(
        environment_prices,
        "prices_path",
        lambda: tmp_path / "environment-prices.json",
    )


@pytest.fixture(autouse=True)
def _shield_home_of_the_test_s_own(tmp_path: Any, monkeypatch: Any) -> Iterator[None]:
    """Each test keeps the agent's key, its receipts and its deferrals in a
    directory of its own: never the person's ``~/.agent-shield``, read or written.

    Yields
    ------
    None
        While the test runs.
    """
    from agent_runtimes.guardrails import aarm

    monkeypatch.setenv("AGENT_SHIELD_HOME", str(tmp_path / "agent-shield"))
    monkeypatch.delenv(aarm.SIGNING_URL_VARIABLE, raising=False)
    aarm.forget_processes_keys()
    yield
    aarm.forget_processes_keys()


@pytest.fixture(autouse=True)
def _harness_home_of_the_test_s_own(tmp_path: Any, monkeypatch: Any) -> None:
    """Each test's harness reads its own skills from a home of its own: the
    person's ``~/.claude/skills`` is never searched, nor set aside.
    """
    from agent_shield.guardrails import harness as harness_permissions

    # Beside the test's directory, not in it: a test may check that stays empty.
    home = tmp_path.parent / f"{tmp_path.name}-harness-home"
    monkeypatch.setattr(harness_permissions, "harness_home", lambda: home)


@pytest.fixture(autouse=True)
def _agent_preferences_of_the_test_s_own(tmp_path: Any, monkeypatch: Any) -> None:
    """Each test keeps `agent`'s preferences (the default agentspec) in a file
    of its own: never the person's ``~/.datalayer/agent.json``, read or written.
    """
    from agent_runtimes.agent import launch

    monkeypatch.setattr(launch, "PREFERENCES", tmp_path / "agent-preferences.json")


@pytest.fixture(autouse=True)
def _terminal_settings_of_the_test_s_own(tmp_path: Any, monkeypatch: Any) -> None:
    """Each test keeps the terminal's settings (the spinner) in a file of its
    own: never the person's ``~/.datalayer/settings.json``, read or written.
    """
    from agent_runtimes.chat import spinners

    monkeypatch.setattr(spinners, "SETTINGS", tmp_path / "settings.json")
    monkeypatch.setattr(spinners, "_current", None)


@pytest.fixture(autouse=True)
def _no_session_s_agent_is_asked_of_datalayer(monkeypatch: Any) -> None:
    """Ask the Operator for no session's agent: a test names it, or there is none.

    The agent of a session left running is not asked of the Operator.
    """
    from agent_runtimes.agent import launch

    monkeypatch.setattr(launch, "_agent_of_session", lambda token, uid: "")


@pytest.fixture(autouse=True)
def _no_runtime_is_asked_for_its_agent_or_listed(monkeypatch: Any) -> None:
    """Ask no runtime for its agent's ULID, and list none of Datalayer's
    runtimes for a session's: a test gives its own, or there are none.
    """
    from agent_runtimes.agent import launch

    monkeypatch.setattr(launch, "runtime_agent_uid", lambda relay_url: "")
    monkeypatch.setattr(launch, "running_runtimes", lambda client=None: [])
    monkeypatch.setattr(launch, "listed_runtimes", lambda client=None: [])


@pytest.fixture(autouse=True)
def _no_start_lists_datalayer_s_sessions(monkeypatch: Any) -> None:
    """List no session of Datalayer's at the start: a test gives its own, or none.

    A test that stands an Operator in (`use_operator_transport`) is read
    through it, as the listings it tests are.
    """
    from agent_runtimes.agent import cloud_sessions

    real = cloud_sessions.live_sessions

    async def none(token: str, state: str = "") -> list:
        if cloud_sessions._TRANSPORT is not None:
            return await real(token, state)
        return []

    monkeypatch.setattr(cloud_sessions, "live_sessions", none)

    # Nor your collaborators' sessions, read from ai-agents (`start_lists`).
    from agent_runtimes.agent import start_lists

    real_collaborators = start_lists.collaborators_sessions

    async def no_collaborators(token: str) -> tuple:
        if cloud_sessions._TRANSPORT is not None:
            return await real_collaborators(token)
        return [], {}

    monkeypatch.setattr(start_lists, "collaborators_sessions", no_collaborators)


@pytest.fixture(autouse=True)
def _no_test_leaves_its_session_to_the_next() -> Iterator[None]:
    """No test leaves the session of its run to the next test.

    A recorder started in a test sets the run's session for the rest of the
    process; the next test's gateway requests then carried that session.

    Yields
    ------
    None
        Control to the test; after it, the session is the default again.
    """
    from agent_runtimes.agents import record

    token = record._SESSION.set("")
    yield
    record._SESSION.reset(token)


@pytest.fixture(autouse=True)
def _no_test_writes_a_scene_s_rehearsal() -> Iterator[None]:
    """No test writes a scene's kept rehearsal in the installed agentspecs.

    A test run wrote its fake model's transcript into the agentspecs checkout
    beside this one as sales-and-accounting's last rehearsal three times (17
    to 19 November), and it was committed as the scene's verdict. Checked by
    the files themselves, so a test whose patch misses (a module reloaded, a
    second import) still fails here.

    Yields
    ------
    None
        Control to the test; after it, the records are compared.
    """
    before = _rehearsal_records()
    yield
    after = _rehearsal_records()
    changed = _records_changed(before, after)
    assert not changed, (
        f"a test wrote, removed or changed a scene's kept rehearsal in agentspecs: {changed}"
    )


@pytest.fixture(autouse=True)
def _a_ui_hub_per_test(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Each test starts with the sessions' ui hub empty (RU-W).

    The hub numbers and keeps each session's ops for the page's socket; a
    test reading them must not read another test's under the same uid.

    Yields
    ------
    None
        Control to the test, with a fresh hub in place.
    """
    from reactor.ui.ws import UiHub

    from agent_runtimes.agents import sessions

    monkeypatch.setattr(sessions, "UI_HUB", UiHub())
    yield


@pytest.fixture(autouse=True)
def _a_recorder_per_session_per_test(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Each test starts with no session started by any recorder.

    A recorder adopts a session another recorder started on this runtime (a
    swapped-in agent goes on with it: no second opening); a test reusing a
    session uid (``s-1``) must not find another test's recorder holding it.

    Yields
    ------
    None
        Control to the test, with the recorders' sessions empty.
    """
    from agent_runtimes.agents import record

    monkeypatch.setattr(record, "_RECORDERS", {})
    yield


@pytest.fixture(autouse=True)
def _agentspec_instances_kept() -> Iterator[None]:
    """Each test leaves the agent instances its runtime serves as it found them.

    A runtime one of whose agents serves a deployment answers only the
    agent's own routes (`principal.a_deployment_is_served`): a test that
    configured a deployment and left it remembered would have every later
    test's other routes answer 404.

    Yields
    ------
    None
        While the test runs; the instances are put back after.
    """
    from agent_runtimes.models import models

    kept = dict(models._AGENTSPEC_INSTANCES)
    yield
    models._AGENTSPEC_INSTANCES.clear()
    models._AGENTSPEC_INSTANCES.update(kept)


@pytest.fixture(autouse=True)
def _agentspecs_modules_kept() -> Iterator[None]:
    """Each test leaves the imported ``agentspecs`` modules as it found them.

    The generators `make specs` runs import ``agentspecs`` from the clone
    (``scripts/codegen/agentspecs_clone.import_from_clone``), dropping every
    ``agentspecs`` module first: a test of a generator left the test modules
    holding the classes of one ``agentspecs.scenes`` and the runtime importing
    another, and a monkeypatch of the one never reached the other.

    Yields
    ------
    None
        While the test runs; the modules are put back after.
    """
    import sys

    def ours() -> Dict[str, Any]:
        return {
            name: module
            for name, module in sys.modules.items()
            if name == "agentspecs" or name.startswith("agentspecs.")
        }

    kept = ours()
    yield
    now = ours()
    # A module a test imported for the first time stays: only a test that
    # dropped or replaced one has them all put back.
    if all(now.get(name) is module for name, module in kept.items()):
        return
    for name in now:
        del sys.modules[name]
    sys.modules.update(kept)


@pytest.fixture(autouse=True)
def _logging_levels_kept() -> Iterator[None]:
    """Each test leaves the loggers' levels as it found them.

    A command run in-process quiets the logs as it does in a terminal — the
    chat's root at ERROR, ``apps validate`` its own at WARNING — and a test
    after it that reads the log (``caplog``) would read nothing.

    Yields
    ------
    None
        While the test runs; the levels are put back after.
    """
    import logging

    loggers = [logging.getLogger()] + [
        each
        for each in list(logging.Logger.manager.loggerDict.values())
        if isinstance(each, logging.Logger)
    ]
    held = [(each, each.level) for each in loggers]
    yield
    for each, level in held:
        if each.level != level:
            each.setLevel(level)


@pytest.fixture(autouse=True)
def _ai_inference_not_asked(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """No test asks the real ai-inference which models it serves.

    The runtime asks once and keeps the answer; a test that needs an answer
    sets it (``set_inference_models``). Without this, a test reaching the
    config routes would ask whatever ``DATALAYER_AI_INFERENCE_URL`` names.

    Nor does a test call it with the token of the shell it runs in: none is
    given and none is in the environment; a test that routes through
    ai-inference gives one (``give_inference_token``).

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Clears the tokens of the environment for the test.

    Yields
    ------
    None
        While the test runs on the answer set here.
    """
    from agent_runtimes.models.offered import (
        InferenceModels,
        give_inference_token,
        set_inference_models,
    )

    monkeypatch.delenv("DATALAYER_AI_INFERENCE_API_KEY", raising=False)
    monkeypatch.delenv("DATALAYER_API_KEY", raising=False)
    give_inference_token(None)
    set_inference_models(
        InferenceModels(
            served=None, url=None, note="ai-inference is not asked in tests."
        )
    )
    yield
    set_inference_models(None)
    give_inference_token(None)


@pytest.fixture(autouse=True)
def _ai_agents_not_asked_for_previews() -> Iterator[None]:
    """No test asks the real ai-agents for a Preview's token.

    A Preview a person opens runs with their token narrowed to the Spaces its
    agent is granted, asked of ai-agents; without this, a test opening
    one would ask whatever ``DATALAYER_AI_AGENTS_URL`` names. Here the answer
    is ``preview:<app>:<the person's token>``, naming the Spaces asked for; a
    test about the token itself installs its own asker.

    Yields
    ------
    None
        While the test runs with this asker.
    """
    from agent_runtimes.agents import principal

    async def answer(
        agentspec_uid: str, grants: Mapping[str, Any], bearer: str
    ) -> Dict[str, Any]:
        spaces = [
            {"space": grant.get("space"), "access": grant.get("access")}
            for grant in (grants.get("permissions") or {}).get("spaces") or []
        ]
        return {
            "access_token": f"preview:{agentspec_uid}:{bearer}",
            "expires_in": 3600,
            "spaces": spaces,
        }

    principal.use_preview_asker(answer)
    yield
    principal.use_preview_asker(None)
    for key in [key for key in principal._HELD if key.startswith("preview:")]:
        principal._HELD.pop(key, None)


@pytest.fixture(autouse=True)
def _ai_agents_not_asked_for_code() -> Iterator[None]:
    """No test asks the real ai-agents for a deployment's code.

    The agent of a deployment is made with the code of the version it runs,
    read from ai-agents (`GET /agents/deployments/{uid}/code`); without this, a
    test making one would ask whatever ``DATALAYER_AI_AGENTS_URL`` names.
    Here every version is written as a spec (no code); a test about the code
    installs its own reader with `principal.use_code_reader`.

    Yields
    ------
    None
        While the test runs with this reader.
    """
    from agent_runtimes.agents import principal

    async def none(
        deployment_uid: str, version: int, bearer: Optional[str]
    ) -> Optional[Dict[str, Any]]:
        return None

    principal.use_code_reader(none)
    yield
    principal.use_code_reader(None)


@pytest.fixture(autouse=True)
def _no_test_asks_ai_agents_whose_a_held_call_is() -> Iterator[None]:
    """Keep a held call's owner unread in a test, unless the test says who answers.

    A call the gateway holds is said to the model by whose it is to settle,
    read at ai-agents with the asker's token (`held_calls.use_whose`): a test
    whose gateway answers a hold would ask the real service.

    Yields
    ------
    None
        Control to the test; after it, ai-agents answers again.
    """
    from agent_runtimes.mcp import held_calls

    async def unread(bearer: str, task_id: str) -> str:
        return ""

    held_calls.use_whose(unread)
    yield
    held_calls.use_whose(None)


@pytest.fixture(autouse=True)
def _no_test_asks_ai_agents_what_is_shared() -> Iterator[None]:
    """Share no session with anybody in a test, unless the test says who answers.

    A runtime asks ai-agents whether a session is shared with a caller who
    did not open it (`sessions.shared.use_shared_asker`): without this, a
    test of another person's session would ask the real service.

    Yields
    ------
    None
        Control to the test; after it, ai-agents answers again.
    """
    from agent_runtimes.sessions import shared

    async def nothing(
        path: str, bearer: str, params: Optional[Dict[str, str]] = None
    ) -> Any:
        return None

    shared.use_shared_asker(nothing)
    yield
    shared.use_shared_asker(None)


@pytest.fixture(autouse=True)
def _no_test_asks_ai_agents_who_joins_a_session() -> Iterator[None]:
    """Let nobody into a session they did not open, unless the test says who answers.

    A runtime asks ai-agents whether a person who did not open a session —
    its agent's owner, somebody it is shared with — reads it or posts in it
    (`agents.opening.use_session_opener`): without this, a test of a joined
    session would ask the real service.

    Yields
    ------
    None
        Control to the test; after it, ai-agents answers again.
    """
    from agent_runtimes.agents import opening

    async def nobody(
        deployment_uid: str, bearer: str, session: str, reading: bool
    ) -> Tuple[int, str]:
        return 503, "This test did not say who answers for a session its caller joins."

    opening.use_session_opener(nobody)
    yield
    opening.use_session_opener(None)


@pytest.fixture(autouse=True)
def _no_test_opens_the_person_s_approvals_line(monkeypatch: Any) -> None:
    """No test opens a live line to ai-agents: `agent sessions join --say`
    hears the calls that come to wait on one (`commands.sessions.holds_line`),
    which a test gives itself when it is what it checks.
    """
    from agent_runtimes.commands import sessions, tool_approvals

    def none(token: Any) -> Any:
        raise tool_approvals.ApprovalsError("no line in a test")

    monkeypatch.setattr(sessions, "holds_line", none)
    monkeypatch.setattr(sessions, "HOLDS_UNHEARD_SAID", False)
