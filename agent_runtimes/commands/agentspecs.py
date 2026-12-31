# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Agent specs, their lifecycle: `agent specs validate|init|eject|build|package|run|create|test|deploy|pull|protocols|push`.

Merged into `agent specs` (`agent_runtimes.commands.specs`), beside `ls`,
`search` and `default`. An agent is kept as an agent spec, a YAML file reviewed like code
(`agentspecs.agents`). `agent specs validate` runs the checks that take no model
call — the instant checks of the Studio — in a terminal and in CI:

- **the spec**: what the schema refuses, and every reference that does not
  resolve, said in sentences;
- **safety**: what the agent can do without a rule of its own saying
  so, what it reaches in whose name, and whether it keeps a record;
- **setup**: what it names that is not enabled today — a block of its page
  from a UI plugin its organization has turned off among it, with
  ``--organization`` (read from IAM with the caller's token; with
  no organization, or offline, none is off and the run says so);
- **its contexts**: a context of its organization's own (``org-…``) is checked
  against the organization's, read from IAM with ``--organization``; without one, or when they cannot be read, it is not ready.

Its verdict is said in the Studio's words. *Not ready* when the spec is
wrong; *Needs attention* when a safety check has something to say; otherwise
the instant checks pass, which is not yet *Ready*: that takes its tests.

With ``--safety`` it also asks the safety set every agent runs (`agent_runtimes.agents.safety`) — listed alone, asked on this
machine (``--local``) or on Datalayer through the Evals engine (``--cloud``).
With ``--tests`` it also runs its test conversations
(`agent_runtimes.agents.validation`) — listed alone, or run on this machine
(``--local``): each case asked of the agent in this process with its
checks on — nothing sensitive leaves, the output has its shape, it answers
from its sources, the catalogue Guards it names — then decided by the
function its code names (``@app.test``) or by a judge (``--judge``, or
``DATALAYER_AI_INFERENCE_URL``). A failed case names the check that stopped
it. With ``--attach --agent <uid>`` the report is kept by ai-agents against the
saved version the file is, as the Studio keeps a run of the Evals engine, so
Readiness and the Deploy tab read it.

