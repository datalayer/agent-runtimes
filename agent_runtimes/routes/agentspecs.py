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
and `DELETE` serves nothing any more.

Every route checks who is calling before anything else
(`agent_runtimes.agents.callers`): a person for `configure`; for the
others, a person or an embed token for the agent — and a browser only
from the origins its deployment allows. A call from the machine itself needs
no token. A visitor without an account is answered only by the runtime that
serves the deployment at the address their token names
(`agent_runtimes.agents.visitors`): the agent they talk to there, `at-<slug>`,
is held from their first verified call — no route makes it — and
`GET /api/v1/agents/current` says it to their page.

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
import json
import logging
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple, cast

from fastapi import APIRouter, Depends, HTTPException, Query, Request, WebSocket
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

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
from agent_runtimes.agents.record import COMMENT_LIMIT, recorder_of
from agent_runtimes.guardrails.credentials import cut
from agent_runtimes.routes.mcp_apps import AppResourceRead, AppToolCall, relayed
from agent_runtimes.sessions.asked import (
    ANOTHER_DEPLOYMENT,
    ASKER,
    NOT_A_QUESTION,
    let_in,
)
from agent_runtimes.sessions.shared import SHARED_TO_READ
from agent_runtimes.types import AgentSpec
from agent_runtimes.voice import hear, spoken_of, voice_settings

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/agents", tags=["specs"])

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

    agentspec: Dict[str, Any] = Field(
        ..., description="The agent spec, as its file holds it"
    )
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
            "The organization it runs as: the plugins it has turned off are read "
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
    session: str = "",
    nonce: str = "",
) -> Authorized:
    """Who is calling, or an HTTP refusal that says why.

    For the agent the runtime runs, or the one ``for_app`` names — the
    agent of an agent a session is opened on. An embed
    token is checked against ``agentspec_uid``, the agent as the platform
    knows it, when the session's instance names it; its spec's id otherwise.

    ``request`` is a request or a WebSocket (their headers and client); a
    WebSocket's credential is ``token``, from its first frame, never a header
    or the URL (RU-W).

    An attached agent's token is checked here and nowhere else
    (`_attached_presented`): with its proof, for the session at ``session``
    (the address of the session the route is of, ``""`` on a route of no
    session), over ``nonce`` on a socket. ai-agents is asked nothing.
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
    authorization = request.headers.get("authorization") if token is None else None
    if (authorization or "")[:5].lower() == "dpop " or (token and "~" in token):
        attached_agent = await _attached_presented(
            request, authorization, token, session, nonce
        )
        return Authorized(attached_agent, app)
    if token is None:
        token = bearer_of(authorization)
    if token and is_the_runtimes_own(token):
        # The platform calling with the runtime's own token (the Operator
        # pausing or resuming it, the companion), or the runtime itself: the
        # machine, which reaches every session of the runtime.
        return Authorized(LOCAL, app)
    if not token:
        raise HTTPException(
            status_code=401,
            detail="Who is calling is not said: send a token.",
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
    if caller.kind == ASKER:
        # A person's question through a client of theirs: that person, on the
        # three routes a question uses (`sessions.asked`).
        asked_for = let_in(
            caller, str(getattr(request, "method", "") or ""), request.url.path
        )
        if asked_for is None:
            raise HTTPException(status_code=403, detail=NOT_A_QUESTION)
        caller = asked_for
    if caller.kind == "channel":
        # A channel's token posts messages in the session that declared its
        # place, and reaches no other route (`sessions.channels`).
        from agent_runtimes.sessions.channels import NOT_ITS_SESSION, reaches

        if not reaches(
            caller, str(getattr(request, "method", "") or ""), request.url.path
        ):
            raise HTTPException(status_code=403, detail=NOT_ITS_SESSION)
    if caller.kind == "attached":
        # An attached agent reads and posts in the session it was invited
        # to, and reaches no other route (`sessions.attached`).
        from agent_runtimes.sessions import attached

        if not attached.reaches(
            caller, str(getattr(request, "method", "") or ""), request.url.path
        ):
            raise HTTPException(status_code=403, detail=attached.NOT_ITS_SESSION)
    if caller.kind == "embed":
        # The page an embed's visitor is on, said to ai-agents when it is
        # asked whether to open the session and for its principal.
        from agent_runtimes.agents.opening import PAGE_ORIGIN

        PAGE_ORIGIN.set(origin or "")
    await _address_held(caller)
    return Authorized(caller, app)


async def _attached_presented(
    request: Any,
    authorization: Optional[str],
    credential: Optional[str],
    session: str,
    nonce: str,
) -> Caller:
    """The attached agent a request or a socket's hello presents, verified
    here: its token against ai-agents' published keys, for the one session,
    and its proof by the machine key the token is bound to, for this method
    and this route, or over the nonce this runtime sent on the socket
    (`agent_teams.mentions.presented`). Nobody is asked: the keys are held by
    the process.

    Raises
    ------
    HTTPException
        Every refusal, in a sentence: 401 for a token or a proof refused,
        403 for another session's or another route, 503 with no keys to read.
    """
    from agent_teams.mentions import presented

    from agent_runtimes.sessions import attached

    try:
        if credential is not None:
            token, _ = await presented.hello(credential, nonce=nonce, session=session)
        elif not session:
            raise presented.PresentedRefused(403, attached.NOT_ITS_SESSION, "route")
        else:
            token = await presented.http(
                authorization,
                request.headers.get(presented.PROOF_HEADER),
                method=str(request.method),
                path=request.url.path,
                session=session,
            )
    except presented.PresentedRefused as refused:
        raise HTTPException(
            status_code=refused.status,
            detail=refused.sentence,
            headers={"WWW-Authenticate": "DPoP"} if refused.status == 401 else None,
        ) from None
    caller = Caller(**attached.attached_caller(token))
    if not attached.reaches(
        caller, str(getattr(request, "method", "") or ""), request.url.path
    ):
        raise HTTPException(status_code=403, detail=attached.NOT_ITS_SESSION)
    why = attached.ended(caller)
    if why:
        # Taken out since its token was signed: said as a token refused.
        raise HTTPException(status_code=403, detail=why)
    return caller


async def _address_held(caller: Caller, *, fresh: bool = False) -> str:
    """For a visitor without an account, the agent they talk to here, held
    before anything answers them: ``at-<slug>``, on the runtime that serves the
    deployment at the address their token names, while ai-agents says a visitor
    may talk to it (`visitors.ensure_address_agent`). Refused, in a sentence,
    for any other address and on any other runtime. ``""`` for everybody else.

    The one place a visitor's agent comes to be: in the check of who is
    calling, never by a route of its own. Nothing is started for a visitor —
    the runtime runs because its owner keeps it running.
    """
    from agent_runtimes.agents.callers import is_host_visitor

    if caller.kind != "visitor" or is_host_visitor(caller):
        return ""
    from agent_runtimes.agents.principal import a_deployment_is_served
    from agent_runtimes.agents.visitors import (
        AT_PREFIX,
        NOT_HERE,
        OTHER_AGENT,
        AddressRefused,
        ensure_address_agent,
    )

    if not a_deployment_is_served():
        raise HTTPException(status_code=403, detail=NOT_HERE)
    if not caller.agentspec_uid.startswith(AT_PREFIX):
        # A token for anything but an address: no runtime answers it.
        raise HTTPException(status_code=403, detail=OTHER_AGENT)
    try:
        return await ensure_address_agent(caller.agentspec_uid, fresh=fresh)
    except ValueError:
        raise HTTPException(status_code=403, detail=OTHER_AGENT) from None
    except AddressRefused as refused:
        raise HTTPException(status_code=refused.status, detail=refused.reason) from None


def _reaches(caller: Caller, agent: str) -> None:
    """A visitor's token reaches the one agent it names, and no other."""
    from agent_runtimes.agents.callers import is_host_visitor

    if caller.kind != "visitor" or is_host_visitor(caller):
        # A host's visitor reaches its one deployment: `_acts_as` holds it there.
        return
    from agent_runtimes.agents.visitors import (
        OTHER_AGENT,
        agent_of,
    )

    try:
        named = agent_of(caller.agentspec_uid) if caller.agentspec_uid else ""
    except ValueError:
        named = ""
    if named != agent:
        raise HTTPException(status_code=403, detail=OTHER_AGENT)


async def _visitors_agent(agent: str, request: Request) -> None:
    """Before a visitor's new session is opened on ``agent``: their address is
    asked of ai-agents again, now (`_address_held`, fresh), and their token
    reaches that agent and no other. Nothing for anybody else.
    """
    from agent_runtimes.agents.callers import is_host_visitor
    from agent_runtimes.agents.principal import a_deployment_is_served

    if not a_deployment_is_served():
        return
    caller = (await _authorize(request, False)).caller
    if caller.kind != "visitor" or is_host_visitor(caller):
        return
    await _address_held(caller, fresh=True)
    _reaches(caller, agent)


async def a_person(request: Request) -> Authorized:
    """A person, or the machine itself: any account the platform accepts."""
    return await _authorize(request, person_only=True)


#: Said to a person who is not the runtime's owner, on what only its owner does.
NOT_THE_RUNTIMES_OWNER = (
    "Only the owner of this runtime configures its agent, or builds and ejects "
    "an agent's code on it."
)

#: How a call proves the runtime is its caller's, for what only its owner does:
#: the owner's own Datalayer token, the pod's companion, the runtime itself
#: (`callers.Proof.kind`).
_OWNERS_PROOFS = frozenset({"owner", "pod", "runtime-token"})


async def the_runtimes_owner(request: Request) -> Authorized:
    """The runtime's owner, or the machine itself: who configures its agent and
    runs an agent's code on it.

    Any person the platform accepts is not enough: configuring the agent
    reaches the runtime's sandbox and credentials, and building runs code in
    the runtime's own process. A person's token proves the runtime is theirs
    as the lock reads it (`callers.proves_the_runtime`); 403 for anybody else.
    """
    from agent_runtimes.agents.callers import proves_the_runtime

    authorized = await _authorize(request, person_only=True)
    if authorized.caller.kind == "local":
        return authorized
    proof = await proves_the_runtime(request.scope)
    if not (proof.sufficient and proof.kind in _OWNERS_PROOFS):
        raise HTTPException(status_code=403, detail=NOT_THE_RUNTIMES_OWNER)
    return authorized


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
    them, ai-agents sends: another person, signed in or not, is refused. The owner is the
    account the deployment's principal is of, as its token held here says
    (`principal.owner_of`); a deployment none is held for is nobody's, and
    refused to everybody but the pod.

    An organization's deployment is its administrators': a person IAM says has the organization's administrator role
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
            not_started.append((server_id, cut(said[-1], 300)))
    return not_started


@router.post("/configure")
async def configure_app(
    http_request: Request,
    body: ConfigureAppRequest,
    authorized: Authorized = Depends(the_runtimes_owner),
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
    """What ai-agents sends to serve an always-on agent's agent over A2A."""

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
    proof, as a deployment's (a call of the loopback alone proves nothing, so
    the companion's own calls need this). Given once,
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


class AgentProofRequest(BaseModel):
    """What the companion gives a runtime its owner runs an Agent on, with no deployment."""

    proof: str = Field(
        ...,
        description="The proof the Operator minted for this runtime and its "
        "Agent, naming no deployment",
    )
    pod_secret: str = Field(
        ...,
        description="What the companion holds, and is told by from now on",
    )


@router.put("/agent-proof")
async def agent_proof(body: AgentProofRequest, request: Request) -> Dict[str, Any]:
    """Keep the proof that this runtime runs an Agent its owner launched with
    no deployment.

    The runtime serves no deployment by it: it registers its Agent's key for
    the MCP server's team tools with it, and nothing else changes. Only the
    pod itself gives it, with the pod's secret: a call passed on by a proxy,
    a browser's page, or one that does not send the secret already held, is
    refused. Nobody reads it back: this route answers the Agent it names.
    See `agent_runtimes.agents.principal.give_agent_proof`.
    """
    from agent_runtimes.agents.callers import (
        from_a_browser,
        headers_of,
        is_forwarded,
    )
    from agent_runtimes.agents.principal import give_agent_proof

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
            detail="Only the runtime's own pod gives it its proof.",
        )
    try:
        agent = give_agent_proof(body.proof, body.pod_secret)
    except ValueError as refused:
        raise HTTPException(status_code=422, detail=str(refused)) from None
    return {"success": True, "agent_uid": agent}


class HandedContextsRequest(BaseModel):
    """What the companion gives a runtime launched for an agent: its owner's contexts."""

    contexts: Dict[str, Any] = Field(
        ...,
        description="The contexts in force for whom the agent is billed to, as "
        "the Operator read them from IAM at launch: `owner` (`kind`, `uid`, "
        "`organization_uid`) with `frames` and `disabled`, or with `unread`, "
        "why they were not read",
    )


