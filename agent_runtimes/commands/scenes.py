# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Scenes: `agent scenes …`.

A scene is a scene spec (`agentspecs.scenes`, ``agent.scene/v1``): a team
staged — its cast with their personas, its setting, its script of beats,
and its rehearsal, the shape each beat's transcript must take.

- ``agent scenes ls`` lists the catalogue: each scene's face and name, its
  members (where each runs, what it reaches), what it needs set up, and
  whether it is *Live*: its last rehearsal on Datalayer passed
  (`agentspecs.scenes.scene_played`, the file `<id>/rehearsal.json` beside
  the specs); one that did not says so.
- ``agent scenes rehearse <scene>`` plays each beat's cue through the scene —
  the entry's agent run the way `agent specs run` runs one, in this
  process (a member the scene puts in the browser played as the browser
  plays it), or with ``--cloud`` every member on a runtime served over A2A
  on a cloud runtime of its own, launched for its agent so that it is
  given the secrets its connections declare, or at an address
  it is already served at (``--address member=URL``, or the variable the
  scene's ``deployment.addresses`` names: a deployment's stable address, a
  runtime kept with ``--keep``), asked with a key granted to its route
  (``--key``), or, a public deployment's address given no key, as a visitor
  without an account, as the home page plays it (a visitor's token
  ai-inference mints, which spends that visitor's daily turns; the verdict
  says *played as a visitor*) — reads the transcript from what happened and compares it to
  the beat's expected lines, words and time. Each beat is **passed**,
  **failed** with what differed, or **not run** with why, in the Validate
  tab's words; the exit code is `agent specs validate`'s (1 when a beat failed,
  3 when one was not run). A member whose setup is incomplete, or whose
  runtime Datalayer refused or did not set up, makes the beats that need it
  *not run* with that sentence; nothing crashes. A scene with a recording
  and no live run says its recording stands. What a rehearsal on Datalayer
  found is kept as the catalogue scene's last (`write_played`), which is what
  *Live* reads — never a local run's, never a scene file's.
- ``agent scenes rehearse … --transcript run.json`` also writes what the
  rehearsal played as the transcript JSON a stage exports (version 1), with
  its beats and its verdict; ``agent scenes record <scene> --from run.json``
  keeps such a transcript, of a rehearsal that passed every beat, as the
  scene's recording beside the specs (``<id>/recording.json``) and names it
  in the scene's YAML (``rehearsal.recording``): what a stage plays, at its
  recorded pace, when the scene cannot play live.
- ``agent scenes from-benchmark <evalset.json>`` makes a scene of each case
  of a benchmark with people (``metadata.personas``), and with ``--stage``
  the Stage that puts one on stage (`agent_runtimes.agent.scenes.benchmark`).
  A scene with people is rehearsed whole, each person in their own name: on
  this machine with agent-shield's tool rules deciding each call, with
  ``--cloud`` at the entry's deployment with each person's key
  (``--persona-key id=KEY``), a held call settled by the person who may
  (`agent_runtimes.agent.scenes.personas`).
- ``agent scenes build scene.py`` writes the scene spec a scene written in
  Python amounts to (``agent.scene``, ``agent.stage``), and
  ``agent scenes push`` keeps a scene in the person's Space as the Studio keeps
  one; ``rehearse`` takes a ``scene.py`` as it takes a YAML file.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import typer
from rich.console import Console

app = typer.Typer(
    name="scenes",
    help="List the catalogue's scenes, show one, and rehearse it.",
    invoke_without_command=True,
    pretty_exceptions_show_locals=False,
)

console = Console(soft_wrap=True)
logger = logging.getLogger(__name__)

HERE = "on this machine"
CLOUD = "on Datalayer"

_MARKS = {"passed": "[green]✓[/green]", "failed": "[red]✗[/red]", "not_run": "·"}


def _require_scenes() -> Any:
    from agentspecs import scenes as module

    return module


def written_scene_of(path: Path) -> Any:
    """The scene a ``scene.py`` writes; refused in a sentence."""
    from agent_runtimes.agent.scenes.written import load_scene_file

    if not path.is_file():
        raise typer.BadParameter(f"{path} is not a file.")
    try:
        return load_scene_file(path)
    except Exception as error:  # noqa: BLE001 - the developer's file, said in a sentence
        raise typer.BadParameter(
            f"{path.name} does not load: {type(error).__name__}: {error}"
        ) from None


def spec_of_written(path: Path) -> Any:
    """The scene spec a ``scene.py`` amounts to, checked by agentspecs; refused in its sentences."""
    from agent_runtimes.agent.scenes.written import SceneNotPlayable

    written = written_scene_of(path)
    try:
        return written.spec
    except SceneNotPlayable as refused:
        raise typer.BadParameter(
            f"{path.name} is not a scene: " + " ".join(refused.problems)
        ) from None


