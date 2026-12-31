# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Which routes of a runtime answer whom.

Two gates, one in front of the other:

- :class:`OwnRoutesOnly` says *which* routes a runtime that serves a
  deployment answers from outside to anybody but its owner (who reaches
  every route, the runtime's page being theirs): the agent's own (:func:`path_answered`),
  its sessions, its chat, its page's plugins and files, an agent over A2A, the
  chat's reads of its models, health. Making, configuring, listing or deleting
  agents, MCP servers, the sandbox and the monitoring stream are the pod's own.
- :class:`OwnersOnly` says *who* every other route answers: a call that proves
  the runtime is its caller's (:func:`route_class`), logged or refused by the
  runtime's access mode (:func:`access_mode`).

Nobody reaches through either a route that starts something for somebody
else: a visitor without an account least of all.
"""

from __future__ import annotations

import logging
import os
import re
import time
from typing import Any, Callable, Mapping, Optional

__all__ = [
    "ACCESS_MODE_ENV",
    "PROOF_KIND_SCOPE_KEY",
    "NOT_PROVEN",
    "OWN_PROOF_ROUTES",
    "PUBLIC_ROUTES",
    "OwnRoutesOnly",
    "OwnersOnly",
    "access_mode",
    "held_to_own_routes",
    "path_answered",
    "route_class",
    "route_templates",
]

# --- reach -----------------------------------------------------------------------

#: The chat's reads of its models, and the runtime's agents (their ids and ULIDs: a session is addressed
#: under its agent's ULID).
_READS = ("/api/v1/configure", "/api/v1/configure/models", "/api/v1/runtime-agents")

#: Under the agent routes, and not the agent's own: what makes the
#: runtime's agent another agent (the companion's, at launch) and the
#: Studio's tools, a person's.
_NOT_THE_APPLICATIONS = (
    "/api/v1/agents/configure",
    "/api/v1/agents/build",
    "/api/v1/agents/eject",
    "/api/v1/agents/owner-secrets",
    "/api/v1/agents/contexts",
)

#: Where an agent is served over A2A: its own when it runs an agent.
_A2A_AGENTS = "/api/v1/a2a/agents/"

#: What the sandbox reaches on the pod's loopback, with no secret, while code the
#: agent was let run is running: the tool calls of that code.
_SANDBOX_TOOLS = "/api/v1/mcp/proxy/"

#: What a harness reaches on the pod's loopback, by a handle it was given: its
#: lent toolsets (`routes.mcp_lent`), which hold the credential for it.
_LENT_TOOLS = "/api/v1/mcp/lent/"

#: What a harness calls its models through, by the handle it was given: the
#: runtime's token is added there (`routes.inference_relay`).
_INFERENCE_RELAY = "/api/v1/inference/relay/"


#: What a skill in the sandbox publishes its owner's work through, on the pod's
#: loopback (`routes.library`): the owner's token stays in the runtime.
_LIBRARY_PUBLISH = re.compile(r"^/api/v1/library/items/[^/]+/publish/?$")


def sandbox_may_publish(method: str, path: str) -> bool:
    """Whether a loopback call is a skill publishing its owner's work, here and now.

    Only while code the agent was let run is running (`enforcement.code_is_running`),
    as its tool calls are, and only on a runtime launched for a deployment by
    its owner (`principal.kernel_holds_owner_secrets`), where the person
    talking to it is the one whose work it is. Never on a deployment's always-on
    runtime its visitors talk to: there the owner is not the person asking. The
    route still asks for the person's explicit confirmation.
    """
    from agent_runtimes.agents.enforcement import code_is_running
    from agent_runtimes.routes.owner import publication_place_refusal

    # Where a publication may be made is one predicate, the skill's readiness
    # reads it too (`routes.owner.publication_place_refusal`): what is said
    # ready is what is answered here.
    return (
        method == "POST"
        and bool(_LIBRARY_PUBLISH.match(path))
        and publication_place_refusal() is None
        and code_is_running()
    )


#: An agent's memory, as the memory skills reach it from the sandbox
#: (`routes.agents`).
_AGENT_MEMORY = re.compile(
    r"^/api/v1/runtime-agents/[^/]+/memory(?:/search|/[^/]+)?/?$"
)


def sandbox_may_remember(scope: Any) -> bool:
    """Whether a call is a memory skill's script, of a code run under way.

    A skill's call (`callers.is_a_skills_call`: the loopback, passed on by no
    proxy, made by no browser) to an agent's memory, that presents the handle
    of a run whose code is running (`enforcement.code_run_of`) and nothing
    else: no credential — what the sandbox holds, its Jupyter token, opens
    nothing here — and no pod secret, which is the companion's to say. The
    route acts in that run's turn (its session, whoever it remembers for), so
    a visitor's turn reaches the visitor's memories and never the owner's.
    """
    from agent_runtimes.agents.callers import (
        CODE_RUN_HEADER,
        POD_SECRET_HEADER,
        credential_of,
        headers_of,
        is_a_skills_call,
    )
    from agent_runtimes.agents.enforcement import code_run_of

    path = scope.get("path") or ""
    method = scope.get("method") or "GET"
    if scope.get("type") != "http" or _AGENT_MEMORY.match(path) is None:
        return False
    if method not in ("GET", "POST", "DELETE"):
        return False
    headers = headers_of(scope)
    host = (scope.get("client") or (None,))[0]
    if not is_a_skills_call(method, path, host, headers):
        return False
    if POD_SECRET_HEADER.lower() in headers or credential_of(scope, headers):
        return False
    return code_run_of(headers.get(CODE_RUN_HEADER.lower(), "")) is not None


#: What Amazon Bedrock AgentCore Runtime calls a runtime started for it at.
_AGENTCORE_CONTRACT = ("/invocations", "/ping", "/ws")


def path_answered(method: str, path: str) -> bool:
    """Whether a request from anybody but the runtime itself is the agent's own.

    What a runtime that serves a deployment answers
    (:class:`OwnRoutesOnly`): the agent routes — its sessions, its
    chat, its page's plugins and files, its computer, what it remembers, and
    what ai-agents keeps a deployment with (A2A, its principal) — an
    agent's agent over A2A, the chat's reads of its models, and health.
    """
    if path.rstrip("/") in _NOT_THE_APPLICATIONS:
        return False
    if path in _AGENTCORE_CONTRACT:
        # AgentCore Runtime's own calls, on a runtime started for it: each
        # invocation is the caller's, by the token it exchanges.
        from agent_runtimes.agentcore.settings import is_agentcore_target

        return is_agentcore_target()
    if path.startswith("/api/v1/agents/") or path == "/api/v1/agents":
        return True
    if path.startswith(_A2A_AGENTS):
        from agent_runtimes.models.models import agentspec_instance_of

        agent = path[len(_A2A_AGENTS) :].split("/", 1)[0]
        return agentspec_instance_of(agent) is not None
    if method in ("GET", "HEAD", "OPTIONS") and path.rstrip("/") in _READS:
        return True
    return path == "/health" or path.startswith("/health/")


def held_to_own_routes() -> bool:
    """Whether this runtime answers only the agent's own routes (:class:`OwnRoutesOnly`)."""
    from agent_runtimes.agents.principal import a_deployment_is_served, launched_for

    return a_deployment_is_served() or bool(launched_for())