@router.put("/contexts")
async def handed_contexts(
    body: HandedContextsRequest, request: Request
) -> Dict[str, Any]:
    """Keep the contexts this runtime's agent works under, as the platform read them.

    The Operator reads what is in force for whom the agent is billed to — a
    person, a team over its organization, an organization — from IAM as a
    platform service, and the companion gives it here as the runtime is
    assigned, before its agent is made. Nobody's token reads a person's
    contexts for an agent somebody else opens, or nobody does. Only the pod
    itself may, by the secret it holds: a token, whoever's, a call passed on by
    a proxy or a browser's page is refused, and nobody reads them back. See
    `agent_runtimes.agents.frames.keep_handed_frames`.
    """
    from agent_runtimes.agents.callers import (
        from_a_browser,
        headers_of,
        is_forwarded,
    )
    from agent_runtimes.agents.frames import keep_handed_frames
    from agent_runtimes.agents.principal import holds_a_pod_secret

    headers = headers_of(request.scope)
    if (
        is_forwarded(headers)
        or from_a_browser(headers)
        or not holds_a_pod_secret()
        or not is_the_pod(
            request.client.host if request.client else None,
            request.headers.get(POD_SECRET_HEADER),
        )
    ):
        raise HTTPException(
            status_code=403,
            detail="Only the runtime's own pod gives it its agent's contexts.",
        )
    try:
        kind = keep_handed_frames(body.contexts)
    except ValueError as refused:
        raise HTTPException(status_code=422, detail=str(refused)) from None
    return {"success": True, "owner": kind}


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
    """What ai-agents sends to renew an always-on agent's principal here."""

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
    (`own_routes.OwnRoutesOnly`), so whether its agent is there is read here.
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
    body: BuildRequest, authorized: Authorized = Depends(the_runtimes_owner)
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
    body: EjectRequest, authorized: Authorized = Depends(the_runtimes_owner)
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

    To a visitor without an account, the agent their token's address names
    here: ``agent`` is the agent they talk to (``at-<slug>``), ``id``
    and ``app_id`` the agent it runs — what their page asks first, before it
    follows the agent's plugins and opens its conversation.
    """
    app = authorized.app
    agent = ""
    caller = authorized.caller
    if caller.kind == "visitor":
        from agent_runtimes.agents.callers import is_host_visitor

        if not is_host_visitor(caller):
            from agent_runtimes.agents.sessions import SessionRefused, agent_app
            from agent_runtimes.agents.visitors import agent_of

            agent = agent_of(caller.agentspec_uid)
            try:
                app, _ = agent_app(agent)
            except SessionRefused as refused:
                raise _refused(refused) from None
    if app is None:
        raise no_running_app()
    return {
        **({"agent": agent, "app_id": app.id} if agent else {}),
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
        from agent_runtimes.agents.visitors import NOTHING_KEPT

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
    entry = await recorder.feedback(
        body.session,
        liked=body.liked,
        comment=body.comment,
        by=caller.uid or caller.kind,
        message=body.message,
    )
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
# An agent's sessions over the wire, under the agent's ULID
# (``/api/v1/agents/{agent_uid}/sessions…``): start, message, action,
# settings change, stop and resume, each streamed as AG-UI events
# (`text/event-stream`), the first a `agent.session` custom event saying what
# the session is; list, get, rename, delete, fork, export and import, each
# JSON. A caller sees and drives their own sessions alone: another person's
# is not said to exist (404). And an agent's agent spoken to over AG-UI as
# any agent is, each thread a session: what the chat of an agent's page sends.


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
    """What a session is started with; the agent is the route's."""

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
    goes_on: bool = Field(
        False,
        description="The turn goes on when this request is closed before it ends: asked by "
        "who may not stay to read it; never honoured for a visitor's session",
    )
    settings: Dict[str, Any] = Field(default_factory=dict)
    profile: str = Field(
        "", description="The profile it is with (P-20); the first when unsaid"
    )
    session_uid: str = Field(
        "", description="Its uid (a ULID), when the caller names it"
    )
    name: str = Field("", description="Its name, when the caller gives one")
    mode: str = Field(
        "",
        description=(
            "Its mode, fixed for its life: `team` (each agent keeps a session of "
            "its own) or `session` (one shared session); `team` when unsaid"
        ),
    )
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

    @model_validator(mode="before")
    @classmethod
    def _no_mention(cls, data: Any) -> Any:
        """A team's turn is told at its own route (`sessions.team_turns`), never as a session opening."""
        if isinstance(data, dict) and "mentioned_in" in data:
            raise ValueError(
                "A session is not opened for a mention: a team's turn is told "
                "at /agents/{agent_uid}/team/turns with a mention token."
            )
        if isinstance(data, dict) and "title" in data:
            raise ValueError("A session is named with `name`; `title` is refused.")
        return data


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
    goes_on: bool = Field(
        False,
        description="The turn goes on when this request is closed before it ends: asked by "
        "who may not stay to read it; never honoured for a visitor's session",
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


#: Said to a person opening a session of an agent run as such on a runtime
#: that is not theirs.
NOT_THE_AGENTS_RUNTIME = (
    "This agent runs on another account's runtime: only its owner opens a "
    "session of it."
)


async def _another_owns_this_runtime(caller: Caller, bearer: str) -> bool:
    """Whether this runtime is assigned to an account other than the caller's.

    As the lock reads it (`callers.runtime_owner_uid`; on an Agent Substrate
    actor nobody named an owner to, IAM's reservation, asked with the
    person's own token, refused when IAM is not reached). A runtime on
    Datalayer is told whose it is when it is assigned; one no account was
    named to and that is no actor (a runtime on the person's own machine) is
    nobody else's.
    """
    from agent_runtimes.agents.callers import owner_by_reservation, runtime_owner_uid

    owner = runtime_owner_uid()
    if owner:
        return owner != caller.uid
    if not caller.uid:
        return True
    owner, why = await owner_by_reservation(caller.uid, bearer)
    # An actor IAM says is another account's, or that IAM could not tell of,
    # is refused; only a runtime no account is named for is nobody else's.
    return not owner and why != "owner-unknown"


async def _acts_as(
    instance: Dict[str, Any],
    caller: Caller,
    bearer: str,
    app: AgentSpec,
    *,
    reading: bool = False,
    session: str = "",
) -> Dict[str, str]:
    """In whose name a session runs: a deployment's principal, else the person.

    ``session`` is the address of the session a person who did not open it
    reads or posts in (its agent's owner, somebody it is shared with):
    ai-agents lets somebody a session is shared with in for that session.

    A deployment's caller is let in by its level first
    (`agents.opening`), on every request of the session. Its principal's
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
            await ensure_may_open(deployment, caller, bearer, reading=reading)
        except NotLetIn as refused:
            raise HTTPException(
                status_code=refused.status, detail=refused.reason
            ) from None
        try:
            await ensure_principal_token(deployment, bearer or None)
        except PrincipalTokenMissing as missing:
            raise _refused(SessionRefused(403, str(missing))) from None
        return _in_the_name_of(instance, caller)
    if caller.kind in ("host", "channel"):
        # A host's person: the one deployment its host
        # token was issued for, opened to them as to anybody, its principal
        # acting — never a Preview, never another deployment. A channel's
        # token the same: the deployment of the session that declared it.
        if not deployment or deployment != caller.deployment_uid:
            raise HTTPException(
                status_code=403,
                detail="This host token runs a session of the deployment it was issued for, and no other.",
            )
    if caller.through and deployment != caller.deployment_uid:
        # A question through a client: the one deployment it was let in for.
        raise HTTPException(status_code=403, detail=ANOTHER_DEPLOYMENT)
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
        # A visitor nobody knows: an agent at its address is opened to
        # them by ai-agents, asked as nobody — refused there once its
        # owner's budget for the day is spent, which pays their turns.
        if deployment:
            try:
                await ensure_may_open(deployment, caller, bearer, reading=reading)
            except NotLetIn as refused:
                raise HTTPException(
                    status_code=refused.status, detail=refused.reason
                ) from None
        return _in_the_name_of(instance, caller)
    if not deployment:
        if (
            caller.kind == "person"
            and session_kind(instance.get("agentspec_uid")) == "runtime-agent"
        ):
            # An agent run as such is no Preview: it runs as the person,
            # with their own token, as their agent always did. Nothing on
            # the platform says who else may talk to it, so a session of
            # their own on it is its runtime's owner's alone: it runs in the
            # owner's sandbox, with the owner's connections. Somebody a
            # session of it is shared with joins that session (``session``).
            if not session and await _another_owns_this_runtime(caller, bearer):
                raise HTTPException(status_code=403, detail=NOT_THE_AGENTS_RUNTIME)
            return _in_the_name_of(instance, caller)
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
        return _in_the_name_of(instance, caller)
    # Who may open it, before its principal acts for them: the token
    # held for the deployment is no reason to let anybody else talk to it.
    try:
        await ensure_may_open(
            deployment, caller, bearer, reading=reading, session=session
        )
    except NotLetIn as refused:
        raise HTTPException(status_code=refused.status, detail=refused.reason) from None
    try:
        # Somebody a session is shared with is given it for that session.
        await ensure_principal_token(
            deployment,
            bearer or None,
            session=session if caller.kind == "person" else "",
        )
    except PrincipalTokenMissing as missing:
        raise _refused(SessionRefused(403, str(missing))) from None
    return _in_the_name_of(instance, caller)


def _in_the_name_of(instance: Mapping[str, Any], caller: Caller) -> Dict[str, str]:
    """In whose name a session of ``instance`` its ``caller`` opened runs,
    as a session says it (``acts_as``): a deployment's principal — a host's
    visitor's too —, a visitor nobody knows as themselves, else the person.
    What `_acts_as` answers once it let the caller in, and what a session
    held again with nobody there says until its next request says it again.
    """
    from agent_runtimes.agents.callers import is_host_visitor
    from agent_runtimes.agents.principal import deployment_of, principal_uid_of

    deployment = deployment_of(instance)
    if caller.kind == "visitor" and not is_host_visitor(caller):
        return {
            "kind": "visitor",
            "uid": caller.uid,
            **({"deployment_uid": deployment} if deployment else {}),
        }
    if deployment:
        return {
            "kind": "principal",
            "uid": principal_uid_of(deployment),
            "deployment_uid": deployment,
        }
    return {"kind": "person", "uid": caller.uid}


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
    if authorized.caller.through:
        # A question through a client wakes nothing, its owner's included.
        raise HTTPException(status_code=403, detail=NOT_WOKEN_BY_THEM)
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
    body: StartSessionRequest, agent_id: str, app: AgentSpec, instance: Dict[str, Any]
) -> None:
    """The session asked for is the one the agent runs.

    A body that names a deployment names the one the agent serves, or is
    refused (409); so is one naming a deployment on an agent that runs a
    Preview. A body that names none on an agent that serves a deployment
    opens a session of that deployment: the runtime knows what it runs, and
    whoever may open a session there (its owner, somebody it is shared
    with — decided after this, `_acts_as`) is not asked to learn its uid
    first, which the runtime tells its owner alone.
    """
    from agent_runtimes.agents.sessions import SessionRefused

    runs = str(instance.get("deployment_uid") or "")
    if body.deployment_uid and body.deployment_uid != runs:
        raise _refused(
            SessionRefused(
                409,
                f"The agent {agent_id} runs {app.name} as deployment {runs}, "
                f"not {body.deployment_uid}."
                if runs
                else f"The agent {agent_id} runs a Preview of {app.name}, not "
                f"deployment {body.deployment_uid}.",
            )
        )
    agentspec_uid = str(instance.get("agentspec_uid") or "")
    if body.agentspec_uid and agentspec_uid and body.agentspec_uid != agentspec_uid:
        raise _refused(
            SessionRefused(
                409,
                f"The agent {agent_id} runs {agentspec_uid}, not {body.agentspec_uid}.",
            )
        )
    version = int(instance.get("version") or 0)
    if body.version and version and body.version != version:
        raise _refused(
            SessionRefused(
                409,
                f"The agent {agent_id} runs version {version}, not {body.version}.",
            )
        )


def _agent_of(agent_uid: str) -> Tuple[str, Any]:
    """The agent an address names on this runtime: its id and its sessions
    capability; an agent nobody made here, or made without sessions, is 404.
    """
    from agent_runtimes.sessions import agent_id_of, sessions_of

    agent_id = agent_id_of(agent_uid)
    sessions = sessions_of(agent_id) if agent_id else None
    if agent_id is None or sessions is None:
        raise HTTPException(
            status_code=404, detail=f"No agent {agent_uid} is on this runtime."
        )
    return agent_id, sessions


def _not_kept(agent_uid: str, session_uid: str) -> HTTPException:
    """A session not kept here, or not the caller's: the same sentence for both."""
    return HTTPException(
        status_code=404, detail=f"No session {agent_uid}:{session_uid} is kept here."
    )


def _sessions_refused(refused: Any) -> HTTPException:
    """A refusal of the sessions capability as an HTTP one."""
    return HTTPException(status_code=refused.status, detail=refused.reason)


async def _caller_of(agent_id: str, request: Request) -> Authorized:
    """Who calls about an agent's sessions, authorized for the agent it runs."""
    from agent_runtimes.agents.sessions import SessionRefused, session_app
    from agent_runtimes.context.identities import set_request_user_jwt

    try:
        app, instance = session_app(agent_id)
    except SessionRefused as refused:
        raise _refused(refused) from None
    authorized = await _authorize(
        request, False, app, str(instance.get("agentspec_uid") or "")
    )
    _reaches(authorized.caller, agent_id)
    set_request_user_jwt(bearer_of(request.headers.get("authorization")) or None)
    return authorized


def _channel_said(request: Any) -> str:
    """The channel a request says it comes from (`sessions.presence.CHANNEL_HEADER`,
    else ``?channel=``), ``""`` for none: what its client is, never who.
    """
    from agent_runtimes.sessions.presence import CHANNEL_HEADER, CHANNEL_PARAM

    said = request.headers.get(CHANNEL_HEADER) or request.query_params.get(
        CHANNEL_PARAM
    )
    return str(said or "")


def _bearer(request: Any) -> str:
    """The token a request presents (``Authorization: Bearer …``), or ``""``."""
    return bearer_of(request.headers.get("authorization")) or ""


#: How a caller stands to a session they reach: who opened it, the owner of
#: its agent, or somebody it is shared with.
OPENER, OWNER, SHARED = "opener", "owner", "shared"

#: How a place the session declared stands to it (`sessions.channels`): it posts in it.
CHANNEL_POSTS = "channel"

#: How an attached agent invited into the session stands to it (`sessions.attached`).
ATTACHED_IN = "attached"


def _channel_posts_in(caller: Caller, live: Any) -> bool:
    """Whether a caller posts in a held session from a place it declared.

    Parameters
    ----------
    caller : Caller
        Who called.
    live : LiveSession
        The session.

    Returns
    -------
    bool
        True for a channel's caller whose token names this very session,
        on the deployment it was issued for.
    """
    from agent_runtimes.agents.principal import deployment_of
    from agent_runtimes.sessions.channels import posts_in

    if not posts_in(caller, live.address):
        return False
    deployment = deployment_of(live.instance)
    return bool(deployment) and deployment == caller.deployment_uid


async def _standing(live: Any, authorized: Authorized, bearer: str) -> str:
    """How a caller stands to a held session: `OPENER` (who it answers to,
    `LiveSession.answers_to`: its opener, the machine itself), `OWNER` (the
    agent's owner, `_owns_the_agent`), `SHARED` (somebody the session is
    shared with, `_shared_with`), or ``""`` for anybody else — a member of
    a team the agent alone is shared with included.

    Parameters
    ----------
    live : LiveSession
        The session.
    authorized : Authorized
        The caller, as the request authorized them.
    bearer : str
        The caller's own token, ``""`` for none.

    Returns
    -------
    str
        One of `OPENER`, `OWNER`, `SHARED`, or ``""``.
    """
    if live.answers_to(authorized.caller):
        # Its opener's token, kept: a turn the owner posts remembers with it.
        live.keep_opener_token(authorized.caller, bearer)
        return OPENER
    if _channel_posts_in(authorized.caller, live):
        return CHANNEL_POSTS
    if authorized.caller.kind == "attached":
        from agent_runtimes.sessions.attached import posts_in

        return ATTACHED_IN if posts_in(authorized.caller, live.address) else ""
    if authorized.caller.kind != "person" or authorized.caller.through:
        # A question through a client reaches its person's own sessions alone
        # (`sessions.asked`), the agent's owner's too: nobody is asked.
        return ""
    if await _owns_the_agent(authorized, live.instance, bearer):
        return OWNER
    if await _shared_with(authorized, live.address, bearer):
        return SHARED
    return ""


async def _may_drive(
    live: Any,
    authorized: Authorized,
    bearer: str,
    *,
    shared: bool = False,
    follows: bool = False,
) -> bool:
    """Whether a caller may drive a held session on the route that asks.

    Its opener, and the agent's owner who joined it, on every route. With
    ``shared``, somebody the session is shared with too, while it is open:
    said only by the routes such a person uses — posting a turn (the
    messages route, AG-UI, a Vercel AI chat), the file that goes with it,
    interrupting a turn of their own, and the ui socket they read it on.
    Those post, so they ask for a session shared to be written in
    (`sessions.shared.WRITE`); the ui socket alone says ``follows``, and
    lets somebody it is shared with to read follow it too.
    Every other route leaves ``shared`` unsaid, and refuses them. A joined
    session stays its opener's in the store (its scope is never the
    joiner's); the joiner's messages in it are stamped with the joiner
    (`sessions.authors`).

    Parameters
    ----------
    live : LiveSession
        The session.
    authorized : Authorized
        The caller, as the request authorized them.
    bearer : str
        The caller's own token, ``""`` for none.
    shared : bool
        True on a route somebody the session is shared with uses.
    follows : bool
        True on a route that posts nothing: somebody the session is shared
        with to read is let in too.

    Returns
    -------
    bool
        True when the caller drives it there; a joiner is then said to have
        joined it (`LiveSession.joined_by`).
    """
    standing = await _standing(live, authorized, bearer)
    if standing == OPENER:
        return True
    if standing == OWNER:
        live.joined_by(authorized.caller)
        return True
    if standing == CHANNEL_POSTS:
        # A place the session declared: as somebody it is shared with to
        # write, on the route that posts and only while it is open.
        live.joined_by(authorized.caller, shared=True)
        return shared and live.state == "open"
    if standing == ATTACHED_IN:
        # Invited: it reads the session and posts in it while it is open,
        # on the routes somebody it is shared with uses; it joins nothing.
        return shared and live.state == "open"
    if standing == SHARED:
        live.joined_by(authorized.caller, shared=True)
        # Only while it runs: a paused session is resumed by its person or
        # the agent's owner, never by somebody it is shared with.
        if not shared or live.state != "open":
            return False
        return follows or _shared_writes(live.address, authorized.caller)
    if not authorized.caller.through:
        # A question refused says nothing of its person, who may have joined
        # the session signed in and still be in it.
        live.left_by(authorized.caller)
    return False


def _shared_writes(address: str, caller: Caller) -> bool:
    """Whether a session shared with a caller is shared to be written in, as
    the platform's last answer still trusted says it (`_standing` just
    asked): not shared, or not known, writes nothing.

    Parameters
    ----------
    address : str
        The session's address.
    caller : Caller
        Who would post.

    Returns
    -------
    bool
        True for a session shared with them at `sessions.shared.WRITE`.
    """
    from agent_runtimes.sessions.shared import remembered_share

    if caller.kind != "person" or not caller.uid:
        return False
    share = remembered_share(address, caller.uid)
    return share is not None and share.writes


def _reads_only(live: Any, caller: Caller) -> bool:
    """Whether a caller a held session did not let drive it is somebody it
    is shared with to read: they are told why they post nothing in it
    (`SHARED_TO_READ`), where anybody else is told no session is there.

    Parameters
    ----------
    live : LiveSession
        The session.
    caller : Caller
        Who was refused.

    Returns
    -------
    bool
        True for somebody it is shared with at `sessions.shared.READ`,
        while it is open; never for a question through a client, which is
        told of no session but its person's own.
    """
    return (
        live.state == "open"
        and not caller.through
        and live.shared_with(caller)
        and not _shared_writes(live.address, caller)
    )


#: What a run of somebody a session is shared with carries besides its
#: message: the files given with it, and the press that answers what a turn
#: of their own asks. Its settings, profile, modes and title bar stay as
#: its opener set them.
GUEST_PROPS = ("files", "press")


def _guest_props(agent_props: Any) -> Dict[str, Any]:
    """The part of ``forwardedProps.agent`` a guest's run keeps (`GUEST_PROPS`)."""
    if not isinstance(agent_props, dict):
        return {}
    return {key: agent_props[key] for key in GUEST_PROPS if key in agent_props}


async def _shared_with(authorized: Authorized, address: str, bearer: str) -> bool:
    """Whether a session is shared with the caller, as the platform says it
    (`sessions.shared`): by name, through a team or an organization they
    are in. A person alone, asked about with their own token; anybody else,
    and a platform that does not answer, is shared nothing.

    Parameters
    ----------
    authorized : Authorized
        The caller, as the request authorized them.
    address : str
        The session's address.
    bearer : str
        The caller's own token, ``""`` for none.

    Returns
    -------
    bool
        True for somebody the session is shared with.
    """
    from agent_runtimes.sessions.shared import share_of

    caller = authorized.caller
    if caller.kind != "person" or caller.through or not caller.uid or not bearer:
        return False
    return await share_of(address, caller.uid, bearer) is not None


async def _joins(
    authorized: Authorized, instance: Mapping[str, Any], bearer: str, address: str
) -> bool:
    """Whether a caller who did not open a session joins it, to read it and
    post in it: the agent's owner (`_owns_the_agent`), or somebody the
    session is shared with (`_shared_with`).

    Parameters
    ----------
    authorized : Authorized
        The caller, as the request authorized them.
    instance : Mapping
        What the platform runs, for the owner check.
    bearer : str
        The caller's own token, ``""`` for none.
    address : str
        The session's address.

    Returns
    -------
    bool
        True when they join it.
    """
    if await _owns_the_agent(authorized, instance, bearer):
        return True
    return await _shared_with(authorized, address, bearer)


def _shared_marks(address: str, caller: Caller) -> Dict[str, Any]:
    """What a session read by somebody it is shared with says of it:
    ``shared``, who shared it (``shared_by_uid``) and what it gives them
    (``shared_level``: ``view`` to read it, ``execute`` to post in it too);
    nothing for the agent's owner, whom nobody shared it with.

    Parameters
    ----------
    address : str
        The session's address.
    caller : Caller
        Who reads it.

    Returns
    -------
    dict
        ``{shared: True, shared_by_uid, shared_level}``, or ``{}``.
    """
    from agent_runtimes.sessions.shared import remembered_share

    if caller.kind != "person" or not caller.uid:
        return {}
    share = remembered_share(address, caller.uid)
    if share is None:
        return {}
    return {"shared": True, "shared_by_uid": share.by, "shared_level": share.level}


async def _held_by(
    agent_uid: str,
    uid: str,
    request: Request,
    *,
    joins: bool = True,
    shared: bool = False,
) -> Tuple[Any, str, Caller]:
    """A session of this runtime its caller may drive (`_may_drive`), under
    the agent the address names, the caller's token and who they are;
    anybody else's is not said to exist.

    ``joins`` false keeps a route to the session's own driver
    (`LiveSession.answers_to`): what the agent's owner does not do to
    another person's session they joined — rename, fork or delete it.
    ``shared`` true opens a route to somebody the session is shared with
    to write in: unsaid, they are refused as anybody else is (404).
    Somebody it is shared with to read is told so on such a route (403,
    `SHARED_TO_READ`).
    """
    from agent_runtimes.agents.sessions import session_of

    agent_id, _ = _agent_of(agent_uid)
    live = session_of(uid)
    if live is None or live.agent_id != agent_id:
        raise _not_kept(agent_uid, uid)
    authorized = await _authorize(
        request,
        False,
        live.app,
        str(live.instance.get("agentspec_uid") or ""),
        session=live.address,
    )
    drives = (
        await _may_drive(live, authorized, _bearer(request), shared=shared)
        if joins
        else live.answers_to(authorized.caller)
    )
    if not drives:
        if shared and _reads_only(live, authorized.caller):
            raise HTTPException(status_code=403, detail=SHARED_TO_READ)
        # Somebody else's is not said to exist.
        raise _not_kept(agent_uid, uid)
    if authorized.caller.kind == "attached":
        # Let in by its invite alone, as its read is (`_held_for_reading`):
        # its post runs no turn, so the session is not taken in hand — whom
        # it acts as stays its person's, and ai-agents, which takes an
        # attached token at no door of a deployment, is asked nothing.
        return live, _bearer(request), authorized.caller
    return await _driven_by(live, authorized, request)


async def _driven_by(
    live: Any, authorized: Authorized, request: Request, *, reading: bool = False
) -> Tuple[Any, str, Caller]:
    """A held session its caller may drive, taken in hand: their token held
    for the request, who posts its turns (`sessions.set_request_poster`) and
    whom it acts as said again from them.

    A turn the agent's owner posts in another person's session acts in the
    owner's name, as each request says it again from its own caller: tools
    act for whoever posted the turn.
    """
    from agent_runtimes.agents.sessions import set_request_channel, set_request_poster
    from agent_runtimes.context.identities import set_request_user_jwt

    _reaches(authorized.caller, live.agent_id)
    bearer = bearer_of(request.headers.get("authorization"))
    set_request_user_jwt(bearer or None)
    set_request_poster(authorized.caller)
    # Where a turn it posts comes from, as its client says it (`sessions.presence`).
    set_request_channel(_channel_said(request))
    live.acts_as = await _acts_as(
        live.instance,
        authorized.caller,
        bearer,
        live.app,
        reading=reading,
        # A joiner is let in for this session: its opener for any of theirs.
        session="" if live.answers_to(authorized.caller) else live.address,
    )
    return live, bearer, authorized.caller


async def _held(
    agent_uid: str,
    uid: str,
    request: Request,
    *,
    joins: bool = True,
    shared: bool = False,
) -> Tuple[Any, str]:
    """A session of this runtime its caller may drive (`_held_by`), and the caller's token."""
    live, bearer, _ = await _held_by(
        agent_uid, uid, request, joins=joins, shared=shared
    )
    return live, bearer


#: Said to anybody but the agent's owner asking for everyone's sessions of it.
NOT_THE_AGENTS_OWNER = (
    "Only the agent's owner reads everyone's sessions of it: yours are listed "
    "without ?everyone=true."
)


async def _owns_the_agent(
    authorized: Authorized, instance: Mapping[str, Any], bearer: str
) -> bool:
    """Whether the caller owns the agent a session is of, as the platform says it.

    A deployment's agent: its owner, or an administrator of the organization
    it is, as `its_owner` decides from the token of its principal held here
    and IAM (asked with the caller's own token ``bearer``). A Preview: the
    account the runtime is assigned to (`callers.runtime_owner_uid`). A
    person alone, never a host, an embed, a visitor or a principal — nor a
    member of a team the agent is shared with; the machine itself reads
    every session already.

    Parameters
    ----------
    authorized : Authorized
        The caller, as the request authorized them.
    instance : Mapping
        What the platform runs: its ``deployment_uid`` names the deployment.
    bearer : str
        The caller's own token, ``""`` for none.

    Returns
    -------
    bool
        True for the agent's owner.
    """
    from agent_runtimes.agents.callers import runtime_owner_uid
    from agent_runtimes.agents.principal import deployment_of

    caller = authorized.caller
    if caller.kind == "local":
        return True
    if caller.kind != "person" or caller.through or not caller.uid:
        # A question through a client gives nobody the owner's standing,
        # its owner included (`sessions.asked`).
        return False
    deployment = deployment_of(instance)
    if not deployment:
        owner = runtime_owner_uid()
        return bool(owner) and owner == caller.uid
    try:
        await its_owner(authorized, [deployment], bearer or "")
    except HTTPException as refused:
        if refused.status_code != 403:
            raise
        return False
    return True


def _joinable(said: Dict[str, Any], scope: str) -> Dict[str, Any]:
    """A session another person holds, as its agent's owner sees it: whose
    it is (``owner_uid``, its scope) and ``joinable`` — the owner joins it
    to read and post in it (`_may_drive`); nothing of what its person
    presses (``actions``: their tokens).
    """
    shown = {key: value for key, value in said.items() if key != "actions"}
    return {**shown, "owner_uid": scope, "joinable": True}


def _told_owner_reads(
    said: Dict[str, Any], instance: Mapping[str, Any], caller: Caller
) -> Dict[str, Any]:
    """A person's own session of another account's agent, said with
    ``owner_can_read``: that agent's owner reads it (`sessions.owner_can_read`).
    """
    from agent_runtimes.agents.sessions import owner_can_read

    return (
        {**said, "owner_can_read": True} if owner_can_read(instance, caller) else said
    )


async def _held_for_reading(
    agent_uid: str, uid: str, request: Request
) -> Tuple[Any, Caller, bool]:
    """A held session its caller reads: the session, the caller, and whether
    it is another person's the caller may join. Its own driver's as
    `_held_by` takes it; another person's read by the agent's owner or by
    somebody it is shared with (`_joins`), joinable; 404 for anybody else,
    as `_held_by` says it.

    Nothing of a session read by its joiner is taken in hand: whom it acts
    as stays its person's until the owner posts in it (every route that
    drives goes through `_held_by`).
    """
    from agent_runtimes.agents.sessions import session_of

    agent_id, _ = _agent_of(agent_uid)
    live = session_of(uid)
    if live is None or live.agent_id != agent_id:
        raise _not_kept(agent_uid, uid)
    authorized = await _authorize(
        request,
        False,
        live.app,
        str(live.instance.get("agentspec_uid") or ""),
        session=live.address,
    )
    if live.answers_to(authorized.caller):
        live.keep_opener_token(authorized.caller, _bearer(request))
        # A read spends nothing: a deployment at its spend limit still lets it.
        live, _, caller = await _driven_by(live, authorized, request, reading=True)
        return live, caller, False
    if authorized.caller.kind == "attached":
        from agent_runtimes.sessions.attached import posts_in

        if not posts_in(authorized.caller, live.address):
            raise _not_kept(agent_uid, uid)
        return live, authorized.caller, False
    if not await _joins(authorized, live.instance, _bearer(request), live.address):
        raise _not_kept(agent_uid, uid)
    return live, authorized.caller, True


async def _kept_for(
    agent_id: str, agent_uid: str, uid: str, request: Request
) -> Tuple[Authorized, Optional[str], bool, Dict[str, Any]]:
    """Whose a kept session this runtime does not hold is read as: the
    caller, the scope it is read under, whether joinable (the agent's owner
    reading another person's) and the agent's instance. The caller's own
    first; the owner's read of anybody's after; 404 for everybody else.
    """
    from agent_runtimes.agents.sessions import SessionRefused, scope_for, session_app
    from agent_runtimes.sessions import SessionsRefused

    authorized = await _caller_of(agent_id, request)
    try:
        _, instance = session_app(agent_id)
    except SessionRefused as refused:
        raise _refused(refused) from None
    _, sessions = _agent_of(agent_uid)
    own = scope_for(authorized.caller)
    try:
        await sessions.get(uid, scope=own)
        return authorized, own, False, instance
    except SessionsRefused as refused:
        if refused.status != 404 or not await _joins(
            authorized, instance, _bearer(request), sessions.address_of(uid)
        ):
            raise _sessions_refused(refused) from None
    return authorized, None, True, instance


async def _opener_of_kept(
    agent_id: str,
    uid: str,
    authorized: Authorized,
    instance: Mapping[str, Any],
    bearer: str,
) -> Optional[Caller]:
    """Who opened a session the store keeps and this runtime does not hold,
    as the caller holds it again: the caller, for their own; its opener, for
    another person's the caller joins as the agent's owner (`_may_drive`);
    ``None`` when the store keeps none the caller reaches.

    A joined session is held again as its opener's — its store scope theirs,
    never the joiner's — its opener said again from what the store kept of
    it (``opened_by``).

    Parameters
    ----------
    agent_id : str
        The agent the session is of.
    uid : str
        The session's uid.
    authorized : Authorized
        The caller, as the request authorized them.
    instance : Mapping
        What the platform runs, for the owner check.
    bearer : str
        The caller's own token, for the owner check.

    Returns
    -------
    Caller or None
        The session's opener, or ``None``.

    Raises
    ------
    SessionRefused
        A store refusing; 409 for a kept session whose opener its details
        do not say as its scope does.
    """
    from agent_runtimes.agents.sessions import SessionRefused, scope_for
    from agent_runtimes.sessions import SessionsRefused, sessions_of

    caller = authorized.caller
    kept = sessions_of(agent_id)
    if kept is None:
        return None
    try:
        if await kept.find(uid, scope=scope_for(caller)) is not None:
            return caller
        if caller.kind != "person" or caller.through:
            return None
        other = await kept.find(uid)
    except SessionsRefused as refused:
        raise SessionRefused(refused.status, refused.reason) from None
    # Held again for the agent's owner alone: somebody a session is shared
    # with reads and posts in it only while this runtime holds it.
    if other is None or not await _owns_the_agent(authorized, instance, bearer):
        return None
    return _opener_said(other)


def _opener_said(kept: Any) -> Caller:
    """Who opened a session the store keeps, said again from what it kept of
    them (``opened_by``): whose it is held again as, by anybody but them —
    the agent's owner joining it, the platform giving a resumed runtime its
    sessions back.

    Parameters
    ----------
    kept : SessionInfo
        The session, as its store keeps it.

    Returns
    -------
    Caller
        The session's opener.

    Raises
    ------
    SessionRefused
        409 for a kept session whose opener its details do not say as its
        scope does.
    """
    from agent_runtimes.agents.sessions import SessionRefused, scope_of

    said = dict((kept.metadata or {}).get("opened_by") or {})
    opener = Caller(
        kind=str(said.get("kind") or ""),
        uid=str(said.get("uid") or ""),
        name=str(said.get("name") or ""),
    )
    if not opener.kind or scope_of(opener) != kept.scope:
        raise SessionRefused(
            409,
            f"Session {kept.session_uid} is kept without saying who opened it: it is joined "
            "only while this runtime holds it.",
        )
    return opener


async def _ended_through_runtimes(
    session_uid: str, credentials: Mapping[str, str], why: str
) -> Any:
    """An end of a session on a cloud runtime by anybody but the platform,
    through Runtimes with what the call goes with
    (`sessions.platform.credentials_of`, `end_on_platform`): the Operator
    ends it, exporting the conversation from this runtime with the runtime's
    own token, and the caller is answered what the Operator answered.
    Runtimes not answering is a 502 in a sentence.
    """
    from fastapi.responses import JSONResponse

    from agent_runtimes.sessions.platform import PlatformUnreachable, end_on_platform

    try:
        status, body = await end_on_platform(session_uid, credentials, why)
    except PlatformUnreachable as unreachable:
        raise HTTPException(status_code=502, detail=str(unreachable)) from None
    return JSONResponse(status_code=status, content=body)


def _ended_by(caller: Any) -> str:
    """Why a session ended, as the Operator keeps it: who ended it."""
    kind = getattr(caller, "kind", "")
    if kind == "principal":
        return "ended by its deployment's principal"
    if kind == "host":
        return "ended by its person, through a host"
    return "ended by its person"


def is_the_runtimes_own(token: str) -> bool:
    """Whether a token is the runtime's own: the token of this process
    (`callers.runtime_token`, which a local runtime prints and its own calls
    send) or of its Jupyter sandbox (`callers.sandbox_token`, which the
    platform gives the runtime's owner and the Operator with its record).
    """
    import hmac

    from agent_runtimes.agents.callers import runtime_token, sandbox_token

    given = token.encode("utf-8")
    for own in (runtime_token(), sandbox_token()):
        if own and hmac.compare_digest(given, own.encode("utf-8")):
            return True
    return False


#: The most an import takes: a conversation whole, as JSON.
IMPORT_CAP_BYTES = 64 * 1024 * 1024


async def _import_body(request: Request) -> Dict[str, Any]:
    """An export, read as the body of an import: JSON, within `IMPORT_CAP_BYTES`
    (413 over it, said before a byte past the cap is held); an object (422).
    """
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > IMPORT_CAP_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"An import is at most {IMPORT_CAP_BYTES // (1024 * 1024)} MB of JSON.",
        )
    kept = bytearray()
    async for chunk in request.stream():
        kept.extend(chunk)
        if len(kept) > IMPORT_CAP_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"An import is at most {IMPORT_CAP_BYTES // (1024 * 1024)} MB of JSON.",
            )
    import json as _json

    try:
        exported = _json.loads(bytes(kept) or b"null")
    except ValueError:
        raise HTTPException(status_code=422, detail="An export is JSON.") from None
    if not isinstance(exported, dict):
        raise HTTPException(status_code=422, detail="An export is a JSON object.")
    return exported


