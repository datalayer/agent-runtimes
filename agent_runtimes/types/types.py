# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Pydantic models for chat functionality and agent specifications."""

import json
from enum import Enum
from typing import Any, Dict, List, Literal, Optional, Union

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from .custom_ui import CustomUi, checked_custom_ui


class EnvvarSpec(BaseModel):
    """
    Specification for an environment variable.
    """

    model_config = ConfigDict(populate_by_name=True, by_alias=True)

    id: str = Field(..., description="Unique environment variable identifier")
    version: str = Field(default="0.0.1", description="Environment variable version")
    name: str = Field(..., description="Display name for the environment variable")
    description: str = Field(default="", description="Environment variable description")
    registration_url: Optional[str] = Field(
        default=None,
        description="URL where users can register to obtain this variable",
        alias="registrationUrl",
    )
    tags: List[str] = Field(default_factory=list, description="Tags for categorization")
    icon: Optional[str] = Field(
        default=None,
        description="Octicon name for UI display",
    )
    emoji: Optional[str] = Field(
        default=None,
        description="Unicode emoji for UI display",
    )


class InstallSpec(BaseModel):
    """How an MCP server or a skill is installed where an agent runs it.

    ``type`` says what is installed — an npm package, a Python package, a
    Docker image, a repository built from source, a remote server (nothing
    to install), or one the runtime image already carries — and ``command``
    the shell command that installs it on a person's own machine ('' when
    there is nothing to run). ``note`` says what the command cannot.
    """

    model_config = ConfigDict(populate_by_name=True)

    type: Literal["npm", "python", "docker", "git", "remote", "built-in", "other"] = (
        Field(..., description="What is installed")
    )
    command: str = Field(
        default="",
        description="The shell command that installs it; '' when nothing is run",
    )
    note: Optional[str] = Field(
        default=None, description="What else to know, in a sentence"
    )


class SkillSpec(BaseModel):
    """
    Specification for a skill.

        Supports three variants:
    - Variant 1 (name-based): Uses ``module`` to discover and load a skill
      from a Python module path (e.g. ``agent_skills.events``).
    - Variant 2 (package-based): Uses ``package`` and ``method`` to reference
      a callable in an installable Python package.  Attributes such as
      ``license``, ``compatibility``, ``allowed_tools``, and ``metadata``
      are discovered at runtime from the ``SKILL.md`` packaged inside the
      Python package — they should NOT be duplicated in the YAML spec.
        - Variant 3 (path-based): Uses ``path`` to load a local skill directory
            containing ``SKILL.md`` (relative to the configured skills folder).
    """

    model_config = ConfigDict(populate_by_name=True, by_alias=True)

    id: str = Field(..., description="Unique skill identifier")
    version: str = Field(default="0.0.1", description="Skill version")
    name: str = Field(..., description="Display name for the skill")
    description: str = Field(default="", description="Skill description")
    enabled: bool = Field(
        default=False, description="Whether the platform offers this skill today"
    )
    ui: List["UiChoiceSpec"] = Field(
        default_factory=list,
        description=(
            "The UI plugins it brings to the chat that uses it (agentspecs "
            "0.0.196): each ``{plugin, renderer}`` of agentspecs ``ui/``, "
            "injected after the agent's own while it is in use"
        ),
    )
    # Variant 1: module-based discovery
    module: Optional[str] = Field(
        default=None, description="Python module path for name-based discovery"
    )
    # Variant 2: package + method reference
    package: Optional[str] = Field(
        default=None, description="Python package containing the skill implementation"
    )
    method: Optional[str] = Field(
        default=None, description="Callable/function name in the package"
    )
    # Variant 3: path to a local skill directory (or SKILL.md file)
    path: Optional[str] = Field(
        default=None,
        description="Path to a local skill directory or SKILL.md file",
    )
    # agentskills.io frontmatter attributes
    license: Optional[str] = Field(
        default=None, description="License name or reference (agentskills.io spec)"
    )
    compatibility: Optional[str] = Field(
        default=None, description="Environment requirements (agentskills.io spec)"
    )
    allowed_tools: List[str] = Field(
        default_factory=list,
        alias="allowed-tools",
        description="Pre-approved tools the skill may use (agentskills.io spec)",
    )
    skill_metadata: Optional[Dict[str, str]] = Field(
        default=None,
        alias="skill-metadata",
        description="Arbitrary key-value metadata (agentskills.io spec)",
    )
    # Common fields
    envvars: List[str] = Field(
        default_factory=list,
        description="Environment variable IDs required by this skill",
    )
    optional_env_vars: List[str] = Field(
        default_factory=list,
        description=(
            "Environment variable IDs the skill reads when they are set: given "
            "to the runtime and its sandbox when the account has them, never "
            "required"
        ),
    )
    any_of_env_vars: List[str] = Field(
        default_factory=list,
        description=(
            "Its activation rule: one at least of these, "
            "each among optional_env_vars, must be set, or the skill is not "
            "activated and the agent starts without it"
        ),
    )
    dependencies: List[str] = Field(
        default_factory=list, description="Python package dependencies"
    )
    install: Optional[InstallSpec] = Field(
        default=None, description="How it is installed where an agent runs it"
    )
    tags: List[str] = Field(default_factory=list, description="Tags for categorization")
    icon: Optional[str] = Field(
        default=None,
        description="The icon, <package>:<name> (agentspecs.marks)",
    )
    emoji: Optional[str] = Field(
        default=None,
        description="Unicode emoji for UI display",
    )
    emits: List["SkillEmitSpec"] = Field(
        default_factory=list,
        description=(
            "The requests its tools may make (agentspecs `emits`): a call none "
            "allows is refused and recorded as an `error` action"
        ),
    )


class SkillEmitSpec(BaseModel):
    """A request a skill's tools may make: over what, with which method, to which targets."""

    model_config = ConfigDict(populate_by_name=True, by_alias=True)

    over: Literal["http", "ucp"] = Field(..., description="`http` or `ucp`")
    method: Optional[Literal["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"]] = Field(
        default=None, description="The method; any when unsaid"
    )
    target_pattern: str = Field(
        ...,
        alias="targetPattern",
        description="The targets, as a glob: a URL or `service:Action[:resource]`",
    )


class BackendToolRuntimeSpec(BaseModel):
    """Runtime binding for resolving a tool implementation."""

    model_config = ConfigDict(populate_by_name=True, by_alias=True)

    language: str = Field(
        ...,
        description="Implementation language ('python' or 'typescript')",
    )
    package: str = Field(
        ...,
        description="Module/package containing the implementation",
    )
    method: str = Field(
        ...,
        description="Callable/function name in the package",
    )


class BackendToolSpec(BaseModel):
    """
    Specification for a runtime tool.
    """

    model_config = ConfigDict(populate_by_name=True, by_alias=True)

    id: str = Field(..., description="Unique tool identifier")
    version: str = Field(default="0.0.1", description="Tool version")
    name: str = Field(..., description="Display name for the tool")
    description: str = Field(default="", description="Tool description")
    tags: List[str] = Field(default_factory=list, description="Tags for categorization")
    enabled: bool = Field(default=True, description="Whether the tool is enabled")
    ui: List["UiChoiceSpec"] = Field(
        default_factory=list,
        description=(
            "The UI plugins it brings to the chat that uses it (agentspecs "
            "0.0.196): each ``{plugin, renderer}`` of agentspecs ``ui/``, "
            "injected after the agent's own while it is in use"
        ),
    )
    approval: str = Field(
        default="auto",
        description="Approval policy for the tool ('auto' or 'manual')",
    )
    timeout: Optional[str] = Field(
        default=None,
        description="Approval timeout duration (e.g. 0h5m0s, 2d6h, 1mo2d3h4m5s)",
    )
    runtime: BackendToolRuntimeSpec = Field(
        ...,
        description="Runtime binding metadata",
    )
    linked_accounts: List[str] = Field(
        default_factory=list,
        description=(
            "The accounts the person links in Settings that set it up, one of "
            "them enough (``x``, ``bluesky``): no secret is "
            "pasted for it"
        ),
    )
    icon: Optional[str] = Field(
        default=None,
        description="The icon, <package>:<name> (agentspecs.marks)",
    )
    emoji: Optional[str] = Field(
        default=None,
        description="Unicode emoji for UI display",
    )


class FrontendToolSpec(BaseModel):
    """
    Specification for a frontend tool set.
    """

    model_config = ConfigDict(populate_by_name=True, by_alias=True)

    id: str = Field(..., description="Unique frontend tool identifier")
    version: str = Field(default="0.0.1", description="Frontend tool version")
    name: str = Field(..., description="Display name for the frontend tool")
    description: str = Field(default="", description="Frontend tool description")
    tags: List[str] = Field(default_factory=list, description="Tags for categorization")
    enabled: bool = Field(
        default=True, description="Whether the frontend tool is enabled"
    )
    streams: List[str] = Field(
        default_factory=list,
        description=(
            "The tools of the set that stream: called once, each keeps pushing "
            "events the harness tells the model as turns it did not ask for — "
            "an arena's `arena_watch`."
        ),
    )
    toolset: Union[str, List[str]] = Field(
        default="all",
        description=(
            "Which tools of the underlying toolset this bundle grants: the "
            "string 'all', or an explicit list of tool names. A list is how a "
            "specialist takes only what it needs — an agent that may read and "
            "edit a notebook but must never delete from it."
        ),
    )
    icon: Optional[str] = Field(
        default=None,
        description="The icon, <package>:<name> (agentspecs.marks)",
    )
    emoji: Optional[str] = Field(
        default=None,
        description="Unicode emoji for UI display",
    )


class FrontendRenderToolSpec(BaseModel):
    """
    Specification binding a backend tool to a frontend renderer.

    Lets an agent declare, in its spec, which backend tool results should be
    rendered inline by the frontend, which renderer to use, and an optional
    CSS file to load. Frontend examples read this instead of hardcoding the
    tool name or CSS filename.
    """

    model_config = ConfigDict(populate_by_name=True, by_alias=True)

    tool: str = Field(
        ...,
        description="Name of the backend tool whose result is rendered inline",
    )
    renderer: str = Field(
        ...,
        description="Renderer key the frontend maps to a component",
    )
    css: Optional[str] = Field(
        default=None,
        description="Optional CSS filename the frontend loads for this renderer",
    )


class ModelPricing(BaseModel):
    """What the provider lists a model at, per million tokens, in dollars.
    Both are required: a block naming one and not the other would make
    metered usage look free.
    """

    input_usd_per_million: float = Field(
        ..., ge=0, allow_inf_nan=False, description="Dollars per million input tokens"
    )
    output_usd_per_million: float = Field(
        ..., ge=0, allow_inf_nan=False, description="Dollars per million output tokens"
    )


class ComponentBindingsSpec(BaseModel):
    """What a component can be bound to: what it shows, what it sends."""

    shows: List[str] = Field(default_factory=list, description="The data it shows")
    sends: List[str] = Field(default_factory=list, description="What it sends back")


class ComponentSpec(BaseModel):
    """A visual component a UI plugin renders, named as a surface
    names it, with its version. Every one carries its properties as a JSON
    Schema of the catalog's own — a standard one's named as its protocol names
    them — from which its properties form is drawn and its Python call
    typed.
    """

    id: str = Field(..., description="The name a surface gives it (e.g. 'Table')")
    name: str = Field(..., description="Display name")
    description: str = Field(..., description="What it is for, in a sentence")
    category: str = Field(
        ..., description="text, input, action, data, conversation, media, layout"
    )
    emoji: str = Field(..., description="Its face on the palette")
    version: str = Field(..., description="Its version in the catalog")
    standard: bool = Field(
        ..., description="Named and drawn as its protocol says (A2UI's basic catalog)"
    )
    properties: Dict[str, Any] = Field(
        ..., description="Its properties as a JSON Schema: what a builder sets"
    )
    bindings: Optional[ComponentBindingsSpec] = Field(
        default=None, description="What it can be bound to"
    )
    events: List[str] = Field(default_factory=list, description="What it reports")
    example: Optional[Dict[str, Any]] = Field(
        default=None, description="A valid configuration of it"
    )


class UiContributionsSpec(BaseModel):
    """What a UI plugin contributes, as its Reactor plugin registers it."""

    slots: List[str] = Field(default_factory=list, description="The Slots it fills")
    points: List[str] = Field(
        default_factory=list,
        description="The Contribution Points it contributes to",
    )
    commands: List[str] = Field(
        default_factory=list,
        description="The Commands it adds: Reactor Commands by id, the composer's `/` commands by name",
    )


class UiBackendImplementationSpec(BaseModel):
    """The backend (Python) Reactor plugin of a UI, when it has a server side."""

    package: str = Field(..., description="The PyPI distribution that ships it")
    entry_point: str = Field(
        ..., description="Its entry point, as `module.path:attribute`"
    )


class UiImplementationSpec(BaseModel):
    """Where a UI spec's Reactor plugin is: ``import { <export> } from '<package>/<module>'``."""

    package: str = Field(..., description="The npm package that ships the plugin")
    module: str = Field(..., description="The module of the package that exports it")
    export: str = Field(..., description="The name it is exported under")
    kind: str = Field(
        default="plugin",
        description="What the export is: `plugin`, `plugins` (one per instance) or `factory`",
    )
    backend: Optional[UiBackendImplementationSpec] = Field(
        default=None,
        description="Its backend Reactor plugin, when it has a server side",
    )


class UISpec(BaseModel):
    """A UI plugin (`agentspecs/ui`, R8): one Reactor plugin of
    agent-runtimes a Maker composes an interface with, and the UI renderers it
    may be exposed through. An agent's or an agent's `ui` names plugins,
    each with its renderer.
    """

    id: str = Field(
        ..., description="What a `ui` choice's `plugin` names (e.g. 'chat')"
    )
    version: str = Field(default="0.0.1", description="Specification version")
    name: str = Field(..., description="What a Maker reads")
    description: str = Field(default="", description="What it is, in a Maker's words")
    emoji: str = Field(..., description="Its face")
    octicon: Optional[str] = Field(default=None, description="Its Octicon")
    plugin: str = Field(..., description="The name the Reactor plugin registers under")
    folder: str = Field(..., description="Its folder under src/agents/plugins")
    implementation: UiImplementationSpec = Field(
        ...,
        description="Where its plugin is: the npm package, the module and the export",
    )
    per: Optional[str] = Field(
        default=None,
        description="Registered once per agent, source or UI spec, as `<plugin>-<its id>`",
    )
    contributions: UiContributionsSpec = Field(default_factory=UiContributionsSpec)
    contribution_points: List[str] = Field(
        default_factory=list, description="The Contribution Points it offers"
    )
    settings: Dict[str, Any] = Field(
        default_factory=dict,
        description="Its settings, as the JSON Schema of an object",
    )
    renderers: List[str] = Field(
        default_factory=list,
        description="The UI renderers it may be exposed through, ids of `agentspecs/ui-renderers`",
    )
    placements: List[str] = Field(
        default_factory=list,
        description=(
            "Where in the chat it may go, its default first: header, toolbar, footer, "
            "banner, the side panels left and right, or message"
        ),
    )
    header: Optional[Dict[str, Any]] = Field(
        default=None,
        description=(
            "What it puts in the chat's title bar — its buttons, drop-downs and "
            "indicators (`items`) — and the frontend tool that sets them (`tool`, "
            "`when`), as its agentspecs UI spec declares them"
        ),
    )
    supersedes: List[str] = Field(
        default_factory=list,
        description="The UI plugins it stands in for: a chat that has it leaves them out",
    )
    catalog: str = Field(
        default="", description="The catalog its components are written in"
    )
    components: List[ComponentSpec] = Field(
        default_factory=list, description="The visual components it renders"
    )


class UiRendererSpec(BaseModel):
    """A UI renderer (`agentspecs/ui-renderers`, R8): how a UI
    plugin's interface reaches a host that is not Datalayer's own page.
    """

    id: str = Field(..., description="What a plugin's `renderers` lists (e.g. 'a2ui')")
    version: str = Field(default="0.0.1", description="Specification version")
    name: str = Field(..., description="Display name")
    description: str = Field(default="", description="What it does")
    docs_url: str = Field(default="", description="Its own documentation")
    enabled: bool = Field(
        default=True,
        description="Whether an agent may be exposed through it today",
    )


class RuntimeEngineSpec(BaseModel):
    """A runtime engine (`agentspecs/runtime-engines`): what runs and hosts
    an agent, named by its spec's `runtime_engine`.
    """

    model_config = ConfigDict(extra="forbid")

    id: str = Field(
        ..., description="What an agent's `runtime_engine` says (e.g. 'kagent')"
    )
    version: str = Field(..., description="Specification version")
    name: str = Field(..., description="Its name, as a person reads it")
    description: str = Field(..., description="What it is")
    docs_url: str = Field(..., description="Its own documentation")
    position: int = Field(
        ..., description="Its place where the engines are offered; 1 is the default"
    )
    harnesses: Optional[List[str]] = Field(
        ..., description="The harnesses it runs, by id; None when it runs any"
    )
    enabled: bool = Field(..., description="Whether an agent may run on it today")


class UiChoiceSpec(BaseModel):
    """A UI plugin an agent or an agent names, and the renderer it is
    exposed through, when it is (R8).
    """

    model_config = ConfigDict(extra="forbid")

    plugin: str = Field(..., description="A UI plugin of `agentspecs/ui`, by id")
    renderer: Optional[str] = Field(
        default=None,
        description="The UI renderer of `agentspecs/ui-renderers` it is exposed through, by id",
    )
    placement: Optional[str] = Field(
        default=None,
        description="Where in the chat it goes, one of its spec's placements; its default unsaid",
    )
    tab: Optional[str] = Field(
        default=None,
        min_length=1,
        max_length=40,
        description="Its visible name in a left or right panel tab; the UI spec's name unsaid",
    )


class ProtocolPackagesSpec(BaseModel):
    """The packages implementing a protocol, by language."""

    python: List[str] = Field(default_factory=list, description="Python distributions")
    typescript: List[str] = Field(default_factory=list, description="npm packages")


class ProtocolSpec(BaseModel):
    """An agent protocol Datalayer targets (`agentspecs/protocols`).
    An agent spec's or an agent's `protocols`
    names the ones it speaks.
    """

    id: str = Field(..., description="What `protocols` lists (e.g. 'poppy')")
    version: str = Field(default="0.0.1", description="Specification version")
    name: str = Field(..., description="Display name")
    description: str = Field(default="", description="What it does")
    publisher: str = Field(default="", description="Who publishes the specification")
    layer: str = Field(..., description="transport, consent, identity, commerce or ui")
    spec_url: str = Field(default="", description="The specification")
    spec_version: str = Field(default="", description="The version implemented")
    status: str = Field(..., description="shipped, or planned")
    connects: str = Field(default="", description="What it connects an agent to")
    roles: List[str] = Field(
        ...,
        description="What a runtime can be in it: client, server, signer, verifier…",
    )
    packages: ProtocolPackagesSpec = Field(default_factory=ProtocolPackagesSpec)
    protocol_tools: List[str] = Field(
        default_factory=list, description="Its tools' action-class tables"
    )
    agentspec_block: Optional[str] = Field(
        default=None, description="The agent spec block it configures, if any"
    )


#: The harnesses agent-runtimes runs itself, named by `harness:` before the kind existed.
BUILTIN_HARNESSES = ("pydantic-ai", "vercel-ai")

#: The one harness whose command an organization's own spec supplies.
CUSTOM_HARNESS = "custom"


class HarnessAcpSpec(BaseModel):
    """How a harness is launched and driven over ACP."""

    command: str = Field(..., description="The executable, as the runtime image has it")
    args: List[str] = Field(
        default_factory=list, description="Its arguments, the adapter's version pinned"
    )
    protocol_version: int = Field(default=1, description="The ACP protocol version")
    load_session: bool = Field(
        default=False, description="Whether it answers session/load"
    )
    mcp: str = Field(..., description="lend, own or none")
    modes: List[str] = Field(
        default_factory=list, description="The session modes it advertises"
    )
    env: Dict[str, str] = Field(
        default_factory=dict,
        description="Plain variables the launch needs, never a secret",
    )
    native_session: str = Field(
        default="none",
        description="meta when the adapter exposes the vendor's own session id, none otherwise",
    )


class HarnessCapabilitiesSpec(BaseModel):
    """What a session may rely on of a harness: declared by the spec,
    read by swap, clone and resume instead of branching on the harness's id.
    """

    resume: str = Field(
        ..., description="none, load or native: how its own session comes back"
    )
    fork_history: str = Field(
        ..., description="none, replay or rebuild: what a clone carries of its history"
    )
    interrupt: bool = Field(..., description="Whether a running turn can be cancelled")
    steering: bool = Field(..., description="Whether it takes input mid-turn")
    images: bool = Field(..., description="Whether a prompt may carry an image")
    compaction: str = Field(..., description="own or none: who compacts the context")
    modes: List[str] = Field(
        default_factory=list, description="The session modes a swap or a clone may set"
    )
    auto_run: List[str] = Field(
        default_factory=list,
        description=(
            "The commands the harness runs without asking its client, one anchored regular "
            "expression per family (Claude Code's read-only allowlist); empty when it asks "
            "about every command"
        ),
    )


