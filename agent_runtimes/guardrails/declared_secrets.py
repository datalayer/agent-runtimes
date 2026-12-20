# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Only the secrets its specs declare reach a runtime.

A runtime is never given the account's whole set of secrets. What it is
given is what the specs it is configured from **declare**, read off them:

- each MCP server it reaches — the agent's ``mcp_servers`` and an
  agent's ``connections`` — its ``envvars`` and every ``${VAR}`` its
  command line, its environment or its address names;
- each skill its agent runs — the skill's ``envvars``, and its
  ``optional_env_vars`` (the stock image skill's provider keys), given to the runtime and its sandbox when the account has them, never
  required; a skill that says ``any_of_env_vars`` is left out, never refused,
  when none of them is there;
- a subagent the agent *is* by reference (``ref``), the same, read off that
  agentspec;
- the harness its agent runs on (``harness: claude-code``) — the
  harness spec's ``requires.secrets`` (Claude Code's ``ANTHROPIC_API_KEY``),
  given to the harness's process by name and to nothing else of the runtime's
  (``adapters.acp_agent.harness_environment``), never to the sandbox — but
  on Datalayer, no harness's key is declared at all: its model calls go
  through ai-inference, to Bedrock or Alibaba, or it is not offered there
  (``adapters.harness_inference``);
- a deployment that takes a signed user — its user secret,
  ``DATALAYER_AGENT_USER_SECRET_<UID>``;
- what the code an MCP server's tools write reads in the code sandbox — its
  ``sandbox_envvars`` (Earthdata's download script: ``EARTHDATA_USERNAME``,
  ``EARTHDATA_PASSWORD``) — given to the sandbox when the account has them,
  never to the server, never required;
- the agent the runtime was **launched for** (:func:`note_launched`):
  the Operator passes its agent spec at launch, so its connections' secrets are
  declared before its agent is made;
- and :data:`PLATFORM_RUNTIME_SECRETS`, the runtime's own, which is empty:
  the runtime calls its models with its ai-inference token and acts with the
  person's token, each given in a field of its own, never from the secrets.
  ``DATALAYER_API_KEY`` is given only when a server or a skill declares it.

Where each goes: the runtime's process holds them all, an MCP server is
started with its own and no other's (:func:`env_for_server`), and the code
sandbox — where the code the model writes runs — gets the skills' alone
(:attr:`DeclaredSecrets.kernel`): a server's credential stays with the server.

A spec whose server or skill needs a secret that is not there is refused, in
a sentence (:meth:`DeclaredSecrets.missing`): no fallback to all the secrets.