class OwnRoutesOnly:
    """The one gate: a runtime held to the agent's own routes (:func:`path_answered`).

    A runtime once one of its
    agents serves a deployment (`a_deployment_is_served`) — a deployment's kept
    runtime, or the one a hosted page launched for it, beside the agent it was
    allocated with. Every other route — configuring it, its inference token,
    codemode, its sandbox and its websocket, making, changing, listing or
    deleting agents, MCP servers, skills, history, the monitoring stream —
    answers 404 in a sentence, over HTTP and on a websocket's handshake alike,
    to anybody but its owner: a call that proves the runtime is its caller's
    reaches every route. The pod itself (`callers.is_the_pod`) is answered everywhere, and the
    sandbox's tool calls through the MCP proxy from its loopback only while
    code the agent was let run is running (`enforcement.code_is_running`),
    each decided as a tool call of that run.

    A runtime launched for a deployment is held to this from its launch, as
    soon as it holds its proof, not from its first agent: until then it
    answers the making of that deployment's agent, and nothing else from
    outside.
    """

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        from starlette.responses import JSONResponse

        from agent_runtimes.agents.callers import (
            POD_SECRET_HEADER,
            is_loopback,
            is_the_pod,
        )
        from agent_runtimes.agents.enforcement import code_is_running
        from agent_runtimes.agents.principal import (
            OWN_ROUTES_ONLY,
            a_deployment_is_served,
            launched_for,
        )
        from agent_runtimes.routes.owner import sandbox_may_ask

        served = a_deployment_is_served()
        launched = bool(launched_for())
        method = scope.get("method") or "GET"
        host = (scope.get("client") or (None,))[0]
        secret = next(
            (
                value.decode()
                for key, value in scope.get("headers") or []
                if key.decode().lower() == POD_SECRET_HEADER.lower()
            ),
            None,
        )
        if (
            not (served or launched)
            or path_answered(method, scope["path"])
            or is_the_pod(host, secret)
            or (
                is_loopback(host)
                and scope["path"].startswith(_SANDBOX_TOOLS)
                and code_is_running()
            )
            or (
                is_loopback(host)
                and scope["path"].startswith((_LENT_TOOLS, _INFERENCE_RELAY))
            )
            # A skill publishing its owner's work, from the sandbox
            # (`routes.library`), which holds no pod secret.
            or (is_loopback(host) and sandbox_may_publish(method, scope["path"]))
            # A skill asking who the runtime runs as, or for its agent's
            # events (`routes.owner`): no credential reaches the sandbox.
            or (is_loopback(host) and sandbox_may_ask(method, scope["path"]))
            # A memory skill reading or keeping what its turn remembers
            # (`routes.agents`): the turn's own, in its session.
            or sandbox_may_remember(scope)
            # Launched for a deployment, it is held here from its launch; the
            # one thing it still answers is the making of that deployment's
            # agent (`principal.agent_refused_here`, in the route).
            or (
                launched
                and not served
                and method == "POST"
                and scope["path"].rstrip("/") == "/api/v1/runtime-agents"
            )
        ):
            await self.app(scope, receive, send)
            return
        # Its owner reaches every route of it, an always-on runtime's as any
        # other's: the runtime's page (/agents/runtimes/<uid>) is theirs, its
        # chat, notebook, terminal, sandbox and monitoring included (the user,
        # 22 December 2026). Its owner, and nobody else: a person's own
        # Datalayer token whose user is the runtime's owner, or its
        # deployment's (`callers.proves_the_runtime`, kind ``owner``). Never
        # what the runtime or its sandbox hold — the sandbox's Jupyter token,
        # this process's token, a harness's handle, a skill's call, the pod's
        # secret: code the agent runs reaches those, and must not reach
        # every route through them. Anybody else keeps the agent's own
        # routes, and `OwnersOnly` behind still checks the owner's routes.
        from agent_runtimes.agents.callers import proves_the_runtime

        proof = await proves_the_runtime(scope)
        if proof.sufficient and proof.kind == "owner":
            await self.app(scope, receive, send)
            return
        refused = JSONResponse(
            {"detail": OWN_ROUTES_ONLY},
            status_code=404,
        )
        if scope["type"] == "websocket":
            from starlette.websockets import WebSocket

            await WebSocket(scope, receive, send).send_denial_response(refused)
            return
        await refused(scope, receive, send)