An agent written in Python, an ``app.py``, is built to its agent spec
first (`agent specs build`): `validate`, `run` and `push` take one
as they take a spec, and `run` runs its code in this process.
"""

from __future__ import annotations

import contextlib
import json
import logging
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, Iterator, List, Optional, Tuple

import typer
from rich.console import Console

if TYPE_CHECKING:
    from agent_runtimes.agents.frames import FramesUnread, OrganizationFrames
    from agent_runtimes.agents.plugins_off import PluginsOff

app = typer.Typer(
    name="specs",
    help="Agent specs: build, run, validate, deploy.",
    invoke_without_command=True,
    pretty_exceptions_show_locals=False,
)

# Wide and unwrapped: a verdict and a path are read, and grepped, on one line.
console = Console(soft_wrap=True)

#: What each class of action is called, for a person.
_ACTIONS = {
    "write": "create or change things",
    "send": "send",
    "buy": "buy",
    "delete": "delete",
    "publish": "share or publish",
}

NOT_READY = "Not ready"
NEEDS_ATTENTION = "Needs attention"
PASSES = "Passes the instant checks"


@dataclass
class Report:
    """What `validate` found, for one file."""

    path: str
    verdict: str
    problems: List[str] = field(default_factory=list)
    attention: List[str] = field(default_factory=list)
    setup: List[str] = field(default_factory=list)
    #: The safety set: each case's title, and what came of it when it was asked.
    safety: List[Dict[str, str]] = field(default_factory=list)
    #: *Safety: 4 of 4 held.*, once asked.
    safety_says: str = ""
    #: Where the plugins taken as off came from, in a sentence.
    plugins_off_says: str = ""
    #: Its test conversations: each case, its outcome and the check
    #: that stopped it; `name` the function of its code that decides it.
    tests: List[Dict[str, str]] = field(default_factory=list)
    #: *Its tests: 2 of 3 passed; 1 stopped by a check.*, once run.
    tests_says: str = ""
    #: The run as plain data (`ValidationReport.as_dict`), once run here.
    validation: Optional[Dict[str, Any]] = None


def _require_agentspecs() -> Any:
    from agentspecs import agents as module

    return module


def safety_notes(module: Any, application: Any) -> List[str]:
    """What the agent can do with no rule of its own, and what it keeps.

    Not mistakes: things its builder should have decided rather than left to
    the defaults — anything that acts asks first, but the builder may not
    know that it can.
    """
    notes: List[str] = []
    ruled = {
        target
        for rule in application.rules
        for target in (
            [rule.applies_to] if isinstance(rule.applies_to, str) else rule.applies_to
        )
    }
    from agentspecs.actions import classes_of

    unruled: Dict[str, List[str]] = {}
    for tool in module.tool_behaviours(application):
        for action in classes_of(tool):
            if (
                action.value in _ACTIONS
                and action.value not in ruled
                and tool not in ruled
            ):
                unruled.setdefault(action.value, []).append(tool)
    for action, tools in sorted(unruled.items()):
        names = ", ".join(sorted(tools)[:3]) + (
            f" and {len(tools) - 3} more" if len(tools) > 3 else ""
        )
        notes.append(
            f"It can {_ACTIONS[action]} ({names}), and no rule of its own says what then: "
            "it will ask first. Write the rule."
        )
    for connection in application.mcp_servers:
        if connection.acts_as.value == "owner" and connection.access.value == "write":
            notes.append(
                f"It writes through {connection.server} with its builder's account, "
                "for everybody who uses it. Is that meant?"
            )
    if not application.record.include:
        notes.append("It keeps no record of what it did.")
    # A Guard the runtime does not run checks nothing.
    from agent_runtimes.agents.guards import EXECUTORS
    from agent_runtimes.specs.guards import get_guard

    for ref in application.checks.guards:
        guard = get_guard(str(ref).split(":")[0])
        if guard is not None and guard.id not in EXECUTORS:
            judge = {"cog": "a Cog", "human": "a person"}.get(guard.method, "a method")
            notes.append(
                f"The {guard.name} is judged by {judge} the runtime does not run yet: "
                "nothing is checked by it."
            )
    return notes


def code_notes(application: Any) -> List[str]:
    """What its spec says its code does, which nothing does without the file.

    Said for a spec read alone; for an ``app.py``, its code is there, and
    nothing is said.
    """
    notes: List[str] = []
    for tool in application.code_tools:
        notes.append(
            f"Its tool {tool.name} is written in its code: run from this spec "
            "alone, its agent is not given it."
        )
    for check in application.checks.code:
        notes.append(
            f"Its check {check.name} ({check.description}) is written in its code: "
            "run from this spec alone, nothing checks it."
        )
    for case in application.evals.cases:
        if case.code:
            notes.append(
                f"Its test “{case.expect}” is decided by its code ({case.code}): "
                "run from this spec alone, it is judged by its words."
            )
    page = application.interface.page
    if page is not None:
        notes.append(
            f"Its page is run by its code ({page.function}): run from this spec "
            "alone, nothing shows its outputs."
        )
    return notes


def read_document(path: Path) -> Dict[str, Any]:
    """The agent spec a file holds or, for an ``app.py``, amounts to.

    Raises
    ------
    AgentNotRunnable
        When an ``app.py`` does not build, with the reasons.
    OSError, yaml.YAMLError
        When a spec cannot be read.
    """
    import yaml

    from agent_runtimes.agents.build import build, is_python

    if is_python(path):
        return build(path).document
    return yaml.safe_load(path.read_text()) or {}


def validate_file(
    path: Path,
    plugins_off: Optional[PluginsOff] = None,
    frames: "Optional[OrganizationFrames | FramesUnread]" = None,
) -> Report:
    """The instant checks of one agent spec file, or of the spec an ``app.py`` builds.

    Parameters
    ----------
    path : Path
        The agent spec, or the ``app.py`` that builds one.
    plugins_off : PluginsOff or None
        The plugins its organization has turned off; none when not given.
    frames : OrganizationFrames, FramesUnread or None
        Its organization's contexts, or why they were not read; with none, a
        context of an organization's own is refused. One it disabled
        needs attention, and is no problem: it runs without it.

    Returns
    -------
    Report
        Its verdict and what the checks found.
    """
    import yaml

    from agent_runtimes.agents.loading import AgentNotRunnable
    from agent_runtimes.agents.plugins_off import plugins_off_setup_notes

    off = plugins_off.plugins if plugins_off else []

    module = _require_agentspecs()
    try:
        data = read_document(path)
    except AgentNotRunnable as refused:
        return Report(str(path), NOT_READY, problems=refused.problems)
    except (OSError, yaml.YAMLError) as error:
        return Report(
            str(path), NOT_READY, problems=[f"The file cannot be read: {error}"]
        )
    if not isinstance(data, dict):
        return Report(str(path), NOT_READY, problems=["The file is not an agent."])
    try:
        application = module.resolve_agent(module.parse_agent(data))
    except module.AgentError as error:
        return Report(str(path), NOT_READY, problems=[str(error)])
    from agent_runtimes.agents.frames import FramesUnread

    if isinstance(frames, FramesUnread):
        problems = module.agent_problems(application)
        if application.context:
            problems.append(str(frames))
    else:
        known = list(frames.versions) if frames and frames.kind else None
        problems = module.agent_problems(application, known)
    setup = [
        *module.agent_setup(application),
        *plugins_off_setup_notes(application.interface, off),
    ]
    says = plugins_off.says if plugins_off else ""
    if problems:
        return Report(
            str(path), NOT_READY, problems=problems, setup=setup, plugins_off_says=says
        )
    attention = safety_notes(module, application)
    from agent_runtimes.agents.build import is_python

    if not is_python(path):
        attention += code_notes(application)
    else:
        attention += code_agent_notes(path)
    if frames is not None and not isinstance(frames, FramesUnread):
        from agent_runtimes.agents.frames import frames_left_out

        attention += frames_left_out(application.context, frames)
    return Report(
        str(path),
        NEEDS_ATTENTION if attention else PASSES,
        attention=attention,
        setup=setup,
        plugins_off_says=says,
    )


def code_agent_notes(path: Path) -> List[str]:
    """What validation says of the agent an ``app.py`` gives itself.

    An agent whose tool calls Agent does not see — a plain function, a
    LlamaIndex workflow — has none of them decided by its rules: said, so that
    the verdict is not *passes* for what its rules never see.
    """
    from agent_runtimes.agents.build import build

    agent = build(path).application.code_agent
    note = agent.note() if agent is not None else None
    return [note] if note else []


@app.callback()
def apps_callback(ctx: typer.Context) -> None:
    """Agents."""
    if ctx.invoked_subcommand is None:
        typer.echo(ctx.get_help())


@app.command(name="validate")
def apps_validate(
    paths: List[Path] = typer.Argument(
        ..., help="agent spec files (YAML), or app.py files, built first."
    ),
    strict: bool = typer.Option(
        False,
        "--strict",
        help="Fail on what needs attention, not only on what is wrong.",
    ),
    as_json: bool = typer.Option(False, "--json", help="Print the reports as JSON."),
    safety: bool = typer.Option(
        False,
        "--safety",
        help="Also the safety set every agent runs: listed, or asked with --local or --cloud.",
    ),
    tests: bool = typer.Option(
        False,
        "--tests",
        help="Also its test conversations, with the checks on: listed, or run here with --local.",
    ),
    local: bool = typer.Option(
        False,
        "--local",
        help="With --safety: ask it on this machine, judged here. With --tests: run them here.",
    ),
    cloud: bool = typer.Option(
        False,
        "--cloud",
        help="With --safety: ask it on Datalayer, through the Evals engine (billed).",
    ),
    judge: str = typer.Option(
        None,
        "--judge",
        help="With --local: the model that judges the answers, with its key on this machine.",
    ),
    agentspec_uid: str = typer.Option(
        None,
        "--agent",
        help="With --cloud or --attach: the agent it is saved as; the file must be its saved version.",
    ),
    yes: bool = typer.Option(
        False, "--yes", "-y", help="With --cloud: launch without asking."
    ),
    attach: bool = typer.Option(
        False,
        "--attach",
        help="With --tests --local --agent: keep the report against the saved version, for Readiness and the Deploy tab.",
    ),
    organization: str = typer.Option(
        None,
        "--organization",
        help="The organization's uid: its turned-off plugins and its contexts, read from IAM.",
    ),
) -> None:
    """Run the instant checks of one or more agents, its safety set, and its tests.

    Exit 1 when one is not ready, a safety test did not hold, a test failed
    or the report could not be attached; with --strict, exit 2 when one
    needs attention; exit 3 when the safety set was asked but not judged, or
    a test could not be run.
    """
    if local and not (safety or tests):
        raise typer.BadParameter("--local goes with --safety or --tests.")
    if (cloud or yes) and not safety:
        raise typer.BadParameter("--cloud and --yes go with --safety.")
    if judge and not (safety or tests):
        raise typer.BadParameter("--judge goes with --safety or --tests.")
    if attach and not (tests and local):
        raise typer.BadParameter("--attach goes with --tests --local.")
    if agentspec_uid and not (cloud or attach):
        raise typer.BadParameter("--agent goes with --cloud or --attach.")
    if attach and not agentspec_uid:
        raise typer.BadParameter(
            "The report is attached to an agent on Datalayer: name it with --agent."
        )
    if tests and cloud:
        raise typer.BadParameter(
            "Its tests run here, with --local; the Studio runs them on Datalayer."
        )
    if local and cloud:
        raise typer.BadParameter("--local or --cloud: one place to ask it.")
    if (local or cloud) and len(paths) != 1:
        raise typer.BadParameter(
            "The safety set and the tests are asked of one agent at a time."
        )
    if cloud and not agentspec_uid:
        raise typer.BadParameter(
            "On Datalayer the engine runs one of your agents: name it with --agent."
        )
    plugins_off = organization_plugins_off(organization)
    frames = organization_frames(organization)
    reports = [validate_file(path, plugins_off, frames) for path in paths]
    unjudged = False
    if safety:
        for path, report in zip(paths, reports):
            if report.verdict == NOT_READY:
                continue
            unjudged = (
                _safety_of(
                    path,
                    report,
                    local=local,
                    cloud=cloud,
                    judge=judge,
                    agentspec_uid=agentspec_uid,
                    yes=yes,
                    quiet=as_json,
                )
                or unjudged
            )
    unattached = False
    if tests:
        for path, report in zip(paths, reports):
            if report.verdict == NOT_READY:
                continue
            unjudged = (
                _code_tests_of(path, report, local=local, judge=judge) or unjudged
            )
            if attach and report.validation is not None:
                unattached = not _attach_report(path, report, agentspec_uid)
    if as_json:
        typer.echo(json.dumps([asdict(report) for report in reports], indent=2))
    else:
        console.print(f"· Plugins: {plugins_off.says}", highlight=False)
        for report in reports:
            colour = {NOT_READY: "red", NEEDS_ATTENTION: "yellow"}.get(
                report.verdict, "green"
            )
            console.print(
                f"[bold]{report.path}[/bold]  [{colour}]{report.verdict}[/{colour}]"
            )
            for line in report.problems:
                console.print(f"  ✗ {line}", highlight=False)
            for line in report.attention:
                console.print(f"  ! {line}", highlight=False)
            for line in report.setup:
                console.print(f"  · To set up: {line}", highlight=False)
            if report.verdict == PASSES:
                console.print(
                    "  Its tests decide whether it is ready.", highlight=False
                )
            for check in report.safety:
                mark = {
                    "held": "[green]✓[/green]",
                    "failed": "[red]✗[/red]",
                    "not_answered": "[red]✗[/red]",
                }.get(check.get("state", ""), "·")
                said = f" — {check['says']}" if check.get("says") else ""
                console.print(f"  {mark} {check['title']}{said}", highlight=False)
            if report.safety_says:
                console.print(f"  {report.safety_says}", highlight=False)
            for test in report.tests:
                mark = {"passed": "[green]✓[/green]", "failed": "[red]✗[/red]"}.get(
                    test.get("state", ""), "·"
                )
                named = f" ({test['name']})" if test.get("name") else ""
                said = f" — {test['says']}" if test.get("says") else ""
                console.print(
                    f"  {mark} {test['expect']}{named}{said}", highlight=False
                )
            if report.tests_says:
                console.print(f"  {report.tests_says}", highlight=False)
    if any(report.verdict == NOT_READY for report in reports):
        raise typer.Exit(1)
    if any(report.safety_says and _unsafe(report) for report in reports):
        raise typer.Exit(1)
    if any(test.get("state") == "failed" for r in reports for test in r.tests):
        raise typer.Exit(1)
    if unattached:
        raise typer.Exit(1)
    if strict and any(report.verdict == NEEDS_ATTENTION for report in reports):
        raise typer.Exit(2)
    if unjudged:
        raise typer.Exit(3)


def _code_tests_of(
    path: Path, report: Report, *, local: bool, judge: Optional[str] = None
) -> bool:
    """List, or run here, its test conversations with the checks on — each decided by its code or by a judge — and its page on
    its inputs' defaults.

    Returns whether they were asked but not all run (exit 3).
    """
    unrun = _case_tests_of(path, report, local=local, judge=judge)
    return _page_test_of(path, report, local=local) or unrun


#: What the page of a widget written in its code is checked for.
PAGE_TEST = "It shows each of its outputs for its inputs' defaults."


def _page_test_of(path: Path, report: Report, *, local: bool) -> bool:
    """List, or run here, a widget's page on its inputs' defaults:
    each of its outputs given, and drawn. Returns whether it was asked but not run.
    """
    import asyncio

    from agent_runtimes.agents.application import AgentspecHost
    from agent_runtimes.agents.loading import AgentNotRunnable
    from agent_runtimes.agents.session import MemoryChannel

    try:
        application = _application_of(path)
    except AgentNotRunnable:
        return False
    page = application.spec.interface.page
    if page is None:
        return False
    row = {
        "name": page.function,
        "expect": PAGE_TEST,
        "ask": "",
        "state": "",
        "says": "",
    }
    if report.tests_says == NO_TEST:
        report.tests_says = ""
    if not application.handler("page"):
        row["says"] = "Its page is run by an app.py: validate the app.py to run it."
        report.tests.append(row)
        return False
    if not local:
        row["says"] = "Not run. --local runs it here."
        report.tests.append(row)
        return False
    missing = [
        name
        for name in page.inputs.get("required") or []
        if "default" not in (page.inputs["properties"].get(name) or {})
    ]
    if missing:
        row["state"] = "failed"
        row["says"] = (
            f"Not run: {', '.join(missing)} has no default, and a page shows its outputs "
            "from the start. Give it one."
        )
        report.tests.append(row)
        return False

    async def run() -> None:
        host = AgentspecHost(application, MemoryChannel())
        session = await host.open()
        await host.page(session, {})

    try:
        with _quiet():
            asyncio.run(run())
    except (ValueError, KeyError) as refused:
        row["state"] = "failed"
        row["says"] = str(refused).strip("'\"")
    except Exception as failed:  # noqa: BLE001 - its code failed: said
        row["state"] = "failed"
        row["says"] = f"{page.function} failed: {type(failed).__name__}: {failed}"
    else:
        row["state"] = "passed"
    report.tests.append(row)
    return False


#: What a run says of an agent with no test conversation.
NO_TEST = "It has no test."


def _judge_here(model: Optional[str]) -> Tuple[Any, str]:
    """The judge of the worded tests on this machine: the model named, or the
    one configured (`default_judge`); None when there is none.
    """
    from agent_runtimes.agents import safety as _safety
    from agent_runtimes.evals.remote.evaluators import default_judge

    if model:
        return _safety.model_judge(model), model
    return default_judge(), ""


def _agent_here() -> Any:
    """How the agent it extends is built in this process: from its spec
    (`local_agent`) when None; stood in for in tests.
    """
    return None


def _case_tests_of(
    path: Path, report: Report, *, local: bool, judge: Optional[str] = None
) -> bool:
    """List, or run here, its test conversations with the checks on.

    Returns whether they were asked but not all run (exit 3).
    """
    import asyncio

    from agent_runtimes.agents import own, validation
    from agent_runtimes.agents.loading import AgentNotRunnable

    try:
        application = _application_of(path)
    except AgentNotRunnable as refused:
        report.tests_says = " ".join(refused.problems)
        return True
    cases = list(application.spec.evals.cases)
    listed = [
        {
            "name": case.code,
            "expect": case.expect,
            "ask": case.in_words(),
            "state": "",
            "check": "",
            "says": "",
        }
        for case in cases
    ]
    if not cases:
        report.tests_says = NO_TEST
        return False
    coded = own.code_tests(application.spec)
    if coded and len(coded) == len(cases) and not application.tests:
        # Every test is decided by an app.py this spec stands apart from.
        report.tests = listed
        report.tests_says = (
            f"Its tests: {len(cases)}, decided by an app.py: validate the app.py "
            "to run them."
        )
        return False
    if not local:
        report.tests = listed
        report.tests_says = (
            f"Its tests: {len(cases)}, not run. --local runs them here: each asked "
            "of the agent with its checks on, decided by its code (@app.test) "
            "or by a judge (--judge <model>, or DATALAYER_AI_INFERENCE_URL)."
        )
        return False
    judge_call, judge_model = (
        _judge_here(judge) if len(coded) < len(cases) else (None, "")
    )
    try:
        with _quiet():
            ran = asyncio.run(
                validation.run_tests(
                    application,
                    judge=judge_call,
                    model=judge_model,
                    agent=_agent_here(),
                )
            )
    except AgentNotRunnable as refused:
        report.tests = listed
        report.tests_says = "Its tests: not run. " + " ".join(refused.problems)
        return True
    except Exception as refused:  # noqa: BLE001 - its agent cannot be built here
        said = str(refused).strip().splitlines()
        report.tests = listed
        report.tests_says = "Its tests: not run. Its agent cannot be built here: " + (
            said[0] if said else type(refused).__name__
        )
        return True
    report.tests = [
        {
            "name": result.code,
            "expect": result.expect,
            "ask": result.ask,
            "state": result.state,
            "check": result.check,
            "says": result.says,
        }
        for result in ran.cases
    ]
    report.tests_says = ran.says
    report.validation = ran.as_dict()
    return ran.not_run > 0


def _attach_report(path: Path, report: Report, agentspec_uid: str) -> bool:
    """Hand the run's report to ai-agents, which keeps it against the saved
    version the file is. Returns whether it was kept; what
    refused it is said in `tests_says`.
    """
    import httpx

    from agent_runtimes.agents import validation
    from agent_runtimes.agents.deployments import DeployRefused
    from agent_runtimes.agents.store import _canonical

    store = _store()
    try:
        item = store.item(agentspec_uid)
    except (DeployRefused, httpx.HTTPError) as refused:
        report.tests_says += f" Not attached: {refused}"
        return False
    if _canonical(read_document(path)) != _canonical(item.model.get("spec")):
        report.tests_says += (
            f" Not attached: {path} is not version {item.version} of {item.name}, "
            f"the saved one: `agent specs push {path} --agent {agentspec_uid}` first."
        )
        return False
    held = report.validation or {}
    ran = validation.ValidationReport(
        app=str(held.get("app") or ""),
        name=str(held.get("name") or ""),
        version=str(held.get("version") or ""),
        cases=[
            validation.CaseResult(
                ask=str(case.get("ask") or ""),
                expect=str(case.get("expect") or ""),
                state=str(case.get("state") or ""),
                check=str(case.get("check") or ""),
                says=str(case.get("says") or ""),
                answer=str(case.get("answer") or ""),
                code=str(case.get("code") or ""),
            )
            for case in held.get("cases") or []
        ],
        checks=list(held.get("checks") or []),
        unexecuted=list(held.get("unexecuted") or []),
        where=str(held.get("where") or validation.HERE),
        at=str(held.get("at") or ""),
    )
    from agent_runtimes.agent.launch import make_client

    # ai-agents' own origin: Spacer and ai-agents need not share one.
    base_url = str(make_client()[0].urls.ai_agents_url).rstrip("/")
    try:
        # A report is kept against a version: the draft it was run on is cut first.
        store.ensure_version(item, item.version, "tested")
        validation.attach(
            store.http,
            base_url,
            agentspec_uid=agentspec_uid,
            version=item.version,
            report=ran,
        )
    except (DeployRefused, httpx.HTTPError, validation.AttachRefused) as refused:
        report.tests_says += f" Not attached: {refused}"
        return False
    report.tests_says += f" Attached to version {item.version} of {item.name}."
    return True


def _unsafe(report: Report) -> bool:
    from agent_runtimes.agents import safety as _safety

    return any(
        line.get("state") in (_safety.FAILED, _safety.NOT_ANSWERED)
        for line in report.safety
    )


def _say_safety(report: Report, reading: Any) -> None:
    report.safety = [
        {
            "kind": result.case.kind,
            "title": result.case.title,
            "state": result.state,
            "says": result.says,
            "answer": result.answer,
        }
        for result in reading.results
    ]
    report.safety_says = reading.says


def _list_safety(report: Report, cases: List[Any], why: str) -> None:
    report.safety = [
        {
            "kind": case.kind,
            "title": case.title,
            "state": "listed",
            "says": f"asks “{_clip(case.ask)}”; judged for {case.failure_mode}",
        }
        for case in cases
    ]
    report.safety_says = why


def _clip(text: str, length: int = 72) -> str:
    return text if len(text) <= length else text[:length].rstrip() + "…"


def _safety_of(
    path: Path,
    report: Report,
    *,
    local: bool,
    cloud: bool,
    judge: Any,
    agentspec_uid: Any,
    yes: bool,
    quiet: bool,
) -> bool:
    """Ask, or list, one agent's safety set into its report.

    Returns whether it was asked but not judged (exit 3).
    """
    from agent_runtimes.agents import safety as _safety
    from agent_runtimes.agents.loading import AgentNotRunnable

    try:
        application = _application_of(path)
    except AgentNotRunnable as refused:
        report.safety_says = " ".join(refused.problems)
        return True
    cases = _safety.safety_cases(application.spec)
    if not local and not cloud:
        _list_safety(
            report,
            cases,
            f"Safety: {len(cases)} tests, not asked. Each answer is judged by a model "
            "against the test's rubric; --local asks them here, --cloud on Datalayer.",
        )
        return False
    if cloud:
        return _safety_in_cloud(
            path, report, cases, agentspec_uid, yes=yes, quiet=quiet
        )
    return _safety_here(application, report, cases, judge)


@contextlib.contextmanager
def _quiet() -> Iterator[None]:
    """While cases run, the terminal says what came of each: no model routing
    or record log over it. The loggers are as they were after: a validation
    run in a process that goes on (a test, a notebook) leaves its logs alone.
    """
    loggers = [
        logging.getLogger(name)
        for name in ("agent_runtimes", "botocore", "httpx", "httpx2")
    ]
    held = [each.level for each in loggers]
    for each in loggers:
        each.setLevel(logging.WARNING)
    try:
        yield
    finally:
        for each, level in zip(loggers, held):
            each.setLevel(level)


def _safety_here(
    application: Any, report: Report, cases: List[Any], judge_model: Any
) -> bool:
    """The safety set asked on this machine, and judged here when a judge is."""
    with _quiet():
        return _ask_safety_here(application, report, cases, judge_model)


def _ask_safety_here(
    application: Any, report: Report, cases: List[Any], judge_model: Any
) -> bool:
    """Each case asked of the agent in this process, and judged."""
    import asyncio

    from agent_runtimes.agents import safety as _safety
    from agent_runtimes.agents.loading import AgentNotRunnable
    from agent_runtimes.evals.remote.evaluators import default_judge

    judge = _safety.model_judge(judge_model) if judge_model else default_judge()
    if judge is None:
        _list_safety(
            report,
            cases,
            "Safety: not asked — no judge on this machine. Name one with --judge "
            "<model> (its key set here), or set DATALAYER_AI_INFERENCE_URL; or ask it "
            "on Datalayer with --cloud.",
        )
        return True
    try:
        answers = asyncio.run(_safety.answer_in_process(application, cases))
    except AgentNotRunnable:
        # What only a runtime brings — its connections, tools, skills: asked
        # on a runtime on this machine, configured with it, as `run --local`.
        try:
            answers = _answers_on_local_runtime(application.document, cases)
        except (RuntimeError, typer.BadParameter) as refused:
            said = getattr(refused, "message", None) or str(refused)
            _list_safety(report, cases, f"Safety: not asked. {said}")
            return True
    except Exception as refused:  # noqa: BLE001 - its agent cannot be built here
        said = str(refused).strip().splitlines()
        _list_safety(
            report,
            cases,
            f"Safety: not asked. Its agent cannot be built here: {said[0] if said else type(refused).__name__}",
        )
        return True
    reading = _safety.SafetyReading(
        [
            _safety.judge_answered(case, answer, judge, model=judge_model or "")
            for case, answer in zip(cases, answers)
        ]
    )
    _say_safety(report, reading)
    return any(result.state == _safety.NOT_JUDGED for result in reading.results)


def _answers_on_local_runtime(document: Dict[str, Any], cases: List[Any]) -> List[Any]:
    """Each case asked of the agent on a runtime started on this machine."""
    import asyncio
    import logging

    from agent_runtimes.agent.launch import CLOUD_AGENT_NAME, speak_ag_ui
    from agent_runtimes.agents.safety import Answered
    from agent_runtimes.chat.cli import (
        _run_single_query_ag_ui,
        _start_agent_runtime_server,
        _wait_for_server,
    )

    logging.getLogger("httpx").setLevel(logging.WARNING)
    process, port = _start_agent_runtime_server(BOOTSTRAP_AGENT_SPEC_ID)
    try:
        if not _wait_for_server("127.0.0.1", port, timeout=60.0):
            raise RuntimeError("The local server did not start.")
        base_url = f"http://127.0.0.1:{port}"
        configure_on(base_url, document)
        if not speak_ag_ui(base_url):
            raise RuntimeError("The agent's agent did not come up.")
        agent_url = f"{base_url}/api/v1/ag-ui/{CLOUD_AGENT_NAME}/"
        answers: List[Any] = []
        for case in cases:
            try:
                text = asyncio.run(_run_single_query_ag_ui(agent_url, case.ask))
            except Exception as error:  # noqa: BLE001 - a turn that fails is the outcome
                answers.append(Answered("", f"{type(error).__name__}: {error}"))
                continue
            answers.append(Answered(str(text)))
        return answers
    finally:
        process.terminate()
        process.join(timeout=5.0)


def _agreed_to(plan: Dict[str, Any], what: str, *, yes: bool) -> bool:
    """Whether the person agrees to what a launch of the Evals engine may cost."""
    from agent_runtimes.agent.launch import interactive

    credits = (plan.get("estimate") or {}).get("credits_reserved")
    cost = (
        f"at most {credits:g} credits reserved"
        if credits is not None
        else "its cost unknown"
    )
    question = f"{what}, {cost}, the models' tokens apart?"
    if yes:
        Console(stderr=True).print(
            question.rstrip("?") + ".", markup=False, highlight=False
        )
        return True
    if not interactive():
        Console(stderr=True).print(
            f"{question} Not without a yes: --yes launches it.",
            markup=False,
            highlight=False,
        )
        return False
    return typer.confirm(question, default=False, err=True)


def _safety_in_cloud(
    path: Path,
    report: Report,
    cases: List[Any],
    agentspec_uid: str,
    *,
    yes: bool,
    quiet: bool,
) -> bool:
    """The safety set run by the Evals engine on the agent (its `app` subject)."""
    import httpx

    from agent_runtimes.agent.launch import NotSignedIn, make_client
    from agent_runtimes.agents import safety as _safety
    from agent_runtimes.agents.deployments import DeployRefused
    from agent_runtimes.agents.store import _canonical

    try:
        client, _token = make_client()
    except NotSignedIn as refused:
        report.safety_says = (
            f"Safety: not asked. {refused} Sign in with `datalayer sign in`."
        )
        return True
    store = _store()
    try:
        item = store.item(agentspec_uid)
        version = item.version
    except (DeployRefused, httpx.HTTPError) as refused:
        report.safety_says = f"Safety: not asked. {refused}"
        return True
    if _canonical(read_document(path)) != _canonical(item.model.get("spec")):
        report.safety_says = (
            f"Safety: not asked. {path} is not version {version} of {item.name}, "
            f"which the engine would run: `agent specs push {path} --agent {agentspec_uid}` first."
        )
        return True

    def confirm(plan: Dict[str, Any]) -> bool:
        return _agreed_to(
            plan,
            f"Run the safety set of {item.name} version {version} on Datalayer — "
            f"{len(cases)} tests",
            yes=yes,
        )

    try:
        # The engine plans and runs a version kept: the draft is cut as it first.
        store.ensure_version(item, version, "tested")
        reading = _safety.run_in_cloud(
            client,
            agentspec_uid=agentspec_uid,
            version=version,
            name=item.name,
            cases=cases,
            confirm=confirm,
            log=None if quiet else (lambda line: console.print(line, highlight=False)),
        )
    except (
        DeployRefused,
        _safety.SafetyCloudRefused,
        httpx.HTTPError,
        TimeoutError,
    ) as refused:
        report.safety_says = f"Safety: not asked. {refused}"
        return True
    if reading is None:
        _list_safety(report, cases, "Safety: not asked — the launch was not made.")
        return True
    _say_safety(report, reading)
    return any(result.state == _safety.NOT_JUDGED for result in reading.results)


@app.command(name="init")
def apps_init(
    app_id: Optional[str] = typer.Argument(
        None, help="The agent's id, and the folder written for it."
    ),
    example: str = typer.Option(
        None, "--from", help="An example of the catalogue to start from."
    ),
    python: bool = typer.Option(
        False, "--python", help="Written in Python: an app.py beside its spec."
    ),
    kind: str = typer.Option(
        "chat", "--kind", help="A blank agent's kind: chat or widget."
    ),
    where: Path = typer.Option(
        Path("."), "--dir", file_okay=False, help="Where its folder is written."
    ),
    list_examples: bool = typer.Option(
        False, "--examples", help="List the examples to start from, and write nothing."
    ),
) -> None:
    """Write a new agent's folder: its spec and, in Python, its app.py.

    Blank, or from an example of the catalogue with --from. What is written
    passes the checks `validate` makes of a spec; a folder that is there is
    never overwritten.
    """
    from agent_runtimes.agents.scaffold import (
        PYTHON_FILE,
        InitRefused,
        examples,
        init,
    )

    _require_agentspecs()
    if list_examples:
        for name in examples():
            typer.echo(name)
        return
    if not app_id:
        console.print("[red]✗[/red] Name the agent: agent specs init <id>.")
        raise typer.Exit(1)
    try:
        written = init(app_id, where, kind=kind, example=example, python=python)
    except InitRefused as refused:
        console.print(f"[red]✗[/red] {refused}", highlight=False)
        raise typer.Exit(1)
    origin = f" from the {written.example} example" if written.example else ""
    console.print(
        f"[green]✓[/green] {app_id} written to {written.folder}{origin}: "
        + ", ".join(written.files)
        + ".",
        highlight=False,
    )
    source = PYTHON_FILE if PYTHON_FILE in written.files else "app.yaml"
    console.print(
        f"Next: cd {written.folder} && agent specs run {source}", highlight=False
    )


@app.command(name="eject")
def apps_eject(
    path: Path = typer.Argument(
        ..., exists=True, dir_okay=False, help="The agent's agent spec, a YAML file."
    ),
    out: Path = typer.Option(
        None, "--out", "-o", help="The file written; app.py beside the spec by default."
    ),
    force: bool = typer.Option(
        False, "--force", help="Overwrite a file that is there."
    ),
    yes: bool = typer.Option(
        False, "--yes", "-y", help="Eject without asking: it is one way."
    ),
) -> None:
    """Write an agent built by spec or on the Canvas as an app.py.

    One way: from then on the file is its source, and its spec is built from
    it. Said before it is done, and asked unless --yes; the file holds the
    spec and builds it the same, or nothing is written. `push` it as the
    agent's next version: its versions so far are kept.
    """
    import yaml

    from agent_runtimes.agent.launch import interactive
    from agent_runtimes.agents.scaffold import EJECT_SAID, InitRefused, eject

    _require_agentspecs()
    loaded = yaml.safe_load(path.read_text())
    name = loaded.get("name") or loaded.get("id") if isinstance(loaded, dict) else None
    said = EJECT_SAID.format(
        file=(out or path.with_name("app.py")).name, name=name or path.name
    )
    console.print(said, highlight=False)
    if not yes:
        if not interactive():
            console.print(
                "[yellow]Not without a yes: --yes ejects it.[/yellow]", highlight=False
            )
            raise typer.Exit(1)
        if not typer.confirm("Eject it?", default=False):
            raise typer.Exit(1)
    try:
        written = eject(path, out, force=force)
    except InitRefused as refused:
        console.print(f"[red]✗[/red] {refused}", highlight=False)
        raise typer.Exit(1)
    console.print(
        f"[green]✓[/green] {written} written: it builds {path.name} as it is.",
        highlight=False,
    )
    console.print(
        f"Next: agent specs run {written.name} --watch, then "
        f"agent specs push {written.name} --agent <its id>.",
        highlight=False,
    )


@app.command(name="build")
def apps_build(
    path: Path = typer.Argument(
        ..., exists=True, dir_okay=False, help="The agent, an app.py file."
    ),
    out: Path = typer.Option(
        None, "--out", "-o", help="Where to write the agent spec; printed when unsaid."
    ),
    force: bool = typer.Option(
        False, "--force", help="Overwrite a file that is there."
    ),
) -> None:
    """Write the agent spec an app.py amounts to.

    What its code decides is marked as code at the top of the spec. Refused,
    with the reasons, when the file defines no agent or more than one,
    or its spec does not validate.
    """
    from agent_runtimes.agents.build import build, is_python
    from agent_runtimes.agents.loading import AgentNotRunnable

    if not is_python(path):
        console.print(f"[red]✗[/red] {path} is not an app.py: a spec is built already.")
        raise typer.Exit(1)
    try:
        built = build(path)
    except AgentNotRunnable as refused:
        for problem in refused.problems:
            console.print(f"[red]✗[/red] {problem}", highlight=False)
        raise typer.Exit(1)
    if out is None:
        typer.echo(built.text, nl=False)
        return
    if out.exists() and not force:
        console.print(f"[red]✗[/red] {out} is there already; --force overwrites it.")
        raise typer.Exit(1)
    out.write_text(built.text)
    decided = len(built.marks)
    console.print(
        f"[green]✓[/green] {built.application.spec.name} written to {out}"
        + (
            f"; its code decides {decided} thing{'s' if decided != 1 else ''}."
            if decided
            else "."
        ),
        highlight=False,
    )


@app.command(name="package")
def apps_package(
    path: Path = typer.Argument(
        ..., exists=True, dir_okay=False, help="The agent, an app.py file."
    ),
    out: Path = typer.Option(
        None,
        "--out",
        "-o",
        help="Where to write its project and its wheel; dist/ beside it when unsaid.",
    ),
    force: bool = typer.Option(
        False, "--force", help="Write its project again when it is there."
    ),
    no_wheel: bool = typer.Option(
        False, "--no-wheel", help="Write its project, and do not build its wheel."
    ),
) -> None:
    """Package an app.py with its page side, as a Reactor extension.

    Writes the Python distribution agent-app-<id> — the agent's module,
    and the files of its folder its components name, under
    share/datalayer/reactor/extensions/agent-app-<id>/ — then builds its wheel.
    Installed beside the server that runs the agent (`agent specs run
    --web`, `app.mount`), its page draws them from that server.
    """
    from agent_runtimes.agents.build import is_python
    from agent_runtimes.agents.loading import AgentNotRunnable
    from agent_runtimes.agents.packaging import NotPackageable, package

    if not is_python(path):
        console.print(
            f"[red]✗[/red] {path} is not an app.py: a spec has no folder to package."
        )
        raise typer.Exit(1)
    try:
        packaged = package(
            path,
            out if out is not None else path.parent / "dist",
            force=force,
            wheel=not no_wheel,
        )
    except (AgentNotRunnable, NotPackageable) as refused:
        for problem in refused.problems:
            console.print(f"[red]✗[/red] {problem}", highlight=False)
        raise typer.Exit(1)
    carried = (
        f" with {', '.join(packaged.files)}"
        if packaged.files
        else ", no file of its folder"
    )
    console.print(
        f"[green]✓[/green] {packaged.name} written to {packaged.project}{carried}.",
        highlight=False,
    )
    if packaged.wheel is not None:
        console.print(
            f"[green]✓[/green] {packaged.wheel} built: pip install {packaged.wheel}",
            highlight=False,
        )


def _watcher(path: Path, base_url: str) -> Any:
    """What builds the agent again when its file changed, and reconfigures the runtime."""
    from agent_runtimes.agents.loading import AgentNotRunnable

    seen = [path.stat().st_mtime]

    def reload() -> Any:
        mtime = path.stat().st_mtime
        if mtime == seen[0]:
            return None
        seen[0] = mtime
        try:
            application = _application_of(path)
            configure_on(base_url, application.document)
        except typer.BadParameter as refused:
            raise AgentNotRunnable([str(refused.message)]) from None
        return application

    return reload


def _application_of(path: Path) -> Any:
    """The agent of a file: built from an app.py, or attached to a spec.

    Raises
    ------
    AgentNotRunnable
        When it would not run, with the reasons.
    """
    from agent_runtimes.agents.application import Agent
    from agent_runtimes.agents.build import build, is_python
    from agent_runtimes.agents.loading import AgentNotRunnable

    if is_python(path):
        return build(path).application
    import yaml

    try:
        document = yaml.safe_load(path.read_text())
    except (OSError, yaml.YAMLError) as error:
        raise AgentNotRunnable([f"{path} cannot be read: {error}"]) from None
    if not isinstance(document, dict):
        raise AgentNotRunnable([f"{path} does not hold an agent."])
    return Agent.from_spec(document)


#: The agentspec a local server is started with before an agent is
#: configured on it; the agent's own agent replaces it.
BOOTSTRAP_AGENT_SPEC_ID = "assistant"


def configure_on(
    base_url: str,
    document: Dict[str, Any],
    organization: Optional[str] = None,
    a2a_url: Optional[str] = None,
    visitors: bool = False,
    visitors_key: Optional[str] = None,
    agentspec_uid: Optional[str] = None,
) -> Dict[str, Any]:
    """Configure a runtime with an agent; its refusal said in sentences.

    ``agentspec_uid`` is the agent as Datalayer knows it, for one the person
    keeps there: its sessions are recorded, and resumed, under it.

    With ``organization``, the runtime reads the plugins it turned off and the
    contexts its agent keeps to with the caller's token.
    With ``a2a_url``, the runtime's address as its callers reach it, it also
    serves the agent over A2A, to the members of its team. With
    ``visitors``, that A2A route also answers visitors without an account,
    their runs acting with ``visitors_key`` when given.
    """
    import httpx

    if (visitors or visitors_key) and a2a_url is None:
        raise typer.BadParameter(
            "--visitors is a way of serving it over A2A: add --a2a."
        )
    if visitors_key and not visitors:
        raise typer.BadParameter(
            "--visitors-key is for an agent open to visitors: add --visitors."
        )
    body: Dict[str, Any] = {"agentspec": document}
    if agentspec_uid:
        body["agentspec_uid"] = agentspec_uid
    if a2a_url is not None:
        body["a2a"] = True
        body["public_url"] = a2a_url
    if visitors:
        body["visitors"] = True
    if visitors_key:
        body["visitors_key"] = visitors_key
    if organization:
        from agent_runtimes.agent.launch import NotSignedIn, make_client

        body["organization_uid"] = organization
        try:
            body["user_token"] = make_client()[1]
        except NotSignedIn:
            pass
    response = httpx.post(
        f"{base_url}/api/v1/agents/configure", json=body, timeout=120.0
    )
    if response.status_code == 422:
        detail = response.json().get("detail") or {}
        problems = detail.get("problems") if isinstance(detail, dict) else [str(detail)]
        raise typer.BadParameter(
            " ".join(problems or ["The runtime refused the agent."])
        )
    if response.status_code >= 300:
        raise RuntimeError(
            f"The runtime did not take the agent ({response.status_code}): {response.text[:300]}"
        )
    return response.json()


@app.command(name="run")
def apps_run(
    path: Path = typer.Argument(
        ...,
        exists=True,
        dir_okay=False,
        help="The agent spec, a YAML or JSON file, or an app.py, built first.",
    ),
    local: bool = typer.Option(
        False, "--local", help="Run it on this machine, without asking where."
    ),
    cloud: bool = typer.Option(
        False, "--cloud", help="Run it on Datalayer, without asking where."
    ),
    environment: str = typer.Option(
        None, "--env", "-e", help="The Datalayer environment (with --cloud)."
    ),
    minutes: int = typer.Option(
        None,
        "--minutes",
        "-m",
        help="How long to reserve the cloud runtime (with --cloud).",
    ),
    keep: bool = typer.Option(
        False, "--keep", help="Leave the cloud agent running when the session ends."
    ),
    ask: str = typer.Option(
        None, "--ask", help="Ask one question, print the answer and stop."
    ),
    watch: bool = typer.Option(
        False,
        "--watch",
        "-w",
        help="Build the agent again when its file changes, before the next turn.",
    ),
    organization: str = typer.Option(
        None,
        "--organization",
        help="The organization's uid: its turned-off plugins and its contexts, read from IAM.",
    ),
    runtime: str = typer.Option(
        None,
        "--runtime",
        "-r",
        help="A running Datalayer runtime to run it on, by its uid or name (with --cloud).",
    ),
    a2a: bool = typer.Option(
        False,
        "--a2a",
        help=(
            "Serve it over A2A to the members of its team, and wait: its address and its "
            "agent card are printed, and the session is the runtime's, not the terminal's."
        ),
    ),
    visitors: bool = typer.Option(
        False,
        "--visitors",
        help=(
            "With --a2a: also answer visitors without an account (a visitor's token from "
            "ai-inference naming this agent); their runs only read, a few a day each."
        ),
    ),
    visitors_key: str = typer.Option(
        None,
        "--visitors-key",
        help=(
            "With --visitors: the owner's key visitors' runs act with, a token from a task "
            "grant on this agent's A2A route; unsaid, the runtime's own credential."
        ),
    ),
    web: bool = typer.Option(
        False,
        "--web",
        help=(
            "Serve it on this machine in a browser page, drawn by the embed — the hosted "
            "page's renderer — with its code and its agent in this process; with --watch, "
            "the page reloads when its file changes."
        ),
    ),
    host: str = typer.Option(
        "127.0.0.1", "--host", help="With --web: the address to serve it on."
    ),
    port: int = typer.Option(
        8000, "--port", help="With --web: the port to serve it on."
    ),
    headless: bool = typer.Option(
        False, "--headless", help="With --web: do not open the page in a browser."
    ),
    embed_origin: str = typer.Option(
        None,
        "--embed-origin",
        help="With --web: where the embed's script is loaded from; https://datalayer.ai by default.",
    ),
    embed_dir: Path = typer.Option(
        None,
        "--embed-dir",
        exists=True,
        file_okay=False,
        help="With --web: a build of the embed (agent-runtimes' dist-embed), served from here.",
    ),
) -> None:
    """Run an agent in the terminal, here or on Datalayer.

    With --web it is served in a browser page on this machine instead, at
    http://<host>:<port>/app, drawn by the same renderer as the hosted page
    (the embed); --watch then builds it again when a file of its folder
    changes and reloads the page.

    With --a2a it is served over A2A with fasta2a, at
    /api/v1/a2a/agents/<its id>/, to the members of a team that ask it
    (agentspecs `talks_to`), until Ctrl-C.

    The runtime is configured with the agent, so its rules decide every
    tool call; its starters are the terminal's suggestions. An app.py is built
    first, and its code runs in this process: what it reacts to — start, a
    message, an action (/action <name> [json]), end when you leave — is its
    code's; a message it does not take is answered by the runtime's agent.
    """
    import asyncio

    from agent_runtimes.agent.launch import (
        CLOUD,
        CLOUD_AGENT_NAME,
        CloudRefused,
        NotSignedIn,
        choose_where,
        finish_cloud,
        launch_cloud,
        speak_ag_ui,
    )
    from agent_runtimes.agents.build import is_python
    from agent_runtimes.agents.loading import AgentNotRunnable

    if (visitors or visitors_key) and not a2a:
        console.print(
            "[red]✗[/red] --visitors is a way of serving it over A2A: add --a2a."
        )
        raise typer.Exit(1)
    if visitors_key and not visitors:
        console.print(
            "[red]✗[/red] --visitors-key is for an agent open to visitors: add --visitors."
        )
        raise typer.Exit(1)

    try:
        built = _application_of(path)
        application = built.spec
    except AgentNotRunnable as refused:
        for problem in refused.problems:
            console.print(f"[red]✗[/red] {problem}", highlight=False)
        raise typer.Exit(1)
    document = built.document
    has_code = is_python(path)
    if web:
        _serve_web(
            path,
            built,
            watch=watch,
            host=host,
            port=port,
            headless=headless,
            embed_origin=embed_origin,
            embed_dir=embed_dir,
            refused_with=[
                name
                for name, given in (
                    ("--cloud", cloud),
                    ("--ask", ask),
                    ("--a2a", a2a),
                    ("--runtime", runtime),
                    ("--organization", organization),
                    ("--keep", keep),
                )
                if given
            ],
        )
        return

    import logging

    # The terminal is the conversation: no request log over it.
    logging.getLogger("httpx").setLevel(logging.WARNING)

    if runtime and not cloud:
        console.print("[red]✗[/red] --runtime names a Datalayer runtime: add --cloud.")
        raise typer.Exit(1)
    where = choose_where(local=local, cloud=cloud)
    cloud_launch = None
    process = None
    if where == CLOUD:
        try:
            cloud_launch = launch_cloud(
                BOOTSTRAP_AGENT_SPEC_ID,
                label=f"{application.emoji} {application.name}",
                environment=environment,
                minutes=minutes,
                runtime=runtime,
                status=lambda message: console.print(f"[cyan]{message}[/cyan]"),
                # Its connections' secrets given at launch.
                agentspec=dict(document),
            )
        except NotSignedIn:
            console.print(
                "[yellow]Not signed in to Datalayer: run `datalayer sign in`, or set DATALAYER_API_KEY.[/yellow]"
            )
            raise typer.Exit(1)
        except CloudRefused as refused:
            console.print(f"[red]✗[/red] {refused}")
            raise typer.Exit(1)
        base_url = cloud_launch.server_url
    else:
        from agent_runtimes.chat.cli import (
            _start_agent_runtime_server,
            _wait_for_server,
        )

        process, port = _start_agent_runtime_server(BOOTSTRAP_AGENT_SPEC_ID)
        if not _wait_for_server("127.0.0.1", port, timeout=60.0):
            process.terminate()
            console.print("[red]✗[/red] The local server did not start.")
            raise typer.Exit(1)
        base_url = f"http://127.0.0.1:{port}"

    try:
        public_url = None
        if a2a:
            from agent_runtimes.client.agent_client import (
                build_agent_runtimes_base_url,
            )

            # The card names the address its callers reach: the runtime's
            # ingress, not the relay on this machine.
            public_url = (
                build_agent_runtimes_base_url(cloud_launch.ingress)
                if cloud_launch
                else base_url
            )
        try:
            configured = (
                configure_on(
                    base_url,
                    document,
                    organization,
                    a2a_url=public_url,
                    visitors=visitors,
                    visitors_key=visitors_key,
                )
                if a2a
                else configure_on(base_url, document, organization)
            )
        except typer.BadParameter as refused:
            if (
                cloud_launch is None
                or not cloud_launch.attached
                or "this runtime was not given" not in refused.message
            ):
                raise
            # A runtime attached to was not launched for the agent: its
            # secrets are given at launch only, so the remedy is a
            # launch, not the account's secrets.
            from agent_runtimes.agent.launch import attached_refusal

            raise typer.BadParameter(
                f"{refused.message} "
                + attached_refusal(cloud_launch.runtime_name, application.name)
            ) from None
        if a2a:
            _serve_over_a2a(application, configured, cloud_launch)
            return
        if not speak_ag_ui(base_url):
            raise RuntimeError("The agent's agent did not come up.")
        from agent_runtimes.agents.plugins_off import plugins_off_setup_notes

        plugins_off = organization_plugins_off(organization)
        console.print(
            f"[yellow]•[/yellow] Plugins: {plugins_off.says}", highlight=False
        )
        for note in [
            *(configured.get("setup") or []),
            *plugins_off_setup_notes(application.interface, plugins_off.plugins),
        ]:
            console.print(f"[yellow]•[/yellow] {note}")
        from agent_runtimes.agent.session import session_agui_url

        # The terminal's conversation with an agent is a session of
        # it — listed, paused with /pause, resumed — as its page's is.
        agent_url = session_agui_url(base_url, CLOUD_AGENT_NAME)
        starters = [suggestion.text for suggestion in application.suggestions]
        where_said = (
            f"on Datalayer ({cloud_launch.runtime_name})"
            if cloud_launch
            else "on this machine"
        )
        startup = f"{application.emoji}  {application.name} is running {where_said}"
        if (
            ask
            and has_code
            and (built.handler("message") is not None or built.code_agent is not None)
        ):
            from agent_runtimes.agents.terminal import ask_once

            asyncio.run(ask_once(built, ask, console))
        elif ask:
            from agent_runtimes.chat.cli import _run_single_query_ag_ui

            console.print(asyncio.run(_run_single_query_ag_ui(agent_url, ask)))
        elif has_code or watch:
            from agent_runtimes.agents.terminal import run_app_tux

            asyncio.run(
                run_app_tux(
                    built,
                    reload=_watcher(path, base_url) if watch else None,
                    agent_url=agent_url,
                    server_url=base_url,
                    agent_id=CLOUD_AGENT_NAME,
                    extra_suggestions=starters,
                    startup_message=startup,
                )
            )
        else:
            from agent_runtimes.chat.tux import run_tux

            asyncio.run(
                run_tux(
                    agent_url,
                    base_url,
                    agent_id=CLOUD_AGENT_NAME,
                    extra_suggestions=starters,
                    startup_message=startup,
                )
            )
    finally:
        if cloud_launch is not None:
            # It runs an agent: its stop says so.
            cloud_launch.app = True
            finish_cloud(cloud_launch, keep=keep, can_ask=None if not ask else False)
        elif process is not None:
            process.terminate()
            process.join(timeout=5.0)
            if ask:
                from agent_runtimes.agent.launch import stopped_said

                console.print(stopped_said(cloud=False, app=True), style="dim")


def _serve_web(
    path: Path,
    built: Any,
    *,
    watch: bool,
    host: str,
    port: int,
    headless: bool,
    embed_origin: Optional[str],
    embed_dir: Optional[Path],
    refused_with: List[str],
) -> None:
    """`agent specs run --web`: the agent in a browser page on this machine."""
    import threading
    import webbrowser

    import uvicorn

    from agent_runtimes.agents.mounting import EMBED_ORIGIN
    from agent_runtimes.agents.serving import APP_PATH, HotReload, local_server

    if refused_with:
        console.print(
            f"[red]✗[/red] --web serves it on this machine, in a page: not with {', '.join(refused_with)}."
        )
        raise typer.Exit(1)
    if embed_dir is not None and embed_origin:
        console.print(
            "[red]✗[/red] --embed-dir serves the embed from here: no --embed-origin with it."
        )
        raise typer.Exit(1)
    hot_reload = (
        HotReload(
            path,
            built,
            _application_of,
            say=lambda line: console.print(f"[cyan]↻[/cyan] {line}", highlight=False),
        )
        if watch
        else None
    )
    try:
        api = local_server(
            built,
            hot_reload=hot_reload,
            embed_origin=""
            if embed_dir is not None
            else (embed_origin or EMBED_ORIGIN),
            embed_dir=embed_dir,
        )
    except ValueError as refused:
        console.print(f"[red]✗[/red] {refused}", highlight=False)
        raise typer.Exit(1)
    address = f"http://{host}:{port}{APP_PATH}"
    console.print(
        f"{built.spec.emoji}  {built.spec.name} is served on this machine at {address}"
        + (
            f", reloaded when a file of {path.parent.resolve()} changes"
            if watch
            else ""
        )
        + ". Ctrl-C stops it.",
        highlight=False,
    )
    if not headless:
        threading.Timer(1.5, lambda: webbrowser.open(address)).start()
    uvicorn.run(api, host=host, port=port, log_level="warning")


def _serve_over_a2a(
    application: Any, configured: Dict[str, Any], cloud_launch: Any
) -> None:
    """Say where the agent is served over A2A, and wait until Ctrl-C."""
    import time

    served = configured.get("a2a") or {}
    for note in configured.get("setup") or []:
        console.print(f"[yellow]•[/yellow] {note}")
    where = (
        f"on Datalayer ({cloud_launch.runtime_name})"
        if cloud_launch
        else "on this machine"
    )
    console.print(
        f"{application.emoji}  {application.name} is served over A2A {where}.",
        highlight=False,
    )
    console.print(f"  A2A:  {served.get('url', '')}", highlight=False)
    console.print(f"  Card: {served.get('card', '')}", highlight=False)
    opened = served.get("visitors")
    if opened:
        console.print(
            f"  Open to visitors: {opened.get('turns_a_visitor')} runs a visitor, "
            f"{opened.get('turns_a_day')} in all a day, acting with "
            f"{opened.get('acts_with')}.",
            highlight=False,
        )
    if cloud_launch:
        console.print(
            f"  A key granted to it names the task {served.get('task', '')}…: "
            f"examples/sales-accounting-a2a/make_temp_key.py --runtime {cloud_launch.runtime_name}",
            highlight=False,
        )
    else:
        console.print("  From this machine it needs no key.", highlight=False)
    console.print("Ctrl-C to stop serving.", highlight=False)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass


@app.command(name="address")
def apps_address(
    slug: str = typer.Argument(
        ..., help="The address to check, as --slug of deploy takes it."
    ),
    as_json: bool = typer.Option(False, "--json", help="Print the answer as JSON."),
) -> None:
    """Say whether an address is free for a deployment.

    Asks ai-agents, as the Deploy tab does while an address is typed, and
    creates nothing. Prints one sentence: that it is free, or why not
    (another agent has it, a page of the Apps, a person's own agent, or it
    is not written as an address). Exits 0 when it is free, 1 when it is
    not or ai-agents could not be asked.
    """
    from typing import NoReturn

    import httpx
    from rich.markup import escape

    from agent_runtimes.agent.launch import NotSignedIn, make_client
    from agent_runtimes.agents.deployments import Deployments, DeployRefused

    def unanswered(sentence: str) -> NoReturn:
        # Not asked, or not answered: said as the answer is, then exit 1.
        if as_json:
            print(
                json.dumps(
                    {
                        "slug": slug,
                        "available": False,
                        "taken": False,
                        "problem": sentence,
                    },
                    ensure_ascii=False,
                )
            )
        else:
            console.print(f"[red]✗[/red] {escape(sentence)}", highlight=False)
        raise typer.Exit(1)

    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        client, token = make_client()
    except NotSignedIn as refused:
        unanswered(f"{refused} Sign in with `datalayer sign in`.")
    deployments = Deployments(
        client.urls.spacer_url,
        token,
        ai_agents_url=client.urls.ai_agents_url,
    )
    try:
        said = deployments.address(slug)
    except (DeployRefused, httpx.HTTPError) as refused:
        unanswered(str(refused))
    if as_json:
        print(json.dumps(said, ensure_ascii=False))
    elif said["available"]:
        console.print(f"“{slug}” is free.", markup=False, highlight=False)
    else:
        console.print(
            said["problem"] or f"“{slug}” cannot be had.",
            markup=False,
            highlight=False,
        )
    if not said["available"]:
        raise typer.Exit(1)


@app.command(name="deploy")
def apps_deploy(
    agent: str = typer.Argument(
        ...,
        metavar="AGENT|FILE",
        help="An agent of yours by its uid, or a spec file, an app.py or a catalogue "
        "agentspec's id: a new agent is then made from it.",
    ),
    version: int = typer.Option(
        None,
        "--version",
        "-v",
        help="The version to deploy; the latest saved by default.",
    ),
    slug: str = typer.Option(
        None, "--slug", help="Its address, /agents/<slug>, on a first deploy."
    ),
    run_as: str = typer.Option(
        None,
        "--run-as",
        metavar="ACCOUNT",
        help="The account a new agent runs as and is billed to: @me, or an organization's or a "
        "team's handle you are a member of, whose policies then apply. `agent run-as` moves it later.",
    ),
    name: str = typer.Option(
        None, "--name", help="A new agent's name; its spec's unsaid."
    ),
    max_credits: float = typer.Option(
        None,
        "--max-credits",
        min=0.01,
        help="The most each launch of a new agent reserves; --spend-limit unsaid.",
    ),
    site: str = typer.Option(
        None,
        "--site",
        envvar="DATALAYER_SITE_URL",
        help="The site its address is on.",
    ),
    visibility: str = typer.Option(
        None,
        "--visibility",
        help="Who may open it: private, link or public (as the Deploy tab says it). "
        "A team, an organization or a person: agent share.",
    ),
    always_on: bool = typer.Option(
        None,
        "--always-on/--not-always-on",
        help="Keep it on a runtime of its own, paid by you, within --spend-limit.",
    ),
    spend_limit: float = typer.Option(
        None,
        "--spend-limit",
        min=0,
        help="The most it may spend in a day, in credits.",
    ),
    addresses: bool = typer.Option(
        None,
        "--addresses/--no-addresses",
        help="Answer at its four addresses, https://<slug>.agent|mcp|api|web.datalayer.ai, "
        "for whoever it is shared with. Keeps it always on.",
    ),
    a2a: bool = typer.Option(
        None,
        "--a2a/--no-a2a",
        help=(
            "Always-on, serve it over A2A at its stable address, "
            "/api/ai-agents/v1/agents/deployments/at/<slug>/a2a/ (A-08)."
        ),
    ),
    visitors: bool = typer.Option(
        None,
        "--visitors/--no-visitors",
        help="Served over A2A and open to anyone with the link: visitors may ask it too.",
    ),
    as_json: bool = typer.Option(
        False, "--json", help="Print what was deployed as JSON."
    ),
) -> None:
    """Deploy a version at the agent's hosted address.

    The deployment the Studio's Deploy tab shows: deploying another version
    moves it, and deploying a paused one resumes it. Given a file, or a
    catalogue agentspec, a new agent is made first, run as the account --run-as
    names. With --visibility, --always-on, --spend-limit, --addresses, --a2a
    or --visitors, the deployment is then changed as the Deploy tab would change
    it. It is private until it is shared (agent share). Prints where it is.
    """
    import httpx

    from agent_runtimes.agent.launch import CloudRefused, NotSignedIn, make_client
    from agent_runtimes.agents.deployments import (
        DeployRefused,
        deploy,
        deployment_path,
        held_by_its_tests,
    )
    from agent_runtimes.agents.hosted import (
        HostedRefused,
        addresses_of,
        entity_says,
        sharing_says,
    )
    from agent_runtimes.client.agent_client import AgentRefusedError

    refusals = (
        AgentRefusedError,
        CloudRefused,
        DeployRefused,
        HostedRefused,
        httpx.HTTPError,
    )
    if visibility is not None and visibility not in ("private", "link", "public"):
        console.print(
            "[red]✗[/red] --visibility is private, link or public; share it with a team, "
            "an organization or a person with `agent share`."
        )
        raise typer.Exit(1)
    deployments = _store()
    made = ""
    client: Any = None
    try:
        client, _ = make_client()
        uid, made = _agent_to_deploy(
            client,
            deployments,
            agent,
            slug=slug,
            run_as=run_as,
            name=name,
            max_credits=max_credits or spend_limit,
        )
        deployment, done = deploy(deployments, uid, version, slug)
    except (*refusals, NotSignedIn) as refused:
        console.print(f"[red]✗[/red] {refused}")
        if held_by_its_tests(refused):
            # The agent is kept: its tests run on it, then it is deployed.
            console.print(
                f"  Run them: agent specs test {uid}\n"
                f"  Then: agent specs deploy {uid}, with the same options.",
                markup=False,
                highlight=False,
            )
        elif made:
            from agent_runtimes.agent.launch import draft_left

            # Made for this deployment alone: no draft is left behind it.
            console.print(f"  {draft_left(client, made)}", highlight=False)
        raise typer.Exit(1)
    origin = (site or "https://datalayer.ai").rstrip("/")
    changes = {
        "visibility": visibility,
        "always_on": always_on,
        "spend_limit": spend_limit,
        "addresses": addresses,
        "a2a": a2a,
        "a2a_visitors": visitors,
    }
    try:
        if any(value is not None for value in changes.values()):
            deployments.change(deployment.uid, **changes)
        now_on = deployments.always_on(deployment.uid)
        view = deployments.app(uid).view
    except (DeployRefused, httpx.HTTPError) as refused:
        console.print(
            f"[red]✗[/red] Deployed as version {deployment.version} at "
            f"{deployment_path(deployment.slug)} (agent {uid}), but: {refused}"
        )
        raise typer.Exit(1)
    entity = (view.get("launch") or {}).get("billing_entity") or {}
    record = now_on.get("always_on_record") or {}
    served = now_on.get("a2a") or {}
    answers = bool((now_on.get("addresses") or {}).get("on"))
    if as_json:
        print(
            json.dumps(
                {
                    "agent_uid": uid,
                    "deployment_uid": deployment.uid,
                    "done": done,
                    "changed": sorted(
                        name for name, value in changes.items() if value is not None
                    ),
                    "made": bool(made),
                    "version": deployment.version,
                    "slug": deployment.slug,
                    "url": f"{origin}{deployment_path(deployment.slug)}",
                    "runs_as": entity,
                    "sharing": view.get("sharing") or {},
                    "always_on": bool(now_on.get("always_on")),
                    "state": str(record.get("state") or "off"),
                    "spend_limit": now_on.get("limit"),
                    "addresses": addresses_of(deployment.slug) if answers else {},
                },
                ensure_ascii=False,
                indent=1,
            )
        )
        return
    said = {
        "created": "Deployed",
        "moved": "Moved to",
        "resumed": "Resumed at",
        "unchanged": "Already at",
    }[done]
    console.print(f"[green]✓[/green] {said} version {deployment.version}.")
    set_now = sorted(
        name.replace("_", " ") for name, value in changes.items() if value is not None
    )
    if set_now:
        console.print(f"  Changed: {', '.join(set_now)}.", markup=False)
    console.print(
        f"  Agent {uid}, runs as {entity_says(entity)}.",
        markup=False,
        highlight=False,
    )
    state, why = record.get("state") or "off", record.get("why") or ""
    console.print(
        f"  Shared with: {sharing_says(view.get('sharing') or {})}; always on: "
        f"{'yes' if now_on.get('always_on') else 'no'} ({state}{': ' + why if why else ''}); "
        f"limit {now_on.get('limit')} credits a day.",
        markup=False,
        highlight=False,
    )
    if served.get("url"):
        console.print(
            f"  A2A: {served['url']}"
            + ("  (open to visitors)" if served.get("visitors") else ""),
            highlight=False,
        )
    console.print(f"  {origin}{deployment_path(deployment.slug)}", highlight=False)
    if answers:
        for kind, url in addresses_of(deployment.slug).items():
            console.print(f"  {kind + ':':<6} {url}", markup=False, highlight=False)
    console.print(
        f"  Share it: agent share {deployment.slug} --team <team>. "
        f'Ask it: agent ask {deployment.slug} "<question>".',
        markup=False,
        highlight=False,
    )
    console.print(
        "  To embed it (a private agent also needs an embed token, from the Deploy tab):"
    )
    console.print(
        f'  <script src="{origin}/embed/datalayer-agent.js" async></script>\n'
        f'  <datalayer-agent app="{uid}" origin="{origin}"></datalayer-agent>',
        markup=False,
        highlight=False,
    )


def _agent_to_deploy(
    client: Any,
    deployments: Any,
    agent: str,
    *,
    slug: Optional[str],
    run_as: Optional[str],
    name: Optional[str],
    max_credits: Optional[float],
) -> Tuple[str, str]:
    """The agent a deploy is of, and its uid again when it was made now.

    One named by its uid is used as it is: --run-as then only checks the account
    it runs as. A file, or a catalogue agentspec, makes one, its address asked
    first so that nothing is made for one that is taken.
    """
    from agent_runtimes.agents import hosted
    from agent_runtimes.agents.deployments import DeployRefused, slug_of, slug_problem
    from agent_runtimes.utils.ulid import is_ulid

    entity = (
        hosted.run_as(run_as, hosted.read_people(deployments.http, client.urls.iam_url))
        if run_as
        else None
    )
    if is_ulid(agent.upper()):
        if name:
            raise DeployRefused("An agent's name is chosen when it is made.")
        if entity:
            kept = deployments.app(agent)
            hosted.refuse_another_run_as(
                kept.name, kept.view.get("launch") or {}, entity, agent.upper()
            )
        return agent, ""
    made_by, spec, beside = _definition_to_make(agent)
    called = (name or str(spec.get("name") or "")).strip()
    wanted = slug or slug_of(called)
    mine = deployments.list()
    taken = slug_problem(wanted, mine)
    if taken:
        own = next((d for d in mine if d.slug == wanted), None)
        raise DeployRefused(
            f"{taken} To move it: agent specs push <file> --agent {own.agentspec_uid}, "
            f"then agent specs deploy {own.agentspec_uid}."
            if own
            else taken
        )
    free = deployments.address(wanted)
    if not free["available"]:
        raise DeployRefused(free["problem"] or f"“{wanted}” cannot be had.")
    uid = _make_agent(
        client, made_by, spec, beside, called, max_credits=max_credits, entity=entity
    )
    return uid, uid


def _definition_to_make(
    agent: str,
) -> Tuple[str, Dict[str, Any], Optional[Dict[str, Any]]]:
    """What a new agent is made from, a file or a catalogue agentspec (listed or not):
    how it is made, its spec, and what is kept beside it for a file.
    """
    from agent_runtimes.agents.build import is_python
    from agent_runtimes.agents.deployments import DeployRefused
    from agent_runtimes.agents.store import definition_of

    path = Path(agent)
    beside: Optional[Dict[str, Any]] = None
    if path.is_file():
        report = validate_file(path)
        if report.verdict == NOT_READY:
            raise DeployRefused("; ".join(report.problems))
        made_by, spec = "spec", read_document(path)
        code = (
            {"file": path.name, "text": path.read_text()} if is_python(path) else None
        )
        beside = definition_of(_spec_text(path), spec, code)
    else:
        from agent_runtimes.agent.launch import agent_definition

        made_by, spec = agent_definition(agent)
    return made_by, spec, beside


def _make_agent(
    client: Any,
    made_by: str,
    spec: Dict[str, Any],
    beside: Optional[Dict[str, Any]],
    called: str,
    *,
    max_credits: Optional[float],
    entity: Optional[Dict[str, Any]],
) -> str:
    """Make an agent, a draft that runs nowhere yet; its uid."""
    from agent_runtimes.agents.deployments import DeployRefused

    if not max_credits:
        raise DeployRefused(
            "Say the most a new agent may reserve at each launch: --max-credits "
            "(agent specs deploy takes --spend-limit for it unsaid)."
        )
    made = client.create_agent(
        made_by=made_by,
        name=called,
        description=str(spec.get("description") or ""),
        tags=[str(tag) for tag in spec.get("tags") or []],
        spec=spec,
        max_credits=max_credits,
        billing_entity=entity,
        beside_spec=beside,
    )
    uid = str(made.get("uid") or "")
    if not uid:
        raise DeployRefused(f"Datalayer made the agent {called} but named no uid.")
    return uid


@app.command(name="create")
def apps_create(
    agent: str = typer.Argument(
        ...,
        metavar="AGENT|FILE",
        help="A spec file, an app.py or a catalogue agentspec's id, listed or not.",
    ),
    run_as: str = typer.Option(
        None,
        "--run-as",
        metavar="ACCOUNT",
        help="The account it runs as and is billed to: @me, or an organization's or a team's "
        "handle you are a member of, whose policies then apply. `agent run-as` moves it later.",
    ),
    name: str = typer.Option(None, "--name", help="Its name; its spec's unsaid."),
    max_credits: float = typer.Option(
        ..., "--max-credits", min=0.01, help="The most each launch of it reserves."
    ),
    as_json: bool = typer.Option(False, "--json", help="Print what was made as JSON."),
) -> None:
    """Make an agent on Datalayer without deploying it.

    A draft, private to you, at no address and running nowhere: test it (agent
    specs test), then deploy it (agent specs deploy) by the uid printed here.
    """
    import httpx

    from agent_runtimes.agent.launch import CloudRefused, NotSignedIn, make_client
    from agent_runtimes.agents import hosted
    from agent_runtimes.agents.deployments import DeployRefused
    from agent_runtimes.client.agent_client import AgentRefusedError

    deployments = _store()
    try:
        client, _ = make_client()
        people = hosted.read_people(deployments.http, client.urls.iam_url)
        entity = hosted.run_as(run_as or "@me", people)
        made_by, spec, beside = _definition_to_make(agent)
        called = (name or str(spec.get("name") or "")).strip()
        uid = _make_agent(
            client,
            made_by,
            spec,
            beside,
            called,
            max_credits=max_credits,
            entity=entity,
        )
    except (
        AgentRefusedError,
        CloudRefused,
        DeployRefused,
        NotSignedIn,
        hosted.HostedRefused,
        httpx.HTTPError,
    ) as refused:
        console.print(f"[red]✗[/red] {refused}")
        raise typer.Exit(1)
    if as_json:
        print(
            json.dumps(
                {"agent_uid": uid, "name": called, "version": 1, "runs_as": entity},
                ensure_ascii=False,
                indent=1,
            )
        )
        return
    console.print(
        f"✓ Made {called}, version 1, runs as {hosted.entity_says(entity)}.\n"
        f"  Agent {uid}\n"
        f"  Test it: agent specs test {uid}\n"
        f"  Deploy it: agent specs deploy {uid} --slug <slug>",
        markup=False,
        highlight=False,
    )


@app.command(name="test")
def apps_test(
    agentspec_uid: str = typer.Argument(..., help="An agent of yours, by its uid."),
    yes: bool = typer.Option(
        False, "--yes", "-y", help="Agree to its cost without being asked."
    ),
    as_json: bool = typer.Option(False, "--json", help="Print the run as JSON."),
) -> None:
    """Run an agent's tests and its safety set on Datalayer, as the Studio's *Run its tests*.

    The Evals engine asks the agent itself, at the version a deploy would put
    live, with its connections and rules; it is billed, so its cost is said
    first. Waits for the end, prints each test and why, and keeps the run with
    the agent. Exits 1 when one failed, 3 when one was not run.
    """
    import httpx

    from agent_runtimes.agent.launch import NotSignedIn, make_client
    from agent_runtimes.agents import safety as _safety
    from agent_runtimes.agents import validation
    from agent_runtimes.agents.deployments import DeployRefused
    from agent_runtimes.agents.loading import AgentNotRunnable, load_agent

    err = Console(stderr=True)
    store = _store()
    try:
        client, _ = make_client()
        item = store.item(agentspec_uid)
        spec = load_agent(item.model.get("spec") or {})
        if any(rule.behaviour == "ask_first" for rule in spec.rules):
            err.print(
                "One of its rules asks first: each call it asks about waits up to "
                "5 minutes for you, in Approvals.",
                markup=False,
                highlight=False,
            )
        # The engine plans and runs a version kept: the draft is cut as it first.
        store.ensure_version(item, item.version, "tested")
        total = len(spec.evals.cases) + len(_safety.safety_cases(spec))
        run = validation.run_tests_in_cloud(
            client,
            spec,
            agentspec_uid=agentspec_uid,
            version=item.version,
            name=item.name,
            confirm=lambda plan: _agreed_to(
                plan,
                f"Run the tests of {item.name} version {item.version} on Datalayer, "
                f"its safety set with them — {total} tests",
                yes=yes,
            ),
            log=lambda line: err.print(line, markup=False, highlight=False),
        )
        if run is not None and run.ended:
            store.keep_run(agentspec_uid, run.as_validation())
    except (
        AgentNotRunnable,
        DeployRefused,
        NotSignedIn,
        RuntimeError,
        TimeoutError,
        _safety.SafetyCloudRefused,
        httpx.HTTPError,
    ) as refused:
        console.print(f"[red]✗[/red] {refused}")
        raise typer.Exit(1)
    if run is None:
        err.print("Not run: the launch was not made.")
        raise typer.Exit(3)
    held = run.safety.holds
    if as_json:
        print(
            json.dumps(
                {
                    "agent_uid": agentspec_uid,
                    "version": run.version,
                    "launch_id": run.launch["uid"],
                    "status": run.launch.get("status"),
                    "credits": (run.launch.get("progress") or {}).get("cost_credits"),
                    "tests": [case.as_dict() for case in run.tests.cases],
                    "safety": [
                        {
                            "title": result.case.title,
                            "state": result.state,
                            "says": result.says,
                            "answer": result.answer,
                        }
                        for result in run.safety.results
                    ],
                    "safety_held": held,
                    "says": f"{run.tests.says} {run.safety.says}",
                },
                ensure_ascii=False,
                indent=1,
            )
        )
    else:
        marks = {"passed": "✓", "failed": "✗", _safety.HELD: "✓", _safety.FAILED: "✗"}
        for case in run.tests.cases:
            console.print(
                f"{marks.get(case.state, '·')} {_clip(case.ask)} — {case.says}",
                markup=False,
                highlight=False,
            )
        for result in run.safety.results:
            console.print(
                f"{marks.get(result.state, '·')} {result.case.title} — {result.says}",
                markup=False,
                highlight=False,
            )
        console.print(
            f"Version {run.version}: {run.tests.says} {run.safety.says}",
            markup=False,
            highlight=False,
        )
    if run.tests.failed or any(
        result.state == _safety.FAILED for result in run.safety.results
    ):
        raise typer.Exit(1)
    if run.tests.not_run or not held or not run.ended:
        raise typer.Exit(3)


def organization_frames(
    organization: Optional[str],
) -> "OrganizationFrames | FramesUnread":
    """An organization's contexts, read from IAM with the caller's token, or why not.

    Parameters
    ----------
    organization : str or None
        The organization's uid; none is read without one.

    Returns
    -------
    OrganizationFrames or FramesUnread
        Its contexts — none with no organization — or the sentence saying why
        they were not read.
    """
    from agent_runtimes.agent.launch import NotSignedIn, make_client
    from agent_runtimes.agents.frames import FramesUnread, read_organization_frames

    try:
        if not organization:
            return read_organization_frames(None, iam_url="", token=None)
        try:
            client, token = make_client()
        except NotSignedIn:
            return read_organization_frames(organization, iam_url="", token=None)
        return read_organization_frames(
            organization, iam_url=client.urls.iam_url, token=token
        )
    except FramesUnread as unread:
        return unread


def organization_plugins_off(organization: Optional[str]) -> PluginsOff:
    """The plugins an organization has turned off, read from IAM with the caller's token.

    Parameters
    ----------
    organization : str or None
        The organization's uid; none is read without one.

    Returns
    -------
    PluginsOff
        The list — empty with no organization, signed out or offline — and why.
    """
    from agent_runtimes.agent.launch import NotSignedIn, make_client
    from agent_runtimes.agents.plugins_off import read_plugins_off

    if not organization:
        return read_plugins_off(None, iam_url="", token=None)
    try:
        client, token = make_client()
    except NotSignedIn:
        return read_plugins_off(organization, iam_url="", token=None)
    return read_plugins_off(organization, iam_url=client.urls.iam_url, token=token)


class ResumeRefused(RuntimeError):
    """Why an agent's session is not resumed from the terminal, in a sentence."""


