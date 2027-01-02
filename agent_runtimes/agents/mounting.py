# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An agent mounted into a FastAPI of one's own.

``app.mount(api, path="/assistant")`` serves, under ``/assistant`` of the
developer's own FastAPI:

- **the runtime** — agent-runtimes' own app (`create_app`), mounted as it is:
  the session API at ``/assistant/api/v1/agents/sessions``, the chat's AG-UI at
  ``/assistant/api/v1/agents/agents/<id>/ag-ui/``, the window messages of the
  page at ``/assistant/api/v1/agents/sessions/<uid>/window``;
- **the agent it extends**, made as the platform makes it (``POST
  /api/v1/runtime-agents`` with its agent spec) when the FastAPI starts, the runtime's
  lifespan run inside the developer's;
- **its code**: its ``@app.message``, ``@app.file``, ``@app.window`` and the
  rest react to its sessions, as an example of the catalogue's does;
- **a page** at ``/assistant`` itself: the agent, embedded with
  ``<datalayer-agent server="…/assistant">``, its agent spec written in the
  element;
- **its routes**: what its Reactor plugin provides with an
  endpoint (``@app.route``, and the plugins it uses), mounted under
  ``/assistant`` by Reactor's ``include_plugin_routes`` from a platform the
  mount registers it on — as the agent was when mounted: a route
  changed under ``--watch`` is mounted again on the next start.

``agent specs run --web`` serves an agent the same way on
this machine, with a `HotReload` (`agent_runtimes.agents.serving`): the
page reads the agent as it is now, and is told to reload when its file
changed.

Who may call is decided as on any runtime: the machine itself;
else a person's token, or an embed token the developer's server issued for
the visit (``token``), from an origin the agent spec names
(``deployment.embedded.origins``) — the page's own included.
"""

from __future__ import annotations

import html
import inspect
import json
from contextlib import asynccontextmanager
from typing import (
    TYPE_CHECKING,
    Any,
    AsyncIterator,
    Awaitable,
    Callable,
    Dict,
    Optional,
    Union,
)

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from reactor import PluginPlatform, include_plugin_routes

from agent_runtimes.agents.plugins import register_application
from agent_runtimes.guardrails.credentials import cut

if TYPE_CHECKING:
    from agent_runtimes.agents.application import Agent
    from agent_runtimes.agents.serving import HotReload
    from agent_runtimes.app import ServerConfig

#: Where Datalayer serves the embed's script, by default.
EMBED_ORIGIN = "https://datalayer.ai"

#: The script of the embed, on its origin (`src/agents/embed/embedConfig.ts`).
EMBED_SCRIPT_PATH = "/embed/datalayer-agent.js"

#: What gives the page the visit's embed token: called with the request.
TokenGiver = Callable[[Request], Union[str, Awaitable[str]]]


def agent_spec_id(reference: str) -> str:
    """The agent spec an agent's ``agent`` names, without its version
    (``crawler:0.0.1`` → ``crawler``), as the page names it
    (`agentIdOf`).
    """
    head, colon, version = reference.rpartition(":")
    return head if colon and head and "." in version else reference


def create_payload(application: "Agent", agentspec_uid: str = "") -> Dict[str, Any]:
    """What the agent it extends is made with: what the page sends a
    runtime (`appDatalayerCreatePayload`), under the agent's id.
    """
    from agent_runtimes.agents.loading import agent_id_of

    spec = application.spec
    run_view = agent_id_of(spec)
    if not run_view:
        raise ValueError(
            f"{spec.name} extends no agent of the catalogue: say the one it extends."
        )
    payload: Dict[str, Any] = {
        "name": spec.id,
        "transport": "ag-ui",
        "agent_spec_id": agent_spec_id(run_view),
        "agentspec": application.document,
        # Its shell is its code: Codemode only when it is on.
        "enable_codemode": bool(spec.permissions.computer.shell),
    }
    if agentspec_uid:
        payload["agentspec_instance"] = {"agentspec_uid": agentspec_uid}
    return payload


async def create_agent(
    runtime: FastAPI, payload: Dict[str, Any], api_prefix: str
) -> None:
    """Make the agent it extends through the runtime's own route, in
    process; one already made is kept.

    Raises
    ------
    RuntimeError
        When the runtime refuses it, with what it said.
    """
    import httpx

    transport = httpx.ASGITransport(app=runtime)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://127.0.0.1"
    ) as client:
        made = await client.post(
            f"{api_prefix}/runtime-agents", json=payload, timeout=None
        )
    if made.status_code not in (200, 201, 409):
        raise RuntimeError(
            f"The agent of {payload['name']} was not made ({made.status_code}): {cut(made.text, 500)}"
        )


def page_of(
    application: "Agent",
    server: str,
    *,
    token: str = "",
    embed_origin: str = EMBED_ORIGIN,
    reload_events: str = "",
) -> str:
    """The page an agent mounted at ``server`` is served on: the embed,
    its agent spec written in the element, its agent on ``server``.

    With ``reload_events``, the address of a `HotReload`'s events, the page reloads when the agent was built again, starts a
    new conversation each time (``resume="false"``: the one before was the
    code before), and says over the agent why a change was refused.
    """
    spec = application.spec
    # In a <script> element, `</` would end it: written so that it cannot.
    document = json.dumps(application.document, ensure_ascii=False).replace(
        "</", "<\\/"
    )
    origin = embed_origin.rstrip("/")
    attributes = [f'server="{html.escape(server, quote=True)}"']
    if token:
        attributes.append(f'token="{html.escape(token, quote=True)}"')
    if reload_events:
        attributes.append('resume="false"')
    return f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>{html.escape(spec.name)}</title>
    <style>
      html, body {{ margin: 0; height: 100%; }}
      datalayer-agent {{ display: block; height: 100%; }}
    </style>
    <script src="{html.escape(origin + EMBED_SCRIPT_PATH, quote=True)}" async></script>
  </head>
  <body>
    <datalayer-agent {" ".join(attributes)}>
      <script type="application/json">{document}</script>
    </datalayer-agent>{_reload_script(reload_events) if reload_events else ""}
  </body>
</html>
"""