# --- the lock: the runtime's own routes are its owner's -----------------------------

#: The setting that says whether a call that did not prove the runtime is its
#: caller's is served and logged (``log``) or refused (``enforce``).
ACCESS_MODE_ENV = "AGENT_RUNTIMES_ACCESS_MODE"

#: Where the lock says its mode in a request's scope, for the routes behind it.
ACCESS_MODE_SCOPE_KEY = "agent_runtimes.access_mode"

#: Where the lock says how a call proved the runtime is its caller's
#: (`callers.Proof.kind`), for the routes behind it: ``""`` for a call that
#: proved nothing and is served all the same (``log`` mode).
PROOF_KIND_SCOPE_KEY = "agent_runtimes.proof_kind"

#: The two modes, and the one a runtime starts in when the setting is not
#: there: it fails closed, ``log`` only when said.
ACCESS_MODES = ("log", "enforce")
DEFAULT_ACCESS_MODE = "enforce"

#: Answered with no credential, by design: the probes of whatever keeps the
#: runtime (they say nothing of its sandbox's credentials to such a caller),
#: the built pages, which are the same files for everybody, and what a page
#: reads of an agent's plugins. Exact routes: a route added beside one
#: of these is the owner's until it is listed here.
PUBLIC_ROUTES: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/health"),
        ("GET", "/health/live"),
        ("GET", "/health/ready"),
        ("GET", "/health/startup"),
        ("GET", "/agent"),
        ("GET", "/static/{path:path}"),
        ("GET", "/html/{path:path}"),
        # Which of an agent's plugins the runtime holds, and its page's
        # files: read by a browser's EventSource and script tags, which send
        # no token, and about the one agent whoever asks names
        # (`routes.agentspec_plugins`).
        ("GET", "/api/v1/agents/{app_id}/plugins/state"),
        ("GET", "/api/v1/agents/{app_id}/plugins/frontend-extensions"),
        ("GET", "/api/v1/agents/{app_id}/events/stream"),
        (
            "GET",
            "/api/v1/agents/{app_id}/reactor-extensions/{extension}/{asset_path:path}",
        ),
    }
)