def scene_of(name: str) -> Any:
    """A scene by its id in the catalogue, or from a file.

    The file is YAML, or a ``scene.py`` written in Python;
    refused in a sentence.
    """
    module = _require_scenes()
    path = Path(name)
    if path.suffix == ".py":
        return spec_of_written(path)
    if path.suffix in (".yaml", ".yml") or path.exists():
        if not path.exists():
            raise typer.BadParameter(f"{name} is not a file.")
        try:
            return module.load_scene(path)
        except Exception as error:  # noqa: BLE001 - said in sentences
            raise typer.BadParameter(f"{name} is not a scene: {error}") from None
    scene = module.get_scene(name)
    if scene is None:
        known = ", ".join(sorted(module.SCENE_CATALOGUE))
        raise typer.BadParameter(
            f"No scene {name!r} in the catalogue; the scenes are {known}."
        )
    return scene


def played_of(scene: Any) -> Any:
    """What the scene's last rehearsal on Datalayer found, or None."""
    module = _require_scenes()
    read = getattr(module, "scene_played", None)
    if read is None:
        return None
    try:
        return read(scene.id)
    except Exception as refused:  # noqa: BLE001 - a result that cannot be read is not a pass
        logger.warning("The last rehearsal of %s is not read: %s", scene.id, refused)
        return None


def verified_state(scene: Any) -> str:
    """What the scene's rehearsal says: *Live*, *Not Live*, *Recorded*, or *Not verified yet*.

    *Live* is read from the last rehearsal played on Datalayer (`played_of`),
    not from a sentence written by hand; one that did not pass is *Not Live*.
    Without one, what the scene's `verified` says: *Live* when a person says
    it was tried live, *Recorded* when a recording stands.
    """
    played = played_of(scene)
    if played is not None:
        return "Live" if played.passed else "Not Live"
    verified = scene.rehearsal.verified
    if verified.unverified:
        return "Not verified yet"
    if verified.live:
        return "Live"
    if verified.recorded or scene.rehearsal.recording is not None:
        return "Recorded"
    return "Not verified yet"


def played_says(played: Any) -> str:
    """The last rehearsal in one line: when, where, and its verdict."""
    day = str(played.at)[:10]
    return f"Rehearsed {played.where} on {day}: {played.says}"


def keep_played(module: Any, scene: Any, verdict: Any) -> Optional[Any]:
    """Keep a verdict as the scene's last rehearsal beside the specs; where it went, or None.

    None when the installed agentspecs keeps no rehearsal (before 0.0.67),
    or when the file cannot be written: said in the log, never a crash.
    """
    from agent_runtimes._version import __version__

    write = getattr(module, "write_played", None)
    played_type = getattr(module, "ScenePlayed", None)
    if write is None or played_type is None:
        return None
    played = played_type(
        at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        where=verdict.where,
        passed=bool(verdict.live),
        says=verdict.says,
        beats=[
            {
                "beat": beat.beat,
                "state": beat.state,
                "says": beat.says,
                "seconds": float(beat.seconds or 0.0),
            }
            for beat in verdict.beats
        ],
        runtime=__version__,
    )
    try:
        return write(scene.id, played)
    except PermissionError:
        # An installed catalogue is read-only: a job's rehearsal is kept where it publishes it.
        logger.info(
            "The rehearsal of %s is not kept beside its scene: the catalogue is read-only here.",
            scene.id,
        )
        return None
    except OSError as refused:
        logger.warning("The rehearsal of %s was not kept: %s", scene.id, refused)
        return None


def member_lines(scene: Any) -> List[str]:
    """Each member in a line: its face and name, where it runs, whom it asks, what it reaches."""
    from agentspecs.agents import AGENT_CATALOGUE, resolve_agent

    shown = {system.id: system.name for system in scene.setting.systems}
    lines: List[str] = []
    for member in scene.cast_of():
        app_id = member.agent.split(":")[0] if member.agent else ""
        written = AGENT_CATALOGUE.get(app_id) if app_id else None
        application = resolve_agent(written) if written is not None else None
        reaches = [
            shown.get(connection.server.split(":")[0])
            or connection.server.split(":")[0]
            for connection in (
                application.mcp_servers if application is not None else []
            )
        ]
        where = (
            "on a runtime"
            if member.runs_in and member.runs_in.value == "runtime"
            else "in the browser"
        )
        asks = [link.member for link in member.talks_to]
        said = f"{member.persona.face + ' ' if member.persona.face else ''}{member.persona.name or member.member} {where}"
        if asks:
            said += " → " + ", ".join(asks)
        if reaches:
            said += "; " + ", ".join(reaches) + " via MCP"
        lines.append(said)
    return lines


@app.callback()
def scenes_callback(ctx: typer.Context) -> None:
    if ctx.invoked_subcommand is None:
        typer.echo(ctx.get_help())