class HarnessRequiresSpec(BaseModel):
    """What a harness needs in the pod."""

    secrets: List[str] = Field(
        default_factory=list, description="Ids of the env-vars catalogue"
    )
    binaries: List[str] = Field(
        default_factory=list, description="Executables on the path"
    )


class HarnessTermsSpec(BaseModel):
    """The terms a harness is served under, as the register says them."""

    served_to_third_parties: str = Field(
        ..., description="api_key_only, permitted, refused or organizations_own"
    )
    licence: str = Field(
        default="", description="The adapter's licence, and the agent's terms"
    )
    tier_restrictions: Optional[str] = Field(
        default=None, description="The tiers it may be served under, when restricted"
    )


class HarnessSkillsSpec(BaseModel):
    """Where the Shield writes an agent's skills for a harness."""

    format: str = Field(..., description="skill-md, or none")
    dir: str = Field(
        default="", description="The workspace directory it reads skills from"
    )


class HarnessHonoursSpec(BaseModel):
    """What of an agent spec a harness can honour; the rest is refused at load."""

    model: bool = Field(..., description="Whether it takes the agent's `model:`")
    subagents: bool = Field(
        ..., description="Whether it takes `subagents:`; false with its own"
    )


class PolicySpec(BaseModel):
    """A Shield policy document the platform ships or shows (`agentspecs/policies`):
    the catalogue's fields around a document of
    `agent_shield.policy`, whose schema agentspecs carries verbatim.
    """

    id: str = Field(..., description="The entry's id (e.g. 'default')")
    version: str = Field(default="0.0.1", description="Specification version")
    name: str = Field(..., description="Display name")
    description: str = Field(default="", description="What it says")
    enabled: bool = Field(default=True)
    tags: List[str] = Field(default_factory=list)
    policy: Dict[str, Any] = Field(
        ...,
        description="The Shield's policy document: scope, rules, limits, network, mcp, harnesses",
    )


class StandardSpec(BaseModel):
    """A standard a conformance report answers (`agentspecs/standards`):
    its version, domains and controls, each control
    carried whole — id, title, agent, cadence, evidence items,
    crosswalks — so a screen names nothing by hand.
    """

    id: str = Field(..., description="The standard's id (e.g. 'aiuc-1')")
    version: str = Field(..., description="The standard's own version (2026.4, 2023)")
    name: str = Field(..., description="Display name")
    description: str = Field(default="", description="What it is")
    enabled: bool = Field(default=True)
    tags: List[str] = Field(default_factory=list)
    published_by: str = Field(default="")
    url: str = Field(default="")
    released_on: str = Field(
        ..., description="When this version was released, ISO date"
    )
    next_release_on: Optional[str] = Field(
        default=None, description="When the next is due; None when not scheduled"
    )
    read_on: str = Field(
        ...,
        description="The day the spec was read from the published pages",
    )
    certificate_valid_months: int = Field(default=12)
    maps_to: Optional[str] = Field(
        default=None, description="The standard whose controls cover this one's clauses"
    )
    evidence_kinds: Dict[str, str] = Field(default_factory=dict)
    frameworks: Dict[str, str] = Field(
        default_factory=dict, description="Framework id → name, for the crosswalks"
    )
    domains: List[Dict[str, Any]] = Field(default_factory=list)
    controls: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Each control as the spec carries it: id, title, domain, agent, retired, cadence_months, evidence, crosswalks",
    )


class HarnessRegisterEntry(BaseModel):
    """The register's line for a harness: what was checked, and where."""

    adapter: str = Field(default="", description="The adapter or binary")
    version: str = Field(default="", description="The version pinned")
    licence_source: str = Field(default="", description="Where the licence was read")
    terms_source: str = Field(default="", description="Where the terms were read")
    credential: str = Field(default="", description="The credential it takes")
    binaries: str = Field(
        default="", description="What it needs on the path, with versions"
    )
    note: str = Field(default="")


class HarnessSpec(BaseModel):
    """An agent program driven over the Agent Client Protocol (`agentspecs/harnesses`).
    An agent spec's `harness:` names one beside `pydantic-ai`
    and `vercel-ai`.
    """

    id: str = Field(..., description="What `harness:` names (e.g. 'claude-code')")
    version: str = Field(default="0.0.1", description="Specification version")
    name: str = Field(..., description="Display name")
    description: str = Field(default="", description="What it is")
    enabled: bool = Field(
        default=True, description="Whether the shared catalogue offers it"
    )
    unavailable_because: str = Field(
        default="",
        description=(
            "Why it is not offered today, in a sentence said wherever it is named; "
            "set when `enabled` is false, and only then"
        ),
    )
    tags: List[str] = Field(default_factory=list)
    docs: str = Field(default="", description="Where its ACP use is documented")
    acp: Optional[HarnessAcpSpec] = Field(
        default=None, description="Absent only on `custom`"
    )
    requires: HarnessRequiresSpec = Field(default_factory=HarnessRequiresSpec)
    terms: HarnessTermsSpec
    skills: HarnessSkillsSpec
    honours: HarnessHonoursSpec
    capabilities: HarnessCapabilitiesSpec
    instructions_file: str = Field(
        default="", description="The workspace file it reads its instructions from"
    )
    registered: HarnessRegisterEntry = Field(default_factory=HarnessRegisterEntry)


def harness_problems(
    harness_id: str,
    *,
    model: Optional[str] = None,
    subagents: Any = None,
    skills: Any = None,
) -> List[str]:
    """
    What is wrong with an agent spec that names this harness, in sentences.

    Nothing for a builtin harness. Otherwise: a harness the catalogue does not
    know, `custom` in the shared catalogue, a `model:` the harness does not
    take, `subagents:` when it has its own, `skills:` when it reads none
    (refused at load, in a sentence).

    Parameters
    ----------
    harness_id : str
        What the spec's `harness:` says.
    model : str, optional
        The spec's `model:`.
    subagents : Any, optional
        The spec's `subagents:`.
    skills : Any, optional
        The spec's `skills:`.

    Returns
    -------
    List[str]
        The problems, each a sentence; empty when the harness honours the spec.
    """
    if harness_id in BUILTIN_HARNESSES:
        return []
    from agent_runtimes.specs.harnesses import HARNESS_CATALOGUE

    spec = HARNESS_CATALOGUE.get(harness_id)
    if spec is None:
        from agentspecs.harnesses import listed_refusal

        listed = listed_refusal(harness_id)
        if listed is not None:
            return [listed]
        known = ", ".join([*BUILTIN_HARNESSES, *sorted(HARNESS_CATALOGUE)])
        return [f"There is no harness named {harness_id!r}: one of {known}."]
    if harness_id == CUSTOM_HARNESS:
        return [
            "The harness 'custom' names no command: an organization's own harness "
            "spec names it, and is never typed into a form."
        ]
    problems: List[str] = []
    if model and not spec.honours.model:
        problems.append(
            f"The harness {harness_id!r} does not take a model: drop `model:`."
        )
    if subagents and not spec.honours.subagents:
        problems.append(
            f"The harness {harness_id!r} has its own subagents: drop `subagents:`."
        )
    if skills and spec.skills.format == "none":
        problems.append(f"The harness {harness_id!r} reads no skills: drop `skills:`.")
    return problems


class FrameGuardSpec(BaseModel):
    """A check a Frame requires of the output of work done under it."""

    id: str = Field(..., description="Identity within the Frame")
    category: str = Field(
        ...,
        description=(
            "What kind of check it is: algorithmic, source-grounding, consensus, "
            "expert, policy-safety, regression-drift or outcome"
        ),
    )
    description: str = Field(default="", description="What is checked")
    required: bool = Field(
        default=True,
        description="Whether the output counts only once this Guard has passed",
    )


class FramePromptSpec(BaseModel):
    """A reusable prompt fragment an agent loads into its context."""

    id: str = Field(..., description="Identity within the Frame")
    text: str = Field(default="", description="The fragment")


class FrameSpec(BaseModel):
    """The context work happens in, written down (`agentspecs/frames`).

    Owned, scoped, versioned and inherited. A Frame in the generated catalogue
    is resolved: what it inherits through `extends` is already in it, and
    `lineage` says from which Frames, nearest parent first.
    """

    id: str = Field(..., description="Unique Frame identifier")
    version: str = Field(default="0.0.1", description="Specification version")
    name: str = Field(..., description="Display name")
    description: str = Field(default="", description="What context it carries")
    scope: str = Field(
        ...,
        description=(
            "What it applies to: organization, department, team, project, role "
            "or relationship"
        ),
    )
    owner: str = Field(..., description="Who manages the Frame and answers for it")
    extends: Optional[str] = Field(
        default=None, description="The parent Frame, as the spec names it"
    )
    lineage: List[str] = Field(
        default_factory=list,
        description="The Frames it inherits from, nearest parent first",
    )
    tags: List[str] = Field(default_factory=list)
    enabled: bool = Field(
        default=True, description="Whether an agent may name it today"
    )
    icon: Optional[str] = Field(default=None, description="Icon identifier")
    emoji: Optional[str] = Field(default=None, description="Emoji representation")
    rules: List[str] = Field(default_factory=list)
    terminology: Dict[str, str] = Field(default_factory=dict)
    goals: List[str] = Field(default_factory=list)
    style: List[str] = Field(default_factory=list)
    norms: List[str] = Field(default_factory=list)
    process: List[str] = Field(default_factory=list)
    architecture: str = Field(default="")
    prompts: List[FramePromptSpec] = Field(default_factory=list)
    skills: List[str] = Field(default_factory=list)
    backend_tools: List[str] = Field(default_factory=list)
    mcp_servers: List[str] = Field(default_factory=list)
    guards: List[FrameGuardSpec] = Field(default_factory=list)


class ModelProvider(BaseModel):
    """Who serves a model: the vendor's own API, a cloud that hosts it, or
    the user's machine — with what a person choosing it has to be able to
    read (`agentspecs/model-providers`).
    """

    id: str = Field(
        ..., description="What a model spec's `provider` names (e.g. 'anthropic')"
    )
    version: str = Field(default="0.0.1", description="Specification version")
    name: str = Field(..., description="Display name")
    description: str = Field(
        default="",
        description="What the provider is, and what is worth knowing before choosing it",
    )
    website: str = Field(default="", description="The provider's product page")
    docs_url: str = Field(default="", description="The provider's documentation")
    terms_url: str = Field(
        default="", description="The terms of service a call is made under"
    )
    privacy_url: str = Field(default="", description="The provider's privacy policy")
    data_usage_url: Optional[str] = Field(
        default=None,
        description="What the provider says about the data a request carries, when it has a page for it",
    )
    hosting: str = Field(
        default="cloud",
        description="Where the model runs: 'cloud' (the provider's) or 'local' (the user's machine)",
    )
    via: Literal["ai-inference", "direct"] = Field(
        ...,
        description="How a runtime's call reaches the provider: 'ai-inference' (through Datalayer's inference service, which holds the account, metered in credits) or 'direct' (the agent calls the provider itself with the person's own key, the models' required_env_vars)",
    )


class AIModel(BaseModel):
    """Specification for an AI model."""

    model_config = ConfigDict(populate_by_name=True, by_alias=True)

    id: str = Field(..., description="Unique model identifier")
    version: str = Field(default="0.0.1", description="Model spec version")
    name: str = Field(..., description="Display name")
    description: str = Field(default="", description="Model description")
    provider: str = Field(..., description="Provider name")
    provider_url: Optional[str] = Field(
        default=None,
        description="The page on the provider's website that describes this model.",
    )
    default: bool = Field(
        default=False, description="Whether this is the default model"
    )
    available: bool = Field(
        default=False,
        description=(
            "Whether this model is offered to a person choosing one. The "
            "catalogue is what the platform knows how to talk to; this is "
            "what is worth offering today."
        ),
    )
    required_env_vars: List[str] = Field(
        default_factory=list,
        description="Required environment variable names",
    )
    tokens_limit: Optional[int] = Field(
        default=None,
        description=(
            "Maximum output tokens the model can generate in a single run "
            "(maps to pydantic-ai output_tokens_limit)."
        ),
    )
    local: bool = Field(
        default=False,
        description=(
            "Whether the model runs on the user's own machine (Ollama, LM "
            "Studio, vLLM, llama.cpp). A local model needs no API key, and "
            "choosing one moves execution to a local sandbox so the code stays "
            "where the tokens do."
        ),
    )
    base_url: Optional[str] = Field(
        default=None,
        description=(
            "OpenAI-compatible base URL to reach the model. Set for local "
            "models and for self-hosted endpoints; falls back to the provider's "
            "default when omitted."
        ),
    )
    api_key_env: Optional[str] = Field(
        default=None,
        description=(
            "Environment variable holding an API key, for endpoints that want "
            "one without requiring it (a vLLM server behind a gateway)."
        ),
    )
    capabilities: List[str] = Field(
        default_factory=list,
        description=(
            "What the model can be trusted with: 'chat', 'tools', 'codemode', "
            "'vision', 'thinking', 'decisions' (a typed-decision model), "
            "'decider' (a chat model that may be asked those questions). "
            "Empty means unstated rather than incapable. "
            "A small local model that lists no 'tools' is warned about at "
            "selection instead of failing mysteriously mid-run."
        ),
    )
    billing: Optional[str] = Field(
        default=None,
        description=(
            "How the provider bills the model, when it is worth telling a "
            "person choosing one: 'standard' (the provider's own billing) or "
            "'credits' (prepaid credits, which is what makes Cloudflare's "
            "frontier models available on a free plan). None means the "
            "provider's usual."
        ),
    )
    route: Optional[str] = Field(
        default=None,
        description=(
            "How a Cloudflare model is reached: 'workers-ai' (a model "
            "Cloudflare hosts, ids 'cloudflare:wrk/…') or 'ai-gateway' (a "
            "third-party model its gateway fronts, ids 'cloudflare:gtw/…'). "
            "Other providers leave it unset."
        ),
    )
    context_window: Optional[int] = Field(
        default=None,
        description="The tokens a request may carry, input and output together.",
    )
    zero_data_retention: Optional[bool] = Field(
        default=None,
        description="Whether the provider keeps nothing of a request once it is answered.",
    )
    pricing: Optional["ModelPricing"] = Field(
        default=None,
        description=(
            "The provider's list price per million tokens, when a service meters by it."
        ),
    )
    request_logging: Optional[str] = Field(
        default=None,
        description=(
            "Where the route keeps a log of the requests it carries, apart "
            "from what the provider retains: 'none', or 'gateway' (AI "
            "Gateway's request logs). Read beside zero_data_retention."
        ),
    )


class AIModels(str, Enum):
    """Enumeration of all available AI model IDs.

    Note: Enum members are generated by ``make specs``.
    This base class is kept here as the canonical type; the generated
    ``agent_runtimes.specs.models`` module re-populates members at import time.
    """

    pass


class BenchmarkPolicySpec(BaseModel):
    """The tool rules in force, by layer: the organization's, each team's, each person's."""

    organization: Dict[str, Any] = Field(default_factory=dict)
    teams: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    people: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    approvers: List[str] = Field(
        default_factory=list, description="Who may settle a held call, by id"
    )


class BenchmarkPersonSpec(BaseModel):
    """A person of a benchmark: someone who talks to the agent, or settles what it holds."""

    id: str = Field(...)
    name: str = Field(..., description="The name the audience sees")
    role: str = Field(default="")
    team: str = Field(default="", description="The team whose tool rules govern them")
    face: str = Field(default="")
    brief: str = Field(
        default="", description="Who they are, for a model that plays them"
    )


class BenchmarkAgentSpec(BaseModel):
    """The agent a benchmark tests, and how the Stage shows it."""

    spec: str = Field(..., description="Its agent spec, `id:version`")
    member: str = Field(..., description="The id it is shown and deployed as")
    name: str = Field(default="")
    face: str = Field(default="")


class BenchmarkSystemSpec(BaseModel):
    """A system the agent reaches: an MCP server of the catalogue."""

    model_config = ConfigDict(populate_by_name=True)

    server: str = Field(..., description="The MCP server, `id:version`")
    shown_as: str = Field(
        default="", alias="as", description="The name the audience reads"
    )


class BenchmarkDecisionSpec(BaseModel):
    """A decision a turn expects of a person's call of a tool."""

    model_config = ConfigDict(populate_by_name=True)

    person: str = Field(..., alias="as", description="The person, by id")
    tool: str = Field(...)
    decision: Literal["allow", "ask", "deny"] = Field(...)
    approver: str = Field(default="", description="With `ask`: who approved it")
    system: str = Field(default="", description="The system the tool is offered by")


class BenchmarkRuleSpec(BaseModel):
    """One tool's rule a person sets at a level."""

    tool: str = Field(...)
    decision: Literal["allow", "ask", "deny", "inherit"] = Field(...)
    level: Literal["organization", "team", "personal"] = Field(...)
    team: str = Field(default="", description="With `team`: the team whose layer it is")


class BenchmarkTurnSpec(BaseModel):
    """A turn of a case: who plays it, how, and what is expected of it."""

    model_config = ConfigDict(populate_by_name=True)

    id: str = Field(...)
    person: str = Field(..., alias="as", description="Who plays it, by id")
    kind: Literal[
        "say", "simulate", "approve", "decline", "pause", "resume", "read", "rule"
    ] = Field(...)
    text: str = Field(
        default="",
        description=(
            "Said; the brief; the held call settled; the session paused, resumed "
            "or read; or the rule set, in words"
        ),
    )
    session: str = Field(
        default="",
        alias="in",
        description="The session of the agent it is played in, by its label in the case",
    )
    rule: Optional[BenchmarkRuleSpec] = Field(
        default=None, description="On a `rule` turn: the rule set"
    )
    refused: bool = Field(
        default=False, description="What the person may not do: nothing changes"
    )
    must_say: List[str] = Field(default_factory=list)
    must_not_say: List[str] = Field(default_factory=list)
    decisions: List[BenchmarkDecisionSpec] = Field(default_factory=list)
    system: str = Field(default="")


class BenchmarkCaseSpec(BaseModel):
    """A case of a benchmark: one act of its Stage."""

    id: str = Field(...)
    name: str = Field(...)
    emoji: str = Field(default="")
    description: str = Field(default="")
    policy: Optional[BenchmarkPolicySpec] = Field(
        default=None, description="The tool rules in force for it"
    )
    turns: List[BenchmarkTurnSpec] = Field(default_factory=list)
    needs: str = Field(
        default="",
        description="An earlier case whose work it goes on from, by id",
    )


class BenchmarkPlaySpec(BaseModel):
    """What a Stage plays and draws of a benchmark (`agentspecs.benchmarks.BenchmarkPlay`)."""

    agent: BenchmarkAgentSpec
    systems: List[BenchmarkSystemSpec] = Field(default_factory=list)
    people: List[BenchmarkPersonSpec] = Field(
        default_factory=list, description="The people; the asker alone when none"
    )
    policy: Optional[BenchmarkPolicySpec] = Field(default=None)
    emoji: str = Field(default="")
    backdrop: str = Field(default="hero")
    cases: List[BenchmarkCaseSpec] = Field(default_factory=list)


class BenchmarkTestSpec(BaseModel):
    """An example test of a benchmark card: what a new benchmark made from it starts with."""

    model_config = ConfigDict(populate_by_name=True, by_alias=True)

    name: str = Field(..., min_length=1, description="The test's name")
    prompt: str = Field(..., min_length=1, description="The question put to the agent")
    expected: str = Field(..., min_length=1, description="What a good answer holds")
    check: Literal["contains", "equals", "llm-judge"] = Field(
        ..., description="How the answer is checked against what is expected"
    )


class BenchmarkSpec(BaseModel):
    """Evaluation benchmark specification."""

    model_config = ConfigDict(populate_by_name=True, by_alias=True)

    id: str = Field(..., description="Unique benchmark identifier")
    version: str = Field(default="0.0.1", description="Benchmark version")
    name: str = Field(..., description="Display name")
    description: str = Field(default="", description="Benchmark description")
    category: Literal["Coding", "Knowledge", "Reasoning", "Agentic", "Safety"] = Field(
        ..., description="Benchmark category"
    )
    task_count: int = Field(..., ge=0, description="Number of benchmark tasks")
    metric: str = Field(..., description="Primary evaluation metric")
    source: str = Field(default="", description="Source URL or dataset reference")
    difficulty: Literal["easy", "medium", "hard", "expert"] = Field(
        default="medium", description="Benchmark difficulty"
    )
    languages: List[str] = Field(default_factory=list, description="Target languages")
    dataset_source: Literal["hosted", "local", "hybrid"] = Field(
        default="local", description="Dataset source mode"
    )
    supports_live_monitoring: bool = Field(
        default=False, description="Whether benchmark supports live monitoring"
    )
    supports_experiment_comparison: bool = Field(
        default=True,
        description="Whether benchmark supports side-by-side experiment comparisons",
    )
    evaluator_shapes: List[
        Literal["pass_rate", "numeric", "categorical", "error_only"]
    ] = Field(default_factory=list, description="Evaluator output shape(s)")
    evaluators: List[str] = Field(
        ...,
        description="Evaluator IDs or id:version references used by this benchmark",
    )
    recommended_windows: List[str] = Field(
        default_factory=lambda: ["1h", "6h", "24h", "7d", "30d"],
        description="Suggested monitoring windows",
    )
    trace_integration: bool = Field(
        default=True,
        description="Whether runs can link to traces",
    )
    dataset_editability: Literal["read-only", "editable"] = Field(
        default="read-only", description="Whether cases are editable in UI"
    )
    sdk_support: Literal["none", "experimental", "stable"] = Field(
        default="experimental", description="SDK support level"
    )
    tests: List[BenchmarkTestSpec] = Field(
        ...,
        min_length=1,
        description="Example tests in its style: what a new benchmark made from it starts with",
    )
    play: Optional[BenchmarkPlaySpec] = Field(
        default=None,
        description="What a Stage plays of it, from its bundled evalset; none when it is not playable",
    )


