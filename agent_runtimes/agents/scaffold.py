# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A new agent's folder: what ``agent agentspecs init`` writes.

A folder named by the agent's id, holding its agent spec, ``app.yaml``,
and — written in Python — the ``app.py`` that is its source, the spec beside
it built from it (`agent agentspecs build`), so the two agree from the start:

- **blank**: a chat or a widget, its agent the one a blank agent starts
  with in the Studio (``conversationalist``) — written in Python, the blank
  agent this process builds (``blank``); a worker or a decision says more
  than a name (what starts its work, what it decides), so it starts from an
  example;
- **from an example** of the catalogue (``--from support-desk``): its spec,
  and its ``app.py`` when it was written in Python, under the new id. With
  ``python``, an example written as a spec gets an ``app.py`` holding that spec,
  ready for code.

Beside them, ``tests/test_app.py``: what the folder's CI runs with
``pytest`` — the spec passes the instant checks, each of its
test conversations says what it is asked and what it should do, and, written
in Python, the ``app.py`` still builds the spec committed beside it.
Its test conversations themselves are asked of a model by a validation run,
on the Validate tab once the agent is pushed.

Every folder written is checked as `agent agentspecs validate` checks a file: a
scaffold that would not validate is refused, never written.
"""

from __future__ import annotations

import json
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

import yaml
from agentspecs.agents import ui_for

from agent_runtimes.agents.application import Agent
from agent_runtimes.agents.build import build
from agent_runtimes.agents.loading import AgentNotRunnable

#: The agentspec a blank agent starts with, as in the Studio.
BLANK_AGENT = "conversationalist:0.0.1"

#: The agentspec a blank ``app.py`` starts with: a model and
#: nothing else — no prompt of its own over the agent's instructions,
#: nothing only a runtime brings — so an `AgentspecHost` builds it in this process
#: as a runtime does.
BLANK_PYTHON_AGENT = "blank:0.0.1"

#: The kinds a blank agent can be: the others say more than a name.
BLANK_KINDS = ("chat", "widget")

SPEC_FILE = "app.yaml"
PYTHON_FILE = "app.py"
TESTS_FILE = "tests/test_app.py"

_TOP_ID = re.compile(r"^id: (?P<id>\S+)$", re.MULTILINE)


class InitRefused(ValueError):
    """Why a folder was not written, in a sentence."""


@dataclass(frozen=True)
class Scaffold:
    """What `init` wrote."""

    folder: Path
    files: List[str]
    example: Optional[str] = None


def catalogue() -> Path:
    """The folder of agentspecs' agent examples."""
    from agentspecs import agents as module

    return Path(module.__file__).parent


def examples() -> List[str]:
    """The ids of the catalogue's examples, sorted: every agent whose spec says
    its id once, so that it can start an agent under another.
    """
    return sorted(
        path.stem
        for path in catalogue().glob("*.yaml")
        if len(_TOP_ID.findall(path.read_text())) == 1
        and path.read_text().count(f"\nid: {path.stem}\n") == 1
    )


def spec_problems(path: Path) -> List[str]:
    """What the schema and the catalogue refuse in an agent spec file, as `validate` says it."""
    from agentspecs import agents as module

    try:
        return list(
            module.agent_problems(
                module.resolve_agent(
                    module.parse_agent(yaml.safe_load(path.read_text()))
                )
            )
        )
    except module.AgentError as error:
        return [str(error)]


def _blank_python(app_id: str, kind: str) -> str:
    """The ``app.py`` of a blank agent: its agent answers each message."""
    return f'''"""{app_id}: an agent written in Python.

Written by `agent agentspecs init`. This file is the agent's source:

    agent agentspecs run app.py --watch            # here, rebuilt on every change
    agent agentspecs build app.py --out app.yaml   # its agent spec, after a change
    agent agentspecs validate app.py               # the instant checks
"""

from agent_runtimes.agents import Agent, Session

app = Agent(
    id="{app_id}",
    kind="{kind}",
    extends="{BLANK_PYTHON_AGENT}",
    # Its interface: the Reactor plugins of agentspecs/ui its kind is drawn with.
    ui={json.dumps(ui_for(kind))},
)
app.suggestion("Hello! What can you do?", "Say hello")


@app.message
async def reply(session: Session, text: str) -> None:
    async with session.step("Answering", kind="model", input=text) as step:
        answer = await session.agent.run(text)
        step.output = answer.text
    await session.send(answer.text)
'''