#: Routes that carry a proof of their own, checked by the route: a code or a
#: state minted for one use by a call that was itself the owner's, a trigger's
#: declared source, and the contracts of the platforms a runtime is started
#: for (each invocation is its caller's by the token it exchanges).
OWN_PROOF_ROUTES: frozenset[tuple[str, str]] = frozenset(
    {
        ("POST", "/api/v1/agent/handoff/exchange"),
        ("GET", "/api/v1/mcp/auth/callback"),
        ("POST", "/api/v1/identity/oauth/token"),
        ("POST", "/api/v1/identity/oauth/userinfo"),
        ("GET", "/api/v1/runtime-agents/{agent_id}/webhook"),
        ("POST", "/api/v1/runtime-agents/{agent_id}/webhook"),
        ("GET", "/ate/wakeup"),
        ("GET", "/ate/identity"),
        ("GET", "/ping"),
        ("POST", "/invocations"),
        ("WS", "/ws"),
    }
)

#: The agent routes: each verifies its caller itself against what the
#: agent's deployment declares (a visitor's, an embed's, a host's, a
#: member's or its principal's token; nothing for what a public one shows).
_AGENT_ROUTES = "/api/v1/agents"

#: Said, in ``enforce`` mode, to a call that did not prove the runtime is its caller's.
NOT_PROVEN = (
    "This route is the runtime owner's: send the owner's Datalayer token, or the "
    "runtime's own token, as a Bearer token (the token query parameter on a websocket)."
)


def access_mode(environ: Optional[Mapping[str, str]] = None) -> str:
    """The mode this runtime's lock runs in, read when it starts.

    Unsaid, ``enforce`` (:data:`DEFAULT_ACCESS_MODE`): a runtime refuses
    whoever proves nothing unless it is told ``log``.

    Raises
    ------
    ValueError
        When the setting is there and is neither ``log`` nor ``enforce``: a
        runtime does not start on a setting it cannot read, in either mode.
    """
    env = os.environ if environ is None else environ
    said = (env.get(ACCESS_MODE_ENV) or "").strip().lower()
    if not said:
        return DEFAULT_ACCESS_MODE
    if said not in ACCESS_MODES:
        raise ValueError(
            f"{ACCESS_MODE_ENV} is {said!r}: it is 'log' (serve and log a call that "
            "did not prove the runtime is its caller's) or 'enforce' (refuse it)."
        )
    return said


def _template_pattern(template: str) -> "re.Pattern[str]":
    """A route's path, as a pattern a request's path is matched against."""
    from starlette.routing import compile_path

    return compile_path(template)[0]


_DECLARED = {
    (method, template): _template_pattern(template)
    for method, template in sorted(PUBLIC_ROUTES | OWN_PROOF_ROUTES)
}