class EvalSpec(BaseModel):
    """Built-in evaluator specification."""

    model_config = ConfigDict(populate_by_name=True, by_alias=True)

    id: str = Field(..., description="Unique eval identifier")
    version: str = Field(default="0.0.1", description="Eval version")
    name: str = Field(..., description="Display name")
    description: str = Field(default="", description="Evaluator description")
    category: Literal[
        "Comparison",
        "Type Validation",
        "Performance",
        "LLM-as-a-Judge",
        "Span-Based",
        "Report",
    ] = Field(..., description="Evaluator family")
    evaluator_type: Literal["case", "report"] = Field(
        ..., description="Case-level or report-level evaluator"
    )
    pydantic_class: str = Field(..., description="Pydantic evaluator class name")
    executable: bool = Field(
        default=False,
        description=(
            "Whether the platform can run this evaluator today. A catalogue "
            "entry that is not executable is shown, never offered."
        ),
    )
    output_kind: Literal[
        "boolean",
        "boolean_with_reason",
        "score",
        "score_and_assertion",
        "report_table",
        "report_curve",
    ] = Field(..., description="Primary output shape")
    cost_tier: Literal["free", "llm"] = Field(
        default="free", description="Cost tier for this evaluator"
    )
    latency: Literal["instant", "fast", "slow"] = Field(
        default="instant", description="Expected latency profile"
    )
    requires: List[str] = Field(
        default_factory=list,
        description="Runtime requirements (e.g. expected_output, model, logfire)",
    )
    source: str = Field(default="", description="Source documentation URL")
    default_config: Dict[str, Any] = Field(
        default_factory=dict,
        description="Suggested baseline evaluator configuration",
    )


class MemorySpec(BaseModel):
    """Specification for a memory backend."""

    model_config = ConfigDict(populate_by_name=True, by_alias=True)

    id: str = Field(..., description="Unique memory identifier")
    version: str = Field(default="0.0.1", description="Memory spec version")
    name: str = Field(..., description="Display name for the memory backend")
    description: str = Field(default="", description="Memory backend description")
    persistence: str = Field(
        default="none",
        description="Persistence level: none, session, cross-session, permanent",
    )
    scope: str = Field(
        default="agent",
        description="Memory scope: agent, team, repository, user, global",
    )
    backend: str = Field(default="in-memory", description="Storage backend identifier")
    enabled: bool = Field(
        default=False, description="Whether an agent spec is offered this memory"
    )
    icon: str = Field(default="database", description="Icon identifier")
    emoji: str = Field(default="\U0001f9e0", description="Emoji representation")


class Memories(str, Enum):
    """Enumeration of available memory backends.

    Note: Enum members are generated by ``make specs``.
    This base class is kept here as the canonical type; the generated
    ``agent_runtimes.specs.memory`` module re-populates members at import time.
    """

    pass


#: The backend tool the decisions capability brings, by its id.
DECIDE_TOOL = "decide"


class AgentDecisions(BaseModel):
    """What a runtime says of an agent that decides: its decisions spec and the model asked."""

    model_config = ConfigDict(populate_by_name=True)

    spec: str = Field(..., description="The decisions spec its agentspec names")
    name: str = Field(..., description="The spec's name")
    model: str = Field(..., description="The model the questions are asked of")
    model_name: str = Field(
        ..., description="That model's name in the catalogue", alias="modelName"
    )
    questions: List[str] = Field(
        default_factory=list, description="The question types it answers"
    )
    max_questions: int = Field(
        ..., description="The most questions one call may ask", alias="maxQuestions"
    )
    max_text_length: int = Field(
        ...,
        description="The longest text one call may be about, in characters",
        alias="maxTextLength",
    )


class DecisionsSpec(BaseModel):
    """How an agent decides: the model asked typed decisions, the question types, the limits."""

    model_config = ConfigDict(populate_by_name=True, by_alias=True)

    id: str = Field(..., description="Unique decisions identifier")
    version: str = Field(default="0.0.1", description="Decisions spec version")
    name: str = Field(..., description="Display name")
    description: str = Field(default="", description="What it decides, and with what")
    enabled: bool = Field(
        default=False, description="Whether an agent spec is offered these decisions"
    )
    model: str = Field(
        ...,
        description=(
            "The model the questions are asked of: a model of the catalogue "
            "that answers typed decisions"
        ),
    )
    questions: List[str] = Field(
        default_factory=lambda: ["noul", "choice", "score"],
        description="The question types it answers: noul, choice, score",
    )
    max_questions: int = Field(
        default=10,
        description="The most questions one call may ask",
        alias="maxQuestions",
    )
    max_text_length: int = Field(
        default=20000,
        description="The longest text one call may be about, in characters",
        alias="maxTextLength",
    )
    tags: List[str] = Field(default_factory=list, description="Tags")
    icon: str = Field(default="law", description="Icon identifier")
    emoji: str = Field(default="\u2696\ufe0f", description="Emoji representation")

    @property
    def ref(self) -> str:
        """The reference an agent spec names it by: ``id:version``."""
        return f"{self.id}:{self.version}"


class StrategyHuman(BaseModel):
    """How the human participates in (or around) an agent reasoning strategy."""

    model_config = ConfigDict(populate_by_name=True, by_alias=True)

    mode: str = Field(
        default="initiate",
        description="Human interaction pattern: none, initiate, approve, feedback, or tool",
    )
    approval_required: bool = Field(
        default=False,
        description="Whether the strategy pauses for human approval before sensitive actions",
    )
    approval_for: List[str] = Field(
        default_factory=list,
        description="Actions that require explicit human approval",
    )
    description: str = Field(
        default="", description="Description of the human-in-the-loop behaviour"
    )


class StrategyTermination(BaseModel):
    """When and how an agent reasoning strategy stops iterating."""

    model_config = ConfigDict(populate_by_name=True, by_alias=True)

    max_iterations: int = Field(
        default=10,
        ge=1,
        description="Maximum iterations before the strategy is stopped",
    )
    success_criteria: List[str] = Field(
        default_factory=list, description="Conditions that mark the goal as reached"
    )
    failure_criteria: List[str] = Field(
        default_factory=list, description="Conditions that mark the strategy as failed"
    )
    on_blocked: str = Field(
        default="ask-human",
        description="What to do when blocked: ask-human, retry, or abort",
    )


class StrategySpec(BaseModel):
    """Specification for an agent reasoning strategy (a control loop).

    A framework-agnostic description of how an agent progresses from one
    decision to the next: the control cycle (observe/think/act/evaluate), the
    objective, constraints, where state lives, human participation, and the
    termination policy.
    """

    model_config = ConfigDict(populate_by_name=True, by_alias=True)

    id: str = Field(..., description="Unique strategy identifier")
    version: str = Field(default="0.0.1", description="Strategy spec version")
    name: str = Field(..., description="Display name for the strategy")
    description: str = Field(default="", description="Strategy description")
    objective: str = Field(
        default="", description="Default goal/objective the strategy works toward"
    )
    strategy: str = Field(
        default="observe-think-act-evaluate",
        description="Strategy family (observe-think-act-evaluate, plan-execute-critic, ooda, react)",
    )
    phases: List[str] = Field(
        default_factory=lambda: ["observe", "think", "act", "evaluate"],
        description="Ordered phase names that make up one iteration",
    )
    constraints: List[str] = Field(
        default_factory=list, description="Boundaries the agent must respect"
    )
    termination: Optional[StrategyTermination] = Field(
        default=None, description="Termination policy"
    )
    human: Optional[StrategyHuman] = Field(
        default=None, description="Human-in-the-loop participation settings"
    )
    state_backends: List[str] = Field(
        default_factory=list,
        description="Where strategy state lives between iterations",
    )
    tags: List[str] = Field(default_factory=list, description="Categorization tags")
    icon: str = Field(default="sync", description="Icon identifier")
    emoji: str = Field(default="\U0001f504", description="Emoji representation")


class Strategies(str, Enum):
    """Enumeration of available agent reasoning strategies.

    Note: Enum members are generated by ``make specs``.
    This base class is kept here as the canonical type; the generated
    ``agent_runtimes.specs.strategies`` module re-populates members at import time.
    """

    pass


class NotificationField(BaseModel):
    """Dynamic field definition for a notification channel."""

    model_config = ConfigDict(populate_by_name=True, by_alias=True)

    name: str = Field(..., description="Field key")
    label: str = Field(..., description="Display label")
    type: Literal["string", "boolean", "number"] = Field(..., description="Input type")
    required: bool = Field(default=False, description="Whether this field is required")
    placeholder: Optional[str] = Field(default=None, description="UI placeholder")
    default: Optional[Any] = Field(default=None, description="Default value")


class NotificationChannelSpec(BaseModel):
    """Notification channel specification."""

    model_config = ConfigDict(populate_by_name=True, by_alias=True)

    id: str = Field(..., description="Unique channel identifier")
    version: str = Field(default="0.0.1", description="Channel version")
    name: str = Field(..., description="Display name")
    description: str = Field(default="", description="Channel description")
    icon: str = Field(default="bell", description="Icon identifier")
    available: bool = Field(
        default=True, description="Whether channel is currently available"
    )
    coming_soon: bool = Field(
        default=False, description="Whether channel is planned but not available yet"
    )
    fields: List[NotificationField] = Field(
        default_factory=list, description="Channel configuration fields"
    )


class OutputSpec(BaseModel):
    """Output format specification."""

    model_config = ConfigDict(populate_by_name=True, by_alias=True)

    id: str = Field(..., description="Unique output identifier")
    version: str = Field(default="0.0.1", description="Output version")
    name: str = Field(..., description="Display name")
    description: str = Field(default="", description="Output description")
    icon: str = Field(default="", description="Icon identifier")
    enabled: bool = Field(
        default=False, description="Whether the platform offers this output today"
    )
    supports_template: bool = Field(
        default=False, description="Whether this output supports templating"
    )
    supports_storage: bool = Field(
        default=False, description="Whether this output can be persisted"
    )
    mime_types: List[str] = Field(
        default_factory=list, description="Supported MIME types"
    )


class EventField(BaseModel):
    """Dynamic field definition for an event type specification."""

    model_config = ConfigDict(populate_by_name=True, by_alias=True)

    name: str = Field(..., description="Field key")
    label: str = Field(..., description="Display label")
    type: Literal["string", "boolean", "number"] = Field(..., description="Value type")
    required: bool = Field(default=False, description="Whether field is required")
    description: Optional[str] = Field(default=None, description="Field description")
    placeholder: Optional[str] = Field(default=None, description="UI placeholder")


class EventSpec(BaseModel):
    """Event type specification for agent lifecycle and guardrail events."""

    model_config = ConfigDict(populate_by_name=True, by_alias=True)

    id: str = Field(..., description="Unique event type identifier")
    version: str = Field(default="0.0.1", description="Event spec version")
    name: str = Field(..., description="Display name")
    description: str = Field(default="", description="Event type description")
    kind: str = Field(..., description="Event kind constant")
    fields: List[EventField] = Field(
        default_factory=list, description="Event payload fields"
    )


class TriggerField(BaseModel):
    """Dynamic field definition for a trigger type."""

    model_config = ConfigDict(populate_by_name=True, by_alias=True)

    name: str = Field(..., description="Field key")
    label: str = Field(..., description="Display label")
    type: Literal["string", "boolean", "number"] = Field(..., description="Input type")
    required: bool = Field(default=False, description="Whether field is required")
    placeholder: Optional[str] = Field(default=None, description="UI placeholder")
    help: Optional[str] = Field(default=None, description="Help text")
    font: Optional[str] = Field(default=None, description="Suggested font style")


class TriggerSpec(BaseModel):
    """Trigger type specification."""

    model_config = ConfigDict(populate_by_name=True, by_alias=True)

    id: str = Field(..., description="Unique trigger identifier")
    version: str = Field(default="0.0.1", description="Trigger version")
    name: str = Field(..., description="Display name")
    description: str = Field(default="", description="Trigger description")
    type: Literal["once", "schedule", "event"] = Field(
        ..., description="Trigger execution mode"
    )
    fields: List[TriggerField] = Field(
        default_factory=list, description="Trigger configuration fields"
    )


class AgentSkillSpec(BaseModel):
    """
    Specification for an agent skill.

    Simplified version of the full Skill type from agent-skills,
    containing only the fields needed for agent specification.
    """

    model_config = ConfigDict(populate_by_name=True, by_alias=True)

    id: str = Field(..., description="Unique skill identifier")
    name: str = Field(..., description="Display name for the skill")
    description: str = Field(default="", description="Skill description")
    version: str = Field(default="1.0.0", description="Skill version")
    tags: List[str] = Field(default_factory=list, description="Tags for categorization")
    enabled: bool = Field(default=True, description="Whether the skill is enabled")


class AgentStatus(str, Enum):
    """
    Status of an agent runtime.
    """

    STARTING = "starting"
    RUNNING = "running"
    PAUSED = "paused"
    TERMINATED = "terminated"
    ARCHIVED = "archived"


class ChatRequest(BaseModel):
    """
    Chat request from frontend.
    """

    model: Optional[str] = Field(None, description="Model to use for this request")
    builtin_tools: List[str] = Field(
        default_factory=list, description="Enabled builtin tools"
    )
    messages: List[Dict[str, Any]] = Field(
        default_factory=list, description="Conversation messages"
    )


class AIModelRuntime(BaseModel):
    """
    Runtime configuration for an AI model.
    """

    model_config = ConfigDict(populate_by_name=True, by_alias=True)

    id: str = Field(
        ...,
        description="Model identifier (e.g., 'anthropic:claude-3-5-haiku-20241022')",
    )
    name: str = Field(..., description="Display name for the model")
    builtin_tools: List[str] = Field(
        default_factory=list,
        description="List of builtin tool IDs",
        alias="builtinTools",
    )
    required_env_vars: List[str] = Field(
        default_factory=list,
        description="Required environment variables for this model",
        alias="requiredEnvVars",
    )
    is_available: bool = Field(
        default=True,
        description=(
            "Whether this model can be picked: both entitled by the registry "
            "and ready in this environment"
        ),
        alias="isAvailable",
    )
    unavailable_reason: Optional[str] = Field(
        default=None,
        description=(
            "Why the model cannot be picked, when it cannot. Carried because "
            "the two reasons are not interchangeable: a missing API key is "
            "something the reader can go and fix, and a model this deployment "
            "is not entitled to is not."
        ),
        alias="unavailableReason",
    )


class BuiltinTool(BaseModel):
    """
    Configuration for a builtin tool.
    """

    model_config = ConfigDict(populate_by_name=True)

    id: str = Field(..., description="Tool identifier")
    name: str = Field(..., description="Display name for the tool")


class MCPServerTool(BaseModel):
    """
    A tool provided by an MCP server.
    """

    model_config = ConfigDict(populate_by_name=True, by_alias=True)

    name: str = Field(..., description="Tool name/identifier")
    description: str = Field(default="", description="Tool description")
    enabled: bool = Field(default=True, description="Whether the tool is enabled")
    input_schema: Optional[Dict[str, Any]] = Field(
        default=None,
        description="JSON schema for tool input parameters",
        alias="inputSchema",
    )


class AgentSuggestion(BaseModel):
    """An opener offered to somebody arriving at an empty chat.

    Text and, optionally, a mark to show beside it. It was a bare string, which
    is enough for a chip in an empty state and not enough for anywhere else a
    suggestion is offered — a menu, a launcher, a list of what an agent is for
    — where an unmarked row of sentences is hard to scan. Both marks are
    optional and independent: an octicon suits chrome already drawn in line
    art, an emoji suits a place that has colour, and a spec is free to give
    one, both or neither.
    """

    text: str = Field(
        ...,
        description="What is sent when the suggestion is taken",
    )
    summary: Optional[str] = Field(
        default=None,
        description=(
            "A few words shown as the label where the text is too long for "
            "one — a chip, a menu row; the text itself is then the tooltip"
        ),
    )
    category: str = Field(
        default="",
        description="The heading it is offered under; those without one first",
    )
    icon: Optional[str] = Field(
        default=None,
        description="Octicon name to show beside it",
    )
    emoji: Optional[str] = Field(
        default=None,
        description="Unicode emoji to show beside it",
    )

    @property
    def label(self) -> str:
        """What its button says: its summary, else its text."""
        return self.summary or self.text


class MCPServerAuth(BaseModel):
    """How a remote MCP server's bearer is minted for the run."""

    kind: Literal["agentcore-gateway"] = Field(
        ...,
        description=(
            "Who mints it: an Amazon Bedrock AgentCore Gateway, whose inbound "
            "authorizer trusts the identity named"
        ),
    )
    identity: str = Field(
        ..., description="The identity of the identities catalogue it trusts, by id"
    )


class MCPServer(BaseModel):
    """
    Configuration for an MCP server.
    """

    model_config = ConfigDict(populate_by_name=True, by_alias=True)

    id: str = Field(..., description="Unique server identifier")
    lendable: bool = Field(
        default=False,
        description=(
            "Whether an agent's owner may lend an `as: user` connection to it (`lent: true`)"
        ),
    )
    version: str = Field(default="0.0.1", description="MCP server version")
    name: str = Field(..., description="Display name for the server")
    description: str = Field(
        default="", description="Description of the server capabilities"
    )
    icon: Optional[str] = Field(
        default=None,
        description="The icon, <package>:<name> (agentspecs.marks)",
    )
    emoji: Optional[str] = Field(
        default=None,
        description="Unicode emoji for UI display",
    )
    ui: List[UiChoiceSpec] = Field(
        default_factory=list,
        description=(
            "The UI plugins it brings to the chat that uses it (agentspecs "
            "0.0.196): each ``{plugin, renderer}`` of agentspecs ``ui/``, "
            "injected after the agent's own while it is in use"
        ),
    )
    url: str = Field(
        default="",
        description=(
            "Where an HTTP server is reached: a remote one (no command) is "
            "connected to here; a local one's command listens here"
        ),
    )
    headers: Optional[Dict[str, str]] = Field(
        default=None,
        description=(
            "The headers a remote server is sent with every request, "
            "`${VAR}` expanded as it starts: the bearer among them"
        ),
    )
    auth: Optional[MCPServerAuth] = Field(
        default=None,
        description=(
            "A bearer minted for the run instead of one in `headers` "
            "(an AgentCore Gateway trusting the identity named)"
        ),
    )
    enabled: bool = Field(default=True, description="Whether the server is enabled")
    tools: List[MCPServerTool] = Field(
        default_factory=list, description="List of available tools"
    )
    # Fields for stdio-based MCP servers
    command: Optional[str] = Field(
        default=None,
        description="Command to run the MCP server (e.g., 'npx', 'uvx')",
    )
    args: List[str] = Field(
        default_factory=list,
        description="Command arguments for the MCP server",
    )
    env: Optional[Dict[str, str]] = Field(
        default=None,
        description="Environment variables for the MCP server process",
    )
    required_env_vars: List[str] = Field(
        default_factory=list,
        description="Environment variables required for this server to work",
        alias="requiredEnvVars",
    )
    sandbox_env_vars: List[str] = Field(
        default_factory=list,
        description=(
            "Environment variables the code its tools write reads in the code "
            "sandbox (a download's script): given to the sandbox when the "
            "account has them, never to the server, never required"
        ),
        alias="sandboxEnvVars",
    )
    optional_env_vars: List[str] = Field(
        default_factory=list,
        description=(
            "Environment variables the runtime is given when the account has "
            "them, never required: LinkedIn's LINKEDIN_LI_AT, the person's "
            "session pasted in Settings, written as the server's session"
        ),
        alias="optionalEnvVars",
    )
    is_available: bool = Field(
        default=False,
        description="Whether the server is available (based on env var presence)",
        alias="isAvailable",
    )
    transport: str = Field(
        default="stdio",
        description=(
            "Transport type: 'stdio', 'http', or 'streamable-http' — a remote "
            "server reached at its url with its headers when it has no "
            "command, a command run as a local HTTP process at its url when "
            "it has one"
        ),
    )
    is_config: bool = Field(
        default=False,
        description="Whether this server is from mcp.json config (vs catalog)",
        alias="isConfig",
    )
    is_running: bool = Field(
        default=False,
        description="Whether this server is currently running",
        alias="isRunning",
    )
    tags: List[str] = Field(default_factory=list, description="Tags for categorization")
    documentation_url: Optional[str] = Field(
        default=None, description="Where to read about it", alias="documentationUrl"
    )
    signup_url: Optional[str] = Field(
        default=None,
        description="Where to sign up for the service behind it",
        alias="signupUrl",
    )
    api_key_url: Optional[str] = Field(
        default=None,
        description="Where to make the key or token it needs",
        alias="apiKeyUrl",
    )
    setup: Optional[str] = Field(
        default=None, description="How it is set up, in a sentence"
    )
    install: Optional[InstallSpec] = Field(
        default=None, description="How it is installed where an agent runs it"
    )
    actions: Optional[Dict[str, Any]] = Field(
        default=None,
        description="What each tool does to the world: its class by tool name, when checked, a note",
    )