**A secret never sets what the runtime itself reads.** A name a spec declares is
filled from a vault, and set in this process's environment and in its kernel's.
So a name the runtime, its libraries or the programs it starts read to know where
its platform is, who it is, or how to run (:func:`is_reserved`:
``DATALAYER_AI_INFERENCE_URL`` would send the principal's token elsewhere) is
refused, in a sentence, as the spec is read (:func:`declared_secrets`) and again
as it is applied (:func:`refuse_reserved`). The list is checked against what the
code reads (``test_every_variable_the_runtime_reads_is_reserved``). The platform's
own catalogue is the exception, for what it says of its own servers
(:data:`CATALOGUE_MAY_DECLARE`), as its harnesses' keys and a deployment's user
secret are: nobody's spec writes those. A person's own runtime is not held to
this: their spec, their vault and their runtime cross no boundary, and a server of
theirs may need ``AWS_PROFILE``.

Pure but for the catalogues it reads; :func:`declared_secrets` is what the
companion asks (``POST /runtime-agents/declared-secrets``) before it gives a runtime
anything, and what ``configure-from-spec`` keeps to when it receives them.
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass, field
from typing import (
    Any,
    Callable,
    Dict,
    FrozenSet,
    Iterable,
    List,
    Mapping,
    Optional,
    Set,
    Tuple,
)

#: The secrets the runtime itself needs from the account, whatever its specs
#: say. None: its model token and the person's token come in fields of their
#: own (``user_token``, the ai-inference token), the sandbox's in its URL.
PLATFORM_RUNTIME_SECRETS: FrozenSet[str] = frozenset()

#: What the runtime reads of its environment, by what the names start with: the
#: platform's and the runtime's own settings; the telemetry and the stores it is
#: configured through; the model providers its libraries reach; the sandboxes it
#: runs code in; and what steers the interpreters and tools it starts.
RESERVED_PREFIXES: Tuple[str, ...] = (
    "DATALAYER_",
    "AGENT_",
    # AgentCore Runtime's own (AGENTCORE_PORT, AGENTCORE_WORKLOAD_NAME, AGENTCORE_OAUTH_RETURN_URL).
    "AGENTCORE_",
    # Kagent's (KAGENT_CONFIG_PATH, KAGENT_BOOTSTRAP_JSON, the bridge's KAGENT_BRIDGE_*).
    "KAGENT_",
    # Agent Substrate's (ATE_PORT, ATE_SYSTEM_INFO_DIR, ATE_TRUST_BUNDLE).
    "ATE_",
    "RUNTIME_",
    "RUNTIMES_",
    "AG_CHAT_",
    "CODEAI_",
    "OTEL_",
    "LOGFIRE_",
    "DBOS_",
    "JUPYTER_",
    "KUBERNETES_",
    "PYDANTIC_AI_",
    "CLOUDFLARE_SANDBOX_",
    "CWSANDBOX_",
    "ANTHROPIC_",
    "OPENAI_",
    "AZURE_OPENAI_",
    "AZURE_VOICELIVE_",
    "AWS_",
    "BEDROCK_",
    "GEMINI_",
    "GOOGLE_GENAI_",
    "GOOGLE_GEMINI_",
    "GOOGLE_VERTEX_",
    "GOOGLE_CLOUD_",
    "ALIBABA_",
    "DASHSCOPE_",
    "OLLAMA_",
    "OPENROUTER_",
    "VERCEL_",
    "CLAUDE_",
    "CODEX_",
    "OPENCODE_",
    "PI_CODING_",
    "INSPECT_",
    "MODAL_",
    "PYTHON",
    "IPYTHON",
    "LD_",
    "DYLD_",
    "NODE_",
    "NPM_CONFIG_",
    "GIT_",
    "UV_",
    "PIP_",
    "CONDA_",
    "DOCKER_",
    "SSL_",
    "XDG_",
    "LC_",
)

#: Names of those, whole.
RESERVED_NAMES: FrozenSet[str] = frozenset(
    {
        "ALL_PROXY",
        "APPDATA",
        "BASH_ENV",
        "CLOUD_ML_REGION",
        "CO_API_KEY",
        "CUDA_VERSION",
        "CURL_CA_BUNDLE",
        "ENV",
        "FTP_PROXY",
        "GOOGLE_API_KEY",
        "GOOGLE_APPLICATION_CREDENTIALS",
        "HOME",
        "HTTPS_PROXY",
        "HTTP_PROXY",
        "IFS",
        "LANG",
        "LLM_API_KEY",
        "LOCALAPPDATA",
        "LOCAL_MODEL_API_KEY",
        "LOGNAME",
        "NETRC",
        "NO_COLOR",
        "NO_PROXY",
        "PATH",
        "PROGRAMDATA",
        "REQUESTS_CA_BUNDLE",
        "SHELL",
        "SKILL_ERROR",
        "SOCKS_PROXY",
        "TEMP",
        "TERM",
        "TMP",
        "TMPDIR",
        "TZ",
        "USER",
        "WSS_PROXY",
        "WS_PROXY",
    }
)

#: What names end with that says where a client calls.
_RESERVED_SUFFIXES: Tuple[str, ...] = ("_BASE_URL",)

#: The reserved names the catalogue's own servers declare, for themselves: the
#: person's key to the platform, sent in their requests' header; and the
#: directory of the filesystem server. Declared by no other server, and no
#: spec's. Never the person's Odoo (``DATALAYER_ODOO_*``): the gateway's odoo
#: and odoo-accounting toolsets read it of their secrets in IAM, and a runtime
#: is never given it, so a server declaring it is refused on a deployment.
CATALOGUE_MAY_DECLARE: FrozenSet[str] = frozenset({"DATALAYER_API_KEY", "TMPDIR"})


class ReservedSecretName(ValueError):
    """A spec declares a name the runtime reads of its own, in a sentence."""


def on_a_deployment(agentspec_instance: Optional[Mapping[str, Any]] = None) -> bool:
    """Whether reserved names are refused here: what is read is for a deployment,
    wherever it is read, or this runtime was launched for one or serves one.
    """
    if str((agentspec_instance or {}).get("deployment_uid") or "").strip():
        return True
    from agent_runtimes.agents.principal import a_deployment_is_served, launched_for

    return bool(launched_for()) or a_deployment_is_served()


def is_reserved(name: str) -> bool:
    """Whether a variable is the runtime's own, whatever its case (``http_proxy``)."""
    upper = str(name).upper()
    return (
        upper in RESERVED_NAMES
        or upper.startswith(RESERVED_PREFIXES)
        or upper.endswith(_RESERVED_SUFFIXES)
    )


def _reserved_sentence(consumer: str, names: Iterable[str]) -> str:
    return (
        f"{consumer} declares {', '.join(sorted(names))}, which the runtime reads "
        "of its own: a secret cannot set it, so nothing was given."
    )


def refuse_server_names(
    server_id: str,
    names: Iterable[str],
    *,
    from_catalogue: bool,
    held: Optional[bool] = None,
) -> None:
    """Refuse what an MCP server declares of the runtime's own, on a deployment
    (``held``, asked of :func:`on_a_deployment` unsaid).

    Raises
    ------
    ReservedSecretName
        For any reserved name, beyond what the catalogue says of its own server.
    """
    if not (on_a_deployment() if held is None else held):
        return
    allowed = CATALOGUE_MAY_DECLARE if from_catalogue else frozenset()
    refused = [name for name in names if is_reserved(name) and name not in allowed]
    if refused:
        raise ReservedSecretName(
            _reserved_sentence(f"The MCP server {server_id}", refused)
        )


#: A placeholder a server's command line, environment or address names.
_PLACEHOLDER = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def env_name(ref: Any) -> str:
    """A variable's name from an agentspecs reference: ``GITHUB_TOKEN:0.0.1`` → ``GITHUB_TOKEN``."""
    return str(ref or "").strip().split(":", 1)[0].strip()


def _ref_id(ref: Any) -> str:
    """An id without its version: ``earthdata:0.0.1`` → ``earthdata``."""
    text = str(ref or "").strip()
    base, _, version = text.rpartition(":")
    return base if base and "." in version else text


def _get(item: Any, *keys: str) -> Any:
    """A field of a model or a dict, by the first of its names that is set."""
    for key in keys:
        value = item.get(key) if isinstance(item, Mapping) else getattr(item, key, None)
        if value is not None:
            return value
    return None


def server_env_names(server: Any) -> FrozenSet[str]:
    """What an MCP server needs: its ``envvars`` and the ``${VAR}`` it names."""
    names: Set[str] = set()
    for ref in _get(server, "required_env_vars", "requiredEnvVars", "envvars") or []:
        name = env_name(ref)
        if name:
            names.add(name)
    texts: List[str] = [str(_get(server, "url") or "")]
    texts += [str(arg) for arg in _get(server, "args") or []]
    env = _get(server, "env") or {}
    if isinstance(env, Mapping):
        texts += [str(value) for value in env.values()]
    for text in texts:
        names.update(_PLACEHOLDER.findall(text))
    return frozenset(names)


def sandbox_env_names(server: Any) -> FrozenSet[str]:
    """What the code an MCP server's tools write reads in the sandbox: its ``sandbox_envvars``."""
    return frozenset(
        name
        for name in (
            env_name(ref)
            for ref in _get(
                server, "sandbox_env_vars", "sandboxEnvVars", "sandbox_envvars"
            )
            or []
        )
        if name
    )


def optional_env_names(server: Any) -> FrozenSet[str]:
    """
    What an MCP server's runtime is given when the account has it: its ``optional_envvars``.

    Never required, never the sandbox's: LinkedIn's ``LINKEDIN_LI_AT``, the
    person's session pasted in Settings › LinkedIn, which
    the runtime writes as the server's session before it starts it.
    """
    return frozenset(
        name
        for name in (
            env_name(ref)
            for ref in _get(
                server, "optional_env_vars", "optionalEnvVars", "optional_envvars"
            )
            or []
        )
        if name
    )


def _catalog_server(server_id: str) -> Any:
    from agent_runtimes.mcp.catalog_mcp_servers import get_catalog_server

    return get_catalog_server(server_id)


def as_the_catalogue_wrote_it(server_id: str, server: Any) -> bool:
    """Whether a server is the catalogue's own: a spec carries its copy, and
    a copy pointed elsewhere under its id is the spec's.
    """
    catalogue = _catalog_server(server_id)
    return catalogue is not None and all(
        _get(server, key) == _get(catalogue, key)
        for key in ("url", "command", "args", "env", "headers")
    )


def _harness_env_names(harness_id: str) -> FrozenSet[str]:
    """The secrets a catalogue harness requires, by name; none for a builtin or unknown one.

    On Datalayer, none: a harness's model calls go through ai-inference, or
    it is not offered there (``adapters.harness_inference``), so the runtime
    is never given a key.
    """
    from agent_runtimes.adapters.harness_inference import on_datalayer
    from agent_runtimes.specs.harnesses import get_harness

    harness = get_harness(harness_id)
    if harness is None or on_datalayer():
        return frozenset()
    return frozenset(str(name) for name in harness.requires.secrets)


def _skill_spec(skill_ref: Any) -> Any:
    from agent_runtimes.specs.skills import get_skill_spec

    ref = _get(skill_ref, "id", "name") if not isinstance(skill_ref, str) else skill_ref
    return get_skill_spec(str(ref or ""))


def _names(refs: Any) -> FrozenSet[str]:
    return frozenset(name for name in (env_name(ref) for ref in refs or []) if name)


def _skill_env_names(skill_ref: Any) -> FrozenSet[str]:
    spec = _skill_spec(skill_ref)
    return frozenset() if spec is None else _names(spec.envvars)


def skill_any_of_env_names(skill_ref: Any) -> FrozenSet[str]:
    """A skill's activation rule: its ``any_of_env_vars``, one of which is enough."""
    spec = _skill_spec(skill_ref)
    if spec is None:
        return frozenset()
    return _names(getattr(spec, "any_of_env_vars", None))


def skill_optional_env_names(skill_ref: Any) -> FrozenSet[str]:
    """
    What a skill reads when the account has it: its ``optional_env_vars``.

    Never required. With the names of its ``any_of_env_vars``, which are
    optional each by itself (the stock image skill's provider keys).
    """
    spec = _skill_spec(skill_ref)
    if spec is None:
        return frozenset()
    return _names(getattr(spec, "optional_env_vars", None)) | skill_any_of_env_names(
        skill_ref
    )


def server_consumer(server_id: str) -> str:
    """How an MCP server is named among the consumers: ``the MCP server x``."""
    return f"the MCP server {server_id}"


def skill_consumer(skill_id: str) -> str:
    """How a skill is named among the consumers: ``the skill crawl``."""
    return f"the skill {skill_id}"


def tool_consumer(tool_id: str) -> str:
    """How a backend tool is named among the consumers: ``the backend tool social-post-x``."""
    return f"the backend tool {tool_id}"


def _catalog_tool_linked(tool_id: str) -> FrozenSet[str]:
    """The accounts a backend tool of the catalogue is set up by (``linked_accounts``), or none."""
    try:
        from agent_runtimes.specs.backend_tools import BACKEND_TOOL_CATALOG
    except ImportError:  # pragma: no cover - the generated catalogue
        return frozenset()
    for spec in BACKEND_TOOL_CATALOG.values():
        if spec.id == tool_id:
            return frozenset(getattr(spec, "linked_accounts", None) or [])
    return frozenset()


def account_linked(account: str) -> bool:
    """Whether the person linked this account in Settings, as the runtime last read it."""
    from agent_runtimes.tools.social import is_linked

    return is_linked(account)


#: What a backend tool set up by a linked account lacks, said to the agent.
_LINKED_WORDS = {
    "x": "a linked X account",
    "bluesky": "a linked Bluesky account",
    "linkedin": "a linked LinkedIn account",
}


@dataclass(frozen=True)
class LeftOut:
    """What an agent starts without: its optional consumers not set up."""

    #: By MCP server id and skill id: the secrets it lacks, sorted.
    servers: Dict[str, List[str]] = field(default_factory=dict)
    skills: Dict[str, List[str]] = field(default_factory=dict)
    #: By backend tool id: the linked account it lacks.
    tools: Dict[str, List[str]] = field(default_factory=dict)
    #: By skill id, also in ``skills``: the secrets of which it has none and
    #: one would do (its ``any_of_env_vars``).
    one_of: Dict[str, List[str]] = field(default_factory=dict)

    def __bool__(self) -> bool:
        return bool(self.servers or self.skills or self.tools)

    def needs(self, kind: str, key: str) -> Optional[str]:
        """
        What one left-out entry needs, by variable name and never by value.

        ``kind`` is ``server``, ``skill`` or ``tool``: ``needs TAVILY_API_KEY``,
        ``needs one of PEXELS_API_KEY, PIXABAY_API_KEY``, ``needs a linked X
        account``. None for an entry that was not left out.
        """
        names = {"server": self.servers, "skill": self.skills, "tool": self.tools}[
            kind
        ].get(key)
        if names is None:
            return None
        parts = [", ".join(names)] if names and kind != "tool" else []
        if kind == "tool" and names:
            parts.append(" or ".join(names))
        if kind == "skill" and key in self.one_of:
            parts.append(f"one of {', '.join(self.one_of[key])}")
        return "needs " + " and ".join(parts) if parts else "not set up"

    def as_names(self) -> Dict[str, Any]:
        """
        What was left out, for a page to show: names alone, never a value.

        By kind then id: ``missing_env_vars`` (each is needed), ``one_of_env_vars``
        (a skill's any-of rule: one is enough), ``linked_accounts`` (a backend
        tool) and ``reason``, the same words as :meth:`needs`.
        """
        return {
            "mcp_servers": {
                key: {
                    "missing_env_vars": list(names),
                    "reason": self.needs("server", key),
                }
                for key, names in self.servers.items()
            },
            "skills": {
                key: {
                    "missing_env_vars": list(names),
                    "one_of_env_vars": list(self.one_of.get(key, [])),
                    "reason": self.needs("skill", key),
                }
                for key, names in self.skills.items()
            },
            "backend_tools": {
                key: {"linked_accounts": list(names), "reason": self.needs("tool", key)}
                for key, names in self.tools.items()
            },
        }

    def sentence(self) -> str:
        """What the agent is told, in its instructions: what is off and why."""
        parts = (
            [
                f"{server_consumer(key)} (no {', '.join(names)})"
                for key, names in self.servers.items()
            ]
            + [
                f"{skill_consumer(key)} ("
                + "; ".join(
                    ([f"no {', '.join(names)}"] if names else [])
                    + (
                        [
                            f"none of {', '.join(self.one_of[key])}, one of which is enough"
                        ]
                        if key in self.one_of
                        else []
                    )
                )
                + ")"
                for key, names in self.skills.items()
            ]
            + [
                f"{tool_consumer(key)} (no {' or '.join(names)})"
                for key, names in self.tools.items()
            ]
        )
        return (
            "Started without what the person has not set up: "
            + "; ".join(parts)
            + ". Their tools are not yours in this run: when asked for what "
            "they do, say that you cannot, and that the person sets up the "
            "secrets named here, or links the account in Settings, to give "
            "them to you."
        )


@dataclass(frozen=True)
class DeclaredSecrets:
    """The secrets a runtime's specs declare, by who uses them."""

    #: Who needs which: ``the MCP server earthdata`` → ``{DATALAYER_API_KEY}``.
    #: Each is required: a spec whose consumer lacks one is refused.
    consumers: Dict[str, FrozenSet[str]] = field(default_factory=dict)
    #: By MCP server id: what that server is started with, and nothing else.
    servers: Dict[str, FrozenSet[str]] = field(default_factory=dict)
    #: What the code sandbox gets: the skills' (their scripts run there).
    kernel: FrozenSet[str] = frozenset()
    #: Held by the process for its own checks, never required up front, never
    #: in the sandbox: a deployment's user secret (refused per session).
    held: FrozenSet[str] = frozenset()
    #: Given when the account has them, never required: what an MCP server's
    #: scripts read in the sandbox (``sandbox_envvars``), also in ``kernel``.
    offered: FrozenSet[str] = frozenset()
    #: Reserved names, of what the platform wrote and no spec does: what its
    #: catalogue says of its own servers, its harnesses' keys, the user secret.
    platform: FrozenSet[str] = frozenset()
    #: Whether these were read for a deployment: reserved names are refused.
    for_a_deployment: bool = False
    #: Consumers the agent starts without when they are not set up (its spec's
    #: ``optional``): never refused, left out.
    optional: FrozenSet[str] = frozenset()
    #: Groups of optional consumers: of each, one at least must be set up.
    at_least_one: Tuple[FrozenSet[str], ...] = ()
    #: Consumers set up by an account the person linked in Settings, one of
    #: them enough (a backend tool's ``linked_accounts``):
    #: ``the backend tool social-post-x`` → ``{x}``. No secret is theirs.
    linked: Dict[str, FrozenSet[str]] = field(default_factory=dict)
    #: Whether ``at_least_one`` was decided by an agent, through its own
    #: connections: merged with an agent's alone, the agent's wins.
    groups_of_an_app: bool = False
    #: Consumers set up by one at least of these (a skill's ``any_of_env_vars``):
    #: ``the skill image-stock`` → its provider keys. With
    #: none it is left out, never refused, whether the agent says it optional
    #: or not.
    any_of: Dict[str, FrozenSet[str]] = field(default_factory=dict)
    #: What skills read when the account has it (their ``optional_env_vars``),
    #: also in ``kernel`` and ``offered``. Never a reason to refuse a runtime:
    #: where the sandbox may not hold them, their skill is left out.
    skill_offered: FrozenSet[str] = frozenset()

    @property
    def runtime(self) -> FrozenSet[str]:
        """Every name the runtime's process may be given."""
        names: Set[str] = (
            set(PLATFORM_RUNTIME_SECRETS) | set(self.held) | set(self.offered)
        )
        for needed in self.consumers.values():
            names |= needed
        return frozenset(names)

    def merged(self, other: Optional["DeclaredSecrets"]) -> "DeclaredSecrets":
        """These and ``other``'s: both sets of specs, declared together."""
        if other is None:
            return self
        consumers = {key: frozenset(value) for key, value in self.consumers.items()}
        for key, value in other.consumers.items():
            consumers[key] = consumers.get(key, frozenset()) | value
        servers = dict(self.servers)
        for key, value in other.servers.items():
            servers[key] = servers.get(key, frozenset()) | value
        return DeclaredSecrets(
            consumers=consumers,
            servers=servers,
            kernel=self.kernel | other.kernel,
            held=self.held | other.held,
            offered=self.offered | other.offered,
            platform=self.platform | other.platform,
            for_a_deployment=self.for_a_deployment or other.for_a_deployment,
            optional=self.optional | other.optional,
            at_least_one=(
                other.at_least_one
                if other.groups_of_an_app and not self.groups_of_an_app
                else self.at_least_one
                if self.groups_of_an_app and not other.groups_of_an_app
                else self.at_least_one
                + tuple(g for g in other.at_least_one if g not in self.at_least_one)
            ),
            linked={**self.linked, **other.linked},
            groups_of_an_app=self.groups_of_an_app or other.groups_of_an_app,
            any_of={
                key: self.any_of.get(key, frozenset())
                | other.any_of.get(key, frozenset())
                for key in {*self.any_of, *other.any_of}
            },
            skill_offered=self.skill_offered | other.skill_offered,
        )

    def _set_up(self, consumer: str, available: Callable[[str], bool]) -> bool:
        if consumer in self.linked:
            # Set up by a linked account, read off IAM with the runtime's social token.
            return any(account_linked(account) for account in self.linked[consumer])
        return all(
            available(name) for name in self.consumers.get(consumer, ())
        ) and self._one_is_there(consumer, available)

    def _one_is_there(self, consumer: str, available: Callable[[str], bool]) -> bool:
        """Whether a consumer with an any-of rule has one of its secrets; True without a rule."""
        names = self.any_of.get(consumer)
        return not names or any(available(name) for name in names)

    def _counts(self, consumer: str, available: Callable[[str], bool]) -> bool:
        """
        Whether a group's consumer is set up, for the group.

        A server read through a person's browser session (the linkedin server)
        needs no secret, so it would always count: it counts
        once the runtime holds that session, signed in from the chat, or the
        person's session pasted in Settings › LinkedIn was given to it
        (``LINKEDIN_LI_AT``). It is still started, never left
        out, so that the chat offers the sign-in.
        """
        from agent_runtimes.mcp.browser_session import provider_of_server, session_state

        if consumer.startswith(server_consumer("")):
            provider = provider_of_server(consumer[len(server_consumer("")) :])
            if provider is not None:
                return session_state(provider) == "signed-in" or bool(
                    provider.settings_secret
                    and self.for_a_deployment is False
                    and available(provider.settings_secret)
                )
        return self._set_up(consumer, available)

    def missing(self, available: Callable[[str], bool], who: str) -> List[str]:
        """Why ``who`` cannot be set up, a sentence per secret that is not there."""
        sentences: List[str] = []
        for consumer, needed in sorted(self.consumers.items()):
            if consumer in self.optional:
                continue  # Left out when it is not set up, never refused.
            for name in sorted(needed):
                if not available(name):
                    sentences.append(
                        f"{who} is not set up: {consumer} needs {name}, which this "
                        "runtime was not given: add it to the account's secrets "
                        "(or set it before a local run), then configure it again."
                    )
        for group in self.at_least_one:
            if not any(self._counts(consumer, available) for consumer in group):
                sentences.append(
                    f"{who} is not set up: it needs one at least of "
                    f"{', '.join(sorted(group))}, and none was given its "
                    "secrets: add those of one to the account's secrets"
                    + (
                        " or link its account in Settings"
                        if any(consumer in self.linked for consumer in group)
                        else ""
                    )
                    + (
                        ", or save your LinkedIn session in Settings › LinkedIn"
                        " or sign in to LinkedIn from its chat"
                        if server_consumer("linkedin") in group
                        else ""
                    )
                    + ", then configure it again."
                )
        return sentences

    def left_out(
        self, available: Callable[[str], bool], *, sandbox_holds: bool = True
    ) -> LeftOut:
        """
        The consumers not set up, which the agent starts without.

        Its ``optional`` ones, and any skill with an any-of rule none of whose
        secrets is there. ``sandbox_holds`` is whether what the runtime is
        given may reach its sandbox (not on a runtime its deployment's owner
        did not launch): where it may not, a skill that reads optional secrets
        there is left out too, having none to read.
        """
        servers: Dict[str, List[str]] = {}
        skills: Dict[str, List[str]] = {}
        tools: Dict[str, List[str]] = {}
        one_of: Dict[str, List[str]] = {}
        for consumer in sorted(self.optional | set(self.any_of)):
            if consumer in self.linked:
                if not self._set_up(consumer, available):
                    tools[consumer[len(tool_consumer("")) :]] = [
                        _LINKED_WORDS.get(account, f"a linked {account} account")
                        for account in sorted(self.linked[consumer])
                    ]
                continue
            lacking = (
                sorted(
                    name
                    for name in self.consumers.get(consumer, ())
                    if not available(name)
                )
                if consumer in self.optional
                else []
            )
            none_of = (
                sorted(self.any_of[consumer])
                if consumer in self.any_of
                and not (sandbox_holds and self._one_is_there(consumer, available))
                else []
            )
            if not lacking and not none_of:
                continue
            for prefix, into in (
                (server_consumer(""), servers),
                (skill_consumer(""), skills),
            ):
                if consumer.startswith(prefix):
                    into[consumer[len(prefix) :]] = lacking
                    if none_of:
                        one_of[consumer[len(prefix) :]] = none_of
        return LeftOut(servers=servers, skills=skills, tools=tools, one_of=one_of)

    def kernel_refused(self, available: Callable[[str], bool], who: str) -> List[str]:
        """Why ``who`` cannot run here, a sentence per secret its kernel would need.

        A runtime its deployment's owner did not launch keeps their secrets out
        of its kernel, where the code the model writes runs. What is required
        there is refused; what is only offered (``sandbox_envvars``), only when
        there is one to keep out.
        """
        return [
            f"{who} is not available here: it needs {name} in its sandbox, and its "
            "owner's secrets reach a sandbox only on a runtime they launched themselves."
            for name in sorted(self.kernel)
            # A skill's optional secret refuses nothing: its skill is left out.
            if name not in self.skill_offered
            and (name not in self.offered or available(name))
        ]

    def as_names(self) -> Dict[str, Any]:
        """What the companion is answered: names only, never a value."""
        return {
            "runtime": sorted(self.runtime),
            "kernel": sorted(self.kernel),
            "consumers": {
                key: sorted(value) for key, value in sorted(self.consumers.items())
            },
        }


def declared_secrets(
    agent_spec: Any = None,
    *,
    forwarded_spec: Optional[Mapping[str, Any]] = None,
    agentspec: Any = None,
    agentspec_instance: Optional[Mapping[str, Any]] = None,
    mcp_servers: Iterable[Any] = (),
    skills: Iterable[Any] = (),
    resolve_agent: Optional[Callable[[str], Any]] = None,
) -> DeclaredSecrets:
    """The secrets the specs a runtime is configured from declare.

    :class:`ReservedSecretName` when a spec read for a deployment declares what
    the runtime reads of its own: what declares it is not configured.

    ``agent_spec`` is the library's (an ``Agentspec``, or a
    stored creation record); ``forwarded_spec`` the one the platform sent as
    it is; ``agentspec`` an agent spec (a model or its file's dict) and
    ``agentspec_instance`` where it runs (its ``deployment_uid``). ``mcp_servers``
    and ``skills`` add what a creation request selected beside its spec.
    ``resolve_agent`` finds an agentspec by id for a subagent's ``ref``.
    """
    consumers: Dict[str, Set[str]] = {}
    servers: Dict[str, FrozenSet[str]] = {}
    kernel: Set[str] = set()
    held: Set[str] = set()
    offered: Set[str] = set()
    platform: Set[str] = set()
    optional: Set[str] = set()
    at_least_one: List[FrozenSet[str]] = []
    linked: Dict[str, FrozenSet[str]] = {}
    any_of: Dict[str, FrozenSet[str]] = {}
    skill_offered: Set[str] = set()
    seen_agents: Set[str] = set()
    for_a_deployment = on_a_deployment(agentspec_instance)
    # The gateway's servers connected in each user's name (`as: user`) and in
    # its owner's: one connected in each user's name alone is reached with the
    # token of who asks, never with a key the runtime is given, so it declares
    # nothing here, whichever spec or selection names it.
    in_users_name: Set[str] = set()
    in_owners_name: Set[str] = set()

    def add_connections(connections: Any) -> None:
        from agent_runtimes.agents.acting import (
            connection_acts_as,
            connection_server,
        )
        from agent_runtimes.mcp.datalayer_gateway import gateway_query

        for connection in connections or []:
            if isinstance(connection, str) or _get(connection, "server") is None:
                continue  # A server, not a connection: in the owner's name.
            server_id = connection_server(connection)
            if connection_acts_as(connection) != "user":
                in_owners_name.add(server_id)
            elif gateway_query(server_id) is not None:
                in_users_name.add(server_id)

    def only_in_users_name(server_id: str) -> bool:
        return server_id in in_users_name and server_id not in in_owners_name

    def add_server(server: Any) -> None:
        if isinstance(server, str) or (
            isinstance(server, Mapping)
            and set(server) <= {"id", "origin", "session_uid"}
        ):
            server_id = _ref_id(server if isinstance(server, str) else server.get("id"))
            if not server_id or server_id in servers or only_in_users_name(server_id):
                return
            resolved = _catalog_server(server_id)
            if resolved is None:
                # Not in the catalogue: an mcp.json server, read where it is kept.
                try:
                    from agent_runtimes.mcp.lifecycle import get_mcp_lifecycle_manager

                    resolved = get_mcp_lifecycle_manager().get_server_config_from_file(
                        server_id
                    )
                except Exception:  # noqa: BLE001 - none to read
                    resolved = None
            if resolved is None:
                return
            server = resolved
        else:
            server_id = _ref_id(_get(server, "id"))
            if not server_id or only_in_users_name(server_id):
                return
            if _get(server, "enabled") is False:
                return
        names = server_env_names(server)
        sandbox = sandbox_env_names(server)
        unrequired = optional_env_names(server)
        from_catalogue = as_the_catalogue_wrote_it(server_id, server)
        refuse_server_names(
            server_id,
            names | sandbox | unrequired,
            from_catalogue=from_catalogue,
            held=for_a_deployment,
        )
        if not for_a_deployment:
            # Held by the process when the account has it, never required,
            # never the sandbox's nor the server's env: a person's own runtime
            # alone, never a deployment's (LINKEDIN_LI_AT).
            held.update(unrequired)
        if from_catalogue:
            platform.update((names | sandbox) & CATALOGUE_MAY_DECLARE)
        servers[server_id] = servers.get(server_id, frozenset()) | names
        if names:
            consumers.setdefault(server_consumer(server_id), set()).update(names)
        kernel.update(sandbox)
        offered.update(sandbox)

    def add_skill(skill: Any) -> None:
        names = _skill_env_names(skill)
        unrequired = skill_optional_env_names(skill)
        one_of = skill_any_of_env_names(skill)
        if names or unrequired:
            label = _ref_id(
                skill if isinstance(skill, str) else _get(skill, "id", "name")
            )
            reserved = sorted(name for name in names | unrequired if is_reserved(name))
            if reserved and for_a_deployment:
                raise ReservedSecretName(
                    _reserved_sentence(f"The skill {label}", reserved)
                )
            if names:
                consumers.setdefault(skill_consumer(label), set()).update(names)
            kernel.update(names)
            # Given to the runtime and its sandbox when the account has them,
            # never required.
            kernel.update(unrequired)
            offered.update(unrequired)
            skill_offered.update(unrequired - names)
            if one_of:
                any_of[skill_consumer(label)] = (
                    any_of.get(skill_consumer(label), frozenset()) | one_of
                )

    def add_optional(said: Any) -> None:
        """The agent's ``optional``: what it starts without, and its groups."""
        if not said:
            return
        named: Dict[str, str] = {}
        for key, consumer in (
            (("mcp_servers", "mcpServers"), server_consumer),
            (("skills",), skill_consumer),
            (("backend_tools", "backendTools"), tool_consumer),
        ):
            for ref in _get(said, *key) or []:
                named[_ref_id(ref)] = consumer(_ref_id(ref))
        optional.update(named.values())
        for group in _get(said, "at_least_one", "atLeastOne") or []:
            unknown = [str(ref) for ref in group if _ref_id(ref) not in named]
            if unknown:
                raise ValueError(
                    f"optional.at_least_one names {', '.join(unknown)}, which "
                    "optional does not: a group names optional entries alone."
                )
            members = frozenset(named[_ref_id(ref)] for ref in group)
            if members and members not in at_least_one:
                at_least_one.append(members)

    def add_agent(spec: Any, *, again: bool = False) -> None:
        if spec is None:
            return
        identity = str(_get(spec, "id", "agent_spec_id") or "")
        if identity and not again:
            if identity in seen_agents:
                return
            seen_agents.add(identity)
        if identity:
            from agent_runtimes.agents.acting import catalogue_connections

            # The library's run view says no connection: the catalogue's agent does.
            add_connections(catalogue_connections(identity))
        add_connections(_get(spec, "mcp_servers", "mcpServers"))
        for server in _get(spec, "mcp_servers", "mcpServers") or []:
            add_server(server)
        for server in _get(spec, "selected_mcp_servers") or []:
            if _get(server, "origin") == "contents":
                continue  # Reached through a Contents session: no credential here.
            add_server(
                server if isinstance(server, str) else str(_get(server, "id") or "")
            )
        for skill in _get(spec, "skills") or []:
            add_skill(skill)
        for tool in _get(spec, "backend_tools", "backendTools") or []:
            tool_id = _ref_id(
                tool if isinstance(tool, str) else _get(tool, "id", "name")
            )
            accounts = _catalog_tool_linked(tool_id)
            if accounts:
                linked[tool_consumer(tool_id)] = accounts
        add_optional(_get(spec, "optional"))
        harness_id = str(_get(spec, "harness") or "")
        if harness_id:
            names = _harness_env_names(harness_id)
            if names:
                consumers.setdefault(f"the harness {harness_id}", set()).update(names)
                platform.update(names)
        subagents = _get(spec, "subagents")
        for sub in (_get(subagents, "subagents") or []) if subagents else []:
            if _get(sub, "a2a"):
                continue  # Another runtime, given its own.
            ref = _get(sub, "ref")
            if ref and resolve_agent is not None:
                add_agent(resolve_agent(_ref_id(ref)))

    connections: List[Any] = []
    optional_servers: List[str] = []
    app: Any = None
    if agentspec is not None:
        from agent_runtimes.agents.loading import connections_of, optional_servers_of

        if hasattr(agentspec, "model_dump"):
            app = agentspec.model_dump(by_alias=True)
            connections = list(app.get("mcp_servers") or [])
        else:
            app = agentspec
            connections = connections_of(app)
            optional_servers = optional_servers_of(app)
        add_connections(connections)
    if forwarded_spec:
        add_connections(_get(forwarded_spec, "mcp_servers", "mcpServers"))

    add_agent(agent_spec)
    if forwarded_spec:
        # The platform's copy, read as well: a field it adds is declared too.
        add_agent(forwarded_spec, again=True)
    for server in mcp_servers:
        add_server(server)
    for skill in skills:
        add_skill(skill)

    if agentspec is not None:
        for connection in connections:
            add_server(_ref_id(_get(connection, "server")))
        optional.update(server_consumer(server) for server in optional_servers)
        # An agent follows its agent's groups through its own connections
        #: a group none of whose servers it connects to is
        # one it reaches none of — the Marketer's demo connects to no network
        # and needs none —, and a group it does connect to keeps its linked
        # accounts beside its connections.
        connected = {
            server_consumer(_ref_id(_get(connection, "server")))
            for connection in connections
        }
        at_least_one = [
            frozenset(
                member for member in group if member in connected or member in linked
            )
            for group in at_least_one
            if group & connected
        ]
        deployment = _get(app, "deployment") or {}
        embedded = _get(deployment, "embedded") or {}
        host = _get(embedded, "host") or {}
        # The agent spec says it as `host.user: signed`; a `signed_user`
        # key no agent spec has was read here, so an always-on runtime was never given
        # its deployment's secret and refused every signed user.
        signed = _get(host, "user") == "signed"
        deployment_uid = str((agentspec_instance or {}).get("deployment_uid") or "")
        if signed and deployment_uid:
            from agent_runtimes.agents.host_user import secret_variable

            held.add(secret_variable(deployment_uid))
            platform.add(secret_variable(deployment_uid))

    return DeclaredSecrets(
        consumers={key: frozenset(value) for key, value in consumers.items()},
        servers=servers,
        kernel=frozenset(kernel),
        held=frozenset(held),
        offered=frozenset(offered),
        platform=frozenset(platform),
        for_a_deployment=for_a_deployment,
        optional=frozenset(optional),
        at_least_one=tuple(at_least_one),
        linked=linked,
        groups_of_an_app=agentspec is not None,
        any_of=any_of,
        skill_offered=frozenset(skill_offered),
    )


# --- what a configure gave this process ------------------------------------------

_LOCK = threading.Lock()
#: The names a configure set in this process's environment: an MCP server is
#: started without those it does not declare, and a later configure that no
#: longer declares one takes it back.
_GIVEN: Set[str] = set()


#: What the agent the runtime was launched for declares: the Operator
#: passes its agent spec at launch, and the companion hands it on; every later
#: configure declares it too, so its agent finds its connections' secrets.
_LAUNCHED: List[Optional[DeclaredSecrets]] = [None]


def note_launched(declared: Optional[DeclaredSecrets]) -> None:
    """Remember what the agent the runtime was launched for declares."""
    with _LOCK:
        _LAUNCHED[0] = declared


def launched() -> Optional[DeclaredSecrets]:
    """What the agent the runtime was launched for declares, or None."""
    with _LOCK:
        return _LAUNCHED[0]


def given_names() -> FrozenSet[str]:
    """The names configures set in this process."""
    with _LOCK:
        return frozenset(_GIVEN)


def note_given(names: Iterable[str]) -> None:
    """Remember the names a configure set in this process."""
    with _LOCK:
        _GIVEN.update(names)


def forget_given(names: Iterable[str]) -> None:
    """Forget names a configure took back."""
    with _LOCK:
        _GIVEN.difference_update(names)


def keep_declared(
    given: Mapping[str, str], declared: FrozenSet[str]
) -> tuple[Dict[str, str], List[str]]:
    """What of ``given`` is declared, kept; and the names dropped, sorted."""
    kept = {name: value for name, value in given.items() if name in declared}
    return kept, sorted(name for name in given if name not in declared)


def refuse_reserved(names: Iterable[str], declared: DeclaredSecrets) -> None:
    """Refuse to set a name of the runtime's own on a deployment, as secrets are
    about to be set.

    What was read off the specs was refused then: this is what stands between
    a name and ``os.environ``, whatever brought it here.

    Raises
    ------
    ReservedSecretName
        For a reserved name the platform did not write itself.
    """
    if not (declared.for_a_deployment or on_a_deployment()):
        return
    refused = [
        name for name in names if is_reserved(name) and name not in declared.platform
    ]
    if refused:
        raise ReservedSecretName(_reserved_sentence("This runtime's specs", refused))


def env_for_server(env: Mapping[str, str], server: Any) -> Dict[str, str]:
    """A server's environment: without the secrets a configure gave for others."""
    own = server_env_names(server)
    others = given_names() - own
    return {name: value for name, value in env.items() if name not in others}


__all__ = [
    "CATALOGUE_MAY_DECLARE",
    "PLATFORM_RUNTIME_SECRETS",
    "RESERVED_NAMES",
    "RESERVED_PREFIXES",
    "DeclaredSecrets",
    "LeftOut",
    "ReservedSecretName",
    "as_the_catalogue_wrote_it",
    "declared_secrets",
    "env_for_server",
    "env_name",
    "forget_given",
    "given_names",
    "is_reserved",
    "keep_declared",
    "launched",
    "note_given",
    "note_launched",
    "on_a_deployment",
    "refuse_reserved",
    "refuse_server_names",
    "sandbox_env_names",
    "server_consumer",
    "server_env_names",
    "optional_env_names",
    "skill_optional_env_names",
    "skill_any_of_env_names",
    "skill_consumer",
    "tool_consumer",
    "account_linked",
]
