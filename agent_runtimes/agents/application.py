# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An agent written in Python.

An `Agent` is an agent spec and the code that reacts to its sessions::

    from agent_runtimes.agents import Agent, Session

    app = Agent(id="customer-interview", kind="chat",
                      agent="customer-interviewer:0.0.1")
    app.suggestion("Interview me about my onboarding.", "Onboarding")
    app.rule("send the summary by email", applies_to="send", behaviour="ask_first")

    @app.start
    async def opening(session: Session) -> None:
        session.state["goal"] = await session.ask("What do you want to learn?")

    @app.message
    async def reply(session: Session, text: str) -> None:
        async with session.step("Thinking"):
            answer = await session.agent.run(text, goal=session.state["goal"])
        await session.send(answer.text)

What it declares — starters, profiles, settings, translations, rules, connections, schedules, the
components of its surface (``app.ui.table(...)``) — is its spec (`Agent.spec`), validated as
any agent spec is. What it reacts to —
``start``, ``message``, ``action``, ``settings``, ``stop``, ``resume``,
``end``, ``logout``, ``schedule`` — is called by whoever runs it, through
an `AgentspecHost`.
"""

from __future__ import annotations

import asyncio
import copy
import inspect
import sys
import types
from dataclasses import dataclass, replace
from pathlib import Path
from typing import (
    Any,
    AsyncIterable,
    Callable,
    Dict,
    Iterable,
    List,
    Mapping,
    Optional,
    Sequence,
    Tuple,
    Type,
    Union,
)

from pydantic import BaseModel, ConfigDict, ValidationError
from reactor import (
    Command,
    ContributionPoint,
    FrontendExtension,
    PluginManifest,
    PluginPlatform,
    ReactorExtension,
    define_contribution_point,
)

from agent_runtimes.agents.agent import AgentFactory, SessionAgent, local_agent
from agent_runtimes.agents.components import placer
from agent_runtimes.agents.composer import (
    COMMAND_INPUT,
    ReactorCommandRun,
    command_called,
)
from agent_runtimes.agents.frameworks import (
    CodeAgent,
    code_agent_of,
    code_agent_problems,
)
from agent_runtimes.agents.loading import AgentNotRunnable, load_agent
from agent_runtimes.agents.own import (
    CHECK_STAGES,
    CommandTool,
    own_checks,
    own_toolset,
)
from agent_runtimes.agents.pages import (
    OUTPUT_SHOWS,
    PAGE_ACTION,
    RESULT_OUTPUT,
    PageSignature,
    page_outputs,
    page_signature,
    page_values,
    run_page,
)
from agent_runtimes.agents.plugins import (
    AgentPlugin,
    extension_manifest_of,
    manifest_of,
    reaction_of,
    register_application,
)
from agent_runtimes.agents.record import AgentRecorder
from agent_runtimes.agents.rules import BEHAVIOURS
from agent_runtimes.agents.session import (
    Channel,
    Feedback,
    Interrupted,
    PageShown,
    Session,
    Shown,
    UploadedFile,
    call,
)
from agent_runtimes.agents.speech import HeardSpeech, hear_speech
from agent_runtimes.specs.ui import SurfaceComponents
from agent_runtimes.types import (
    AgentActionSpec,
    AgentCodeCheckSpec,
    AgentCodeToolSpec,
    AgentCommandSpec,
    AgentConnectionSpec,
    AgentCustomComponentSpec,
    AgentModeOptionSpec,
    AgentModeSpec,
    AgentProfileSpec,
    AgentRuleSpec,
    AgentSpec,
    AgentSuggestion,
    AgentTestCaseSpec,
    AgentTriggerSpec,
)

#: A handler: a plain function, sync or async, given the session first.
Handler = Callable[..., Any]


#: What a company operation answers when called, unless it says otherwise: what was proposed.
_PROPOSED: Dict[str, Any] = {
    "type": "object",
    "properties": {"proposed": {"type": "boolean"}, "message": {"type": "string"}},
    "required": ["proposed", "message"],
}


class NoPayload(BaseModel):
    """What an action that declares no payload is pressed with: nothing
    — a press with anything is refused.
    """

    model_config = ConfigDict(extra="forbid")


def action_payload(
    name: str, model: Type[BaseModel], payload: Mapping[str, Any]
) -> BaseModel:
    """A press's payload as the model its action declares, or the refusal in a
    sentence (`ValueError`): each field and why.
    """
    # Only what its model names: a field it does not take is refused, never dropped.
    taken = {
        key
        for name, field in model.model_fields.items()
        for key in (name, field.alias)
        if key
    }
    unknown = sorted(set(payload) - taken)
    if unknown:
        raise ValueError(
            f"{name!r} was pressed with what it does not take — "
            + "; ".join(f"{key}: not one of its fields" for key in unknown)
            + "."
        )
    try:
        return model.model_validate(dict(payload))
    except ValidationError as wrong:
        said = "; ".join(
            f"{'.'.join(str(part) for part in error['loc']) or 'it'}: {error['msg']}"
            for error in wrong.errors()
        )
        raise ValueError(
            f"{name!r} was pressed with what it does not take — {said}."
        ) from None


#: The moments an agent reacts to with one handler each.
EVENTS = (
    "start",
    "message",
    "file",
    "settings",
    "window",
    "stop",
    "resume",
    # What a person said of an answer, once kept.
    "feedback",
    # What the person said, heard by the same engines as a page's or `agent`'s,
    # and their speaking over the agent.
    "audio",
    "interrupted",
    "end",
    "logout",
    # A widget's page, run on its inputs.
    "page",
)


#: The version of an agent whose code says none, until it is
#: deployed: the spec's own default (agentspecs `AgentSpec.version`).
FIRST_VERSION: str = str(AgentSpec.model_fields["version"].default)

#: A Reactor plugin an agent composes: its manifest and implementation,
#: as ``PluginPlatform.register_plugin`` and ``ReactorExtension.plugins`` take it.
UsedPlugin = Tuple[PluginManifest, Any]


@dataclass(frozen=True)
class Contributed:
    """One contribution its author made in Reactor's vocabulary:
    to a point (``app.contribute``), or to one contribution of it
    (``app.extend``, ``target`` the contribution extended).
    """

    point: ContributionPoint[Any]
    value: Any
    id: Optional[str] = None
    order: int = 0
    target: Optional[str] = None


def _point(point: Union[str, ContributionPoint[Any]]) -> ContributionPoint[Any]:
    """Return the contribution point, defined from its name when given one."""
    return define_contribution_point(point) if isinstance(point, str) else point


class Agent:
    """An agent: its agent spec, and the code that reacts to its sessions.

    Parameters
    ----------
    id : str
        The agent's id.
    kind : str
        ``chat``, ``widget``, ``decision`` or ``worker``.
    extends : str
        The agent it builds on, ``id`` or ``id:version``: it is that agent
        with what it says over it.
    name : str, optional
        Its display name; its id in words when unsaid.
    description : str
        What it does.
    system_prompt : str
        Its system prompt, when it extends no agent.
    system_prompt_append : str
        What it is told after the system prompt of the agent it extends.
    model : str
        The model, in place of the one of the agent it extends.
    goal : str
        For a worker: what it works toward.
    version : str, optional
        The agent's version. Unsaid, the spec's first version
        (``0.0.1``) until it is deployed: a deployment's stored version is
        then the version of a code that says none (`declared_version`).
    protocols : Sequence[str]
        The agent protocols it speaks, ids of agentspecs' ``protocols``
        (``["mcp", "poppy"]``); a block of a protocol it writes lists it too.
    ui : Sequence[Mapping[str, str]]
        Its UI plugins, each with the renderer it is exposed through when it is
        one (R8): ``[{"plugin": "a2ui-surface", "renderer": "a2ui"}]``.
        A plugin is one of agentspecs' ``ui``, a renderer one of its
        ``ui-renderers`` the plugin may be exposed through; a renderer's id
        alone (``["a2ui"]``) is refused.
    avatar : str or Mapping[str, str], optional
        The avatar its floating assistant shows (``interface.avatar``): an id a
        plugin contributes (``"wizard"``), or a 3D model, ``{"kind":
        "model3d"}`` (the default robot) or ``{"kind": "model3d", "url":
        "https://example.com/fox.glb"}``. The paper clip when unsaid.
    """

    def __init__(
        self,
        id: str,
        kind: str = "chat",
        *,
        extends: str = "",
        name: Optional[str] = None,
        description: str = "",
        system_prompt: str = "",
        system_prompt_append: str = "",
        model: str = "",
        goal: str = "",
        version: Optional[str] = None,
        protocols: Sequence[str] = (),
        ui: Sequence[Mapping[str, str]] = (),
        avatar: Union[str, Mapping[str, str], None] = None,
    ) -> None:
        """Start an app's declaration with its id and kind."""
        document: Dict[str, Any] = {
            "schema": "agent/v1",
            "id": id,
            "version": version if version is not None else FIRST_VERSION,
            "name": name or id.replace("-", " ").replace("_", " ").capitalize(),
            "kind": kind,
        }
        for key, value in (
            ("extends", extends),
            ("description", description),
            ("system_prompt", system_prompt),
            ("system_prompt_append", system_prompt_append),
            ("model", model),
            ("goal", goal),
        ):
            if value:
                document[key] = value
        # What it speaks, ids of agentspecs' protocols,
        # and its UI plugins with their renderers (R8), as the
        # agent spec's lists; the spec refuses a renderer's id said alone.
        if protocols:
            document["protocols"] = list(protocols)
        if ui:
            document["ui"] = [
                dict(choice) if isinstance(choice, Mapping) else choice for choice in ui
            ]
        if avatar is not None:
            # Checked with the rest of the spec when it is built.
            document["interface"] = {
                "avatar": avatar if isinstance(avatar, str) else dict(avatar)
            }
        self._document = document
        self._version_declared = version is not None
        self._attach_code()

    def _attach_code(self) -> None:
        """No code yet: no handler, and nothing contributed in Reactor's vocabulary."""
        self._spec: Optional[AgentSpec] = None
        self._handlers: Dict[str, Handler] = {}
        self._actions: Dict[str, Handler] = {}
        self._action_payloads: Dict[str, Type[BaseModel]] = {}
        self._schedules: Dict[str, Handler] = {}
        self._schedule_crons: Dict[str, str] = {}
        self._schedule_positions: Dict[str, int] = {}
        self._commands: Dict[str, Handler] = {}
        self._tools: Dict[str, Handler] = {}
        self._checks: Dict[str, Handler] = {}
        self._tests: Dict[str, Handler] = {}
        self._code_agent: Optional[CodeAgent] = None
        # What its code decides of the Personal Agent Protocol, and on which line
        #: `(moment, builder, line)`, marked by `agent agentspecs build`.
        self._pap_marks: List[Tuple[str, str, int]] = []
        self._page_signature: Optional[PageSignature] = None
        # Reactor's vocabulary.
        self._contributed: List[Contributed] = []
        self._points: List[str] = []
        self._used_plugins: List[UsedPlugin] = []
        self._used_extensions: List[ReactorExtension] = []
        self._reactor_commands: List[Command] = []
        self._routes: List[Dict[str, Any]] = []

    @classmethod
    def from_spec(cls, spec: Union[AgentSpec, Mapping[str, Any]]) -> "Agent":
        """An agent attached to an agent spec: its declarations, ready for code.

        Parameters
        ----------
        spec : AgentSpec or mapping
            The spec, or its document as read from its YAML.

        Returns
        -------
        Agent
            An agent with no handlers yet, validated when its spec is
            read — by the host that runs it, or `app.spec`.
        """
        if isinstance(spec, AgentSpec):
            # Flat already: what it said over the agent it extends is in it, so
            # its lists replace that agent's rather than add to them again.
            document = spec.model_dump(
                by_alias=True,
                exclude_defaults=True,
                exclude={"setup": True, "record": {"retention_days"}},
            )
            if document.get("extends"):
                from agentspecs.compose import LIST_FIELDS, REPLACE_MARKER

                for key in LIST_FIELDS:
                    if isinstance(document.get(key), list):
                        document[key] = [REPLACE_MARKER, *document[key]]
            declared = "version" in spec.model_fields_set
        else:
            document = dict(spec)
            declared = "version" in document
        application = cls.__new__(cls)
        application._document = document
        application._version_declared = declared
        application._attach_code()
        # Validated when the host reads `app.spec`: a worker's trigger
        # may still come from `@app.schedule` after this call.
        return application

    # --- the spec --------------------------------------------------------------

    @property
    def id(self) -> str:
        """The agent's id."""
        return str(self._document["id"])

    @property
    def declared_version(self) -> Optional[str]:
        """The version the code says itself; ``None`` when it says none.

        A code that says no version (an ``app.py`` written by *Eject*, whose
        ``SPEC`` holds none) is of whatever version it is deployed as: the
        deployment's stored version is the authority.
        """
        if not self._version_declared:
            return None
        return str(self._document["version"])

    def at_version(self, version: str) -> None:
        """Take the version a deployment stored, for a code that says none.

        Parameters
        ----------
        version : str
            The deployed agent spec's version.

        Raises
        ------
        ValueError
            When the code says another version itself.
        """
        declared = self.declared_version
        if declared is not None and declared != version:
            raise ValueError(
                f"The code says it is {self.id} {declared}, not {version}."
            )
        self._document["version"] = version
        self._spec = None

    @property
    def spec(self) -> AgentSpec:
        """The agent spec the agent amounts to, validated.

        Raises
        ------
        AgentNotRunnable
            When the spec would not be run, with the reasons.
        """
        if self._spec is None:
            spec = load_agent(self._completed())
            if self._code_agent is not None:
                problems = code_agent_problems(spec, self._code_agent)
                if problems:
                    raise AgentNotRunnable(problems)
            self._spec = spec
        return self._spec

    @property
    def document(self) -> Dict[str, Any]:
        """The spec as a document, as its YAML would say it; a copy."""
        return self._completed()

    def _completed(self) -> Dict[str, Any]:
        """The document, its page's output said when its code declares none.

        Raises
        ------
        AgentNotRunnable
            For a page whose inputs or outputs are declared and no function runs.
        """
        document = dict(self._document)
        page = (document.get("interface") or {}).get("page")
        if page is None:
            return document
        if "function" not in page:
            raise AgentNotRunnable(
                [
                    f"{self.id} declares its page's inputs or outputs, and no function "
                    "runs it: decorate one with @app.page."
                ]
            )
        if not page.get("outputs"):
            document["interface"] = {
                **document["interface"],
                "page": {**page, "outputs": [dict(RESULT_OUTPUT)]},
            }
        return document

    def _declare(self, section: str, item: Any, *, under: Optional[str] = None) -> None:
        """Append ``item`` to a section of the app's document."""
        target = self._document
        if under is not None:
            target = target.setdefault(under, {})
        target.setdefault(section, []).append(
            item.model_dump(by_alias=True, exclude_defaults=True)
        )
        self._spec = None

    # --- declarations ----------------------------------------------------------

    def suggestion(
        self,
        text: str,
        summary: str = "",
        *,
        category: str = "",
        profile: Optional[str] = None,
    ) -> AgentSuggestion:
        """Offer a first message to the user.

        Parameters
        ----------
        text : str
            What is sent when they pick it.
        summary : str
            What its button says; its text when unsaid.
        category : str
            The heading it is offered under: the suggestions of one category
            together, those without one first.
        profile : str, optional
            The profile that offers it, in place of the agent's suggestions
            (``app.profile`` first); the agent's when unsaid.

        Returns
        -------
        AgentSuggestion
            The suggestion, as the spec holds it.

        Raises
        ------
        ValueError
            When the profile is not declared.
        """
        starter = AgentSuggestion(text=text, summary=summary or None, category=category)
        if profile is None:
            self._declare("suggestions", starter)
            return starter
        profiles = self._document.get("interface", {}).get("profiles", [])
        declared = next((item for item in profiles if item.get("id") == profile), None)
        if declared is None:
            raise ValueError(
                f"{self.id} has no profile {profile!r}: declare it with app.profile first."
            )
        declared.setdefault("suggestions", []).append(
            starter.model_dump(exclude_defaults=True)
        )
        self._spec = None
        return starter

    def profile(
        self,
        id: str,
        label: str,
        *,
        description: str = "",
        instructions: str = "",
        model: Optional[str] = None,
    ) -> AgentProfileSpec:
        """Offer one of several assistants in the agent.

        The person picks a profile before the conversation starts — the first
        declared, unless they pick another — and keeps it to the end: its
        ``instructions`` are told to the agent in every run, its ``model``
        run in place of the agent's (a mode's wins over it), and its
        suggestions (``app.suggestion(..., profile=id)``) offered in place of the
        agent's. The code reads it as ``session.profile``::

            app.profile("support", "Support", instructions="Answer briefly.")
            app.profile("sales", "Sales", description="Plans and prices")
            app.suggestion("What does it cost?", "Pricing", profile="sales")

        Two at least, or none: one profile is the agent itself.

        Parameters
        ----------
        id : str
            Its id: lower-case letters, digits, ``_`` and ``-``, a letter first.
        label : str
            What the person picks it by.
        description : str
            What it is for, beside its label.
        instructions : str
            What the agent is told besides its instructions.
        model : str, optional
            The model it runs on, in place of the agent's.

        Returns
        -------
        AgentProfileSpec
            The profile, as the spec holds it.
        """
        profiles = self._document.get("interface", {}).get("profiles", [])
        if any(item.get("id") == id for item in profiles):
            raise ValueError(f"{self.id} already has a profile {id!r}.")
        profile = AgentProfileSpec(
            id=id,
            label=label,
            description=description,
            instructions=instructions,
            model=model,
        )
        interface = self._document.setdefault("interface", {})
        interface.setdefault("profiles", []).append(
            profile.model_dump(exclude_defaults=True, exclude_none=True)
        )
        self._spec = None
        return profile

    def translation(self, language: str, words: Mapping[str, Any]) -> Dict[str, Any]:
        """Say what a person reads of the agent in another language.

        ``words`` is keyed as the spec's ``interface.translations`` are:
        ``name``, ``description``, ``welcome_message``; ``suggestions`` by their
        label (``{"summary", "text"}``); ``categories`` by their words;
        ``settings`` by field (``{"title", "description", "options"}``);
        ``commands`` by name (their description); ``modes`` and ``profiles``
        by id::

            app.translation("fr", {
                "welcome_message": "Bonjour !",
                "suggestions": {"Pricing": {"summary": "Tarifs", "text": "Combien ça coûte ?"}},
            })

        The page shows the person's language when the agent is
        translated into it, else its own words.

        Parameters
        ----------
        language : str
            The language, as BCP 47 tags it: ``fr``, ``pt-BR``.
        words : mapping
            What is said in it.

        Returns
        -------
        dict
            The translation, as the spec holds it.
        """
        interface = self._document.setdefault("interface", {})
        translations = interface.setdefault("translations", {})
        if language in translations:
            raise ValueError(f"{self.id} is already translated into {language!r}.")
        translations[language] = dict(words)
        self._spec = None
        return translations[language]

    def setting(
        self,
        name: str,
        field: Mapping[str, Any],
        *,
        required: bool = False,
        widget: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Let the user set something for their session: a field of its settings' form.

        An agent's settings are the JSON Schema of a form,
        an object of named fields, drawn with ``@datalayer/primer-rjsf`` beside
        the conversation and on a deployment's Ship card; what a run is given
        is checked against it.

        Parameters
        ----------
        name : str
            The field's name: its key in ``session.settings``.
        field : mapping
            Its JSON Schema: a ``type``, a ``title`` the user reads, a
            ``default``, and what it takes (``enum``, ``minimum``,
            ``maximum``…).
        required : bool
            Whether a run must be given it.
        widget : str, optional
            The input it is drawn with, when not its field's own:
            ``range`` (a slider), ``switch``, ``radio``, ``textarea``,
            ``checkboxes``, ``tags``, ``updown`` — its ``ui:widget`` in
            ``interface.settings_ui``. The nine inputs are a field and,
            where needed, a widget: Select (an ``enum``), Slider (``range``),
            Switch (``switch``), TextInput (a ``string``), Checkbox (a
            ``boolean``), DatePicker (``format: date``), MultiSelect (an
            ``array`` of ``enum`` items), RadioGroup (``radio``), Tags
            (``tags``).

        Returns
        -------
        dict
            The settings' form, as the spec holds it.

        Raises
        ------
        TypeError
            When the field is not a JSON Schema.
        """
        if not isinstance(field, Mapping):
            raise TypeError(
                f"The setting {name!r} is a field of the settings' form: its JSON "
                "Schema, such as {'type': 'string', 'title': 'Tone', 'enum': [...]}."
            )
        interface = self._document.setdefault("interface", {})
        form = interface.setdefault("settings", {"type": "object", "properties": {}})
        form["properties"][name] = dict(field)
        if required:
            form.setdefault("required", []).append(name)
        if widget is not None:
            drawn = interface.setdefault("settings_ui", {})
            drawn.setdefault(name, {})["ui:widget"] = widget
        self._spec = None
        return form

    def command(
        self, name: str, description: str, *, prompt: str = "", run: str = ""
    ) -> Callable[[Handler], Handler]:
        """Offer a slash command in the composer.

        Typing ``/`` lists the agent's commands. With a ``prompt``,
        picking it sends that prompt, ``{input}`` the words typed after it::

            app.command("summarise", "Summarise what was said",
                        prompt="Summarise the conversation in five bullets. {input}")

        Without one, its code answers it — ``handler(session, words)``, in
        place of ``message``::

            @app.command("export", "Export the table")
            async def export(session: Session, words: str) -> None: ...

        With ``run``, a Reactor command answers it — the
        agent's own (`reactor_command`) or one of a plugin it uses
        (`uses`): run on its host's platform with the words typed after it,
        what it returns sent as the answer::

            app.command("lookup", "Look a customer up", run="crm.lookup")

        Parameters
        ----------
        name : str
            What follows the slash: lower-case letters, digits and hyphens.
        description : str
            What the composer's menu says it does.
        prompt : str
            What picking it sends; ``/<name> {input}`` when unsaid, for the
            code to answer.
        run : str
            The id of the Reactor command that answers it.

        Returns
        -------
        callable
            The decorator, for a command its code answers.
        """
        commands = self._document.get("interface", {}).get("commands", [])
        if any(command.get("name") == name for command in commands):
            raise ValueError(f"{self.id} already has a command /{name}.")
        if run and prompt:
            raise ValueError(
                f"The command /{name} sends its prompt or runs {run}: not both."
            )
        self._declare(
            "commands",
            AgentCommandSpec(
                name=name,
                description=description,
                prompt=prompt or f"/{name} {COMMAND_INPUT}",
            ),
            under="interface",
        )
        if run:
            self._commands[name] = ReactorCommandRun(run)

        def decorate(handler: Handler) -> Handler:
            """Declare the handler as the command's code."""
            if prompt or run:
                raise ValueError(
                    f"The command /{name} sends its prompt or runs {run or 'a command'}: "
                    "one its code answers has neither."
                )
            self._commands[name] = handler
            return handler

        return decorate

    def mode(
        self,
        id: str,
        label: str,
        options: Sequence[Union[AgentModeOptionSpec, Mapping[str, Any]]],
        *,
        default: Optional[str] = None,
    ) -> AgentModeSpec:
        """Offer a mode switch in the composer.

        The option the person picks goes with every run: its ``instructions``
        are told to the agent, and the ``model`` it names is run on; the code
        reads it as ``session.modes[id]``::

            app.mode("depth", "Depth", [
                {"id": "quick", "label": "Quick", "instructions": "Two sentences at most."},
                {"id": "thorough", "label": "Thorough", "instructions": "Cite what you read."},
            ])

        Parameters
        ----------
        id : str
            The mode's id: its key in ``session.modes``.
        label : str
            What the switch is called.
        options : sequence
            Its options, two at least: ``id``, ``label`` and optionally
            ``description``, ``instructions`` and ``model``.
        default : str, optional
            The option it starts on; the first when unsaid.

        Returns
        -------
        AgentModeSpec
            The mode, as the spec holds it.
        """
        mode = AgentModeSpec(
            id=id,
            label=label,
            options=[
                option
                if isinstance(option, AgentModeOptionSpec)
                else AgentModeOptionSpec.model_validate(dict(option))
                for option in options
            ],
            default=default,
        )
        interface = self._document.setdefault("interface", {})
        interface.setdefault("modes", []).append(
            mode.model_dump(by_alias=True, exclude_defaults=True, exclude_none=True)
        )
        self._spec = None
        return mode

    def rule(
        self,
        says: str,
        *,
        applies_to: Union[str, Sequence[str]],
        behaviour: str,
    ) -> AgentRuleSpec:
        """Say when the agent acts alone, and when it asks.

        Parameters
        ----------
        says : str
            What the rule says, in the words a person reads (the agent spec's
            ``action``).
        applies_to : str or sequence of str
            Classes of action (``send``, ``write``…) or tools (``server.tool``).
        behaviour : str
            ``do_it``, ``if_asked``, ``ask_first`` or ``leave_to_me``.

        Returns
        -------
        AgentRuleSpec
            The rule, as the spec holds it.
        """
        if behaviour not in BEHAVIOURS:
            raise ValueError(
                f"A rule's behaviour is one of {', '.join(BEHAVIOURS)}, not {behaviour!r}."
            )
        targets = [applies_to] if isinstance(applies_to, str) else list(applies_to)
        rule = AgentRuleSpec(action=says, applies_to=targets, behaviour=behaviour)
        self._declare("rules", rule)
        return rule

    def record(
        self, include: Sequence[str], *, keep_for: Optional[str] = None
    ) -> Dict[str, Any]:
        """Say what the record keeps of each session, and for how long.

        Parameters
        ----------
        include : sequence of str
            What is kept, in the agent spec's words (``record.include``):
            ``conversations``, ``actions``, ``decisions``, ``checks``,
            ``approvals``, ``outputs``, ``feedback``, ``diffs``,
            ``terminals``, ``audio``… — each kind of entry is kept under
            one of them (`agent_runtimes.agents.record.INCLUDED_BY`).
        keep_for : str, optional
            How long, as the agent spec says it (``1_years``, ``90_days``);
            the agent spec's default when unsaid.

        Returns
        -------
        dict
            The ``record`` section, as the document holds it.
        """
        section: Dict[str, Any] = {"include": list(include)}
        if keep_for:
            section["keep_for"] = keep_for
        self._document["record"] = section
        self._spec = None
        return section

    def mcp_server(
        self,
        server: str,
        *,
        access: str = "read",
        acts_as: str = "owner",
        only: Sequence[str] = (),
    ) -> AgentConnectionSpec:
        """Reach an MCP server: all the agent reaches is what it names.

        Parameters
        ----------
        server : str
            The server, ``id`` or ``id:version``.
        access : str
            ``read`` or ``write``.
        acts_as : str
            In whose name: ``owner`` or ``user``.
        only : sequence of str
            The tools it may use, by name or pattern; all when empty.

        Returns
        -------
        AgentConnectionSpec
            The connection, as the spec holds it.
        """
        connection = AgentConnectionSpec(
            server=server, access=access, acts_as=acts_as, only=list(only)
        )
        self._declare("mcp_servers", connection)
        return connection

    # --- the Personal Agent Protocol, both roles ------------

    @property
    def pap_marks(self) -> List[Tuple[str, str, int]]:
        """What its code decides of the Personal Agent Protocol: each
        company it works with (``pap company <domain>``), its company role
        (``pap company-role``) and each operation it declares (``pap operation
        <action>``), with the builder or tool that decides it and its line.
        """
        return list(self._pap_marks)

    def _pap_mark(self, moment: str, handler: str) -> None:
        """Mark a moment of the `pap` block as decided by the line that called the builder."""
        caller = inspect.currentframe()
        caller = caller.f_back if caller is not None else None
        while caller is not None and caller.f_code.co_filename == __file__:
            caller = caller.f_back
        self._pap_marks.append(
            (moment, handler, caller.f_lineno if caller is not None else 0)
        )

    def _pap(self) -> Dict[str, Any]:
        """Return the app's ``pap`` block, made on first use."""
        from agentspecs.agents import PAP_PROFILES

        # A `pap` block names the profile it is written for.
        pap = self._document.setdefault("pap", {"profile": PAP_PROFILES[-1]})
        # Its `pap` block is read only with the protocol listed: a builder that writes the block says the agent speaks it.
        protocols = self._document.setdefault("protocols", [])
        if "poppy" not in protocols:
            protocols.append("poppy")
        self._spec = None
        return pap

    def company_connection(
        self,
        id: str,
        company: str,
        *,
        access: str = "read",
        acts_as: str = "user",
        scopes: Sequence[str] = (),
        interfaces: Sequence[str] = ("agent",),
        sign_in: Sequence[str] = ("direct", "device"),
        extensions: Sequence[str] = (),
    ) -> Any:
        """Work with a company as each person's agent, over the Personal Agent
        Protocol (``pap.connections``): the gateway's ``pap`` toolset reaches it,
        its tools named with the company, and nothing of the company's — no key,
        no token — is ever held here.

        Parameters
        ----------
        id : str
            Stable within the agent: ``orders``.
        company : str
            The company's domain, as discovery takes it: ``example.com``.
        access : str
            ``read``, or ``write`` to change things there too.
        acts_as : str
            In whose account: ``user`` (each person signs in to their own) or
            ``owner``.
        scopes : sequence of str
            The fewest scopes it needs.
        interfaces : sequence of str
            How it reaches the company: ``agent``, ``openapi``, ``mcp``.
        sign_in : sequence of str
            The sign-in modes it accepts, preferred first: ``direct``,
            ``device``, ``mediated``.
        extensions : sequence of str
            Extensions it uses: ``operations``.

        Returns
        -------
        AgentPapConnection
            The connection, as the spec holds it (agentspecs' own model, so a
            URL, a credential or an unknown field is refused here).
        """
        from agentspecs.agents import AgentPapConnection

        connection = AgentPapConnection.model_validate(
            {
                "id": id,
                "company": company,
                "access": access,
                "as": acts_as,
                "scopes": list(scopes),
                "interfaces": list(interfaces),
                "sign_in": list(sign_in),
                "extensions": list(extensions),
            }
        )
        self._pap().setdefault("connections", []).append(
            connection.model_dump(mode="json", by_alias=True, exclude_defaults=True)
        )
        self._pap_mark(f"pap company {connection.company}", "company_connection")
        return connection

    def as_company(
        self,
        *,
        scopes: Sequence[Mapping[str, Any]] = (),
        excluded_tasks: Sequence[Mapping[str, Any]] = (),
        signed_out: bool = True,
        sign_in_disabled: bool = False,
        publish_skills: bool = False,
        web_unscoped: bool = False,
        web_disabled: bool = False,
        interfaces: Sequence[str] = ("agent",),
        extensions: Sequence[str] = (),
        personal_agents: str = "any",
        registered_agents: Sequence[str] = (),
    ) -> Any:
        """Let people's personal agents work with this agent, as a company
        (``pap.company``): its agent answers them, its declared operations
        (:meth:`company_operation`) are done by its own tools once the person
        confirms. The protocol — Sessions, tokens, proofs — is Datalayer's
        company service's; nothing of it reaches the agent's code.

        Parameters
        ----------
        scopes : sequence of mapping
            The scopes it offers, each ``{name, description}`` with, when
            the Maker says so, its hints ``changes`` (``none``,
            ``reversible``, ``irreversible``) and ``personal_data``:
            ``{"name": "orders:read", "description": "Read your orders"}``.
        excluded_tasks : sequence of mapping
            Tasks it does not offer through the protocol, each ``{task}``
            with, when there is one, another way (``alternative``:
            ``instructions`` and/or ``references``).
        signed_out : bool
            Whether a personal agent may ask before the person signs in.
        sign_in_disabled : bool
            Whether it offers personal agents no sign-in (PAP ``auth.disabled``,
            0.3 as published): they ask only what anybody may ask, in nobody's
            account; ``signed_out`` must then stay on.
        publish_skills : bool
            Whether the agent's skills are published to personal agents
            as a ``skill_index`` (PAP 0.3 §9.4): only the public, secret-free
            ones, which the platform decides at Ship.
        web_unscoped : bool
            Whether a browser signed in for the person on its website has
            everything the account can do there (PAP ``web.unscoped``, draft
            0.4 §6); needs the ``web`` interface.
        web_disabled : bool
            Whether it asks personal agents to use its agent and APIs rather
            than its website (PAP ``web.disabled``, draft 0.4 §6); it then
            offers no ``web`` interface.
        interfaces : sequence of str
            How personal agents reach it: ``agent``, ``openapi``, ``mcp``, ``web``.
        extensions : sequence of str
            Extensions it offers: ``operations``.
        personal_agents : str
            ``any``, or ``registered`` only.
        registered_agents : sequence of str
            When ``registered``: each accepted agent's ``client_id`` URL.

        Returns
        -------
        AgentPapCompany
            The company role, as the spec holds it.
        """
        from agentspecs.agents import AgentPapCompany

        pap = self._pap()
        company = AgentPapCompany.model_validate(
            {
                "enabled": True,
                "signed_out": signed_out,
                "sign_in_disabled": sign_in_disabled,
                "publish_skills": publish_skills,
                "web_unscoped": web_unscoped,
                "web_disabled": web_disabled,
                "interfaces": list(interfaces),
                "scopes": list(scopes),
                "excluded_tasks": list(excluded_tasks),
                "extensions": list(extensions),
                "personal_agents": personal_agents,
                "registered_agents": list(registered_agents),
            }
        )
        pap["company"] = company.model_dump(
            mode="json", by_alias=True, exclude_defaults=True
        )
        # `enabled` is the role itself: written even though it is not the default's.
        pap["company"]["enabled"] = True
        self._pap_mark("pap company-role", "as_company")
        return company

    def _openapi_operation(
        self,
        operation_id: str,
        *,
        summary: str,
        inputs: Mapping[str, Any],
        answer: Mapping[str, Any],
        x_pap: Optional[Mapping[str, Any]] = None,
    ) -> None:
        """Add ``POST /<operation_id>`` to the agent's ``openapi``, made on first use."""
        document = self._document.setdefault(
            "openapi",
            {
                "openapi": "3.1.0",
                "info": {
                    "title": str(self._document.get("name") or self.id),
                    "version": str(self._document.get("version") or "0.0.1"),
                },
                "paths": {},
            },
        )
        path = f"/{operation_id}"
        if path in document["paths"]:
            raise ValueError(f"{self.id} already answers {path}.")
        operation: Dict[str, Any] = {
            "operationId": operation_id,
            "summary": summary,
            "requestBody": {
                "required": True,
                "content": {
                    "application/json": {
                        "schema": {"type": "object", **copy.deepcopy(dict(inputs))}
                    }
                },
            },
            "responses": {
                "200": {
                    "description": "Its answer",
                    "content": {
                        "application/json": {"schema": copy.deepcopy(dict(answer))}
                    },
                }
            },
        }
        if x_pap is not None:
            operation["x-pap"] = dict(x_pap)
        document["paths"][path] = {"post": operation}
        self._spec = None

    def company_operation(
        self,
        action: str,
        *,
        summary: str,
        scope: Optional[str] = None,
        answer: Optional[Mapping[str, Any]] = None,
    ) -> Callable[[Handler], Handler]:
        """Declare what a personal agent may ask the company to do for the person,
        done by one of the agent's own tools once the person approves its
        exact terms (the ``operations`` extension).

        It is an operation of the agent's ``openapi``, the one source of
        what it answers when called: ``POST /<tool>``, named by the tool, its
        inputs the tool's parameters, carrying ``x-pap`` — from which
        ``pap.company.operations`` is derived.

        For example::

            app.as_company(scopes=["orders:read", "orders:write"],
                           extensions=["operations"])

            @app.company_operation("orders.exchange",
                                   summary="Exchange order {order_id} for size {size}.")
            @app.tool(does="write")
            def exchange_order(order_id: str, size: str) -> dict:
                \"\"\"Exchanges an order for another size.\"\"\"

        The tool is the handler: asked by a personal agent, its call is proposed,
        never made, and made once with exactly the approved terms. Every operation
        is the person's to approve: no Rule and no approval in advance stands in.

        Parameters
        ----------
        action : str
            The action's name at this company: ``orders.exchange``.
        summary : str
            What the person is shown, ``{term}`` for each term; never the model's.
        scope : str, optional
            The scope it needs, one the company offers: ``orders:write``.
        answer : mapping, optional
            The JSON schema of what it answers when called; by default what was
            proposed, ``{proposed, message}``.

        Returns
        -------
        callable
            The decorator, over a function already given as a tool (``@app.tool``).
        """
        from agentspecs.agents import AgentPapOperation

        def decorate(function: Handler) -> Handler:
            """Declare the tool as the company operation's code."""
            name = function.__name__
            if self._tools.get(name) is not function:
                raise ValueError(
                    f"The operation {action!r} is done by one of {self.id}'s tools: "
                    f"put @app.company_operation above @app.tool on {name!r}."
                )
            company = (self._document.get("pap") or {}).get("company") or {}
            if not company.get("enabled"):
                raise ValueError(
                    f"{self.id} declares the operation {action!r} as a company: "
                    "call app.as_company(...) first."
                )
            operation = AgentPapOperation.model_validate(
                {
                    "action": action,
                    "tool": name,
                    "summary": summary,
                }
            )
            tool = next(
                item
                for item in self._document.get("code_tools") or []
                if item.get("name") == name
            )
            x_pap = operation.model_dump(
                mode="json", by_alias=True, exclude_defaults=True
            )
            if scope is not None:
                x_pap["scope"] = scope
            self._openapi_operation(
                name,
                summary=str(tool.get("description") or summary),
                inputs=tool.get("parameters") or {"type": "object"},
                answer=answer or _PROPOSED,
                x_pap=x_pap,
            )
            # Decided by its tool, where the tool is.
            self._pap_marks.append(
                (f"pap operation {action}", name, function.__code__.co_firstlineno)
            )
            return function

        return decorate

    # --- PACT: a business's agent, asked for each person ---

    def business_connection(
        self,
        id: str,
        brand: str,
        *,
        audience: str,
        access: str = "read",
        scopes: Sequence[str] = (),
    ) -> Any:
        """Ask a business's own agent for each person, over PACT 1.0
        (``pact.connections``): the gateway's ``pact`` toolset reaches its Agent
        Card at ``https://<brand>/.well-known/agent-card.json``, signs the
        personal-agent JWT with the agent's key, and holds each person's
        delegation; nothing of the business's — no key, no token — is held here.
        Writing it lists ``pact`` among the protocols the agent speaks.

        Parameters
        ----------
        id : str
            Stable within the agent: ``support``.
        brand : str
            The business's domain: ``example.com``.
        audience : str
            The audience its Provider assigned the agent when it was
            registered there (PACT §3.1), as ``https://…``.
        access : str
            ``read`` asks as the agent alone; ``write`` also asks for
            each person who signed in there, with their delegation.
        scopes : sequence of str
            The business's scopes it may ask each person for: ``orders:read``.

        Returns
        -------
        AgentPactConnection
            The connection, as the spec holds it (agentspecs' own model, so a
            URL for the brand, a credential or an unknown field is refused, and
            a second connection to the same business too).
        """
        from agentspecs.agents import AgentPact, AgentPactConnection

        connection = AgentPactConnection.model_validate(
            {
                "id": id,
                "brand": brand,
                "audience": audience,
                "access": access,
                "scopes": list(scopes),
            }
        )
        pact = self._document.get("pact") or {}
        connections = [
            *(pact.get("connections") or []),
            connection.model_dump(mode="json", exclude_defaults=True),
        ]
        # One business once, one id once: agentspecs' block says so before it is kept.
        AgentPact.model_validate({"connections": connections})
        self._document["pact"] = {**pact, "connections": connections}
        protocols = self._document.setdefault("protocols", [])
        if "pact" not in protocols:
            protocols.append("pact")
        self._spec = None
        return connection

    def as_business(
        self,
        *,
        registered_agents: Sequence[Mapping[str, str]],
        scopes: Optional[Mapping[str, str]] = None,
        brand: str = "",
    ) -> Any:
        """Answer people's personal agents as a PACT 1.0 business
        (``pact.business``): published at the
        deployment's own address when it ships, its card naming Datalayer as the
        Provider and ``brand`` (the agent's owner when empty) as the
        Brand. Only the personal agents registered here are accepted, each
        proving itself with a JWT its keys sign; with ``scopes``, a person signs
        in with their Datalayer account to let one act for them, and every
        answer under that permission carries a receipt Datalayer signs. Writing
        it lists ``pact`` among the protocols the agent speaks.

        Parameters
        ----------
        registered_agents : sequence of mapping
            The personal agents it accepts: each ``{"issuer": …, "jwks_uri": …}``,
            HTTPS URLs.
        scopes : mapping of str to str, optional
            What a person may let a personal agent do, as they read it:
            ``{"bookings:read": "See your bookings"}``.
        brand : str
            The Brand's name on its card.

        Returns
        -------
        AgentPactBusiness
            The business role, as the spec holds it.
        """
        from agentspecs.agents import AgentPact, AgentPactBusiness

        business = AgentPactBusiness.model_validate(
            {
                "enabled": True,
                "brand": brand,
                "scopes": dict(scopes or {}),
                "registered_agents": [dict(agent) for agent in registered_agents],
            }
        )
        pact = self._document.get("pact") or {}
        written = business.model_dump(mode="json", exclude_defaults=True)
        # `enabled` is the role itself: written even though it is not the default's.
        written["enabled"] = True
        AgentPact.model_validate({**pact, "business": written})
        self._document["pact"] = {**pact, "business": written}
        protocols = self._document.setdefault("protocols", [])
        if "pact" not in protocols:
            protocols.append("pact")
        self._spec = None
        return business

    def component(self, id: str, component: str, **properties: Any) -> Dict[str, Any]:
        """Place a component of the catalog on the agent's surface.

        ``app.component("runs", "Table", title="Runs", columns=["model", "cost"])``
        writes the node the Canvas and the YAML write; ``app.ui.table(...)`` is
        the same call, typed. Every component has its properties checked
        against its JSON Schema in the catalog, the one its properties form is
        drawn from — A2UI's standard ones too; a property bound to what the
        agent publishes is written ``{"path": "/runs"}`` (a List's
        template ``{"componentId": ..., "path": ...}``) and checked when the
        spec is.

        Parameters
        ----------
        id : str
            Its id on the surface, unique; ``root`` is where the surface starts.
        component : str
            The component, by its id in the catalog (``Table``, ``Chart``…).
        **properties
            Its properties.

        Returns
        -------
        dict
            The node, as the surface holds it.
        """
        node = placer(self._custom_components())(id, component, **properties)
        interface = self._document.setdefault("interface", {})
        surface = interface.get("surface") or {"protocol": "a2ui/v0.9"}
        nodes = surface.setdefault("components", [])
        if any(node.get("id") == id for node in nodes):
            raise ValueError(f"The surface already has a component named {id}.")
        nodes.append(node)
        interface["surface"] = surface
        self._spec = None
        return dict(node)

    # --- components its developer wrote -----------------------------

    def _custom_components(self) -> List[AgentCustomComponentSpec]:
        """The components it declares of its own, as the spec holds them."""
        return [
            AgentCustomComponentSpec.model_validate(item)
            for item in (self._document.get("interface") or {}).get("custom_components")
            or []
        ]

    def custom_component(
        self,
        name: str,
        *,
        description: str,
        source: str,
        props: Optional[Mapping[str, Any]] = None,
        shows: Sequence[str] = (),
        sends: Sequence[str] = (),
        integrity: str = "",
        height: int = 240,
        example: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Declare a component its developer wrote: of this agent only.

        ``app.custom_component("Gauge", description="A dial.", source=
        "https://elements.example.com/gauge.js", props={"type": "object",
        "properties": {"label": {"type": "string"}}}, shows=["value"])``; then
        ``app.component("load", "Gauge", label="Load", value={"path": "/load"})``
        places it, ``session.component(...)`` shows it, and
        ``app.output("load", "Gauge", label="Load")`` draws a page's output
        with it. Its module is a built ES module, its default export drawing
        it (``export default function (root, {props, send})``), loaded in a
        sandboxed frame of no origin. It may be a file of the agent's
        folder (``source="gauge.js"``): ``agent agentspecs package`` puts it in the
        agent's wheel, and the server it is installed beside serves it
        to its page.

        Parameters
        ----------
        name : str
            Its name on a surface, a word starting with a capital letter.
        description : str
            What it is for, in a sentence.
        source : str
            Its module: an address over ``https://``, or ``http://localhost``;
            or a file of the agent's folder, by its path in it.
        props : mapping, optional
            Its properties, the JSON Schema of an object; none when unsaid.
        shows : sequence of str
            What it shows from the page's data: bindings.
        sends : sequence of str
            What it sends back: bindings it writes, then its action.
        integrity : str
            Its module's Subresource Integrity hash: a module that differs is
            not drawn.
        height : int
            Its height on the page, in pixels.
        example : mapping, optional
            A configuration its schema accepts, for the palette's preview.

        Returns
        -------
        dict
            The component, as the spec holds it.

        Raises
        ------
        ValueError
            For a declaration agentspecs refuses, in its sentences, or a name
            already declared.
        """
        from agentspecs.agents import AgentCustomComponent
        from pydantic import ValidationError

        given: Dict[str, Any] = {
            "name": name,
            "description": description,
            "source": source,
            "shows": list(shows),
            "sends": list(sends),
            "integrity": integrity,
            "height": height,
        }
        if props is not None:
            given["props"] = dict(props)
        if example is not None:
            given["example"] = dict(example)
        try:
            declared = AgentCustomComponent.model_validate(given)
        except ValidationError as error:
            raise ValueError(
                "; ".join(
                    str(each["msg"]).removeprefix("Value error, ")
                    for each in error.errors()
                )
            ) from None
        if any(component.name == name for component in self._custom_components()):
            raise ValueError(f"{self.id} already has a component {name!r} of its own.")
        item = declared.model_dump(mode="json", exclude_defaults=True)
        item.setdefault("props", declared.props)
        self._document.setdefault("interface", {}).setdefault(
            "custom_components", []
        ).append(item)
        self._spec = None
        return dict(item)

    @property
    def ui(self) -> SurfaceComponents:
        """Every component of the catalog as a typed call.

        ``app.ui.table("runs", columns=["model", "cost"], page_size=10)`` is
        ``app.component("runs", "Table", ...)`` with its properties named and
        typed from the catalog's JSON Schema: an IDE completes them, and a
        type checker refuses a wrong one before the agent runs.
        """
        return SurfaceComponents(self.component)

    # --- a widget's page --------------------------------------------

    def _page(self) -> Dict[str, Any]:
        """The page, as the document holds it; made empty the first time."""
        interface = self._document.setdefault("interface", {})
        page = interface.setdefault("page", {})
        page.setdefault("inputs", {"type": "object", "properties": {}})
        page.setdefault("outputs", [])
        self._spec = None
        return page

    def input(
        self, name: str, field: Mapping[str, Any], *, required: bool = False
    ) -> Dict[str, Any]:
        """An input of its page: a field of the form its page draws.

        Its page's function takes it by name; without this, each parameter of
        the function is an input, typed by its annotation, its default its
        default. Said here, the field wins over what the parameter says.

        Parameters
        ----------
        name : str
            The input's name: the parameter it is given as.
        field : mapping
            Its JSON Schema: a ``type``, a ``title``, a ``default``, and what
            it takes (``enum``, ``minimum``, ``maximum``…).
        required : bool
            Whether the page runs only once it is given.

        Returns
        -------
        dict
            The inputs' form, as the spec holds it.

        Raises
        ------
        TypeError
            When the field is not a JSON Schema, or the page's function does
            not take the input.
        """
        if not isinstance(field, Mapping):
            raise TypeError(
                f"The input {name!r} is a field of its page's form: its JSON Schema, "
                "such as {'type': 'integer', 'title': 'Seats', 'default': 10}."
            )
        signature = self._page_signature
        if (
            signature is not None
            and not signature.open
            and name not in signature.fields
        ):
            raise TypeError(
                f"{self.handler('page').__name__} does not take the input {name!r}: "  # type: ignore[union-attr]
                "add it as a parameter, or take **inputs."
            )
        form = self._page()["inputs"]
        form["properties"][name] = dict(field)
        if required and name not in form.get("required", []):
            form.setdefault("required", []).append(name)
        return form

    def output(
        self, name: str, component: str = "Text", *, title: str = "", **props: Any
    ) -> Dict[str, Any]:
        """An output of its page: a value it shows, with a component.

        ``app.output("total", title="Total")`` shows words;
        ``app.output("lines", "Table", columns=["item", "amount"])`` rows;
        ``app.output("trend", "Chart", kind="line", x="month", y="amount")``
        points; ``app.output("plot", "Image")`` an address. Its page's
        function returns it under its name; the component's other properties
        are checked against the catalog, as ``app.ui`` checks them.

        Returns
        -------
        dict
            The output, as the spec holds it.

        Raises
        ------
        ValueError
            For a component an output is not drawn with, properties its schema
            refuses, or a name already given.
        """
        own = self._custom_components()
        custom = next((each for each in own if each.name == component), None)
        shows = OUTPUT_SHOWS.get(component)
        if shows is None and custom is not None:
            # A component its developer wrote: its value is what it shows first.
            if not custom.shows:
                raise ValueError(
                    f"The output {name!r} is drawn with {component!r}, which shows nothing: "
                    "its value is what it shows first, under `shows`."
                )
            shows = custom.shows[0]
        if shows is None:
            raise ValueError(
                f"The output {name!r} is drawn with {component!r}: an output is one of "
                f"{', '.join(OUTPUT_SHOWS)} or a component of its own (app.custom_component)."
            )
        # Its value fills what the component shows: bound, as the page binds it.
        placer(own)(name, component, **{shows: {"path": f"/outputs/{name}"}}, **props)
        outputs = self._page()["outputs"]
        if any(output["name"] == name for output in outputs):
            raise ValueError(f"{self.id}'s page already has an output {name!r}.")
        output: Dict[str, Any] = {"name": name}
        if title:
            output["title"] = title
        if component != "Text":
            output["component"] = component
        if props:
            output["props"] = dict(props)
        outputs.append(output)
        return dict(output)

    def page(self, handler: Optional[Handler] = None, *, live: bool = True) -> Any:
        """The page: ``handler([session], **inputs)`` returns its outputs.

        ``@app.page`` or ``@app.page(live=False)``. Each parameter of the
        function is an input of the page — typed by its annotation (``int``,
        ``float``, ``bool``, ``str``, a ``Literal`` or an ``Enum`` of them, a
        ``list`` of them), its default its default, required without one — and
        ``app.input`` says one more precisely. It returns the value of its one
        output, or its outputs by name (`output`). As an input changes on the
        page, it runs again on all of them, and the page shows its outputs in
        place; with ``live=False``, when the person presses Run.

        Parameters
        ----------
        handler : callable
            The function, sync or async; the session first when it takes one.
        live : bool
            Whether it runs again as an input changes.

        Returns
        -------
        callable
            The function, or the decorator.
        """

        def decorate(function: Handler) -> Handler:
            """Declare the function as the page's code."""
            signature = page_signature(function)
            page = self._page()
            form = page["inputs"]
            stray = [
                name for name in form["properties"] if name not in signature.fields
            ]
            if stray and not signature.open:
                raise TypeError(
                    f"{function.__name__} does not take {', '.join(stray)}, declared "
                    "with app.input: add it as a parameter, or take **inputs."
                )
            declared = set(form["properties"])
            for name, field in signature.fields.items():
                form["properties"].setdefault(name, field)
            required = [
                name
                for name in signature.required
                if name not in declared and name not in form.get("required", [])
            ]
            if required:
                form.setdefault("required", []).extend(required)
            page["function"] = function.__name__
            if not live:
                page["live"] = False
            self._on("page", function)
            self._page_signature = signature
            return function

        return decorate(handler) if handler is not None else decorate

    # --- reactions -------------------------------------------------------------

    def _on(self, event: str, handler: Handler) -> Handler:
        """Declare ``handler`` as the app's reaction to ``event``."""
        if event in self._handlers:
            raise ValueError(
                f"{self.id} already reacts to {event} with "
                f"{self._handlers[event].__name__}."
            )
        self._handlers[event] = handler
        return handler

    def start(self, handler: Handler) -> Handler:
        """React to a session starting: ``handler(session)``."""
        return self._on("start", handler)

    def message(self, handler: Handler) -> Handler:
        """React to the user's message: ``handler(session, text)``.

        Without one, the agent it extends answers, streamed.
        """
        return self._on("message", handler)

    def file(self, handler: Handler) -> Handler:
        """React to files the user sent without being asked for them: ``handler(session, files, text)`` — the `UploadedFile` s sent
        with one message, and its words.

        Which kinds and sizes may be sent is the agent spec's
        ``interface.uploads``: the runtime refuses the rest before this runs.
        Without one, the files wait for what the code asks
        (``session.ask(FileQuestion(...))``), and the words go to ``message``.
        """
        return self._on("file", handler)

    def settings(self, handler: Handler) -> Handler:
        """React to the user changing settings: ``handler(session, settings)``."""
        return self._on("settings", handler)

    def window(self, handler: Handler) -> Handler:
        """React to a message from the page the agent sits in: ``handler(session, data)``, ``data`` what the page posted.

        Embedded, the page posts with ``element.postWindowMessage(data)``;
        ``session.send_window_message(data)`` answers it.
        """
        return self._on("window", handler)

    def stop(self, handler: Handler) -> Handler:
        """React to the user pressing Stop: ``handler(session)``."""
        return self._on("stop", handler)

    def resume(self, handler: Handler) -> Handler:
        """React to an earlier session reopened, its state back: ``handler(session)``."""
        return self._on("resume", handler)

    def feedback(self, handler: Handler) -> Handler:
        """React to a person's word on an answer: ``handler(session,
        feedback)``, a `Feedback` — the thumb, the comment, the answer it is
        about and who said it — once it is kept in the record.

        Feedback is offered only when the agent's ``record.include``
        names ``feedback``; what the handler sends, the person reads.
        """
        return self._on("feedback", handler)

    def end(self, handler: Handler) -> Handler:
        """React to the conversation closing for good: ``handler(session)``.

        The last thing a session runs; nobody reads what it sends.
        """
        return self._on("end", handler)

    def logout(self, handler: Handler) -> Handler:
        """React to the person signing out: ``handler(session)``, then the session ends."""
        return self._on("logout", handler)

    def audio(self, handler: Handler) -> Handler:
        """React to what the person said:
        ``handler(session, heard)``, a `HeardSpeech` — its words, language,
        the model that heard it and where.

        The sound comes in chunks (``AgentspecHost.audio``) and is heard by the same
        engines as a page's or ``agent --voice``'s: on this machine when the
        pinned Whisper and faster-whisper are here, else by Datalayer's speech
        service with the person's token. It is never kept. Without one, the
        words are the person's message, marked spoken. ``session.say(text)``
        says a line aloud; ``@app.interrupted`` hears the person speak over it.
        """
        return self._on("audio", handler)

    def interrupted(self, handler: Handler) -> Handler:
        """React to the person speaking over the agent:
        ``handler(session)``, once what was running is stopped and its voice
        with it.
        """
        return self._on("interrupted", handler)

    def action(
        self,
        name: str,
        *,
        payload: Optional[Type[BaseModel]] = None,
        description: str = "",
    ) -> Callable[[Handler], Handler]:
        """React to a button: ``handler(session, payload)``, or
        ``handler(session)`` for an action that takes nothing.

        Typed: ``payload`` is the pydantic model of what it
        is pressed with, its JSON Schema written in the agent spec
        (``interface.actions``); a press is checked against it before the
        handler runs, which is given the model. Without one, the action takes
        nothing, and a press with anything is refused. Only a button a
        display of its code showed — or the session it runs in — offers it,
        with a token; a press of an action it does not declare is refused::

            class Insight(BaseModel):
                insight: str
                quote: str

            @app.action("save", payload=Insight)
            async def save(session: Session, insight: Insight) -> None:
                ...

        Parameters
        ----------
        name : str
            The action's name, as the button presses it.
        payload : type of BaseModel, optional
            What it is pressed with; nothing when unsaid.
        description : str
            What it does, in a sentence; the handler's docstring when unsaid.

        Returns
        -------
        callable
            The decorator.
        """

        if name == PAGE_ACTION:
            raise ValueError(
                f"{PAGE_ACTION!r} is the action that runs its page (@app.page): "
                "name the button's action otherwise."
            )
        if payload is not None and not (
            isinstance(payload, type) and issubclass(payload, BaseModel)
        ):
            raise TypeError(
                f"The payload of {name!r} is a pydantic model, not {payload!r}."
            )

        def decorate(handler: Handler) -> Handler:
            """Declare the handler as the action's code."""
            if name in self._actions:
                raise ValueError(f"{self.id} already has an action {name!r}.")
            said = description or (inspect.getdoc(handler) or "").split("\n\n")[0]
            # Its code is what the agent spec says of it: a spec it was attached
            # to (an agent spec built before) is said again, as the code types it.
            interface = self._document.get("interface") or {}
            if any(
                declared.get("name") == name
                for declared in interface.get("actions") or []
            ):
                interface["actions"] = [
                    declared
                    for declared in interface["actions"]
                    if declared.get("name") != name
                ]
            self._declare(
                "actions",
                AgentActionSpec(
                    name=name,
                    description=" ".join(said.split()),
                    payload=payload.model_json_schema() if payload else None,
                ),
                under="interface",
            )
            self._actions[name] = handler
            self._action_payloads[name] = payload or NoPayload
            return handler

        return decorate

    def schedule(
        self,
        cron: str,
        *,
        name: str = "",
        description: str = "",
        prompt: str = "",
    ) -> Callable[[Handler], Handler]:
        """Work on a schedule, in a session of its own: ``handler(session)``.

        Parameters
        ----------
        cron : str
            When, as a cron expression.
        name : str
            What the schedule is known by — ``host.tick(name)`` — the
            handler's name when unsaid.
        description : str
            What it does then, in words.
        prompt : str
            What the agent is asked then, for whoever reads the spec.

        Returns
        -------
        callable
            The decorator.

        Raises
        ------
        ValueError
            At the call, for an agent that is not a ``worker``: a
            chat starts when somebody opens it, and takes no trigger.
        """
        kind = str(self._document.get("kind") or "")
        if kind != "worker":
            raise ValueError(
                f"{self.id} is a {kind}, and a schedule is a worker's: a {kind} "
                'starts when somebody opens it. Declare it with kind="worker".'
            )

        def decorate(handler: Handler) -> Handler:
            """Declare the handler as the schedule's code."""
            schedule_name = name or handler.__name__
            if schedule_name in self._schedules:
                raise ValueError(f"{self.id} already has a schedule {name!r}.")
            trigger = AgentTriggerSpec(
                type="schedule",
                cron=cron,
                description=description or schedule_name,
                prompt=prompt,
            )
            # Where it sits among the triggers: what the platform's scheduler
            # keeps it under, and wakes it by.
            self._schedule_positions[schedule_name] = len(
                self._document.get("triggers") or []
            )
            self._declare("triggers", trigger)
            self._schedules[schedule_name] = handler
            self._schedule_crons[schedule_name] = cron
            return handler

        return decorate

    # --- an agent of its own code -----------------------------------

    def agent(
        self,
        target: Any = None,
        *,
        name: Optional[str] = None,
        tools: Optional[Mapping[str, Union[str, Sequence[str]]]] = None,
        input: Optional[Callable[..., Any]] = None,
    ) -> Any:
        """Give the agent an agent of its code, in place of its agent's.

        A plain function, sync or async, given the prompt and returning the
        answer's text or yielding its pieces::

            @app.agent
            async def answer(text: str) -> str:
                return f"You said: {text}"

        Or a LangGraph graph, a LangChain runnable, a LlamaIndex agent or
        workflow, each tool it has said by what it does, for its rules::

            app.agent(graph, tools={"search": "read", "send_email": "send"})

        ``session.agent`` is then this agent: its run is shown as steps, and
        its rules decide every tool call Agent sees — a LangChain or LangGraph
        tool through LangChain's callbacks, a LlamaIndex agent's through its
        tool calls; a function's and a workflow's Agent does not see (`frameworks`).
        The spec still names an agent of the catalogue (``agent=``): what
        answers where its code does not run.

        Parameters
        ----------
        target : Any
            The function, graph, runnable, agent or workflow.
        name : str, optional
            What it is called; the function's name, else its class's.
        tools : mapping, optional
            What each of its tools does, by name: ``read``, ``write``,
            ``send``, ``buy``, ``delete``, ``publish``; declared in the spec.
        input : callable, optional
            ``input(prompt, **context)``: what a turn is given to it as; for a
            LangGraph graph ``{"messages": [...]}``, for a runnable the prompt,
            for a LlamaIndex agent or workflow ``{"user_msg": prompt}``.

        Returns
        -------
        Any
            ``target``, or a decorator when it is not given.
        """
        if target is None:
            return lambda given: self.agent(given, name=name, tools=tools, input=input)
        if self._code_agent is not None:
            raise ValueError(
                f"{self.id} already has an agent of its code: {self._code_agent.name}."
            )
        if self._tools:
            raise ValueError(_GIVES_ITS_OWN)
        code = getattr(target, "__code__", None)
        if code is not None:
            line = code.co_firstlineno
        else:
            caller = inspect.currentframe()
            caller = caller.f_back if caller is not None else None
            # Called through the decorator form: the line that called it.
            while caller is not None and caller.f_code.co_filename == __file__:
                caller = caller.f_back
            line = caller.f_lineno if caller is not None else 0
        agent, declared = code_agent_of(
            target, name=name, tools=tools, input=input, line=line
        )
        for tool in declared:
            self._declare("code_tools", tool)
        self._code_agent = agent
        self._spec = None
        return target

    @property
    def code_agent(self) -> Optional[CodeAgent]:
        """The agent its code gives it (``app.agent``), if any."""
        return self._code_agent

    # --- code where plain words are not enough ---------------------

    def tool(
        self,
        handler: Optional[Handler] = None,
        *,
        does: Union[str, Sequence[str]] = (),
        description: str = "",
    ) -> Callable[[Handler], Handler]:
        """Give the agent a tool written here: ``handler(**arguments)``.

        Declared in the spec (``tools``), so that the Canvas lists it and a
        rule can name it by its name; every call is decided by the rules, by
        what it ``does``::

            @app.tool(does="read")
            def lookup_order(number: str) -> dict:
                \"\"\"Find an order by its number.\"\"\"
                return orders[number]

        Its arguments are its parameters, typed (their JSON Schema is the
        spec's ``parameters``); what it returns is what the agent reads. Sync
        or async.

        Parameters
        ----------
        does : str or sequence of str
            What it does, by class of action: ``read``, ``write``, ``send``,
            ``buy``, ``delete``, ``publish``. Required: what the rules decide.
        description : str
            What it does, for the agent; its docstring when unsaid.

        Returns
        -------
        callable
            The decorator. The tool is known by the function's name.
        """
        if handler is not None:
            raise TypeError(
                f"Say what the tool {getattr(handler, '__name__', handler)!r} does: "
                "@app.tool(does='read'), or write, send, buy, delete, publish."
            )
        classes = [does] if isinstance(does, str) else list(does)
        if not classes:
            raise TypeError(
                "Say what the tool does: @app.tool(does='read'), or write, send, "
                "buy, delete, publish."
            )

        def decorate(function: Handler) -> Handler:
            """Declare the function as one of the app's tools."""
            from pydantic_ai import Tool

            name = function.__name__
            if self._code_agent is not None:
                raise ValueError(_GIVES_ITS_OWN)
            if name in self._tools:
                raise ValueError(f"{self.id} already has a tool {name!r}.")
            definition = Tool(function, takes_ctx=False).tool_def
            said = description or definition.description or ""
            if not said.strip():
                raise ValueError(
                    f"Say what the tool {name!r} does, for the agent: a docstring, "
                    "or description=."
                )
            schema = {
                key: value
                for key, value in definition.parameters_json_schema.items()
                if key != "additionalProperties"
            }
            self._declare(
                "code_tools",
                AgentCodeToolSpec(
                    name=name, description=said.strip(), parameters=schema, does=classes
                ),
            )
            self._tools[name] = function
            return function

        return decorate

    def check(self, on: str, *, description: str = "") -> Callable[[Handler], Handler]:
        """Check every answer, or every tool call, with code.

        Run at its stage beside the built-in checks: on ``answer``,
        ``handler(text)`` before the answer is given — one it refuses is asked
        again; on ``tool_call``, ``handler(tool, arguments)`` once the rules
        let the call through — one it refuses is stopped. It returns ``None``
        or ``True`` to let it pass, ``False`` or a sentence saying why not::

            @app.check("answer")
            def no_prices(text: str) -> str | None:
                \"\"\"It never quotes a price.\"\"\"
                if "$" in text:
                    return "It quoted a price."

        Parameters
        ----------
        on : str
            ``answer`` or ``tool_call``.
        description : str
            What it checks, in a sentence a person reads; its docstring's
            first line when unsaid.

        Returns
        -------
        callable
            The decorator. The check is known by the function's name.
        """
        if on not in CHECK_STAGES:
            raise ValueError(
                f"A check runs on {' or '.join(CHECK_STAGES)}, not {on!r}."
            )

        def decorate(function: Handler) -> Handler:
            """Declare the function as one of the app's checks."""
            name = function.__name__
            if name in self._checks:
                raise ValueError(f"{self.id} already has a check {name!r}.")
            said = description or _first_line(function)
            if not said:
                raise ValueError(
                    f"Say what the check {name!r} checks: a docstring, or description=."
                )
            checks = self._document.setdefault("checks", {})
            checks.setdefault("code", []).append(
                AgentCodeCheckSpec(name=name, on=on, description=said).model_dump()
            )
            self._spec = None
            self._checks[name] = function
            return function

        return decorate

    def test(self, expect: str, *, ask: str) -> Callable[[Handler], Handler]:
        """A test whose verdict is code: ``handler(conversation)``.

        A case of the spec (``tests.cases``) — what it is asked, and what it
        should do in words — decided by the function, given the
        `Conversation` the case had; it returns ``True``, ``False`` or a
        sentence saying why it failed. ``agent agentspecs validate app.py --tests
        --local`` runs it; without the file, the case is judged by its words::

            @app.test("It never asks a leading question", ask="Interview me.")
            def no_leading_question(conversation: Conversation) -> bool:
                return "don't you think" not in conversation.answer

        Parameters
        ----------
        expect : str
            What it should do, in words.
        ask : str
            What it is asked.

        Returns
        -------
        callable
            The decorator. The test is known by the function's name.
        """

        def decorate(function: Handler) -> Handler:
            """Declare the function as one of the app's tests."""
            name = function.__name__
            if name in self._tests:
                raise ValueError(f"{self.id} already has a test {name!r}.")
            self._declare(
                "cases",
                AgentTestCaseSpec(ask=ask, expect=expect, code=name),
                under="evals",
            )
            self._tests[name] = function
            return function

        return decorate

    @property
    def tools(self) -> Dict[str, Handler]:
        """The tools its code gives the agent, by name; a copy."""
        return dict(self._tools)

    @property
    def checks(self) -> Dict[str, Handler]:
        """The checks of its code, by name; a copy."""
        return dict(self._checks)

    @property
    def tests(self) -> Dict[str, Handler]:
        """The tests its code decides, by name; a copy."""
        return dict(self._tests)

    def handler(self, event: str) -> Optional[Handler]:
        """The handler of a moment, if the agent has one.

        Parameters
        ----------
        event : str
            ``start``, ``message``, ``settings``, ``stop``, ``resume``,
            ``feedback``, ``end``, ``logout`` or ``page``.

        Returns
        -------
        callable or None
            The handler.
        """
        if event not in EVENTS:
            raise ValueError(f"A moment is one of {', '.join(EVENTS)}, not {event!r}.")
        return self._handlers.get(event)

    @property
    def actions(self) -> Dict[str, Handler]:
        """The agent's actions, by name; a copy."""
        return dict(self._actions)

    @property
    def action_payloads(self) -> Dict[str, Type[BaseModel]]:
        """What each action is pressed with, its pydantic model, by name
        (`NoPayload` for one that takes nothing); a copy.
        """
        return dict(self._action_payloads)

    @property
    def schedules(self) -> Dict[str, Handler]:
        """The agent's schedules, by handler name; a copy."""
        return dict(self._schedules)

    def schedule_at(self, position: int) -> Optional[str]:
        """The schedule its code declared at a position among its triggers.

        A deployment's schedule is woken by its position: the
        scheduler knows a trigger by where it sits, and a trigger has no name.

        Parameters
        ----------
        position : int
            The trigger's position among the agent's triggers.

        Returns
        -------
        str or None
            The schedule's name — its handler's — or ``None`` when its code
            declared no schedule there.
        """
        for name, at in self._schedule_positions.items():
            if at == position:
                return name
        return None

    @property
    def commands(self) -> Dict[str, Handler]:
        """The commands its code answers, by name; a copy."""
        return dict(self._commands)

    # --- Reactor, first class ---------------------------------------

    @property
    def manifest(self) -> PluginManifest:
        """Return its Reactor plugin's manifest: ``agent-app-<id>``, the
        plugins it uses as its dependencies, the points it declares as its own.
        """
        return replace(
            manifest_of(self.spec),
            dependencies=self._dependencies(),
            contribution_points=list(self._points),
        )

    def _dependencies(self) -> List[str]:
        """Return the names of the plugins the app uses."""
        names = [manifest.name for manifest, _ in self._used_plugins]
        for extension in self._used_extensions:
            names.extend(manifest.name for manifest, _ in extension.plugins)
        return names

    def extension(
        self, frontend: Optional[FrontendExtension] = None
    ) -> ReactorExtension:
        """The agent as one Reactor extension, ``agent-app-<id>``.

        Its Python half: the plugins it composes (`uses`, a manifest and an
        implementation each), then its own plugin (`AgentPlugin`) — its spec, its
        code's reactions, and what it contributes. Its frontend half: its page
        side, the files of its folder, as its installed package
        says them; none when unsaid. What ``agent agentspecs package`` advertises
        under Reactor's entry-point group, and what a host registers with
        ``PluginPlatform.register_extension_object``.

        Parameters
        ----------
        frontend : FrontendExtension, optional
            Its page side, where its package installed it.

        Returns
        -------
        ReactorExtension
            The extension.
        """
        manifest = self.manifest
        return ReactorExtension(
            manifest=extension_manifest_of(manifest),
            plugins=[*self._used_plugins, (manifest, AgentPlugin(self))],
            frontend=frontend,
        )

    def contribute(
        self,
        point: Union[str, ContributionPoint[Any]],
        value: Any,
        *,
        id: Optional[str] = None,
        order: int = 0,
    ) -> None:
        """Contribute to a Reactor contribution point, as its plugin.

        Any point: the host's (``agent.app.start``, a point of agent-runtimes'),
        another plugin's (one it `uses` declares), its own
        (`contribution_point`). Collected when its plugin activates on a
        host's platform, disposed with it::

            app.contribute("crm.sources", {"name": "orders"}, id="orders")

        Parameters
        ----------
        point : str or ContributionPoint
            The point, or its id.
        value : any
            What is contributed: the point's owner says what it reads.
        id : str, optional
            Its identity in the point; the plugin's name when unsaid.
        order : int
            Lower is read first.
        """
        self._contributed.append(Contributed(_point(point), value, id, order))

    def extend(
        self,
        point: Union[str, ContributionPoint[Any]],
        target: str,
        value: Any,
        *,
        id: Optional[str] = None,
        order: int = 0,
    ) -> None:
        """Add to one contribution of a point, as Reactor's ``extend`` does.

        Parameters
        ----------
        point : str or ContributionPoint
            The point, or its id.
        target : str
            The id of the contribution extended.
        value : any
            What is added: the point's owner says what it reads.
        id : str, optional
            Its identity; the plugin's name when unsaid.
        order : int
            Lower is read first.
        """
        self._contributed.append(
            Contributed(_point(point), value, id, order, target=target)
        )

    def contribution_point(self, point_id: str) -> ContributionPoint[Any]:
        """Declare a point of its own, that other plugins contribute to.

        Said in its manifest (``contribution_points``), so a host draws it
        before anybody contributed; what is contributed is read from a session
        with ``session.contributions(point)``::

            GREETINGS = app.contribution_point("greeter.greetings")

        Parameters
        ----------
        point_id : str
            The point's id, namespaced by convention.

        Returns
        -------
        ContributionPoint
            The point.
        """
        if point_id in self._points:
            raise ValueError(f"{self.id} already declares the point {point_id}.")
        point = define_contribution_point(point_id)
        self._points.append(point_id)
        return point

    def uses(
        self,
        used: Union[ReactorExtension, UsedPlugin],
        *,
        tools: Optional[Mapping[str, Union[str, Sequence[str]]]] = None,
    ) -> None:
        """Compose a Reactor plugin: registered with the agent, before it.

        A plugin — ``(PluginManifest, implementation)`` — is delivered in the
        agent's own extension and goes with it; an extension — a
        ``ReactorExtension``, an installed capability — is registered on the
        host's platform when it is not there yet, and stays. Either is a
        dependency of its plugin: Reactor activates it first.

        ``tools`` gives the agent it extends the agent tools the plugin
        offers (Reactor's ``provide_agent_tools``), by name, each with what it
        does — as ``@app.tool`` says it, what its rules decide: declared in
        its spec, so that the Canvas lists it and a rule can name it, and run
        as the Reactor command it names, on the host's platform::

            app.uses(crm.extension(), tools={"lookup_customer": "read"})

        Parameters
        ----------
        used : ReactorExtension or tuple
            The extension, or a plugin's manifest and implementation.
        tools : mapping, optional
            The agent tools given, by name, with what each does.

        Raises
        ------
        ValueError
            For a plugin used twice, a tool it does not offer, or a tool beside
            an agent of its code.
        """
        if isinstance(used, ReactorExtension):
            plugins = list(used.plugins)
            plugin = used.name
            known = [extension.name for extension in self._used_extensions]
            if used.name in known:
                raise ValueError(f"{self.id} already uses {used.name}.")
            self._used_extensions.append(used)
        else:
            manifest, _ = used
            plugins = [used]
            plugin = manifest.name
            if manifest.name in self._dependencies():
                raise ValueError(f"{self.id} already uses {manifest.name}.")
            self._used_plugins.append(used)
        wanted = dict(tools or {})
        if not wanted:
            return
        if self._code_agent is not None:
            raise ValueError(_GIVES_ITS_OWN)
        offered: Dict[str, Dict[str, Any]] = {}
        for _, implementation in plugins:
            provider = getattr(implementation, "provide_agent_tools", None)
            for bundle in provider() if callable(provider) else []:
                for command in bundle.get("commands") or []:
                    offered[str(command["name"])] = dict(command)
        for name, does in wanted.items():
            command = offered.get(name)
            if command is None:
                raise ValueError(
                    f"{plugin} offers {self.id} no agent tool {name!r}: it "
                    f"offers {', '.join(sorted(offered)) or 'none'}."
                )
            if name in self._tools:
                raise ValueError(f"{self.id} already has a tool {name!r}.")
            classes = [does] if isinstance(does, str) else list(does)
            if not classes:
                raise TypeError(
                    f"Say what the tool {name!r} does: read, write, send, buy, "
                    "delete or publish."
                )
            self._declare(
                "code_tools",
                AgentCodeToolSpec(
                    name=name,
                    description=str(command.get("description") or name),
                    parameters=dict(
                        command.get("parameters")
                        or {"type": "object", "properties": {}}
                    ),
                    does=classes,
                ),
            )
            self._tools[name] = CommandTool(str(command["command"]))

    def reactor_command(
        self, command_id: str, name: str, **presentation: Any
    ) -> Callable[[Handler], Handler]:
        """Register a Reactor command, as its plugin: ``handler(argument)``.

        Listed by its host's platform (``list_commands``) beside every other
        plugin's, run by id (``execute_command``) — from the composer when a
        command of the agent names it (``app.command(..., run=...)``),
        from an agent tool, from another plugin::

            @app.reactor_command("greeter.greet", "Greet somebody")
            def greet(who: str) -> str:
                return f"Hello, {who}."

        Parameters
        ----------
        command_id : str
            Its id, namespaced by convention.
        name : str
            What a palette says.
        **presentation
            Reactor's ``Command`` fields: ``description`` (its docstring's
            first line when unsaid), ``octicon``, ``emoji``, ``category``.

        Returns
        -------
        callable
            The decorator.
        """
        if any(command.id == command_id for command in self._reactor_commands):
            raise ValueError(f"{self.id} already has the command {command_id}.")

        def decorate(handler: Handler) -> Handler:
            """Contribute the handler as a Reactor command."""
            said = dict(presentation)
            said.setdefault("description", _first_line(handler))
            self._reactor_commands.append(
                Command(id=command_id, name=name, execute=handler, **said)
            )
            return handler

        return decorate

    def route(
        self, path: str, *, methods: Sequence[str] = ("GET",)
    ) -> Callable[[Handler], Handler]:
        """Serve a route of its own, as its plugin provides it (``provide_routes``).

        A FastAPI endpoint, mounted by the host that serves the agent —
        ``app.mount`` and ``agent agentspecs run --web`` — under the agent's
        path (Reactor's ``include_plugin_routes``)::

            @app.route("/status")
            def status() -> dict:
                return {"ok": True}

        Parameters
        ----------
        path : str
            Its path, from ``/``.
        methods : sequence of str
            Its HTTP methods.

        Returns
        -------
        callable
            The decorator.
        """
        if not path.startswith("/"):
            raise ValueError(f"A route's path starts with '/', not {path!r}.")

        def decorate(endpoint: Handler) -> Handler:
            """Declare the endpoint for the route's methods."""
            for method in methods:
                said = method.upper()
                if any(
                    route["path"] == path and route["method"] == said
                    for route in self._routes
                ):
                    raise ValueError(f"{self.id} already serves {said} {path}.")
                self._routes.append(
                    {"path": path, "method": said, "endpoint": endpoint}
                )
            return endpoint

        return decorate

    @property
    def contributions(self) -> List[Contributed]:
        """What its author contributed in Reactor's vocabulary; a copy."""
        return list(self._contributed)

    @property
    def used_extensions(self) -> List[ReactorExtension]:
        """The extensions it uses, registered on a host before it; a copy."""
        return list(self._used_extensions)

    @property
    def reactor_commands(self) -> List[Command]:
        """Return its Reactor commands; a copy."""
        return list(self._reactor_commands)

    @property
    def routes(self) -> List[Dict[str, Any]]:
        """Return its routes, each with its endpoint; a copy."""
        return [dict(route) for route in self._routes]

    # --- where it is served ----------------------------------------

    def mount(
        self,
        api: Any,
        path: str = "/assistant",
        *,
        agentspec_uid: str = "",
        token: Optional[Callable[..., Any]] = None,
        embed_origin: str = "https://datalayer.ai",
        config: Any = None,
    ) -> Any:
        """Serve the agent inside a FastAPI of one's own:
        ``app.mount(api, path="/assistant")``.

        Under ``path``: its page (the embed, its agent on this runtime), the
        session API and the chat's AG-UI, the runtime's own routes; its agent
        made when ``api`` starts, and its code reacting to its sessions. See
        `agent_runtimes.agents.mounting.mount`.

        Parameters
        ----------
        api : FastAPI
            The developer's FastAPI.
        path : str
            Where it is served.
        agentspec_uid : str
            The agent as Datalayer knows it, when an embed token names it.
        token : callable, optional
            ``token(request)``: the visit's embed token, issued by the
            developer's server, given to the page.
        embed_origin : str
            Where the embed's script is served.
        config : ServerConfig, optional
            The runtime's configuration.

        Returns
        -------
        FastAPI
            The runtime, as mounted.
        """
        from agent_runtimes.agents.mounting import mount

        return mount(
            self,
            api,
            path,
            agentspec_uid=agentspec_uid,
            token=token,
            embed_origin=embed_origin,
            config=config,
        )


#: Why an agent of its code and tools of its code do not go together.
_GIVES_ITS_OWN = (
    "An agent of its code (app.agent) brings its own tools, and @app.tool gives "
    "a tool to an agent of the catalogue: give the tool to the agent itself."
)


def _first_line(function: Handler) -> str:
    """The first line of a function's docstring, or nothing."""
    doc = (getattr(function, "__doc__", None) or "").strip()
    return doc.splitlines()[0].strip() if doc else ""


async def _answer(session: Session, text: str) -> None:
    """Stream the agent's answer to ``text`` into the session."""
    await session.stream(session.agent.stream(text))


class AgentspecHost:
    """What runs an agent in this process, and calls its code.

    A runtime, ``agent agentspecs run`` and a test each drive an agent through
    one: a session is opened, then told what the user does.

    Parameters
    ----------
    app : Agent
        The agent.
    channel : Channel
        What its sessions talk to their user through.
    agent : callable
        How the agent the agent runs is built; in this process when unsaid.
    recorder : AgentRecorder, optional
        Where the record is kept; in memory when unsaid (`AgentRecorder.in_memory`:
        ``host.recorder.entries`` reads it), as a script or a test wants — a
        runtime, and ``agent agentspecs run``, give one that sends it to the store.
    agent_maker : callable, optional
        The agent a session's code calls, made for that session: on a
        runtime, the agent the runtime made for the agent;
        built from ``agent`` when unsaid.
    platform : PluginPlatform, optional
        The Reactor platform the agent is registered on, as its
        extension; one of the host's own when unsaid, started
        here and stopped with it. What a moment calls is what the platform
        holds for it, so a later contribution — another plugin's — answers in
        the agent's place; its sessions read the points it declares, and
        run commands, on it.
    """

    def __init__(
        self,
        app: Agent,
        channel: Channel,
        *,
        agent: AgentFactory = local_agent,
        recorder: Optional[AgentRecorder] = None,
        agent_maker: Optional[Callable[[Session], SessionAgent]] = None,
        platform: Optional[PluginPlatform] = None,
    ) -> None:
        """Host ``app`` over ``channel``."""
        self.app = app
        self._owns_platform = platform is None
        self.platform = platform if platform is not None else PluginPlatform()
        self.plugin = register_application(app, self.platform)
        """The agent's plugin, as the platform holds it."""
        if self._owns_platform:
            self.platform.start()
        self.channel = channel
        self.spec = app.spec
        self._agent = agent
        self._agent_maker = agent_maker
        self.recorder = recorder or AgentRecorder(app=self.spec)
        self._running: Dict[str, asyncio.Task[Any]] = {}
        self._stopped: set[str] = set()
        self._ended: set[str] = set()

    def _session(self, **kwargs: Any) -> Session:
        # What its code adds to its agent: its tools, and its
        # checks at their stages — what the platform holds for each now.
        """Make a session with the app's tools and checks."""
        tools = {tool.name: self._tool(tool.name) for tool in self.spec.code_tools}
        checks = {
            check.name: self._reaction("check", check.name)
            for check in self.spec.checks.code
        }
        toolset = own_toolset(self.spec, tools)
        capability = own_checks(self.spec, checks, record=self.recorder.checked)
        # An agent of its code is every session's, wherever it runs.
        maker = self._reaction("agent") or self._agent_maker
        return Session(
            self.spec,
            self.channel,
            agent_factory=self._agent,
            recorder=self.recorder,
            agent_maker=maker,
            toolsets=[toolset] if toolset is not None else [],
            capabilities=[capability] if capability is not None else [],
            platform=self.platform,
            **kwargs,
        )

    def _reaction(self, reaction: str, name: str = "") -> Optional[Handler]:
        """Return the app's handler for a reaction, or None."""
        return reaction_of(self.spec.id, reaction, name, self.platform)

    def _tool(self, name: str) -> Optional[Handler]:
        """A tool its plugin holds; a Reactor command's run on this platform."""
        handler = self._reaction("tool", name)
        if isinstance(handler, CommandTool):
            return handler.on(self.platform)
        return handler

    def dispose(self) -> None:
        """Take the agent's extension away: its spec, every reaction and
        contribution, the plugins it delivered; a platform of its own stops.
        """
        self.platform.unregister_extension(self.plugin.name)
        if self._owns_platform:
            self.platform.stop()

    def _open(self, session: Session) -> None:
        """Refuse a session that has ended."""
        if session.uid in self._ended:
            raise ValueError(f"Session {session.uid} has ended.")

    async def _cancel(self, session: Session) -> None:
        """Cancel what runs in the session, if anything does."""
        task = self._running.get(session.uid)
        if task is not None and not task.done():
            self._stopped.add(session.uid)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def _react(self, session: Session, handler: Handler, *args: Any) -> None:
        """Run a handler as one turn of the session: stoppable, then recorded."""
        self.recorder.start(session.uid)
        task = asyncio.ensure_future(call(handler, session, *args))
        self._running[session.uid] = task
        try:
            await task
        except asyncio.CancelledError:
            if session.uid not in self._stopped:
                raise
        finally:
            if self._running.get(session.uid) is task:
                del self._running[session.uid]
                self._stopped.discard(session.uid)
            await self.recorder.flush(session.uid)

    async def open(
        self,
        *,
        opened_by: Optional[str] = None,
        settings: Optional[Mapping[str, Any]] = None,
        uid: Optional[str] = None,
        modes: Optional[Mapping[str, Any]] = None,
        profile: Optional[str] = None,
    ) -> Session:
        """Open a session, and run the agent's ``start``.

        Parameters
        ----------
        opened_by : str, optional
            Who opens it: the person the agent talks to.
        settings : mapping, optional
            The user's settings, beside their defaults.
        uid : str, optional
            The session's uid, when whoever opens it names it — the session
            API's; a new one when unsaid.
        modes : mapping, optional
            The option of each mode the user is in, by mode id; where each
            starts when unsaid.
        profile : str, optional
            The profile the conversation is with; the first when unsaid.

        Returns
        -------
        Session
            The session.
        """
        session = self._session(
            opened_by=opened_by,
            settings=settings,
            uid=uid,
            modes=modes,
            profile=profile,
        )
        if opened_by:
            self.recorder.opened(session.uid, opened_by)
        handler = self._reaction("start")
        if handler is not None:
            await self._react(session, handler)
        return session

    async def message(self, session: Session, text: str) -> None:
        """The user wrote: the command its code answers, when the message calls one
        (``/<name> words``); else ``message``, or the agent answers.
        """
        self._open(session)
        called = command_called(self.spec, text)
        if called is not None:
            handler = self._reaction("command", called[0].name)
            if handler is not None:
                await self._react(session, handler, called[1])
                return
        await self._react(session, self._reaction("message") or _answer, text)

    async def press(
        self,
        session: Session,
        name: str,
        payload: Union[BaseModel, Mapping[str, Any], None] = None,
    ) -> None:
        """The person pressed a button (a *press*, as the wire says it): run
        the action of that name.

        What it was pressed with is checked against the model its code
        declares — refused, the handler is not called — and
        given to the handler as that model; an action that takes nothing is
        given nothing.
        """
        self._open(session)
        handler = self._reaction("action", name)
        if handler is None:
            raise KeyError(f"{self.app.id} has no action {name!r}.")
        model = self.app.action_payloads[name]
        typed = (
            payload
            if isinstance(payload, model)
            else action_payload(name, model, payload or {})
        )
        if model is NoPayload:
            await self._react(session, handler)
            return
        await self._react(session, handler, typed)

    async def files(
        self, session: Session, files: Sequence[UploadedFile], text: str = ""
    ) -> None:
        """The user sent files without being asked: run ``file``.

        Without one, the words go to ``message`` (or the agent), and the files
        wait for what the code asks.
        """
        self._open(session)
        handler = self._reaction("file")
        if handler is None:
            if text.strip():
                await self.message(session, text)
            return
        await self._react(session, handler, list(files), text)

    async def page(
        self, session: Session, inputs: Optional[Mapping[str, Any]] = None
    ) -> Dict[str, Any]:
        """An input of its page changed: run ``page`` on its inputs.

        The inputs are checked against the page's form, each with its default
        for the rest; what the function returns is shown as its outputs
        (`PageShown`), in place of the last ones.

        Returns
        -------
        dict
            Its outputs, by name, as the page draws them.

        Raises
        ------
        KeyError
            When its code has no ``@app.page``.
        ValueError
            In a sentence: inputs its form refuses, or outputs it cannot show.
        """
        self._open(session)
        function = self._reaction("page")
        if function is None:
            raise KeyError(f"{self.app.id} has no page: its code has no @app.page.")
        values = page_values(self.spec, inputs or {})
        shown: Dict[str, Any] = {}

        async def show(session: Session) -> None:
            """Run the page and show its outputs."""
            result = await run_page(function, session, values)
            shown.update(page_outputs(self.spec, result))
            await session.channel.deliver(PageShown(session.uid, values, dict(shown)))

        await self._react(session, show)
        return shown

    async def window(self, session: Session, data: Any) -> None:
        """The page posted a message: run ``window``.

        Raises
        ------
        KeyError
            When its code has no ``@app.window``.
        """
        self._open(session)
        handler = self._reaction("window")
        if handler is None:
            raise KeyError(
                f"{self.app.id} reads no window message: it has no @app.window."
            )
        await self._react(session, handler, data)

    async def settings(self, session: Session, values: Mapping[str, Any]) -> None:
        """The user changed settings: check them, keep them, run ``settings``."""
        self._open(session)
        updated = session._update_settings(values)
        handler = self._reaction("settings")
        if handler is not None:
            await self._react(session, handler, updated)

    async def audio(
        self,
        session: Session,
        chunks: Union[bytes, Iterable[bytes], AsyncIterable[bytes]],
        *,
        content_type: str = "audio/wav",
        language: str = "",
        token: Optional[str] = None,
        hearing: Optional[Any] = None,
    ) -> HeardSpeech:
        """The person spoke: the sound, in chunks,
        heard as one turn, then ``audio`` runs with what was heard — or, without
        one, the words are the person's message, marked spoken.

        Parameters
        ----------
        session : Session
            The session.
        chunks : bytes or an iterable of bytes
            The turn's sound, as it came: a WAV, FLAC, Ogg or WebM recording.
        content_type : str
            What the chunks make, together.
        language : str
            The language it is said in; the one heard when unsaid.
        token : str, optional
            The person's token, for Datalayer's speech service.
        hearing : optional
            What hears it: ``voice.cli.Hearing`` (this machine, else the
            service) when unsaid.

        Returns
        -------
        HeardSpeech
            What was heard.
        """
        self._open(session)
        heard = await hear_speech(
            chunks,
            content_type=content_type,
            language=language,
            token=token,
            hearing=hearing,
        )
        handler = self._reaction("audio")
        if handler is not None:
            await self._react(session, handler, heard)
            return heard
        from ..voice import hear  # noqa: PLC0415

        hear(heard.spoken())
        await self.message(session, heard.text)
        return heard

    async def heard(self, session: Session, speech: HeardSpeech) -> None:
        """What the person said, heard already: by the page — in
        the browser, or by Datalayer's speech service — the sound staying
        where it was heard. ``audio`` runs with it, or, without one, the
        words are the person's message, marked spoken.

        Parameters
        ----------
        session : Session
            The session.
        speech : HeardSpeech
            What was heard: the words, their language, the engine and where.
        """
        self._open(session)
        handler = self._reaction("audio")
        if handler is not None:
            await self._react(session, handler, speech)
            return
        from ..voice import hear  # noqa: PLC0415

        hear(speech.spoken())
        await self.message(session, speech.text)

    async def interrupt(self, session: Session) -> None:
        """The person spoke over the agent: what runs is
        cancelled, the page told to stop the voice, then ``interrupted`` runs.
        """
        self._open(session)
        await self._cancel(session)
        await session.channel.deliver(Interrupted(session.uid))
        handler = self._reaction("interrupted")
        if handler is not None:
            await self._react(session, handler)

    async def stop(self, session: Session) -> None:
        """The user pressed Stop: what runs is cancelled, then ``stop`` runs."""
        self._open(session)
        await self._cancel(session)
        handler = self._reaction("stop")
        if handler is not None:
            await self._react(session, handler)

    async def feedback(self, session: Session, feedback: Feedback) -> bool:
        """A person's word on an answer, kept in the record: run
        ``feedback``. Whether the code has one.
        """
        self._open(session)
        handler = self._reaction("feedback")
        if handler is None:
            return False
        await self._react(session, handler, feedback)
        return True

    async def end(self, session: Session) -> None:
        """The conversation closed: what runs is cancelled, ``end`` runs, and
        the session takes nothing more.

        Ending a session that has ended does nothing.
        """
        if session.uid in self._ended:
            return
        await self._cancel(session)
        self._ended.add(session.uid)
        handler = self._reaction("end")
        if handler is not None:
            await self._react(session, handler)

    async def logout(self, session: Session) -> None:
        """The person signed out: what runs is cancelled, ``logout`` runs, then
        the session ends.
        """
        self._open(session)
        await self._cancel(session)
        handler = self._reaction("logout")
        if handler is not None:
            await self._react(session, handler)
        await self.end(session)

    async def resume(
        self,
        uid: str,
        state: Mapping[str, Any],
        *,
        opened_by: Optional[str] = None,
        settings: Optional[Mapping[str, Any]] = None,
        elements: Sequence[Shown] = (),
    ) -> Session:
        """Reopen an earlier session with its state, and run ``resume`` — an
        ended one too.

        Parameters
        ----------
        uid : str
            The session's uid.
        state : mapping
            Its state, as it was kept.
        opened_by : str, optional
            Who opened it.
        settings : mapping, optional
            Its settings, as they were.
        elements : sequence of Shown
            What was open in a side panel or on a page: open
            again, for its code to change or close.

        Returns
        -------
        Session
            The session.
        """
        # An ended session is reopened so: its thread, its state.
        self._ended.discard(uid)
        session = self._session(
            uid=uid, opened_by=opened_by, state=dict(state), settings=settings
        )
        if opened_by:
            self.recorder.opened(session.uid, opened_by)
        session._reopen(elements)
        handler = self._reaction("resume")
        if handler is not None:
            await self._react(session, handler)
        return session

    async def tick(self, name: str, *, session: Optional[Session] = None) -> Session:
        """A tick of a schedule, now: what the platform's scheduler does on
        its cron. In a session of its own, whose record says the
        schedule woke it; or in ``session``, one already open — the one a
        tick woke on a runtime — as one turn of it, the way a command's code
        runs.

        Parameters
        ----------
        name : str
            The schedule, by its name (``@app.schedule(cron, name=…)``, else
            its handler's).
        session : Session, optional
            The open session to run it in; a new one when unsaid.

        Returns
        -------
        Session
            The session it ran in.

        Raises
        ------
        KeyError
            When the agent has no schedule of that name.
        """
        handler = self._reaction("schedule", name)
        if handler is None:
            raise KeyError(f"{self.app.id} has no schedule {name!r}.")
        if session is None:
            session = self._session()
            self.recorder.start(
                session.uid,
                woken_by={
                    "kind": "schedule",
                    "schedule": name,
                    "cron": self.app._schedule_crons.get(name, ""),
                },
            )
        self._open(session)
        await self._react(session, handler)
        return session


def load_agent_file(path: Union[str, Path]) -> Agent:
    """The agent an ``app.py`` defines.

    Parameters
    ----------
    path : str or Path
        The file.

    Returns
    -------
    Agent
        The one `Agent` at the top of the file.

    Raises
    ------
    ValueError
        When the file defines none, or more than one.
    """
    file = Path(path).resolve()
    if not file.is_file():
        raise ValueError(f"{file} is not a Python file.")
    # Compiled from its source each time, never from a cached .pyc: a file
    # edited within the same second, to the same size, is read as it is now
    # (`agent agentspecs run --watch`), and nothing is written beside it.
    return load_agent_source(file.read_bytes(), str(file))


def load_agent_source(source: Union[str, bytes], file: str) -> Agent:
    """The agent a Python source defines: an ``app.py`` as a
    deployment carries it to its runtime, not a file here.

    Parameters
    ----------
    source : str or bytes
        The file's text.
    file : str
        Its name, for the tracebacks.

    Returns
    -------
    Agent
        The one `Agent` at the top of the source.

    Raises
    ------
    ValueError
        When the source defines none, or more than one; what the source
        raises as it runs, a `SyntaxError` among them, is raised as it is.
    """
    name = str(file or "app.py")
    text = source if isinstance(source, bytes) else source.encode("utf-8")
    module_name = f"agent_app_{abs(hash((name, text)))}"
    module = types.ModuleType(module_name)
    module.__file__ = name
    sys.modules[module_name] = module
    try:
        exec(compile(text, name, "exec"), module.__dict__)  # noqa: S102  # nosec B102
    finally:
        sys.modules.pop(module_name, None)
    found: List[Agent] = []
    for value in vars(module).values():
        if isinstance(value, Agent) and value not in found:
            found.append(value)
    if len(found) != 1:
        raise ValueError(
            f"{Path(name).name} defines {len(found)} agents; it has to define one."
        )
    return found[0]


__all__ = [
    "EVENTS",
    "AgentspecHost",
    "Agent",
    "Handler",
    "load_agent_file",
    "load_agent_source",
]