@app.command(name="ls")
def scenes_ls(
    as_json: bool = typer.Option(False, "--json", help="Print the catalogue as JSON."),
) -> None:
    """The scenes of the catalogue: faces, members, setup, and whether each is Live."""
    module = _require_scenes()
    # The teams staged live: a scripted scene is played as written on its page.
    scenes = [
        scene
        for scene in module.list_scenes()
        if getattr(scene.kind, "value", scene.kind) != "scripted"
    ]
    if as_json:
        typer.echo(
            json.dumps(
                [
                    {
                        "id": scene.id,
                        "name": scene.name,
                        "emoji": scene.emoji,
                        "description": scene.description,
                        "entry": scene.entry_of(),
                        "members": member_lines(scene),
                        "setup": module.scene_setup(scene),
                        "state": verified_state(scene),
                        "played": (
                            played_of(scene).model_dump(mode="json")
                            if played_of(scene) is not None
                            else None
                        ),
                        "beats": [beat.id for beat in scene.script],
                        "recording": scene.rehearsal.recording.path
                        if scene.rehearsal.recording
                        else "",
                    }
                    for scene in scenes
                ],
                indent=2,
                ensure_ascii=False,
            )
        )
        return
    for scene in scenes:
        state = verified_state(scene)
        colour = {"Live": "green", "Recorded": "yellow"}.get(state, "yellow")
        console.print(
            f"{scene.emoji}  [bold]{scene.name}[/bold] ({scene.id})  [{colour}]{state}[/{colour}]",
            highlight=False,
        )
        if scene.description:
            console.print(f"   {scene.description}", highlight=False)
        for line in member_lines(scene):
            console.print(f"   {line}", highlight=False)
        beats = ", ".join(beat.id for beat in scene.script)
        console.print(f"   Beats: {beats or 'none'}", highlight=False)
        played = played_of(scene)
        if played is not None:
            console.print(f"   {played_says(played)}", highlight=False)
        for sentence in module.scene_setup(scene):
            console.print(f"   · To set up: {sentence}", highlight=False)


def _keys_of(keys: List[str], members: List[Any]) -> Dict[str, str]:
    """``--key member=KEY``, and ``DATALAYER_SCENE_KEY_<MEMBER>`` from the environment."""
    given: Dict[str, str] = {}
    for member in members:
        variable = "DATALAYER_SCENE_KEY_" + member.id.upper().replace("-", "_")
        if os.environ.get(variable):
            given[member.id] = os.environ[variable]
    for item in keys:
        if "=" not in item:
            raise typer.BadParameter(f"--key takes member=KEY, not {item!r}.")
        member_id, key = item.split("=", 1)
        given[member_id.strip()] = key.strip()
    return given


def _addresses_of(addresses: List[str], scene: Any) -> Dict[str, str]:
    """Where a member is already served over A2A: ``--address member=URL``, else the scene's variable.

    The scene's ``deployment.addresses`` names, for each member on a runtime,
    the variable its address is read from (``DATALAYER_DEMO_TEAM_ACCOUNTING_A2A_URL``):
    a deployment's stable address, or a runtime kept with ``--keep``. A member
    at an address is asked there and no runtime is launched for it.
    """
    given: Dict[str, str] = {}
    for member_id, variable in (scene.deployment.addresses or {}).items():
        if os.environ.get(variable):
            given[member_id] = os.environ[variable].strip()
    for item in addresses:
        if "=" not in item:
            raise typer.BadParameter(f"--address takes member=URL, not {item!r}.")
        member_id, url = item.split("=", 1)
        given[member_id.strip()] = url.strip()
    return given


def stage_here(scene: Any, *, agent: Optional[Callable[[Any], Any]] = None) -> Any:
    """The scene's stage in this process: every member played here, or saying why it cannot be.

    A scene with ``personas`` is played on this machine with no network
    (`LocalDesk`): each person in their own name, each call decided by
    agent-shield's tool rules over the scene's ``setting.policy``.
    """
    from agent_runtimes.agent.scenes.stage import Stage, members_of, refused_here

    if getattr(scene, "personas", None):
        from agent_runtimes.agent.scenes.personas import LocalDesk, PersonaStage

        return PersonaStage(scene, LocalDesk(scene))
    members, entry = members_of(scene)
    for member in members:
        if not member.reason:
            member.reason = refused_here(member, agent)
    return Stage(members, entry, agent=agent)