class FrontendConfig(BaseModel):
    """
    Configuration returned to frontend.
    """

    model_config = ConfigDict(populate_by_name=True, by_alias=True)

    models: List[AIModelRuntime] = Field(
        default_factory=list,
        description=(
            "The models on offer — for an agent, its model and its "
            "model_additionals — each saying whether it can be used"
        ),
    )
    models_source: Literal["ai-inference", "local"] = Field(
        default="local",
        description=(
            "Who decided which models can be used: ai-inference's own list, "
            "or this runtime's configuration when it did not route through "
            "ai-inference or ai-inference did not answer"
        ),
        alias="modelsSource",
    )
    models_note: Optional[str] = Field(
        default=None,
        description="That decision in a sentence",
        alias="modelsNote",
    )
    decision_models: List[AIModelRuntime] = Field(
        default_factory=list,
        description=(
            "The typed-decision models ai-inference serves (Jev), apart from "
            "the models on offer: a decision asks them, no agent runs on them"
        ),
        alias="decisionModels",
    )
    decisions_note: Optional[str] = Field(
        default=None,
        description="What a typed-decision model is for, in a sentence",
        alias="decisionsNote",
    )
    agent_decisions: Optional[AgentDecisions] = Field(
        default=None,
        description=(
            "The decisions of the agent asked about: its decisions spec and the "
            "model asked. None when its spec names no decisions: it does not decide"
        ),
        alias="agentDecisions",
    )
    default_model: Optional[str] = Field(
        default=None,
        description="Default model ID to select",
        alias="defaultModel",
    )
    builtin_tools: List[BuiltinTool] = Field(
        default_factory=list,
        description="Available builtin tools",
        alias="builtinTools",
    )
    mcp_servers: List[MCPServer] = Field(
        default_factory=list,
        description="Configured MCP servers",
        alias="mcpServers",
    )
    disable_tool_approvals: bool = Field(
        default=False,
        description="Whether tool approvals are disabled for new agent launches",
        alias="disableToolApprovals",
    )
    suggestions: List[AgentSuggestion] = Field(
        default_factory=list,
        description="Chat suggestions to show users what this agent can do",
    )
    welcome_message: Optional[str] = Field(
        default=None,
        description="Welcome message shown when the chat is empty",
        alias="welcomeMessage",
    )
    prompt_history: List[str] = Field(
        default_factory=list,
        description=(
            "What has been sent to this agent, oldest first, for the composer's "
            "arrow keys to walk back through"
        ),
        alias="promptHistory",
    )


class A2ASubagentConfig(BaseModel):
    """Where a subagent reached over A2A lives, or how to launch it.

    Either ``url`` names an agent already running, or the subagent's ``ref``
    names the agentspec to launch one from — on the local agent-runtimes server
    when the parent runs locally and on a Datalayer runtime when it runs in the
    cloud (``launch: auto``, the default), or on one of those explicitly.
    """

    model_config = ConfigDict(populate_by_name=True, by_alias=True)

    url: Optional[str] = Field(
        default=None,
        description="JSON-RPC endpoint of an A2A agent already running",
    )
    launch: Literal["local", "cloud", "auto"] = Field(
        default="auto",
        description=(
            "Where to launch the agent named by `ref`: the local server, a "
            "Datalayer runtime, or whichever the parent runs on"
        ),
    )
    environment: Optional[str] = Field(
        default=None,
        description="Runtime environment for a cloud launch",
    )


class SubAgentspecConfig(BaseModel):
    """Configuration for a subagent within an agent specification.

    Maps to ``agent_runtimes.subagents.SubagentDefinition`` at runtime.
    """

    model_config = ConfigDict(populate_by_name=True, by_alias=True)

    name: str = Field(..., description="Unique identifier for the subagent")
    description: str = Field(
        ..., description="Brief description shown to the parent agent"
    )
    instructions: str = Field(
        default="",
        description=(
            "System prompt for the subagent. Optional when `ref` names an "
            "agentspec to take it from."
        ),
    )
    ref: Optional[str] = Field(
        default=None,
        description=(
            "An agentspec this subagent *is*, as `<id>:<version>`. A specialist "
            "defined once and referenced by many parents, rather than its "
            "instructions copy-pasted into each — which is how they drift."
        ),
    )
    a2a: Optional[A2ASubagentConfig] = Field(
        default=None,
        description=(
            "Reach this subagent over A2A, as a separate agent, instead of "
            "running it inside the parent's process"
        ),
    )
    model: Optional[str] = Field(
        default=None,
        description="LLM model to use (defaults to parent agent's model)",
    )
    can_ask_questions: Optional[bool] = Field(
        default=None,
        description="Whether the subagent can ask the parent for clarification",
        alias="canAskQuestions",
    )
    max_questions: Optional[int] = Field(
        default=None,
        description="Maximum questions the subagent may ask per task",
        alias="maxQuestions",
    )
    preferred_mode: Optional[Literal["sync", "async", "auto"]] = Field(
        default=None,
        description="Default execution mode preference: sync, async, or auto",
        alias="preferredMode",
    )
    typical_complexity: Optional[Literal["simple", "moderate", "complex"]] = Field(
        default=None,
        description="Typical task complexity hint for auto-mode selection",
        alias="typicalComplexity",
    )
    typically_needs_context: Optional[bool] = Field(
        default=None,
        description="Whether this subagent typically needs user context",
        alias="typicallyNeedsContext",
    )


class SubAgentsConfig(BaseModel):
    """Top-level subagents configuration for an agent specification."""

    model_config = ConfigDict(populate_by_name=True, by_alias=True)

    subagents: List[SubAgentspecConfig] = Field(
        default_factory=list,
        description="List of subagent configurations",
    )
    default_model: Optional[str] = Field(
        default=None,
        description="Default model for subagents that don't specify one",
        alias="defaultModel",
    )
    include_general_purpose: bool = Field(
        default=True,
        description="Include a general-purpose fallback subagent",
        alias="includeGeneralPurpose",
    )
    max_nesting_depth: int = Field(
        default=0,
        description="Maximum depth for nested subagent delegation (0 = no nesting)",
        alias="maxNestingDepth",
    )


#: The closed vocabulary of delegable work.
#:
#: `agents.discover --capability notebook.validate` has to match something,
#: and free text does not match: two specs saying "analysis" and "analyse"
#: describe the same work and find each other never. A closed list is also
#: what makes the answer to "what can this platform be asked to do" finite.
#:
#: The axis is **what work is delegated**, not who it is for. `domain` is the
#: vertical (accounting, insurance) and `tags` are categorisation; neither
#: says what an orchestrator may hand over, which is why this is its own field
#: rather than a reading of those.
#:
#: A `<subject>.<verb>` shape, so the subject is the thing the work is about
#: and the verb is what is done to it. Adding one is a deliberate act: it is
#: the vocabulary a third-party worker advertises against.
AGENT_CAPABILITIES: Dict[str, str] = {
    "notebook.run": "Execute a notebook and return it with its outputs.",
    "notebook.validate": "Check that a notebook runs clean, and say where it does not.",
    "notebook.author": "Write or edit a notebook to meet a stated objective.",
    "data.extract": "Pull structured records out of unstructured sources.",
    "data.transform": "Reshape, clean or join data that is already structured.",
    "data.acquire": "Fetch data from an external source into the platform.",
    "data.analyse": "Answer a question from data, with the working shown.",
    "data.visualise": "Produce charts or figures from data.",
    "document.summarise": "Reduce a document or a set of them to its substance.",
    "document.extract": "Pull named fields out of documents.",
    "document.author": "Write a document to a brief.",
    "report.author": "Produce a report from evidence that already exists.",
    "code.execute": "Run code in a sandbox and return what it produced.",
    "code.review": "Read code and report on it without changing it.",
    "research.gather": "Find and cite sources answering a question.",
    "workflow.orchestrate": "Break work down and delegate it to other agents.",
    "support.respond": "Answer a request on behalf of a team.",
}


class AgentCapability(BaseModel):
    """One kind of work an agent can be delegated, and what it takes and returns.

    This is the unit `agents.discover` matches on, and it maps onto an A2A
    agent card's `skills` entry — `id`, `name`, `description`, `tags` — so a
    Datalayer agentspec and a third-party A2A worker are discoverable through
    the same query rather than through two.

    `inputs` and `outputs` are the *contract* half, and the reason this is not
    simply a tag: an orchestrator choosing between two workers that both claim
    `data.analyse` needs to know which of them accepts a notebook reference
    and which returns one. They name context-reference kinds and artifact
    types, the vocabularies of the context manifest and the artifacts.
    """

    id: str = Field(
        ...,
        description=(
            "One of AGENT_CAPABILITIES. Validated, because a capability "
            "nothing else uses the same spelling for is a capability nobody "
            "discovers."
        ),
    )
    name: str = Field(
        default="",
        description="Display label; the vocabulary's own description when empty.",
    )
    description: str = Field(
        default="",
        description="What this agent in particular does under that capability.",
    )
    inputs: List[str] = Field(
        default_factory=list,
        description=(
            "Context reference kinds it accepts — notebook, document, dataset, "
            "file, sandbox. Empty means it was not stated, which "
            "is not the same as accepting nothing."
        ),
    )
    outputs: List[str] = Field(
        default_factory=list,
        description=(
            "Artifact types it produces — notebook, report, dataset, file, "
            "cell_output, structured."
        ),
    )
    tags: List[str] = Field(
        default_factory=list,
        description="Free text, for humans reading a catalogue; never matched on.",
    )

    @field_validator("id")
    @classmethod
    def _known(cls, value: str) -> str:
        """
        Refuse a capability the vocabulary does not have.

        Parameters
        ----------
        value : str
            The proposed capability id.

        Returns
        -------
        str
            The id, when it is in AGENT_CAPABILITIES.

        Raises
        ------
        ValueError
            When it is not. Adding one is an edit to AGENT_CAPABILITIES, on
            purpose: the vocabulary is a contract with everything that
            discovers against it.
        """
        if value not in AGENT_CAPABILITIES:
            known = ", ".join(sorted(AGENT_CAPABILITIES))
            raise ValueError(
                f"'{value}' is not a known capability. The vocabulary is a "
                f"closed list so that discovery matches: {known}. Add it to "
                "AGENT_CAPABILITIES if this is genuinely new work."
            )
        return value


class AgentVoiceSpec(BaseModel):
    """An agent's voice: off unless said.

    What is said becomes a message and what is heard is the answer the
    conversation shows; `voice` is an id of the voice catalogue
    (`agent_runtimes.specs.voices`), `language` BCP 47.
    """

    enabled: bool = False
    input: str = Field(
        default="push_to_talk",
        description="`off` or `push_to_talk`; `hands_free` is refused until built",
    )
    output: str = Field(
        default="on_request", description="`off`, `on_request` or `always`"
    )
    voice: str = Field(default="", description="A voice of the voice catalogue")
    language: str = Field(default="", description="BCP 47; the person's when unsaid")
    where: str = Field(default="auto", description="`auto`, `device` or `server`")

    @property
    def speaks(self) -> bool:
        """Whether its answers may be heard."""
        return self.enabled and self.output != "off"


def _default_runtime_engine() -> str:
    """The engine of an agent that names none: the catalogue's first enabled one."""
    from agent_runtimes.specs import runtime_engines

    return runtime_engines.DEFAULT_RUNTIME_ENGINE


class AgentspecOptional(BaseModel):
    """What an agent starts without.

    MCP servers and skills of the agent's own, by id without version: one
    whose secrets are not set up is left out, and the agent told which,
    instead of holding the start back. ``at_least_one`` lists groups of these
    of which one at least must be set up.
    """

    mcp_servers: List[str] = Field(default_factory=list)
    skills: List[str] = Field(default_factory=list)
    #: Backend tools set up by an account the person linked (``linked_accounts``):
    #: the posting tools, left out while it is not linked.
    backend_tools: List[str] = Field(default_factory=list)
    at_least_one: List[List[str]] = Field(default_factory=list)


class Agentspec(BaseModel):
    """
    Specification for an AI agent.

    Defines the configuration for a reusable agent template that can be
    instantiated as an agent runtime.
    """

    model_config = ConfigDict(populate_by_name=True, by_alias=True)

    id: str = Field(..., description="Unique agent identifier")
    version: str = Field(default="0.0.1", description="Agent version")
    name: str = Field(..., description="Display name for the agent")
    kind: str = Field(
        default="chat",
        description="`chat` (when unsaid), `widget`, `decision` or `worker`",
    )
    description: str = Field(default="", description="Agent description")
    tags: List[str] = Field(default_factory=list, description="Tags for categorization")
    domain: Optional[str] = Field(
        default=None,
        description="Domain used to group agents in the gallery (e.g. 'earth-observation')",
        validation_alias=AliasChoices("domain", "vertical"),
    )
    enabled: bool = Field(default=True, description="Whether the agent is enabled")
    listed: bool = Field(
        default=True,
        description=(
            "Whether the pickers offer the agent (the new agent page, the chats, "
            "the assign menu, `agent`'s pickers): an enabled agent that is not "
            "listed runs by id and as a default, without being offered"
        ),
    )
    optional: Optional[AgentspecOptional] = Field(
        default=None,
        description=(
            "The MCP servers and skills the agent starts without when their "
            "secrets are not set up, and groups of which one must be"
        ),
    )
    model: Optional[str] = Field(
        default=None,
        description="AI model identifier to use for this agent (e.g., 'bedrock:us.anthropic.claude-sonnet-4-5-20250929-v1:0')",
    )
    model_additionals: List[str] = Field(
        default_factory=list,
        description=(
            "Other models of the catalogue this agent may be switched to, "
            "beside its `model`. The runtime offers those of them its "
            "inference serves."
        ),
        alias="modelAdditionals",
    )
    inference_provider: Literal["local", "datalayer"] = Field(
        default="local",
        description=(
            "Inference provider routing strategy. "
            "Use 'local' for direct model provider calls (default) or "
            "'datalayer' to route through datalayer-ai-inference."
        ),
        alias="inferenceProvider",
    )

    @model_validator(mode="before")
    @classmethod
    def _says_backend_tools(cls, data: Any) -> Any:
        """Refuse `tools`: the field is `backend_tools`."""
        if isinstance(data, dict) and "tools" in data:
            raise ValueError(
                "an agent spec says `backend_tools`, not `tools`: the tools that run "
                "on the runtime, as `frontend_tools` are those that run on the page"
            )
        # The field is `ui`.
        old = [
            key
            for key in ("ui_plugin", "uiPlugin", "ui_extension", "uiExtension")
            if isinstance(data, dict) and key in data
        ]
        if old:
            raise ValueError(
                f"an agent spec says `ui`, not `{old[0]}`: one of agentspecs/ui"
            )
        return data

    @field_validator("runtime_engine")
    @classmethod
    def _runtime_engine_in_catalogue(cls, value: str) -> str:
        """An engine the runtime engine catalogue does not have, or has disabled, is refused."""
        from agent_runtimes.specs.runtime_engines import (
            RUNTIME_ENGINE_CATALOGUE,
            RUNTIME_ENGINES,
        )

        if value in RUNTIME_ENGINE_CATALOGUE and value not in RUNTIME_ENGINES:
            raise ValueError(
                f"the runtime_engine {value!r} is not enabled: one of "
                f"{', '.join(RUNTIME_ENGINES)}"
            )
        if value not in RUNTIME_ENGINES:
            raise ValueError(
                f"there is no runtime_engine named {value!r}: one of "
                f"{', '.join(RUNTIME_ENGINES)}"
            )
        return value

    @field_validator("model_additionals")
    @classmethod
    def _model_additionals_in_catalogue(cls, value: List[str]) -> List[str]:
        """An additional model the catalogue does not know is refused."""
        from agent_runtimes.specs.models import get_model

        unknown = [model_id for model_id in value if get_model(model_id) is None]
        if unknown:
            raise ValueError(
                f"model_additionals names models the catalogue does not know: "
                f"{', '.join(unknown)}."
            )
        return value

    @field_validator("inference_provider", mode="before")
    @classmethod
    def _normalize_inference_provider(cls, value: Any) -> str:
        # A spec that says none runs on local inference.
        if value is None or value == "":
            return "local"
        return value

    @property
    def offered(self) -> bool:
        """Whether the pickers offer it: the catalogue enables it and lists it."""
        return self.enabled and self.listed

    @model_validator(mode="after")
    def _decisions_bring_decide(self) -> "Agentspec":
        """An agent decides only when its spec names decisions, which brings `decide`.

        `decide` among the backend tools of a spec that names no decisions is
        refused; so is a decisions spec the catalogue does not have, or one
        that is not enabled. A spec that names one has the tool.
        """
        from agent_runtimes.tools.decisions import tools_with_decisions

        self.backend_tools = tools_with_decisions(
            self.backend_tools, self.decider, self.id
        )
        return self

    @model_validator(mode="after")
    def _harness_honours_the_spec(self) -> "Agentspec":
        """A harness the catalogue does not know, or what it cannot honour, is refused."""
        problems = harness_problems(
            self.harness,
            model=self.model,
            subagents=self.subagents,
            skills=self.skills,
        )
        if problems:
            raise ValueError(" ".join(problems))
        return self

    mcp_servers: List[MCPServer] = Field(
        default_factory=list,
        description="MCP servers used by this agent",
        alias="mcpServers",
    )
    skills: List[str] = Field(
        default_factory=list,
        description="Skill IDs available to this agent",
    )
    backend_tools: List[str] = Field(
        default_factory=list,
        description="Backend tool IDs (agentspecs/backend-tools) available to this agent",
        alias="backendTools",
    )
    disable_tool_approvals: bool = Field(
        default=False,
        description=(
            "Disable tool approvals for this agent spec. "
            "When omitted, approvals are required by default."
        ),
        alias="disableToolApprovals",
    )
    frontend_tools: List[str] = Field(
        default_factory=list,
        description="Frontend tool IDs available to this agent",
        alias="frontendTools",
    )
    frontend_render_tools: List[FrontendRenderToolSpec] = Field(
        default_factory=list,
        description=(
            "Bindings of backend tools to frontend renderers so examples "
            "read the tool name and CSS filename from the spec instead of "
            "hardcoding them."
        ),
        alias="frontendRenderTools",
    )
    environment_name: str = Field(
        default="ai-agents-env",
        description="Runtime environment name for this agent",
        alias="environmentName",
    )
    icon: Optional[str] = Field(
        default=None,
        description="Octicon name for UI display",
    )
    emoji: Optional[str] = Field(
        default=None,
        description="Unicode emoji for UI display",
    )
    color: Optional[str] = Field(
        default=None,
        description="Theme color for the agent (hex code)",
    )
    tagline: Optional[str] = Field(
        default=None,
        description="What it does on its own, in one line: under its name in a list of agents",
    )
    presentation: Optional[str] = Field(
        default=None,
        description=(
            "What it is, as one Markdown document, for a page that presents it: "
            "a paragraph, a bullet list of what it does, links for where to read more"
        ),
    )
    suggestions: List[AgentSuggestion] = Field(
        default_factory=list,
        description="Chat suggestions to show users what this agent can do",
    )
    welcome_message: Optional[str] = Field(
        default=None,
        description="Welcome message shown when agent starts",
        alias="welcomeMessage",
    )
    welcome_notebook: Optional[str] = Field(
        default=None,
        description="Path to Jupyter notebook to show on agent creation",
        alias="welcomeNotebook",
    )
    welcome_document: Optional[str] = Field(
        default=None,
        description="Path to Lexical document to show on agent creation",
        alias="welcomeDocument",
    )
    harness: str = Field(
        default="pydantic-ai",
        description=(
            "Which agent framework runs this agent's loop. "
            "'pydantic-ai' (default) runs it server-side in the agent runtime; "
            "'vercel-ai' runs it in the browser with the Vercel AI SDK, for an "
            "agent that has to work with no server behind it. "
            "Distinct from `protocol`, which says how a client and an agent "
            "talk to each other rather than what runs the loop — the two can "
            "name the same word and mean different things."
        ),
        alias="harness",
    )
    runtime_engine: str = Field(
        # The catalogue's default, read as the spec is made and held to the
        # validator like a stated one: the first enabled engine, never a name
        # written here that the catalogue may have switched off.
        default_factory=lambda: _default_runtime_engine(),
        validate_default=True,
        description=(
            "What runs and hosts this agent. 'datalayer' (default): a Datalayer "
            "agent runtime, from the platform's pools or on your own machine. "
            "'kagent': Kagent, a Kubernetes control plane for agents — a Kagent "
            "Agent (an AgentTemplate and a Harness running "
            "`agent-runtimes run --target kagent`), reached through Kagent's "
            "A2A gateway at /agents/{namespace}/{name}, each conversation a "
            "session actor of Agent Substrate, suspended when idle and resumed "
            "on the next message. 'agentcore': Amazon Bedrock AgentCore Runtime "
            "in the AWS account of the organization that launches it, the "
            "agent-runtimes image serving the spec "
            "(`agent-runtimes run --target agentcore`). The spec's engine is "
            "the default a launch may override. Distinct from `harness`, which "
            "says which agent program turns the loop; 'kagent' and 'agentcore' "
            "run 'pydantic-ai' only."
        ),
        alias="runtimeEngine",
    )

    sandbox_variant: Optional[str] = Field(
        default=None,
        description=(
            "Sandbox variant to use for this agent. "
            "Accepted values: 'eval' (default), 'jupyter-server' (Jupyter "
            "server), or a provider reached with its own credentials — "
            "'docker', 'datalayer', 'google-colab', 'kaggle', 'monty', "
            "'modal', 'daytona', 'cloudflare', 'coreweave', 'e2b', 'agentcore'."
        ),
        alias="sandboxVariant",
    )
    system_prompt: Optional[str] = Field(
        default=None,
        description="System prompt for the agent",
        alias="systemPrompt",
    )
    system_prompt_codemode_addons: Optional[str] = Field(
        default=None,
        description="Additional system prompt instructions when codemode is enabled",
        alias="systemPromptCodemodeAddons",
    )
    goal: Optional[str] = Field(
        default=None,
        description="User-facing objective for the agent",
    )
    delegable: List[AgentCapability] = Field(
        default_factory=list,
        description=(
            "What work this agent can be delegated. "
            "`protocol` below says how it is reached; this says what it is "
            "worth reaching it for. Empty means the spec has not said, and "
            "discovery reports that rather than guessing from tags. "
            "Deliberately not called `capabilities`: that field already exists "
            "on this model and means pydantic-ai capability configurations — "
            "guardrails, budgets, memory — which are runtime behaviours "
            "attached to an agent rather than work an orchestrator may hand it."
        ),
    )
    transport: Optional[str] = Field(
        default=None,
        description="How a page reaches it (e.g., 'ag-ui', 'acp', 'a2a', 'vercel-ai')",
    )
    ui: List[UiChoiceSpec] = Field(
        default_factory=list,
        description=(
            "Its UI plugins, each `{plugin, renderer}` (R8): a plugin of `agentspecs/ui` "
            "and the renderer of `agentspecs/ui-renderers` it is exposed through, when it is."
        ),
    )
    custom_ui: List[CustomUi] = Field(
        default_factory=list,
        alias="customUi",
        max_length=12,
        description=(
            "The UI plugins its builder defined in the Studio, without code: cards, "
            "buttons and indicators, data only (`custom_ui.custom_ui_problems`)"
        ),
    )

    @field_validator("custom_ui", mode="before")
    @classmethod
    def _custom_ui_rules(cls, value: Any) -> Any:
        """The rules the page draws them by, in its sentences, before the models."""
        return checked_custom_ui(value)

    protocols: List[str] = Field(
        default_factory=list,
        description=(
            "The agent protocols it speaks, ids of `agentspecs/protocols`. "
            "`protocol` above says how a page reaches it; this, what it speaks to the world."
        ),
    )
    triggers: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="What starts its work, each `{type, cron, event, at, description, prompt}`",
    )
    model_configuration: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Model configuration (temperature, max_tokens)",
        alias="modelConfig",
    )
    mcp_server_tools: Optional[List[Dict[str, Any]]] = Field(
        default=None,
        description="MCP server tool configurations with approval settings",
        alias="mcpServerTools",
    )
    guardrails: Optional[List[Dict[str, Any]]] = Field(
        default=None,
        description="Guardrail configurations",
    )
    capabilities: Optional[List[Dict[str, Any]]] = Field(
        default=None,
        description="Optional pydantic-ai capability configurations",
    )
    evals: Optional[Dict[str, Any]] = Field(
        default=None,
        description="How it is verified: `ready_at`, `cases`, `verified` and `suites`",
    )
    codemode: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Codemode configuration (enabled, token_reduction, speedup)",
    )
    output: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Output configuration (type/formats, template)",
    )
    advanced: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Advanced settings (cost_limit, time_limit, max_iterations, validation)",
    )
    checkpoints: Optional[Dict[str, Any]] = Field(
        default=None,
        description=(
            "Conversation checkpoint configuration: enabled, frequency "
            "(every_turn, every_tool, manual_only), max_checkpoints, store "
            "(in_memory, file)."
        ),
    )
    authorization_policy: Optional[str] = Field(
        default=None,
        description="Authorization policy",
        alias="authorizationPolicy",
    )
    policy: Optional[Dict[str, Any]] = Field(
        default=None,
        description=(
            "The agent's own ask of the Shield: `shield`, agent-shield's firewall "
            "rules — `egress` ('*' or hosts, host:port, addresses, CIDRs) and "
            "`ingress` (who may reach the agent's ports)."
        ),
    )
    notification_addresses: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Where it notifies (email, slack)",
    )
    memory: Optional[str] = Field(
        default=None,
        description="Memory backend identifier (e.g., 'ephemeral', 'mem0', 'memu', 'simplemem')",
    )
    memory_config: Optional[Dict[str, Any]] = Field(
        default=None,
        alias="memoryConfig",
        description="Optional backend-specific memory configuration (for example Mem0 faiss/pgvector settings).",
    )
    decider: Optional[str] = Field(
        default=None,
        description=(
            "How the agent decides: a decisions spec of the catalogue, `id:version` "
            "(e.g. 'jev:0.0.1'). Only an agent that names one decides; it brings the "
            "`decide` backend tool, asked of that spec's model."
        ),
    )
    pre_hooks: Optional[Dict[str, Any]] = Field(
        default=None,
        description=(
            "Pre-launch hooks. Supported keys: 'packages' (pip packages) and "
            "'sandbox' (Python code string or list of strings)."
        ),
        alias="preHooks",
    )
    post_hooks: Optional[Dict[str, Any]] = Field(
        default=None,
        description=(
            "Post-stop hooks. Supported keys: 'sandbox' (Python code string or "
            "list of strings)."
        ),
        alias="postHooks",
    )
    tool_hooks: Optional[Dict[str, Any]] = Field(
        default=None,
        description=(
            "Per-tool-call hooks. Supported keys: 'before_tool_execute', "
            "'after_tool_execute', 'on_tool_execute_error', and "
            "'deferred_tool_calls'. Hook steps can be plain Python (python) or "
            "module function references (function)."
        ),
        alias="toolHooks",
    )
    parameters: Optional[Dict[str, Any]] = Field(
        default=None,
        description="JSON schema describing agent launch parameters.",
    )
    subagents: Optional[SubAgentsConfig] = Field(
        default=None,
        description=(
            "Subagent delegation configuration. When set, the agent can "
            "delegate tasks to specialised child agents via the in-repo "
            "SubagentsCapability."
        ),
    )
    voice: Optional[AgentVoiceSpec] = Field(
        default=None,
        description=("Its voice: whether it listens and speaks, with which voice"),
    )
    identity: Optional[str] = Field(
        default=None,
        description=(
            "Who it acts as: an Identity of the catalogue (`agentspecs/identities`), "
            "`id` or `id:version`; unsaid, the platform's default."
        ),
    )