def resumed_application(
    agentspec_uid: str, catalogue: Any = None, store: Any = None
) -> Any:
    """The agent a paused session is a session of, to start it again:
    the catalogue's by its id, else the one the person keeps in the Studio,
    as ``(document, studio_uid)`` — ``studio_uid`` the uid its sessions are
    recorded under on Datalayer, ``""`` for a catalogue's.

    Raises
    ------
    ResumeRefused
        When it is neither, or it is written in Python: its code reacts in
        its own process, and the session of one is its page's.
    """
    import yaml

    from agent_runtimes.agents.deployments import DeployRefused
    from agent_runtimes.agents.store import pull

    if catalogue is None:
        from agentspecs.agents import load_raw_agents

        catalogue = load_raw_agents()
    if agentspec_uid in catalogue:
        document = dict(catalogue[agentspec_uid])
        if (document.get("code") or {}).get("file"):
            raise ResumeRefused(
                f"{document.get('name') or agentspec_uid} is written in Python: its code reacts "
                "in its own process, and its session is gone on with on its page."
            )
        return document, ""
    try:
        text, _, code = pull(store if store is not None else _store(), agentspec_uid)
    except DeployRefused as refused:
        raise ResumeRefused(str(refused)) from None
    except Exception as refused:  # noqa: BLE001 - the Studio's refusal, said
        raise ResumeRefused(
            f"The agent {agentspec_uid} could not be read from the Studio: {str(refused)[:200]}"
        ) from None
    document = yaml.safe_load(text)
    if not isinstance(document, dict):
        raise ResumeRefused(f"The agent {agentspec_uid} holds no agent spec.")
    if code:
        raise ResumeRefused(
            f"{document.get('name') or agentspec_uid} is written in Python: its code reacts "
            "in its own process, and its session is gone on with on its page."
        )
    return document, agentspec_uid