def _reload_script(events: str) -> str:
    """What reloads the page when its agent was built again.

    A ``reloaded`` event reloads it; a ``refused`` one lays the reasons over
    the agent, which keeps running as it was, until a change is taken.
    """
    address = json.dumps(events)
    return f"""
    <div id="agent-reload-refused" role="alert" hidden
      style="position:fixed;left:0;right:0;bottom:0;z-index:2147483647;margin:0;padding:12px 16px;font:14px/1.5 system-ui,sans-serif;background:#fff1f0;color:#82071e;border-top:2px solid #cf222e;white-space:pre-wrap"></div>
    <script>
      (function () {{
        var refused = document.getElementById('agent-reload-refused');
        var events = new EventSource({address});
        events.addEventListener('reloaded', function () {{ window.location.reload(); }});
        events.addEventListener('refused', function (event) {{
          var said = JSON.parse(event.data);
          refused.textContent = said.says + '\\n' + said.problems.join('\\n');
          refused.hidden = false;
        }});
      }})();
    </script>"""


def _checked_path(path: str) -> str:
    """A path of the agent's own, or refused in a sentence."""
    if not path.startswith("/") or path == "/" or path.endswith("/"):
        raise ValueError(
            f"An agent is mounted under a path of its own, “/assistant” for one, not {path!r}."
        )
    return path


def mount(
    application: "Agent",
    api: FastAPI,
    path: str = "/assistant",
    *,
    agentspec_uid: str = "",
    token: Optional[TokenGiver] = None,
    embed_origin: str = EMBED_ORIGIN,
    config: Optional["ServerConfig"] = None,
    hot_reload: Optional["HotReload"] = None,
) -> FastAPI:
    """Mount an agent into a FastAPI of one's own.

    Parameters
    ----------
    agent : Agent
        The agent, its code attached.
    api : FastAPI
        The developer's FastAPI.
    path : str
        Where it is served: ``/assistant`` by default.
    agentspec_uid : str
        The agent as Datalayer knows it, when an embed token names it.
    token : callable, optional
        Gives the page the visit's embed token, issued by the developer's
        server; none for a page only the machine itself opens.
    embed_origin : str
        Where the embed's script is served; empty for the server the page is
        served by (``agent specs run --web --embed-dir``).
    config : ServerConfig, optional
        The runtime's configuration; its defaults when unsaid.
    hot_reload : HotReload, optional
        What builds the agent again when its file changed: the page reads the agent it holds, listens to its
        events at ``<path>/_agent/reload``, and its watch runs while ``api``
        does.

    Returns
    -------
    FastAPI
        The runtime, as mounted.

    Raises
    ------
    ValueError
        For a path that is not one of its own, or an agent run by a team.
    """
    from agent_runtimes.agents.sessions import serve_code
    from agent_runtimes.app import ServerConfig, create_app

    path = _checked_path(path)
    payload = create_payload(application, agentspec_uid)
    settings = config or ServerConfig()
    runtime = create_app(settings)
    serve_code(application)

    events = f"{path}/_agent/reload" if hot_reload is not None else ""

    async def page(request: Request) -> HTMLResponse:
        """The agent, embedded, its agent on this runtime."""
        given = ""
        if token is not None:
            said = token(request)
            given = str(await said) if inspect.isawaitable(said) else str(said)
        here = str(request.base_url).rstrip("/")
        return HTMLResponse(
            page_of(
                hot_reload.application if hot_reload is not None else application,
                here + path,
                token=given,
                embed_origin=embed_origin or here,
                reload_events=events,
            )
        )

    # The page first, so that the mount does not answer its address.
    for address in (path, f"{path}/"):
        api.add_api_route(address, page, methods=["GET"], include_in_schema=False)
    # Its routes, as its plugin provides them, before the runtime's mount
    # would answer their paths.
    platform = PluginPlatform()
    register_application(application, platform)
    platform.start()
    include_plugin_routes(api, platform, prefix=path)
    if hot_reload is not None:
        api.add_api_route(
            events, hot_reload.events, methods=["GET"], include_in_schema=False
        )
    api.mount(path, runtime)

    outer = api.router.lifespan_context

    @asynccontextmanager
    async def lifespan(app: Any) -> AsyncIterator[Any]:
        """The developer's lifespan, the runtime's inside it, then its agent made."""
        async with outer(app) as state:
            async with runtime.router.lifespan_context(runtime):
                await create_agent(runtime, payload, settings.api_prefix)
                try:
                    if hot_reload is None:
                        yield state
                    else:
                        async with hot_reload.watching(runtime, settings.api_prefix):
                            yield state
                finally:
                    # Its plugins told the host stops (Reactor's on_reactor_stop).
                    platform.stop()

    api.router.lifespan_context = lifespan
    return runtime