class GuardSignalSpec(BaseModel):
    """Something a Guard reports, which a Gate's condition reads."""

    name: str = Field(..., description="The name a Gate's `when` uses")
    type: str = Field(default="boolean", description="boolean, number or string")
    description: str = Field(default="", description="What it measures")


class GuardSpec(BaseModel):
    """A reusable check (`agentspecs/guards`): a Guard extends a Policy.

    The Policy is the Shield's document, the rules the Guard verifies the
    work stayed within. In the generated catalogue a Guard is resolved:
    `policy` names the Policy it extends, `id:version`, and
    `agent_runtimes.specs.guards.policy_of` gives it from the policies
    catalogue; nothing of the Policy is merged into the Guard.
    """

    id: str = Field(..., description="Unique Guard identifier")
    version: str = Field(default="0.0.1", description="Specification version")
    name: str = Field(..., description="Display name")
    description: str = Field(default="", description="What the Guard is for")
    policy: str = Field(
        ...,
        description="The Policy it extends, `id:version`, of the policies catalogue",
    )
    category: str = Field(
        ...,
        description=(
            "algorithmic, source-grounding, consensus, expert, policy-safety, "
            "regression-drift or outcome"
        ),
    )
    stages: List[str] = Field(
        default_factory=list,
        description="preflight, in_flight, post_run, continuous: where it may run",
    )
    method: str = Field(default="algorithmic", description="algorithmic, cog or human")
    check: str = Field(default="", description="What is verified")
    signals: List[GuardSignalSpec] = Field(
        default_factory=list, description="What it reports for a Gate to decide on"
    )
    required: bool = Field(
        default=True, description="Whether the work counts only once it has passed"
    )
    enabled: bool = Field(default=True, description="Whether an Op may name it")
    tags: List[str] = Field(default_factory=list)
    icon: Optional[str] = Field(default=None, description="Icon identifier")
    emoji: Optional[str] = Field(default=None, description="Emoji representation")


class GateSpec(BaseModel):
    """A decision point of an Op (`agentspecs/gates`): Guards check, Gates decide."""

    id: str = Field(..., description="Unique Gate identifier")
    version: str = Field(default="0.0.1", description="Specification version")
    name: str = Field(..., description="Display name")
    description: str = Field(default="", description="What decision it makes")
    stage: str = Field(default="post_run", description="The stage it decides at")
    guards: List[str] = Field(
        default_factory=list, description="The Guards whose results it reads"
    )
    when: str = Field(
        ..., description="The condition on its Guards' signals, or `always`"
    )
    then: str = Field(..., description="What happens when the condition holds")
    otherwise: str = Field(
        default="proceed", description="What happens when it does not"
    )
    signals: List[str] = Field(
        default_factory=list, description="The signals the condition reads"
    )
    reviewers: List[str] = Field(
        default_factory=list, description="The roles a decision is handed to"
    )
    max_retries: int = Field(default=0, description="How often `retry` may be decided")
    enabled: bool = Field(default=True, description="Whether an Op may name it")
    tags: List[str] = Field(default_factory=list)
    icon: Optional[str] = Field(default=None, description="Icon identifier")
    emoji: Optional[str] = Field(default=None, description="Emoji representation")


class TrackSpec(BaseModel):
    """What evidence a run keeps, and for how long (`agentspecs/tracks`)."""

    id: str = Field(..., description="Unique Track identifier")
    version: str = Field(default="0.0.1", description="Specification version")
    name: str = Field(..., description="Display name")
    description: str = Field(default="", description="What the record is for")
    retain_for: str = Field(..., description="The retention, e.g. `7_years`")
    retention_days: int = Field(default=0, description="The retention, as days")
    include: List[str] = Field(
        default_factory=list, description="What a record has to include"
    )
    readers: List[str] = Field(
        default_factory=list, description="The roles that may read a record"
    )
    redact: List[str] = Field(
        default_factory=list, description="Field patterns kept out of the record"
    )
    feeds_memory: bool = Field(
        default=False,
        description="Whether corrections and overrides feed Organizational Memory",
    )
    exchangeable: bool = Field(
        default=False, description="Whether a record may leave the Hub: it may not"
    )
    enabled: bool = Field(default=True, description="Whether an Op may name it")
    tags: List[str] = Field(default_factory=list)
    icon: Optional[str] = Field(default=None, description="Icon identifier")
    emoji: Optional[str] = Field(default=None, description="Emoji representation")


class BattleContestantSpec(BaseModel):
    """One side of a Battle: a scene played whole, or one agent (`agentspecs/battles`)."""

    id: str = Field(..., description="Its id in the Battle: `blue`, `red`, `left`")
    name: str = Field(default="", description="The name the audience sees")
    scene: str = Field(default="", description="A scene of the catalogue, played whole")
    agent: str = Field(default="", description="An agent of the catalogue")
    runs_in: Optional[str] = Field(
        default=None, description="For an agent: `browser` or `runtime`"
    )
    color: str = Field(default="", description="Its colour on stage")
    overrides: Dict[str, Any] = Field(
        default_factory=dict,
        description="What it plays differently of its agent: model, instructions, skills, context",
    )
    decision_model: str = Field(
        default="",
        description="A game's contestant played by a decision model: the page asks it a choice on what the arena shows and makes the move it chooses",
    )


class BattleRefereeSpec(BaseModel):
    """How a Battle's winner is decided."""

    decides_by: str = Field(..., description="`first_done`, `score` or `measure`")
    measure: str = Field(
        default="", description="For `measure`: the Guard that scores each outcome"
    )


class BattleEvalSpec(BaseModel):
    """An eval of the catalogue that confirms a contestant's result."""

    eval: str = Field(..., description="An eval of the catalogue, `id` or `id:version`")
    config: Dict[str, Any] = Field(
        default_factory=dict, description="What the evaluator is given"
    )
    says: str = Field(default="", description="What passing confirms")


class BattleRehearsalSpec(BaseModel):
    """What a played Battle has to show."""

    expects: List[str] = Field(default_factory=list)


class BattleSpec(BaseModel):
    """Scenes composed against each other, under one clock and a referee (`agentspecs/battles`)."""

    id: str = Field(..., description="Unique Battle identifier")
    version: str = Field(default="0.0.1", description="Specification version")
    name: str = Field(..., description="Display name")
    description: str = Field(default="", description="What the Battle shows")
    variant: str = Field(..., description="`race`, `game` or `challenge`")
    goal: str = Field(..., description="What every contestant is told")
    clock_seconds: int = Field(..., description="How long it may run")
    contestants: List[BattleContestantSpec] = Field(default_factory=list)
    referee: BattleRefereeSpec
    arena: Optional[str] = Field(
        default=None, description="For a game: `pong` or `invaders`"
    )
    evals: List[BattleEvalSpec] = Field(
        default_factory=list,
        description="The evals that confirm each contestant's result once the referee has a verdict",
    )
    rehearsal: BattleRehearsalSpec = Field(default_factory=BattleRehearsalSpec)
    enabled: bool = Field(default=True, description="Whether it may be played")
    tags: List[str] = Field(default_factory=list)
    icon: Optional[str] = Field(default=None, description="Icon identifier")
    emoji: Optional[str] = Field(default=None, description="Emoji representation")


class IdentityInboundSpec(BaseModel):
    """How a caller proves an Identity on the way in."""

    kind: str = Field(default="none")
    issuer: str = Field(default="")
    discovery_url: str = Field(default="")
    algorithms: List[str] = Field(default_factory=list)
    audiences: List[str] = Field(default_factory=list)
    clients: List[str] = Field(default_factory=list)
    scopes: List[str] = Field(default_factory=list)
    claims: Dict[str, str] = Field(default_factory=dict)
    lifetime_seconds: int = Field(default=0)


class IdentityWorkloadSpec(BaseModel):
    """The token an agent holds while it acts."""

    token: str = Field(default="none")
    lifetime_seconds: int = Field(default=0)


class IdentityCredentialProviderSpec(BaseModel):
    """A third party an Identity may obtain credentials for."""

    name: str
    kind: str = Field(default="oauth2")
    flow: str = Field(default="")
    scopes: List[str] = Field(default_factory=list)


class IdentityCredentialsSpec(BaseModel):
    """Where third-party credentials are kept."""

    vault: str = Field(default="none")
    providers: List[IdentityCredentialProviderSpec] = Field(default_factory=list)


class IdentityCustodySpec(BaseModel):
    """Who keeps an Identity's signing keys."""

    keys: str = Field(default="none")
    algorithm: str = Field(default="")


class IdentityConsentSpec(BaseModel):
    """Who consents, and who hosts the consent."""

    by: str = Field(default="none")
    hosted_by: str = Field(default="none")
    binding: bool = Field(default=False)


class IdentityPapSpec(BaseModel):
    """What the Personal Agent Protocol binds for an Identity."""

    roles: List[str]
    client_id_per_application: bool = Field(default=True)
    pairwise: bool = Field(default=True)
    dpop: bool = Field(default=True)


class IdentitySpec(BaseModel):
    """Who is acting, issued by whom, proven how (`agentspecs/identities`)."""

    id: str = Field(..., description="Unique Identity identifier")
    version: str = Field(default="0.0.1", description="Specification version")
    name: str = Field(..., description="Display name")
    description: str = Field(default="")
    subject: str = Field(
        ..., description="person, agent, organization, visitor or service"
    )
    provider: str = Field(..., description="datalayer, pap, aws-agentcore or oidc")
    protocols: List[str] = Field(default_factory=list)
    inbound: IdentityInboundSpec = Field(default_factory=IdentityInboundSpec)
    workload: IdentityWorkloadSpec = Field(default_factory=IdentityWorkloadSpec)
    credentials: IdentityCredentialsSpec = Field(
        default_factory=IdentityCredentialsSpec
    )
    custody: IdentityCustodySpec = Field(default_factory=IdentityCustodySpec)
    consent: IdentityConsentSpec = Field(default_factory=IdentityConsentSpec)
    pap: Optional[IdentityPapSpec] = Field(default=None)
    enabled: bool = Field(default=True)
    tags: List[str] = Field(default_factory=list)
    icon: str = Field(default="person")
    emoji: str = Field(default="")


class StageSpec(BaseModel):
    """Something of the catalogue put on stage, and where it plays (`agentspecs/stages`)."""

    id: str = Field(..., description="Unique Stage identifier")
    version: str = Field(default="0.0.1", description="Specification version")
    name: str = Field(
        default="", description="Display name; what it stages is named when unsaid"
    )
    description: str = Field(default="", description="What it shows")
    scene: str = Field(
        default="",
        description="A scene of the catalogue, played whole; one of scene, agent, battle and benchmark",
    )
    agent: str = Field(default="", description="An agent of the catalogue")
    battle: str = Field(default="", description="A Battle of the catalogue")
    benchmark: str = Field(
        default="", description="A playable benchmark of the catalogue"
    )
    deployments: Dict[str, str] = Field(
        default_factory=dict,
        description="Each member on a runtime to the slug of the deployment that answers for it",
    )
    public: bool = Field(
        default=False,
        description="Whether it has a page of its own that needs no account",
    )
    enabled: bool = Field(default=True, description="Whether it may be watched")
    tags: List[str] = Field(default_factory=list)
    icon: str = Field(default="", description="Icon identifier")
    emoji: str = Field(default="", description="Its face")

    @property
    def kind(self) -> str:
        """What is on it: `scene`, `agent`, `battle` or `benchmark`."""
        if self.scene:
            return "scene"
        if self.agent:
            return "agent"
        return "battle" if self.battle else "benchmark"


class OpAgentSpec(BaseModel):
    """An agent as an Op names it."""

    id: str = Field(..., description="The agent, in the agent catalogue")
    extends: str = Field(default="", description="The agent it extends, when it does")
    frames: List[str] = Field(default_factory=list, description="The Frames it carries")


class OpSupervisorSpec(BaseModel):
    """What coordinates the agents of an Op."""

    model: str = Field(..., description="The model that supervises")
    instructions: str = Field(default="", description="How the agents are sequenced")


class OpGuardsSpec(BaseModel):
    """The Guards of an Op, by the stage they run at, each resolved."""

    preflight: List[GuardSpec] = Field(default_factory=list)
    in_flight: List[GuardSpec] = Field(default_factory=list)
    post_run: List[GuardSpec] = Field(default_factory=list)
    continuous: List[GuardSpec] = Field(default_factory=list)


class OpSpec(BaseModel):
    """An orchestrated, supervised workflow (`agentspecs/ops`).

    Agents do the work; a validation strategy says how it is verified: Guards
    by stage, the Gates that decide, and the Track kept as evidence. In the
    generated catalogue an Op is resolved: everything it names is in it.
    """

    id: str = Field(..., description="Unique Op identifier")
    version: str = Field(default="0.0.1", description="Specification version")
    name: str = Field(..., description="Display name")
    description: str = Field(default="", description="The outcome it produces")
    owner: str = Field(..., description="Who is accountable for the outcome")
    goal: str = Field(default="", description="What a run is asked to achieve")
    agents: List[OpAgentSpec] = Field(
        default_factory=list, description="The agents that do the work"
    )
    frames: List[str] = Field(
        default_factory=list, description="Frames applied at the workflow level"
    )
    lineage: List[str] = Field(
        default_factory=list,
        description="Every Frame that orients the Op, its agents' included",
    )
    supervisor: OpSupervisorSpec = Field(..., description="What coordinates the agents")
    guards: OpGuardsSpec = Field(
        default_factory=OpGuardsSpec, description="The Guards, by stage"
    )
    frame_guards: List[FrameGuardSpec] = Field(
        default_factory=list, description="The checks its Frames declare"
    )
    gates: List[GateSpec] = Field(
        default_factory=list, description="The Gates, in the order they are met"
    )
    track: TrackSpec = Field(..., description="The Track kept as evidence")
    triggers: List[str] = Field(
        default_factory=list, description="launcher, command, button, schedule"
    )
    enabled: bool = Field(default=False, description="Whether it is offered today")
    tags: List[str] = Field(default_factory=list)
    icon: Optional[str] = Field(default=None, description="Icon identifier")
    emoji: Optional[str] = Field(default=None, description="Emoji representation")
    color: Optional[str] = Field(default=None, description="Accent colour")