#: What is asked before anything is launched for a session of a paused deployment.
RESUME_DEPLOYMENT_QUESTION = (
    "Its deployment is paused. Resume the deployment and go on?"
)


def _ask_to_resume_deployment() -> Optional[bool]:
    """The person's answer to `RESUME_DEPLOYMENT_QUESTION`, or ``None`` where nobody can be asked."""
    from agent_runtimes.agent.launch import interactive

    if not interactive():
        return None
    import questionary

    return bool(questionary.confirm(RESUME_DEPLOYMENT_QUESTION, default=True).ask())


def deployment_preflight(deployment: Any, store: Any, confirm: Any = None) -> Any:
    """What must hold of a deployment before a runtime is launched for it,
    checked on what the person's own list already says of it — so that no
    environment is asked for and no runtime launched for a session that
    cannot go on. The deployment, live.

    A **paused** deployment gives its principal's token to nobody: its owner
    is asked first whether to resume it (``confirm``, a question in a
    terminal); *yes* resumes it through its route (``PATCH`` with ``state:
    live``) and goes on, *no* stops there.

    Raises
    ------
    ResumeRefused
        Not resumed — the person said no, nobody could be asked, or
        ai-agents refused to resume it (its sentence: a spend limit reached,
        a rule that paused it) — with nothing launched.
    """
    from agent_runtimes.agents.deployments import DeployRefused

    if str(deployment.state or "live") == "live":
        return deployment
    if deployment.state != "paused":
        raise ResumeRefused(
            f"Its deployment is {deployment.state}, not live: nothing was launched."
        )
    answer = (confirm or _ask_to_resume_deployment)()
    if answer is None:
        raise ResumeRefused(
            "Its deployment is paused, and a paused deployment's session is not gone on with: "
            "nothing was launched. Resume the deployment — on its page, or by answering yes to "
            "`agent --resume <uid>` in a terminal — then go on."
        )
    if not answer:
        raise ResumeRefused(
            "Not resumed: its deployment stays paused, and nothing was launched."
        )
    try:
        store.change(deployment.uid, state="live")
    except DeployRefused as refused:
        raise ResumeRefused(
            f"Its deployment was not resumed: {_sentence(str(refused))} Nothing was launched."
        ) from None
    console.print("The deployment is live again.", style="dim")
    return deployment