def _nothing_kept_of(caller: Caller) -> None:
    """A visitor's or an embed's session is nobody's to fork, export or import: nothing is kept of them."""
    if caller.kind in ("visitor", "embed"):
        from agent_runtimes.agents.visitors import NOTHING_KEPT

        raise HTTPException(status_code=404, detail=NOTHING_KEPT)


async def _platform_only(request: Request) -> None:
    """A route of the platform's — the Operator exporting an agent's
    conversations as it pauses the runtime, importing them as it resumes it —
    called with the runtime's own token or from the pod itself; a person is
    refused (403): their own session is at ``…/sessions/{session_uid}/conversation``.
    """
    if is_the_pod(
        request.client.host if request.client else None,
        request.headers.get(POD_SECRET_HEADER),
    ):
        return
    token = bearer_of(request.headers.get("authorization")) or ""
    if token and is_the_runtimes_own(token):
        return
    authorized = await _authorize(request, False)
    if authorized.caller.kind == "local":
        return
    raise HTTPException(
        status_code=403,
        detail=(
            "An agent's conversations whole are the platform's to export and import, "
            "with the runtime's token; your own session is at "
            "/sessions/{session_uid}/conversation."
        ),
    )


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


@router.post("/{agent_uid}/sessions")
async def start_session(
    agent_uid: str, body: StartSessionRequest, request: Request
) -> Any:
    """Start a session of the agent the address names: opened in the agent's
    store as the caller's, its opening streamed (the ``agent.session`` event
    first, then the opener's turn when there is one).
    """
    return await open_session(agent_uid, body, request)


async def open_session(
    agent_uid: str, body: StartSessionRequest, request: Request
) -> Any:
    """Open a session for the caller the request is authorized as, its
    opening streamed: what `start_session` answers.
    """
    from agent_runtimes.agents.sessions import SessionRefused, session_app
    from agent_runtimes.context.identities import set_request_user_jwt

    agent_id, _ = _agent_of(agent_uid)
    await _visitors_agent(agent_id, request)
    try:
        app, instance = session_app(agent_id)
    except SessionRefused as refused:
        raise _refused(refused) from None
    authorized = await _authorize(
        request, False, app, str(instance.get("agentspec_uid") or "")
    )
    _reaches(authorized.caller, agent_id)
    _check_instance(body, agent_id, app, instance)
    bearer = bearer_of(request.headers.get("authorization"))
    set_request_user_jwt(bearer or None)
    acts_as = await _acts_as(instance, authorized.caller, bearer, app)
    return await _opened(
        agent_id,
        app,
        instance,
        body,
        request,
        authorized,
        bearer or "",
        acts_as,
        _turn_key(authorized.caller, request, body.external_event_id),
    )