def _declared(method: str, path: str, routes: frozenset[tuple[str, str]]) -> bool:
    """Whether a request is one of the routes a list declares, by method and template."""
    asked = "GET" if method == "HEAD" else method
    return any(
        asked == of and _DECLARED[(of, template)].match(path) is not None
        for of, template in routes
    )


def route_class(method: str, path: str) -> str:
    """What a route of the runtime is: ``public``, ``own-proof``, ``agent`` or ``owner``.

    ``method`` is an HTTP method, or ``WS`` for a websocket's handshake. A
    route that is none of the first three is its owner's: that is the default,
    and what a route added tomorrow is until somebody lists it.
    """
    if _declared(method, path, PUBLIC_ROUTES):
        return "public"
    if path in ("/ping", "/invocations", "/ws"):
        from agent_runtimes.agentcore.settings import is_agentcore_target

        return "own-proof" if is_agentcore_target() else "owner"
    if path.startswith("/ate/"):
        from agent_runtimes.ate.settings import is_ate_target

        if not is_ate_target():
            return "owner"
    if _declared(method, path, OWN_PROOF_ROUTES):
        return "own-proof"
    if path == _AGENT_ROUTES or path.startswith(_AGENT_ROUTES + "/"):
        return "agent"
    if path.startswith(_A2A_AGENTS):
        from agent_runtimes.agents.a2a import served_apps
        from agent_runtimes.models.models import agentspec_instance_of

        agent = path[len(_A2A_AGENTS) :].split("/", 1)[0]
        # An agent that serves an agent instance, or one its owner served
        # over A2A (`/agents/configure` with ``a2a``): behind its own gate
        # (`agents.a2a.A2AGate`), which verifies each caller itself and
        # answers its card to anyone. Any other agent mounted there is the
        # owner's.
        if agentspec_instance_of(agent) is not None or agent in served_apps():
            return "agent"
    if (
        held_to_own_routes()
        and method in ("GET", "HEAD")
        and path.rstrip("/") in _READS
    ):
        # The chat's reads of its models, on a runtime that serves an
        # agent: answered to the agent's page (`path_answered`).
        return "agent"
    return "owner"


def _host_of(value: str) -> str:
    """The host of an Origin or a Referer, never its path or its query."""
    if not value:
        return ""
    try:
        from urllib.parse import urlsplit

        return (urlsplit(value).hostname or "")[:120]
    except ValueError:
        return ""


def caller_kind(scope: Any, headers: Mapping[str, str]) -> dict[str, str]:
    """Who a call seems to come from, for a log line: never a token, never a query.

    ``agent`` is the client's product (the first word of its User-Agent),
    ``origin`` and ``referer`` the hosts a browser names, and ``source`` where
    the call entered: ``loopback`` (its peer is the machine itself, whatever
    headers it sends), ``ingress`` (a proxy passed it on) or ``cluster``
    (straight from another address, with no proxy before it).
    """
    from agent_runtimes.agents.callers import is_forwarded, is_loopback

    host = (scope.get("client") or (None,))[0]
    agent = (headers.get("user-agent") or "").split(" ", 1)[0][:60]
    # By the peer first: a forwarding header is only a header, and a page on
    # the machine itself may send one.
    if is_loopback(host):
        source = "loopback"
    elif is_forwarded(headers):
        source = "ingress"
    else:
        source = "cluster"
    return {
        "agent": agent or "-",
        "origin": _host_of(headers.get("origin") or "") or "-",
        "referer": _host_of(headers.get("referer") or "") or "-",
        "source": source,
    }


_ACCESS_LOGGER = logging.getLogger("agent_runtimes.access")
_ACCESS_COUNTER: dict[str, Any] = {}

#: Counted at most this often for one route, reason and caller: a page that
#: polls is one line a minute, not one a second. The counter counts every call.
ACCESS_LOG_EVERY_SECONDS = 60.0
_ACCESS_LOGGED: dict[tuple[str, ...], float] = {}