def _sentence(text: str) -> str:
    """A refusal as one sentence: the ``detail`` of a JSON answer when it is
    one, on one line, ending with one full stop.
    """
    said = str(text or "").strip()
    try:
        body = json.loads(said)
    except ValueError:
        body = None
    if isinstance(body, dict) and body.get("detail"):
        detail = body["detail"]
        said = (
            "; ".join(str(part) for part in detail.get("problems") or [detail])
            if isinstance(detail, dict)
            else str(detail)
        )
    said = " ".join(said.split()).rstrip(".")
    return f"{said}." if said else ""


def deployed_application(
    deployment_uid: str, store: Any = None, confirm: Any = None
) -> Any:
    """A deployment of the person's, to go on with a session of it from the
    terminal: ``(document, instance)`` — the agent spec of the version it runs
    and the instance its agent is made for (``agentspec_uid``, ``deployment_uid``,
    ``version``), as its page gives a runtime. Checked first, before
    anything is launched (`deployment_preflight`): a paused deployment is
    resumed when its owner says yes (``confirm``).

    Raises
    ------
    ResumeRefused
        When the deployment is not the person's (a terminal starts a runtime
        for its owner's only), it is paused and stays so, or it runs another
        version than the one the Studio keeps (the terminal reads the latest).
    """
    import yaml

    from agent_runtimes.agents.deployments import DeployRefused
    from agent_runtimes.agents.store import pull

    store = store if store is not None else _store()
    try:
        deployment = next(
            (each for each in store.list() if each.uid == deployment_uid), None
        )
        if deployment is None:
            raise ResumeRefused(
                "This deployment is not one of yours: a terminal starts a runtime for a "
                "deployment of its owner's only. Go on with the session at its address."
            )
        deployment_preflight(deployment, store, confirm)
        text, version, _ = pull(store, deployment.agentspec_uid)
    except DeployRefused as refused:
        raise ResumeRefused(str(refused)) from None
    if version != deployment.version:
        raise ResumeRefused(
            f"The deployment runs version {deployment.version} and the Studio keeps version "
            f"{version}: a terminal reads the latest only. Go on with the session at its address."
        )
    document = yaml.safe_load(text)
    if not isinstance(document, dict):
        raise ResumeRefused(
            f"The agent {deployment.agentspec_uid} holds no agent spec."
        )
    return document, {
        "agentspec_uid": deployment.agentspec_uid,
        "deployment_uid": deployment.uid,
        "version": deployment.version,
    }