async def _opened(
    agent_id: str,
    app: AgentSpec,
    instance: Dict[str, Any],
    body: StartSessionRequest,
    request: Request,
    authorized: Authorized,
    bearer: str,
    acts_as: Dict[str, str],
    turn_key: Optional[str],
    runs_on: Optional[Dict[str, Any]] = None,
) -> Any:
    """A new session of a caller already let in, its opening streamed.

    ``bearer`` is the caller's own token, ``""`` for a caller who presented
    none (a mention's poster, `open_mentioned`). ``turn_key`` names the
    opening turn for a host's retry, answered the original session and turn.
    ``runs_on`` says where it runs when it is not a person's own: a
    mention's runs under the session it was named in.
    """
    from agent_runtimes.agents.sessions import SessionRefused, new_session

    # What woke it, from who may say so: everything below reads this.
    woken_by = await _woken_by(body, authorized, instance, bearer)
    # Woken for one person's own source, it is given their token naming the
    # agent, held where its runs find it.
    _given_in_their_name(request, woken_by, instance, bearer)
    # Who its user is, embedded, when it takes only one its host signed.
    user = _signed_user(app, instance, body.user_token, woken=bool(woken_by))
    asked = body.model_dump(exclude={"user_token"})
    if turn_key:
        known = await _peek_turn(turn_key, asked)
        if known is not None:
            return _replay(known)
    _prune()
    try:
        live = await new_session(
            agent_id=agent_id,
            app=app,
            instance=instance,
            opened_by=authorized.caller,
            acts_as=acts_as,
            settings=body.settings,
            uid=body.session_uid,
            profile=body.profile,
            user=user,
            name=body.name,
            runs_on=runs_on,
            mode=body.mode,
        )
        # Its opener's token, kept for its memory (`LiveSession.memory_token`).
        live.keep_opener_token(authorized.caller, bearer)
        if turn_key:
            return await _external_turn(
                turn_key,
                asked,
                live,
                body.external_event_id,
                lambda head: _going_on(
                    live,
                    live.open(
                        opener=body.opener.strip(),
                        woken_by=woken_by or None,
                        head=head,
                        bearer=bearer,
                    ),
                    body,
                ),
            )
        return _stream(
            _going_on(
                live,
                live.open(
                    opener=body.opener.strip(),
                    woken_by=woken_by or None,
                    head=live.session_event(),
                    bearer=bearer,
                ),
                body,
            )
        )
    except SessionRefused as refused:
        raise _refused(refused) from None


# --- a mention, handed over with a mention token --------------------------------------
#
# The one way into a session without a credential of the caller's: ai-agents
# signs a mention token for one agent, one message and one text, and the team
# route verifies it (`sessions.team_turns.take`) before it calls the two
# functions below with the poster that token names. Nothing here reads
# the request's ``Authorization`` header, asks who a token is, or holds a
# token for the turn: the session holds no sign-in of the poster.


#: Why a mention of an agent that serves no deployment, or names no person, runs nothing.
MENTION_AS_DEPLOYED = (
    "A mention runs an agent as it is deployed, for the person who posted it."
)
#: Why a mention of an agent with no deployment by anybody but its owner runs nothing.
MENTION_OF_ITS_OWNER = (
    "This agent serves no deployment: it runs on its owner's runtime, as its "
    "owner, and takes its owner's mention alone. Deployed, it takes a mention "
    "of whoever its owner lets in."
)


async def _mentioned_acts_as(
    instance: Mapping[str, Any], poster: Caller
) -> Dict[str, str]:
    """In whose name a mention's session runs: the deployment's principal,
    or, for an agent that serves no deployment, its owner.

    ai-agents checked that the poster may open the agent before it signed
    the mention, so nothing is asked again here. The principal's token is
    the one this runtime holds; nothing of the poster's stands in for it.

    An agent that serves no deployment has no principal: its owner runs it
    as an agent (``agent run``) on a runtime of theirs, and it runs as that
    person, metered on the token this runtime was given for them. So it
    takes the mention of this runtime's owner alone
    (`callers.runtime_owner_uid`, read here: nothing is asked), and never a
    Preview's, which runs with its person's token narrowed to its grants:
    a mention carries no token of its poster's.
    """
    from agent_runtimes.agents.callers import runtime_owner_uid
    from agent_runtimes.agents.principal import (
        PrincipalTokenMissing,
        deployment_of,
        ensure_principal_token,
    )
    from agent_runtimes.agents.session_kinds import session_kind
    from agent_runtimes.agents.sessions import SessionRefused

    deployment = deployment_of(instance)
    if poster.kind != "person" or not poster.uid:
        raise HTTPException(status_code=403, detail=MENTION_AS_DEPLOYED)
    if not deployment:
        if session_kind(instance.get("agentspec_uid")) != "runtime-agent":
            raise HTTPException(status_code=403, detail=MENTION_AS_DEPLOYED)
        owner = runtime_owner_uid()
        if not owner or owner != poster.uid:
            raise HTTPException(status_code=403, detail=MENTION_OF_ITS_OWNER)
        return _in_the_name_of(instance, poster)
    try:
        await ensure_principal_token(deployment, None)
    except PrincipalTokenMissing as missing:
        raise _refused(SessionRefused(403, str(missing))) from None
    return _in_the_name_of(instance, poster)


def _mention_in_hand(poster: Caller) -> None:
    """Say the request under way is a mention's: no token is the request's
    person's, and its turns are posted by the poster the mention names.
    """
    from agent_runtimes.agents.sessions import set_request_channel, set_request_poster
    from agent_runtimes.context.identities import set_request_user_jwt

    set_request_user_jwt(None)
    set_request_poster(poster)
    set_request_channel("")


def _mention_key(poster: Caller, external_event_id: str) -> str:
    """What names a mention's turn: its event alone, never a header."""
    from agent_runtimes.agents.external_turns import TurnConflict, key_of

    try:
        key = key_of(poster, "", external_event_id)
    except TurnConflict as conflict:
        raise HTTPException(status_code=422, detail=conflict.reason) from None
    if not key:
        raise HTTPException(status_code=422, detail="A mention's turn has an id.")
    return key


async def open_mentioned(
    agent_uid: str,
    body: StartSessionRequest,
    request: Request,
    *,
    poster: Caller,
    runs_on: Dict[str, Any],
) -> Any:
    """
    Open a session for the poster a verified mention token names.

    Parameters
    ----------
    agent_uid : str
        The agent mentioned: a deployment this runtime serves, or the agent
        its owner runs here with no deployment.
    body : StartSessionRequest
        The opening: the mention as its opener, its turn's id.
    request : Request
        The A2A request. Its credential is the mention token, already
        verified: it is not read here.
    poster : Caller
        The person the token names, built from its claims alone.
    runs_on : dict
        ``{kind: session, address: S}``, the session the agent was named in.

    Returns
    -------
    StreamingResponse
        The opening's AG-UI stream.

    Raises
    ------
    HTTPException
        When the agent is not here, holds no token of its principal, or
        serves no deployment and is mentioned by another than its owner.
    """
    from agent_runtimes.agents.sessions import SessionRefused, session_app

    agent_id, _ = _agent_of(agent_uid)
    try:
        app, instance = session_app(agent_id)
    except SessionRefused as refused:
        raise _refused(refused) from None
    _check_instance(body, agent_id, app, instance)
    _mention_in_hand(poster)
    acts_as = await _mentioned_acts_as(instance, poster)
    return await _opened(
        agent_id,
        app,
        instance,
        body,
        request,
        Authorized(poster, app),
        "",
        acts_as,
        _mention_key(poster, body.external_event_id),
        runs_on,
    )


async def continue_mentioned(
    agent_uid: str,
    session_uid: str,
    body: SessionMessageRequest,
    *,
    poster: Caller,
    runs_on: Dict[str, Any],
) -> Any:
    """
    Run the next turn of the session an earlier mention opened for the same poster.

    Parameters
    ----------
    agent_uid : str
        The agent mentioned.
    session_uid : str
        The session to continue.
    body : SessionMessageRequest
        The mention as the turn's text, its turn's id.
    poster : Caller
        The person the verified mention token names.
    runs_on : dict
        ``{kind: session, address: S}``, the session the agent was named in.

    Returns
    -------
    StreamingResponse or None
        The turn's AG-UI stream; ``None`` when this runtime holds no such
        session of this agent opened by this poster, or when its turn runs or
        waits for somebody: a new one is opened. An agent asked while it waits
        for the one that asks answers, and no ask answers a question put to a
        person.

    Raises
    ------
    HTTPException
        409 when the session is the poster's but no mention in ``S`` opened it.
    """
    from agent_runtimes.agents.sessions import (
        SessionBusy,
        SessionRefused,
        session_of,
    )

    agent_id, _ = _agent_of(agent_uid)
    live = session_of(session_uid)
    if live is None or live.agent_id != agent_id or not live.answers_to(poster):
        return None
    if dict(live.runs_on or {}) != runs_on:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Session {session_uid} was not opened by a mention in "
                f"{runs_on.get('address')}: send no contextId to open one."
            ),
        )
    if live.turn != "idle":
        return None
    _mention_in_hand(poster)
    acts_as = await _mentioned_acts_as(live.instance, poster)

    def starts(head: str) -> Any:
        """Start the turn at once, unless another took it while this one
        was prepared: an ask answers nothing it waits for.
        """
        if live.turn != "idle":
            raise SessionBusy(f"Session {live.uid} took another turn.")
        live.acts_as = acts_as
        return live.message(body.text, bearer="", head=head)

    key = _mention_key(poster, body.external_event_id)
    try:
        return await _turn_started(live, body, key, starts)
    except SessionBusy:
        return None
    except SessionRefused as refused:
        raise _refused(refused) from None


@router.get("/{agent_uid}/sessions")
async def list_sessions(
    agent_uid: str,
    request: Request,
    state: str = "",
    locality: str = "",
    q: str = "",
    limit: int = 50,
    everyone: bool = False,
) -> Dict[str, Any]:
    """The caller's sessions of the agent, most recently active first:
    each with its address, locality, scope, name, state, turns, usage and
    times — and, for one this runtime holds, its turn phase and what it
    asks. ``?state=open|paused``, ``?locality=local|cloud``, ``?q=`` on the
    name, ``?limit=`` (50, at most 200).

    ``?everyone=true``: every person's sessions of the agent, for its owner
    alone (`_owns_the_agent`; 403 for anybody else), each said with whose it
    is (``owner_uid``), ``yours`` and ``joinable`` (another person's: the
    owner joins it, to read and post in it).

    After a person's own come the sessions of the agent **shared with
    them** (`_shared_sessions`), as the platform says them: each with
    whose it is (``owner_uid``), ``yours: false``, ``joinable``,
    ``shared: true`` and who shared it (``shared_by_uid``).
    """
    from agent_runtimes.agents.sessions import (
        SessionRefused,
        check_state,
        scope_for,
        scope_of,
        session_app,
        session_of,
    )
    from agent_runtimes.sessions import SessionsRefused

    agent_id, sessions = _agent_of(agent_uid)
    try:
        wanted = check_state(state) if state else ""
    except SessionRefused as refused:
        raise _refused(refused) from None
    authorized = await _caller_of(agent_id, request)
    if everyone:
        try:
            _, instance = session_app(agent_id)
        except SessionRefused as refused:
            raise _refused(refused) from None
        if not await _owns_the_agent(authorized, instance, _bearer(request)):
            raise HTTPException(status_code=403, detail=NOT_THE_AGENTS_OWNER)
    try:
        kept = await sessions.list(
            scope=None if everyone else scope_for(authorized.caller),
            locality=locality or None,
        )
    except SessionsRefused as refused:
        raise _sessions_refused(refused) from None
    mine = scope_of(authorized.caller)
    listed: List[Dict[str, Any]] = []
    for info in kept:
        live = session_of(info.session_uid)
        if live is not None and live.agent_id == agent_id:
            said = live.describe()
        else:
            said = {**info.as_dict(), "held": False, "turn": "idle"}
        if everyone:
            yours = info.scope == mine
            said = (
                {**said, "owner_uid": info.scope, "joinable": False}
                if yours or authorized.caller.kind == "local"
                else _joinable(said, info.scope)
            )
            said["yours"] = yours
        if wanted and said["state"] != wanted:
            continue
        if q and q.lower() not in str(said.get("name") or "").lower():
            continue
        listed.append(said)
    if not everyone and locality in ("", "cloud"):
        seen = {
            str(said.get("session_uid") or said.get("uid") or "") for said in listed
        }
        for said in await _shared_sessions(
            agent_id, sessions, authorized.caller, _bearer(request)
        ):
            if str(said.get("session_uid") or said.get("uid") or "") in seen:
                continue
            if wanted and said["state"] != wanted:
                continue
            if q and q.lower() not in str(said.get("name") or "").lower():
                continue
            listed.append(said)
    return {"sessions": listed[: max(1, min(int(limit or 50), 200))]}


async def _shared_sessions(
    agent_id: str, sessions: Any, caller: Caller, bearer: str
) -> List[Dict[str, Any]]:
    """The sessions of an agent shared with a person, as this runtime holds
    or keeps them: the platform says which (`sessions.shared.shared_rows`),
    the runtime what each is. One this runtime neither holds nor keeps is
    left out: it is not joined here.

    Parameters
    ----------
    agent_id : str
        The agent, as this runtime names it.
    sessions : SessionsCapability
        The agent's sessions.
    caller : Caller
        Who lists: a person alone is shared anything.
    bearer : str
        Their own token, ``""`` for none.

    Returns
    -------
    list of dict
        Each as `list_sessions` says a joinable one, with ``yours: False``,
        ``shared: True``, ``shared_by_uid`` and ``shared_level``.
    """
    from agent_runtimes.agents.sessions import scope_of, session_of
    from agent_runtimes.sessions import SessionsRefused
    from agent_runtimes.sessions.shared import shared_rows

    if caller.kind != "person" or not caller.uid or not bearer:
        return []
    mine = scope_of(caller)
    shared: List[Dict[str, Any]] = []
    for row in await shared_rows(sessions.agent_uid, caller.uid, bearer):
        uid = str(row.get("uid") or "").upper()
        live = session_of(uid)
        if live is not None and live.agent_id == agent_id:
            said, scope = dict(live.describe()), live.scope
        else:
            try:
                info = await sessions.find(uid)
            except SessionsRefused:
                info = None
            if info is None:
                continue
            said, scope = {**info.as_dict(), "held": False, "turn": "idle"}, info.scope
        if scope == mine:
            continue
        shared.append(
            {
                **_joinable(said, scope),
                "yours": False,
                "shared": True,
                "shared_by_uid": str(row.get("shared_by_uid") or ""),
                "shared_level": str(row.get("shared_level") or ""),
            }
        )
    return shared


@router.get("/{agent_uid}/sessions/{session_uid}")
async def get_session(
    agent_uid: str, session_uid: str, request: Request
) -> Dict[str, Any]:
    """One session's details: as this runtime holds it, or as its store keeps it.

    The agent's owner reads another person's, said ``joinable`` with whose
    it is (``owner_uid``); a person's own session of another account's
    agent is said with ``owner_can_read``.
    """
    from agent_runtimes.agents.sessions import session_of
    from agent_runtimes.sessions import SessionsRefused

    agent_id, sessions = _agent_of(agent_uid)
    live = session_of(session_uid)
    if live is not None and live.agent_id == agent_id:
        live, reader, joinable = await _held_for_reading(
            agent_uid, session_uid, request
        )
        if joinable:
            return {
                **_joinable(dict(live.describe()), live.scope),
                **_shared_marks(live.address, reader),
            }
        described = dict(live.describe())
        # Its harness's row, with the vendor's own session id when the
        # adapter exposes it: what `agent sessions show` prints.
        shield = live._shield()
        if shield is not None and hasattr(shield, "harness_row"):
            described["harness_session"] = await shield.harness_row(session_uid)
        return described
    authorized, scope, joinable, instance = await _kept_for(
        agent_id, agent_uid, session_uid, request
    )
    try:
        info = await sessions.get(session_uid, scope=scope)
    except SessionsRefused as refused:
        raise _sessions_refused(refused) from None
    said = {**info.as_dict(), "held": False, "turn": "idle"}
    if joinable:
        return {
            **_joinable(said, info.scope),
            **_shared_marks(info.address, authorized.caller),
        }
    return _told_owner_reads(said, instance, authorized.caller)


class NameRequest(BaseModel):
    """A session's name, the person's."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field("", description="At most 200 characters; empty takes it back")

    @model_validator(mode="before")
    @classmethod
    def _mode_is_fixed(cls, data: Any) -> Any:
        """A session's mode is never changed: said in a sentence, not as an unknown field."""
        if isinstance(data, dict) and "mode" in data:
            raise ValueError(
                "A session's mode is said when it is created and fixed for its "
                "life: fork the session into the other mode "
                "(`agent sessions fork <address> --mode team|session`)."
            )
        return data


@router.put("/{agent_uid}/sessions/{session_uid}")
async def rename_session(
    agent_uid: str, session_uid: str, body: NameRequest, request: Request
) -> Dict[str, Any]:
    """Rename a session: at most 200 characters, 422 over it. Its mode is
    fixed: a body that says one is refused (422) in a sentence.
    """
    from agent_runtimes.agents.principal import launched_for
    from agent_runtimes.agents.sessions import SessionRefused, scope_for, session_of
    from agent_runtimes.sessions import SessionsRefused
    from agent_runtimes.sessions.platform import credentials_of, report, report_with

    agent_id, sessions = _agent_of(agent_uid)
    live = session_of(session_uid)
    if live is not None and live.agent_id == agent_id:
        live, bearer = await _held(agent_uid, session_uid, request, joins=False)
        try:
            renamed = dict(await live.rename(body.name))
        except SessionRefused as refused:
            raise _refused(refused) from None
        # On Datalayer, the Operator's session takes the new name at once.
        report(live, bearer or "", name=live.name)
        return renamed
    authorized = await _caller_of(agent_id, request)
    try:
        info = await sessions.rename(
            session_uid, body.name, scope=scope_for(authorized.caller)
        )
    except SessionsRefused as refused:
        raise _sessions_refused(refused) from None
    bearer = bearer_of(request.headers.get("authorization")) or ""
    report_with(
        info.session_uid,
        credentials_of(authorized.caller, bearer, launched_for()),
        name=info.name,
    )
    return {**info.as_dict(), "held": False, "turn": "idle"}