def stage_in_cloud(
    scene: Any,
    *,
    keys: Dict[str, str],
    environment: Optional[str],
    minutes: Optional[int],
    status: Callable[[str], None],
    addresses: Optional[Dict[str, str]] = None,
) -> Tuple[Any, List[Any]]:
    """The scene's stage with every runtime member served over A2A on a cloud runtime of its own.

    A member on a runtime is launched for its agent (``agentspec``), so
    that the runtime is given the secrets its connections declare and no
    other, then configured with it and served over A2A. One at an
    ``addresses`` entry is asked there instead, and nothing is launched for
    it: with its key, or — a deployment's stable address given no key — as a
    visitor without an account, with a visitor's token ai-inference mints as
    the home page's (`visitor_token`), which spends that visitor's daily
    turns. A member the scene puts in the browser is played here, as the browser
    plays it. A launch Datalayer refuses, or does not set up in time, is the
    member's sentence, never a crash; what its runtime says is to set up is
    the member's notes. Returns the stage and the launches, to finish.
    """
    from agent_runtimes.agent.launch import CloudRefused, NotSignedIn, launch_cloud
    from agent_runtimes.agent.scenes.stage import (
        Stage,
        VisitorRefused,
        deployment_origin,
        members_of,
        refused_here,
        visitor_token,
    )
    from agent_runtimes.client.agent_client import build_agent_runtimes_base_url
    from agent_runtimes.commands.agentspecs import BOOTSTRAP_AGENT_SPEC_ID, configure_on

    members, entry = members_of(
        scene,
        addresses={
            member_id: (url, keys.get(member_id, ""))
            for member_id, url in (addresses or {}).items()
        },
    )
    launches: List[Any] = []
    for member in members:
        if member.reason:
            continue
        if member.runs_in != "runtime":
            member.reason = refused_here(member)
            continue
        if member.address:
            if member.key:
                continue
            if deployment_origin(member.address):
                # A deployment's stable address, and no key: played as a
                # visitor without an account, as the home page plays it.
                try:
                    member.key = visitor_token(
                        member.address, str(member.document.get("id") or member.id)
                    )
                except VisitorRefused as refused:
                    member.reason = (
                        f"{member.name} is served at {member.address}, and no visitor plays it: "
                        f"{refused} Give a key granted to its route with --key {member.id}=<key>."
                    )
                    continue
                member.visitor = True
                status(f"{member.name} is played as a visitor at {member.address}.")
                continue
            member.reason = (
                f"{member.name} is served at {member.address} and answers a key granted "
                f"to its route: give it with --key {member.id}=<key> "
                f"(or DATALAYER_SCENE_KEY_{member.id.upper().replace('-', '_')})."
            )
            continue
        try:
            launch = launch_cloud(
                BOOTSTRAP_AGENT_SPEC_ID,
                label=f"{member.face} {member.name}".strip(),
                environment=environment,
                minutes=minutes,
                status=status,
                agentspec=member.document,
            )
        except NotSignedIn:
            member.reason = "Not signed in to Datalayer: run `datalayer sign in`, or set DATALAYER_API_KEY."
            continue
        except (CloudRefused, RuntimeError) as refused:
            member.reason = str(refused)
            continue
        launches.append(launch)
        public_url = build_agent_runtimes_base_url(launch.ingress)
        try:
            configured = configure_on(
                launch.server_url, member.document, a2a_url=public_url
            )
        except (typer.BadParameter, RuntimeError) as refused:
            member.reason = getattr(refused, "message", None) or str(refused)
            continue
        # What the runtime says is to set up — the catalogue's own notes, an
        # agent or a server not offered by default — is kept for the verdict;
        # it is served all the same, as `agent specs run` serves it. A secret it
        # was not given is a refusal of the configure, said above.
        member.notes = [str(note) for note in configured.get("setup") or []]
        member.address = str((configured.get("a2a") or {}).get("url") or "")
        member.key = keys.get(member.id, "")
        if not member.key:
            member.reason = (
                f"{member.name} is served at {member.address} and answers a key granted "
                f"to its route: give it with --key {member.id}=<key> "
                f"(examples/sales-accounting-a2a/make_temp_key.py --runtime {launch.runtime_name}); "
                f"with --keep, rehearse again at it with --address {member.id}={member.address}."
            )
    return Stage(members, entry), launches


def persona_stage_in_cloud(
    scene: Any,
    *,
    keys: Dict[str, str],
    addresses: Dict[str, str],
    ai_agents_url: Optional[str] = None,
) -> Any:
    """Make the stage of a scene with people on Datalayer: the entry at its address, each person with their key.

    The entry is asked where it is already served (``--address``, or the
    variable the scene's deployment names): a deployment shared with every
    person of the scene. A held call is settled at ai-agents with the
    settling person's key. Refused in a sentence when the address or a key
    is missing.
    """
    from agent_runtimes.agent.scenes.personas import (
        CloudDesk,
        DeskRefused,
        PersonaStage,
    )
    from agent_runtimes.commands.tool_approvals import _resolve_base_url

    entry = scene.entry_of()
    address = addresses.get(entry, "")
    if not address:
        raise typer.BadParameter(
            f"{scene.id} has people: its entry '{entry}' is asked at a deployment shared with them, "
            f"given with --address {entry}=URL; no runtime is launched for it."
        )
    try:
        desk = CloudDesk(
            scene,
            address=address,
            keys=keys,
            ai_agents_url=_resolve_base_url(ai_agents_url),
        )
    except DeskRefused as refused:
        raise typer.BadParameter(str(refused)) from None
    return PersonaStage(scene, desk)


