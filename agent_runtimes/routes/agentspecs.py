# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Agents on a runtime.

`POST /api/v1/agents/configure` makes the runtime's agent the one an
agent runs: the agent it extends, with what the agent says
differently — its model, its instructions — reaching only the MCP servers the
agent connects to, and with its rules decided before every tool call.
It is `configure-from-spec` with an agent spec: the companion calls one or the
other at launch.

`GET /api/v1/agents/current` says which agent the runtime runs, and
`POST /api/v1/agents/decide` what it would do about a tool call — what an
interface shows before it is made. `GET /api/v1/agents` lists the agents
the runtime knows. `POST /api/v1/agents/feedback` keeps what a person says of a
conversation — a thumb up or down, and a comment — in the agent's
record. `POST /api/v1/agents/build` builds an ``app.py`` in a
process of its own and `POST /api/v1/agents/eject` writes a spec as one — the
Studio's Python tab; a person's, nothing kept here.
`GET /api/v1/agents/memories/{app}` is what an
agent remembers of the caller — its owner, or a visitor apart — and `DELETE` forgets one thing of it, or everything once the caller
confirmed how many. `PUT /api/v1/agents/a2a` serves an
agent's agent made here over A2A, with a card naming the address its
callers reach it at — what ai-agents asks of the runtime a deployment is kept
on, so that it answers at the deployment's stable address —
and `DELETE` serves nothing any more. `POST /api/v1/agents/visitors/agent`, on
the Anonymous Shared Runtime, makes the agent a visitor's token names when it is not
made yet — an agent at its address — and says it and the agent
it runs: what a visitor's page asks before it follows the agent here.

Every route checks who is calling before anything else
(`agent_runtimes.agents.callers`): a person for `configure`; for the
others, a person or an embed token for the agent — and a browser only
from the origins its deployment allows. A call from the machine itself needs
no token. On the Anonymous Shared Runtime
(`agent_runtimes.agents.anonymous_shared`) a visitor without an account, and only
one, holding a token for the one agent they talk to.

An agent is a Reactor plugin here as in the page: the
runtime reads agents from the ``agent.app`` contribution point, and
decides their tool calls with what extends their contribution
(`agent_runtimes.agents.plugins`).

An agent that its builder's checks would refuse is refused here too,
with the same sentences (422): a runtime never runs what `agent specs validate`
calls not ready.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query, Request, WebSocket
from pydantic import BaseModel, ConfigDict, Field, field_validator

from agent_runtimes.agents.callers import (
    LOCAL,
    POD_SECRET_HEADER,
    VERIFIER,
    Caller,
    CallerRefused,
    bearer_of,
    is_the_pod,
    origin_allowed,
    platform_origins,
    refuse_a_strangers_page,
)
from agent_runtimes.agents.enforcement import sentence_of
from agent_runtimes.agents.loading import AgentNotRunnable, agent_id_of, load_agent
from agent_runtimes.agents.plugins import (
    find_app,
    list_apps,
    register_app,
    rules_for,
)
from agent_runtimes.agents.record import COMMENT_LIMIT, RecordNotSent, recorder_of
from agent_runtimes.types import AgentSpec
from agent_runtimes.voice import hear, spoken_of, voice_settings

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/agents", tags=["agentspecs"])

#: On what an agent remembers: a page that is neither this machine's nor the
#: platform's reaches nothing on the loopback (`callers.refuse_a_strangers_page`).
_NO_STRANGERS_PAGE = [Depends(refuse_a_strangers_page)]

#: The id of the agent each agent of this runtime runs, by agent name:
#: ``default`` for the one ``/agents/configure`` made, and each agent made for an
#: agent (``POST /api/v1/runtime-agents`` with its agent spec — an always-on runtime's)
#:under its own id. The agent itself is a contribution of
#: its plugin.
_RUNNING: Dict[str, str] = {}

#: Said when the runtime's agent is asked of a runtime that runs none.
RUNS_NONE = "This runtime runs no agent."


class ConfigureAppRequest(BaseModel):
    """What the companion sends to run an agent."""

    agentspec: Dict[str, Any] = Field(..., description="The agent spec, as its file holds it")
    env_vars: List[Dict[str, str]] = Field(default_factory=list)
    user_token: Optional[str] = None
    jupyter_sandbox: Optional[str] = None
    mcp_proxy_url: Optional[str] = None
    agentspec_uid: Optional[str] = Field(
        None,
        description=(
            "The agent as Datalayer knows it, when it is one the person "
            "keeps there: its sessions are recorded, and resumed, under it"
        ),
    )
    organization_uid: Optional[str] = Field(
        None,
        description=(
            "The organization it runs for: the plugins it has turned off are read "
            "from IAM (C-12), and its contexts, which the agent keeps to (U-31)"
        ),
    )
    a2a: bool = Field(
        False,
        description=(
            "Also serve it over A2A, with fasta2a, at /api/v1/a2a/agents/<its id>/: "
            "to the members of its team that ask it (agentspecs `talks_to`)"
        ),
    )
    public_url: Optional[str] = Field(
        None,
        description=(
            "The runtime's address as its callers reach it, for its agent card: "
            "a cloud runtime's ingress; the request's own address when unsaid"
        ),
    )
    visitors: bool = Field(
        False,
        description=(
            "Served over A2A (a2a), also open to visitors without an account (R-30"
            "): a visitor's token from ai-inference naming this agent is "
            "answered; their runs only read and are counted, a few a day each"
        ),
    )
    visitors_key: Optional[str] = Field(
        None,
        description=(
            "The owner's key visitors' runs act with: a token from a task grant whose "
            "task is this agent's A2A route on this runtime, reaching its "
            "connections read only. Unsaid, they keep the runtime's own credential. "
            "Never the visitor's own token"
        ),
    )


class DecideRequest(BaseModel):
    """A tool call to decide, without making it."""

    tool: str = Field(..., description="The tool, as the runtime names it")
    arguments: Dict[str, Any] = Field(default_factory=dict)


class FeedbackRequest(BaseModel):
    """What a person says of a conversation with the agent."""

    session: str = Field(
        ...,
        min_length=1,
        description="The conversation, as the chat names it: its AG-UI thread",
    )
    liked: bool = Field(..., description="The thumb: up or down")
    comment: str = Field("", max_length=COMMENT_LIMIT)
    message: str = Field(
        "",
        max_length=200,
        description="The answer it is about, as the chat names it (P-24); none for the conversation",
    )


def keep_running(agent: str, app: Optional[AgentSpec]) -> None:
    """Say which agent an agent of this runtime runs; ``None`` forgets it.

    The agent ``/agents/configure`` makes is ``default``; an agent made for an
    agent by the agents route — an always-on runtime's — is kept
    under its own id, so that what is asked of "the runtime's agent"
    (its feedback, its rules, which it is) is answered on that runtime too.
    """
    if app is None:
        _RUNNING.pop(agent, None)
    else:
        _RUNNING[agent] = app.id


def running_app(agent: str = "") -> Optional[AgentSpec]:
    """The agent an agent of this runtime runs, or None.

    Unnamed, the runtime's agent: the one it was configured for, else
    the one its agents run when they all run the same one — an always-on runtime's
    — and None when they run none, or several
    (`no_running_app` says which).
    """
    if agent:
        app_id = _RUNNING.get(agent, "")
    elif "default" in _RUNNING:
        app_id = _RUNNING["default"]
    else:
        running = set(_RUNNING.values())
        app_id = running.pop() if len(running) == 1 else ""
    return find_app(app_id) if app_id else None


def no_running_app() -> HTTPException:
    """Why the runtime's agent is not known, as the 404 or 409 that says it."""
    running = sorted(set(_RUNNING.values()))
    if len(running) > 1:
        return HTTPException(
            status_code=409,
            detail=(
                "This runtime runs several agents ("
                + ", ".join(running)
                + "): say which, by its conversation or its agent."
            ),
        )
    return HTTPException(status_code=404, detail=RUNS_NONE)


@dataclass(frozen=True)
class Authorized:
    """Who called, and the agent they were authorized for.

    The handler answers about this agent and no other: one read, under
    one check, so that an agent configured while a token is being
    verified is never answered for under the first one's authorization.
    """

    caller: Caller
    app: Optional[AgentSpec]