@router.delete("/{agent_uid}/sessions/{session_uid}")
async def delete_session(
    agent_uid: str, session_uid: str, request: Request
) -> Dict[str, Any]:
    """End a session and delete it for good, answering its conversation
    exported (the same JSON as ``GET …/conversation``): whoever ends a
    session gets its conversation in one call, and nothing of it stays here.
    One this runtime holds is ended first (what runs is cancelled, its code's
    ``end`` runs); a paused one kept in the store alone is deleted from it.

    On a cloud runtime a **person's** end, and that of a session that came
    through a deployment (its **principal's**, a **host's**), goes through
    Runtimes (`_ended_through_runtimes`): the
    Operator ends the session, exports the conversation from here with the
    runtime's own token and keeps it, and the caller is answered what the
    Operator answered. The platform's own call deletes here and answers the
    export: one writer of the ended conversation.
    """
    from agent_runtimes.agents.principal import launched_for
    from agent_runtimes.agents.sessions import SessionRefused, scope_for, session_of
    from agent_runtimes.sessions import SessionsRefused
    from agent_runtimes.sessions.platform import credentials_of, credentials_of_call

    agent_id, sessions = _agent_of(agent_uid)
    live = session_of(session_uid)
    if live is not None and live.agent_id == agent_id:
        live, bearer, caller = await _held_by(
            agent_uid, session_uid, request, joins=False
        )
        credentials = credentials_of_call(live, caller, bearer or "")
        if credentials:
            return await _ended_through_runtimes(
                session_uid, credentials, _ended_by(caller)
            )
        try:
            return await live.end()
        except SessionRefused as refused:
            raise _refused(refused) from None
    authorized = await _caller_of(agent_id, request)
    bearer = bearer_of(request.headers.get("authorization")) or ""
    # One that came through a deployment is the one's this runtime was launched for.
    credentials = credentials_of(authorized.caller, bearer, launched_for())
    if credentials:
        try:
            # Theirs, kept here: else not said to exist, whatever the Operator knows.
            await sessions.get(session_uid, scope=scope_for(authorized.caller))
        except SessionsRefused as refused:
            raise _sessions_refused(refused) from None
        return await _ended_through_runtimes(
            session_uid, credentials, _ended_by(authorized.caller)
        )
    try:
        exported = await sessions.delete(
            session_uid, scope=scope_for(authorized.caller)
        )
    except SessionsRefused as refused:
        raise _sessions_refused(refused) from None
    # Paused here, or let go of: what it used of its limits goes with it.
    from agent_runtimes.guardrails.session_use import session_uses

    session_uses().forget(session_uid)
    return exported


class ForkRequest(BaseModel):
    """Where to cut a fork, and what to call it."""

    at: Optional[int] = Field(
        None,
        ge=0,
        description="How many of its messages the fork keeps; all of them unsaid",
    )
    model_config = ConfigDict(extra="forbid")

    name: str = Field("", description="The fork's name; the source's unsaid")
    mode: str = Field(
        "", description="The fork's mode, `team` or `session`; the source's unsaid"
    )


async def _within_budget(source: Any, operation: str, caller: Caller) -> None:
    """One more ``operation`` of ``caller``'s within the hour's budget, or
    429 in a sentence naming when it resets — said in the source session's
    record first when this runtime holds it.
    """
    from agent_runtimes.agents.sessions import (
        SessionRefused,
        refused_by_budget,
        spend_budget,
    )

    try:
        spend_budget(operation, caller)
    except SessionRefused as refused:
        if source is not None:
            await refused_by_budget(source, operation, caller, refused)
        raise _refused(refused) from None


@router.post("/{agent_uid}/sessions/{session_uid}/fork", status_code=201)
async def fork_session(
    agent_uid: str, session_uid: str, body: ForkRequest, request: Request
) -> Dict[str, Any]:
    """Fork a session: a new session of the same agent, open, sharing the
    history up to ``at`` messages (all of them unsaid) rather than copying
    it, in the mode said (its source's unsaid); the source goes on as it was.
    """
    from agent_runtimes.agents.principal import launched_for
    from agent_runtimes.agents.sessions import (
        SessionRefused,
        run_hooks,
        scope_for,
        session_of,
    )
    from agent_runtimes.sessions import SessionsRefused
    from agent_runtimes.sessions.platform import (
        credentials_of,
        credentials_of_session,
        fork_opening,
        opening_of,
        opening_of_kept,
        post_opening,
    )

    agent_id, sessions = _agent_of(agent_uid)
    live = session_of(session_uid)
    if live is not None and live.agent_id == agent_id:
        live, bearer = await _held(agent_uid, session_uid, request, joins=False)
        caller, scope = live.opened_by, live.scope
        _nothing_kept_of(caller)
        await _within_budget(live, "fork", caller)
        try:
            await live._sync()
        except SessionRefused as refused:
            raise _refused(refused) from None
        source = opening_of(live)
        credentials = credentials_of_session(live, bearer or "")
    else:
        authorized = await _caller_of(agent_id, request)
        caller, scope = authorized.caller, scope_for(authorized.caller)
        _nothing_kept_of(caller)
        try:
            kept = await sessions.get(session_uid, scope=scope)
        except SessionsRefused as refused:
            raise _sessions_refused(refused) from None
        await _within_budget(None, "fork", caller)
        source = opening_of_kept(kept.agent_uid, kept.session_uid, kept.metadata)
        credentials = credentials_of(
            caller,
            bearer_of(request.headers.get("authorization")) or "",
            launched_for(),
        )
    try:
        forked = await sessions.fork(
            session_uid,
            at=body.at,
            name=body.name,
            scope=scope,
            mode=body.mode or None,
        )
    except SessionsRefused as refused:
        raise _sessions_refused(refused) from None
    if live is not None:
        try:
            await run_hooks("fork", live, {"to": forked.session_uid, "at": body.at})
        except SessionRefused as refused:
            raise _refused(refused) from None
    # On Datalayer a fork is a session like any other: the Operator's, before
    # it is answered — listed, renamed, ended and its conversation kept.
    if credentials:
        await post_opening(forked.address, fork_opening(source, forked), credentials)
    return {**forked.as_dict(), "held": False, "turn": "idle"}


@router.get("/{agent_uid}/sessions/{session_uid}/conversation")
async def export_conversation(
    agent_uid: str, session_uid: str, request: Request
) -> Dict[str, Any]:
    """Export a session's conversation whole: its address, details,
    revision, messages (`ModelMessagesTypeAdapter`'s JSON) and usage.

    The agent's owner reads another person's, said ``joinable`` with whose
    it is (``owner_uid``): within the owner's own export budget, its
    person's record and the agent's hooks untouched. A person's own session
    of another account's agent is said with ``owner_can_read``.
    """
    from agent_runtimes.agents.sessions import (
        SessionRefused,
        run_hooks,
        session_of,
    )
    from agent_runtimes.sessions import SessionsRefused

    agent_id, sessions = _agent_of(agent_uid)
    live = session_of(session_uid)
    held = live is not None and live.agent_id == agent_id
    if held:
        live, reader, joinable = await _held_for_reading(
            agent_uid, session_uid, request
        )
        scope, instance = live.scope, live.instance
        _nothing_kept_of(live.opened_by)
        if joinable:
            # The owner's read: counted against the owner, said in nobody's record.
            await _within_budget(None, "export", reader)
            try:
                await live._sync()
            except SessionRefused as refused:
                raise _refused(refused) from None
        else:
            caller = live.opened_by
            await _within_budget(live, "export", caller)
            try:
                await live._sync()
                await run_hooks(
                    "export",
                    live,
                    {"by": caller.uid, "messages": len(live.history.messages)},
                )
            except SessionRefused as refused:
                raise _refused(refused) from None
    else:
        authorized, scope, joinable, instance = await _kept_for(
            agent_id, agent_uid, session_uid, request
        )
        reader = authorized.caller
        _nothing_kept_of(reader)
        await _within_budget(None, "export", reader)
    try:
        exported = await sessions.export(session_uid, scope=scope)
    except SessionsRefused as refused:
        raise _sessions_refused(refused) from None
    whose = str((exported.get("details") or {}).get("scope") or "")
    if joinable:
        return {**exported, "owner_uid": whose, "joinable": True}
    if held and live is not None:
        reader = live.opened_by
    return _told_owner_reads(exported, instance, reader)


@router.put("/{agent_uid}/sessions/{session_uid}/conversation", status_code=201)
async def import_conversation(
    agent_uid: str, session_uid: str, request: Request, replace: bool = False
) -> Dict[str, Any]:
    """Import a session's conversation, as an export says it, under the
    address's session uid, as the caller's: a transfer landing, the Operator
    resuming one session. One kept here already is refused (409) unless
    ``?replace=true``; one this runtime holds open is refused (409). Another
    person's, held or kept, is not said to exist (404, as every route says
    it), but to the agent's owner.
    """
    from agent_runtimes.agents.sessions import (
        SessionRefused,
        scope_of,
        session_app,
        session_of,
    )
    from agent_runtimes.sessions import SessionsRefused
    from agent_runtimes.sessions.authors import authors_imported

    agent_id, sessions = _agent_of(agent_uid)
    authorized = await _caller_of(agent_id, request)
    _nothing_kept_of(authorized.caller)
    await _within_budget(None, "import", authorized.caller)
    exported = await _import_body(request)
    said = str(exported.get("session_uid") or "").upper()
    if said and said != session_uid.upper():
        raise HTTPException(
            status_code=422,
            detail=f"The export is of session {said}, not {session_uid}: import it under its own uid.",
        )
    live = session_of(session_uid)
    if live is not None and live.agent_id == agent_id:
        if not live.answers_to(authorized.caller) and not await _owns_the_agent(
            authorized, live.instance, _bearer(request)
        ):
            # Another person's is not said to exist, as every route says it.
            raise _not_kept(agent_uid, session_uid)
        raise HTTPException(
            status_code=409,
            detail=f"Session {agent_uid}:{session_uid} is held here: end it first.",
        )
    if authorized.caller.kind != "local":
        # Another person's, kept here, is never written over by an import —
        # the agent's owner's neither, who reads it alone.
        try:
            kept = await sessions.find(session_uid)
        except SessionsRefused as refused:
            raise _sessions_refused(refused) from None
        if kept is not None and kept.scope != scope_of(authorized.caller):
            try:
                _, instance = session_app(agent_id)
            except SessionRefused as refused:
                raise _refused(refused) from None
            if not await _owns_the_agent(authorized, instance, _bearer(request)):
                # Not said to exist to anybody but the agent's owner.
                raise _not_kept(agent_uid, session_uid)
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Session {agent_uid}:{session_uid} is kept here already, and is "
                    "not yours: import it under another uid."
                ),
            )
    try:
        # A person's import is theirs; the platform's (the Operator resuming
        # one session, the machine itself) keeps whose the export says it is.
        imported = await sessions.import_(
            {
                **exported,
                "session_uid": session_uid,
                "messages": authors_imported(
                    list(exported.get("messages") or []), authorized.caller
                ),
            },
            scope=scope_of(authorized.caller)
            if authorized.caller.kind != "local"
            else None,
            replace=replace,
            checked=authorized.caller.kind == "local",
        )
    except SessionsRefused as refused:
        raise _sessions_refused(refused) from None
    return {**imported.as_dict(), "held": False, "turn": "idle"}


@router.get("/{agent_uid}/conversations")
async def export_conversations(agent_uid: str, request: Request) -> Dict[str, Any]:
    """Every session of the agent, exported (the Operator pausing the
    runtime): ``{agent_uid, agent_spec_id, conversations: [<export>]}``. The
    platform's route, never a person's.
    """
    from agent_runtimes.agents import sessions as held_sessions
    from agent_runtimes.sessions import SessionsRefused

    await _platform_only(request)
    agent_id, sessions = _agent_of(agent_uid)
    for live in list(held_sessions._SESSIONS.values()):
        if live.agent_id == agent_id:
            await live._sync()
    try:
        return await sessions.export_all()
    except SessionsRefused as refused:
        raise _sessions_refused(refused) from None


@router.put("/{agent_uid}/conversations")
async def import_conversations(
    agent_uid: str, request: Request, replace: bool = False
) -> Dict[str, Any]:
    """Every session of an export imported (the Operator resuming the
    runtime), each one that was open held again by this runtime, where it
    runs said again (`_held_again`): ``{imported: [<session>]}``, each with
    ``held`` and, not held, why (``not_held``) — a session its person had
    paused comes back paused, held by nobody, and says no reason. The
    platform's route, never a person's.
    """
    from agent_runtimes.sessions import SessionsRefused

    await _platform_only(request)
    agent_id, sessions = _agent_of(agent_uid)
    exported = await _import_body(request)
    try:
        imported = await sessions.import_all(exported, replace=replace)
    except SessionsRefused as refused:
        raise _sessions_refused(refused) from None
    held = await _held_again(agent_id, sessions, imported)
    return {
        "imported": [{**one.as_dict(), **held[one.session_uid]} for one in imported]
    }


#: Why a visitor's session an import gave back is held by nobody.
VISITORS_RESUME_THEIR_OWN = (
    "A visitor's session is resumed by its visitor, while this runtime keeps it."
)


async def _held_again(
    agent_id: str, sessions: Any, imported: List[Any]
) -> Dict[str, Dict[str, Any]]:
    """The sessions an import gave back, held again by this runtime with
    nobody there, all at once: each one that was open as its opener's, as a
    person's resume holds it (`held_from_store`), open, where it runs said
    again (`LiveSession.resume_with_nobody_there`). One its person had
    paused stays kept, paused, held by nobody.

    One that cannot be held again — its opener not said, a signed user
    only its page hands over, a hook's refusal — is said paused in its
    store, with why: its person resumes it themselves, and nothing says it
    runs where nothing holds it.

    Parameters
    ----------
    agent_id : str
        The agent the sessions are of.
    sessions : SessionsCapability
        The agent's store.
    imported : list of SessionInfo
        The sessions, as the import kept them.

    Returns
    -------
    dict
        By session uid: ``{held: True, state: open, runs_on}``, or
        ``{held: False}`` with ``state: paused`` and ``not_held``, why, for
        one that was open.
    """
    from agent_runtimes.agents.sessions import (
        SessionRefused,
        held_from_store,
        session_app,
    )
    from agent_runtimes.guardrails.credentials import redact
    from agent_runtimes.sessions import SessionsRefused

    async def hold(kept: Any) -> Dict[str, Any]:
        """One session held again, or why not."""
        try:
            app, instance = session_app(agent_id)
            opener = _opener_said(kept)
            if opener.kind in ("visitor", "embed"):
                raise SessionRefused(404, VISITORS_RESUME_THEIR_OWN)
            live = await held_from_store(
                agent_id=agent_id,
                app=app,
                instance=instance,
                opened_by=opener,
                acts_as=_in_the_name_of(instance, opener),
                uid=kept.session_uid,
                # Nobody is there to hand a signed user over: an agent that
                # takes one is resumed from its page.
                user=_signed_user(app, instance, None),
            )
            await live.resume_with_nobody_there()
        except (SessionRefused, HTTPException) as refused:
            why = str(getattr(refused, "reason", "") or getattr(refused, "detail", ""))
        except Exception as error:  # noqa: BLE001 - said of this session, the others held
            logger.exception(
                "Session %s was not held again after its import.", kept.session_uid
            )
            why = f"It could not be opened again: {redact(str(error))}"
        else:
            return {"held": True, "state": live.state, "runs_on": dict(live.runs_on)}
        try:
            await sessions.set_details(kept.session_uid, state="paused")
        except SessionsRefused as refused:
            logger.warning(
                "Session %s was not said paused in its store: %s",
                kept.session_uid,
                refused.reason,
            )
        return {"held": False, "state": "paused", "not_held": why}

    said: Dict[str, Dict[str, Any]] = {
        one.session_uid: {"held": False} for one in imported
    }
    opened = [one for one in imported if one.state == "open"]
    if not opened:
        return said
    _prune()
    for one, answer in zip(opened, await asyncio.gather(*(hold(k) for k in opened))):
        said[one.session_uid] = answer
    return said


class SwapRequest(BaseModel):
    """Which agentspec the session goes on with."""

    agent: str = Field(
        ...,
        description="An agentspec of this runtime: a harness agent or a framework agent",
    )


@router.post("/{agent_uid}/sessions/{session_uid}/agent")
async def swap_agent(
    agent_uid: str, session_uid: str, body: SwapRequest, request: Request
) -> Dict[str, Any]:
    """Swap the session's agent in place: refused while a turn runs
    or the harness is still loading (409); the current harness's process
    ended, its row kept; the new agent bound through configure-from-spec —
    a harness or a framework agent alike; the conversation carried, the
    sentence of what carries appended to it and read by the new agent with
    its first turn; the session's Rules carried, its *always* answers
    dropped, the organization's policy pulled for the new harness before its
    first turn, fail closed; ``swapped`` in the record.
    """
    from agent_shield.saas import PolicyUnavailable

    from agent_runtimes.adapters.acp_agent import HarnessRefused
    from agent_runtimes.agents.session_carry import carry_policy
    from agent_runtimes.agents.sessions import SessionRefused, rebind, run_hooks
    from agent_runtimes.guardrails.shield_policy import policies_in_force

    live, bearer = await _held(agent_uid, session_uid, request)
    try:
        target = live.swap_target(body.agent)
        carried = carry_policy().swap(live, target)
        facts = {
            "from_agent": live.agent_spec,
            "to_agent": target["agent"],
            "from_harness": live.harness,
            "to_harness": target["harness"],
            "at_turn": live.turns,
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
                f"Session {session_uid} was not swapped to {target['agent']}: {refused.detail}",
            ) from None
        answer = await live.swapped_to(target, carried)
        # The `swapped` row is on the record when the swap is answered.
        await live.recorder.settled(live.uid)
        return answer
    except SessionRefused as refused:
        raise _refused(refused) from None