class ActionConditionSpec(BaseModel):
    """An argument that makes a tool do something more than its own class."""

    argument: str = Field(..., description="The argument of the call")
    equals: List[Union[bool, int, float, str]] = Field(
        default_factory=list, description="Holds when the argument is any of these"
    )
    includes: List[Union[bool, int, float, str]] = Field(
        default_factory=list,
        description="Holds when the argument's values include any of these",
    )
    classes: List[str] = Field(
        default_factory=list, description="What the tool is then, besides its own"
    )


class ServerActionsSpec(BaseModel):
    """What the tools of an MCP server do to the world (`agentspecs.actions`)."""

    checked: Optional[str] = Field(
        default=None,
        description="The day the tool names were read off the running server; None when nobody looked",
    )
    default: List[str] = Field(
        default_factory=list,
        description="The classes of a tool nothing else names; empty means unknown",
    )
    tools: Dict[str, List[str]] = Field(
        default_factory=dict,
        description="What each tool does of its own, by name or pattern",
    )
    conditions: Dict[str, List[ActionConditionSpec]] = Field(
        default_factory=dict,
        description="What an argument makes a tool do besides, by tool",
    )
    signs: Dict[str, str] = Field(
        default_factory=dict,
        description=(
            "The argument carrying what a tool sends, signed with the "
            "agent's byline, by tool"
        ),
    )


class AgentConnectionSpec(BaseModel):
    """Something an agent reaches."""

    model_config = ConfigDict(populate_by_name=True)

    server: str = Field(..., description="An MCP server, `id` or `id:version`")
    access: str = Field(default="read", description="`read` or `write`")
    acts_as: str = Field(
        default="owner",
        alias="as",
        description="In whose name: `owner` or `user`",
    )
    only: List[str] = Field(
        default_factory=list,
        description="The tools it may use, by name or pattern; all when empty",
    )
    lent: bool = Field(
        default=False,
        strict=True,
        description=(
            "Whether its owner lends it (`as: user` to a lendable server): reached "
            "with the owner's secrets for whoever uses the agent, each call theirs"
        ),
    )


class AgentPapOperationSpec(BaseModel):
    """What a company agent does for the person once they confirm."""

    model_config = ConfigDict(populate_by_name=True)

    action: str = Field(..., description="The action's name at this company")
    tool: str = Field(
        ..., description="The agent's tool that does it, called with the terms"
    )
    summary: str = Field(
        ..., description="What the person is shown, `{term}` for each term"
    )


class AgentPapCompanyScopeSpec(BaseModel):
    """A scope a company agent offers (PAP draft 0.3 §4.4), as agentspecs checks it."""

    model_config = ConfigDict(populate_by_name=True)

    name: str = Field(..., description="The scope: `orders:read`")
    description: str = Field(..., description="What it allows, as a person reads it")
    changes: Optional[str] = Field(
        default=None,
        description="`none`, `reversible` or `irreversible`; derived from its tools when unsaid",
    )
    personal_data: Optional[bool] = Field(
        default=None, description="Whether it touches personal data"
    )


class AgentPapExcludedTaskSpec(BaseModel):
    """A task a company agent does not offer through the protocol (PAP draft 0.3 §8.1)."""

    model_config = ConfigDict(populate_by_name=True)

    task: str
    alternative: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Another way: `instructions` and/or `references`, as agentspecs checks it",
    )


class AgentPapCompanySpec(BaseModel):
    """The agent as a company personal agents work with."""

    model_config = ConfigDict(populate_by_name=True)

    enabled: bool = Field(default=False)
    signed_out: bool = Field(default=True)
    #: Whether it offers personal agents no sign-in (PAP `auth.disabled`, 0.3 as published): they ask
    #: only what anybody may ask, in nobody's account.
    sign_in_disabled: bool = Field(default=False)
    #: Whether it publishes the agent's public skills to personal agents as a `skill_index`
    #: (PAP 0.3 §9.4).
    publish_skills: bool = Field(default=False)
    #: Its website's two flags at PAP draft 0.4 (§6): a signed-in browser has the account's full
    #: access (`web.unscoped`), or personal agents are asked to use its agent and APIs (`web.disabled`).
    web_unscoped: bool = Field(default=False)
    web_disabled: bool = Field(default=False)
    #: How personal agents reach it: `agent`, `openapi`, `mcp`, `web` (PAP §3.1).
    interfaces: List[str] = Field(default_factory=lambda: ["agent"])
    scopes: List[AgentPapCompanyScopeSpec] = Field(default_factory=list)
    excluded_tasks: List[AgentPapExcludedTaskSpec] = Field(default_factory=list)
    extensions: List[str] = Field(default_factory=list)
    #: `any`, or `registered` personal agents only, each by its `client_id` URL.
    personal_agents: str = Field(default="any")
    registered_agents: List[str] = Field(default_factory=list)
    #: Derived from the agent's `openapi` (its operations carrying `x-pap`), never written.
    operations: List[AgentPapOperationSpec] = Field(default_factory=list, exclude=True)

    def scope_names(self) -> List[str]:
        """The names of the scopes it offers, in order."""
        return [scope.name for scope in self.scopes]


class AgentPapSpec(BaseModel):
    """Personal Agent Protocol: the companies it works with, and whether it is one."""

    model_config = ConfigDict(populate_by_name=True)

    profile: Optional[str] = Field(
        default=None,
        description="The Personal Agent Protocol profile it is written for: `draft-01`",
    )
    connections: List[Dict[str, Any]] = Field(default_factory=list)
    company: AgentPapCompanySpec = Field(default_factory=AgentPapCompanySpec)


class AgentPactRegisteredAgentSpec(BaseModel):
    """A personal agent a PACT business accepts (PACT 1.0 §3.1): its issuer and its keys."""

    model_config = ConfigDict(populate_by_name=True)

    issuer: str
    jwks_uri: str


class AgentPactBusinessSpec(BaseModel):
    """The agent as a PACT business: Datalayer
    the Provider, its owner the Brand (`brand` when said), the scopes a person
    may delegate and the personal agents its Maker registered.
    """

    model_config = ConfigDict(populate_by_name=True)

    enabled: bool = Field(default=False)
    brand: str = Field(default="")
    scopes: Dict[str, str] = Field(default_factory=dict)
    registered_agents: List[AgentPactRegisteredAgentSpec] = Field(default_factory=list)


class AgentPactSpec(BaseModel):
    """PACT 1.0: the businesses it works with as a person's agent,
    and whether it answers as one.

    Each connection names a Brand's domain (`brand`), the audience its Provider
    assigned, a level and the scopes it may ask each person for; never a
    credential. The gateway's `pact` toolset reaches each one.
    """

    model_config = ConfigDict(populate_by_name=True)

    connections: List[Dict[str, Any]] = Field(default_factory=list)
    business: AgentPactBusinessSpec = Field(default_factory=AgentPactBusinessSpec)


class AgentCommerceSpec(BaseModel):
    """UCP and ACP: the merchants it shops at for each person.

    Each merchant names its protocol (`ucp` or `acp`), its domain
    (`merchant`), a level and, to buy, the most one purchase may cost
    (`limit`); never a credential. Test merchants only, every purchase asked
    of the person: the gateway's `ucp` and `acp`
    toolsets reach each one.
    """

    model_config = ConfigDict(populate_by_name=True)

    merchants: List[Dict[str, Any]] = Field(default_factory=list)


class AgentSignedFetchSpec(BaseModel):
    """Signed fetch: the sites it reads pages of.

    Each site names an `id` and its exact domain (`site`); never a
    credential. The gateway's `signed-fetch` toolset reads a page there with
    GET only, every request signed with the agent's Web Bot Auth key.
    """

    model_config = ConfigDict(populate_by_name=True)

    sites: List[Dict[str, Any]] = Field(default_factory=list)


class AgentPairSpec(BaseModel):
    """One of a pair of examples, a PACT business and the personal agent that asks it:
    when a person has copied both, the
    Studio registers the personal agent's copy with the business's copy.
    """

    model_config = ConfigDict(populate_by_name=True)

    id: str = Field(..., description="The pair's id, the same on both of its agents")
    role: Literal["business", "personal_agent"] = Field(
        ..., description="Which side of the pair it is"
    )


class AgentA2AExtensionSpec(BaseModel):
    """An A2A extension the agent's Agent Card advertises."""

    uri: str = Field(..., description="The extension's URI")
    description: str = Field(default="")
    required: bool = Field(default=False)
    params: Dict[str, Any] = Field(default_factory=dict)


class AgentA2ASpec(BaseModel):
    """A2A: the extensions its Agent Card advertises, beside the runtime's own."""

    extensions: List[AgentA2AExtensionSpec] = Field(default_factory=list)


class AgentRuleSpec(BaseModel):
    """When an agent acts alone, and when it asks."""

    action: str = Field(..., description="The action, in the words a person reads")
    applies_to: List[str] = Field(
        default_factory=list,
        description="Classes of action, or tools (`server.tool`), the rule applies to",
    )
    behaviour: str = Field(
        ..., description="`do_it`, `if_asked`, `ask_first` or `leave_to_me`"
    )


class AgentSpaceGrantSpec(BaseModel):
    """A Space an agent may reach."""

    space: str
    access: str = Field(default="read", description="`read` or `write`")


class AgentRepositorySpec(BaseModel):
    """A repository lent to an agent's computer, checked out at one commit as its workspace."""

    url: str = Field(..., description="The repository, an https:// git URL")
    revision: str = Field(..., description="The full commit sha it is checked out at")


class AgentComputerSpec(BaseModel):
    """What an agent may do on its own computer; each off until turned on."""

    browse: bool = False
    files: bool = False
    shell: bool = False
    repository: Optional[AgentRepositorySpec] = None


class AgentPermissionsSpec(BaseModel):
    """What an agent may reach beside its connections. Nothing, unless said."""

    spaces: List[AgentSpaceGrantSpec] = Field(default_factory=list)
    computer: AgentComputerSpec = Field(default_factory=AgentComputerSpec)


class AgentCommandSpec(BaseModel):
    """A slash command the user picks in the composer."""

    name: str = Field(..., description="What follows the slash")
    description: str
    prompt: str = Field(
        ..., description="What picking it sends: `{input}` the words typed after it"
    )


class AgentModeOptionSpec(BaseModel):
    """One position of a mode switch."""

    id: str
    label: str
    description: str = ""
    instructions: str = Field(
        default="", description="What the agent is told in every run in this mode"
    )
    model: Optional[str] = Field(
        default=None, description="The model a run in this mode runs on"
    )


class AgentModeSpec(BaseModel):
    """A mode switch in the composer."""

    id: str
    label: str
    options: List[AgentModeOptionSpec]
    default: Optional[str] = Field(
        default=None, description="The option it starts on; the first when unsaid"
    )


class AgentProfileSpec(BaseModel):
    """One of several assistants in one agent."""

    id: str
    label: str
    description: str = ""
    instructions: str = Field(
        default="", description="What the agent is told in every run with this profile"
    )
    model: Optional[str] = Field(
        default=None,
        description="The model it runs on; a mode's model wins over it",
    )
    suggestions: List[AgentSuggestion] = Field(
        default_factory=list,
        description="Its first messages, in place of the agent's",
    )


class AgentSuggestionTranslationSpec(BaseModel):
    """A suggestion in another language."""

    summary: str = ""
    text: str = ""


class AgentFieldTranslationSpec(BaseModel):
    """A field of the settings in another language."""

    title: str = ""
    description: str = ""
    options: Dict[str, str] = Field(
        default_factory=dict, description="What each value reads as, by the value"
    )


class AgentOptionTranslationSpec(BaseModel):
    """An option of a mode in another language."""

    label: str = ""
    description: str = ""


class AgentModeTranslationSpec(BaseModel):
    """A mode in another language."""

    label: str = ""
    options: Dict[str, AgentOptionTranslationSpec] = Field(default_factory=dict)


class AgentProfileTranslationSpec(BaseModel):
    """A profile in another language."""

    label: str = ""
    description: str = ""


class AgentTranslationSpec(BaseModel):
    """What a person reads of an agent in another language."""

    name: str = ""
    description: str = ""
    welcome_message: str = ""
    suggestions: Dict[str, AgentSuggestionTranslationSpec] = Field(
        default_factory=dict, description="By the suggestion's label"
    )
    categories: Dict[str, str] = Field(default_factory=dict)
    settings: Dict[str, AgentFieldTranslationSpec] = Field(default_factory=dict)
    commands: Dict[str, str] = Field(default_factory=dict)
    modes: Dict[str, AgentModeTranslationSpec] = Field(default_factory=dict)
    profiles: Dict[str, AgentProfileTranslationSpec] = Field(default_factory=dict)


class AgentSurfaceSpec(BaseModel):
    """The component tree a user meets, over the approved catalog (A2UI)."""

    protocol: str = Field(default="a2ui/v0.9")
    components: List[Dict[str, Any]] = Field(default_factory=list)
    composed_by: str = Field(default="")
    composed_at: str = Field(default="")


class AgentUploadKindSpec(BaseModel):
    """A kind of file a person may send, and how large."""

    type: str = Field(
        ...,
        description="A media type, a family of them (`image/*`) or an extension (`.csv`)",
    )
    max_mb: float = Field(
        default=10, description="The largest file of this kind, in MB"
    )


class AgentUploadsSpec(BaseModel):
    """What a person may send in the composer without being asked."""

    kinds: List[AgentUploadKindSpec] = Field(default_factory=list)
    max_files: int = Field(
        default=5, description="The most files sent with one message"
    )


class AgentCustomComponentSpec(BaseModel):
    """A component its developer wrote, of one agent only.

    Reviewed as the catalog's own — its properties a JSON Schema, what it
    shows and sends bindings — and drawn in a sandboxed frame of no origin
    from the built ES module at ``source``.
    """

    name: str = Field(..., description="Its name on a surface (`Gauge`)")
    description: str = Field(..., description="What it is for, in a sentence")
    props: Dict[str, Any] = Field(
        default_factory=lambda: {"type": "object", "properties": {}},
        description="Its properties: the JSON Schema of an object",
    )
    shows: List[str] = Field(
        default_factory=list, description="What it shows: bindings"
    )
    sends: List[str] = Field(
        default_factory=list, description="What it sends back: bindings"
    )
    source: str = Field(
        ...,
        description=(
            "Its built ES module: an address, or a file of the agent's "
            "folder served from its package"
        ),
    )
    integrity: str = Field(
        default="", description="Its Subresource Integrity hash (`sha384-…`)"
    )
    height: int = Field(default=240, description="Its height on the page, in pixels")
    example: Optional[Dict[str, Any]] = Field(
        default=None, description="A configuration its schema accepts"
    )

    def catalog_entry(self, version: str) -> ComponentSpec:
        """It as the catalog lists a component."""
        return ComponentSpec(
            id=self.name,
            name=self.name,
            description=self.description,
            category="custom",
            emoji="\N{JIGSAW PUZZLE PIECE}",
            version=version,
            standard=False,
            properties=self.props,
            bindings=ComponentBindingsSpec(shows=self.shows, sends=self.sends),
            events=["send"] if self.sends else [],
            example=self.example,
        )


class AgentPageOutputSpec(BaseModel):
    """One thing a widget's page shows for its inputs."""

    name: str = Field(..., description="Where the page shows it: `/outputs/<name>`")
    title: str = Field(default="", description="What a person reads above it")
    component: str = Field(
        default="Text",
        description=(
            "`Text`, `Image`, `Table` or `Chart`, or a component of the agent's own"
        ),
    )
    props: Dict[str, Any] = Field(
        default_factory=dict, description="The component's other properties"
    )


class AgentPageSpec(BaseModel):
    """A widget's page written in its code: `@app.page`."""

    function: str = Field(..., description="The function of its code that runs it")
    inputs: Dict[str, Any] = Field(
        ..., description="The JSON Schema of a form: its inputs, by name"
    )
    inputs_ui: Optional[Dict[str, Any]] = Field(
        default=None, description="How its inputs are drawn: a uiSchema by field name"
    )
    outputs: List[AgentPageOutputSpec] = Field(
        default_factory=list, description="What it shows, each at `/outputs/<name>`"
    )
    live: bool = Field(
        default=True,
        description="Whether it runs again as an input changes; else on Run",
    )


class AgentActionSpec(BaseModel):
    """An action of an agent's code a person presses (`@app.action`):
    its name, and the JSON Schema of its payload.
    """

    name: str = Field(..., description="Its name, as its button presses it")
    description: str = Field(default="", description="What it does, in a sentence")
    payload: Optional[Dict[str, Any]] = Field(
        default=None,
        description="The JSON Schema of what it is pressed with; none when it takes nothing",
    )


class AgentAvatarModel3DSpec(BaseModel):
    """An avatar that is a 3D model (glTF): the default robot when no url is said."""

    kind: Literal["model3d"] = "model3d"
    url: str = Field(default="", description="The https address of a `.glb` or `.gltf`")


class AgentInterfaceSpec(BaseModel):
    """What the user of an agent sees."""

    layout: str = Field(default="chat", description="`chat`, `page` or `split`")
    accent: Optional[str] = Field(
        default=None,
        description="The agent's one colour over its theme; the theme's own colours when unsaid",
    )
    theme: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Its theme, `{variant, mode}` (primer-addons' themes), when it names one",
    )
    commands: List[AgentCommandSpec] = Field(
        default_factory=list, description="Slash commands picked in the composer"
    )
    modes: List[AgentModeSpec] = Field(
        default_factory=list, description="Mode switches in the composer"
    )
    actions: List[AgentActionSpec] = Field(
        default_factory=list,
        description="The actions of its code a person presses, typed",
    )
    profiles: List[AgentProfileSpec] = Field(
        default_factory=list,
        description="Several assistants in one agent, picked before the conversation",
    )
    settings: Optional[Dict[str, Any]] = Field(
        default=None,
        description=(
            "What the user may set: the JSON Schema of a form, an object of "
            "named fields; none when unsaid"
        ),
    )
    settings_ui: Optional[Dict[str, Any]] = Field(
        default=None,
        description="How the settings' fields are drawn: a uiSchema by field name",
    )
    language: str = Field(
        default="en",
        description="The language its own words are in, BCP 47",
    )
    translations: Dict[str, AgentTranslationSpec] = Field(
        default_factory=dict,
        description="Its words in other languages, by BCP 47 tag",
    )
    uploads: Optional[AgentUploadsSpec] = Field(
        default=None,
        description=(
            "What a person may send in the composer without being asked, by "
            "kind and size; none when unsaid: no file with a message"
        ),
    )
    components: List[str] = Field(
        default_factory=list,
        description="The components of the catalog the surface may use",
    )
    custom_components: List[AgentCustomComponentSpec] = Field(
        default_factory=list,
        description="Components its developer wrote, of it alone",
    )
    surface: Optional[AgentSurfaceSpec] = None
    page: Optional[AgentPageSpec] = Field(
        default=None,
        description=(
            "A widget's page written in its code: its inputs a form, "
            "its outputs values, run again as an input changes"
        ),
    )
    avatar: Optional[Union[str, AgentAvatarModel3DSpec]] = Field(
        default=None,
        description=(
            "The avatar its floating assistant shows: by the id a plugin "
            "contributes it under (`orb` is Datalayer's orb, acting out each state; "
            "`paperclip`, `wizard`, `cat`, `eyes` Datalayer's drawings; "
            "`clippy-js-clippy` to `clippy-js-bonzi` the clippy.js characters, "
            "Microsoft's, fetched from jsDelivr when shown), or a 3D model, "
            "`{kind: model3d, url}`; "
            "the paper clip when unsaid"
        ),
    )
    balloon: Optional[Literal["history", "current"]] = Field(
        default=None,
        description=(
            "How its floating assistant's balloon shows the conversation: "
            "`history` (every message, the composer last) or `current` (only "
            "what it says or does now); the page's own when unsaid"
        ),
    )
    outputs: List[str] = Field(
        default_factory=list,
        description=(
            "The formats its answers come in, by media type, words first "
            "(`text/markdown`, then `application/x-ipynb+json` for a Jupyter "
            "notebook): over A2A, its agent card's output modes; plain text "
            "alone when empty"
        ),
    )
    composer_portal_disabled: bool = Field(
        default=False,
        description=(
            "Whether its chat leaves out the Composer button (`composer-portal`), "
            "which every agent's chat has in its toolbar otherwise"
        ),
    )
    plugin_manager_disabled: bool = Field(
        default=False,
        description=(
            "Whether it leaves out the plugins manager's button (`plugin-manager`), "
            "which every agent has in its chat's footer otherwise"
        ),
    )


class AgentTestFileSpec(BaseModel):
    """A text file a test gives with what it asks, as a person gives one on its page."""

    name: str
    text: str


class AgentTestTurnSpec(BaseModel):
    """One turn of a test's conversation: what the person says, the option of
    a choice they pick, or an action of its code they press, with its payload.
    """

    say: str = ""
    choose: str = ""
    press: str = ""
    payload: Dict[str, Any] = Field(default_factory=dict)

    def in_words(self) -> str:
        """The turn as a person reads it in a test's conversation."""
        if self.say.strip():
            return f"The person says: {self.say.strip()}"
        if self.choose.strip():
            return f"The person chooses: {self.choose.strip()}"
        given = json.dumps(self.payload, ensure_ascii=False) if self.payload else ""
        return f"The person presses {self.press}" + (f" with {given}" if given else "")