def _python_of_spec(
    text: str, app_id: str, example: str, *, by: str = "agent agentspecs init"
) -> str:
    """An ``app.py`` holding a spec — an example's, or one ejected — ready for code."""
    origin = (
        f"the `{example}` example"
        if by == "agent agentspecs init"
        else f"`{example}`, its spec until then"
    )
    if '"""' in text or "\\" in text:
        raise InitRefused(
            f"{origin[0].upper()}{origin[1:]} cannot be held in an app.py as it is written."
        )
    return f'''"""{app_id}: an agent written in Python.

Written by `{by}` from {origin}, written as a spec:
its spec is held below, ready for code; with no reaction of its own, its agent
answers. This file is the agent's source:

    agent agentspecs run app.py --watch            # here, rebuilt on every change
    agent agentspecs build app.py --out app.yaml   # its agent spec, after a change
    agent agentspecs validate app.py               # the instant checks
"""

import yaml

from agent_runtimes.agents import Agent

SPEC = """\\
{text}"""

app = Agent.from_spec(yaml.safe_load(SPEC))
'''


def _tests(app_id: str, python: bool) -> str:
    """The folder's ``tests/test_app.py``: what its CI runs with ``pytest``."""
    built = (
        f'''

def test_app_py_builds_the_spec_committed_beside_it() -> None:
    # The app.py is the source: after a change, `agent agentspecs build app.py --out app.yaml`.
    assert build(FOLDER / "{PYTHON_FILE}").text == SPEC.read_text()
'''
        if python
        else ""
    )
    imports = "\nfrom agent_runtimes.agents.build import build\n" if python else ""
    return f'''"""{app_id}: the checks its CI runs, `pytest tests` (written by `agent agentspecs init`).

The instant checks of its spec, and that each of its test conversations says
what it is asked and what it should do. The conversations themselves are
asked of a model by a validation run: `agent agentspecs push {SPEC_FILE}`, then
*Run its tests* on its Validate tab. The safety set every agent
answers: `agent agentspecs validate {SPEC_FILE} --safety --local`.
"""

from pathlib import Path

import yaml
from agentspecs.agents import agent_problems, parse_agent, resolve_agent
{imports}
FOLDER = Path(__file__).resolve().parent.parent
SPEC = FOLDER / "{SPEC_FILE}"


def test_the_spec_passes_the_instant_checks() -> None:
    assert agent_problems(resolve_agent(parse_agent(yaml.safe_load(SPEC.read_text())))) == []


def test_each_test_conversation_says_what_it_is_asked_and_what_it_should_do() -> None:
    for case in parse_agent(yaml.safe_load(SPEC.read_text())).evals.cases:
        assert case.ask.strip() and case.expect.strip(), case
{built}'''


def _with_tests(folder: Path, app_id: str, files: List[str]) -> List[str]:
    """The files written, and the folder's tests beside them."""
    (folder / TESTS_FILE).parent.mkdir()
    (folder / TESTS_FILE).write_text(_tests(app_id, PYTHON_FILE in files))
    return [*files, TESTS_FILE]


def _renamed(text: str, old: str, new: str, said: str) -> str:
    """The text with the example's id, said once as ``said`` says it, renamed."""
    renamed, count = re.subn(re.escape(said.format(old)), said.format(new), text)
    if count != 1:
        raise InitRefused(
            f"The `{old}` example does not say its id once; it cannot be renamed."
        )
    return renamed


def _write_python(folder: Path, source: str) -> List[str]:
    """Write an ``app.py`` and the agent spec it builds beside it."""
    (folder / PYTHON_FILE).write_text(source)
    built = build(folder / PYTHON_FILE)
    (folder / SPEC_FILE).write_text(built.text)
    return [PYTHON_FILE, SPEC_FILE]


def _blank(folder: Path, app_id: str, kind: str, python: bool) -> List[str]:
    """Write a blank chat or widget; refuse a kind that says more than a name."""
    if kind not in BLANK_KINDS:
        raise InitRefused(
            f"A {kind} says more than a name — "
            + (
                "what starts its work and its goal"
                if kind == "worker"
                else "what it decides"
            )
            + ": start from an example with --from."
        )
    if python:
        return _write_python(folder, _blank_python(app_id, kind))
    application = Agent(id=app_id, kind=kind, extends=BLANK_AGENT, ui=ui_for(kind))
    application.suggestion("Hello! What can you do?", "Say hello")
    body = yaml.safe_dump(
        application.document,
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=False,
    )
    (folder / SPEC_FILE).write_text(
        "# Written by `agent agentspecs init`: its agent spec, reviewed like code.\n"
        + body
    )
    return [SPEC_FILE]


def _from_example(folder: Path, app_id: str, example: str, python: bool) -> List[str]:
    """Write an example of the catalogue under the new id."""
    if example not in examples():
        raise InitRefused(
            f"There is no example `{example}`; the examples are "
            + ", ".join(examples())
            + "."
        )
    spec = catalogue() / f"{example}.yaml"
    code = catalogue() / example / PYTHON_FILE
    if code.is_file():
        return _write_python(
            folder, _renamed(code.read_text(), example, app_id, '"id": "{}"')
        )
    text = _renamed(spec.read_text(), example, app_id, "\nid: {}\n")
    if python:
        return _write_python(folder, _python_of_spec(text, app_id, example))
    (folder / SPEC_FILE).write_text(
        f"# Written by `agent agentspecs init` from the `{example}` example.\n" + text
    )
    return [SPEC_FILE]