@router.get("/{agent_uid}/sessions/{session_uid}/messages")
async def session_thread(
    agent_uid: str, session_uid: str, request: Request
) -> Dict[str, Any]:
    """What a session's conversation holds, as AG-UI messages: what a page
    that reloaded draws again, for the caller that opened it — an embed's
    visit, with a token renewed for it — with its ``state`` (open or
    paused). A session this runtime no longer holds, or somebody else's, is
    a 404.

    The agent's owner reads another person's, held here or kept in the
    store (open or paused), said ``joinable`` with whose it is
    (``owner_uid``). A person's own session of another account's agent is
    said with ``owner_can_read``.

    Each of the person's messages says who posted it: ``author``
    (``{kind, uid, name, handle}``, ``null`` for one kept before authors
    were stamped) and AG-UI's ``name``, the author's (`sessions.thread_of`).
    """
    from agent_runtimes.agents.sessions import (
        SessionRefused,
        scope_of,
        session_app,
        session_of,
        thread_of,
    )
    from agent_runtimes.sessions import SessionsRefused

    agent_id, sessions = _agent_of(agent_uid)
    live = session_of(session_uid)
    if live is not None and live.agent_id == agent_id:
        live, reader, joinable = await _held_for_reading(
            agent_uid, session_uid, request
        )
        if reader.kind == "attached":
            # Bounded: what follows the last message it read.
            from agent_runtimes.sessions.attached import AttachedRefused, read_since

            try:
                return read_since(live, str(request.query_params.get("since") or ""))
            except AttachedRefused as refused:
                raise HTTPException(
                    status_code=refused.status, detail=refused.reason
                ) from None
        said = {
            "uid": live.uid,
            "address": live.address,
            "state": live.state,
            "messages": live.thread(),
        }
        if joinable:
            return {
                **said,
                "owner_uid": live.scope,
                "joinable": True,
                **_shared_marks(live.address, reader),
            }
        return _told_owner_reads(said, live.instance, live.opened_by)
    # Not held: the agent's owner, or somebody it is shared with, reads it from the store.
    authorized = await _caller_of(agent_id, request)
    try:
        _, instance = session_app(agent_id)
    except SessionRefused as refused:
        raise _refused(refused) from None
    if not await _joins(
        authorized, instance, _bearer(request), sessions.address_of(session_uid)
    ):
        raise _not_kept(agent_uid, session_uid)
    try:
        info = await sessions.get(session_uid)
        conversation = await sessions.conversation(session_uid)
    except SessionsRefused as refused:
        raise _sessions_refused(refused) from None
    yours = info.scope == scope_of(authorized.caller)
    return {
        "uid": info.session_uid,
        "address": info.address,
        "state": info.state,
        "messages": thread_of(conversation.messages),
        "owner_uid": info.scope,
        "joinable": not yours and authorized.caller.kind != "local",
        **_shared_marks(info.address, authorized.caller),
    }


@router.get("/{agent_uid}/sessions/{session_uid}/context-table")
async def session_context_table(
    agent_uid: str, session_uid: str, request: Request, show_context: bool = True
) -> Dict[str, Any]:
    """One session's context, as the grid `/context` prints: its agent's own
    part (instructions, tool definitions, model, context window) and that
    session's conversation and usage alone — never another session's nor
    what the agent holds in memory across them, so an agent that serves a
    deployment answers it too.

    Read by whoever reads the session's messages: its own person, held or
    kept; the agent's owner and the people it is shared with, said
    ``joinable``. A session this runtime does not keep, or somebody else's,
    is a 404.
    """
    from agent_runtimes.agents.sessions import session_of
    from agent_runtimes.context.session import SessionUsage, get_agent_context_snapshot
    from agent_runtimes.context.usage import get_usage_tracker
    from agent_runtimes.sessions import SessionsRefused

    agent_id, sessions = _agent_of(agent_uid)
    live = session_of(session_uid)
    if live is not None and live.agent_id == agent_id:
        live, _, joinable = await _held_for_reading(agent_uid, session_uid, request)
        info, messages, turns = live.info, list(live.messages), live.turns
    else:
        _, scope, joinable, _ = await _kept_for(
            agent_id, agent_uid, session_uid, request
        )
        try:
            info = await sessions.get(session_uid, scope=scope)
            conversation = await sessions.conversation(session_uid, scope=scope)
        except SessionsRefused as refused:
            raise _sessions_refused(refused) from None
        messages, turns = list(conversation.messages), info.turns
    used = dict(info.usage or {})
    snapshot = get_agent_context_snapshot(
        agent_id,
        session_messages=messages,
        session_usage=SessionUsage(
            input_tokens=int(used.get("input_tokens") or 0),
            output_tokens=int(used.get("output_tokens") or 0),
            requests=int(used.get("requests") or 0),
            tool_calls=int(used.get("tool_calls") or 0),
            turns=int(turns or 0),
        ),
    )
    if snapshot is None:
        raise HTTPException(
            status_code=404, detail=f"No agent {agent_uid} is on this runtime."
        )
    return {
        "address": info.address,
        "agentId": agent_id,
        "model": get_usage_tracker().get_model(agent_id) or None,
        "contextWindow": snapshot.context_window,
        "joinable": joinable,
        "table": snapshot.to_text(show_context=show_context),
    }


async def _presence_role(live: Any, authorized: Authorized, bearer: str) -> str:
    """The role a caller is present with in a held session
    (`sessions.presence`): ``owner`` for the agent's owner as the platform
    says it (`_owns_the_agent`: an organization's administrator of its
    deployment included), ``collaborator`` for anybody else. When IAM does
    not answer, the session's own reading (`LiveSession.presence_role`).
    """
    from agent_runtimes.sessions.presence import COLLABORATOR, OWNER

    caller = authorized.caller
    if caller.kind == "local":
        return OWNER
    if caller.kind != "person" or not caller.uid:
        return COLLABORATOR
    try:
        owns = await _owns_the_agent(authorized, live.instance, bearer)
    except HTTPException:
        return str(live.presence_role(caller))
    return OWNER if owns else COLLABORATOR


@router.get("/{agent_uid}/sessions/{session_uid}/presence")
async def session_presence(
    agent_uid: str, session_uid: str, request: Request
) -> Dict[str, Any]:
    """Who is in a session now, and from where (`sessions.presence`): each
    person once, the owner first, with their role (``owner`` or
    ``collaborator``), the channels they are connected from (``web``,
    ``cli``, ``slack``…), since when and when last heard. Identity, role
    and channel only: never an address, a user agent nor a token.

    Read by whoever reads the session (`_held_for_reading`): its person, the
    agent's owner and the people it is shared with; 404 for anybody else. A
    session this runtime keeps and does not hold (paused) has nobody in it.
    The same list is told on the session's ui socket as it changes: a
    ``meta`` op of id ``presence``.

    ``away`` lists the session's attached agents that are not present (no
    wait held for a minute): each as in ``people``, with ``away: true``. An
    agent in it is not mentionable now.
    """
    from agent_runtimes.agents import sessions as live_sessions
    from agent_runtimes.sessions import SessionsRefused

    agent_id, sessions = _agent_of(agent_uid)
    live = live_sessions.session_of(session_uid)
    away: List[Dict[str, Any]] = []
    if live is not None and live.agent_id == agent_id:
        live, _, joinable = await _held_for_reading(agent_uid, session_uid, request)
        address, held = live.address, True
        people = live_sessions.PRESENCE.people(session_uid)
        away = live_sessions.PRESENCE.away(session_uid)
    else:
        _, scope, joinable, _ = await _kept_for(
            agent_id, agent_uid, session_uid, request
        )
        try:
            info = await sessions.get(session_uid, scope=scope)
        except SessionsRefused as refused:
            raise _sessions_refused(refused) from None
        address, held, people = info.address, False, []
    return {
        "address": address,
        "session_uid": session_uid,
        "held": held,
        "joinable": joinable,
        "connected": len(people),
        "people": people,
        "away": away,
    }


@router.get("/{agent_uid}/presence")
async def agent_presence(agent_uid: str, request: Request) -> Dict[str, Any]:
    """Who is in each session of the agent this runtime holds, now
    (`sessions.presence`): for the agent's owner, every session anybody is
    in; for anybody else, the sessions they opened (a session shared with
    them is read one at a time, ``…/sessions/{uid}/presence``). A session
    nobody is in is not listed. What a sessions table shows as *n
    connected*, read once per agent.
    """
    from agent_runtimes.agents import sessions as live_sessions

    agent_id, _ = _agent_of(agent_uid)
    authorized = await _caller_of(agent_id, request)
    _, instance = live_sessions.session_app(agent_id)
    try:
        owns = await _owns_the_agent(authorized, instance, _bearer(request))
    except HTTPException:
        owns = False
    listed: Dict[str, Any] = {}
    for uid in live_sessions.PRESENCE.sessions():
        live = live_sessions.session_of(uid)
        if live is None or live.agent_id != agent_id:
            continue
        if not owns and not live.answers_to(authorized.caller):
            continue
        people = live_sessions.PRESENCE.people(uid)
        if people:
            listed[uid] = {
                "address": live.address,
                "connected": len(people),
                "people": people,
            }
    return {"agent_uid": agent_uid, "sessions": listed}


@router.post("/{agent_uid}/sessions/{session_uid}/messages")
async def session_message(
    agent_uid: str, session_uid: str, body: SessionMessageRequest, request: Request
) -> Any:
    """A message: the next turn, or the answer to what the agent asked."""
    live, bearer, caller = await _held_by(agent_uid, session_uid, request, shared=True)
    if caller.kind == "attached":
        # Kept and told, never a turn: an attached agent's post triggers
        # nothing (`sessions.attached`).
        from agent_runtimes.sessions.attached import AttachedRefused, post

        try:
            return await post(live, caller, body.text, body.external_event_id)
        except AttachedRefused as refused:
            raise HTTPException(
                status_code=refused.status, detail=refused.reason
            ) from None
    # Whoever drives it — who opened it, the agent's owner who joined it, or
    # somebody it is shared with (`_held_by`): their turns, named.
    return await message_turn(live, bearer, caller, body, request)


def _going_on(live: Any, stream: Any, body: Any) -> Any:
    """The stream of a turn just started, the turn let go on without its
    reader when its poster asked so (``goes_on``, `LiveSession.turn_goes_on`).
    """
    if body.goes_on:
        live.turn_goes_on()
    return stream


async def message_turn(
    live: Any,
    bearer: str,
    caller: Caller,
    body: SessionMessageRequest,
    request: Request,
) -> Any:
    """The next turn of a held session its caller drives, streamed; a host's
    retry (``external_event_id``) answered its original turn. What
    `session_message` runs.
    """
    return await _turn_of(
        live, bearer, body, _turn_key(caller, request, body.external_event_id)
    )


async def _turn_of(
    live: Any, bearer: str, body: SessionMessageRequest, turn_key: Optional[str]
) -> Any:
    """The next turn of a held session, streamed, once under ``turn_key``."""
    from agent_runtimes.agents.sessions import SessionRefused

    def starts(head: str) -> Any:
        return live.message(body.text, bearer=bearer, head=head)

    try:
        return await _turn_started(live, body, turn_key, starts)
    except SessionRefused as refused:
        raise _refused(refused) from None


async def _turn_started(
    live: Any,
    body: SessionMessageRequest,
    turn_key: Optional[str],
    starts: Callable[[str], Any],
) -> Any:
    """What ``starts`` starts, streamed, once under ``turn_key``: given the
    head of the stream, it starts the turn or raises, with nothing awaited.
    """
    if not turn_key:
        return _stream(_going_on(live, starts(live.session_event()), body))
    asked = {"session": live.uid, **body.model_dump()}
    known = await _peek_turn(turn_key, asked)
    if known is not None:
        return _replay(known)
    return await _external_turn(
        turn_key,
        asked,
        live,
        body.external_event_id,
        lambda head: _going_on(live, starts(head), body),
    )


@router.delete("/{agent_uid}/sessions/{session_uid}/attached/{attached_uid}")
async def session_attached_out(
    agent_uid: str, session_uid: str, attached_uid: str, request: Request
) -> Dict[str, Any]:
    """Take an attached agent out of a session now, once its invite was
    revoked at ai-agents: its ui socket closes and what it was handed ends.
    By the session's person or the agent's owner (`_held_by`); anybody
    else is answered as for a session not held here.
    """
    from agent_runtimes.sessions.attached import kick

    live, _, caller = await _held_by(agent_uid, session_uid, request)
    if caller.kind == "attached":
        raise HTTPException(
            status_code=403, detail="An attached agent takes nobody out."
        )
    return {"success": True, "removed": await kick(live, attached_uid)}


@router.post("/{agent_uid}/sessions/{session_uid}/press")
async def session_press(agent_uid: str, session_uid: str, request: Request) -> Any:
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

    live, _ = await _held(agent_uid, session_uid, request)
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


@router.post("/{agent_uid}/sessions/{session_uid}/page")
async def session_page(
    agent_uid: str, session_uid: str, body: SessionPageRequest, request: Request
) -> Any:
    """A widget's page run on its inputs: checked against its form
    — refused with 422 and the sentence — then its code's ``@app.page``, its
    outputs a ``CUSTOM`` event named ``agent.page``. Not a turn of the
    conversation: nothing is said in it.
    """
    from agent_runtimes.agents.sessions import SessionRefused

    live, _ = await _held(agent_uid, session_uid, request)
    try:
        return _stream(live.run_page(body.inputs, head=live.session_event()))
    except SessionRefused as refused:
        raise _refused(refused) from None


@router.post("/{agent_uid}/sessions/{session_uid}/mcp-apps/{server_id}/tools/call")
async def session_app_tool_call(
    agent_uid: str,
    session_uid: str,
    server_id: str,
    body: AppToolCall,
    request: Request,
) -> Dict[str, Any]:
    """A tool call an MCP App drawn in the session makes, relayed to the
    server the app came from and to no other (`mcp.apps.app_tool_call`):
    decided in the session, as a tool call of its turns is — its rules, the
    Shield's mediator, the person asked when they say so — with the token of
    whoever is in front of the app. Not a turn: nothing is said in the
    conversation. The body is MCP's ``tools/call`` params, ``{name,
    arguments}``; the answer the ``CallToolResult``, a refusal one marked
    ``isError``.
    """
    from agent_runtimes.agents.sessions import SessionRefused
    from agent_runtimes.mcp.apps import app_tool_call

    # Whoever writes in the session acts in it: its driver, the agent's owner
    # who joined, somebody it is shared with to write.
    live, bearer = await _held(agent_uid, session_uid, request, shared=True)
    try:
        return await relayed(
            live.acted_in(
                lambda: app_tool_call(
                    live.agent_id,
                    server_id,
                    body.name,
                    body.arguments,
                    bearer=live.run_token(bearer),
                    conversation=live.uid,
                )
            )
        )
    except SessionRefused as refused:
        raise _refused(refused) from None


@router.post("/{agent_uid}/sessions/{session_uid}/mcp-apps/{server_id}/resources/read")
async def session_app_resource_read(
    agent_uid: str,
    session_uid: str,
    server_id: str,
    body: AppResourceRead,
    request: Request,
) -> Dict[str, Any]:
    """An MCP App's page, or a resource the app asks for, read from the
    server the app came from (`mcp.apps.app_resource_read`). The body is
    MCP's ``resources/read`` params, ``{uri}``; the answer the
    ``ReadResourceResult``.
    """
    from agent_runtimes.agents.sessions import SessionRefused
    from agent_runtimes.mcp.apps import app_resource_read

    # Whoever writes in the session acts in it: its driver, the agent's owner
    # who joined, somebody it is shared with to write.
    live, bearer = await _held(agent_uid, session_uid, request, shared=True)
    try:
        return await relayed(
            live.acted_in(
                lambda: app_resource_read(
                    live.agent_id,
                    server_id,
                    body.uri,
                    bearer=live.run_token(bearer),
                    conversation=live.uid,
                )
            )
        )
    except SessionRefused as refused:
        raise _refused(refused) from None


@router.get("/{agent_uid}/sessions/{session_uid}/rules")
async def session_rules_in_force(
    agent_uid: str, session_uid: str, request: Request
) -> Dict[str, Any]:
    """What decides this session now: the policies in force,
    strictest first — the organization's from IAM, the agent's, the
    session's — and the rules the person added to it; ``unavailable`` the
    sentence when no policy can be read.
    """
    live, _ = await _held(agent_uid, session_uid, request)
    return live.rules_in_force()


@router.post("/{agent_uid}/sessions/{session_uid}/rules")
async def add_session_rule(
    agent_uid: str, session_uid: str, body: SessionRuleRequest, request: Request
) -> Dict[str, Any]:
    """Add or tighten a rule on the running session: in force at once,
    kept with the session, never below the organization's — a rule that
    would permit more is a 422 in a sentence. Answers what is in force now.
    """
    from agent_runtimes.agents.sessions import SessionRefused

    live, _ = await _held(agent_uid, session_uid, request)
    try:
        return await live.add_rule(body.model_dump(exclude_none=True))
    except SessionRefused as refused:
        raise _refused(refused) from None


@router.delete("/{agent_uid}/sessions/{session_uid}/rules/{name}")
async def remove_session_rule(
    agent_uid: str, session_uid: str, name: str, request: Request
) -> Dict[str, Any]:
    """Take a session rule back. Answers what is in force now."""
    from agent_runtimes.agents.sessions import SessionRefused

    live, _ = await _held(agent_uid, session_uid, request)
    try:
        return await live.remove_rule(name)
    except SessionRefused as refused:
        raise _refused(refused) from None