def say_beat(verdict: Any) -> None:
    """One beat's verdict, then its transcript, indented."""
    said = f" — {verdict.says}" if verdict.says else ""
    took = f" ({verdict.seconds:.0f} s)" if verdict.seconds else ""
    console.print(
        f"  {_MARKS[verdict.state]} {verdict.beat}: {verdict.word}{took}{said}",
        highlight=False,
    )
    for line in verdict.lines:
        console.print(f"      {line}", highlight=False)


@app.command(name="rehearse")
def scenes_rehearse(
    scene_name: str = typer.Argument(
        ...,
        metavar="SCENE",
        help="A scene of the catalogue by id, or a scene file: YAML, or a scene.py.",
    ),
    local: bool = typer.Option(
        False, "--local", help="Play it on this machine, in this process (the default)."
    ),
    cloud: bool = typer.Option(
        False,
        "--cloud",
        help="Play it on Datalayer: every runtime member on a cloud runtime, served over A2A.",
    ),
    beats: List[str] = typer.Option(
        None,
        "--beat",
        help="A beat to play, by id; every beat of the rehearsal when unsaid.",
    ),
    keys: List[str] = typer.Option(
        None,
        "--key",
        help=(
            "With --cloud: a key granted to a member's A2A route, as member=KEY (or DATALAYER_SCENE_KEY_<MEMBER>). "
            "A member at a public deployment's address given no key is played as a visitor without an account, "
            "as the home page plays it: ai-inference mints a visitor's token for its agent, and each beat spends "
            "one of that visitor's daily turns."
        ),
    ),
    addresses: List[str] = typer.Option(
        None,
        "--address",
        help="With --cloud: where a member is already served over A2A, as member=URL (or the variable the scene's deployment names); no runtime is launched for it.",
    ),
    environment: str = typer.Option(
        None, "--env", "-e", help="The Datalayer environment (with --cloud)."
    ),
    minutes: int = typer.Option(
        None,
        "--minutes",
        "-m",
        help="How long to reserve each cloud runtime (with --cloud).",
    ),
    keep: bool = typer.Option(
        False,
        "--keep",
        help="Leave the cloud agents running when the rehearsal ends.",
    ),
    as_json: bool = typer.Option(False, "--json", help="Print the verdict as JSON."),
    transcript: Path = typer.Option(
        None,
        "--transcript",
        dir_okay=False,
        help="Also write what was played as a transcript (JSON, version 1): what `agent scenes record` keeps.",
    ),
    persona_key: List[str] = typer.Option(
        None,
        "--persona-key",
        help=(
            "With --cloud, on a scene with people: a person's key, as id=KEY (or DATALAYER_SCENE_PERSONA_KEY_<ID>). "
            "Each person is asked in their own name, and settles a held call with their key."
        ),
    ),
) -> None:
    """Play each beat's cue through the scene and check the transcript.

    The transcript is compared to what the rehearsal expects.

    With --cloud, a member at a public deployment's address (--address, or the
    scene's variable) and no --key is played as a visitor without an account,
    as the home page plays it: a visitor's token from ai-inference, and each
    beat spends one of that visitor's daily turns. The verdict says so.

    Exit 1 when a beat failed, 3 when one was not run, 0 when every beat passed.
    """
    from agent_runtimes.agent.scenes.rehearsal import rehearse
    from agent_runtimes.commands.agentspecs import _quiet

    if local and cloud:
        raise typer.BadParameter("--local or --cloud: one place to play it.")
    scene = scene_of(scene_name)
    if getattr(getattr(scene, "kind", None), "value", "team") == "scripted":
        # Written out and played as written, on the page: nothing to rehearse.
        raise typer.BadParameter(
            f"{scene.id} is scripted: it is played as written, with no team to rehearse."
        )
    known = {beat.beat for beat in scene.rehearsal.beats}
    for beat in beats or []:
        if beat not in known:
            raise typer.BadParameter(
                f"The rehearsal of {scene.id} has no beat {beat!r}; its beats are "
                + (", ".join(sorted(known)) or "none")
                + "."
            )
    module = _require_scenes()
    notes = [f"To set up: {sentence}" for sentence in module.scene_setup(scene)]
    launches: List[Any] = []
    where = CLOUD if cloud else HERE
    if not as_json:
        console.print(
            f"{scene.emoji}  [bold]{scene.name}[/bold] ({scene.id}), rehearsed {where}",
            highlight=False,
        )
        for note in notes:
            console.print(f"  · {note}", highlight=False)
    # With --json, stdout is the verdict and nothing else: the rest goes to stderr.
    aside: Callable[[str], None] = (
        (lambda message: typer.echo(message, err=True))
        if as_json
        else (lambda message: console.print(message, highlight=False))
    )
    persons = [person.id for person in getattr(scene, "personas", None) or []]
    if persona_key and not persons:
        raise typer.BadParameter(
            f"{scene.id} has no people: --persona-key names nobody."
        )
    if persona_key and not cloud:
        raise typer.BadParameter(
            "--persona-key is for --cloud: on this machine each person is named by a token in their name."
        )
    try:
        if persons and cloud:
            from agent_runtimes.agent.scenes.personas import persona_keys

            try:
                given = persona_keys(persona_key or [], persons)
            except ValueError as refused:
                raise typer.BadParameter(str(refused)) from None
            stage = persona_stage_in_cloud(
                scene, keys=given, addresses=_addresses_of(addresses or [], scene)
            )
        elif cloud:
            stage, launches = stage_in_cloud(
                scene,
                keys=_keys_of(
                    keys or [], [_Named(member.member) for member in scene.cast_of()]
                ),
                addresses=_addresses_of(addresses or [], scene),
                environment=environment,
                minutes=minutes,
                status=lambda message: aside(
                    message if as_json else f"[cyan]{message}[/cyan]"
                ),
            )
        else:
            stage = stage_here(scene)
        for member in stage.members.values():
            if getattr(member, "visitor", False):
                notes.append(
                    f"{member.name} played as a visitor at {member.address}: a visitor's token "
                    "from ai-inference, as the home page plays it; each beat spent one of that "
                    "visitor's daily turns."
                )
                if not as_json:
                    console.print(f"  · {notes[-1]}", highlight=False)
            for note in getattr(member, "notes", None) or []:
                notes.append(f"{member.name}, on its runtime: {note}")
                if not as_json:
                    console.print(f"  · {notes[-1]}", highlight=False)
        with _quiet():
            verdict = asyncio.run(
                rehearse(
                    scene,
                    stage,
                    where=where,
                    beats=beats or None,
                    told=None if as_json else say_beat,
                )
            )
    finally:
        if launches:
            from agent_runtimes.agent.launch import finish_cloud

            for launch in launches:
                finish_cloud(launch, keep=keep, can_ask=False, say=aside)
    verdict.notes = notes + verdict.notes
    if transcript is not None:
        from agent_runtimes.agent.scenes.rehearsal import transcript_of_rehearsal

        written = transcript_of_rehearsal(
            verdict, at=datetime.now(timezone.utc).isoformat(timespec="seconds")
        )
        transcript.parent.mkdir(parents=True, exist_ok=True)
        transcript.write_text(json.dumps(written, indent=2, ensure_ascii=False) + "\n")
        aside(f"The transcript is written to {transcript}.")
    if cloud and not (beats or []) and module.get_scene(scene.id) is scene:
        # Every beat, on Datalayer, of a catalogue scene: kept as its last rehearsal.
        kept = keep_played(module, scene, verdict)
        if kept is not None:
            aside(f"Kept as the scene's last rehearsal: {kept}")
    if as_json:
        typer.echo(json.dumps(verdict.as_dict(), indent=2, ensure_ascii=False))
    else:
        for note in verdict.notes[len(notes) :]:
            console.print(f"  · {note}", highlight=False)
        colour = "green" if verdict.live else ("red" if verdict.failed else "yellow")
        console.print(f"  [{colour}]{verdict.says}[/{colour}]", highlight=False)
    if verdict.exit_code:
        raise typer.Exit(verdict.exit_code)