#: What ejecting does, said before it is done.
EJECT_SAID = (
    "Ejecting is one way: {file} becomes the source of {name}. From then on "
    "its spec is built from the file — push the file, not the spec — and "
    "the Studio shows its code in the Python tab, what the code decides "
    "locked on the Canvas. Its versions so far are kept."
)


def eject(spec_path: Path, out: Optional[Path] = None, *, force: bool = False) -> Path:
    """Write an agent built by spec or on the Canvas as an ``app.py``.

    The file holds the spec and builds it again, the same: checked before it
    is written, and refused otherwise.

    Parameters
    ----------
    spec_path : Path
        The agent's agent spec (``agent agentspecs pull`` writes it).
    out : Path, optional
        The file written; ``app.py`` beside the spec when unsaid.
    force : bool
        Overwrite a file that is there.

    Returns
    -------
    Path
        The file written.

    Raises
    ------
    InitRefused
        For a file that is not an agent's spec, one that does not
        validate, a file there already, or a spec the file would not build
        the same.
    """
    text = spec_path.read_text()
    loaded = yaml.safe_load(text)
    if not isinstance(loaded, dict) or not isinstance(loaded.get("id"), str):
        raise InitRefused(f"{spec_path} is not an agent's spec.")
    problems = spec_problems(spec_path)
    if problems:
        raise InitRefused(" ".join(problems))
    target = out or spec_path.with_name(PYTHON_FILE)
    if target.exists() and not force:
        raise InitRefused(f"{target} is there already; --force overwrites it.")
    source = _python_of_spec(
        text, loaded["id"], spec_path.name, by="agent agentspecs eject"
    )
    with tempfile.TemporaryDirectory() as scratch:
        staged = Path(scratch) / target.name
        staged.write_text(source)
        try:
            built = build(staged)
        except AgentNotRunnable as refused:
            raise InitRefused(" ".join(refused.problems)) from None
    if built.document != loaded:
        raise InitRefused(
            f"The app.py written from {spec_path} would not build the same spec: "
            "nothing was written."
        )
    target.write_text(source)
    return target


@dataclass(frozen=True)
class Ejected:
    """An agent ejected where no file is kept: its text."""

    code: str
    """The ``app.py`` that holds its spec, ready for code."""

    spec: str
    """The agent spec that file builds, as `agent agentspecs build` writes it."""


def eject_text(spec: str) -> Ejected:
    """`eject`, on an agent spec's text rather than a file: what the Studio asks.

    The spec is written in a scratch folder and ejected there, checked as
    `eject` checks it; nothing is kept on this machine.

    Parameters
    ----------
    spec : str
        The agent's agent spec, as YAML.

    Returns
    -------
    Ejected
        Its ``app.py``, and the spec that file builds.

    Raises
    ------
    InitRefused
        As `eject` refuses.
    """
    with tempfile.TemporaryDirectory() as scratch:
        spec_path = Path(scratch) / SPEC_FILE
        spec_path.write_text(spec)
        code = eject(spec_path)
        built = build(code)
        return Ejected(code=code.read_text(), spec=built.text)


def init(
    app_id: str,
    where: Path,
    *,
    kind: str = "chat",
    example: Optional[str] = None,
    python: bool = False,
) -> Scaffold:
    """Write a new agent's folder, ``where / app_id``.

    Parameters
    ----------
    app_id : str
        The agent's id, and its folder's name.
    where : Path
        The folder it is written in.
    kind : str
        A blank agent's kind: ``chat`` or ``widget``.
    example : str or None
        The example of the catalogue it starts from.
    python : bool
        Written in Python: an ``app.py`` beside its spec.

    Returns
    -------
    Scaffold
        The folder and the files written.

    Raises
    ------
    InitRefused
        When the folder is there, the kind needs an example, the example is
        not known, or what would be written does not validate.
    """
    folder = where / app_id
    if folder.exists():
        raise InitRefused(f"{folder} is there already: init writes a new folder.")
    with tempfile.TemporaryDirectory() as scratch:
        staged = Path(scratch) / app_id
        staged.mkdir()
        try:
            files = (
                _from_example(staged, app_id, example, python)
                if example
                else _blank(staged, app_id, kind, python)
            )
        except AgentNotRunnable as refused:
            raise InitRefused(" ".join(refused.problems)) from None
        files = _with_tests(staged, app_id, files)
        problems = spec_problems(staged / SPEC_FILE)
        if problems:
            raise InitRefused(" ".join(problems))
        shutil.copytree(staged, folder)
    return Scaffold(folder, files, example)