@router.put("/{agent_uid}/sessions/{session_uid}/settings")
async def session_settings(
    agent_uid: str, session_uid: str, body: SessionSettingsRequest, request: Request
) -> Any:
    """A settings change: checked against the agent's inputs, then kept."""
    from agent_runtimes.agents.sessions import SessionRefused

    live, _ = await _held(agent_uid, session_uid, request)
    try:
        return _stream(live.change_settings(body.values, head=live.session_event()))
    except SessionRefused as refused:
        raise _refused(refused) from None


@router.get("/{agent_uid}/sessions/{session_uid}/switches")
async def session_switches(
    agent_uid: str, session_uid: str, request: Request
) -> Dict[str, Any]:
    """What the conversation switched of its agent's MCP tools and skills.

    Only what it switched: the rest is as the agent has it. Read by whoever
    may drive the session — its visitor, its person — and nobody else.
    Beside them, ``mcp_read_only``: the tools that run without asking unless
    the conversation says they ask (`_switches_answer`).
    """
    live, _ = await _held(agent_uid, session_uid, request)
    return _switches_answer(live)


def _switches_answer(live: Any) -> Dict[str, Any]:
    """
    A conversation's switches, with the tools that run without asking by default.

    The tools of its agent's running servers (``mcp_read_only``): those the
    catalogue classes read only (`guardrails.read_only_tools`).
    """
    from agent_shield.rules.switches import SwitchRefused

    from agent_runtimes.agents import switches

    answer = live.switches.as_dict()
    try:
        answer["mcp_read_only"] = switches.read_only_of(
            switches.offered_of(live.agent_id)
        )
    except SwitchRefused:
        answer["mcp_read_only"] = {}
    return answer


@router.put("/{agent_uid}/sessions/{session_uid}/switches")
async def switch_in_session(
    agent_uid: str, session_uid: str, body: Dict[str, Any], request: Request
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
    from agent_shield.rules.switches import SwitchRefused

    from agent_runtimes.agents import switches

    live, _ = await _held(agent_uid, session_uid, request)
    try:
        live.switches.switch(body, switches.offered_of(live.agent_id))
    except SwitchRefused as refused:
        raise _refused(refused) from None
    return _switches_answer(live)


@router.post("/{agent_uid}/sessions/{session_uid}/window")
async def session_window(
    agent_uid: str, session_uid: str, body: SessionWindowRequest, request: Request
) -> Any:
    """A message from the page the agent sits in: its code's
    ``@app.window`` runs on it, streamed — what the code sends back is a
    ``window`` op on the session's ui socket (RU-W).
    """
    from agent_runtimes.agents.sessions import SessionRefused

    live, _ = await _held(agent_uid, session_uid, request)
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


@router.post("/{agent_uid}/sessions/{session_uid}/audio")
async def session_audio(
    agent_uid: str, session_uid: str, request: Request, language: str = ""
) -> Any:
    """The person spoke: the turn's sound as the body — WAV, FLAC,
    Ogg Opus or WebM, as its ``Content-Type`` says, at most a minute —
    read in the chunks it came in, heard, then the turn, streamed: its code's
    ``@app.audio`` with what was heard, or the words as the person's
    message, marked spoken. ``language`` is what it is said in (BCP 47),
    the one heard when unsaid. Nothing of the sound is kept.
    """
    from agent_runtimes.agents.sessions import SessionRefused

    live, bearer = await _held(agent_uid, session_uid, request)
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


@router.post("/{agent_uid}/sessions/{session_uid}/interrupt")
async def interrupt_session(
    agent_uid: str, session_uid: str, request: Request
) -> Dict[str, Any]:
    """The person spoke over the agent: what runs is
    cancelled, a client reading the turn told (``voice.interrupted``), its
    code's ``@app.interrupted`` run. Unlike Stop, it stays open for what is
    said next.
    """
    from agent_runtimes.agents.sessions import SessionRefused

    # Somebody the session is shared with interrupts a turn of their own, no other.
    live, _, caller = await _held_by(agent_uid, session_uid, request, shared=True)
    if live.shared_with(caller) and not live.turn_posted_by(caller):
        raise _not_kept(agent_uid, session_uid)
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
            # An agent's, or an agent run as such: each takes files in its
            # conversation, as its session route does.
            app, instance = sessions.session_app(agent)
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
            live.agent_id != agent
            # The file that goes with a post: somebody it is shared with posts too.
            or not await _may_drive(live, authorized, _bearer(request), shared=True)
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


#: How long a joiner's standing is trusted on an open ui socket before it is
#: asked again: as long as the platform's answer is remembered.
JOINER_RECHECK_SECONDS = 60.0


#: The frame an attached agent's bridge asks a socket's nonce with, before
#: its hello, and the one it is answered with (``{"t": "nonce", "nonce": …}``).
NONCE_FRAME = "nonce"


def _asks_nonce(text: Any) -> bool:
    """Whether a socket's first frame asks for its nonce (``{"t": "nonce"}``)."""
    if not isinstance(text, str) or len(text) > 64 or NONCE_FRAME not in text:
        return False
    try:
        frame = json.loads(text)
    except ValueError:
        return False
    return isinstance(frame, dict) and frame == {"t": NONCE_FRAME}


class _JoinerSocket:
    """A ui socket whose subscriber did not open the session: the agent's
    owner, or somebody the session is shared with.

    The socket authenticates once, at hello; a joiner's standing may end
    while it is open (the session unshared). It is asked again
    (`_standing`) once `JOINER_RECHECK_SECONDS` have passed, before the next
    frame is delivered — a ping at the latest — and before a press is
    taken: no longer a joiner, nothing more is delivered, the socket is
    closed 4403 and they are dropped from the session's joiners. Its
    opener's socket is never asked again.
    """

    def __init__(self, websocket: WebSocket) -> None:
        self._websocket = websocket
        self._live: Any = None
        self._authorized: Optional[Authorized] = None
        self._token = ""
        self._until = 0.0
        #: The session and the connection its presence is said under (`present`).
        self._present: Tuple[str, str] = ("", "")
        #: Who reads on it (`agent_teams.mentions.contract.reader_key`): a frame said only for
        #: somebody else is never delivered on it.
        self._reader = ""
        #: An attached agent's session and caller, let go of when it closes.
        self._attached: Tuple[Any, Any] = (None, None)
        #: The nonce sent on this connection when its first frame asked for
        #: one: what an attached agent's proofs are signed over. ``""`` until
        #: asked; never sent twice.
        self.nonce = ""
        self._first = True

    def __getattr__(self, name: str) -> Any:
        return getattr(self._websocket, name)

    def watch(self, live: Any, authorized: Authorized, token: str) -> None:
        """Say the subscriber is a joiner of ``live``, as just found."""
        self._live, self._authorized, self._token = live, authorized, token
        self._until = time.monotonic() + JOINER_RECHECK_SECONDS

    async def still_joined(self) -> None:
        """Ask a joiner's standing again when it is due.

        Raises
        ------
        UiSocketRefused
            4403 for somebody who joins the session no more.
        """
        from reactor.ui.ws import (
            CLOSE_FORBIDDEN,
            CLOSE_UNAUTHORIZED,
            UiSocketRefused,
        )

        live, caller = self._attached
        if live is not None:
            # An attached agent is let in as long as its token says, read
            # from memory before each frame: nobody is asked.
            from agent_runtimes.sessions import attached

            why = attached.ended(caller)
            if why:
                raise UiSocketRefused(
                    CLOSE_UNAUTHORIZED
                    if why == attached.TOKEN_ENDED
                    else CLOSE_FORBIDDEN,
                    why,
                )
            return
        if self._authorized is None or time.monotonic() < self._until:
            return
        standing = await _standing(self._live, self._authorized, self._token)
        if standing not in (OPENER, OWNER, SHARED, ATTACHED_IN):
            self._live.left_by(self._authorized.caller)
            raise UiSocketRefused(
                CLOSE_FORBIDDEN, f"No session {self._live.uid} is held here."
            )
        self._until = time.monotonic() + JOINER_RECHECK_SECONDS

    def reads_as(self, caller: Any) -> None:
        """Say who reads on the socket, as its hello authenticated them."""
        from agent_teams.mentions.contract import reader_key

        self._reader = reader_key(caller)

    async def send_text(self, data: str) -> None:
        """Deliver a frame, to a joiner only while they still join; a frame
        said only for one reader (`agent_teams.mentions.contract.only_for_of`) to them alone.
        """
        from agent_teams.mentions.contract import ONLY_FOR, only_for_of

        if ONLY_FOR in data and only_for_of(data) not in ("", self._reader):
            return
        await self.still_joined()
        await self._websocket.send_text(data)

    def present(self, session_uid: str, connection: str) -> None:
        """Say the presence the socket holds in its session (`sessions.presence`)."""
        self._present = (session_uid, connection)

    async def receive(self) -> Any:
        """A frame from the page: whatever is heard says it is still there.

        On an attached agent's socket, the frame its bridge says its open
        waits with (`agent_teams.mentions.contract.waits_of`) is read here,
        and the socket's own reader hears a pong in its place; any other
        frame costs one search.
        """
        message = await self._websocket.receive()
        if self._first:
            self._first = False
            if _asks_nonce(message.get("text")):
                # An attached agent's bridge asks for the nonce its hello's
                # proof is signed over: said once, then its hello is read.
                from agent_teams.mentions.proofs import new_nonce

                self.nonce = new_nonce()
                await self._websocket.send_text(
                    json.dumps({"t": NONCE_FRAME, "nonce": self.nonce})
                )
                message = await self._websocket.receive()
        live, caller = self._attached
        text = message.get("text") if live is not None else None
        if text:
            from agent_teams.mentions.contract import waits_of
            from reactor.ui.ws import CLOSE_REFUSED, UiSocketRefused

            from agent_runtimes.sessions import attached

            try:
                waits = waits_of(text)
            except ValueError as refused:
                raise UiSocketRefused(CLOSE_REFUSED, str(refused)) from None
            if waits is not None:
                # A token that ended says no wait: the socket closes instead.
                await self.still_joined()
                attached.waiting(live, caller, self._websocket, waits)
                message = {"type": "websocket.receive", "text": '{"t":"pong"}'}
            elif await self._renewed(live, caller, text):
                message = {"type": "websocket.receive", "text": '{"t":"pong"}'}
        session_uid, connection = self._present
        if connection:
            from agent_runtimes.agents import sessions

            sessions.PRESENCE.heard(session_uid, connection)
        return message

    def attached(self, live: Any, caller: Any) -> None:
        """Say the subscriber is an attached agent of ``live`` (`sessions.attached`)."""
        self._attached = (live, caller)

    async def _renewed(self, live: Any, caller: Any, text: str) -> bool:
        """Read the frame an attached agent's bridge says a renewed token
        with (`agent_teams.mentions.presented.renewed_of`): the token and a
        proof over this connection's nonce, verified as its hello was. The
        same agent, on the same invite, with the same key: the socket is
        held as long as the new token says. Anything else closes it.

        Returns
        -------
        bool
            True for a renewal taken; False for any other frame.

        Raises
        ------
        UiSocketRefused
            4401 for a renewal refused, 4403 for another agent's or invite's.
        """
        from agent_teams.mentions import presented
        from reactor.ui.ws import (
            CLOSE_FORBIDDEN,
            CLOSE_REFUSED,
            CLOSE_UNAUTHORIZED,
            UiSocketRefused,
        )

        from agent_runtimes.sessions import attached

        try:
            credential = presented.renewed_of(text)
        except ValueError as refused:
            raise UiSocketRefused(CLOSE_REFUSED, str(refused)) from None
        if credential is None:
            return False
        try:
            token, _ = await presented.hello(
                credential, nonce=self.nonce, session=str(live.address)
            )
        except presented.PresentedRefused as refused:
            raise UiSocketRefused(
                CLOSE_UNAUTHORIZED if refused.status == 401 else CLOSE_FORBIDDEN,
                refused.sentence,
            ) from None
        renewed = Caller(**attached.attached_caller(token))
        if (renewed.uid, renewed.visit, renewed.key) != (
            caller.uid,
            caller.visit,
            caller.key,
        ):
            raise UiSocketRefused(
                CLOSE_FORBIDDEN,
                "A renewal is of the agent, the invite and the key the socket was opened with.",
            )
        why = attached.ended(renewed)
        if why:
            raise UiSocketRefused(CLOSE_FORBIDDEN, why)
        self._attached = (live, renewed)
        if self._authorized is not None:
            self._authorized = Authorized(renewed, self._authorized.app)
        return True

    def leave(self) -> None:
        """The socket closed: its presence goes with it."""
        live, caller = self._attached
        if live is not None:
            from agent_runtimes.sessions import attached

            attached.left(live, caller, self._websocket)
            self._attached = (None, None)
        session_uid, connection = self._present
        if connection:
            from agent_runtimes.agents import sessions

            sessions.PRESENCE.disconnect(session_uid, connection)
            self._present = ("", "")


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
    from agent_runtimes.sessions.authors import author_of
    from agent_runtimes.sessions.presence import CHANNEL_PARAM, channel_of_author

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
                session=live.address,
                nonce=guarded.nonce,
            )
            _reaches(authorized.caller, live.agent_id)
        except HTTPException as refused:
            raise UiSocketRefused(
                CLOSE_UNAUTHORIZED if refused.status_code == 401 else CLOSE_FORBIDDEN,
                str(refused.detail),
            ) from None
        # Read on the socket: somebody it is shared with to read follows it too.
        if not await _may_drive(live, authorized, token, shared=True, follows=True):
            # Somebody else's is not said to exist.
            raise UiSocketRefused(CLOSE_FORBIDDEN, f"No session {scope} is held here.")
        if not live.answers_to(authorized.caller):
            # A joiner's standing is asked again while the socket is open.
            guarded.watch(live, authorized, token)
        author: Optional[Mapping[str, Any]] = None
        if authorized.caller.kind == "attached":
            # Held in the session's ledger: mentioned, kicked when revoked.
            # Present while its bridge says a wait open on this socket, and
            # a minute after, as the ledger says it (`sessions.attached`).
            from agent_runtimes.sessions import attached

            attached.connected(live, authorized.caller, websocket)
            guarded.attached(live, authorized.caller)
        else:
            author = author_of(authorized.caller)
        # Who is in the session now: this person, from the channel their
        # client says (`sessions.presence`), as long as the socket is open.
        if author:
            role = await _presence_role(live, authorized, token)
            guarded.present(
                scope,
                sessions.PRESENCE.connect(
                    scope,
                    author,
                    role,
                    channel_of_author(
                        author, websocket.query_params.get(CHANNEL_PARAM)
                    ),
                ),
            )
        guarded.reads_as(authorized.caller)
        return authorized.caller

    async def on_action(caller: Caller, scope: str, press: Any) -> Dict[str, str]:
        from reactor.ui import UiActionRefused, UnknownUiAction

        live = sessions.session_of(scope)
        if live is None:
            raise UnknownUiAction(f"Session {scope} is no longer held here.")
        try:
            await guarded.still_joined()
        except UiSocketRefused:
            # Its next frame closes the socket (`_JoinerSocket.send_text`).
            raise UiActionRefused(
                f"Session {scope} is not yours to press in."
            ) from None
        return live.press_up(caller, press)

    guarded = _JoinerSocket(websocket)
    try:
        await UiSocket(
            sessions.UI_HUB, authenticate=authenticate, on_action=on_action
        ).endpoint(cast(WebSocket, guarded))
    finally:
        guarded.leave()


@router.post("/{agent_uid}/sessions/{session_uid}/stop")
async def stop_session(
    agent_uid: str, session_uid: str, request: Request
) -> Dict[str, Any]:
    """Stop a session: what runs is cancelled; it is ``paused`` until resumed,
    and what its conversation holds is given to its agent's memory first,
    when it has one (``remembered``). A paused one answers 409. On a cloud
    runtime the pause of a person's session, or of a deployment's
    principal's, is reported to the Operator through Runtimes
    (`sessions.platform.report`), fire-and-forget.
    """
    from agent_runtimes.agents.sessions import SessionRefused
    from agent_runtimes.sessions.platform import report

    live, bearer, caller = await _held_by(agent_uid, session_uid, request)
    try:
        await live.stop()
    except SessionRefused as refused:
        raise _refused(refused) from None
    why = {
        "principal": "paused by its deployment's principal",
        "host": "paused by its person, through a host",
    }.get(caller.kind, "paused by its person")
    report(live, bearer, state="paused", why=why)
    # What its agent's memory was given first, when it has one.
    return {**live.describe(), "remembered": dict(live.remembered)}


@router.post("/{agent_uid}/sessions/logout")
async def logout_sessions(agent_uid: str, request: Request) -> Dict[str, Any]:
    """The caller signed out: each of their sessions of the agent here runs
    its ``logout``, then ends — deleted, as an ended session is.
    """
    from agent_runtimes.agents import sessions

    agent_id, _ = _agent_of(agent_uid)
    authorized = await _authorize(request, False)
    ended: List[str] = []
    for live in list(sessions._SESSIONS.values()):
        if live.agent_id == agent_id and live.answers_to(authorized.caller):
            await live.logout()
            ended.append(live.uid)
    return {"ended": ended}


async def _held_again_told(
    caller: Caller, opener: Optional[Caller], bearer: str, **opening: Any
) -> Any:
    """
    Hold again a session this runtime keeps in its store, the Operator told first.

    What every path that goes on with a kept session shares: a person's
    resume, a Vercel AI chat and an AG-UI run. The session is held, and
    found by any request, only once the Operator was told it is open
    (`sessions.platform.resumed_on_platform`), which opens there one it
    never heard of (imported here).

    Parameters
    ----------
    caller : Caller
        Who goes on with it.
    opener : Caller or None
        Who opened it, when the store says so: another than ``caller`` is
        joined by them.
    bearer : str
        The caller's token, ``""`` for none.
    **opening : Any
        What `agents.sessions.held_from_store` takes.

    Returns
    -------
    LiveSession
        The session, held and not yet resumed.

    Raises
    ------
    HTTPException
        502 in a sentence when the Operator could not be told: the session
        is not held, paused in the store still, and the next request retries.
    """
    from agent_runtimes.agents.sessions import held_from_store
    from agent_runtimes.sessions.platform import PlatformRefused, resumed_on_platform

    async def told(live: Any) -> None:
        if opener is not None and opener is not caller:
            live.joined_by(caller)
        live.keep_opener_token(caller, bearer)
        # Told before it is held: one imported here is opened there first.
        await resumed_on_platform(live, bearer)

    try:
        return await held_from_store(**opening, before_held=told)
    except PlatformRefused as unknown:
        # Never held: paused in the store still, the next resume retries.
        raise HTTPException(status_code=502, detail=str(unknown)) from None