def specs_folder(module: Any, scene_name: str, given: Optional[Path]) -> Path:
    """Where the scene's specs are: ``--specs-dir``, the folder of a scene file, else agentspecs' own."""
    if given is not None:
        return given
    path = Path(scene_name)
    if path.suffix in (".yaml", ".yml") and path.exists():
        return path.parent
    return Path(module.__file__).parent


def spec_file_of(
    module: Any, scene_name: str, scene_id: str, given: Optional[Path]
) -> Path:
    """The scene's YAML: the file named, else ``<id>.yaml`` in its folder of specs."""
    path = Path(scene_name)
    if given is None and path.suffix in (".yaml", ".yml") and path.is_file():
        return path
    return specs_folder(module, scene_name, given) / f"{scene_id}.yaml"


@app.command(name="record")
def scenes_record(
    scene_name: str = typer.Argument(
        ...,
        metavar="SCENE",
        help="A scene of the catalogue by id, or its YAML file.",
    ),
    source: Path = typer.Option(
        ...,
        "--from",
        exists=True,
        dir_okay=False,
        help="The transcript of a rehearsal that passed: `agent scenes rehearse --cloud --transcript <file>`.",
    ),
    taken: str = typer.Option(
        None,
        "--taken",
        help="When it was taken, as the label says it; the rehearsal's day when unsaid.",
    ),
    note: str = typer.Option(
        "",
        "--note",
        help="What the audience is told of it, in a sentence.",
    ),
    specs_dir: Path = typer.Option(
        None,
        "--specs-dir",
        file_okay=False,
        help="The folder of scene specs to keep it in (agentspecs/scenes of a checkout); the scene file's, else the installed agentspecs'.",
    ),
) -> None:
    """Keep a passing rehearsal's transcript as the scene's recording, and name it in its spec.

    Writes `<id>/recording.json` beside the scene's YAML and sets
    `rehearsal.recording` there (its path, when it was taken, its note). A
    transcript that is not of this scene, not of a rehearsal that passed, or
    that misses a beat is refused in a sentence: exit 1.
    """
    from agent_runtimes.agent.scenes.recording import (
        RecordingRefused,
        recording_of,
        with_recording,
        write_recording,
    )

    module = _require_scenes()
    try:
        scene = scene_of(scene_name)
    except typer.BadParameter as refused:
        console.print(f"[red]✗[/red] {refused.message}", highlight=False)
        raise typer.Exit(1)
    try:
        data = json.loads(source.read_text())
    except ValueError:
        console.print(f"[red]✗[/red] {source} is not JSON.", highlight=False)
        raise typer.Exit(1)
    if not isinstance(data, dict):
        console.print(f"[red]✗[/red] {source} is not a transcript.", highlight=False)
        raise typer.Exit(1)
    day = taken or str((data.get("rehearsal") or {}).get("at") or "")[:10]
    try:
        document = recording_of(data, scene, taken=day, note=note)
    except RecordingRefused as refused:
        console.print(f"[red]✗[/red] {refused}", highlight=False)
        raise typer.Exit(1)
    folder = specs_folder(module, scene_name, specs_dir)
    spec_file = spec_file_of(module, scene_name, scene.id, specs_dir)
    if not spec_file.is_file():
        console.print(
            f"[red]✗[/red] {spec_file} is not there: say the folder of the scene specs with --specs-dir.",
            highlight=False,
        )
        raise typer.Exit(1)
    relative = f"{scene.id}/recording.json"
    try:
        updated = with_recording(spec_file.read_text(), relative, taken=day, note=note)
    except RecordingRefused as refused:
        console.print(f"[red]✗[/red] {spec_file}: {refused}", highlight=False)
        raise typer.Exit(1)
    kept = write_recording(document, folder)
    spec_file.write_text(updated)
    console.print(
        f"[green]✓[/green] {scene.name}: its recording, taken {day}, is kept in {kept} "
        f"and named in {spec_file.name} (rehearsal.recording).",
        highlight=False,
    )