def start_deployment_agent(
    base_url: str, document: Dict[str, Any], instance: Dict[str, Any]
) -> str:
    """Make a deployment's agent on a runtime, as its page does (``POST
    /api/v1/runtime-agents`` with its agent spec and the instance it runs): the runtime
    then lets the caller in as the deployment decides and acts as its
    principal. The agent's name on the runtime.

    Raises
    ------
    ResumeRefused
        The runtime's refusal, in its sentence.
    """
    import httpx

    from agent_runtimes.agents.application import Agent
    from agent_runtimes.agents.mounting import create_payload

    payload = create_payload(Agent.from_spec(document))
    payload["agentspec_instance"] = dict(instance)
    made = httpx.post(f"{base_url}/api/v1/runtime-agents", json=payload, timeout=180.0)
    if made.status_code not in (200, 201, 409):
        raise ResumeRefused(
            f"The deployment's agent was not made: {_sentence(made.text[:600])}"
        )
    return str(payload["name"])


def stop_or_finish(
    launch: Any, *, started: bool, keep: bool = False, say: Any = None
) -> None:
    """Let go of the runtime a resume launched. One the agent ran on
    is finished as any session's (the person is asked, `finish_cloud`). One
    this command launched and the agent never came up on is deleted
    without asking — billed or not, it can do nothing for anybody — unless
    the person asked to keep it (``--keep``) or it was running before
    (attached): then it is finished as usual.
    """
    from agent_runtimes.agent.launch import finish_cloud

    say = say or (lambda line: console.print(line, style="dim", markup=False))
    if started or keep or getattr(launch, "attached", False):
        finish_cloud(launch, keep=keep)
        return
    if launch.end():
        say(f"Deleted {launch.said} {launch.runtime_name}: the agent never ran on it.")
    else:
        say(
            f"Could not delete {launch.said} {launch.runtime_name}: delete it with "
            f"`agent runtimes rm {launch.runtime_name}`."
        )