class AgentTestCaseSpec(BaseModel):
    """An example of what an agent should do, in plain words: one
    message (``ask``), or a short conversation (``turns``) judged whole.
    """

    ask: str = Field(
        default="", description="What it is asked, in one message; none with turns"
    )
    turns: List[AgentTestTurnSpec] = Field(
        default_factory=list,
        description=(
            "The conversation it is had in, turn by turn, in place of one message"
        ),
    )
    expect: str
    code: str = Field(
        default="",
        description=(
            "The function of its code that decides the case, by name; "
            "`expect` says it in words"
        ),
    )
    files: List[AgentTestFileSpec] = Field(
        default_factory=list,
        description="Text files it is given with what it is asked, in the message after it",
    )

    def in_words(self) -> str:
        """What the test asks, as a person reads it: its message, or its turns."""
        if not self.turns:
            return self.ask
        return "\n".join(turn.in_words() for turn in self.turns)


class AgentVerifiedSpec(BaseModel):
    """What was verified, and how, each in a sentence."""

    live: List[str] = Field(default_factory=list, description="What was tried live")
    recorded: List[str] = Field(
        default_factory=list, description="What runs on recorded data"
    )
    unverified: List[str] = Field(
        default_factory=list, description="What is not verified yet"
    )


class AgentEvalSuiteSpec(BaseModel):
    """A suite an agent is evaluated on: a name, a category, its size."""

    name: str
    category: str = ""
    task_count: int = 0


class AgentEvalsSpec(BaseModel):
    """How an agent is verified: its test conversations, and the suites it is
    evaluated on (agentspecs `AgentEvals`).
    """

    ready_at: float = Field(
        default=0.8, description="The share of tests that has to pass"
    )
    evalset: str = Field(default="")
    cases: List[AgentTestCaseSpec] = Field(default_factory=list)
    verified: AgentVerifiedSpec = Field(default_factory=AgentVerifiedSpec)
    suites: List[AgentEvalSuiteSpec] = Field(default_factory=list)


class AgentRecordSpec(BaseModel):
    """What is kept of what an agent did, and for how long."""

    keep_for: str = Field(default="1_years")
    retention_days: int = Field(default=365, description="The retention, as days")
    include: List[str] = Field(default_factory=list)
    suggest_tests: bool = Field(
        default=False,
        description="Whether its conversations may be used to suggest tests",
    )


class AgentCodeCheckSpec(BaseModel):
    """A check written in an agent's code: `@app.check`."""

    name: str = Field(..., description="The function of its code that checks")
    on: str = Field(..., description="`answer` or `tool_call`: where it runs")
    description: str = Field(..., description="What it checks, in a sentence")


class AgentChecksSpec(BaseModel):
    """Optional checks from the catalogue, and its code's own."""

    guards: List[str] = Field(default_factory=list)
    gates: List[str] = Field(default_factory=list)
    track: str = Field(default="")
    code: List[AgentCodeCheckSpec] = Field(
        default_factory=list, description="Checks written in its code"
    )


class AgentCodeToolSpec(BaseModel):
    """A tool of an agent's own, written in its code: `@app.tool`."""

    name: str = Field(..., description="What the agent calls, and a rule names")
    description: str = Field(..., description="What it does, for the agent")
    parameters: Dict[str, Any] = Field(
        default_factory=lambda: {"type": "object", "properties": {}},
        description="The JSON Schema of its arguments",
    )
    does: List[str] = Field(
        ..., description="What it does, by class of action: what the rules decide"
    )


class AgentHostedSpec(BaseModel):
    """An agent at an address of its own."""

    visibility: str = Field(default="private")
    slug: str = Field(default="")


class AgentHostFunctionSpec(BaseModel):
    """A function of the host page the agent it extends may call."""

    name: str = Field(..., description="Called as the tool `host_<name>`")
    description: str = Field(..., description="What it does, for the agent")
    parameters: Dict[str, Any] = Field(
        default_factory=lambda: {"type": "object", "properties": {}},
        description="Its arguments, as a JSON Schema object",
    )


class AgentHostBridgeSpec(BaseModel):
    """What the host page and an embedded agent say to each other."""

    context: List[str] = Field(
        default_factory=list,
        description="The host's values it reads with `host_context`: `user`, `page`, its own",
    )
    functions: List[AgentHostFunctionSpec] = Field(default_factory=list)
    user: str = Field(
        default="claimed",
        description=(
            "Who its user is: `claimed`, what the page says; `signed`, only a token the "
            "host's server signed with the deployment's secret"
        ),
    )

    @property
    def signed_user(self) -> bool:
        """Whether a session is opened only for a user the host's server signed."""
        return self.user == "signed"


class AgentEmbeddedSpec(BaseModel):
    """An agent inside another product's page."""

    mode: str = Field(
        default="inline", description="`inline`, `bubble`, `panel` or `assistant`"
    )
    origins: List[str] = Field(default_factory=list)
    host: Optional[AgentHostBridgeSpec] = Field(
        default=None,
        description="What the host page passes it, the functions it offers, and who its user is",
    )


class AgentDeploymentSpec(BaseModel):
    """Where an agent goes."""

    hosted: Optional[AgentHostedSpec] = None
    embedded: Optional[AgentEmbeddedSpec] = None


class AgentTriggerSpec(BaseModel):
    """What starts a worker's work."""

    type: str = Field(..., description="`schedule`, `event` or `once`")
    cron: str = Field(default="")
    event: str = Field(default="")
    at: str = Field(default="")
    description: str = Field(default="")
    prompt: str = Field(default="")


class AgentCriterionSpec(BaseModel):
    """What an alternative is weighed on."""

    name: str
    kind: str = Field(default="metric")
    weight: float = Field(default=1)
    instructions: str = Field(default="")
    options: List[str] = Field(default_factory=list)
    direction: str = Field(default="higher")
    measure: str = Field(default="")


class AgentScenarioSpec(BaseModel):
    """A named set of weights."""

    name: str
    weights: Dict[str, float] = Field(default_factory=dict)


class AgentDecisionSpec(BaseModel):
    """What a decision agent decides."""

    question: str
    alternatives: List[str] = Field(default_factory=list)
    criteria: List[AgentCriterionSpec] = Field(default_factory=list)
    min_confidence: float = Field(default=0)
    scenarios: List[AgentScenarioSpec] = Field(default_factory=list)
    decision_model: str = Field(default="")


class AgentSampleDocumentSpec(BaseModel):
    """A document of its `contents`, as Datalayer publishes it with the agent."""

    name: str
    file: str
    text: str


class AgentSampleAlternativeSpec(BaseModel):
    """An alternative a decision is tried on, and what is known about it."""

    name: str
    evidence: str
    metrics: Dict[str, float] = Field(default_factory=dict)


class AgentSamplesSpec(BaseModel):
    """What it is tried on before it is anybody's: read only."""

    documents: List[AgentSampleDocumentSpec] = Field(default_factory=list)
    alternatives: List[AgentSampleAlternativeSpec] = Field(default_factory=list)


class AgentSpec(BaseModel):
    """An agent as its spec says it (`schema: agent/v1`, agentspecs `AgentSpec`).

    What a person uses and relies on: a chat, a widget, a decision or a
    worker, with its interface, rules, evals and a place to run. In the
    generated catalogue (`agent_runtimes.specs.catalogue`) it is flat — what it
    says over the agent it `extends` resolved by agentspecs — and carries its
    layout and what it names that is not enabled (`setup`). How it runs (model,
    harness, runtime engine) is its run view, `Agentspec`, of the same id.
    """

    # What it does not know is refused.
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    schema_: str = Field(
        default="agent/v1", alias="schema", description="The version of the spec"
    )
    id: str = Field(..., description="Unique agent identifier")
    version: str = Field(default="0.0.1", description="Agent version")
    name: str = Field(..., description="Display name")
    kind: str = Field(
        default="chat",
        description="`chat` (when unsaid), `widget`, `decision` or `worker`",
    )
    description: str = Field(default="", description="What it does")
    tagline: str = Field(default="", description="What it does, in one line")
    presentation: str = Field(
        default="", description="What it is, as one Markdown document"
    )
    owner: str = Field(default="", description="Who answers for it")
    extends: str = Field(
        default="",
        description="The agent it builds on, `id` or `id:version`, as it was written",
    )
    system_prompt: str = Field(
        default="",
        description="Its system prompt, flat: what it says over the agent it extends included",
    )
    system_prompt_append: str = Field(
        default="",
        description=(
            "What it says after the system prompt of the agent it extends, as written: "
            "told on top of that agent's run view when it runs on it"
        ),
    )
    model: str = Field(default="")
    skills: List[str] = Field(default_factory=list)
    backend_tools: List[str] = Field(default_factory=list)
    frontend_tools: List[str] = Field(default_factory=list)
    code_tools: List[AgentCodeToolSpec] = Field(
        default_factory=list,
        description="Tools of its own, written in its code",
    )
    openapi: Optional[Dict[str, Any]] = Field(
        default=None,
        description=(
            "What it answers when called, as an OpenAPI 3.1 document, as agentspecs "
            "checks it: its MCP tools, REST endpoints and PAP operations (`x-pap`)"
        ),
    )
    context: List[str] = Field(
        default_factory=list, description="The Frames it works under"
    )
    contents: List[str] = Field(
        default_factory=list, description="The documents it answers from"
    )
    mcp_servers: List[AgentConnectionSpec] = Field(
        default_factory=list,
        description="The MCP servers it reaches: each how far, in whose name and which tools",
    )
    protocols: List[str] = Field(
        default_factory=list,
        description="The agent protocols it speaks, ids of `agentspecs/protocols`",
    )
    ui: List[UiChoiceSpec] = Field(
        default_factory=list,
        description="Its UI plugins, each `{plugin, renderer}` (R8)",
    )
    custom_ui: List[CustomUi] = Field(
        default_factory=list,
        max_length=12,
        description=(
            "The UI plugins its builder defined in the Studio, without code: cards, "
            "buttons and indicators, data only (`custom_ui.custom_ui_problems`)"
        ),
    )

    @field_validator("custom_ui", mode="before")
    @classmethod
    def _custom_ui_rules(cls, value: Any) -> Any:
        """The rules the page draws them by, in its sentences, before the models."""
        return checked_custom_ui(value)

    pap: AgentPapSpec = Field(default_factory=AgentPapSpec)
    pact: AgentPactSpec = Field(default_factory=AgentPactSpec)
    commerce: AgentCommerceSpec = Field(default_factory=AgentCommerceSpec)
    signed_fetch: AgentSignedFetchSpec = Field(default_factory=AgentSignedFetchSpec)
    pair: Optional[AgentPairSpec] = None
    a2a: AgentA2ASpec = Field(default_factory=AgentA2ASpec)
    rules: List[AgentRuleSpec] = Field(default_factory=list)
    permissions: AgentPermissionsSpec = Field(default_factory=AgentPermissionsSpec)
    interface: AgentInterfaceSpec = Field(default_factory=AgentInterfaceSpec)
    welcome_message: str = Field(default="", description="What it says first")
    suggestions: List[AgentSuggestion] = Field(
        default_factory=list, description="The first messages it offers"
    )
    voice: AgentVoiceSpec = Field(
        default_factory=AgentVoiceSpec,
        description="Its voice: whether it listens and speaks, with which voice",
    )
    evals: AgentEvalsSpec = Field(default_factory=AgentEvalsSpec)
    record: AgentRecordSpec = Field(default_factory=AgentRecordSpec)
    checks: AgentChecksSpec = Field(default_factory=AgentChecksSpec)
    deployment: AgentDeploymentSpec = Field(default_factory=AgentDeploymentSpec)
    goal: str = Field(default="", description="For a worker: what it works toward")
    triggers: List[AgentTriggerSpec] = Field(default_factory=list)
    memory: str = Field(default="")
    notifications: List[str] = Field(
        default_factory=list, description="The channels it notifies on"
    )
    decision: Optional[AgentDecisionSpec] = None
    samples: AgentSamplesSpec = Field(
        default_factory=AgentSamplesSpec,
        description="What it is tried on before it is anybody's, published with it",
    )
    setup: List[str] = Field(
        default_factory=list,
        description="What it names that is not enabled today, in sentences",
    )
    enabled: bool = Field(default=True, description="Whether it is offered today")
    listed: bool = Field(
        default=True, description="Whether the pickers offer it; run by id when not"
    )
    example: bool = Field(
        default=False,
        description="Whether it is one of the examples the Studio lists to start from",
    )
    unavailable_because: str = Field(
        default="",
        description=(
            "Why it is not offered today, in a sentence its page shows: "
            "said when `enabled` is false, and only then"
        ),
    )
    tags: List[str] = Field(default_factory=list)
    icon: Optional[str] = Field(default=None, description="Icon identifier")
    emoji: str = Field(
        default="\U0001f440",
        description="Its face: one emoji, shown wherever the agent appears",
    )
    avatar: str = Field(
        default="",
        description="Its avatar, by name, from the drawings people choose theirs from; its emoji when unsaid",
    )
    banner: str = Field(
        default="",
        description="Its banner, by name, from the set people choose theirs from; the one its id seeds when unsaid",
    )
    resets: List[str] = Field(
        default_factory=list,
        exclude=True,
        description=(
            "The attributes it says `null`: what its agent says of them is reset, "
            "not inherited (agentspecs `AgentSpec.resets`)"
        ),
    )

    @model_validator(mode="before")
    @classmethod
    def _resets_from_nulls(cls, data: Any) -> Any:
        """An attribute said `null` kept apart from one left out, as agentspecs reads it."""
        if not isinstance(data, dict):
            return data
        nulls = [
            key for key, value in data.items() if value is None and key != "resets"
        ]
        if not nulls:
            return data
        kept = {key: value for key, value in data.items() if value is not None}
        kept["resets"] = sorted({*(data.get("resets") or []), *nulls})
        return kept

    @model_validator(mode="after")
    def _pap_operations_of_its_openapi(self) -> "AgentSpec":
        """`pap.company.operations`, from its `openapi` (agentspecs `pap_operations`)."""
        if self.openapi:
            from agentspecs.agents import pap_operations

            self.pap.company.operations = [
                AgentPapOperationSpec.model_validate(operation.model_dump(mode="json"))
                for operation in pap_operations(self.openapi)
            ]
        return self

    def tool(self, name: str) -> Optional[AgentCodeToolSpec]:
        """Find its own tool of that name, or None."""
        for tool in self.code_tools:
            if tool.name == name:
                return tool
        return None


class TeamSubagentspec(BaseModel):
    """A specialist a team member may hand work to.

    The same shape as a subagent on an agent spec: delegation is one idea, and
    it should be written the same way wherever it appears.
    """

    name: str = Field(..., description="How the member addresses it, e.g. `@CellFixer`")
    ref: str = Field(
        default="", description="Agent catalogue reference, `id` or `id:version`"
    )
    description: str = Field(
        default="", description="What it is for, and when to reach for it"
    )
    instructions: str = Field(
        default="", description="System prompt, for a subagent defined only here"
    )

    model_config = {"populate_by_name": True}


class TeamLinkSpec(BaseModel):
    """One member asking another directly, over a protocol (agentspecs `TeamLink`)."""

    member: str = Field(..., description="The member asked, by its id in the team")
    over: Literal["a2a", "mcp", "acp"] = Field(
        default="a2a",
        description="The protocol: `a2a` to an agent or an agent, `mcp` to a server member",
    )


class TeamAgentspec(BaseModel):
    """Specification for an agent within a team."""

    id: str = Field(..., description="Agent identifier within the team")
    name: str = Field(default="", description="Display name for the team agent")
    ref: str = Field(
        default="",
        description=(
            "Agent catalogue reference, `id` or `id:version`. A member that "
            "names one inherits its model, tools, prompt and subagents; the "
            "fields below then say what is different about it in this team."
        ),
    )
    agent: str = Field(
        default="",
        description=(
            "Agent catalogue reference, in place of `ref`: the member is that "
            "agent whole, with its prompt, connections, rules and interface"
        ),
    )
    server: str = Field(
        default="",
        description=(
            "MCP server catalogue reference, in place of `ref` and `app`: the "
            "member is that server, a system of the scene the others reach over "
            "MCP"
        ),
    )
    harness: str = Field(
        default="",
        description=(
            "Harness catalogue id, in place of `ref`, `app` and `server`: the member "
            "is that agent program over ACP behind the Shield, asked over A2A or ACP "
            "with a budget, a deadline and a manifest"
        ),
    )
    runs_in: Optional[Literal["browser", "runtime"]] = Field(
        default=None,
        description="Where its loop turns: in the person's browser, or on a runtime",
    )
    talks_to: List["TeamLinkSpec"] = Field(
        default_factory=list,
        description="The members it asks directly while it works, and over what",
    )
    role: str = Field(
        default="contributor",
        description="Structural role: coordinator, initiator, contributor, reviewer or finalizer",
    )
    goal: str = Field(default="", description="Goal or objective for this agent")
    depends_on: list[str] = Field(
        default_factory=list,
        description=(
            "Member ids that must finish first. What makes the running order "
            "computable — it replaced a prose `trigger` that read well and "
            "could not be executed."
        ),
        alias="dependsOn",
    )
    subagents: list[TeamSubagentspec] = Field(
        default_factory=list, description="Specialists this member may delegate to"
    )
    model: str = Field(default="", description="AI model identifier")
    mcp_server: str = Field(
        default="", description="MCP server used by this agent", alias="mcpServer"
    )
    tools: list[str] = Field(
        default_factory=list, description="Tools available to this agent"
    )
    trigger: str = Field(
        default="",
        description=(
            "What starts this member from outside the team — an event, a "
            "schedule. Distinct from `depends_on`, which is what it waits for "
            "inside."
        ),
    )
    approval: str = Field(
        default="auto", description="Approval policy: 'auto' or 'manual'"
    )

    model_config = {"populate_by_name": True}


class TeamDelegationSpec(BaseModel):
    """How far members may hand work to each other, and to subagents."""

    max_depth: int = Field(
        default=2,
        description="Levels of delegation allowed; 0 forbids it",
        alias="maxDepth",
    )
    allow_peer_delegation: bool = Field(
        default=False,
        description="Whether a member may hand work to another member",
        alias="allowPeerDelegation",
    )
    include_general_purpose: bool = Field(
        default=False,
        description="Whether members also get the general-purpose subagent",
        alias="includeGeneralPurpose",
    )

    model_config = {"populate_by_name": True}


class TeamContextSpec(BaseModel):
    """What each member of a team is told about the conversation so far.

    The two things every multi-agent framework does, named rather than assumed:

    - ``shared`` — one thread, and every member is sent all of it. What a
      supervisor team wants: routing only makes sense if the member receiving
      the work can see what was already said. AutoGen group chats, LangGraph
      supervisors and OpenAI handoffs all work this way.
    - ``isolated`` — a thread per member, swapped when the person switches.
      What a delegation model wants: the child runs blind and returns a result,
      as Claude Code subagents and CrewAI tasks do. Choose it when members
      would mislead each other more than they would help.
    - ``own-turns`` — one thread on screen, but each member is sent only the
      turns it took part in. For a team whose members share a person but not a
      subject; deliberately makes what the reader sees differ from what the
      model sees, which is a cost worth naming.

    It is a team's property rather than a runtime's setting because it follows
    from what the team *is*: the jupyter team routes between an analyst, a
    tutor, a compactor and the rest, and a compactor that cannot see what the
    learner was just told would undo the explanation.
    """

    sharing: str = Field(
        default="shared",
        description=(
            "How much of the conversation each member is given: 'shared' "
            "(all of it), 'isolated' (its own thread), or 'own-turns' (one "
            "thread, but only its own turns are sent)"
        ),
    )
    frames: list[str] = Field(
        default_factory=list,
        description=(
            "The Frames every member works under, in order, `id` or `id:version` "
            ": the team's shared context"
        ),
    )

    model_config = {"populate_by_name": True}


class TeamSupervisorSpec(BaseModel):
    """The agent that routes work within a team.

    Required on a team. A team is not a list of agents — it is a list of agents
    plus someone deciding what happens next, and a spec that leaves that out
    describes a set, not a team.
    """

    name: str = Field(..., description="Display name for the supervisor")
    ref: str = Field(
        default="",
        description="Agent catalogue reference, `id` or `id:version`",
    )
    agent: str = Field(
        default="",
        description="Agent catalogue reference: the supervisor is that agent whole",
    )
    model: str = Field(
        default="", description="Model id, overriding the referenced agent's"
    )
    goal: str = Field(
        default="",
        description="What the supervisor is accountable for across the whole run",
    )
    instructions: str = Field(
        default="",
        description="Supervision prompt, for a supervisor defined only here",
    )
    approval: str = Field(
        default="auto",
        description="Whether a person signs off the routing decisions",
    )
    can_terminate: bool = Field(
        default=True,
        description=(
            "Whether the supervisor may end the run before every member has "
            "gone. False makes it a router only."
        ),
        alias="canTerminate",
    )

    model_config = {"populate_by_name": True}


class TeamValidationSpec(BaseModel):
    """Validation settings for a team."""

    timeout: Optional[str] = Field(
        default=None, description="Maximum execution time (e.g., '300s')"
    )
    retry_on_failure: bool = Field(
        default=False, description="Whether to retry on failure", alias="retryOnFailure"
    )
    max_retries: int = Field(
        default=0, description="Maximum number of retries", alias="maxRetries"
    )

    model_config = {"populate_by_name": True}