def _count_unproven(attributes: dict[str, str]) -> None:
    """One more call that did not prove itself, on the OTEL counter when there is a meter."""
    if "counter" not in _ACCESS_COUNTER:
        counter = None
        try:
            from agent_runtimes.otel import get_meter

            meter = get_meter()
            if meter is not None:
                counter = meter.create_counter(
                    "agent_runtimes.access.unproven",
                    description=(
                        "Calls to a runtime owner's route that did not prove the "
                        "runtime is the caller's, by route, reason and caller."
                    ),
                )
        except Exception:  # noqa: BLE001 - no meter is no counter; the log line stands
            counter = None
        _ACCESS_COUNTER["counter"] = counter
    counter = _ACCESS_COUNTER["counter"]
    if counter is not None:
        try:
            counter.add(1, attributes)
        except Exception:  # noqa: BLE001 - counting never fails a request
            pass


def note_unproven(
    mode: str, method: str, template: str, reason: str, caller: Mapping[str, str]
) -> None:
    """Say, in one line and on one counter, that a call did not prove itself.

    The line is ``ACCESS unproven`` followed by ``key=value`` pairs: the mode,
    what was done about it (``served`` or ``refused``), the method, the route
    (its template, never the path asked, never a query), the reason and the
    caller's kind (:func:`caller_kind`). No token is ever in it.
    """
    attributes = {
        "mode": mode,
        "method": method,
        "route": template,
        "reason": reason,
        "agent": caller.get("agent", "-"),
        "origin": caller.get("origin", "-"),
        "referer": caller.get("referer", "-"),
        "source": caller.get("source", "-"),
    }
    _count_unproven(attributes)
    key = tuple(attributes.values())
    now = time.monotonic()
    last = _ACCESS_LOGGED.get(key)
    if last is not None and now - last < ACCESS_LOG_EVERY_SECONDS:
        return
    if len(_ACCESS_LOGGED) > 2048:
        _ACCESS_LOGGED.clear()
    _ACCESS_LOGGED[key] = now
    _ACCESS_LOGGER.warning(
        "ACCESS unproven mode=%s action=%s method=%s route=%s reason=%s agent=%s "
        "origin=%s referer=%s source=%s",
        mode,
        "refused" if mode == "enforce" else "served",
        method,
        template,
        reason,
        attributes["agent"],
        attributes["origin"],
        attributes["referer"],
        attributes["source"],
    )