@router.post("/{agent_uid}/sessions/{session_uid}/resume")
async def resume_session(
    agent_uid: str, session_uid: str, body: ResumeSessionRequest, request: Request
) -> Any:
    """Resume a paused session: one this runtime holds, or one its store
    keeps — paused here earlier, imported, transferred — held again first,
    its conversation, settings, files and rules given back. On a cloud
    runtime the resume of a person's session, or of a deployment's
    principal's, is reported to the Operator through Runtimes: fire-and-forget
    for one this runtime holds (`sessions.platform.report`), awaited for one
    held again from its store (`sessions.platform.resumed_on_platform`),
    which opens there a session the Operator never heard of (imported here);
    502 in a sentence when it does not take that opening.

    One resume from the store at a time, per session (`sessions.resuming`):
    the session is held, and found by any request, only once the Operator
    was told, so a second resume of it meanwhile waits, then resumes the
    session the first holds, or goes through the store itself when the first
    was refused. A session this runtime holds waits for nothing.
    """
    from agent_runtimes.agents.sessions import (
        SessionRefused,
        resuming,
        session_app,
        session_of,
        set_request_channel,
        set_request_poster,
    )
    from agent_runtimes.context.identities import set_request_user_jwt
    from agent_runtimes.sessions.platform import report

    agent_id, _ = _agent_of(agent_uid)

    def held() -> bool:
        live = session_of(session_uid)
        return live is not None and live.agent_id == agent_id

    async def from_held() -> Any:
        live, bearer, _ = await _held_by(agent_uid, session_uid, request)
        streamed = _stream(live.resume(head=live.session_event()))
        report(live, bearer, state="open")
        return streamed

    async def from_store() -> Any:
        app, instance = session_app(agent_id)
        authorized = await _authorize(
            request, False, app, str(instance.get("agentspec_uid") or "")
        )
        _reaches(authorized.caller, agent_id)
        if authorized.caller.kind == "visitor":
            from agent_runtimes.agents.visitors import NOTHING_KEPT

            raise SessionRefused(404, NOTHING_KEPT)
        if authorized.caller.kind == "embed":
            # Its store names nobody who opened it: nobody can say
            # it is theirs to go on with.
            raise SessionRefused(
                404,
                "An embedded session is resumed only while this runtime holds it.",
            )
        bearer = bearer_of(request.headers.get("authorization"))
        set_request_user_jwt(bearer or None)
        set_request_poster(authorized.caller)
        set_request_channel(_channel_said(request))
        opener = None
        if authorized.caller.through:
            # A question through a client resumes its person's own: read of the
            # store here before the platform is asked anything, and anybody
            # else's answered as one that does not exist.
            opener = await _opener_of_kept(
                agent_id, session_uid, authorized, instance, bearer or ""
            )
            if opener is None:
                raise _not_kept(agent_uid, session_uid)
        acts_as = await _acts_as(instance, authorized.caller, bearer, app)
        # Opened again: its user signed again, when its agent takes only that.
        user = _signed_user(app, instance, body.user_token)
        # The caller's own, or another person's the agent's owner joins:
        # held again as its opener's (404 from the store for anybody else's).
        opener = opener or await _opener_of_kept(
            agent_id, session_uid, authorized, instance, bearer or ""
        )
        _prune()

        live = await _held_again_told(
            authorized.caller,
            opener,
            bearer or "",
            agent_id=agent_id,
            app=app,
            instance=instance,
            opened_by=opener or authorized.caller,
            acts_as=acts_as,
            uid=session_uid,
            user=user,
        )
        return _stream(live.resume(head=live.session_event()))

    try:
        if held():
            return await from_held()
        async with resuming(session_uid):
            if not held():
                return await from_store()
        # Held meanwhile by the resume waited for.
        return await from_held()
    except SessionRefused as refused:
        raise _refused(refused) from None


@router.get("/agents/{agent}/equipment")
async def agent_equipment(agent: str, request: Request) -> Dict[str, Any]:
    """What the agent an agent extends is equipped with: its MCP servers and skills, each with its state.

    What the composer of an agent's page lists: every MCP server and skill its agent declares — started,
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
    is the session — opened at its first run, under the thread's id, a
    ULID — and whose ``forwardedProps.agent`` carries what the page did
    besides the message (its settings, the files given, a press checked on
    the ui socket).
    """
    body = await _agui_run_of(request)
    return await _agui_session_run(
        agent, request, body, bearer_of(request.headers.get("authorization"))
    )


async def _agui_run_of(request: Request) -> Dict[str, Any]:
    """An AG-UI run, read as the body of a request: a JSON object, its
    thread and itself named in either spelling AG-UI clients send
    (`threadId` or `thread_id`), read as one — so a client's thread is its
    session whichever it writes.
    """
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(status_code=422, detail="An AG-UI run is JSON.") from None
    if not isinstance(body, dict):
        raise HTTPException(status_code=422, detail="An AG-UI run is a JSON object.")
    for camel, snake in (("threadId", "thread_id"), ("runId", "run_id")):
        if not body.get(camel) and body.get(snake):
            body[camel] = body.pop(snake)
    return body


async def _agui_session_run(
    agent: str, request: Request, body: Dict[str, Any], bearer: str
) -> Any:
    """An AG-UI run as a turn of the session its thread is, streamed: the
    session opened at its first run, under the thread's id, by the caller
    ``bearer`` is the credential of.
    """
    from agent_runtimes.agents.sessions import (
        SessionRefused,
        new_session,
        session_app,
        session_of,
        set_request_channel,
        set_request_poster,
    )
    from agent_runtimes.context.identities import set_request_user_jwt

    if session_of(str(body.get("threadId") or "")) is None:
        await _visitors_agent(agent, request)
    try:
        app, instance = session_app(agent)
    except SessionRefused as refused:
        raise _refused(refused) from None
    authorized = await _authorize(
        request, False, app, str(instance.get("agentspec_uid") or ""), token=bearer
    )
    _reaches(authorized.caller, agent)
    set_request_user_jwt(bearer or None)
    # The run's person's message is its poster's (`sessions.authors`).
    set_request_poster(authorized.caller)
    set_request_channel(_channel_said(request))
    thread = str(body.get("threadId") or "")
    forwarded = body.get("forwardedProps")
    agent_props = forwarded.get("agent") if isinstance(forwarded, dict) else None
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
            live = await new_session(
                agent_id=agent,
                app=app,
                instance=instance,
                opened_by=authorized.caller,
                acts_as=acts_as,
                uid=thread,
                user=user,
            )
        elif live.agent_id != agent or not await _may_drive(
            live, authorized, bearer, shared=True
        ):
            if live.agent_id == agent and _reads_only(live, authorized.caller):
                raise SessionRefused(403, SHARED_TO_READ)
            raise SessionRefused(404, f"No session {thread} of {agent} is held here.")
        else:
            # Its tools act for whoever posts the turn: its opener, the
            # agent's owner who joined it, or somebody it is shared with,
            # who is let in for this session.
            live.acts_as = await _acts_as(
                instance,
                authorized.caller,
                bearer,
                app,
                session="" if live.answers_to(authorized.caller) else live.address,
            )
        props = agent_props or {}
        if live.shared_with(authorized.caller):
            props = _guest_props(props)
        return _stream(live.run_agui(body, agent_props=props, bearer=bearer))
    except SessionRefused as refused:
        raise _refused(refused) from None


# --- A chat over a protocol route is a session ---------------------------------------


def _chat_credential(request: Request) -> str:
    """The token a chat over a protocol route presents: ``Authorization:
    Bearer …``, or Jupyter's ``Authorization: token …`` the Vercel AI chat
    sends (`callers.credential_of`, as the runtime's lock reads it).
    """
    from agent_runtimes.agents.callers import credential_of

    return credential_of(request.scope)


def _session_of_chat(agent: str, chat_id: str) -> str:
    """The uid of the session a chat of an agent is (`sessions.chats`); 404
    for an agent that keeps no sessions, 422 for a chat that names none.
    """
    from agent_runtimes.sessions import NoChatId, agent_uid_of, session_uid_of_chat

    agent_uid = agent_uid_of(agent)
    if not agent_uid:
        raise HTTPException(
            status_code=404,
            detail=f"No agent {agent} keeps sessions on this runtime: a chat with it is a session.",
        )
    try:
        return session_uid_of_chat(agent_uid, chat_id)
    except NoChatId as none:
        raise HTTPException(status_code=422, detail=str(none)) from None


async def chat_session(
    agent: str,
    chat_id: str,
    request: Request,
    *,
    opens: bool = True,
    signs_user: bool = False,
    user_token: Any = None,
) -> Tuple[Any, str]:
    """The session a chat over a protocol route runs in, and the caller's
    token: the conversation the protocol names (the Vercel AI chat id, the
    AG-UI thread id) is one session of the agent
    (`sessions.chats.session_uid_of_chat`).

    ``opens`` false is for a route that opens a session itself, with what
    its own run carries (an AG-UI run: `agui_chat`): a chat that names no
    session yet is answered ``None`` for it, and only one that exists is
    held again and resumed. ``signs_user``: a session held again from the
    store has its user signed again from ``user_token``, when its agent
    takes only one its host signed (as `resume_session` does).

    Opened by the chat's first message — as the caller's, in the agent's
    store, the Operator told as for any session (`sessions.platform`: a
    signed-in person's with their bearer, one through a deployment with the
    runtime's proof, a visitor's not at all) — and gone on with after: held
    here, it is the caller's or 404; kept in the store and not held (paused
    here earlier, put back by the runtime's resume), it is held again; paused,
    it is resumed, and the Operator told, since a chat that goes on has
    resumed.
    """
    from agent_runtimes.agents.sessions import (
        SessionRefused,
        new_session,
        resuming,
        session_app,
        session_of,
        set_request_channel,
        set_request_poster,
    )
    from agent_runtimes.context.identities import set_request_user_jwt
    from agent_runtimes.sessions.platform import report

    try:
        app, instance = session_app(agent)
    except SessionRefused as refused:
        raise _refused(refused) from None
    uid = _session_of_chat(agent, chat_id)
    token = _chat_credential(request)
    authorized = await _authorize(
        request, False, app, str(instance.get("agentspec_uid") or ""), token=token
    )
    caller = authorized.caller
    _reaches(caller, agent)
    set_request_user_jwt(token or None)
    # The chat's person's message is its poster's (`sessions.authors`).
    set_request_poster(caller)
    set_request_channel(_channel_said(request))
    told = False
    try:
        live = session_of(uid)
        if live is None:
            acts_as = await _acts_as(instance, caller, token, app)
            # The caller's own, or another person's the agent's owner joins:
            # held again as its opener's, under its opener's scope.
            opener = await _opener_of_kept(agent, uid, authorized, instance, token)
            _prune()
            opening: Dict[str, Any] = dict(
                agent_id=agent,
                app=app,
                instance=instance,
                opened_by=opener or caller,
                acts_as=acts_as,
                uid=uid,
            )
            if opener is None:
                if not opens:
                    return None, token
                live = await new_session(**opening)
                live.keep_opener_token(caller, token)
            else:
                if signs_user:
                    opening["user"] = _signed_user(app, instance, user_token)
                # One at a time per session, the Operator told before it is
                # held, as a person's resume of it (`resume_session`).
                async with resuming(uid):
                    live = session_of(uid)
                    if live is None:
                        live = await _held_again_told(caller, opener, token, **opening)
                        told = True
                if not told and not await _may_drive(
                    live, authorized, token, shared=True
                ):
                    raise SessionRefused(
                        404, f"No session {uid} of {agent} is held here."
                    )
                if not told:
                    # Held meanwhile by another request: theirs to go on with.
                    live.acts_as = acts_as
        elif live.agent_id != agent or not await _may_drive(
            live, authorized, token, shared=True
        ):
            if live.agent_id == agent and _reads_only(live, authorized.caller):
                raise SessionRefused(403, SHARED_TO_READ)
            raise SessionRefused(404, f"No session {uid} of {agent} is held here.")
        else:
            live.acts_as = await _acts_as(
                instance,
                caller,
                token,
                app,
                session="" if live.answers_to(caller) else live.address,
            )
        if live.state == "paused":
            # The chat goes on: its session is resumed, what a resume says
            # (the conversation so far) not read by a chat that holds it.
            async for _ in live.resume():
                pass
            if not told:
                # One held again from the store was told as it was held.
                report(live, token, state="open")
        return live, token
    except SessionRefused as refused:
        raise _refused(refused) from None


async def agui_chat(agent: str, request: Request) -> Any:
    """An AG-UI run sent to the agent's own AG-UI address
    (``/api/v1/ag-ui/{agent}/``), as a turn of the session its thread is: the
    same run as on the address whose threads are sessions (`session_agui`),
    the thread's id read as a chat's (`sessions.chats`) — a ULID is the
    session's uid, any other id names the one derived from it, and the run's
    events name the session's uid as their thread.
    """
    body = await _agui_run_of(request)
    body["threadId"] = _session_of_chat(agent, str(body.get("threadId") or ""))
    # A thread that is a session already — paused, or kept in the store and
    # not held here (its runtime a new one) — is held again and resumed
    # before its run, as a Vercel AI chat's is; one that is none yet is
    # opened by the run.
    forwarded = body.get("forwardedProps")
    agent_props = forwarded.get("agent") if isinstance(forwarded, dict) else None
    await chat_session(
        agent,
        body["threadId"],
        request,
        opens=False,
        signs_user=True,
        user_token=agent_props.get("user_token")
        if isinstance(agent_props, dict)
        else None,
    )
    return await _agui_session_run(agent, request, body, _chat_credential(request))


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


def _memory_of(app: str, user_id: str, request: Request) -> Any:
    """What an agent remembers of a person, or a refusal.

    A visitor's are asked for with the visitor's own bearer, the owner's with
    the runtime's token: whose they are is the token's, never a uid sent.
    """
    from agent_runtimes.agents.callers import bearer_of
    from agent_runtimes.agents.memory import MemoryNotKept, app_memory, key_of
    from agent_runtimes.memory.identity import resolve_memory_identity

    token = (
        ""
        if user_id == resolve_memory_identity().user_id
        else bearer_of(request.headers.get("authorization"))
    )
    try:
        return app_memory(key_of(app), user_id, token)
    except ValueError as refused:
        raise HTTPException(status_code=422, detail=str(refused)) from None
    except MemoryNotKept as missing:
        raise HTTPException(status_code=503, detail=str(missing)) from None


def _remembered(entry: Dict[str, Any]) -> Dict[str, Any]:
    """One memory as an agent's page shows it: what, in which session, and when it was learned."""
    return {
        "id": entry["id"],
        "memory": entry["content"],
        "session_id": entry.get("session_id"),
        "created_at": entry["created_at"],
        "updated_at": entry["updated_at"],
        "corrected_by": entry["metadata"].get("corrected_by"),
        "corrected_at": entry["metadata"].get("corrected_at"),
    }


@router.get("/memories/{app}", dependencies=_NO_STRANGERS_PAGE)
async def app_memories(
    app: str,
    request: Request,
    limit: int = Query(500, ge=1, le=1000),
    session: Optional[str] = Query(None),
) -> Dict[str, Any]:
    """What an agent remembers of the caller, newest first, each with its session.

    ``app`` is its uid — the `app` item it is kept as — or, for an
    agent run from its file, its id. ``?session=`` (a session's ULID or
    address) lists what was remembered in that session only.
    """
    memory = _memory_of(app, await _whose(request), request)
    listed = await memory.list_all(limit=limit, session=session)
    return {
        "agentspec": app,
        "session": session,
        "count": len(listed),
        "memories": [_remembered(entry) for entry in listed],
    }


@router.delete("/memories/{app}/{memory_id}", dependencies=_NO_STRANGERS_PAGE)
async def forget_memory(app: str, memory_id: str, request: Request) -> Dict[str, Any]:
    """Forget one thing an agent remembers of the caller; somebody else's is not found."""
    if not await _memory_of(app, await _whose(request), request).forget(memory_id):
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
    memory = _memory_of(app, whose, request)
    corrected = await memory.correct(memory_id, words, corrected_by=whose)
    if corrected is None:
        raise HTTPException(
            status_code=404, detail=f"{app} remembers nothing as {memory_id}."
        )
    return {"corrected": 1, "memory": _remembered(corrected)}


@router.delete("/memories/{app}", dependencies=_NO_STRANGERS_PAGE)
async def forget_everything(
    app: str,
    request: Request,
    count: int = Query(..., ge=0),
    session: Optional[str] = Query(None),
) -> Dict[str, Any]:
    """Forget everything an agent remembers (in a session) — no more than ``count``.

    ``count`` is what the caller was shown and confirmed: when it remembers
    more now, nothing is forgotten (409).
    """
    memory = _memory_of(app, await _whose(request), request)
    if len(await memory.list_all(limit=count + 1, session=session)) > count:
        raise HTTPException(
            status_code=409,
            detail=f"It remembers more than the {count} you confirmed now. "
            "Nothing was forgotten.",
        )
    return {"forgotten": await memory.forget_all(session=session)}