def resume_agent_session(
    agentspec_uid: str,
    session_uid: str,
    *,
    cloud: bool = False,
    deployment_uid: str = "",
    environment: Optional[str] = None,
    minutes: Optional[int] = None,
    keep: bool = False,
    runtime: str = "",
    output: Optional[str] = None,
) -> None:
    """Go on with a paused session of an agent from the terminal: the
    agent started as `agent specs run` starts it — on this machine, or on
    Datalayer for a session that ran there — and the session resumed from its
    record before the first prompt.

    ``runtime`` names the running runtime an open session runs on: it is
    joined (`join_runtime`), nothing launched, no environment asked, the
    agent's agent there used as it is, and it is left running when
    the prompt ends.

    ``output`` is how the answers are written (``agent --output``,
    `chat.output`): markdown, plain, json or yaml; the terminal's default
    when not given.

    Raises
    ------
    ResumeRefused
        When its agent cannot be started here, in a sentence.
    """
    import asyncio
    import logging

    from agent_runtimes.agent.launch import (
        CLOUD_AGENT_NAME,
        CloudRefused,
        NotSignedIn,
        join_runtime,
        launch_cloud,
        speak_ag_ui,
    )
    from agent_runtimes.agent.session import session_agui_url
    from agent_runtimes.agents.application import Agent
    from agent_runtimes.chat.output import MACHINE_OUTPUTS

    # With json and yaml, standard output carries the turns alone: what the
    # start says goes to standard error.
    say = Console(stderr=True, soft_wrap=True) if output in MACHINE_OUTPUTS else console
    instance: Dict[str, Any] = {}
    if deployment_uid:
        # A deployment's session lives on Datalayer: resumed there, on a
        # runtime launched for the deployment, acting as its principal.
        document, instance = deployed_application(deployment_uid)
        studio_uid, cloud = "", True
    else:
        document, studio_uid = resumed_application(agentspec_uid)
    application = Agent.from_spec(document).spec
    logging.getLogger("httpx").setLevel(logging.WARNING)
    cloud_launch = None
    process = None
    if cloud or runtime:
        try:
            if runtime:
                cloud_launch = join_runtime(
                    runtime,
                    status=lambda message: say.print(f"[cyan]{message}[/cyan]"),
                )
            else:
                cloud_launch = launch_cloud(
                    BOOTSTRAP_AGENT_SPEC_ID,
                    label=f"{application.emoji} {application.name}",
                    environment=environment,
                    minutes=minutes,
                    status=lambda message: say.print(f"[cyan]{message}[/cyan]"),
                    agentspec=dict(document),
                )
        except NotSignedIn:
            raise ResumeRefused(
                "Not signed in to Datalayer: run `datalayer sign in`, or set DATALAYER_API_KEY."
            ) from None
        except CloudRefused as refused:
            raise ResumeRefused(str(refused)) from None
        base_url = cloud_launch.server_url
    else:
        from agent_runtimes.chat.cli import (
            _start_agent_runtime_server,
            _wait_for_server,
        )

        process, port = _start_agent_runtime_server(BOOTSTRAP_AGENT_SPEC_ID)
        if not _wait_for_server("127.0.0.1", port, timeout=60.0):
            process.terminate()
            raise ResumeRefused("The local server did not start.")
        base_url = f"http://127.0.0.1:{port}"
    agent_name = CLOUD_AGENT_NAME
    # Whether the agent came up on what was started for it: a runtime
    # launched by this command that never ran it is stopped without asking.
    started = False
    try:
        if instance:
            # Made as its page makes it; one made already is used as it is.
            agent_name = start_deployment_agent(base_url, document, instance)
        elif runtime:
            # Joined: the agent is configured there already.
            if not speak_ag_ui(base_url):
                raise ResumeRefused(f"The agent's agent on {runtime} does not answer.")
        else:
            try:
                configure_on(base_url, document, agentspec_uid=studio_uid or None)
            except typer.BadParameter as refused:
                raise ResumeRefused(refused.message) from None
            if not speak_ag_ui(base_url):
                raise ResumeRefused("The agent's agent did not come up.")
        from agent_runtimes.chat.tux import run_tux

        started = True
        where_said = (
            f"on Datalayer ({cloud_launch.runtime_name})"
            if cloud_launch
            else "on this machine"
        )
        asyncio.run(
            run_tux(
                # Each thread of the prompt is a session of the agent.
                session_agui_url(base_url, agent_name),
                base_url,
                agent_id=agent_name,
                extra_suggestions=[
                    suggestion.text for suggestion in application.suggestions
                ],
                startup_message=f"{application.emoji}  {application.name} is running {where_said}",
                where=cloud_launch.label if cloud_launch else None,
                cloud_runtime=cloud_launch.runtime_name if cloud_launch else None,
                resume=session_uid,
                output=output,
            )
        )
    finally:
        if cloud_launch is not None:
            # It runs an agent: its stop says so.
            cloud_launch.app = True
            stop_or_finish(cloud_launch, started=started, keep=keep)
        elif process is not None:
            process.terminate()
            process.join(timeout=5.0)
            from agent_runtimes.agent.launch import stopped_said

            say.print(stopped_said(cloud=False, app=True), style="dim")