async def _authorize(
    request: Any,
    person_only: bool,
    for_app: Optional[AgentSpec] = None,
    agentspec_uid: str = "",
    token: Optional[str] = None,
) -> Authorized:
    """Who is calling, or an HTTP refusal that says why.

    For the agent the runtime runs, or the one ``for_app`` names — the
    agent of an agent a session is opened on. An embed
    token is checked against ``agentspec_uid``, the agent as the platform
    knows it, when the session's instance names it; its spec's id otherwise.

    ``request`` is a request or a WebSocket (their headers and client); a
    WebSocket's credential is ``token``, from its first frame, never a header
    or the URL (RU-W).
    """
    app = for_app if for_app is not None else running_app()
    origin = request.headers.get("origin")
    embedded = app.deployment.embedded if app and app.deployment else None
    allowed = platform_origins() + tuple(embedded.origins if embedded else ())
    # A browser's origin first, whoever the client: a page elsewhere reaches a
    # developer's localhost through their browser.
    if not origin_allowed(origin, allowed):
        raise HTTPException(
            status_code=403, detail=f"This agent does not answer {origin}."
        )
    if is_the_pod(
        request.client.host if request.client else None,
        request.headers.get(POD_SECRET_HEADER),
    ):
        return Authorized(LOCAL, app)
    if token is None:
        token = bearer_of(request.headers.get("authorization"))
    if not token:
        from agent_runtimes.agents.anonymous_shared import (
            NO_TOKEN,
            anonymous_shared_runtime,
        )

        raise HTTPException(
            status_code=401,
            detail=NO_TOKEN
            if anonymous_shared_runtime()
            else "Who is calling is not said: send a token.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        caller = await VERIFIER.verify(token, agentspec_uid or (app.id if app else ""))
    except CallerRefused as refused:
        raise HTTPException(status_code=refused.status, detail=refused.reason) from None
    if person_only and caller.kind != "person":
        raise HTTPException(
            status_code=403,
            detail="Only a person configures the agent a runtime runs.",
        )
    if caller.kind == "embed":
        # The page an embed's visitor is on, said to ai-agents when it is
        # asked whether to open the session and for its principal.
        from agent_runtimes.agents.opening import PAGE_ORIGIN

        PAGE_ORIGIN.set(origin or "")
    return Authorized(caller, app)


def _reaches(caller: Caller, agent: str) -> None:
    """A visitor's token reaches the one agent it names, and no other."""
    from agent_runtimes.agents.callers import is_host_visitor

    if caller.kind != "visitor" or is_host_visitor(caller):
        # A host's visitor reaches its one deployment: `_acts_as` holds it there.
        return
    from agent_runtimes.agents.anonymous_shared import OTHER_APPLICATION, agent_of

    try:
        named = agent_of(caller.agentspec_uid) if caller.agentspec_uid else ""
    except ValueError:
        named = ""
    if named != agent:
        raise HTTPException(status_code=403, detail=OTHER_APPLICATION)


async def _visitors_agent(agent: str, request: Request) -> None:
    """On the Anonymous Shared Runtime, or the runtime a deployment with code of its
    own is kept on, the agent a visitor's new session is opened on.

    The visitor's token names it; an agent at its address has its
    agent made here as it is first talked to, from what ai-agents shows
    somebody not signed in.
    """
    from agent_runtimes.agents.principal import a_deployment_is_served
    from agent_runtimes.agents.anonymous_shared import (
        AT_PREFIX,
        OTHER_APPLICATION,
        AddressRefused,
        ExampleRefused,
        ensure_address_agent,
        ensure_example_agent,
        anonymous_shared_runtime,
    )

    if not (anonymous_shared_runtime() or a_deployment_is_served()):
        return
    from agent_runtimes.agents.callers import is_host_visitor

    caller = (await _authorize(request, False)).caller
    if caller.kind != "visitor" or is_host_visitor(caller):
        return
    if not anonymous_shared_runtime() and not caller.agentspec_uid.startswith(
        AT_PREFIX
    ):
        # The runtime a deployment is kept on answers its address only.
        raise HTTPException(status_code=403, detail=OTHER_APPLICATION)
    _reaches(caller, agent)
    if caller.agentspec_uid.startswith(AT_PREFIX):
        try:
            await ensure_address_agent(caller.agentspec_uid)
        except AddressRefused as refused:
            raise HTTPException(
                status_code=refused.status, detail=refused.reason
            ) from None
    elif anonymous_shared_runtime():
        # An example it keeps, made if it is not (the Operator warms and keeps them).
        try:
            await ensure_example_agent(caller.agentspec_uid)
        except ExampleRefused as refused:
            raise HTTPException(status_code=503, detail=str(refused)) from None


@router.post("/visitors/agent")
async def visitor_agent(request: Request) -> Dict[str, str]:
    """The agent a visitor's token names, made if it is not: on the anonymous shared
    runtime, or — for an address whose version has code of its own — on the
    runtime that deployment is kept on, which runs its code (decided 14
    October 2026).

    What a visitor's page asks before it follows the agent's plugins
    here: an agent at its address has its
    agent made as ai-agents shows it to somebody not signed in,
    so that ``/agents/<id>/plugins/state`` holds it before the page's chat
    speaks to it; an example is one this runtime keeps warm. Answers the
    agent — ``at-<slug>`` for an address, the example's id — and the id of
    the agent it runs, which the page names its chat's agent and
    follows by. Refused on a runtime that serves no deployment and is not the
    visitors', and to anybody but a visitor.
    """
    from agent_runtimes.agents.principal import a_deployment_is_served
    from agent_runtimes.agents.sessions import SessionRefused, agent_app
    from agent_runtimes.agents.anonymous_shared import (
        AT_PREFIX,
        NOT_HERE,
        ONLY_VISITORS,
        OTHER_APPLICATION,
        AddressRefused,
        ExampleRefused,
        agent_of,
        ensure_address_agent,
        ensure_example_agent,
        anonymous_shared_runtime,
    )

    if not (anonymous_shared_runtime() or a_deployment_is_served()):
        raise HTTPException(status_code=404, detail=NOT_HERE)
    caller = (await _authorize(request, False)).caller
    if caller.kind != "visitor":
        raise HTTPException(status_code=403, detail=ONLY_VISITORS)
    if not anonymous_shared_runtime() and not caller.agentspec_uid.startswith(
        AT_PREFIX
    ):
        # The runtime a deployment is kept on answers its address only.
        raise HTTPException(status_code=403, detail=OTHER_APPLICATION)
    try:
        agent = agent_of(caller.agentspec_uid)
    except ValueError as wrong:
        raise HTTPException(status_code=403, detail=str(wrong)) from None
    if caller.agentspec_uid.startswith(AT_PREFIX):
        try:
            await ensure_address_agent(caller.agentspec_uid)
        except AddressRefused as refused:
            raise HTTPException(
                status_code=refused.status, detail=refused.reason
            ) from None
    elif anonymous_shared_runtime():
        # An example it keeps, made if it is not (the Operator warms and keeps them).
        try:
            await ensure_example_agent(caller.agentspec_uid)
        except ExampleRefused as refused:
            raise HTTPException(status_code=503, detail=str(refused)) from None
    try:
        app, _ = agent_app(agent)
    except SessionRefused as refused:
        raise _refused(refused) from None
    return {"agent": agent, "app_id": app.id}


async def a_person(request: Request) -> Authorized:
    """A person, or the machine itself: who may configure the runtime."""
    return await _authorize(request, person_only=True)


#: Said to anybody but its owner on what keeps a deployment on this runtime.
NOT_ITS_OWNER = (
    "Only the owner of the deployment an agent here serves keeps it on this runtime."
)


async def its_owner(
    authorized: Authorized, deployments: List[str], bearer: str
) -> None:
    """The owner of every deployment named, or the pod itself; else 403.

    What ai-agents keeps a deployment on a runtime with — its agent served
    over A2A or not, its principal renewed, which agent serves it — answers
    the deployment's owner alone, whose own token, or the key IAM mints of
    them, ai-agents sends (the release gates, decided 14 October
    2026): another person, signed in or not, is refused. The owner is the
    account the deployment's principal is of, as its token held here says
    (`principal.owner_of`); a deployment none is held for is nobody's, and
    refused to everybody but the pod.

    An organization's deployment is its administrators' (decided 14 October
    2026): a person IAM says has the organization's administrator role
    (`principal.administers`, asked with their own token ``bearer``) counts
    as its owner; a member without it is refused. When IAM cannot say, the
    caller is refused (503).
    """
    if authorized.caller.kind == "local":
        return
    from agent_runtimes.agents.principal import (
        MembershipsUnread,
        administers,
        owner_of,
    )

    owners = {owner_of(deployment) for deployment in deployments}
    caller = authorized.caller
    if not caller.uid or len(owners) != 1 or "" in owners:
        raise HTTPException(status_code=403, detail=NOT_ITS_OWNER)
    (owner,) = owners
    if owner == caller.uid:
        return
    # A person (`a_person`): a principal's token is refused before it is here.
    try:
        if await administers(owner, bearer):
            return
    except MembershipsUnread as unread:
        raise HTTPException(
            status_code=503, detail=f"{NOT_ITS_OWNER} {unread}"
        ) from None
    raise HTTPException(status_code=403, detail=NOT_ITS_OWNER)


async def a_caller(request: Request) -> Authorized:
    """Whoever the running agent answers."""
    return await _authorize(request, person_only=False)


def connections_not_started(adapter: Any) -> List[Tuple[str, str]]:
    """The MCP servers an agent reaches that failed to start, with why.

    A server still starting (in the background) is not one of them, nor one
    reached through a Contents session, which has no process.
    """
    from agent_runtimes.mcp.lifecycle import get_mcp_lifecycle_manager

    manager = get_mcp_lifecycle_manager()
    failed = manager.get_failed_servers()
    starting = set(getattr(manager, "_starting_servers", ()))
    not_started: List[Tuple[str, str]] = []
    for selection in getattr(adapter, "_selected_mcp_servers", None) or []:
        server_id = getattr(selection, "id", str(selection))
        if getattr(selection, "origin", None) == "contents":
            continue
        if (
            server_id in starting
            or manager.is_starting(server_id)
            or manager.is_server_running(server_id)
        ):
            continue
        if server_id in failed:
            # A traceback's last line says what went wrong.
            lines = [line.strip() for line in str(failed[server_id]).splitlines()]
            said = [line for line in lines if line] or ["unknown error"]
            not_started.append((server_id, said[-1][:300]))
    return not_started


@router.post("/configure")
async def configure_app(
    http_request: Request,
    body: ConfigureAppRequest,
    authorized: Authorized = Depends(a_person),
) -> Dict[str, Any]:
    """Make the runtime's agent the one the agent runs.

    The plugins its organization has turned off are read from IAM with the
    person's token, and a block of its page from one of them is said in its
    setup notes; ``plugins_off_says`` says where the list came from, or why
    none is off. Its agent keeps to the organization's contexts,
    read when it is made: one that cannot be read refuses it.
    """
    from datalayer_core.utils.urls import DatalayerURLs

    from agent_runtimes.agents.plugins_off import read_plugins_off

    plugins_off = await asyncio.to_thread(
        read_plugins_off,
        body.organization_uid,
        iam_url=DatalayerURLs.from_environment().iam_url,
        token=body.user_token or bearer_of(http_request.headers.get("authorization")),
    )
    try:
        app = load_agent(body.agentspec, plugins_off.plugins)
    except AgentNotRunnable as error:
        raise HTTPException(
            status_code=422, detail={"problems": error.problems}
        ) from None
    if body.visitors or body.visitors_key:
        # Open to visitors: over A2A, with the owner's key for their runs if given.
        from agent_runtimes.agents.a2a import visitors_key_problem

        problem = (
            "visitors is a way of serving it over A2A: set a2a too."
            if not body.a2a
            else "visitors_key is for an agent open to visitors: set visitors."
            if not body.visitors
            else visitors_key_problem(body.visitors_key, app.id)
            if body.visitors_key
            else ""
        )
        if problem:
            raise HTTPException(status_code=422, detail={"problems": [problem]})
    from agent_runtimes.routes.agents import (
        ConfigureFromSpecRequest,
        configure_from_spec_endpoint,
    )

    result = await configure_from_spec_endpoint(
        http_request,
        ConfigureFromSpecRequest(
            agent_spec_id=agent_id_of(app),
            env_vars=body.env_vars,
            user_token=body.user_token,
            jupyter_sandbox=body.jupyter_sandbox,
            mcp_proxy_url=body.mcp_proxy_url,
            agentspec=body.agentspec,
            agentspec_instance=(
                {
                    **(
                        {"organization_uid": body.organization_uid}
                        if body.organization_uid
                        else {}
                    ),
                    **(
                        {"agentspec_uid": body.agentspec_uid}
                        if body.agentspec_uid
                        else {}
                    ),
                }
                or None
            ),
            model=app.model or None,
            # An agent is spoken to over AG-UI — by its page and by the
            # terminal — whatever the runtime started its default agent on.
            transport="ag-ui",
        ),
    )
    # Fail fast: an agent whose connections did not start is not
    # served, and the caller is told which and why (an MCP start is bounded,
    # so this is known before the caller gives up waiting).
    from agent_runtimes.routes.acp import _agents as _acp_agents

    if "default" in _acp_agents:
        # Its connections start in the background, each bounded: an
        # agent is served once they have, or told which did not.
        from agent_runtimes.mcp.lifecycle import (
            MCP_SERVER_START_GRACE,
            background_start_timeout,
            get_mcp_lifecycle_manager,
        )

        await get_mcp_lifecycle_manager().wait_while_starting(
            [
                str(getattr(s, "id", s))
                for s in getattr(
                    _acp_agents["default"][0], "_selected_mcp_servers", None
                )
                or []
            ],
            timeout=background_start_timeout() + MCP_SERVER_START_GRACE + 1,
        )
        not_started = connections_not_started(_acp_agents["default"][0])
        if not_started:
            raise HTTPException(
                status_code=502,
                detail={
                    "problems": [
                        f"{app.name} is not served: its connection {server} "
                        f"did not start ({error})."
                        for server, error in not_started
                    ]
                },
            )
    # Its own plugin, whether or not agent creation registered it already.
    register_app(app)
    _RUNNING["default"] = app.id
    # Served over A2A on its agent as it is now: the agent configured before
    # is not answered for, whichever agent it ran.
    from agent_runtimes.agents.a2a import serve_app_over_a2a, stop_serving_apps

    a2a: Optional[Dict[str, Any]] = None
    if body.a2a:
        from agent_runtimes.routes.a2a import _api_prefix
        from agent_runtimes.routes.acp import _agents

        base = (body.public_url or str(http_request.base_url)).rstrip("/")
        a2a = serve_app_over_a2a(
            app,
            _agents["default"][0],
            f"{base}{_api_prefix}/a2a/agents/{app.id}",
            visitors=body.visitors,
            visitors_key=body.visitors_key,
        )
    else:
        stop_serving_apps()
    return {
        **result,
        "agentspec": {
            "id": app.id,
            "version": app.version,
            "name": app.name,
            "emoji": app.emoji,
        },
        "setup": app.setup,
        # Its voice, so that the page knows it before the first answer.
        "voice": voice_settings(app),
        "plugins_off_says": plugins_off.says,
        **({"a2a": a2a} if a2a else {}),
    }


class ServeOverA2ARequest(BaseModel):
    """What ai-agents sends to serve an always-on deployment's agent over A2A."""

    agent: str = Field(
        ...,
        description=(
            "The agent's agent on this runtime, by its id, as "
            "/api/v1/runtime-agents made it from the deployment (its agent's id)"
        ),
    )
    url: str = Field(
        ...,
        description=(
            "Where its callers reach its A2A route, for its agent card: a kept "
            "deployment's stable address, which ai-agents forwards to this "
            "runtime (A-08), not the runtime's own"
        ),
    )
    visitors: bool = Field(
        False,
        description=(
            "Also open to visitors without an account (R-30), as its "
            "deployment says: their runs only read and are counted"
        ),
    )


@router.put("/a2a")
async def serve_agent_over_a2a(
    body: ServeOverA2ARequest,
    request: Request,
    authorized: Authorized = Depends(a_person),
) -> Dict[str, Any]:
    """Serve the agent an agent extends already made here over A2A.

    What ai-agents asks of the runtime a deployment is kept on,
    once it has made the deployment's agent there: its A2A route, behind its
    gate — keys granted to the route, and visitors when the deployment is
    open to them — with a card that names the deployment's stable address.
    Whatever this runtime served over A2A before is no longer served.
    """
    from agent_runtimes.agents.a2a import serve_app_over_a2a
    from agent_runtimes.agents.plugins import find_app
    from agent_runtimes.agents.principal import deployment_of
    from agent_runtimes.models.models import agentspec_instance_of
    from agent_runtimes.routes.acp import _agents

    await its_owner(
        authorized,
        [deployment_of(agentspec_instance_of(body.agent))],
        bearer_of(request.headers.get("authorization")) or "",
    )
    held = _agents.get(body.agent)
    if held is None:
        raise HTTPException(
            status_code=404,
            detail=f"No agent {body.agent} on this runtime: make it before serving it.",
        )
    app = find_app(body.agent)
    if app is None:
        raise HTTPException(
            status_code=409,
            detail=(
                f"{body.agent} is not the agent an agent extends: only an agent "
                "is served over A2A here."
            ),
        )
    url = body.url.strip()
    if not url.startswith(("https://", "http://")):
        raise HTTPException(
            status_code=422,
            detail="Say where its callers reach it as an http(s) address.",
        )
    served = serve_app_over_a2a(app, held[0], url, visitors=body.visitors)
    return {"success": True, "a2a": served}


@router.delete("/a2a")
async def stop_serving_over_a2a(
    request: Request,
    authorized: Authorized = Depends(a_person),
) -> Dict[str, Any]:
    """Serve nothing over A2A here any more: its deployment no longer is."""
    from agent_runtimes.agents.a2a import served_apps, stop_serving_apps
    from agent_runtimes.agents.principal import deployments_served

    await its_owner(
        authorized,
        deployments_served(),
        bearer_of(request.headers.get("authorization")) or "",
    )

    stopped = served_apps()
    stop_serving_apps()
    return {"success": True, "stopped": stopped}


class PodSecretRequest(BaseModel):
    """What the companion gives any runtime it runs beside, as it starts."""

    pod_secret: str = Field(
        ...,
        description="What the companion holds, and is told by from now on: "
        "in a pod an address proves nothing",
    )


@router.put("/pod-secret")
async def pod_secret(body: PodSecretRequest, request: Request) -> Dict[str, Any]:
    """Keep the secret the runtime's companion is told by from now on.

    Any runtime a companion runs beside: a person's own, which is given no
    proof, as a deployment's (decided 27 November 2026: a call of the loopback
    alone proves nothing, so the companion's own calls need this). Given once,
    by the pod itself, before anything but the platform's images runs in it:
    a call passed on by a proxy, a browser's page, or one that does not send
    the secret already held, is refused; the same secret again is no change. Nobody reads it back.
    See `agent_runtimes.agents.principal.give_pod_secret`.
    """
    from agent_runtimes.agents.callers import (
        from_a_browser,
        headers_of,
        is_forwarded,
    )
    from agent_runtimes.agents.principal import give_pod_secret

    headers = headers_of(request.scope)
    if (
        is_forwarded(headers)
        or from_a_browser(headers)
        or not is_the_pod(
            request.client.host if request.client else None,
            request.headers.get(POD_SECRET_HEADER),
        )
    ):
        raise HTTPException(
            status_code=403,
            detail="Only the runtime's own pod gives it its secret.",
        )
    try:
        give_pod_secret(body.pod_secret)
    except ValueError as refused:
        raise HTTPException(status_code=422, detail=str(refused)) from None
    return {"success": True}


class RuntimeProofRequest(BaseModel):
    """What the companion gives a runtime launched for a deployment."""

    proof: str = Field(..., description="The proof the platform minted at its launch")
    pod_secret: str = Field(
        ...,
        description="What the companion holds, and is told by from now on: "
        "on such a runtime an address proves nothing",
    )
    user_token: Optional[str] = Field(
        default=None,
        description="The token of whoever launched it: what ai-agents answers "
        "the deployment's version to, with the proof",
    )
    version: Optional[int] = Field(
        default=None,
        description="The version its launch names, for a deployment moved to "
        "it; none for the one the deployment runs",
    )


@router.put("/runtime-proof")
async def runtime_proof(body: RuntimeProofRequest, request: Request) -> Dict[str, Any]:
    """Keep the proof that this runtime was launched for a deployment, and read
    from ai-agents what that deployment runs.

    The companion gives it as the runtime is assigned, before anything is
    declared or configured. Only the pod itself may, and nobody reads it back:
    this route answers which deployment it names, not the proof, and `unread`,
    why what it runs was not read, when it was not. See
    `agent_runtimes.agents.principal`.
    """
    from agent_runtimes.agents.principal import (
        give_runtime_proof,
        launched_app,
        read_launched_app,
    )
    from agent_runtimes.routes.agents import _note_launched_app

    if not is_the_pod(
        request.client.host if request.client else None,
        request.headers.get(POD_SECRET_HEADER),
    ):
        raise HTTPException(
            status_code=403,
            detail="Only the runtime's own pod gives it its proof.",
        )
    try:
        deployment = give_runtime_proof(body.proof, body.pod_secret)
    except ValueError as refused:
        raise HTTPException(status_code=422, detail=str(refused)) from None
    unread = await read_launched_app(body.user_token, body.version)
    if unread:
        logger.warning("Launched for deployment %s: %s", deployment, unread)
        return {"success": True, "deployment": deployment, "unread": unread}
    _note_launched_app(*launched_app())
    return {"success": True, "deployment": deployment}


@router.post("/owner-secrets")
async def owner_secrets(request: Request) -> Dict[str, Any]:
    """What the deployment this runtime was launched for declares, of its owner's
    vault: for the companion to give out, in place of the launcher's. Only the pod
    itself is answered; 409 on a runtime launched for none; 502 when ai-agents
    gave none, and nothing is kept here either way. See
    `agent_runtimes.agents.principal.read_owner_secrets`.
    """
    from agent_runtimes.agents.principal import (
        OwnerSecretsUnread,
        kernel_holds_owner_secrets,
        launched_for,
        read_owner_secrets,
    )

    if not is_the_pod(
        request.client.host if request.client else None,
        request.headers.get(POD_SECRET_HEADER),
    ):
        raise HTTPException(
            status_code=403, detail="Only the runtime's own pod reads its secrets."
        )
    if not launched_for():
        raise HTTPException(
            status_code=409, detail="This runtime was launched for no deployment."
        )
    try:
        return {
            "secrets": await read_owner_secrets(),
            "launched_by_owner": kernel_holds_owner_secrets(),
        }
    except OwnerSecretsUnread as unread:
        raise HTTPException(status_code=502, detail=str(unread)) from None


class RenewPrincipalRequest(BaseModel):
    """What ai-agents sends to renew an always-on deployment's principal here."""

    deployment: str = Field(
        ...,
        description="The deployment an agent on this runtime serves, by its uid",
    )


@router.post("/principal")
async def renew_principal(
    body: RenewPrincipalRequest,
    request: Request,
    authorized: Authorized = Depends(a_person),
) -> Dict[str, Any]:
    """Renew the principal's token of a deployment kept here.

    What ai-agents asks of the runtime it keeps a deployment on, before the
    token its agent was made with runs out: asked for again with the key it
    sends — its owner's, minted for this runtime — whatever is held. A
    deployment asked only over A2A otherwise acts for an hour, then calls
    nothing. 404 when no agent here serves it; 502 when ai-agents gave no
    token (what is held is left as it is).
    """
    from agent_runtimes.agents.principal import (
        PrincipalTokenMissing,
        holds_principal_token,
        renew_principal_token,
    )

    deployment = body.deployment.strip()
    bearer = bearer_of(request.headers.get("authorization"))
    await its_owner(authorized, [deployment], bearer or "")
    if not bearer:
        raise HTTPException(
            status_code=401,
            detail="Renewing a principal is asked with its owner's key.",
        )
    if not holds_principal_token(deployment):
        raise HTTPException(
            status_code=404,
            detail=f"No agent on this runtime serves deployment {deployment}.",
        )
    try:
        expires_at = await renew_principal_token(deployment, bearer)
    except PrincipalTokenMissing as missing:
        raise HTTPException(status_code=502, detail=str(missing)) from None
    return {"success": True, "deployment": deployment, "expires_at": expires_at}


@router.get("/agents/{agent}/deployment")
async def agent_deployment(
    agent: str, request: Request, authorized: Authorized = Depends(a_person)
) -> Dict[str, Any]:
    """Which deployment an agent here serves: asked by whoever made it, after the fact.

    What `deployments.create_agent` asks when its `POST /api/v1/runtime-agents` was
    answered — and the answer lost — before it asked again: the runtime then
    serves a deployment and answers that route to nobody from outside
    (`anonymous_shared.OwnRoutesOnly`), so whether its agent is there is read here.
    The deployment's owner alone (`its_owner`); 404 when the agent serves no
    deployment here.
    """
    from agent_runtimes.agents.principal import deployment_of
    from agent_runtimes.models.models import agentspec_instance_of

    instance = agentspec_instance_of(agent) or {}
    deployment = deployment_of(instance)
    await its_owner(
        authorized,
        [deployment] if deployment else [],
        bearer_of(request.headers.get("authorization")) or "",
    )
    if not deployment:
        raise HTTPException(
            status_code=404,
            detail=f"No agent {agent} on this runtime serves a deployment.",
        )
    return {
        "agent": agent,
        "agentspec_uid": str(instance.get("agentspec_uid") or ""),
        "deployment_uid": deployment,
        "version": int(instance.get("version") or 0),
    }


class BuildRequest(BaseModel):
    """An agent's file, to build."""

    file: str = Field("app.py", description="Its name: app.py, with no folder")
    text: str = Field(..., description="Its text, as the Studio's Python tab holds it")


class EjectRequest(BaseModel):
    """An agent's agent spec, to eject into Python."""

    spec: str = Field(..., description="Its agent spec, as YAML")


@router.post("/build")
async def build_file(
    body: BuildRequest, authorized: Authorized = Depends(a_person)
) -> Dict[str, Any]:
    """Build an ``app.py`` in a process of its own: the Studio's *Run*.

    What ``agent specs build`` does, on this runtime: the file is run apart from
    the server, for at most a minute, and its agent spec is answered — what its
    code decides marked at the top — or, 422, why it does not build. Nothing
    is kept here: the Studio keeps the file and its spec as the next draft.
    """
    from agent_runtimes.agents.build import build_apart

    try:
        text = await asyncio.to_thread(build_apart, body.file, body.text)
    except AgentNotRunnable as refused:
        raise HTTPException(
            status_code=422, detail={"problems": refused.problems}
        ) from None
    return {"file": body.file, "spec": text}


@router.post("/eject")
async def eject_spec(
    body: EjectRequest, authorized: Authorized = Depends(a_person)
) -> Dict[str, Any]:
    """Write an agent built by spec as an ``app.py``.

    `agent specs eject` on a spec's text: the ``app.py`` that holds it, ready
    for code, and the spec that file builds — checked to be the same, else
    refused (422) with why. Nothing is kept here: the Studio saves both as the
    agent's next version.
    """
    from agent_runtimes.agents.scaffold import InitRefused, eject_text

    try:
        ejected = await asyncio.to_thread(eject_text, body.spec)
    except InitRefused as refused:
        raise HTTPException(
            status_code=422, detail={"problems": [str(refused)]}
        ) from None
    return {"code": {"file": "app.py", "text": ejected.code}, "spec": ejected.spec}


@router.get("")
async def agentspecs(authorized: Authorized = Depends(a_person)) -> Dict[str, Any]:
    """The agents this runtime knows: the catalogue's, and its own."""
    return {
        "agentspecs": [
            {
                "id": app.id,
                "version": app.version,
                "name": app.name,
                "emoji": app.emoji,
                "kind": app.kind,
            }
            for app in list_apps()
        ]
    }


@router.get("/current")
async def current_app(authorized: Authorized = Depends(a_caller)) -> Dict[str, Any]:
    """Which agent the runtime runs, and the first messages it offers.

    ``suggestions`` are the agent's own: what a host — @Datalayer's Home in
    Slack — suggests asking, each with the words it shows (``summary``,
    its text when unsaid) and the message it sends (``text``).
    """
    app = authorized.app
    if app is None:
        raise no_running_app()
    return {
        "id": app.id,
        "version": app.version,
        "name": app.name,
        "emoji": app.emoji,
        "kind": app.kind,
        "setup": app.setup,
        "voice": voice_settings(app),
        "suggestions": [
            {"summary": suggestion.label, "text": suggestion.text}
            for suggestion in app.suggestions
        ],
    }


@router.post("/decide")
async def decide(
    body: DecideRequest, authorized: Authorized = Depends(a_caller)
) -> Dict[str, Any]:
    """What the agent would do about a tool call, and why — without making it."""
    app = authorized.app
    if app is None:
        raise no_running_app()
    enforced = rules_for(app).decide(body.tool, body.arguments)
    decision = enforced.decision
    return {
        "behaviour": decision.behaviour,
        "tool": decision.tool,
        "classes": list(decision.classes),
        "because": decision.because,
        "rule": decision.rule,
        "sentence": sentence_of(decision),
        "parts": [
            {
                "tool": part.tool,
                "behaviour": part.behaviour,
                "sentence": sentence_of(part),
            }
            for part in enforced.parts
        ],
    }


@router.post("/feedback")
async def feedback(body: FeedbackRequest, request: Request) -> Dict[str, Any]:
    """Keep a person's word on a conversation in the agent's record.

    The agent is the conversation's: the one whose agent recorded it on
    this runtime — a configured runtime's, or an always-on runtime's agent made with
    the agent's code — else the runtime's own.
    """
    recorded = recorder_of(body.session)
    authorized = await _authorize(
        request,
        False,
        recorded.app if recorded is not None else None,
        recorded.agentspec_uid if recorded is not None else "",
    )
    if authorized.caller.kind == "visitor":
        from agent_runtimes.agents.anonymous_shared import NOTHING_KEPT

        raise HTTPException(status_code=409, detail=NOTHING_KEPT)
    if authorized.caller.kind == "embed":
        # An embed's visitor speaks of their own session, and no other.
        from agent_runtimes.agents.sessions import session_of

        live = session_of(body.session)
        if live is None or not live.answers_to(authorized.caller):
            raise HTTPException(
                status_code=404,
                detail=f"No conversation {body.session} is yours here.",
            )
    app = authorized.app
    if app is None:
        raise no_running_app()
    recorder = recorder_of(body.session)
    if recorder is None or recorder.app.id != app.id:
        raise HTTPException(
            status_code=404,
            detail=f"No conversation {body.session} with {app.name} was recorded here.",
        )
    if not recorder.kept("feedback"):
        raise HTTPException(
            status_code=409,
            detail=f"{app.name} keeps no feedback: its record does not name it.",
        )
    caller = authorized.caller
    try:
        entry = await recorder.feedback(
            body.session,
            liked=body.liked,
            comment=body.comment,
            by=caller.uid or caller.kind,
            message=body.message,
        )
    except RecordNotSent as error:
        raise HTTPException(status_code=502, detail=str(error)) from None
    # Its code hears it, once kept: `@app.feedback`.
    from agent_runtimes.agents.sessions import session_of

    live = session_of(body.session)
    heard = False
    if live is not None and live.host is not None and live.session is not None:
        from agent_runtimes.agents.session import Feedback

        payload = entry["payload"]
        heard = await live.host.feedback(
            live.session,
            Feedback(
                liked=body.liked,
                comment=str(payload.get("comment") or ""),
                message=body.message,
                by=str(payload.get("by") or ""),
            ),
        )
    return {"kept": True, "summary": entry["summary"], "heard": heard}


# --- the session API ------------------------------------------------
#
# An agent's sessions over the wire: start, message, action, settings
# change, stop and resume, each streamed as AG-UI events (`text/event-stream`),
# the first a `agent.session` custom event saying what the session is. And an
# agent's agent spoken to over AG-UI as any agent is, each thread a
# session: what the chat of an agent's page sends.


#: The most a turn's provenance takes, serialized.
PROVENANCE_LIMIT_BYTES = 1024


class TurnPlace(BaseModel):
    """Where in the host a turn was asked: a channel (a thread as its parent), or a direct conversation.

    Its id is as long as ai-agents lets a host name one of its users (255): a
    WhatsApp chat is named by the person's business-scoped user id, which
    runs to 131 characters.
    """

    model_config = ConfigDict(extra="forbid")

    kind: str = Field(..., pattern=r"^(channel|direct)$")
    id: str = Field(..., min_length=1, max_length=255)


class TurnProvenance(BaseModel):
    """Where a host's turn comes from:
    the host's kind, the place, its thread and message — other
    people's words arrive marked with where they were said. Kept with the
    turn: a retry naming another provenance is another request (409).
    """

    model_config = ConfigDict(extra="forbid")

    host_kind: str = Field(..., pattern=r"^[a-z][a-z0-9-]{1,31}$")
    place: TurnPlace
    thread: str = Field("", max_length=128)
    message_id: str = Field("", max_length=128)


def _provenance_within_limit(
    value: Optional[TurnProvenance],
) -> Optional[TurnProvenance]:
    if value is not None and len(value.model_dump_json()) > PROVENANCE_LIMIT_BYTES:
        raise ValueError(
            f"A turn's provenance takes at most {PROVENANCE_LIMIT_BYTES} bytes."
        )
    return value


class StartSessionRequest(BaseModel):
    """What a session is started with."""

    agent: str = Field(
        ...,
        min_length=1,
        description="The agent the platform made for the agent on this runtime",
    )
    agentspec_uid: str = Field(
        "", description="Its `app` item, checked against the agent's"
    )
    version: int = Field(
        0, ge=0, description="The version, checked against the agent's"
    )
    deployment_uid: str = Field(
        "",
        description="The deployment it runs as, checked against the agent's; none for a Preview",
    )
    opener: str = Field("", description="The first message, answered at once")
    settings: Dict[str, Any] = Field(default_factory=dict)
    profile: str = Field(
        "", description="The profile it is with (P-20); the first when unsaid"
    )
    session: str = Field("", description="Its uid, when the caller names it")
    woken_by: Dict[str, Any] = Field(
        default_factory=dict, description="What woke it, when nobody opened it (R-14)"
    )
    user_token: str = Field(
        "",
        description=(
            "Embedded, the token the host's server signed naming its user (D-21): "
            "what an agent that says `user: signed` opens its session with"
        ),
    )
    external_event_id: str = Field(
        "",
        max_length=255,
        description=(
            "The host's own id for the turn (a Slack event id): with or without an "
            "`Idempotency-Key`, a retry answers the original session and turn"
        ),
    )
    provenance: Optional[TurnProvenance] = Field(
        None, description="Where a host's turn comes from"
    )

    _provenance = field_validator("provenance")(_provenance_within_limit)


class SessionMessageRequest(BaseModel):
    """A message, or an answer."""

    text: str = Field(..., description="What the person says, or answers")
    external_event_id: str = Field(
        "",
        max_length=255,
        description="The host's own id for the turn: a retry answers the original turn",
    )
    provenance: Optional[TurnProvenance] = Field(
        None, description="Where a host's turn comes from"
    )

    _provenance = field_validator("provenance")(_provenance_within_limit)


class SessionPageRequest(BaseModel):
    """A widget's page run on its inputs."""

    inputs: Dict[str, Any] = Field(
        default_factory=dict, description="Its inputs, by name, as its form holds them"
    )


class SessionSettingsRequest(BaseModel):
    """A settings change."""

    values: Dict[str, Any] = Field(..., description="The settings changed, by id")


class SessionRuleRequest(BaseModel):
    """A rule a person adds to a running session: the Shield's rule shape.

    ``name`` and ``decision`` (``allow``, ``ask``, ``deny``) with what it
    names: ``classes`` (read, write, send, buy, delete, execute), ``kinds``
    (a harness's ACP kinds), ``where`` (inside, outside, any), ``paths``,
    ``commands``, a ``reason``. It may only tighten: one that would permit
    more than the organization's policy is refused in a sentence.
    """

    name: str = Field(..., description="A short name; every sentence quotes it")
    decision: str = Field(..., description="allow, ask or deny")
    classes: List[str] = Field(default_factory=list)
    kinds: List[str] = Field(default_factory=list)
    where: str = Field(default="any")
    paths: List[str] = Field(default_factory=list)
    commands: List[str] = Field(default_factory=list)
    reason: Optional[str] = None


class SessionWindowRequest(BaseModel):
    """A message from the page the agent sits in."""

    data: Any = Field(..., description="What the page posted: anything JSON writes")


class ResumeSessionRequest(BaseModel):
    """What a session is resumed with."""

    agent: str = Field(
        "",
        description="The agent's agent here, for a session this runtime no longer holds",
    )
    user_token: str = Field(
        "",
        description=(
            "For one it no longer holds, the token the host's server signed naming its "
            "user, when its agent takes only that (D-21)"
        ),
    )


#: The most sessions a runtime holds; the oldest idle ones go first.
SESSIONS_HELD = 500


def _refused(refusal: Any) -> HTTPException:
    """A refusal of the session API as an HTTP one."""
    return HTTPException(status_code=refusal.status, detail=refusal.reason)


def _stream(chunks: Any) -> Any:
    """AG-UI events, streamed."""
    from fastapi.responses import StreamingResponse

    return StreamingResponse(
        chunks,
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


async def _acts_as(
    instance: Dict[str, Any], caller: Caller, bearer: str, app: AgentSpec
) -> Dict[str, str]:
    """In whose name a session runs: a deployment's principal, else the person.

    A deployment's caller is let in by its level first
    (`apps.opening`), on every request of the session. Its principal's
    token is asked for again with the caller's token when it runs out, as
    every request of the session may.

    A Preview runs as the person, held to its agent's grants:
    the token its runs carry is theirs, narrowed to the Spaces and the
    companies the agent spec it runs grants, asked for and
    renewed the same way; without one it runs nothing.
    """
    from agent_runtimes.agents.callers import is_host_visitor
    from agent_runtimes.agents.opening import NotLetIn, ensure_may_open
    from agent_runtimes.agents.principal import (
        PrincipalTokenMissing,
        deployment_of,
        ensure_preview_token,
        ensure_principal_token,
        preview_grants,
        principal_uid_of,
    )
    from agent_runtimes.agents.record import session_kind
    from agent_runtimes.agents.sessions import SessionRefused

    deployment = deployment_of(instance)
    if is_host_visitor(caller):
        # A host's visitor: the one deployment their token
        # was issued for, opened to them as to anybody signed out, its
        # principal acting — their turn only reads and asks nobody (the
        # session's `run`), and nothing of it is resumed, cloned or exported.
        if not deployment or deployment != caller.deployment_uid:
            raise HTTPException(
                status_code=403,
                detail="This host token runs a session of the deployment it was issued for, and no other.",
            )
        try:
            await ensure_may_open(deployment, caller, bearer)
        except NotLetIn as refused:
            raise HTTPException(
                status_code=refused.status, detail=refused.reason
            ) from None
        try:
            await ensure_principal_token(deployment, bearer or None)
        except PrincipalTokenMissing as missing:
            raise _refused(SessionRefused(403, str(missing))) from None
        return {
            "kind": "principal",
            "uid": principal_uid_of(deployment),
            "deployment_uid": deployment,
        }
    if caller.kind == "host":
        # A host's person: the one deployment its host
        # token was issued for, opened to them as to anybody, its principal
        # acting — never a Preview, never another deployment.
        if not deployment or deployment != caller.deployment_uid:
            raise HTTPException(
                status_code=403,
                detail="This host token runs a session of the deployment it was issued for, and no other.",
            )
    if caller.kind == "embed":
        # An embed token runs a session of its agent's embedded
        # deployment, as that deployment's principal, and nothing beyond:
        # never a Preview, never in its owner's name.
        from agent_runtimes.agents.callers import SESSION_SCOPE

        if SESSION_SCOPE not in caller.scopes:
            raise HTTPException(
                status_code=403,
                detail="This embed token does not run a session: ask its owner's server for a new one.",
            )
        if not deployment:
            raise HTTPException(
                status_code=403,
                detail="An embed token runs its agent as it is deployed, not a Preview.",
            )
    if caller.kind == "visitor":
        # A visitor nobody knows: their own token calls the models,
        # and no principal acts for them — an agent at its address is
        # opened to them by ai-agents, asked as nobody.
        if deployment:
            try:
                await ensure_may_open(deployment, caller, bearer)
            except NotLetIn as refused:
                raise HTTPException(
                    status_code=refused.status, detail=refused.reason
                ) from None
        return {
            "kind": "visitor",
            "uid": caller.uid,
            **({"deployment_uid": deployment} if deployment else {}),
        }
    if not deployment:
        if (
            caller.kind == "person"
            and session_kind(instance.get("agentspec_uid")) == "runtime-agent"
        ):
            # An agent run as such is no Preview: it runs as the person,
            # with their own token, as their agent always did.
            return {"kind": "person", "uid": caller.uid}
        if caller.kind == "person":
            try:
                await ensure_preview_token(
                    str(instance.get("agentspec_uid") or ""),
                    caller.uid,
                    preview_grants(app),
                    bearer or None,
                )
            except PrincipalTokenMissing as missing:
                raise _refused(SessionRefused(403, str(missing))) from None
        return {"kind": "person", "uid": caller.uid}
    # Who may open it, before its principal acts for them: the token
    # held for the deployment is no reason to let anybody else talk to it.
    try:
        await ensure_may_open(deployment, caller, bearer)
    except NotLetIn as refused:
        raise HTTPException(status_code=refused.status, detail=refused.reason) from None
    try:
        await ensure_principal_token(deployment, bearer or None)
    except PrincipalTokenMissing as missing:
        raise _refused(SessionRefused(403, str(missing))) from None
    return {
        "kind": "principal",
        "uid": principal_uid_of(deployment),
        "deployment_uid": deployment,
    }


def _signed_user(
    app: AgentSpec, instance: Dict[str, Any], token: Any, *, woken: bool = False
) -> Any:
    """The user the host's server signed for a session opening, or a refusal."""
    from agent_runtimes.agents.host_user import UserNotSigned, host_user_of

    if token is not None and not isinstance(token, str):
        raise HTTPException(
            status_code=422, detail="The token naming the user is text."
        )
    try:
        return host_user_of(app, instance, token, woken=woken)
    except UserNotSigned as refused:
        raise HTTPException(status_code=refused.status, detail=refused.reason) from None


#: Why a session of a deployment is not said to be woken by who opens it.
NOT_WOKEN_BY_THEM = (
    "Only a deployment's owner says what woke its session, as the scheduler does "
    "with their key: this session is opened by somebody."
)


async def _woken_by(
    body: StartSessionRequest,
    authorized: Authorized,
    instance: Dict[str, Any],
    bearer: str,
) -> Dict[str, Any]:
    """What woke a session, from who may say so; else 403.

    What it says opens the session without its host's signature, runs
    the handler of the schedule it names and the person's token it names,
    and is what the record shows in place of who opened it. So of a deployment it
    is read from the authority `POST /deployments/{uid}/wake` answers, its owner,
    whose key the scheduler holds. ai-agents refuses anybody else there, and here
    a visitor, a host's person or a second account is refused, not ignored: they
    said something false. A Preview is its owner's already.
    """
    deployment = str(instance.get("deployment_uid") or "")
    if not body.woken_by or not deployment:
        return body.woken_by
    try:
        await its_owner(authorized, [deployment], bearer)
    except HTTPException as refused:
        if refused.status_code != 403:
            raise
        raise HTTPException(status_code=403, detail=NOT_WOKEN_BY_THEM) from None
    return body.woken_by


def _given_in_their_name(
    request: Request,
    woken_by: Dict[str, Any],
    instance: Dict[str, Any],
    bearer: str,
) -> None:
    """A session woken for one person's own source — a message in their
    mailbox — is given that person's token naming the
    agent with its request (`acting.ACTING_TOKEN_HEADER`), minted by
    the scheduler from their grant: held where every run of the session
    finds it, as a person's own session's is (`acting.given`).

    Refused (422), never run with another token in its place: a session
    woken for a person without one, one given to a session not woken for a
    person, a Preview's, and a token not minted for that person from that
    grant, or ended.
    """
    from agent_runtimes.agents.acting import (
        ACTING_TOKEN_HEADER,
        given,
        person_woken_for,
    )

    token = str(request.headers.get(ACTING_TOKEN_HEADER) or "").strip()
    person, grant = person_woken_for(woken_by)
    if not person:
        if token:
            raise HTTPException(
                status_code=422,
                detail=(
                    "A token naming the agent is given only to a session woken for "
                    "the person it names (an event naming `person`): this session is not."
                ),
            )
        return
    deployment = str(instance.get("deployment_uid") or "")
    if not deployment:
        raise HTTPException(
            status_code=422,
            detail="A session woken for a person's own source is a deployment's, not a Preview's.",
        )
    if not token:
        raise HTTPException(
            status_code=422,
            detail=(
                f"The session is woken for the source of {person} and carries no token of theirs "
                "naming the agent: nothing is read in their name."
            ),
        )
    try:
        given(deployment, bearer, token, person=person, grant=grant)
    except ValueError as refused:
        raise HTTPException(status_code=422, detail=str(refused)) from None


def _prune() -> None:
    """Forget the oldest idle sessions beyond what a runtime holds."""
    from agent_runtimes.agents import sessions

    held = sessions._SESSIONS
    idle = [uid for uid, live in held.items() if live.turn == "idle"]
    for uid in idle[: max(0, len(held) - SESSIONS_HELD + 1)]:
        held.pop(uid, None)


def _check_instance(
    body: StartSessionRequest, app: AgentSpec, instance: Dict[str, Any]
) -> None:
    """The session asked for is the one the agent runs: the same deployment, or a Preview."""
    from agent_runtimes.agents.sessions import SessionRefused

    runs = str(instance.get("deployment_uid") or "")
    if body.deployment_uid != runs:
        raise _refused(
            SessionRefused(
                409,
                f"The agent {body.agent} runs {app.name} as deployment {runs}, "
                f"not {body.deployment_uid}."
                if runs and body.deployment_uid
                else f"The agent {body.agent} runs {app.name} as deployment {runs}: "
                "a Preview runs on an agent of its own."
                if runs
                else f"The agent {body.agent} runs a Preview of {app.name}, not "
                f"deployment {body.deployment_uid}.",
            )
        )
    agentspec_uid = str(instance.get("agentspec_uid") or "")
    if body.agentspec_uid and agentspec_uid and body.agentspec_uid != agentspec_uid:
        raise _refused(
            SessionRefused(
                409,
                f"The agent {body.agent} runs {agentspec_uid}, not {body.agentspec_uid}.",
            )
        )
    version = int(instance.get("version") or 0)
    if body.version and version and body.version != version:
        raise _refused(
            SessionRefused(
                409,
                f"The agent {body.agent} runs version {version}, not {body.version}.",
            )
        )


async def _held(uid: str, request: Request) -> Tuple[Any, str]:
    """A session of this runtime its caller may drive, and the caller's token."""
    from agent_runtimes.agents.sessions import session_of
    from agent_runtimes.context.identities import set_request_user_jwt

    live = session_of(uid)
    if live is None:
        raise HTTPException(status_code=404, detail=f"No session {uid} is held here.")
    authorized = await _authorize(
        request, False, live.app, str(live.instance.get("agentspec_uid") or "")
    )
    if not live.answers_to(authorized.caller):
        # Somebody else's is not said to exist.
        raise HTTPException(status_code=404, detail=f"No session {uid} is held here.")
    _reaches(authorized.caller, live.agent_id)
    bearer = bearer_of(request.headers.get("authorization"))
    set_request_user_jwt(bearer or None)
    live.acts_as = await _acts_as(live.instance, authorized.caller, bearer, live.app)
    return live, bearer


#: The header a host names a turn in, to be answered it again on a retry.
IDEMPOTENCY_HEADER = "Idempotency-Key"


def _turn_key(
    caller: Caller, request: Request, external_event_id: str
) -> Optional[str]:
    """What names an external turn for its caller, or None."""
    from agent_runtimes.agents.external_turns import TurnConflict, key_of

    try:
        return key_of(
            caller, request.headers.get(IDEMPOTENCY_HEADER, ""), external_event_id
        )
    except TurnConflict as conflict:
        raise HTTPException(status_code=422, detail=conflict.reason) from None


async def _peek_turn(key: str, asked: Dict[str, Any]) -> Any:
    """The turn a key already names — this process's, or the store's after a
    restart — or None. Nothing is awaited between it and `_external_turn`'s
    claim, so two deliveries of one turn at once make one turn.
    """
    from agent_runtimes.agents.external_turns import TurnConflict, peek, recall

    await recall(key)
    try:
        return peek(key, request=asked)
    except TurnConflict as conflict:
        raise HTTPException(
            status_code=conflict.status, detail=conflict.reason
        ) from None


def _replay(known: Any) -> Any:
    """A retry: the original session and turn, nothing run."""
    from agent_runtimes.agents.external_turns import replayed
    from agent_runtimes.agents.sessions import session_of

    live = session_of(known.session_uid)
    return _stream(replayed(live.session_event() if live else "", known))


async def _external_turn(
    key: str, asked: Dict[str, Any], live: Any, external_event_id: str, run: Any
) -> Any:
    """Run a turn a host named, once: its stream says which turn it is. The
    turn is kept in the store before it runs, and kept again as it ends.
    """
    from agent_runtimes.agents.external_turns import (
        claim,
        keep,
        release,
        tracked,
        turn_event,
    )

    turn, _ = claim(
        key, request=asked, session_uid=live.uid, external_event_id=external_event_id
    )
    try:
        await keep(key, turn)
        chunks = run(live.session_event() + turn_event(turn, replayed=False))
    except BaseException:
        # Refused before it ran: not remembered, so that the host may try again.
        await release(key)
        raise
    return _stream(tracked(key, turn, chunks))


@router.post("/sessions")
async def start_session(body: StartSessionRequest, request: Request) -> Any:
    """Start a session of the agent an agent of this runtime runs."""
    from agent_runtimes.agents.sessions import SessionRefused, new_session, session_app
    from agent_runtimes.context.identities import set_request_user_jwt

    await _visitors_agent(body.agent, request)
    try:
        app, instance = session_app(body.agent)
    except SessionRefused as refused:
        raise _refused(refused) from None
    authorized = await _authorize(
        request, False, app, str(instance.get("agentspec_uid") or "")
    )
    _reaches(authorized.caller, body.agent)
    _check_instance(body, app, instance)
    bearer = bearer_of(request.headers.get("authorization"))
    set_request_user_jwt(bearer or None)
    acts_as = await _acts_as(instance, authorized.caller, bearer, app)
    # What woke it, from who may say so: everything below reads this.
    woken_by = await _woken_by(body, authorized, instance, bearer or "")
    # Woken for one person's own source, it is given their token naming the
    # agent, held where its runs find it.
    _given_in_their_name(request, woken_by, instance, bearer or "")
    # Who its user is, embedded, when it takes only one its host signed.
    user = _signed_user(app, instance, body.user_token, woken=bool(woken_by))
    # A host's retry is answered the original session and turn.
    turn_key = _turn_key(authorized.caller, request, body.external_event_id)
    asked = body.model_dump(exclude={"user_token"})
    if turn_key:
        known = await _peek_turn(turn_key, asked)
        if known is not None:
            return _replay(known)
    _prune()
    try:
        live = new_session(
            agent_id=body.agent,
            app=app,
            instance=instance,
            opened_by=authorized.caller,
            acts_as=acts_as,
            settings=body.settings,
            uid=body.session,
            profile=body.profile,
            user=user,
        )
        if turn_key:
            return await _external_turn(
                turn_key,
                asked,
                live,
                body.external_event_id,
                lambda head: live.open(
                    opener=body.opener.strip(),
                    woken_by=woken_by or None,
                    head=head,
                    bearer=bearer,
                ),
            )
        return _stream(
            live.open(
                opener=body.opener.strip(),
                woken_by=woken_by or None,
                head=live.session_event(),
                bearer=bearer,
            )
        )
    except SessionRefused as refused:
        raise _refused(refused) from None


def _owner_of(caller: Any) -> Dict[str, str]:
    """Who a listing is for: the caller, as the store filters by opener."""
    return {"kind": str(caller.kind), "uid": str(caller.uid or "")}


async def _record_owner(caller: Any, bearer: str) -> Dict[str, str]:
    """Who the record's listing is for. The machine itself with a person's
    token — a runtime on one's own machine keeping its sessions in the
    platform's record — lists that person's: the record lists what a
    person opened, and is asked in their name.
    """
    if caller.kind == "local" and bearer:
        try:
            person = await VERIFIER.verify(bearer, "")
        except CallerRefused as refused:
            raise HTTPException(
                status_code=refused.status, detail=refused.reason
            ) from None
        return _owner_of(person)
    return _owner_of(caller)


async def _store_refused(call: Any) -> Any:
    """A store's answer, its refusal as the route's."""
    from agent_runtimes.agents.session_store import (
        SessionStoreError,
        SessionStoreRefused,
    )
    from agent_runtimes.agents.sessions import SessionRefused

    try:
        return await call
    except SessionStoreRefused as refused:
        raise _refused(SessionRefused(503, str(refused))) from None
    except SessionStoreError as refused:
        raise _refused(SessionRefused(refused.status, refused.reason)) from None


@router.get("/sessions")
async def list_sessions(
    request: Request,
    agent: str = "",
    state: str = "",
    agentspec: str = "",
    q: str = "",
    archived: bool = False,
    after: str = "",
    limit: int = 50,
    held: bool = False,
) -> Dict[str, Any]:
    """The caller's sessions, held by this runtime **and** recorded:
    each with its state, turn phase, whether it is held here, agent, harness,
    turns, title, lineage, where it runs and when it started, and the folder
    (``workspace``) of a harness session from its harness row; newest first,
    paged (``?limit=``, 50 and at most 200; ``?after=<uid>``; ``has_more``),
    filtered (``?agentspec=`` — the agent it is a session of, by its id or uid —, ``?agent=``, ``?state=`` — an unknown word is 422 —,
    ``?q=`` on the title, ``?archived=true`` to include the archived).
    ``?held=true`` lists what this runtime holds alone.

    With no ``?state=``, the sessions that run (``open``) and those that
    can be gone on with (``paused``) are listed; an ended one — not resumed,
    still shown, cloned and exported by its uid — with ``?state=ended``.
    """
    from agent_runtimes.agents import sessions
    from agent_runtimes.agents.record import session_kind
    from agent_runtimes.agents.session_store import active_store
    from agent_runtimes.agents.session_workspace import with_workspaces
    from agent_runtimes.agents.sessions import SessionRefused, check_state
    from agent_runtimes.context.identities import set_request_user_jwt

    try:
        wanted = check_state(state) if state else ""
    except SessionRefused as refused:
        raise _refused(refused) from None
    authorized = await _authorize(request, False)
    # The record is read as the caller: the store takes the bearer from the
    # request's context (found on r1, 21 October 2026: `agent sessions list
    # --cloud` on an always-on runtime answered 401, "none was sent").
    bearer = bearer_of(request.headers.get("authorization")) or ""
    set_request_user_jwt(bearer or None)
    limit = max(1, min(int(limit or 50), 200))
    held_here = [
        live.describe()
        for live in sessions._SESSIONS.values()
        if (not agent or live.agent_spec == agent)
        and (live.state == wanted if wanted else live.state != "ended")
        and (
            not agentspec
            or live.app.id == agentspec
            or str(live.instance.get("agentspec_uid") or "") == agentspec
        )
        and (not q or q.lower() in live.title.lower())
        and (archived or not live.archived)
        and live.answers_to(authorized.caller)
    ]
    if held:
        return {"sessions": await with_workspaces(held_here), "has_more": False}
    store = active_store()
    owner = (
        await _record_owner(authorized.caller, bearer)
        if str(getattr(store, "name", "")) == "record"
        else _owner_of(authorized.caller)
    )
    page = await _store_refused(
        store.list(
            owner,
            agentspec=agentspec,
            after=after,
            limit=limit,
            agent=agent,
            state=wanted,
            query=q,
            archived=archived,
        )
    )
    by_uid = {item["uid"]: item for item in held_here}
    listed: List[Dict[str, Any]] = []
    for recorded in page.sessions:
        if not wanted and recorded.get("state") == "ended":
            # A record older than this rule answers every state.
            continue
        # A session held here is said as the runtime holds it: its turn phase
        # and what it asks are the runtime's, not the record's.
        listed.append(
            by_uid.pop(recorded["uid"], {})
            or {
                **recorded,
                "held": False,
                # The record's own listing names the agent's uid, which
                # says whether the session is an agent's, run as such.
                "kind": session_kind(
                    recorded.get("agentspec_uid")
                    or (recorded.get("instance") or {}).get("agentspec_uid")
                ),
            }
        )
    if not after:
        # Held sessions the record does not list yet (its write in flight): first.
        listed = [*by_uid.values(), *listed]
    # A harness session's row says its folder.
    return {"sessions": await with_workspaces(listed), "has_more": page.has_more}


async def _recorded(uid: str, request: Request) -> Dict[str, Any]:
    """A session this runtime does not hold, from the record, for its owner:
    a stranger's — an organization's admin included — is a 404.
    """
    from agent_runtimes.agents.session_store import active_store
    from agent_runtimes.agents.sessions import opener_may
    from agent_runtimes.context.identities import set_request_user_jwt

    authorized = await _authorize(request, False)
    set_request_user_jwt(bearer_of(request.headers.get("authorization")) or None)
    described = await _store_refused(active_store().get(uid))
    if described is None:
        raise HTTPException(status_code=404, detail=f"No session {uid} is held here.")
    owner = str(described.get("opened_by", {}).get("uid") or "")
    if not opener_may(owner, authorized.caller):
        raise HTTPException(status_code=404, detail=f"No session {uid} is held here.")
    return described


@router.get("/sessions/{uid}")
async def get_session(uid: str, request: Request) -> Dict[str, Any]:
    """What a session is: its agent, in whose name it runs, where it
    stands — held here, or, for its owner, as its record says it.
    """
    from agent_runtimes.agents.sessions import session_of

    if session_of(uid) is not None:
        live, _ = await _held(uid, request)
        described = dict(live.describe())
        # Its harness's row, with the vendor's own session id when the
        # adapter exposes it: what `agent sessions show` prints.
        shield = live._shield()
        if shield is not None and hasattr(shield, "harness_row"):
            described["harness_session"] = await shield.harness_row(uid)
        return described
    return await _recorded(uid, request)


class TitleRequest(BaseModel):
    """A session's title, the person's."""

    title: str = Field("", description="At most 200 characters; empty takes it back")


class ArchivedRequest(BaseModel):
    """Whether a session is hidden from the list."""

    archived: bool


async def _titled_in_record(
    uid: str, request: Request, *, title: Optional[str], archived: Optional[bool]
) -> Dict[str, Any]:
    """A `titled` entry on a session this runtime does not hold, through the store."""
    from agent_runtimes.agents.session_store import active_store

    described = await _recorded(uid, request)
    if described["state"] == "ended" and title is None:
        pass
    new_title = described["title"] if title is None else title
    new_archived = described["archived"] if archived is None else archived
    await _store_refused(
        active_store().append(
            uid,
            [
                {
                    "kind": "titled",
                    "summary": new_title
                    or ("Archived" if new_archived else "Untitled"),
                    "payload": {"title": new_title, "archived": new_archived},
                }
            ],
            agentspec_uid=described["instance"]["agentspec_uid"]
            or described["agentspec"]["id"],
            deployment_uid=described["instance"]["deployment_uid"],
            version=described["instance"]["version"],
            opened_by=described["opened_by"]["uid"],
        )
    )
    return {**described, "title": new_title, "archived": new_archived}


def _app_of(app_id: str) -> Optional[Tuple[AgentSpec, Dict[str, Any]]]:
    """The agent an agent of this runtime runs, by the agent's id or `app` item, with its instance."""
    from agent_runtimes.agents.loading import load_agent
    from agent_runtimes.routes.agents import _agentspecs

    for stored in _agentspecs.values():
        spec = (stored or {}).get("agentspec")
        if not spec:
            continue
        instance = dict((stored or {}).get("agentspec_instance") or {})
        try:
            app = load_agent(spec)
        except Exception:  # nosec B112  # noqa: BLE001 - another agent's spec, not this one's
            continue
        if app.id == app_id or str(instance.get("agentspec_uid") or "") == app_id:
            return app, instance
    return None


async def _source(uid: str, request: Request) -> Tuple[Any, Caller]:
    """A session the caller may clone, export or resume: held here,
    or recorded, for its owner; an embed's visitor refused with
    `NOTHING_KEPT`; a stranger's — an organization's admin included — 404.
    """
    from agent_runtimes.agents.sessions import recorded_session, session_of
    from agent_runtimes.agents.anonymous_shared import NOTHING_KEPT

    if session_of(uid) is not None:
        live, _ = await _held(uid, request)
        if live.opened_by.kind in ("visitor", "embed"):
            raise HTTPException(status_code=404, detail=NOTHING_KEPT)
        return live, live.opened_by
    authorized = await _authorize(request, False)
    if authorized.caller.kind in ("visitor", "embed"):
        raise HTTPException(status_code=404, detail=NOTHING_KEPT)
    described = await _recorded(uid, request)
    found = _app_of(
        str(described["instance"]["agentspec_uid"] or described["agentspec"]["id"])
    )
    if found is None:
        raise HTTPException(
            status_code=409,
            detail=f"Session {uid} is of {described['agentspec']['id']}, which no agent of this runtime runs.",
        )
    app, instance = found
    return recorded_session(uid, described, app, instance), authorized.caller


async def _within_budget(source: Any, operation: str, caller: Caller) -> None:
    """One more ``operation`` of ``caller``'s on ``source`` within the hour's
    budget, or 429 in a sentence naming when it resets — said in
    the source's record first.
    """
    from agent_runtimes.agents.sessions import (
        SessionRefused,
        refused_by_budget,
        spend_budget,
    )

    try:
        spend_budget(operation, caller)
    except SessionRefused as refused:
        await refused_by_budget(source, operation, caller, refused)
        raise _refused(refused) from None


class CloneRequest(BaseModel):
    """Where to cut a clone, and what it runs on."""

    up_to_turn: Optional[int] = Field(
        None, description="The turn to cut at; the last one unsaid"
    )
    agent: Optional[str] = Field(
        None, description="Another agentspec for the clone; the same unsaid"
    )
    title: str = Field("", description="The clone's title; the source's unsaid")


@router.post("/sessions/{uid}/clone", status_code=201)
async def clone_session_route(
    uid: str, body: CloneRequest, request: Request
) -> Dict[str, Any]:
    """Clone a session from a turn: a new session, `paused`, on no
    runtime; the entries up to the turn copied under the new uid; `cloned`
    on both; the same agent unless another is named, the clone then told
    as a swap is; a turn the source lacks is 422.
    """
    from agent_runtimes.agents.sessions import SessionRefused, clone_session

    source, caller = await _source(uid, request)
    await _within_budget(source, "clone", caller)
    try:
        return await clone_session(
            source,
            up_to_turn=body.up_to_turn,
            agent=str(body.agent or ""),
            title=body.title.strip(),
            caller=caller,
        )
    except SessionRefused as refused:
        raise _refused(refused) from None


@router.get("/sessions/{uid}/export")
async def export_session_route(uid: str, request: Request, format: str = "") -> Any:
    """Export a session as a `datalayer-session/1` file: the session
    line first, every entry after it, redacted and counted; the files as
    entries, never bytes; refused 409 when the agent keeps no
    conversations; `exported` in the record with the digest.
    """
    from fastapi.responses import Response

    from agent_runtimes.agents.sessions import SessionRefused, export_session

    source, caller = await _source(uid, request)
    await _within_budget(source, "export", caller)
    try:
        exported, digest = await export_session(source, format_id=format, caller=caller)
    except SessionRefused as refused:
        raise _refused(refused) from None
    return Response(
        content="\n".join(exported.lines) + "\n",
        media_type="application/x-ndjson",
        headers={
            "Content-Disposition": f'attachment; filename="{uid}.session.jsonl"',
            "X-Session-Digest": digest,
            "X-Session-Turns": str(exported.turns),
            "X-Session-Redactions": str(exported.redactions),
        },
    )


async def _read_at_most(request: Request, cap: int) -> bytes:
    """The request's body, read up to ``cap`` bytes and one more: what is
    over the cap is never held, and the one byte over is what refuses it.
    """
    kept = bytearray()
    async for chunk in request.stream():
        need = cap + 1 - len(kept)
        if need <= 0:
            break
        kept.extend(chunk[:need])
        if len(kept) > cap:
            break
    return bytes(kept)


@router.post("/sessions/import", status_code=201)
async def import_session_route(
    request: Request, agent: str = "", format: str = ""
) -> Dict[str, Any]:
    """Import a session file: the file as the body; always a new
    uid, the importer its author, `paused`, lineage `imported_from`; the
    caps, the format's refusals, an agent the runtime lacks (422), an
    agent it lacks (422 unless `?agent=` names one), a different agent
    version said.
    """
    from agentspecs.sessions import MAX_BYTES, within_caps

    from agent_runtimes.agents.sessions import (
        SessionRefused,
        import_session,
        spend_budget,
    )

    authorized = await _authorize(request, False)
    # The hour's budget of imports first: a refused import reads
    # no byte of the file; with no session yet, the refusal is logged by caller.
    try:
        spend_budget("import", authorized.caller)
    except SessionRefused as refused:
        logger.warning(
            "An import by %s:%s was refused: %s",
            authorized.caller.kind,
            authorized.caller.uid,
            refused.reason,
        )
        raise _refused(refused) from None
    # The file is untrusted data: a body that says it is over the cap is
    # refused before a byte is read, and one that does not say is read up to
    # the cap and one byte more — never held whole past it.
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_BYTES:
        raise HTTPException(status_code=413, detail=within_caps(int(declared), 0) or "")
    body = await _read_at_most(request, MAX_BYTES)
    try:
        return await import_session(
            body,
            format_id=format,
            agent=agent,
            caller=authorized.caller,
            app_of=_app_of,
        )
    except SessionRefused as refused:
        raise _refused(refused) from None


class SwapRequest(BaseModel):
    """Which agentspec the session goes on with."""

    agent: str = Field(
        ...,
        description="An agentspec of this runtime: a harness agent or a framework agent",
    )


@router.post("/sessions/{uid}/agent")
async def swap_agent(uid: str, body: SwapRequest, request: Request) -> Dict[str, Any]:
    """Swap the session's agent in place: refused while a turn runs
    or the harness is still loading (409); the current harness's process
    ended, its row kept; the new agent bound through configure-from-spec —
    a harness or a framework agent alike; the conversation carried, the
    sentence of what carries appended to it and read by the new agent with
    its first turn; the session's Rules carried, its *always* answers
    dropped, the organization's policy pulled for the new harness before its
    first turn, fail closed; ``swapped`` in the record.
    """
    from agent_runtimes.adapters.acp_agent import HarnessRefused
    from agent_runtimes.agents.session_carry import carry_policy
    from agent_runtimes.agents.sessions import SessionRefused, rebind, run_hooks
    from agent_runtimes.guardrails.shield_policy import (
        PolicyUnavailable,
        policies_in_force,
    )

    live, bearer = await _held(uid, request)
    try:
        target = live.swap_target(body.agent)
        carried = carry_policy().swap(live, target)
        at_turn = sum(1 for m in live.messages if m.get("role") == "user")
        facts = {
            "from_agent": live.agent_spec,
            "to_agent": target["agent"],
            "from_harness": live.harness,
            "to_harness": target["harness"],
            "at_turn": at_turn,
            "said": carried.said,
            "carried": carried.carried,
            "dropped": carried.dropped,
        }
        await run_hooks("swap", live, facts)
        if target["harness"]:
            # The organization's policy for the new harness, before its first
            # turn: none readable, none served (fail closed).
            try:
                policies_in_force(live.app, token=bearer or None)
            except PolicyUnavailable as unavailable:
                raise SessionRefused(
                    503, f"The harness {target['harness']!r} is refused: {unavailable}."
                ) from None
        try:
            await rebind(live, target["agent"], request)
        except HarnessRefused as refused:
            raise SessionRefused(503, str(refused)) from None
        except HTTPException as refused:
            raise SessionRefused(
                refused.status_code,
                f"Session {uid} was not swapped to {target['agent']}: {refused.detail}",
            ) from None
        answer = live.swapped_to(target, carried)
        # The `swapped` row is on the record when the swap is answered.
        await live.recorder.settled(live.uid)
        return answer
    except SessionRefused as refused:
        raise _refused(refused) from None


@router.put("/sessions/{uid}/title")
async def retitle_session(
    uid: str, body: TitleRequest, request: Request
) -> Dict[str, Any]:
    """Rename a session: at most 200 characters, 422 over it; in the record."""
    from agent_runtimes.agents.sessions import (
        TITLE_LIMIT,
        SessionRefused,
        session_of,
    )

    title = body.title.strip()
    if len(title) > TITLE_LIMIT:
        raise _refused(
            SessionRefused(
                422,
                f"A session's title is at most {TITLE_LIMIT} characters; this one has {len(title)}.",
            )
        )
    if session_of(uid) is not None:
        live, _ = await _held(uid, request)
        try:
            return dict(live.retitle(title))
        except SessionRefused as refused:
            raise _refused(refused) from None
    return await _titled_in_record(uid, request, title=title, archived=None)


@router.put("/sessions/{uid}/archived")
async def archive_session(
    uid: str, body: ArchivedRequest, request: Request
) -> Dict[str, Any]:
    """Archive a session — hidden from the list unless ``?archived=true`` — or bring it back."""
    from agent_runtimes.agents.sessions import session_of

    if session_of(uid) is not None:
        live, _ = await _held(uid, request)
        return dict(live.set_archived(body.archived))
    return await _titled_in_record(uid, request, title=None, archived=body.archived)


@router.get("/sessions/{uid}/messages")
async def session_thread(uid: str, request: Request) -> Dict[str, Any]:
    """What a session's conversation holds, as AG-UI messages: what a page
    that reloaded draws again, for the caller that opened it — an embed's
    visit, with a token renewed for it. A session this runtime
    no longer holds, or somebody else's, is a 404.
    """
    live, _ = await _held(uid, request)
    return {"uid": live.uid, "messages": live.thread()}


@router.post("/sessions/{uid}/messages")
async def session_message(
    uid: str, body: SessionMessageRequest, request: Request
) -> Any:
    """A message: the next turn, or the answer to what the agent asked."""
    from agent_runtimes.agents.sessions import SessionRefused

    live, bearer = await _held(uid, request)
    # Whoever drives it is who opened it (`_held`): their turns, named.
    turn_key = _turn_key(live.opened_by, request, body.external_event_id)
    try:
        if turn_key:
            asked = {"session": uid, **body.model_dump()}
            known = await _peek_turn(turn_key, asked)
            if known is not None:
                return _replay(known)
            return await _external_turn(
                turn_key,
                asked,
                live,
                body.external_event_id,
                lambda head: live.message(body.text, bearer=bearer, head=head),
            )
        return _stream(
            live.message(body.text, bearer=bearer, head=live.session_event())
        )
    except SessionRefused as refused:
        raise _refused(refused) from None


@router.post("/sessions/{uid}/press")
async def session_press(uid: str, request: Request) -> Any:
    """A press of what the session offered, for a client of
    the session API: Reactor's ``UiAction`` — the action, the display that
    offered it (``app`` for what its code declares, `describe`'s
    ``actions``), its token and its typed payload — checked before anything
    runs (403 not offered, 422 an action its code does not declare or a
    payload it does not take), then run as a turn. A page presses up the ui
    socket instead, its run naming the press.
    """
    from pydantic import ValidationError
    from reactor.ui import UiAction, UiActionError

    from agent_runtimes.agents.sessions import SessionRefused

    live, _ = await _held(uid, request)
    try:
        press = UiAction.model_validate(await request.json())
    except (ValueError, ValidationError) as wrong:
        raise HTTPException(
            status_code=422, detail=f"A press is Reactor's UiAction: {wrong}"
        ) from None
    try:
        checked = live.check_press(press)
    except UiActionError as refused:
        raise HTTPException(
            status_code=refused.status_code, detail=str(refused)
        ) from None
    try:
        return _stream(live.pressed(checked, head=live.session_event()))
    except SessionRefused as refused:
        raise _refused(refused) from None


@router.post("/sessions/{uid}/page")
async def session_page(uid: str, body: SessionPageRequest, request: Request) -> Any:
    """A widget's page run on its inputs: checked against its form
    — refused with 422 and the sentence — then its code's ``@app.page``, its
    outputs a ``CUSTOM`` event named ``agent.page``. Not a turn of the
    conversation: nothing is said in it.
    """
    from agent_runtimes.agents.sessions import SessionRefused

    live, _ = await _held(uid, request)
    try:
        return _stream(live.run_page(body.inputs, head=live.session_event()))
    except SessionRefused as refused:
        raise _refused(refused) from None


@router.get("/sessions/{uid}/rules")
async def session_rules_in_force(uid: str, request: Request) -> Dict[str, Any]:
    """What decides this session now: the policies in force,
    strictest first — the organization's from IAM, the agent's, the
    session's — and the rules the person added to it; ``unavailable`` the
    sentence when no policy can be read.
    """
    live, _ = await _held(uid, request)
    return live.rules_in_force()


@router.post("/sessions/{uid}/rules")
async def add_session_rule(
    uid: str, body: SessionRuleRequest, request: Request
) -> Dict[str, Any]:
    """Add or tighten a rule on the running session: in force at once,
    gone with the session, never below the organization's — a rule that
    would permit more is a 422 in a sentence. Answers what is in force now.
    """
    from agent_runtimes.agents.sessions import SessionRefused

    live, _ = await _held(uid, request)
    try:
        return live.add_rule(body.model_dump(exclude_none=True))
    except SessionRefused as refused:
        raise _refused(refused) from None


@router.delete("/sessions/{uid}/rules/{name}")
async def remove_session_rule(uid: str, name: str, request: Request) -> Dict[str, Any]:
    """Take a session rule back. Answers what is in force now."""
    from agent_runtimes.agents.sessions import SessionRefused

    live, _ = await _held(uid, request)
    try:
        return live.remove_rule(name)
    except SessionRefused as refused:
        raise _refused(refused) from None


@router.put("/sessions/{uid}/settings")
async def session_settings(
    uid: str, body: SessionSettingsRequest, request: Request
) -> Any:
    """A settings change: checked against the agent's inputs, then kept."""
    from agent_runtimes.agents.sessions import SessionRefused

    live, _ = await _held(uid, request)
    try:
        return _stream(live.change_settings(body.values, head=live.session_event()))
    except SessionRefused as refused:
        raise _refused(refused) from None


@router.get("/sessions/{uid}/switches")
async def session_switches(uid: str, request: Request) -> Dict[str, Any]:
    """What the conversation switched of its agent's MCP tools and skills.

    Only what it switched: the rest is as the agent has it. Read by whoever
    may drive the session — its visitor, its person — and nobody else.
    Beside them, ``mcp_read_only``: the tools that run without asking unless
    the conversation says they ask (`_switches_answer`).
    """
    live, _ = await _held(uid, request)
    return _switches_answer(live)


def _switches_answer(live: Any) -> Dict[str, Any]:
    """
    A conversation's switches, with the tools that run without asking by default.

    The tools of its agent's running servers (``mcp_read_only``): those the
    catalogue classes read only (`guardrails.read_only_tools`).
    """
    from agent_runtimes.agents import switches

    answer = live.switches.as_dict()
    try:
        answer["mcp_read_only"] = switches.read_only_of(
            switches.offered_of(live.agent_id)
        )
    except switches.SwitchRefused:
        answer["mcp_read_only"] = {}
    return answer


@router.put("/sessions/{uid}/switches")
async def switch_in_session(
    uid: str, body: Dict[str, Any], request: Request
) -> Dict[str, Any]:
    """Switch, for this conversation alone, what its agent's runtime offers.

    ``kind`` is ``server`` (all of a server's tools), ``tool``,
    ``tool_approval``, ``skill``, ``skills`` (several at once),
    ``skill_approval`` or ``codemode``; with ``server``, ``tool``, ``skill``
    or ``skills`` as it names, and ``enabled`` or ``approved``
    (`agent_runtimes.agents.switches`). In force for the conversation's turns
    alone: never the agent's, the deployment's, nor anybody else's
    conversation. What the runtime does not offer — a server not running, a
    tool it does not list, a skill not active, codemode — is a 422 in a
    sentence. Answers the conversation's switches.
    """
    from agent_runtimes.agents import switches

    live, _ = await _held(uid, request)
    try:
        live.switches.switch(body, switches.offered_of(live.agent_id))
    except switches.SwitchRefused as refused:
        raise _refused(refused) from None
    return _switches_answer(live)


@router.post("/sessions/{uid}/window")
async def session_window(uid: str, body: SessionWindowRequest, request: Request) -> Any:
    """A message from the page the agent sits in: its code's
    ``@app.window`` runs on it, streamed — what the code sends back is a
    ``window`` op on the session's ui socket (RU-W).
    """
    from agent_runtimes.agents.sessions import SessionRefused

    live, _ = await _held(uid, request)
    try:
        return _stream(live.window_message(body.data, head=live.session_event()))
    except SessionRefused as refused:
        raise _refused(refused) from None


#: The most sound one turn may send: a minute of 16-bit mono WAV at 48 kHz
#: is 5.8 MB; the speech service hears a minute at most.
AUDIO_TURN_BYTES = 8 * 1024 * 1024

#: What a turn's sound may be, as the speech service hears it.
AUDIO_TYPES = (
    "audio/wav",
    "audio/x-wav",
    "audio/wave",
    "audio/flac",
    "audio/ogg",
    "audio/webm",
)


@router.post("/sessions/{uid}/audio")
async def session_audio(uid: str, request: Request, language: str = "") -> Any:
    """The person spoke: the turn's sound as the body — WAV, FLAC,
    Ogg Opus or WebM, as its ``Content-Type`` says, at most a minute —
    read in the chunks it came in, heard, then the turn, streamed: its code's
    ``@app.audio`` with what was heard, or the words as the person's
    message, marked spoken. ``language`` is what it is said in (BCP 47),
    the one heard when unsaid.
    """
    from agent_runtimes.agents.sessions import SessionRefused

    live, bearer = await _held(uid, request)
    kind = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if kind not in AUDIO_TYPES:
        raise HTTPException(
            status_code=415,
            detail=(
                f"A turn's sound is WAV, FLAC, Ogg Opus or WebM, as its Content-Type "
                f"says, not {kind or 'unsaid'}."
            ),
        )

    # Read whole before the turn streams back: the response's own reading of
    # the connection would compete with the body's.
    chunks: List[bytes] = []
    read = 0
    async for chunk in request.stream():
        read += len(chunk)
        if read > AUDIO_TURN_BYTES:
            raise HTTPException(
                status_code=413,
                detail="A turn is at most a minute of sound: say it in shorter turns.",
            )
        chunks.append(chunk)
    try:
        return _stream(
            live.audio(
                chunks,
                content_type=kind,
                language=language.strip()[:35],
                bearer=bearer,
                head=live.session_event(),
            )
        )
    except SessionRefused as refused:
        raise _refused(refused) from None


@router.post("/sessions/{uid}/interrupt")
async def interrupt_session(uid: str, request: Request) -> Dict[str, Any]:
    """The person spoke over the agent: what runs is
    cancelled, a client reading the turn told (``voice.interrupted``), its
    code's ``@app.interrupted`` run. Unlike Stop, it stays open for what is
    said next.
    """
    from agent_runtimes.agents.sessions import SessionRefused

    live, _ = await _held(uid, request)
    try:
        await live.interrupt()
    except SessionRefused as refused:
        raise _refused(refused) from None
    return dict(live.describe())


@router.post("/agents/{agent}/files")
async def upload_file(agent: str, request: Request) -> Any:
    """A file the page gives a conversation, uploaded before the run that
    names it: Reactor's `UiFilesRoutes` over the sessions'
    `UI_FILES`. Its bytes are the body; the conversation (the thread, which
    the session is or will be) in ``X-Reactor-Scope``, its name in
    ``X-Reactor-File-Name``, its media type in ``Content-Type``, the caller's
    token as for the session's other routes. Answers its ref —
    ``{ref, name, media_type, size, url}``, the url signed and short-lived —
    which the run names (``forwardedProps.agent.files``) or a press answering
    a file carries. Kept for its uploader in that conversation only; at most
    `MAX_FILE_BYTES` (413).
    """
    from reactor.ui.files import UiFilesRoutes, UiFileUnauthorized, UnknownUiFile

    from agent_runtimes.agents import sessions

    async def authenticate(token: str, scope: str) -> Any:
        live = sessions.session_of(scope)
        try:
            if live is None:
                await _visitors_agent(agent, request)
            app, instance = sessions.agent_app(agent)
            authorized = await _authorize(
                request, False, app, str(instance.get("agentspec_uid") or "")
            )
            _reaches(authorized.caller, agent)
        except sessions.SessionRefused as refused:
            raise UnknownUiFile(refused.reason) from None
        except HTTPException as refused:
            if refused.status_code == 401:
                raise UiFileUnauthorized(str(refused.detail)) from None
            raise UnknownUiFile(str(refused.detail)) from None
        if live is not None and (
            live.agent_id != agent or not live.answers_to(authorized.caller)
        ):
            # Somebody else's conversation is not said to exist.
            raise UnknownUiFile(f"No session {scope} of {agent} is held here.")
        if live is not None:
            # Kept for the session's own: read back by the run that names it.
            return sessions.owner_of(live.opened_by)
        return sessions.owner_of(authorized.caller)

    return await UiFilesRoutes(
        sessions.UI_FILES,
        authenticate=authenticate,
        prefix=sessions.FILES_PREFIX,
    ).upload(request)


@router.get("/files/{scope}/{ref}")
async def download_file(scope: str, ref: str, request: Request) -> Any:
    """A file of a conversation by its signed url: its
    bytes, as an attachment, until the url expires (403 after, or for a
    signature that is not this file's; 404 for a file no longer kept).
    """
    from reactor.ui.files import UiFilesRoutes

    from agent_runtimes.agents import sessions

    async def nobody(token: str, scope: str) -> Any:
        raise PermissionError("A download is signed, never authenticated.")

    return await UiFilesRoutes(
        sessions.UI_FILES, authenticate=nobody, prefix=sessions.FILES_PREFIX
    ).download(request, scope, ref)


@router.websocket("/ui")
async def session_ui(websocket: WebSocket) -> None:
    """The ui channel of a session over one WebSocket (RU-W).

    Reactor's `UiSocket` on the sessions' hub: the page says hello with its
    token (as for the session's other routes, never in the URL) and the
    session's uid, receives the session's ``reactor.ui`` ops — what its
    messages show, its steps, its elements, its authors, its window
    messages — numbered, and sends up the presses of what they offered, each
    checked here and kept for the run that names it
    (``forwardedProps.agent.press``). A session not held here, or not the
    caller's, is refused (4403); a token refused, 4401.
    """
    from reactor.ui.ws import (
        CLOSE_FORBIDDEN,
        CLOSE_UNAUTHORIZED,
        UiSocket,
        UiSocketRefused,
    )

    from agent_runtimes.agents import sessions

    async def authenticate(token: str, scope: str) -> Caller:
        live = sessions.session_of(scope)
        if live is None:
            raise UiSocketRefused(CLOSE_FORBIDDEN, f"No session {scope} is held here.")
        try:
            authorized = await _authorize(
                websocket,
                False,
                live.app,
                str(live.instance.get("agentspec_uid") or ""),
                token=token,
            )
            _reaches(authorized.caller, live.agent_id)
        except HTTPException as refused:
            raise UiSocketRefused(
                CLOSE_UNAUTHORIZED if refused.status_code == 401 else CLOSE_FORBIDDEN,
                str(refused.detail),
            ) from None
        if not live.answers_to(authorized.caller):
            # Somebody else's is not said to exist.
            raise UiSocketRefused(CLOSE_FORBIDDEN, f"No session {scope} is held here.")
        return authorized.caller

    def on_action(caller: Caller, scope: str, press: Any) -> Dict[str, str]:
        from reactor.ui import UnknownUiAction

        live = sessions.session_of(scope)
        if live is None:
            raise UnknownUiAction(f"Session {scope} is no longer held here.")
        return live.press_up(caller, press)

    await UiSocket(
        sessions.UI_HUB, authenticate=authenticate, on_action=on_action
    ).endpoint(websocket)


@router.post("/sessions/{uid}/stop")
async def stop_session(uid: str, request: Request) -> Dict[str, Any]:
    """Stop a session: what runs is cancelled; it is ``paused`` until resumed,
    and what its conversation holds is given to its agent's memory first,
    when it has one (``remembered``). A paused one answers 409.
    """
    from agent_runtimes.agents.sessions import SessionRefused

    live, _ = await _held(uid, request)
    try:
        await live.stop()
    except SessionRefused as refused:
        raise _refused(refused) from None
    # On the record before it is answered: whoever paused it may stop the
    # runtime at once, and a listing from the record says the truth.
    await live.recorder.settled(live.uid)
    # What its agent's memory was given first, when it has one.
    return {**live.describe(), "remembered": dict(live.remembered)}


@router.post("/sessions/{uid}/end")
async def end_session(uid: str, request: Request) -> Dict[str, Any]:
    """End a session: what runs is cancelled, a Python agent's ``end`` runs,
    and the runtime no longer holds it. Its record stays, ``ended``.
    """
    from agent_runtimes.agents.sessions import SessionRefused

    live, _ = await _held(uid, request)
    try:
        await live.end()
    except SessionRefused as refused:
        raise _refused(refused) from None
    return dict(live.describe())


@router.delete("/sessions/{uid}")
async def delete_session(uid: str, request: Request) -> Dict[str, Any]:
    """Delete a session for good, where the session store keeps it: its
    folder on this machine, or its opener's record on Datalayer. Only its
    opener's; anybody else's is a 404. One this runtime holds open is
    refused (409): pause or end it first. A paused one it holds is let go.
    """
    from agent_runtimes.agents import sessions
    from agent_runtimes.agents.session_store import active_store
    from agent_runtimes.context.identities import set_request_user_jwt

    held = sessions.session_of(uid) is not None
    if held:
        live, _ = await _held(uid, request)
        if live.state == "open":
            raise HTTPException(
                status_code=409,
                detail=f"Session {uid} is open: pause it or end it first, then delete it.",
            )
    else:
        await _recorded(uid, request)
    set_request_user_jwt(bearer_of(request.headers.get("authorization")) or None)
    store = active_store()
    if not hasattr(store, "remove"):
        raise HTTPException(
            status_code=501,
            detail=f"The session store {getattr(store, 'name', '?')!r} does not delete a session.",
        )
    if not await _store_refused(store.remove(uid)) and not held:
        raise HTTPException(status_code=404, detail=f"No session {uid} is kept.")
    sessions._SESSIONS.pop(uid, None)
    return {"uid": uid, "deleted": True}


@router.post("/sessions/logout")
async def logout_sessions(request: Request) -> Dict[str, Any]:
    """The caller signed out: each of their sessions here runs its ``logout``,
    then ends.
    """
    from agent_runtimes.agents import sessions

    authorized = await _authorize(request, False)
    ended: List[str] = []
    for live in list(sessions._SESSIONS.values()):
        if live.answers_to(authorized.caller):
            await live.logout()
            ended.append(live.uid)
    return {"ended": ended}


@router.post("/sessions/{uid}/resume")
async def resume_session(uid: str, body: ResumeSessionRequest, request: Request) -> Any:
    """Resume a paused session — or, from its record, one this runtime no
    longer holds. An ended session is not resumed: 409, naming clone.
    """
    from agent_runtimes.agents.sessions import (
        SessionRefused,
        apply_rules,
        new_session,
        opener_may,
        rebuilt_from_record,
        session_app,
        session_of,
    )
    from agent_runtimes.context.identities import set_request_user_jwt

    try:
        if session_of(uid) is not None:
            live, _ = await _held(uid, request)
            return _stream(live.resume(head=live.session_event()))
        if not body.agent:
            raise SessionRefused(
                404,
                f"No session {uid} is held here: say which agent runs its agent, "
                "and it is resumed from its record.",
            )
        app, instance = session_app(body.agent)
        authorized = await _authorize(
            request, False, app, str(instance.get("agentspec_uid") or "")
        )
        if authorized.caller.kind == "visitor":
            from agent_runtimes.agents.anonymous_shared import NOTHING_KEPT

            raise SessionRefused(404, NOTHING_KEPT)
        if authorized.caller.kind == "embed":
            # Its record names nobody who opened it: nobody can say
            # it is theirs to go on with.
            raise SessionRefused(
                404,
                "An embedded session is resumed only while this runtime holds it.",
            )
        bearer = bearer_of(request.headers.get("authorization"))
        set_request_user_jwt(bearer or None)
        acts_as = await _acts_as(instance, authorized.caller, bearer, app)
        # Opened again: its user signed again, when its agent takes only that.
        user = _signed_user(app, instance, body.user_token)
        # The whole conversation: turns, tool rows and displays,
        # files, the session's Rules, its title and lineage.
        rebuilt = await rebuilt_from_record(uid, app, instance, bearer)
        if not opener_may(rebuilt.opened_by, authorized.caller):
            # The opener's alone, as a clone or an export is: a stranger — the
            # agent's owner, who reads its record, included — is not
            # told the session exists.
            raise SessionRefused(404, f"No session {uid} is held here.")
        _prune()
        live = new_session(
            agent_id=body.agent,
            app=app,
            instance=instance,
            opened_by=authorized.caller,
            acts_as=acts_as,
            uid=uid,
            messages=rebuilt.messages,
            files=rebuilt.files,
            resumed=True,
            user=user,
            title=rebuilt.title,
            archived=rebuilt.archived,
            lineage=rebuilt.lineage,
        )
        apply_rules(live, rebuilt.rules)
        live.remembered_turns = rebuilt.remembered
        return _stream(live.resume(head=live.session_event()))
    except SessionRefused as refused:
        raise _refused(refused) from None


#: The most sound a turn sends to keep, as base64 (a minute).
SAID_SOUND_BASE64 = AUDIO_TURN_BYTES * 4 // 3 + 4


def _said_sound(forwarded: Any) -> Optional[Tuple[bytes, str, float, str]]:
    """The sound a spoken message carries to be kept —
    ``forwardedProps.voice.sound``: ``{data: <base64>, type, seconds}`` —
    taken out of the run: ``(sound, content_type, seconds, language)``, or
    ``None`` when there is none or it is not a sound a turn may keep.
    """
    import base64
    import binascii

    voice = forwarded.get("voice") if isinstance(forwarded, dict) else None
    if not isinstance(voice, dict):
        return None
    sound = voice.pop("sound", None)
    if not isinstance(sound, dict):
        return None
    data = sound.get("data")
    kind = str(sound.get("type") or "").split(";")[0].strip().lower()
    if not isinstance(data, str) or kind not in AUDIO_TYPES:
        return None
    if len(data) > SAID_SOUND_BASE64:
        return None
    try:
        raw = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        return None
    try:
        seconds = float(sound.get("seconds") or 0.0)
    except (TypeError, ValueError):
        seconds = 0.0
    return raw, kind, seconds, str(voice.get("language") or "")


@router.get("/agents/{agent}/equipment")
async def agent_equipment(agent: str, request: Request) -> Dict[str, Any]:
    """What the agent an agent extends is equipped with: its MCP servers and skills, each with its state.

    What the composer of an agent's page lists (the user, 18 November
    2026: "those selectors should indicate all the available (enabled or
    disabled)"): every MCP server and skill its agent declares — started,
    failed, left out, not activated — with why one is off, by the names of
    the variables it needs and never by a value
    (:mod:`agent_runtimes.agents.equipment`). Read by whoever may talk to the
    agent, a visitor at a public one included; it only reads, and
    gives nobody a way to switch anything. The models it may run on are the
    chat's own read (``GET /api/v1/configure/models``).
    """
    from agent_runtimes.agents.equipment import equipment_of_agent
    from agent_runtimes.agents.sessions import SessionRefused, session_app

    try:
        app, instance = session_app(agent)
    except SessionRefused as refused:
        raise _refused(refused) from None
    authorized = await _authorize(
        request, False, app, str(instance.get("agentspec_uid") or "")
    )
    _reaches(authorized.caller, agent)
    said = equipment_of_agent(agent)
    if said is None:
        raise HTTPException(
            status_code=404, detail=f"No agent {agent} runs on this runtime."
        )
    return said


@router.post("/agents/{agent}/ag-ui/")
async def session_agui(agent: str, request: Request) -> Any:
    """An agent's agent over AG-UI, each thread a session of it.

    What the chat of an agent's page sends: an AG-UI run whose thread
    is the session — opened at its first run — and whose
    ``forwardedProps.agent`` carries what the page did besides the message
    (its settings, the files given, a press checked on the ui socket).
    """
    from agent_runtimes.agents.sessions import (
        SessionRefused,
        new_session,
        session_app,
        session_of,
    )
    from agent_runtimes.context.identities import set_request_user_jwt

    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(status_code=422, detail="An AG-UI run is JSON.") from None
    if not isinstance(body, dict):
        raise HTTPException(status_code=422, detail="An AG-UI run is a JSON object.")
    # A run names its thread and itself in either spelling AG-UI clients
    # send (`threadId` or `thread_id`): read as one, so a client's thread
    # is its session whichever it writes.
    for camel, snake in (("threadId", "thread_id"), ("runId", "run_id")):
        if not body.get(camel) and body.get(snake):
            body[camel] = body.pop(snake)
    if session_of(str(body.get("threadId") or "")) is None:
        await _visitors_agent(agent, request)
    try:
        app, instance = session_app(agent)
    except SessionRefused as refused:
        raise _refused(refused) from None
    authorized = await _authorize(
        request, False, app, str(instance.get("agentspec_uid") or "")
    )
    _reaches(authorized.caller, agent)
    bearer = bearer_of(request.headers.get("authorization"))
    set_request_user_jwt(bearer or None)
    thread = str(body.get("threadId") or "")
    forwarded = body.get("forwardedProps")
    agent_props = forwarded.get("agent") if isinstance(forwarded, dict) else None
    # What they said as sound, sent to be kept with their consent:
    # taken out before anything else reads the run, never given to a model.
    said = _said_sound(forwarded)
    # A message the person said: its transcript is the message, and the
    # record keeps it marked spoken.
    hear(spoken_of(forwarded.get("voice")) if isinstance(forwarded, dict) else None)
    try:
        live = session_of(thread)
        if live is None:
            acts_as = await _acts_as(instance, authorized.caller, bearer, app)
            # Who its user is, embedded, when it takes only one its host
            # signed: verified as the session opens.
            user = _signed_user(
                app,
                instance,
                agent_props.get("user_token")
                if isinstance(agent_props, dict)
                else None,
            )
            _prune()
            live = new_session(
                agent_id=agent,
                app=app,
                instance=instance,
                opened_by=authorized.caller,
                acts_as=acts_as,
                uid=thread,
                user=user,
            )
        elif live.agent_id != agent or not live.answers_to(authorized.caller):
            raise SessionRefused(404, f"No session {thread} of {agent} is held here.")
        else:
            live.acts_as = await _acts_as(instance, authorized.caller, bearer, app)
        streamed = live.run_agui(body, agent_props=agent_props or {}, bearer=bearer)
        if said is not None and authorized.caller.kind == "person":
            live.keep_said_later(*said)
        return _stream(streamed)
    except SessionRefused as refused:
        raise _refused(refused) from None


# --- What an agent remembers --------------------------


async def _whose(request: Request) -> str:
    """Whose memories the caller reaches: their own — the owner's, or a visitor's.

    An agent's memories are kept per person and agent
    (`agent_runtimes.agents.memory`): each person reads, corrects and
    forgets what it remembers of them — its owner for its Preview and its
    deployments alike, a visitor at its address what it remembers of the
    visitor — and nobody else's. The machine itself is the owner.
    """
    from agent_runtimes.memory.identity import resolve_memory_identity

    authorized = await _authorize(request, person_only=True, for_app=None)
    caller = authorized.caller
    identity = resolve_memory_identity()
    if caller.kind == "local" or (caller.uid and caller.uid == identity.user_uid):
        return identity.user_id
    if caller.kind == "person" and caller.uid:
        return caller.uid
    raise HTTPException(
        status_code=403,
        detail="What an agent remembers is kept for each person who is signed in.",
    )


def _memory_of(app: str, user_id: str) -> Any:
    """What an agent remembers of a person, or a refusal."""
    from agent_runtimes.agents.memory import MemoryNotKept, app_memory, key_of

    try:
        return app_memory(key_of(app), user_id)
    except ValueError as refused:
        raise HTTPException(status_code=422, detail=str(refused)) from None
    except MemoryNotKept as missing:
        raise HTTPException(status_code=503, detail=str(missing)) from None


def _remembered(entry: Dict[str, Any]) -> Dict[str, Any]:
    """One memory as an agent's page shows it: what, and when it was learned."""
    return {
        "id": entry["id"],
        "memory": entry["content"],
        "created_at": entry["created_at"],
        "updated_at": entry["updated_at"],
        "corrected_by": entry["metadata"].get("corrected_by"),
        "corrected_at": entry["metadata"].get("corrected_at"),
    }


@router.get("/memories/{app}", dependencies=_NO_STRANGERS_PAGE)
async def app_memories(
    app: str, request: Request, limit: int = Query(500, ge=1, le=1000)
) -> Dict[str, Any]:
    """What an agent remembers of the caller, newest first.

    ``app`` is its uid — the `app` item it is kept as — or, for an
    agent run from its file, its id.
    """
    memory = _memory_of(app, await _whose(request))
    listed = await memory.list_all(limit=limit)
    return {
        "app": app,
        "count": len(listed),
        "memories": [_remembered(entry) for entry in listed],
    }


@router.delete("/memories/{app}/{memory_id}", dependencies=_NO_STRANGERS_PAGE)
async def forget_memory(app: str, memory_id: str, request: Request) -> Dict[str, Any]:
    """Forget one thing an agent remembers of the caller; somebody else's is not found."""
    if not await _memory_of(app, await _whose(request)).forget(memory_id):
        raise HTTPException(
            status_code=404, detail=f"{app} remembers nothing as {memory_id}."
        )
    return {"forgotten": 1}


#: The longest correction kept, in characters — as the runtimes service keeps it.
CORRECTION_LIMIT = 2000


class Correction(BaseModel):
    """What a memory should say instead."""

    memory: str


@router.patch("/memories/{app}/{memory_id}", dependencies=_NO_STRANGERS_PAGE)
async def correct_memory(
    app: str, memory_id: str, correction: Correction, request: Request
) -> Dict[str, Any]:
    """Correct one thing an agent remembers, in place.

    Its words change — mem0 embeds them again — and the correction is kept
    with who made it and when. Somebody else's is not found.
    """
    whose = await _whose(request)
    words = " ".join(correction.memory.split())
    if not words:
        raise HTTPException(
            status_code=422,
            detail="A correction says what it should remember: it is empty.",
        )
    if len(words) > CORRECTION_LIMIT:
        raise HTTPException(
            status_code=422,
            detail=f"A correction is at most {CORRECTION_LIMIT} characters, not {len(words)}.",
        )
    memory = _memory_of(app, whose)
    corrected = await memory.correct(memory_id, words, corrected_by=whose)
    if corrected is None:
        raise HTTPException(
            status_code=404, detail=f"{app} remembers nothing as {memory_id}."
        )
    return {"corrected": 1, "memory": _remembered(corrected)}


@router.delete("/memories/{app}", dependencies=_NO_STRANGERS_PAGE)
async def forget_everything(
    app: str, request: Request, count: int = Query(..., ge=0)
) -> Dict[str, Any]:
    """Forget everything an agent remembers — no more than ``count``.

    ``count`` is what the caller was shown and confirmed: when it remembers
    more now, nothing is forgotten (409).
    """
    memory = _memory_of(app, await _whose(request))
    if len(await memory.list_all(limit=count + 1)) > count:
        raise HTTPException(
            status_code=409,
            detail=f"It remembers more than the {count} you confirmed now. "
            "Nothing was forgotten.",
        )
    return {"forgotten": await memory.forget_all()}