@app.command(name="build")
def scenes_build(
    path: Path = typer.Argument(
        ..., dir_okay=False, help="The scene, a scene.py written with agent.scene."
    ),
    out: Path = typer.Option(
        None, "--out", "-o", help="Where to write the scene spec; printed when unsaid."
    ),
    force: bool = typer.Option(
        False, "--force", help="Overwrite a file that is there."
    ),
) -> None:
    """Write the scene spec a scene.py amounts to: agent.scene/v1, as YAML.

    Refused, with agentspecs' sentences, when the file writes no scene or more
    than one, or agentspecs refuses the scene it writes.
    """
    if path.suffix != ".py":
        console.print(
            f"[red]✗[/red] {path} is not a scene.py: a spec is built already."
        )
        raise typer.Exit(1)
    _require_scenes()
    try:
        written = written_scene_of(path)
        spec_of_written(path)
    except typer.BadParameter as refused:
        console.print(f"[red]✗[/red] {refused.message}", highlight=False)
        raise typer.Exit(1)
    text = written.yaml(path.name)
    if out is None:
        typer.echo(text, nl=False)
        return
    if out.exists() and not force:
        console.print(f"[red]✗[/red] {out} is there already; --force overwrites it.")
        raise typer.Exit(1)
    out.write_text(text)
    console.print(
        f"[green]✓[/green] {written.spec.name} written to {out}.", highlight=False
    )


def benchmark_yaml(document: Dict[str, Any], source: str) -> str:
    """Write a scene or a Stage made from a benchmark as YAML: its keys in their order, the same text each time."""
    import yaml

    header = (
        "# Copyright (c) 2025-2026 Datalayer, Inc.\n"
        "# Distributed under the terms of the Modified BSD License.\n\n"
        f"# Made by `agent scenes from-benchmark` from {source}: change the benchmark, then make it again.\n\n"
    )
    return header + yaml.safe_dump(
        document,
        sort_keys=False,
        allow_unicode=True,
        width=100,
        default_flow_style=False,
    )