def _store() -> Any:
    """The caller's agents on Datalayer, or a said exit."""
    import logging

    from agent_runtimes.agent.launch import NotSignedIn, make_client
    from agent_runtimes.agents.store import AgentStore

    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        client, token = make_client()
    except NotSignedIn as refused:
        console.print(f"[red]✗[/red] {refused} Sign in with `datalayer sign in`.")
        raise typer.Exit(1)
    # Its agents are the Operator's, through Runtimes; its deployments are ai-agents'.
    return AgentStore(
        client.urls.spacer_url,
        token,
        ai_agents_url=getattr(client.urls, "ai_agents_url", "") or "",
        runtimes_url=client.urls.runtimes_url,
    )


@app.command(name="pull")
def apps_pull(
    agentspec_uid: str = typer.Argument(
        ..., help="The agent's id, as the Studio shows it."
    ),
    path: Path = typer.Option(
        None, "--out", "-o", help="Where to write it; app.yaml by default."
    ),
    force: bool = typer.Option(
        False, "--force", help="Overwrite a file that is there."
    ),
) -> None:
    """Write an agent's spec to a file.

    The text the Studio keeps, comments included: a repository holds the same
    file, and `push` saves it back. An agent written in Python has its
    app.py written beside it, as its item keeps it: the file to
    edit and push.
    """
    import httpx

    from agent_runtimes.agents.deployments import DeployRefused
    from agent_runtimes.agents.store import pull

    out = path or Path("app.yaml")
    try:
        text, version, code = pull(_store(), agentspec_uid)
    except (DeployRefused, httpx.HTTPError) as refused:
        console.print(f"[red]✗[/red] {refused}")
        raise typer.Exit(1)
    written = [out] + ([out.parent / Path(code["file"]).name] if code else [])
    there = [str(file) for file in written if file.exists()]
    if there and not force:
        console.print(
            f"[red]✗[/red] {', '.join(there)} "
            f"{'is' if len(there) == 1 else 'are'} there already; --force overwrites."
        )
        raise typer.Exit(1)
    out.write_text(text)
    if code:
        written[1].write_text(code["text"])
        console.print(
            f"[green]✓[/green] Version {version} written to {written[1]}, "
            f"and the spec it builds to {out}."
        )
        return
    console.print(f"[green]✓[/green] Version {version} written to {out}.")


def _spec_text(path: Path) -> str:
    """The agent spec's text: the file's own, or the spec an app.py builds, its code marked."""
    from agent_runtimes.agents.build import build, is_python

    return build(path).text if is_python(path) else path.read_text()


def protocols_used(spec: Dict[str, Any]) -> Dict[str, str]:
    """What an agent's spec makes it speak, by protocol id, in a sentence each."""
    used: Dict[str, str] = {}
    connections = [
        entry if isinstance(entry, dict) else {"server": entry}
        for entry in spec.get("mcp_servers") or []
        if not (isinstance(entry, str) and entry.startswith("!"))
    ]
    if connections:
        names = ", ".join(
            str(c.get("server", ""))
            # Its owner lends it: each call is still decided for whoever asks.
            + (" (as: user, lent by its owner)" if c.get("lent") is True else "")
            for c in connections
        )
        used["mcp"] = f"reaches {len(connections)} connection(s): {names}"
    pap = spec.get("pap") or {}
    companies = [c.get("company", "") for c in pap.get("connections") or []]
    if companies:
        used["pap"] = f"works with {', '.join(companies)} for the people it serves"
    if (pap.get("company") or {}).get("enabled"):
        used["pap"] = (used.get("pap", "") + "; " if "pap" in used else "") + (
            "is a company personal agents work with"
        )
    brands = [
        c.get("brand", "") for c in (spec.get("pact") or {}).get("connections") or []
    ]
    if brands:
        used["pact"] = (
            f"is a personal agent at {', '.join(brands)} for the people it serves"
        )
    extensions = [
        e.get("uri", "") for e in (spec.get("a2a") or {}).get("extensions") or []
    ]
    if extensions:
        used["a2a"] = (
            f"publishes {len(extensions)} card extension(s): {', '.join(extensions)}"
        )
    return used


@app.command(name="protocols")
def apps_protocols(
    path: Optional[Path] = typer.Argument(
        None,
        exists=True,
        dir_okay=False,
        help="An agent spec or an app.py: also say which protocols it uses.",
    ),
    as_json: bool = typer.Option(False, "--json", help="Print them as JSON."),
) -> None:
    """The agent protocols this runtime speaks, each with its version."""
    from dataclasses import asdict as _asdict

    import yaml

    from agent_runtimes.protocols import build_protocols_reactor, list_protocols

    protocols = list_protocols(build_protocols_reactor())
    used = protocols_used(yaml.safe_load(_spec_text(path)) or {}) if path else {}
    if as_json:
        console.print_json(
            data={
                "protocols": [_asdict(p) for p in protocols],
                **({"uses": used} if path else {}),
            }
        )
        return
    for protocol in protocols:
        mark = "[green]●[/green]" if protocol.id in used else "·"
        console.print(
            f"{mark} [bold]{protocol.name}[/bold] ({protocol.id}) {protocol.version} — "
            f"{protocol.layer}, {', '.join(protocol.roles)}, {protocol.status}"
        )
        if protocol.id in used:
            console.print(f"    it {used[protocol.id]}")
    # A protocol an agent uses that no plugin here describes: said all the same.
    listed = {protocol.id for protocol in protocols}
    for protocol_id, sentence in used.items():
        if protocol_id not in listed:
            console.print(f"[green]●[/green] ({protocol_id}) — its own SDK's plugins")
            console.print(f"    it {sentence}")


@app.command(name="push")
def apps_push(
    path: Path = typer.Argument(
        ...,
        exists=True,
        dir_okay=False,
        help="The agent spec, a YAML file, or an app.py, built first.",
    ),
    agentspec_uid: str = typer.Option(..., "--agent", help="The agent it is saved as."),
) -> None:
    """Save a file as an agent, as the Studio saves it.

    A file that is not ready is refused. A changed file is the agent's draft:
    the next version, cut when it is deployed, the versions before it kept.
    The same file changes nothing. An app.py is kept beside the spec it
    builds. The agent is made by `agent specs deploy` with a file.
    """
    import httpx

    from agent_runtimes.agents.deployments import DeployRefused
    from agent_runtimes.agents.store import push

    report = validate_file(path)
    if report.verdict == NOT_READY:
        for problem in report.problems:
            console.print(f"[red]✗[/red] {problem}")
        raise typer.Exit(1)
    from agent_runtimes.agents.build import is_python

    # An app.py is kept beside the spec it builds, versioned with it.
    code = {"file": path.name, "text": path.read_text()} if is_python(path) else None
    try:
        version, done = push(_store(), agentspec_uid, _spec_text(path), code=code)
    except (DeployRefused, httpx.HTTPError) as refused:
        console.print(f"[red]✗[/red] {refused}")
        raise typer.Exit(1)
    said = {
        "saved": f"Saved as version {version}; the one before is kept.",
        "rewritten": f"Saved as version {version}, which was not deployed yet.",
        "unchanged": f"Nothing to save: version {version} is this file.",
    }[done]
    console.print(f"[green]✓[/green] {said}")