class OwnersOnly:
    """The lock: every route of a runtime that is not public, an agent's or
    self-proving answers its owner, and nobody else (:func:`route_class`).

    Beside :class:`OwnRoutesOnly`, which says *which* routes a runtime that
    serves an agent answers, this says *who* the others answer: a call
    that proves the runtime is its caller's (`callers.proves_the_runtime`: the
    machine itself, the runtime's own token, or its owner's Datalayer token),
    over HTTP and on a websocket's handshake alike, the dynamic AG-UI and A2A
    mounts included. It fails closed: a route nobody listed is the owner's.

    In ``log`` mode a call that proves nothing is served as before and said in
    one line and on one counter (:func:`note_unproven`), so that the callers to
    fix are known before anything is refused; in ``enforce`` mode it is refused
    in a sentence (401, or a websocket's denial). The mode is read once, when
    the runtime starts (:func:`access_mode`), and a runtime does not start on a
    mode it cannot read.

    Parameters
    ----------
    app : Any
        The ASGI application behind the lock.
    mode : str | None
        ``log`` or ``enforce``; read from the environment when not given.
    templates : Callable[[], list[tuple[str, str]]] | None
        The routes of the agent, as ``(method, template)``, read once
        when the first line is logged: a log line names a route by its
        template, never by the path that was asked.
    """

    def __init__(
        self,
        app: Any,
        mode: Optional[str] = None,
        templates: Optional[Callable[[], list[tuple[str, str]]]] = None,
    ) -> None:
        """Read the mode, and keep how the routes' templates are read."""
        self.app = app
        self.mode = (
            access_mode() if mode is None else access_mode({ACCESS_MODE_ENV: mode})
        )
        self._templates = templates
        self._patterns: Optional[list[tuple[str, str, Any]]] = None

    def template_of(self, method: str, path: str) -> str:
        """The route a path is, by its template; its first two segments when no route is."""
        if self._patterns is None:
            listed = self._templates() if self._templates is not None else []
            self._patterns = [
                (of, template, _template_pattern(template)) for of, template in listed
            ]
        asked = "GET" if method == "HEAD" else method
        for of, template, pattern in self._patterns:
            if of == asked and pattern.match(path) is not None:
                return template
        # A dynamic mount (an agent's AG-UI or A2A agent), or no route at all.
        parts = [part for part in path.split("/") if part]
        known = (
            "/" + "/".join(parts[:3])
            if parts[:2] == ["api", "v1"]
            else "/" + "/".join(parts[:1])
        )
        return (
            f"{known}/…"
            if len(parts) > (3 if parts[:2] == ["api", "v1"] else 1)
            else known
        )

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        """Pass on what needs no proof or gave one; say, and in ``enforce`` refuse, the rest."""
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        # What the routes behind read the lock's mode by (`callers.reads_the_sandbox_token`).
        scope[ACCESS_MODE_SCOPE_KEY] = self.mode
        # Nothing proved yet; said below, by the lock alone.
        scope[PROOF_KIND_SCOPE_KEY] = ""
        method = (
            "WS" if scope["type"] == "websocket" else (scope.get("method") or "GET")
        )
        path = scope["path"]
        if method == "OPTIONS" or route_class(method, path) != "owner":
            await self.app(scope, receive, send)
            return
        from agent_runtimes.agents.callers import (
            from_a_strangers_page,
            headers_of,
            is_loopback,
            proves_the_runtime,
            strangers_page_refused,
        )

        proof = await proves_the_runtime(scope)
        # Set here and nowhere else: a caller cannot say its own proof.
        scope[PROOF_KIND_SCOPE_KEY] = proof.kind if proof.sufficient else ""
        if proof.sufficient:
            await self.app(scope, receive, send)
            return
        headers = headers_of(scope)
        host = (scope.get("client") or (None,))[0]
        if is_loopback(host) and from_a_strangers_page(headers):
            # Another site's page on the machine itself is no caller to log
            # and serve, in either mode: whatever forwarding header it sends
            # (a page may send one: CORS lets it), the loopback is its peer.
            note_unproven(
                "enforce",
                method,
                self.template_of(method, path),
                "strangers-page",
                caller_kind(scope, headers),
            )
            await strangers_page_refused(scope, receive, send)
            return
        note_unproven(
            self.mode,
            method,
            self.template_of(method, path),
            proof.reason,
            caller_kind(scope, headers_of(scope)),
        )
        if self.mode != "enforce":
            await self.app(scope, receive, send)
            return
        from starlette.responses import JSONResponse

        refused = JSONResponse(
            {"detail": NOT_PROVEN},
            status_code=401,
            headers={"WWW-Authenticate": "Bearer"},
        )
        if scope["type"] == "websocket":
            from starlette.websockets import WebSocket

            await WebSocket(scope, receive, send).send_denial_response(refused)
            return
        await refused(scope, receive, send)


def route_templates(app: Any) -> list[tuple[str, str]]:
    """Every route of an agent as ``(method, template)``, ``WS`` for a websocket.

    Read through the routers an agent includes, whichever way the
    framework keeps them, so that the lock's log names a route by its template
    and a test can hold every route to its class.
    """
    found: list[tuple[str, str]] = []

    def walk(routes: Any, prefix: str) -> None:
        """Add the routes of one router, under the prefix it was included with."""
        for route in routes or []:
            original = getattr(route, "original_router", None)
            if original is not None:
                context = getattr(route, "include_context", None)
                walk(original.routes, prefix + (getattr(context, "prefix", "") or ""))
                continue
            path = prefix + (getattr(route, "path", "") or "")
            kind = type(route).__name__
            if kind == "Mount":
                found.append(("GET", path.rstrip("/") + "/{path:path}"))
            elif getattr(route, "methods", None):
                found.extend((method, path) for method in sorted(route.methods))
            elif "WebSocket" in kind:
                found.append(("WS", path))

    walk(getattr(app, "routes", []), "")
    return found