@app.command(name="from-benchmark")
def scenes_from_benchmark(
    path: Path = typer.Argument(
        ...,
        dir_okay=False,
        exists=True,
        help="A benchmark with people: an evalset (*.evalset.json) that names metadata.personas.",
    ),
    out: Path = typer.Option(
        None,
        "--out",
        "-o",
        file_okay=False,
        help="The folder the scenes are written to: the installed agentspecs' scenes when unsaid.",
    ),
    stage: bool = typer.Option(
        False,
        "--stage",
        help="Also write the Stage that puts one of them on stage: stages/<benchmark>.yaml beside the scenes folder.",
    ),
) -> None:
    """Make a scene of each case of a benchmark with people, and write them as YAML.

    One scene per case, named <benchmark>-<case>: the turns are its beats, each
    cued by the person who plays it (said, approved, declined or simulated),
    the decisions it expects are its rehearsal's, its stage is drawn with the
    hero backdrop. The same evalset writes the same files. Refused, in a
    sentence, when the evalset stages nobody or a scene is not one.
    """
    from agent_runtimes.agent.scenes.benchmark import (
        BenchmarkRefused,
        benchmark_id,
        scenes_of_benchmark,
        stage_of_benchmark,
    )

    module = _require_scenes()
    try:
        spec = json.loads(path.read_text())
    except ValueError:
        console.print(f"[red]✗[/red] {path} is not JSON.", highlight=False)
        raise typer.Exit(1)
    if not isinstance(spec, dict):
        console.print(f"[red]✗[/red] {path} is not an evalset.", highlight=False)
        raise typer.Exit(1)
    try:
        documents = scenes_of_benchmark(spec)
    except BenchmarkRefused as refused:
        console.print(f"[red]✗[/red] {refused}", highlight=False)
        raise typer.Exit(1)
    folder = out or Path(module.__file__).parent
    folder.mkdir(parents=True, exist_ok=True)
    for document in documents:
        written = folder / f"{document['id']}.yaml"
        written.write_text(benchmark_yaml(document, path.name))
        console.print(
            f"[green]✓[/green] {document['emoji']}  {document['name']}: {written}",
            highlight=False,
        )
    if stage:
        stages = folder.parent / "stages" if folder.name == "scenes" else folder
        stages.mkdir(parents=True, exist_ok=True)
        staged = stage_of_benchmark(spec, documents)
        written = stages / f"{benchmark_id(spec)}.yaml"
        written.write_text(benchmark_yaml(staged, path.name))
        console.print(
            f"[green]✓[/green] The Stage {staged['id']}, staging {staged['scene']}: {written}",
            highlight=False,
        )


@app.command(name="push")
def scenes_push(
    path: Path = typer.Argument(
        ...,
        dir_okay=False,
        help="The scene: a scene.py, built first, or a scene spec in YAML.",
    ),
    scene_uid: str = typer.Option(
        None, "--scene", help="The scene of yours it is saved as, by its uid."
    ),
    space: str = typer.Option(
        None, "--space", help="A space of yours to make it a new scene in, by its id."
    ),
) -> None:
    """Keep a scene in your Space as the Studio keeps one.

    The Studio then opens it as any scene of yours — the same spec in its
    spec editor and on its stage. --scene saves it as a scene that is there;
    --space makes a new one.
    """
    import httpx

    from agent_runtimes.agent.launch import NotSignedIn, make_client
    from agent_runtimes.agent.scenes.store import SceneStore
    from agent_runtimes.agents.deployments import DeployRefused

    if bool(scene_uid) == bool(space):
        console.print(
            "[red]✗[/red] Say where it goes: --scene <uid> to save a scene of yours, or --space <id> for a new one."
        )
        raise typer.Exit(1)
    module = _require_scenes()
    try:
        spec = scene_of(str(path))
    except typer.BadParameter as refused:
        console.print(f"[red]✗[/red] {refused.message}", highlight=False)
        raise typer.Exit(1)
    problems = module.scene_problems(spec)
    if problems:
        for problem in problems:
            console.print(f"[red]✗[/red] {problem}", highlight=False)
        raise typer.Exit(1)
    document = module.dump_scene(spec)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        client, token = make_client()
    except NotSignedIn as refused:
        console.print(f"[red]✗[/red] {refused} Sign in with `datalayer sign in`.")
        raise typer.Exit(1)
    store = SceneStore(client.urls.spacer_url, token)
    try:
        if space:
            uid = store.create_scene(space, document)
            said = f"{spec.name} is a new scene of yours: {uid}."
        else:
            done = store.save(scene_uid, document)
            said = (
                f"{spec.name} saved as {scene_uid}."
                if done == "saved"
                else f"Nothing to save: {scene_uid} is this scene."
            )
    except (DeployRefused, httpx.HTTPError) as refused:
        console.print(f"[red]✗[/red] {refused}")
        raise typer.Exit(1)
    console.print(f"[green]✓[/green] {said}", highlight=False)


class _Named:
    """A member by id, for the keys read from the environment."""

    def __init__(self, member_id: str) -> None:
        self.id = member_id