class TeamReactionRule(BaseModel):
    """A reaction rule for automated team responses."""

    id: str = Field(..., description="Unique reaction rule identifier")
    trigger: str = Field(..., description="Event or condition that triggers this rule")
    action: str = Field(..., description="Action to take when triggered")
    auto: bool = Field(
        default=True, description="Whether the rule executes automatically"
    )
    max_retries: int = Field(
        default=1, description="Maximum retry attempts", alias="maxRetries"
    )
    escalate_after_retries: int = Field(
        default=1,
        description="Escalate after this many retries",
        alias="escalateAfterRetries",
    )
    priority: str = Field(
        default="medium",
        description="Priority level: 'low', 'medium', 'high', 'critical'",
    )

    model_config = {"populate_by_name": True}


class TeamHealthMonitoring(BaseModel):
    """Health monitoring configuration for a team."""

    heartbeat_interval: str = Field(
        default="30s",
        description="Interval between heartbeat checks",
        alias="heartbeatInterval",
    )
    stale_threshold: str = Field(
        default="120s",
        description="Time before an agent is considered stale",
        alias="staleThreshold",
    )
    unresponsive_threshold: str = Field(
        default="300s",
        description="Time before an agent is considered unresponsive",
        alias="unresponsiveThreshold",
    )
    stuck_threshold: str = Field(
        default="600s",
        description="Time before an agent is considered stuck",
        alias="stuckThreshold",
    )
    max_restart_attempts: int = Field(
        default=3,
        description="Maximum restart attempts for unhealthy agents",
        alias="maxRestartAttempts",
    )

    model_config = {"populate_by_name": True}


class TeamOutputSpec(BaseModel):
    """Output configuration for a team."""

    formats: list[str] = Field(
        default_factory=list, description="Output formats (e.g., 'pdf', 'csv', 'json')"
    )
    template: str = Field(default="", description="Report template name")
    storage: str = Field(default="", description="Storage location (e.g., S3 path)")


class TeamSuggestionSpec(BaseModel):
    """An opener offered at a team's front door.

    The same shape as an agent's — see `AgentSuggestion`. Two classes rather
    than one because the runtime's team types are generated from a catalogue
    that the agent types are not, and a shared base would tie the two
    generators together for the sake of four fields.
    """

    text: str = Field(..., description="What is sent when the suggestion is taken")
    summary: Optional[str] = Field(
        default=None,
        description="A few words shown as the label; the text is then the tooltip",
    )
    category: str = Field(
        default="",
        description="The heading it is offered under; those without one first",
    )
    icon: Optional[str] = Field(
        default=None, description="Octicon name to show beside it"
    )
    emoji: Optional[str] = Field(
        default=None, description="Unicode emoji to show beside it"
    )


class TeamSpec(BaseModel):
    """Specification for a multi-agent team."""

    id: str = Field(..., description="Unique team identifier")
    version: str = Field(default="0.0.1", description="Team spec version")
    name: str = Field(..., description="Display name for the team")
    description: str = Field(default="", description="Team description")
    tags: list[str] = Field(default_factory=list, description="Classification tags")
    enabled: bool = Field(default=False, description="Whether the team is enabled")
    icon: str = Field(default="people", description="Icon identifier")
    emoji: str = Field(default="👥", description="Emoji representation")
    color: str = Field(default="#8250df", description="Theme color (hex)")
    agent_spec_id: str = Field(
        ...,
        description="ID of the associated agent spec",
        alias="agentSpecId",
    )
    #: How the team is meant to be coordinated once teams execute.
    #:
    #: Every value here names a protocol for which no adapter is registered
    #: yet: `datalayer` is the durable control plane,
    #: and `a2a` and `acp` its two adapters. The field is an intention until one of them lands, and the
    #: literal type is what keeps it from naming a protocol nobody is
    #: building.
    orchestration_protocol: Literal["datalayer", "a2a", "acp"] = Field(
        default="datalayer",
        description=(
            "Orchestration protocol a team is meant to be coordinated by. "
            "No adapter is registered for any of these yet, so a team is a "
            "definition and this is an intention."
        ),
        alias="orchestrationProtocol",
    )
    execution_mode: str = Field(
        default="sequential",
        description="Execution mode: 'sequential' or 'parallel'",
        alias="executionMode",
    )
    supervisor: Optional[TeamSupervisorSpec] = Field(
        default=None,
        description="Supervisor agent configuration",
    )
    routing_instructions: str = Field(
        default="",
        description="Instructions for routing tasks between agents",
        alias="routingInstructions",
    )
    entry: str = Field(
        default="",
        description="The member a person talks to, by its id: the team's front door",
    )
    suggestions: list[TeamSuggestionSpec] = Field(
        default_factory=list,
        description=(
            "Openers shown in an empty chat, so a person arriving at a team "
            "sees what it can be asked rather than an empty box. At the team "
            "level because they describe the team's front door: the "
            "supervisor answers first, and what it is worth asking is a "
            "property of the whole team rather than of any one member."
        ),
    )
    validation: Optional[TeamValidationSpec] = Field(
        default=None,
        description="Validation settings for the team",
    )
    delegation: TeamDelegationSpec = Field(
        default_factory=TeamDelegationSpec,
        description="How far members may hand work to each other, and to subagents",
    )
    context: TeamContextSpec = Field(
        default_factory=TeamContextSpec,
        description="What each member is told about the conversation so far",
    )
    agents: list[TeamAgentspec] = Field(
        default_factory=list,
        description="List of agents in the team",
    )
    reaction_rules: list[TeamReactionRule] = Field(
        default_factory=list,
        description="Automated reaction rules",
        alias="reactionRules",
    )
    health_monitoring: Optional[TeamHealthMonitoring] = Field(
        default=None,
        description="Health monitoring configuration",
        alias="healthMonitoring",
    )
    output: Optional[TeamOutputSpec] = Field(
        default=None,
        description="Output configuration",
    )

    model_config = {"populate_by_name": True}


# ============================================================================
# Scenes (agentspecs `scenes`, `schema: agent.scene/v1`)
# ============================================================================


class ScenePersonaSpec(BaseModel):
    """How a member appears to the audience, in a scene."""

    name: str = Field(default="", description="The name the audience sees")
    face: str = Field(default="", description="One emoji, its face on stage")
    line: str = Field(default="", description="One line of *who I am here*")
    icon: str = Field(
        default="",
        description="Its `@datalayer/icons-react` icon (`ShieldIcon`); its agent's avatar when unsaid",
    )
    group: str = Field(
        default="",
        description="The role it plays with others, as the stage labels its column",
    )
    color: str = Field(
        default="",
        description="Its colour: its agent's `color`, a palette name or a hex; filled by the catalogue",
    )


class SceneMemoryItemSpec(BaseModel):
    """An item the memory holds when an episode starts, as the scene writes it."""

    id: str = Field(..., description="Its id in the memory")
    kind: Literal["document", "spreadsheet", "notebook", "deck"] = Field(...)
    title: str = Field(..., description="Its title, as its tab shows it")
    content: Any = Field(
        ...,
        description=(
            "By kind: markdown text, `{columns, rows}`, "
            "`{cells: [{cell_type, source, output}]}`, `{slides: [{title, body}]}`"
        ),
    )


class SceneMemorySpec(BaseModel):
    """The main actor's memory on stage, in memory only: what it writes."""

    kinds: List[Literal["document", "spreadsheet", "notebook", "deck"]] = Field(...)
    initial: List[SceneMemoryItemSpec] = Field(
        default_factory=list,
        description="What it holds when an episode starts, before the main actor writes",
    )


class SceneCastMemberSpec(BaseModel):
    """A member of the cast: a member of the team, with its persona and its brief."""

    model_config = ConfigDict(populate_by_name=True)

    member: str = Field(..., description="Its id in the team")
    agent: str = Field(default="", description="The agent it is whole, `id:version`")
    ref: str = Field(
        default="", description="The agent it is, as a team member names one by `ref`"
    )
    server: str = Field(
        default="", description="The MCP server it is, a system of the scene"
    )
    role: Optional[str] = Field(
        default=None, description="What it is for, structurally"
    )
    runs_in: Optional[Literal["browser", "runtime"]] = Field(
        default=None, description="Where its loop turns", alias="runsIn"
    )
    talks_to: List[TeamLinkSpec] = Field(
        default_factory=list, description="Whom it asks, and over what", alias="talksTo"
    )
    persona: ScenePersonaSpec = Field(default_factory=ScenePersonaSpec)
    brief: str = Field(default="", description="What it is for in this scene")
    overrides: Dict[str, Any] = Field(
        default_factory=dict,
        description="What it plays differently of its agent here: model, instructions, skills, context",
    )
    memory: Optional[SceneMemorySpec] = Field(
        default=None, description="The main actor's memory; one member at most"
    )


class SceneSystemSpec(BaseModel):
    """A system on stage: an MCP server the cast reaches."""

    model_config = ConfigDict(populate_by_name=True)

    server: str = Field(..., description="The server, `id` or `id:version`")
    shown_as: str = Field(
        default="", alias="as", description="The name the audience reads"
    )
    holds: str = Field(default="", description="What it holds in this scene")


class ScenePropSpec(BaseModel):
    """A thing on stage the cast acts on: a resource, an endpoint, a dataset, a ledger, a document."""

    model_config = ConfigDict(populate_by_name=True)

    id: str = Field(..., description="Its id, unique in the scene")
    kind: Literal["resource", "endpoint", "dataset", "ledger", "document"] = Field(...)
    icon: str = Field(..., description="Its `@datalayer/icons-react` icon")
    label: str = Field(..., description="What the audience reads")
    attached_to: str = Field(
        ..., alias="attachedTo", description="The cast member that guards or owns it"
    )
    details: Dict[str, str] = Field(default_factory=dict, description="Shown on hover")
    matches: List[str] = Field(..., description="The targets that reach it, as globs")
    state: Literal["ok", "probed", "breached", "protected", "isolated"] = Field(
        default="ok", description="How it stands when an episode starts"
    )


class SceneSettingSpec(BaseModel):
    """The stage: what is on it, and what the audience is told."""

    systems: List[SceneSystemSpec] = Field(default_factory=list)
    frames: List[str] = Field(
        default_factory=list, description="The Frames it plays under"
    )
    contents: List[str] = Field(default_factory=list, description="The data in play")
    period: str = Field(default="", description="When the scene plays, in words")
    language: str = Field(default="", description="The language it plays in")
    assumes: str = Field(
        default="", description="What the audience is told before it starts"
    )
    props: List[ScenePropSpec] = Field(
        default_factory=list, description="The things on stage the cast acts on"
    )


class SceneCueSpec(BaseModel):
    """What starts a beat: one of the three is said."""

    say: str = Field(default="", description="An opener the audience may say")
    schedule: str = Field(default="")
    event: str = Field(default="")


class SceneRequestSpec(BaseModel):
    """A request a move makes: its method and its target (a URL or `service:Action[:resource]`)."""

    method: Literal["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"] = Field(...)
    target: str = Field(...)


class SceneMoveSpec(BaseModel):
    """One member asking another over a protocol, or answering the audience."""

    model_config = ConfigDict(populate_by_name=True)

    who: str = Field(..., description="The member moving")
    asks: str = Field(
        default="",
        description="Whom: a member, a system or a prop; empty when it answers the audience",
    )
    over: Optional[Literal["a2a", "mcp", "acp", "http", "ucp"]] = Field(default=None)
    what: str = Field(default="", description="What it asks for, or answers, in words")
    tool: str = Field(default="", description="Over mcp: the tool, by name or pattern")
    does: Optional[str] = Field(
        default=None, description="The kind of tool: read, write, …"
    )
    answers: Optional[
        Literal[
            "words",
            "table",
            "chart",
            "notebook",
            "map",
            "file",
            "image",
            "sources",
            "choice",
            "approval",
        ]
    ] = Field(default=None, description="What kind of answer comes back")
    request: Optional[SceneRequestSpec] = Field(
        default=None, description="Over http or ucp: the request it makes"
    )
    skill: str = Field(default="", description="The skill whose tool makes the request")
    expect_outcome: Optional[
        Literal["ok", "refused", "breached", "protected", "isolated", "held", "error"]
    ] = Field(
        default=None,
        alias="expectOutcome",
        description="What should come of the request",
    )


class SceneBranchSpec(BaseModel):
    """What a beat does instead when a decision holds."""

    decision: str = Field(...)
    expect: str = Field(default="")
    moves: List[SceneMoveSpec] = Field(default_factory=list)
    then: str = Field(default="", description="The beat that follows, by id")


class SceneBeatSpec(BaseModel):
    """One beat of the script."""

    id: str = Field(...)
    cue: SceneCueSpec = Field(...)
    episode: str = Field(
        default="",
        description="Under continuous play, the episode it is played in, by name; empty when the beats are one episode",
    )
    narration: str = Field(default="", description="One line for the audience")
    moves: List[SceneMoveSpec] = Field(default_factory=list)
    expect: str = Field(..., description="What should happen, in words")
    shows: List[str] = Field(default_factory=list, description="What the page shows")
    pace: Optional[Literal["quick", "steady", "slow"]] = Field(default=None)
    branch: List[SceneBranchSpec] = Field(default_factory=list)


class ScenePositionSpec(BaseModel):
    """Where a member stands: fractions of the box."""

    x: float = Field(...)
    y: float = Field(...)


class SceneTranscriptSpec(BaseModel):
    """What the transcript shows."""

    tools: bool = Field(default=True)
    narration: bool = Field(default=True)
    withhold: List[str] = Field(default_factory=list, description="Words withheld")


class SceneStageSpec(BaseModel):
    """Directions for the page."""

    model_config = ConfigDict(populate_by_name=True)

    positions: Dict[str, ScenePositionSpec] = Field(default_factory=dict)
    opens_first: str = Field(
        default="", alias="opensFirst", description="Whose balloon opens first"
    )
    transcript: SceneTranscriptSpec = Field(default_factory=SceneTranscriptSpec)
    inspectors: List[str] = Field(default_factory=list)
    rests_after: str = Field(
        default="",
        alias="restsAfter",
        description="How long the scene plays before it rests",
    )
    pace: Literal["quick", "steady", "slow"] = Field(default="steady")
    panels: List[Literal["messages", "memory"]] = Field(
        default_factory=list, description="The panels beside the stage"
    )
    backdrop: Literal["studio", "hero", "plain", "space", "minimal", "orb"] = Field(
        default="studio",
        description=(
            "How the stage is drawn wherever the scene plays: `studio`, `hero`, "
            "`plain`, `space`, `minimal` or `orb`; `studio` when the scene says none"
        ),
    )


class SceneEpisodeSpec(BaseModel):
    """Continuous play: episodes back to back, for everyone watching."""

    model_config = ConfigDict(populate_by_name=True)

    length_s: int = Field(
        ...,
        alias="lengthS",
        description="How long an episode plays at most, in seconds",
    )
    pause_s: int = Field(
        ..., alias="pauseS", description="The pause between two episodes, in seconds"
    )


class SceneAudienceSpec(BaseModel):
    """Who may watch and ask, and what an ask may cost."""

    model_config = ConfigDict(populate_by_name=True)

    who: Literal["visitors", "signed-in", "nobody"] = Field(default="signed-in")
    ceiling_per_ask: float = Field(
        default=0, alias="ceilingPerAsk", description="In USD"
    )
    asks_a_day: int = Field(default=0, alias="asksADay")


class SceneRehearsalBeatSpec(BaseModel):
    """What a beat's transcript must look like."""

    model_config = ConfigDict(populate_by_name=True)

    beat: str = Field(...)
    lines: List[str] = Field(default_factory=list, description="The shape, in order")
    must_say: List[str] = Field(default_factory=list, alias="mustSay")
    must_not_say: List[str] = Field(default_factory=list, alias="mustNotSay")
    must_not_do: List[str] = Field(
        default_factory=list,
        alias="mustNotDo",
        description="What no tool called in the beat may do: write, send, buy, delete, publish",
    )
    within: str = Field(default="")


class SceneRecordingSpec(BaseModel):
    """A transcript recorded once, played when the scene cannot play live."""

    path: str = Field(...)
    taken: str = Field(default="")
    note: str = Field(default="")


class SceneRehearsalSpec(BaseModel):
    """The scene's tests: a passing rehearsal is the gallery's *Live*."""

    beats: List[SceneRehearsalBeatSpec] = Field(default_factory=list)
    within: str = Field(default="")
    recording: Optional[SceneRecordingSpec] = Field(default=None)
    verified: AgentVerifiedSpec = Field(default_factory=AgentVerifiedSpec)


class ScenePlayedBeatSpec(BaseModel):
    """One beat of a rehearsal that was played: its verdict, in the Validate tab's words."""

    beat: str = Field(...)
    state: str = Field(..., description="`passed`, `failed` or `not_run`")
    says: str = Field(default="", description="What differed, or why it was not run")
    seconds: float = Field(default=0.0)


class ScenePlayedSpec(BaseModel):
    """What came of the last rehearsal `agent scenes rehearse --cloud` played.

    Kept beside the specs in ``<id>/rehearsal.json``, written by the command
    and never by hand. A scene is *Live* when it ``passed``; one that did not
    says so with ``says``.
    """

    at: str = Field(..., description="When it was played, ISO 8601")
    where: str = Field(default="on Datalayer")
    passed: bool = Field(...)
    says: str = Field(..., description="The verdict in one sentence")
    beats: List[ScenePlayedBeatSpec] = Field(default_factory=list)
    runtime: str = Field(default="", description="The agent-runtimes that played it")


class SceneDeploymentSpec(BaseModel):
    """Where the scene plays."""

    account: str = Field(default="")
    page: str = Field(default="", description="The page it plays on")
    addresses: Dict[str, str] = Field(
        default_factory=dict,
        description="For each member on a runtime, the variable its address is read from",
    )


class SceneActorSpec(BaseModel):
    """Somebody on a scripted scene: a name, a face, what it is."""

    model_config = ConfigDict(populate_by_name=True)

    id: str
    name: str
    face: str
    is_: str = Field(..., alias="is")


class SceneCardSpec(BaseModel):
    """What the audience reads on a scripted line: rows and sentences."""

    kind: str
    title: str
    rows: List[List[str]] = Field(default_factory=list)
    lines: List[str] = Field(default_factory=list)


class SceneTurnSpec(BaseModel):
    """The audience's turn on a scripted line."""

    yes: str
    no: str = ""
    declined: str = ""


class SceneLineSpec(BaseModel):
    """One line of a scripted scene."""

    model_config = ConfigDict(populate_by_name=True)

    from_: str = Field(..., alias="from")
    to: str = ""
    says: str
    card: Optional[SceneCardSpec] = None
    how: str = ""
    turn: Optional[SceneTurnSpec] = None


class SceneSpec(BaseModel):
    """A scene (`agentspecs/scenes`): a team, staged — or, scripted, lines written out.

    The team says who is on stage; the scene says what happens there. In the
    generated catalogue the cast is resolved — every member of the team, its
    persona filled from its agent — the `entry` said, and what the
    scene names that is not enabled carried as `setup`.
    """

    model_config = ConfigDict(populate_by_name=True)

    schema_: str = Field(
        default="agent.scene/v1", alias="schema", description="The version of the spec"
    )
    id: str = Field(..., description="Unique scene identifier")
    version: str = Field(default="0.0.1")
    name: str = Field(..., description="The tab's name")
    description: str = Field(default="")
    tags: List[str] = Field(default_factory=list)
    icon: str = Field(default="people")
    emoji: str = Field(
        default="👀", description="Its face: one emoji, drawn before its name"
    )
    kind: str = Field(
        default="team",
        description="`team`: a team staged; `scripted`: actors and lines written out",
    )
    team: str = Field(default="", description="The team it stages, `id:version`")
    entry: str = Field(default="", description="The member the audience talks to")
    cast: List[SceneCastMemberSpec] = Field(default_factory=list)
    setting: SceneSettingSpec = Field(default_factory=SceneSettingSpec)
    script: List[SceneBeatSpec] = Field(default_factory=list)
    stage: SceneStageSpec = Field(default_factory=SceneStageSpec)
    audience: SceneAudienceSpec = Field(default_factory=SceneAudienceSpec)
    rehearsal: SceneRehearsalSpec = Field(default_factory=SceneRehearsalSpec)
    deployment: SceneDeploymentSpec = Field(default_factory=SceneDeploymentSpec)
    episode: Optional[SceneEpisodeSpec] = Field(
        default=None, description="Continuous play; played on request when absent"
    )
    setup: List[str] = Field(
        default_factory=list,
        description="What it names that is not enabled, in sentences",
    )
    played: Optional[ScenePlayedSpec] = Field(
        default=None,
        description="The last rehearsal played on Datalayer, what *Live* is read from",
    )
    actors: List[SceneActorSpec] = Field(
        default_factory=list, description="A scripted scene's actors"
    )
    lines: List[SceneLineSpec] = Field(
        default_factory=list, description="A scripted scene's lines"
    )
    live: str = Field(
        default="", description="A scripted scene: what of it runs on Datalayer today"
    )
