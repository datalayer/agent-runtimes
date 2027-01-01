# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Where ``agent`` runs its agent: on this machine, or on Datalayer.

Launching ``agent`` asks *where?* and, for Datalayer, the few a cloud runtime needs: the environment, how long to
reserve it for and what that costs at most. When the conversation ends it
asks whether to pause the runtime, which is billed until its reservation
ends: every stop is a pause, its conversations kept for `agent runtimes
resume` or the Datalayer UI.

A cloud runtime is reached through a **relay** on this machine: a local
address that forwards every request to the runtime's ingress with the
person's token. The terminal UI and its slash commands then talk to the
relay exactly as they talk to a local server — nothing in them knows, or
needs to know, where the agent runs.

Nothing here asks a question when standard input is not a terminal, or when
the flags answer it: ``--local``, ``--cloud``, ``--env``,
``--minutes``, ``--keep``.
"""

from __future__ import annotations

import asyncio
import contextlib
import copy
import functools
import json
import os
import socket
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Optional

from agent_runtimes.chat.spinners import spinning

LOCAL = "local"
CLOUD = "cloud"

#: The agent a cloud runtime configured from an agentspec serves.
CLOUD_AGENT_NAME = "default"

#: What a cloud runtime is reserved for unless said.
DEFAULT_MINUTES = 30

#: The longest reservation offered from the terminal.
MAX_MINUTES = 480

#: The environment an agent runs in on Datalayer unless another is chosen.
DEFAULT_ENVIRONMENT = "ai-agents-env"

#: The agentspec Agent Runtimes ships as the default: what ``agent``
#: and ``agent run`` start when no default agentspec was set.
SHIPPED_AGENTSPEC = "assistant"

#: The person's preferences for ``agent``: ``{"default_agentspec": "<id>"}``.
PREFERENCES = Path.home() / ".datalayer" / "agent.json"

#: The key of the default agentspec in `PREFERENCES`.
DEFAULT_AGENTSPEC_KEY = "default_agentspec"


def interactive() -> bool:
    """Whether a person is at the terminal to answer.

    Read through a rich ``Live`` (the start's pulse, `chat.activity`), which
    puts a ``FileProxy`` in ``sys.stdout`` that says it is no terminal: the
    file it proxies is the one asked, or every question of the start (the
    agentspec, the environment, a running agent) went unasked.
    """
    out = getattr(sys.stdout, "rich_proxied_file", sys.stdout)
    try:
        return sys.stdin.isatty() and out.isatty()
    except (AttributeError, ValueError):
        return False


def _read_preferences(path: Optional[Path] = None) -> dict[str, Any]:
    path = path or PREFERENCES
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_preferences(updates: dict[str, Any], path: Optional[Path] = None) -> None:
    """Keep ``updates`` in the preferences file; an ``OSError`` is the caller's to say."""
    path = path or PREFERENCES
    data = {**_read_preferences(path), **updates}
    # `where`, the last answer to a question no longer asked, is not kept.
    data.pop("where", None)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2))


def default_agentspec(preferences: Optional[Path] = None) -> str:
    """The person's default agentspec: the one set with ``agent specs get-default
    <id>``, else `SHIPPED_AGENTSPEC`.
    """
    said = str(_read_preferences(preferences).get(DEFAULT_AGENTSPEC_KEY) or "").strip()
    return said or SHIPPED_AGENTSPEC


def default_agentspec_is_set(preferences: Optional[Path] = None) -> bool:
    """Whether the person set a default agentspec (`default_agentspec` is
    otherwise the shipped one).
    """
    return bool(
        str(_read_preferences(preferences).get(DEFAULT_AGENTSPEC_KEY) or "").strip()
    )


def set_default_agentspec(spec_id: str, preferences: Optional[Path] = None) -> None:
    """Keep ``spec_id`` as the person's default agentspec."""
    _write_preferences({DEFAULT_AGENTSPEC_KEY: spec_id}, preferences)


def clear_default_agentspec(preferences: Optional[Path] = None) -> Optional[str]:
    """Forget the person's default agentspec; answer the one that was set, if any.

    An ``OSError`` writing the preferences is the caller's to say.
    """
    path = preferences or PREFERENCES
    data = _read_preferences(path)
    said = str(data.pop(DEFAULT_AGENTSPEC_KEY, "") or "").strip()
    if not said:
        return None
    data.pop("where", None)
    path.write_text(json.dumps(data, indent=2))
    return said


def where_of_agent(*, local: bool = False, cloud: bool = False) -> str:
    """Where ``agent`` runs its agent: on this machine with ``--local``, on
    Datalayer with ``--cloud``; without either, on Datalayer when signed in
    (a key from a sign-in or the environment), on this machine when not.
    Nothing is asked.
    """
    if local and cloud:
        raise ValueError("Use only one of --local or --cloud.")
    if local:
        return LOCAL
    if cloud:
        return CLOUD
    return CLOUD if signed_in() else LOCAL


#: The environment variables a Datalayer client reads its key from, in its order.
KEY_ENVIRONMENT = (
    "DATALAYER_API_KEY",
    "TEST_DATALAYER_API_KEY",
    "DATALAYER_EXTERNAL_TOKEN",
)


def key_source() -> Optional[str]:
    """Where the key the Datalayer client would use comes from: the name of
    the environment variable that holds it, ``"sign-in"`` for the one kept
    from ``datalayer sign in``, or None when there is none. Nothing is called.
    """
    for name in KEY_ENVIRONMENT:
        if os.environ.get(name):
            return name
    return "sign-in" if signed_in() else None


def choose_where(
    *,
    local: bool = False,
    cloud: bool = False,
    ask: Optional[Callable[..., Optional[str]]] = None,
    can_ask: Optional[bool] = None,
    cloud_offered: bool = True,
) -> str:
    """Where an agent runs (`agent specs run`): what the flags say,
    else what the person answers, this machine proposed.

    Without a person to ask, on this machine — a script never starts
    something billed by surprise. Nor is Datalayer offered to somebody who
    is not signed in (``cloud_offered``): there is then nothing to ask.
    """
    if local and cloud:
        raise ValueError("Use only one of --local or --cloud.")
    if local:
        return LOCAL
    if cloud:
        return CLOUD
    if not cloud_offered:
        return LOCAL
    if not (interactive() if can_ask is None else can_ask):
        return LOCAL
    answer = (ask or _select)(
        "Where should the agent run?",
        [(f"{PLACES[place]} — {WHERE_SAID[place]}", place) for place in (LOCAL, CLOUD)],
        LOCAL,
    )
    if answer is None:
        raise KeyboardInterrupt
    return answer


#: The two places, as the question and the launch rows of the picker name them.
PLACES = {LOCAL: "On this machine", CLOUD: "On Datalayer"}

#: What each place is, in a few words.
WHERE_SAID = {
    LOCAL: "a local server, with your own model keys",
    CLOUD: "a cloud runtime with Datalayer's models, billed by the second",
}


def start_choices(
    *,
    cloud_offered: bool = True,
    preferences: Optional[Path] = None,
) -> tuple[list[tuple[str, str]], str]:
    """The launch rows the picker draws above the sessions, as ``(id, label)``,
    and the one highlighted.

    *Start a new session on Datalayer* with the default agentspec (`CLOUD`),
    highlighted, then *on this machine* (`LOCAL`). Signed out, Datalayer is
    not offered: the one row is this machine's.
    """
    local_row = (
        LOCAL,
        f"Start a new session on this machine — {WHERE_SAID[LOCAL]}",
    )
    if not cloud_offered:
        return [local_row], LOCAL
    spec = default_agentspec(preferences)
    return [
        (
            CLOUD,
            f"Start a new session on Datalayer with {spec} — {WHERE_SAID[CLOUD]}",
        ),
        local_row,
    ], CLOUD


#: What cannot be picked — a group's title, a choice with a reason why not — is drawn grey.
UNPICKABLE_STYLE = [("separator", "fg:#808080")]


def select_choices(choices: list[tuple]) -> list[Any]:
    """The questionary rows of ``choices``: ``(title, value)``, or ``(title, value, why_not)``.

    A choice with a reason why not is drawn grey with that reason, and
    cannot be picked: a separator row, since questionary prefixes its
    disabled choices with ``- ``: grey, no ``-``.
    """
    import questionary

    from agent_runtimes.agent.paused import SEPARATOR

    rows: list[Any] = []
    for choice in choices:
        why_not = choice[2] if len(choice) > 2 and choice[2] else ""
        if choice[1] == SEPARATOR:
            # A group's title: drawn, never picked.
            rows.append(questionary.Separator(f"  {choice[0]}"))
        elif why_not:
            rows.append(questionary.Separator(f"{choice[0]} ({why_not})"))
        else:
            rows.append(questionary.Choice(title=choice[0], value=choice[1]))
    return rows


#: Called before a question is asked: what animates the terminal stops
#: (`asking_quiets`), as an animation redrawing the line would garble it.
_BEFORE_ASKING: list[Callable[[], None]] = []


@contextlib.contextmanager
def asking_quiets(quiet: Callable[[], None]) -> Any:
    """While inside, ``quiet`` is called before each question is asked."""
    _BEFORE_ASKING.append(quiet)
    try:
        yield
    finally:
        _BEFORE_ASKING.remove(quiet)


def quiet_the_terminal() -> None:
    """Stop whatever draws on the terminal (each pulse, `asking_quiets`, and
    the welcome's own) and flush it, before a question takes the terminal.
    """
    from agent_runtimes.chat.welcome import stop_waiting

    for quiet in list(_BEFORE_ASKING):
        quiet()
    stop_waiting()
    sys.stdout.flush()


def _asked(make: Callable[[], Any]) -> Any:
    """The answer to the questionary question ``make`` builds; Ctrl-C and Ctrl-Z leave ``agent``.

    Built once the terminal is quiet (`quiet_the_terminal`): a question
    built while a rich ``Live`` runs writes to the ``FileProxy`` the Live put
    in ``sys.stdout``, which holds each line until Enter, so the question was
    not seen until Enter was pressed, and drawn garbled after.

    Both raise a KeyboardInterrupt, which ``agent`` answers with its goodbye:
    ``unsafe_ask`` does not swallow Ctrl-C as "Cancelled by user", and in the
    prompt's raw mode Ctrl-Z is a key, bound here, not SIGTSTP.
    """
    from prompt_toolkit.key_binding import KeyBindings, merge_key_bindings

    leave = KeyBindings()

    @leave.add("c-z", eager=True)
    def _(event: Any) -> None:
        event.app.exit(exception=KeyboardInterrupt())

    quiet_the_terminal()
    question = make()
    application = question.application
    application.key_bindings = merge_key_bindings(
        [application.key_bindings or KeyBindings(), leave]
    )
    return question.unsafe_ask()


def _select(question: str, choices: list[tuple], default: str) -> Optional[str]:
    """Ask for one of ``choices`` (`select_choices`); what cannot be picked is grey."""
    import questionary

    return _asked(
        lambda: questionary.select(
            question,
            choices=select_choices(choices),
            default=default,
            style=questionary.Style(UNPICKABLE_STYLE),
        )
    )


def _text(question: str, default: str, validate: Callable[[str], Any]) -> Optional[str]:
    import questionary

    return _asked(
        lambda: questionary.text(question, default=default, validate=validate)
    )


def _confirm(question: str, default: bool) -> Optional[bool]:
    import questionary

    return _asked(lambda: questionary.confirm(question, default=default))


def minutes_problem(text: str) -> Optional[str]:
    """Why an answer is not a number of minutes, or None."""
    try:
        minutes = int(str(text).strip())
    except ValueError:
        return "A whole number of minutes, please."
    if minutes < 1 or minutes > MAX_MINUTES:
        return f"Between 1 and {MAX_MINUTES} minutes."
    return None


# --- the relay ---------------------------------------------------------------------


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


#: What the relay answers, with a 502, when the cloud runtime does not.
RUNTIME_SILENT = "The cloud runtime does not answer"

#: Headers a relay does not pass on: the hop's own, and what it sets itself.
_HOP_HEADERS = frozenset(
    {
        "host",
        "connection",
        "keep-alive",
        "transfer-encoding",
        "te",
        "trailer",
        "upgrade",
        "proxy-authorization",
        "proxy-authenticate",
        "content-length",
        "authorization",
    }
)


def socket_url(url: str) -> str:
    """An address as a WebSocket's: ``http`` becomes ``ws``, ``https`` ``wss``."""
    if url.startswith("https://"):
        return "wss://" + url[len("https://") :]
    if url.startswith("http://"):
        return "ws://" + url[len("http://") :]
    return url


def signed_hello(frame: str, token: str) -> str:
    """A socket's first frame as the relay passes it on: a hello
    (``{"t": "hello", …}``, the ui socket's, whose credential is its
    ``token``, never a header or the URL) carries the person's token, never
    what the caller sent, as a request's ``Authorization`` does; any other
    frame is passed on as it is.
    """
    try:
        hello = json.loads(frame)
    except ValueError:
        return frame
    if not isinstance(hello, dict) or hello.get("t") != "hello":
        return frame
    return json.dumps({**hello, "token": token})


#: The close codes a relay may send as it received them (RFC 6455: 1005,
#: 1006 and 1015 are never sent), else `_CLOSE_UPSTREAM_GONE`.
_CLOSE_UNSENDABLE = frozenset({1005, 1006, 1015})

#: What the relay closes a socket with when the cloud runtime's end is gone
#: without a code of its own, or never opened.
_CLOSE_UPSTREAM_GONE = 1011


def relay_app(target: str, token: str) -> Any:
    """An agent that forwards every request, and every WebSocket, to
    ``target``, as the person.
    """
    import httpx
    from starlette.applications import Starlette
    from starlette.background import BackgroundTask
    from starlette.requests import Request
    from starlette.responses import JSONResponse, StreamingResponse
    from starlette.routing import Route, WebSocketRoute
    from starlette.websockets import WebSocket

    base = target.rstrip("/")
    client = httpx.AsyncClient(timeout=httpx.Timeout(30.0, read=None))

    async def forward(request: Request) -> Any:
        url = f"{base}/{request.path_params.get('path', '')}"
        if request.url.query:
            url = f"{url}?{request.url.query}"
        headers = {
            k: v for k, v in request.headers.items() if k.lower() not in _HOP_HEADERS
        }
        headers["authorization"] = f"Bearer {token}"
        try:
            upstream = await client.send(
                client.build_request(
                    request.method, url, headers=headers, content=await request.body()
                ),
                stream=True,
            )
        except httpx.HTTPError as error:
            # Said once, here, for every slash command: the session is on
            # Datalayer and nothing falls back to this machine.
            return JSONResponse(
                {"detail": f"{RUNTIME_SILENT} ({type(error).__name__})."},
                status_code=502,
            )
        return StreamingResponse(
            upstream.aiter_raw(),
            status_code=upstream.status_code,
            headers={
                k: v
                for k, v in upstream.headers.items()
                if k.lower() not in _HOP_HEADERS | {"content-encoding"}
            },
            background=BackgroundTask(upstream.aclose),
        )

    async def forward_socket(websocket: WebSocket) -> None:
        """A WebSocket of the runtime, both ways: the session's ui socket
        (what the others in a session say, `sessions.said.listen`). Opened
        there with the subprotocols offered here, its hello signed as the
        person (`signed_hello`), and closed here with the code and reason
        the runtime closed it with — a reader told it is too slow (4429), or
        refused (4401, 4403), reads them as from the runtime itself.
        """
        from websockets.asyncio.client import connect
        from websockets.exceptions import ConnectionClosed, InvalidStatus

        url = socket_url(f"{base}/{websocket.path_params.get('path', '')}")
        if websocket.url.query:
            url = f"{url}?{websocket.url.query}"
        offered = list(websocket.scope.get("subprotocols") or [])
        try:
            upstream = await connect(
                url,
                subprotocols=offered or None,
                additional_headers={"Authorization": f"Bearer {token}"},
                max_size=None,
            )
        except Exception as error:  # noqa: BLE001 - said as the socket's close reason
            status = (
                f"HTTP {error.response.status_code}"
                if isinstance(error, InvalidStatus)
                else type(error).__name__
            )
            await websocket.accept(subprotocol=offered[0] if offered else None)
            await websocket.close(
                code=_CLOSE_UPSTREAM_GONE, reason=f"{RUNTIME_SILENT} ({status})."
            )
            return
        await websocket.accept(subprotocol=upstream.subprotocol)

        async def up() -> None:
            first = True
            while True:
                message = await websocket.receive()
                if message["type"] == "websocket.disconnect":
                    return
                text = message.get("text")
                if text is not None:
                    await upstream.send(signed_hello(text, token) if first else text)
                    first = False
                elif message.get("bytes") is not None:
                    await upstream.send(message["bytes"])

        async def down() -> None:
            async for frame in upstream:
                if isinstance(frame, str):
                    await websocket.send_text(frame)
                else:
                    await websocket.send_bytes(frame)

        sent_up = asyncio.ensure_future(up())
        sent_down = asyncio.ensure_future(down())
        try:
            await asyncio.wait(
                {sent_up, sent_down}, return_when=asyncio.FIRST_COMPLETED
            )
        finally:
            for pump in (sent_up, sent_down):
                pump.cancel()
            await asyncio.gather(sent_up, sent_down, return_exceptions=True)
            code = upstream.close_code
            if code is None:
                # This end left: the runtime's is let go.
                await upstream.close()
            else:
                try:
                    await websocket.close(
                        code=_CLOSE_UPSTREAM_GONE
                        if code in _CLOSE_UNSENDABLE
                        else code,
                        reason=upstream.close_reason or "",
                    )
                except (RuntimeError, ConnectionClosed):
                    # Closed from this end meanwhile: nothing left to say.
                    pass

    methods = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"]

    @contextlib.asynccontextmanager
    async def lifespan(app: Any) -> AsyncIterator[None]:
        yield
        await client.aclose()

    return Starlette(
        routes=[
            Route("/{path:path}", forward, methods=methods),
            WebSocketRoute("/{path:path}", forward_socket),
        ],
        lifespan=lifespan,
    )


@dataclass
class Relay:
    """A relay running on this machine, in a thread of this process."""

    target: str
    token: str
    port: int = 0
    _server: Any = field(default=None, repr=False)
    _thread: Optional[threading.Thread] = field(default=None, repr=False)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self, timeout: float = 10.0) -> "Relay":
        import uvicorn

        self.port = self.port or _free_port()
        config = uvicorn.Config(
            relay_app(self.target, self.token),
            host="127.0.0.1",
            port=self.port,
            log_level="error",
        )
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(
            target=self._server.run, name="agent-relay", daemon=True
        )
        self._thread.start()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and not self._server.started:
            time.sleep(0.05)
        if not self._server.started:
            raise RuntimeError("The relay to the cloud runtime did not start.")
        return self

    def stop(self) -> None:
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=5.0)


# --- the cloud runtime ----------------------------------------------------------


class NotSignedIn(Exception):
    """No Datalayer credentials: nothing can be launched there."""


class CloudRefused(Exception):
    """Datalayer will not run this agent: the message is the sentence to say.

    No credits, a reservation the credits cannot cover, a launch the platform
    refused, an environment that cannot hold an agent, a runtime that is not
    running, an agentspec the runtime does not have.
    """


def runtime_said(*, cloud: bool, app: bool) -> str:
    """What `agent` runs, said with where and what: ``cloud agent``,
    ``cloud app``, ``local agent``, ``local app``.
    Every message about stopping it (a local one), pausing it (a cloud
    one), or having done so, says it so.
    """
    return f"{'cloud' if cloud else 'local'} {'app' if app else 'agent'}"


def stopping_said(*, cloud: bool, app: bool) -> str:
    """Said while it is being stopped."""
    return f"Stopping {runtime_said(cloud=cloud, app=app)}…"


def stopped_said(*, cloud: bool, app: bool, name: str = "") -> str:
    """Said once it is stopped."""
    return f"Stopped {runtime_said(cloud=cloud, app=app)}{' ' + name if name else ''}."


def paused_said(*, app: bool, name: str, uid: str) -> str:
    """Said once a cloud runtime left is paused: how to carry on with it."""
    return (
        f"Paused {runtime_said(cloud=True, app=app)} {name}: its conversations are kept. "
        "To carry on, the Datalayer UI or:\n"
        f"  agent runtimes resume {uid}"
    )


@dataclass
class CloudLaunch:
    """A cloud runtime launched for this session, and the relay that reaches it."""

    runtime_name: str
    environment: str
    minutes: int
    ingress: str
    relay: Relay
    client: Any = field(repr=False)
    #: The runtime's own Jupyter server token: the one the Datalayer UI opens
    #: the runtime's notebooks with.
    jupyter_token: str = field(repr=False)
    credits: float = 0.0
    #: Whether this session went back to a runtime that was already running.
    attached: bool = False
    #: The agentspec the runtime's agent was created from, when known.
    agent_spec_id: Optional[str] = None
    #: Whether it runs an agent (`agent specs run --cloud`, an
    #: agent's session resumed, a deployment's) rather than an agent.
    app: bool = False
    #: Whether it is not billed: an unmetered launch.
    unmetered: bool = False
    #: Whether it was joined to go on with an open session it runs: left
    #: running as it was found when the prompt ends, nobody asked.
    joined: bool = False
    #: The name of the agent it runs (``Assistant``), when known: what every
    #: line about it says, the runtime's uid said once, where needed.
    agent_name: str = ""
    #: The ULID of the agent it runs, when known: what `agent --connect
    #: <agent-ulid>` opens a new session on.
    agent_uid: str = ""
    #: The session picked at the start to go on with (`SessionPick`): the chat
    #: goes on with it, as `agent --connect <agent-ulid>:<session-ulid>` does.
    session: str = ""

    @property
    def named(self) -> str:
        """What the lines about it call it: its agent's name, else its uid."""
        return self.agent_name or self.runtime_name

    @property
    def said(self) -> str:
        """What it is, in words: ``cloud agent`` or ``cloud app``."""
        return runtime_said(cloud=True, app=self.app)

    @property
    def server_url(self) -> str:
        return self.relay.url

    @property
    def ingress_base(self) -> str:
        """Where its own routes are, as its relay reaches them."""
        return self.relay.target

    @property
    def label(self) -> str:
        """Where the session's agent runs, in words, its name leading: for
        `/status` and the banner (the uid when its agent's name is not known).
        """
        return f"{self.named} on Datalayer ({self.environment})"

    @property
    def port(self) -> int:
        return self.relay.port

    @property
    def agent_url(self) -> str:
        return f"{self.relay.url}/api/v1/ag-ui/{CLOUD_AGENT_NAME}/"

    @property
    def jupyter_url(self) -> str:
        """The runtime's Jupyter server as a browser reaches it, with its token.

        The pod's Jupyter server is served at the runtime's ingress, as the
        Datalayer UI reaches it; the address the runtime reports for its
        sandbox (``127.0.0.1:2300``) is the pod's own. The token is the
        runtime's, valid while it runs — not the person's.
        """
        from urllib.parse import quote

        return f"{self.ingress.rstrip('/')}?token={quote(self.jupyter_token, safe='')}"

    def pause(self) -> bool:
        """Stop the relay and pause the runtime, as `agent runtimes pause`
        does (the Operator's pause route): its conversations are kept and it
        resumes on the same uid. Whether the pause was accepted.
        """
        self.relay.stop()
        try:
            return bool(self.client.pause_runtime(self.runtime_name))
        except Exception:  # noqa: BLE001 - said to the person by the caller
            return False

    def end(self) -> bool:
        """Stop the relay and delete the runtime (`agent runtimes rm`):
        for a launch whose agent never came up, with nothing to keep.
        Whether the runtime said it was deleted.
        """
        self.relay.stop()
        try:
            return bool(self.client.stop_runtime(self.runtime_name))
        except Exception:  # noqa: BLE001 - said to the person by the caller
            return False


def make_client() -> tuple[Any, str]:
    """A Datalayer client and the token it resolved, or `NotSignedIn`."""
    from agent_runtimes.client.agent_client import AgentClient

    try:
        client = AgentClient()
        token = str(client._get_api_key() or "").strip()
    except ValueError as error:
        raise NotSignedIn(str(error)) from None
    if not token:
        raise NotSignedIn("No Datalayer credentials were found.")
    return client, token


def signed_in() -> bool:
    """Whether Datalayer credentials are on this machine. Nothing is called."""
    try:
        make_client()
    except NotSignedIn:
        return False
    except Exception:  # noqa: BLE001 - a client that cannot be built offers nothing
        return False
    return True


def agent_capable(environment: Any) -> bool:
    """Whether an environment can hold an agent runtime.

    The platform's environments declare their capabilities, and only those
    with ``agent`` can (``ai-agents-env`` today). An environment that declares
    none — a user environment — is not ruled out: it is offered only when
    named (``--env``).
    """
    capabilities = (getattr(environment, "metadata", None) or {}).get("capabilities")
    if not isinstance(capabilities, list) or not capabilities:
        return False
    return any(
        isinstance(cap, dict)
        and cap.get("name") == "agent"
        and cap.get("enabled", True) is not False
        for cap in capabilities
    )


def declares_capabilities(environment: Any) -> bool:
    """Whether an environment says what it can do."""
    capabilities = (getattr(environment, "metadata", None) or {}).get("capabilities")
    return isinstance(capabilities, list) and bool(capabilities)


def is_agent_runtime(runtime: Any) -> bool:
    """Whether a running runtime runs an agent: the kind the Operator gave it
    (``agent``, as against ``sandbox``: a code runtime launched in an agent
    environment is no agent). A runtime read without a kind — one this
    client launched — is judged by its environment.
    """
    kind = str(getattr(runtime, "kind", "") or "")
    if kind:
        return kind == "agent"
    return in_agent_environment(runtime)


def in_agent_environment(runtime: Any) -> bool:
    """Whether a runtime runs in an environment that can hold an agent: a
    sandbox there can be named with ``--runtime`` and given one.
    """
    return str(getattr(runtime, "environment", "")).endswith("agents-env")


@dataclass
class CloudOffer:
    """What Datalayer offers this person, read from its API before anything is launched."""

    #: Every environment the account sees.
    environments: list[Any]
    #: The person's running runtimes, of every kind.
    running: list[Any]
    #: Credits left, or None when the usage service did not say.
    credits: Optional[float] = None

    @property
    def agent_environments(self) -> list[Any]:
        """The environments that can hold an agent."""
        return [env for env in self.environments if agent_capable(env)]

    @property
    def agent_runtimes(self) -> list[Any]:
        """The running agent runtimes the prompt can go back to.

        A deployment's runtime (one naming its agent spec or its
        deployment) is left out: it serves that agent's own routes only,
        so going back to it waited for an answer that never came.
        """
        return [
            r
            for r in self.running
            if is_agent_runtime(r)
            and not getattr(r, "agentspec_uid", "")
            and not getattr(r, "deployment_uid", "")
        ]


def read_credits(client: Any) -> Optional[float]:
    """The credits left on the account, from IAM's usage, or None."""
    try:
        payload = client._get_usage_credits()
        credits = (payload.get("credits") or {}).get("credits")
        return float(credits) if credits is not None else None
    except Exception:  # noqa: BLE001 - unknown is said as unknown
        return None


def read_offer(client: Any, credits: bool = True) -> CloudOffer:
    """The environments, the running runtimes and the credits, read-only.

    Without ``credits`` they are not read (None, as when unknown): for a
    runtime that is reached, never launched, after they were already said.
    """
    try:
        environments = list(client.list_environments())
    except Exception as error:  # noqa: BLE001
        raise CloudRefused(
            f"Datalayer did not list its environments: {error}"
        ) from None
    try:
        running = list(client.list_runtimes())
    except Exception:  # noqa: BLE001 - a listing that fails launches anew
        running = []
    return CloudOffer(environments, running, read_credits(client) if credits else None)


def agentspec_name(agent_spec_id: str) -> str:
    """An agentspec's name as the catalogue says it (``Assistant``), else its id."""
    try:
        from agent_runtimes.specs.agents import get_agent_spec

        found = get_agent_spec(agent_spec_id)
    except Exception:  # noqa: BLE001 - a catalogue that cannot be read: the id
        found = None
    return str(getattr(found, "name", "") or "").strip() or agent_spec_id


def runtime_agentspecs(runtime: Any) -> list[str]:
    """The agentspecs of the agents on a running runtime, as the Operator
    records them (``agentSpecId``, or ``agent_spec_id``).
    """
    return sorted(
        {
            str(agent.get("agent_spec_id") or agent.get("agentSpecId") or "")
            for agent in getattr(runtime, "agents", None) or []
            if agent.get("agent_spec_id") or agent.get("agentSpecId")
        }
    )


def runtime_agent_name(runtime: Any) -> str:
    """The name of the agents on a running runtime (``Assistant``), or ""."""
    return ", ".join(agentspec_name(spec) for spec in runtime_agentspecs(runtime))


def runtime_line(runtime: Any, phase: str = "") -> str:
    """A running runtime as the workspace names it: its agent's name, its
    sessions (as the Operator records them), its environment, its phase when
    known, and the minutes it has left, then its uid, once.
    """
    uid = str(getattr(runtime, "runtime_name", "") or "")
    count = int(getattr(runtime, "sessions", 0) or 0)
    sessions = f"{count} session" + ("" if count == 1 else "s")
    left = minutes_left(getattr(runtime, "expired_at", None))
    # Its agent's name when it names one; "An agent" when none (a Blank
    # agent), never "no agent yet", which read as no session (the user,
    # 5 December 2026), nor the runtime's generated name.
    parts = [sessions, str(runtime.environment)]
    if phase:
        parts.append(phase)
    if left is not None:
        parts.append(f"{left} min left")
    return f"{runtime_agent_name(runtime) or 'An agent'} — {', '.join(parts)} · {uid}"


def offer_lines(offer: CloudOffer) -> list[str]:
    """What Datalayer offers, as the lines shown before anything is chosen.

    The running agents are not listed: the picker right below lists them
    (`choose_running`), and `agent runtimes ls` does without a terminal.
    """
    lines: list[str] = []
    if offer.credits is None:
        lines.append("Credits: not known (the usage service did not say).")
    else:
        lines.append(f"Credits: {offer.credits:,.2f} left.")
    lines.append("Models: /models lists them once connected.")
    return lines


def check_credits(credits: Optional[float], environment: Any, minutes: int) -> None:
    """Refuse a reservation the credits left cannot cover."""
    if credits is None:
        return
    if credits <= 0:
        raise CloudRefused(
            "No credits left on Datalayer: add credits to the account, or run it on this machine (--local)."
        )
    cost = credits_for(environment, minutes)
    if cost > credits:
        raise CloudRefused(
            f"Reserving {minutes} min of {environment.name} costs at most {cost:.2f} credits "
            f"and {credits:.2f} are left: reserve fewer minutes (--minutes)."
        )


def describe(environment: Any) -> str:
    """An environment's description in one line: its own, without markup, else its title."""
    import html
    import re

    raw = str((getattr(environment, "metadata", None) or {}).get("description") or "")
    text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", raw)).split())
    text = text or str(getattr(environment, "title", "") or "")
    return text if len(text) <= 50 else text[:47].rstrip() + "..."


#: Why an environment that says what it can do is not offered for an agent.
NO_AGENT = "cannot launch an agent (no agent capability)"


#: The picker's lines that open the environments it does not show at first.
SHOW_DISABLED = "__show_disabled__"
SHOW_HIDDEN = "__show_hidden__"


def _environment_title(env: Any) -> str:
    per_minute = credits_for(env, 1)
    rate = f"{per_minute:.3f} credits a minute" if per_minute else "not priced"
    about = describe(env)
    return f"{env.name} — {about}, {rate}" if about else f"{env.name} — {rate}"


def environment_choices(
    environments: list[Any],
    *,
    show_disabled: bool = False,
    show_hidden: bool = False,
) -> list[tuple[str, str, str]]:
    """The environments as offered: those that can launch an agent, then a
    line to show the disabled ones (they say they cannot hold an agent:
    shown greyed, with why) and a line to show the hidden ones (they say
    nothing of their capabilities, as a user environment: shown, to be
    tried). A line is gone once what it shows is shown.
    """
    declared = [env for env in environments if declares_capabilities(env)]
    capable = sorted(
        (env for env in declared if agent_capable(env)), key=lambda e: e.name
    )
    disabled = sorted(
        (env for env in declared if not agent_capable(env)), key=lambda e: e.name
    )
    hidden = sorted(
        (env for env in environments if not declares_capabilities(env)),
        key=lambda e: e.name,
    )
    choices: list[tuple[str, str, str]] = [
        (_environment_title(env), env.name, "") for env in capable
    ]
    if show_hidden:
        choices.extend((_environment_title(env), env.name, "") for env in hidden)
    if show_disabled:
        choices.extend(
            (_environment_title(env), env.name, NO_AGENT) for env in disabled
        )
    if disabled and not show_disabled:
        choices.append(
            (f"Show disabled environments ({len(disabled)})", SHOW_DISABLED, "")
        )
    if hidden and not show_hidden:
        choices.append((f"Show hidden environments ({len(hidden)})", SHOW_HIDDEN, ""))
    return choices


def environment_question(agent_name: str = "") -> str:
    """What the environment is asked with, naming the agent launched."""
    return (
        f"Choose the environment to launch {agent_name} agent"
        if agent_name
        else "Choose the environment to launch the agent"
    )


def choose_environment(
    environments: list[Any],
    *,
    environment: Optional[str] = None,
    can_ask: bool,
    ask: Optional[Callable[..., Optional[str]]] = None,
    agent_name: str = "",
) -> Any:
    """The environment of a new cloud runtime: the one named, else the person's pick.

    Every environment the SDK lists that says what it can do is shown, with
    its description and what a minute costs; only those that can launch an
    agent can be picked. The default is the first of those
    (``ai-agents-env`` when offered). Without somebody to ask, the default
    is taken only when it is ``ai-agents-env`` or the one that fits: several
    others are refused, to be named. Named with ``--env``, an
    environment that says it cannot hold an agent is refused; one that says
    nothing is tried.
    """
    by_name = {env.name: env for env in environments}
    supported = [env for env in environments if agent_capable(env)]
    if environment:
        named = by_name.get(environment)
        if named is None:
            raise CloudRefused(
                f"There is no environment named “{environment}” on Datalayer. "
                f"Agent environments: {', '.join(e.name for e in supported) or 'none'}."
            )
        if declares_capabilities(named) and not agent_capable(named):
            raise CloudRefused(
                f"{environment} {NO_AGENT}; agent environments: "
                f"{', '.join(e.name for e in supported) or 'none'}."
            )
        return named
    if not supported:
        raise CloudRefused(
            "No environment that can launch an agent is offered to this account on Datalayer."
        )
    default = by_name.get(DEFAULT_ENVIRONMENT, supported[0])
    if not agent_capable(default):
        default = supported[0]
    if not can_ask:
        if default.name != DEFAULT_ENVIRONMENT and len(supported) > 1:
            raise CloudRefused(
                f"Several environments can launch an agent "
                f"({', '.join(e.name for e in supported)}) and {DEFAULT_ENVIRONMENT} "
                "is not one of them: name one with --env."
            )
        return default
    shown = {"show_disabled": False, "show_hidden": False}
    while True:
        answer = (ask or _select)(
            environment_question(agent_name),
            environment_choices(environments, **shown),
            default.name,
        )
        if answer is None:
            raise KeyboardInterrupt
        if answer == SHOW_DISABLED:
            shown["show_disabled"] = True
        elif answer == SHOW_HIDDEN:
            shown["show_hidden"] = True
        else:
            return by_name[answer]


def credits_for(environment: Any, minutes: int) -> float:
    """The most a reservation can cost, in credits."""
    return float(getattr(environment, "burning_rate", 0.0) or 0.0) * 60.0 * minutes


def choose_minutes(
    environment: Any,
    *,
    minutes: Optional[int] = None,
    can_ask: bool,
    ask: Optional[Callable[..., Optional[str]]] = None,
) -> int:
    """For how long to reserve the runtime: the flag, else the person, else the default."""
    if minutes is not None:
        problem = minutes_problem(str(minutes))
        if problem:
            raise ValueError(problem)
        return int(minutes)
    if not can_ask:
        return DEFAULT_MINUTES
    rate = credits_for(environment, 1)
    answer = (ask or _text)(
        f"For how many minutes? ({rate:.2f} credits a minute; paused when you leave, if you say so)",
        str(DEFAULT_MINUTES),
        lambda text: minutes_problem(text) or True,
    )
    if answer is None:
        raise KeyboardInterrupt
    return int(answer)


def wait_until_ready(relay_url: str, timeout: float = 180.0) -> bool:
    """Whether the runtime answers through the relay before the timeout."""
    import httpx

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            response = httpx.get(f"{relay_url}/health", timeout=5.0)
            if response.status_code == 200:
                return True
        except httpx.HTTPError:
            pass
        time.sleep(2.0)
    return False


def set_up_by_datalayer(spec: Any) -> bool:
    """Whether a runtime's agent record is the one Datalayer set it up with.

    A pooled runtime starts its agent from the image's agentspec before it is
    anybody's (``_create_and_register_cli_agent``, a record with an ``id``).
    Once assigned, Datalayer's start hooks give it the account's secrets and
    configure that agent again through ``configure-from-spec``, which records
    the request it was created from (``CreateAgentRequest``: no ``id``, its
    ``selected_mcp_servers``).
    """
    return (
        isinstance(spec, dict) and "selected_mcp_servers" in spec and "id" not in spec
    )


def agent_failed_reason(agent: Any) -> Optional[str]:
    """The Operator's reason when an Agent (``GET /agents/{uid}``) is failed, else None."""
    if not isinstance(agent, dict):
        return None
    said = agent.get("status")
    status: dict[str, Any] = said if isinstance(said, dict) else {}
    phase = str(agent.get("phase") or status.get("phase") or "").strip().lower()
    if phase != "failed":
        return None
    reason = str(agent.get("reason") or status.get("reason") or "").strip()
    return reason or "the Operator gives no reason"


def wait_until_set_up(
    relay_url: str,
    timeout: float = 180.0,
    failed: Optional[Callable[[], Optional[str]]] = None,
) -> bool:
    """Whether Datalayer has set the runtime up before the timeout.

    Its agent answers from the moment the pod starts, before the runtime is
    set up for the account: an agent configured on it then finds none
    of the account's secrets (an owner's connection does not start), and is
    replaced by the platform's own configuration when it comes.

    The runtime says ``running`` once its pod is up, even when its setup
    failed: ``failed`` reads the Agent's own phase at each turn, and its
    reason, when it is failed, is the `CloudRefused` raised.
    """
    import httpx

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if failed is not None:
            reason = failed()
            if reason:
                raise CloudRefused(f"The agent failed: {reason}.".replace("..", "."))
        try:
            response = httpx.get(
                f"{relay_url}/api/v1/configure/agents/{CLOUD_AGENT_NAME}/spec",
                timeout=10.0,
            )
            answered = response.json() if response.status_code == 200 else None
            if isinstance(answered, dict) and answered.get("set_up_refused"):
                # A secret its specs declare was not given: said now.
                raise CloudRefused(str(answered["set_up_refused"]))
            if set_up_by_datalayer(answered):
                return True
        except (httpx.HTTPError, ValueError):
            pass
        time.sleep(2.0)
    return False


def minutes_left(expired_at: Any, now: Optional[float] = None) -> Optional[int]:
    """What remains of a reservation, in whole minutes, or None when unknown."""
    from datetime import datetime

    now = time.time() if now is None else now
    try:
        end = float(expired_at)
    except (TypeError, ValueError):
        try:
            end = datetime.fromisoformat(
                str(expired_at).replace("Z", "+00:00")
            ).timestamp()
        except ValueError:
            return None
    if end > 1e12:  # milliseconds
        end /= 1000.0
    return max(0, int((end - now) // 60))


def runtime_phases(client: Any) -> dict[str, str]:
    """The phase of each of the person's runtimes, by uid, as their Agents
    say it (``GET /agents``: running, paused…); empty when they cannot be read.
    The runtimes' own listing holds a paused runtime too, without its phase.
    """
    try:
        agents = client.list_agents()
    except Exception:  # noqa: BLE001 - unread: no phase is said
        return {}
    phases: dict[str, str] = {}
    for agent in agents or []:
        for held in agent.get("runtimes") or []:
            uid = str(held.get("object") or "").removeprefix("runtime-").lower()
            if uid:
                phases[uid] = str(held.get("phase") or agent.get("phase") or "")
    return phases


#: The answers of the start's first question that launch rather than go back.
LAUNCH_DEFAULT = "__default__"
LAUNCH_NEW = "__new__"


@dataclass(frozen=True)
class SessionPick:
    """A session picked at the start: gone on with on the runtime it runs on."""

    runtime_name: str
    session_uid: str
    agent_uid: str
    #: The session's state, ``open`` or ``paused``.
    state: str = field(default="", compare=False)

    @property
    def address(self) -> str:
        """Name the session as `agent --connect` does: ``<agent-ulid>:<session-ulid>``."""
        return f"{self.agent_uid}:{self.session_uid}"


@dataclass(frozen=True)
class DraftPick:
    """A draft of yours picked at the start: launched, as its own Agent."""

    agent_uid: str
    name: str = ""


def draft_to_launch(
    client: Any, draft: DraftPick
) -> tuple[str, Optional[dict[str, Any]]]:
    """What launches a draft: its catalogue agentspec's id when it was made
    from the catalogue and the catalogue still has it, else its spec whole
    (as `agent specs run --cloud` launches one). Refused (`CloudRefused`) in
    the server's sentence, or when the draft holds no spec.
    """
    from agent_runtimes.client.agent_client import AgentRefusedError

    try:
        made_by = str(client.get_agent(draft.agent_uid).get("made_by") or "")
        spec = dict(client.get_agent_definition(draft.agent_uid).get("spec") or {})
    except AgentRefusedError as refused:
        raise CloudRefused(
            f"Datalayer did not give the draft {draft.name or draft.agent_uid}: {refused.reason}"
        ) from None
    if not spec:
        raise CloudRefused(
            f"The draft {draft.name or draft.agent_uid} holds no agent spec yet: "
            "write it in the Studio first."
        )
    spec_id = str(spec.get("id") or "")
    if made_by == "catalogue" and spec_id in _raw_catalogue():
        return spec_id, None
    from agent_runtimes.commands.agentspecs import BOOTSTRAP_AGENT_SPEC_ID

    return BOOTSTRAP_AGENT_SPEC_ID, spec


def session_line(session: dict[str, Any], runtime: Any, phase: str = "") -> str:
    """A session as the start lists it: its agent, its name, its turns, its
    environment, its phase when known, then its address, once.
    """
    turns = int(session.get("turns") or 0)
    parts = [f"{turns} turn" + ("" if turns == 1 else "s"), str(runtime.environment)]
    if phase:
        parts.append(phase)
    name = str(session.get("name") or "").strip() or "a session"
    agent = runtime_agent_name(runtime) or "An agent"
    return f"{agent} — {name}, {', '.join(parts)} · {session['address']}"


def sessions_on(sessions: list[dict[str, Any]], runtime: Any) -> list[dict[str, Any]]:
    """The open and paused sessions of ``sessions`` a runtime runs, each with
    its address (the Operator names its agent), newest activity first.
    """
    name = str(runtime.runtime_name).lower()
    return [
        one
        for one in sessions
        if one.get("state") in ("open", "paused")
        and one.get("address")
        and str((one.get("runs_on") or {}).get("uid") or "").lower() == name
    ]


def default_agent_label(spec_id: str) -> str:
    """The default agentspec as the start offers it: ``🧾 Accountant``."""
    try:
        from agent_runtimes.specs.agents import get_agent_spec

        found = get_agent_spec(spec_id)
    except Exception:  # noqa: BLE001 - a catalogue that cannot be read: the id
        found = None
    emoji = str(getattr(found, "emoji", "") or "").strip()
    name = str(getattr(found, "name", "") or "").strip() or spec_id
    return f"{emoji} {name}".strip()


def choose_start(
    runtimes: list[Any],
    *,
    can_ask: bool,
    ask: Optional[Callable[..., Optional[str]]] = None,
    agent_id: Optional[str] = None,
    phases: Optional[dict[str, str]] = None,
    default: Optional[str] = None,
    sessions: Optional[list[dict[str, Any]]] = None,
) -> Any:
    """The start's first question: a session to go on with, or a launch.

    Each open or paused session of ``sessions`` a running or paused agent
    runtime runs is listed, by its agent, name, turns and address
    (`session_line`); a runtime that runs none of them is listed itself.

    Each running or paused agent runtime (of ``agent_id`` when named, or
    of none yet), said by its agent's name, sessions, environment, phase
    (``phases``) and uid; then ``Launch default agent (<default>)`` when a
    default is offered, and ``Launch a new agent``. Asked when there is an
    agent to go back to or a default to offer, and somebody to ask.

    Returns
    -------
    Any
        The session picked (`SessionPick`) or the runtime picked (a paused
        one is resumed by the caller), `LAUNCH_DEFAULT`, `LAUNCH_NEW`, or None
        when nothing was asked.
    """
    phases = phases or {}
    agents = [r for r in runtimes if is_agent_runtime(r)]
    if agent_id:
        # Those of another agentspec are left out; one that names none yet is
        # given this one when picked (`ensure_agentspec`).
        agents = [
            r for r in agents if agent_id in (runtime_agentspecs(r) or [agent_id])
        ]
    if not can_ask or not (agents or default):
        return None
    choices: list[tuple[str, Any]] = []
    picks: dict[str, Any] = {}
    for runtime in agents:
        phase = phases.get(str(runtime.runtime_name).lower(), "")
        verb = "Resume" if phase == "paused" else "Reconnect to"
        listed = sessions_on(sessions or [], runtime)
        for session in listed:
            pick = SessionPick(
                runtime_name=str(runtime.runtime_name),
                session_uid=str(session["uid"]),
                agent_uid=str(session["address"]).partition(":")[0],
                state=str(session.get("state") or ""),
            )
            picks[pick.address] = pick
            choices.append(
                (f"Resume {session_line(session, runtime, phase)}", pick.address)
            )
        if not listed:
            choices.append(
                (f"{verb} {runtime_line(runtime, phase)}", runtime.runtime_name)
            )
    if default:
        choices.append((f"Launch default agent ({default})", LAUNCH_DEFAULT))
    choices.append(("Launch a new agent", LAUNCH_NEW))
    question = (
        (
            "You have sessions on Datalayer."
            if picks
            else "You have agents on Datalayer."
        )
        if agents
        else "Which agent do you launch?"
    )
    answer = (ask or _select)(question, choices, choices[0][1])
    if answer is None:
        raise KeyboardInterrupt
    if answer in (LAUNCH_DEFAULT, LAUNCH_NEW):
        return answer
    if answer in picks:
        return picks[answer]
    return next((r for r in agents if r.runtime_name == answer), None)


def choose_running(
    runtimes: list[Any],
    *,
    can_ask: bool,
    ask: Optional[Callable[..., Optional[str]]] = None,
    agent_id: Optional[str] = None,
    phases: Optional[dict[str, str]] = None,
) -> Optional[Any]:
    """A running or paused agent runtime to go back to, or None to launch a
    new one (`choose_start` without a default offered).
    """
    picked = choose_start(
        runtimes, can_ask=can_ask, ask=ask, agent_id=agent_id, phases=phases
    )
    return None if picked in (None, LAUNCH_DEFAULT, LAUNCH_NEW) else picked


def resume_running(
    client: Any, runtime: Any, status: Callable[[str], None], timeout: float = 300.0
) -> Any:
    """Resume a paused runtime picked to go back to, and the runtime it runs
    on once it runs again: refused (`CloudRefused`) in a sentence.

    A resume places the agent on a runtime of the pool, under a new uid and
    address: ``GET /runtimes/{uid}`` on the paused uid answers that runtime,
    which is the one reached, never a listing searched for the old uid.
    """
    from types import SimpleNamespace

    from agent_runtimes.commands.runtimes import (
        RuntimesRefused,
        environment_of,
        wait_for_phase,
    )

    uid = str(runtime.runtime_name)
    status(f"Resuming {runtime_agent_name(runtime) or uid}…")
    try:
        answer = client.runtimes.resume(uid)
        if isinstance(answer, dict) and not answer.get("success", True):
            raise RuntimesRefused(
                f"Runtime {uid} was not resumed: {answer.get('message') or 'no answer'}."
            )
        record = wait_for_phase(
            client,
            uid,
            "running",
            undone="paused",
            timeout=timeout,
            say=lambda sentence: None,
            said="resuming",
            accepted=True,
        )
    except RuntimesRefused as refused:
        raise CloudRefused(str(refused)) from None
    ingress = str(record.get("ingress") or "")
    if not ingress:
        raise CloudRefused(f"Runtime {uid} was resumed and says no address.")
    return SimpleNamespace(
        runtime_name=str(record.get("runtime_name") or record.get("uid") or uid),
        environment=environment_of(record) or str(runtime.environment),
        ingress=ingress,
        jupyter_token=str(record.get("token") or ""),
        expired_at=record.get("expired_at"),
        unmetered=bool(record.get("unmetered", False)),
        agents=list(record.get("agents") or getattr(runtime, "agents", None) or []),
        kind="agent",
        sessions=int(getattr(runtime, "sessions", 0) or 0),
    )


def speak_ag_ui(relay_url: str, timeout: float = 120.0) -> bool:
    """Whether the runtime's agent answers over AG-UI, which the terminal speaks.

    A cloud runtime configures its agent from the agentspec for the browser,
    over Vercel AI. The runtime is this session's alone, so its agent is
    moved to AG-UI once it exists.
    """
    import httpx

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            listed = httpx.get(
                f"{relay_url}/api/v1/runtime-agents", timeout=10.0
            ).json()
            agents = listed.get("agents") or []
        except (httpx.HTTPError, ValueError):
            agents = []
        agent = next((a for a in agents if a.get("id") == CLOUD_AGENT_NAME), None)
        if agent is not None:
            if agent.get("transport") == "ag-ui":
                return True
            try:
                response = httpx.patch(
                    f"{relay_url}/api/v1/runtime-agents/{CLOUD_AGENT_NAME}/transport",
                    json={"transport": "ag-ui"},
                    timeout=20.0,
                )
                if response.status_code < 300:
                    return True
            except httpx.HTTPError:
                pass
        time.sleep(2.0)
    return False


def library_has(relay_url: str, agent_spec_id: str) -> Optional[bool]:
    """Whether the runtime's library has an agentspec, or None when it does not say."""
    import httpx

    try:
        response = httpx.get(
            f"{relay_url}/api/v1/runtime-agents/library/{agent_spec_id}", timeout=15.0
        )
    except httpx.HTTPError:
        return None
    if response.status_code == 404:
        return False
    return True if response.status_code < 300 else None


def runtime_agentspec(relay_url: str) -> Optional[str]:
    """The agentspec the runtime's agent was created from, or None."""
    import httpx

    try:
        response = httpx.get(
            f"{relay_url}/api/v1/configure/agents/{CLOUD_AGENT_NAME}/spec",
            timeout=15.0,
        )
        if response.status_code != 200:
            return None
        payload = response.json()
    except (httpx.HTTPError, ValueError):
        return None
    spec_id = payload.get("agent_spec_id") if isinstance(payload, dict) else None
    return str(spec_id) if spec_id else None


def unavailable(agent_spec_id: str, runtime_name: str) -> CloudRefused:
    """The refusal of an agentspec the runtime's library does not have."""
    return CloudRefused(
        f"The agentspec {agent_spec_id} is not available on {runtime_name}: "
        "its library does not have it (the runtime's agentspecs are older or newer than this machine's)."
    )


def ensure_agentspec(
    relay_url: str,
    agent_spec_id: str,
    *,
    runtime_name: str,
    token: str,
    agent_setup: Optional[dict[str, Any]] = None,
) -> bool:
    """Make the runtime's agent the chosen agentspec's. Whether it was changed.

    A runtime holds one agent, ``default``. Going back to a runtime with
    another agentspec reconfigures that agent from the spec, through the
    same route the platform's companion calls at launch.
    """
    import httpx

    if runtime_agentspec(relay_url) == agent_spec_id:
        return False
    if library_has(relay_url, agent_spec_id) is False:
        raise unavailable(agent_spec_id, runtime_name)
    try:
        response = httpx.post(
            f"{relay_url}/api/v1/runtime-agents/configure-from-spec",
            json={
                "agent_spec_id": agent_spec_id,
                "transport": "ag-ui",
                "user_token": token,
                **(agent_setup or {}),
            },
            timeout=120.0,
        )
    except httpx.HTTPError as error:
        raise CloudRefused(
            f"{runtime_name} did not take the agentspec {agent_spec_id}: {error}"
        ) from None
    if response.status_code == 404:
        raise unavailable(agent_spec_id, runtime_name)
    if response.status_code >= 300:
        raise CloudRefused(
            f"{runtime_name} did not take the agentspec {agent_spec_id} "
            f"({response.status_code}): {response.text[:200]}"
        )
    return True


def label_agent(client: Any, token: str, runtime: Any, agent_spec_id: str) -> bool:
    """Tell the Operator a sandbox's runtime now runs an agent. Whether it was told.

    The Operator alone writes what a runtime runs (its ``kind`` label,
    WHAT_RUNS 2.2): an agent created on a sandbox's runtime turns it into
    an agent's, through ``POST /api/runtimes/v1/runtimes/{uid}/agent``, so
    every list reads it as an agent from then on. Only a sandbox's runtime
    is relabelled: an agent's or an agent's keeps its kind (the
    Operator refuses them), so nothing is asked for one.
    """
    import httpx

    if getattr(runtime, "kind", "") != "sandbox":
        return False
    uid = str(getattr(runtime, "uid", "") or getattr(runtime, "runtime_name", ""))
    runtimes_url = str(client._urls.runtimes_url).rstrip("/")
    try:
        response = httpx.post(
            f"{runtimes_url}/api/runtimes/v1/runtimes/{uid}/agent",
            json={"agent_spec_id": agent_spec_id},
            headers={"Authorization": f"Bearer {token}"},
            timeout=30.0,
        )
    except httpx.HTTPError as error:
        raise CloudRefused(
            f"Datalayer was not told that {uid} now runs {agent_spec_id}: {error}"
        ) from None
    if response.status_code >= 300:
        raise CloudRefused(
            f"Datalayer refused to note that {uid} now runs {agent_spec_id} "
            f"({response.status_code}): {response.text[:200]}"
        )
    runtime.kind = "agent"
    return True


def runtime_agent_uid(relay_url: str) -> str:
    """The ULID of the agent the runtime serves (`CLOUD_AGENT_NAME`), as the
    runtime says it: what its sessions' addresses name,
    ``<agent-ulid>:<session-ulid>``, and what `agent --connect <agent-ulid>`
    finds. Not the ULID of the Agent object a launch makes (`make_agent`):
    the runtime mints its agent's own. ``""`` when the runtime does not say
    (a session's address is then asked of the Operator, `session_address`).
    """
    from agent_runtimes.sessions.remote import agent_uid_at

    try:
        return agent_uid_at(relay_url, CLOUD_AGENT_NAME, timeout=10.0)
    except Exception:  # noqa: BLE001 - a hint the Operator stands in for
        return ""


def find_running(offer: CloudOffer, name: str) -> Any:
    """The running agent runtime ``--runtime`` names, by its name, uid or given name."""
    for runtime in offer.running:
        names = {
            str(getattr(runtime, attr, "") or "")
            for attr in ("runtime_name", "uid", "name")
        }
        if name in names:
            if not in_agent_environment(runtime):
                raise CloudRefused(
                    f"{name} runs {runtime.environment}, which holds no agent."
                )
            return runtime
    listed = ", ".join(str(r.runtime_name) for r in offer.agent_runtimes) or "none"
    raise CloudRefused(
        f"No agent named {name} is running on Datalayer (running: {listed})."
    )


def _attach(
    runtime: Any,
    *,
    agent_spec_id: Optional[str],
    client: Any,
    token: str,
    status: Callable[[str], None],
    agent_setup: Optional[dict[str, Any]] = None,
) -> Optional[CloudLaunch]:
    """Reach a running runtime through a relay, or None when it does not answer."""
    from agent_runtimes.client.agent_client import build_agent_runtimes_base_url

    relay = Relay(
        target=build_agent_runtimes_base_url(runtime.ingress), token=token
    ).start()
    back = CloudLaunch(
        runtime_name=str(runtime.runtime_name),
        environment=str(runtime.environment),
        minutes=minutes_left(getattr(runtime, "expired_at", None)) or 0,
        ingress=str(runtime.ingress),
        relay=relay,
        client=client,
        jupyter_token=str(runtime.jupyter_token),
        attached=True,
        unmetered=bool(getattr(runtime, "unmetered", False)),
        agent_name=runtime_agent_name(runtime),
    )
    status(f"Reconnecting to {back.named}…")
    if not wait_until_ready(relay.url, timeout=30.0):
        relay.stop()
        return None
    try:
        if agent_spec_id and ensure_agentspec(
            relay.url,
            agent_spec_id,
            runtime_name=back.runtime_name,
            token=token,
            agent_setup=agent_setup,
        ):
            back.agent_name = agentspec_name(agent_spec_id)
            status(f"{back.runtime_name} now runs {back.agent_name}.")
    except CloudRefused:
        relay.stop()
        raise
    if not speak_ag_ui(relay.url, timeout=30.0):
        relay.stop()
        return None
    back.agent_spec_id = agent_spec_id or runtime_agentspec(relay.url)
    if back.agent_spec_id and not back.agent_name:
        back.agent_name = agentspec_name(back.agent_spec_id)
    if back.agent_spec_id:
        try:
            label_agent(client, token, runtime, back.agent_spec_id)
        except CloudRefused:
            relay.stop()
            raise
    back.agent_uid = runtime_agent_uid(relay.url)
    return back


def attached_refusal(runtime_name: str, agentspec_name: str) -> str:
    """Why an agent refused on a runtime it was attached to cannot be
    set up there, and what to do.

    Secrets reach a runtime once, from its companion, when it is launched:
    a runtime launched for something else was given that one's, and nothing
    can give it the agent's afterwards.
    """
    return (
        f"{runtime_name} was not launched for {agentspec_name}: a runtime is given "
        "an agent's secrets when it is launched for it. Run it without "
        "--runtime to launch one for it."
    )


@functools.lru_cache(maxsize=1)
def _raw_catalogue() -> dict[str, dict[str, Any]]:
    """The catalogue's agentspecs as written, by id: read once (each read parses every file)."""
    from agentspecs.agents import load_raw_agents

    return load_raw_agents()


def agent_definition(
    agent_id: str, agentspec: Optional[dict[str, Any]] = None
) -> tuple[str, dict[str, Any]]:
    """How the Agent of a launch is made and its spec: ``spec`` for an agent
    spec given whole (a file, the Studio's, a deployment's), else ``catalogue``
    for the catalogue's agentspec ``agent_id``; refused (`CloudRefused`) when
    the catalogue has no such agentspec.

    The catalogue's spec is sent as the catalogue writes it
    (`agentspecs.agents.load_raw_agents`), its MCP servers and skills by
    reference (``belgium-open-data:0.0.1``): the runtime parses it with
    agentspecs' ``parse_agent``, which refuses the resolved model this
    package serves (each MCP server expanded into its catalogue entry).
    """
    if agentspec:
        return "spec", dict(agentspec)
    found = _raw_catalogue().get(agent_id)
    if found is None:
        raise CloudRefused(
            f"No agentspec {agent_id} in the catalogue: `agent specs ls` lists them."
        )
    return "catalogue", copy.deepcopy(found)


def agent_name_of(spec: dict[str, Any], agent_id: str, label: Optional[str]) -> str:
    """The name the Agent of a launch is made with: its spec's, else the label, else the id."""
    return str(spec.get("name") or label or agent_id).strip()


def run_as_entity(client: Any, said: str) -> dict[str, Any]:
    """The billing entity ``--run-as`` names (`agent_runtimes.agents.hosted.run_as`),
    the caller's memberships read from IAM once. `HostedRefused` in a sentence.
    """
    import httpx

    from agent_runtimes.agents.hosted import read_people, run_as

    with httpx.Client(
        timeout=20.0, headers={"Authorization": f"Bearer {client._get_api_key()}"}
    ) as http:
        return run_as(said, read_people(http, client.urls.iam_url))


def make_agent(
    client: Any,
    agent_id: str,
    *,
    max_credits: float,
    agentspec: Optional[dict[str, Any]] = None,
    label: Optional[str] = None,
    run_as: Optional[str] = None,
    given_name: Optional[str] = None,
) -> str:
    """Make the Agent a launch runs, with its launch choices; its uid.

    ``given_name`` (`agent runtimes create --name`) names the Agent outright,
    before its spec's name: the agent and its runtime then carry one name.

    It runs as (and is billed to) the account ``run_as`` names
    (`agent_runtimes.agents.hosted.run_as`), else the account the CLI bills
    (`AgentClient.billing_entity`); at most ``max_credits`` a launch, on
    Datalayer, no mounts. Refused in a sentence (`CloudRefused`): a limit
    reached, a choice refused, an account the caller is no member of. Nothing
    is launched without one.
    """
    from agent_runtimes.agents.hosted import HostedRefused
    from agent_runtimes.client.agent_client import AgentRefusedError

    made_by, spec = agent_definition(agent_id, agentspec)
    name = str(given_name or "").strip() or agent_name_of(spec, agent_id, label)
    tags = [str(t) for t in spec.get("tags") or [] if isinstance(t, str)]
    try:
        entity = run_as_entity(client, run_as) if run_as else None
    except HostedRefused as refused:
        raise CloudRefused(str(refused)) from None
    try:
        agent = client.create_agent(
            made_by=made_by,
            name=name,
            description=str(spec.get("description") or ""),
            tags=tags,
            spec=spec,
            max_credits=max_credits,
            **({"billing_entity": entity} if entity else {}),
        )
    except AgentRefusedError as refused:
        raise CloudRefused(
            f"Datalayer did not make the agent {name}: {refused.reason}"
        ) from None
    uid = str(agent.get("uid") or "")
    if not uid:
        raise CloudRefused(f"Datalayer made the agent {name} but named no uid.")
    return uid


def draft_left(client: Any, agent_uid: str) -> str:
    """The Agent of a refused launch, deleted so it holds no draft; said in a sentence."""
    from agent_runtimes.client.agent_client import AgentRefusedError

    try:
        client.delete_agent(agent_uid)
    except AgentRefusedError as refused:
        return f"Its agent {agent_uid} is left as a draft ({refused.reason}): `agent ls --phase draft`."
    return f"Its agent {agent_uid} was deleted."


def launch_cloud(
    agent_id: Optional[str],
    *,
    label: Optional[str] = None,
    reconnect: bool = True,
    environment: Optional[str] = None,
    minutes: Optional[int] = None,
    runtime: Optional[str] = None,
    offer: Optional[CloudOffer] = None,
    can_ask: Optional[bool] = None,
    status: Callable[[str], None] = lambda message: None,
    note: Callable[[str], None] = lambda message: None,
    agentspec: Optional[dict[str, Any]] = None,
    agent_setup: Optional[dict[str, Any]] = None,
    pick_agent: Optional[Callable[[], str]] = None,
    run_as: Optional[str] = None,
) -> CloudLaunch:
    """Launch a cloud runtime for an agent, or go back to one, and the relay that reaches it.

    ``runtime`` names a running runtime to attach to, and nothing is launched.
    Otherwise a running agent runtime is offered first, then a new one
    is reserved in an environment that can launch an agent, chosen from the
    SDK's list and priced against the credits left. No agentspec is asked
    for: the runtime's agent is ``agent_id``, else the person's default
    agentspec (`default_agentspec`), said through ``note``.

    ``agentspec`` is the agent spec of the agent the runtime is launched
    for (`agent specs run --cloud`): sent with the launch, so the runtime is
    given the secrets its connections declare and a missing one is said
    before the agent is configured. A running runtime is
    not offered for it: one not launched for the agent was not given
    its secrets. ``runtime`` still attaches to the one the person names; its
    configure then declares the agent's secrets and refuses, in a
    sentence, one the runtime was not given (`attached_refusal`).

    ``agent_setup`` is how the runtime's agent is configured, at its launch
    as when it is attached to: ``without_mcp_servers`` and ``without_skills``
    leave the spec's MCP servers, or those skills, out, their secrets not
    asked for (``agent --no-mcp-servers --no-skills github``).
    """
    from agent_runtimes.client.agent_client import build_agent_runtimes_base_url

    asking = interactive() if can_ask is None else can_ask
    client, token = make_client()
    offer = offer or read_offer(client)
    if runtime and run_as:
        raise CloudRefused(
            f"--run-as is whom a new agent runs as: {runtime} runs already "
            "(`agent run-as <agent> <account>` moves an agent of yours)."
        )
    if runtime:
        named = find_running(offer, runtime)
        if runtime_phases(client).get(str(named.runtime_name).lower()) == "paused":
            # Paused: resumed first, then reached as a running one is.
            named = resume_running(client, named, status)
        back = _attach(
            named,
            agent_spec_id=agent_id,
            client=client,
            token=token,
            status=status,
            agent_setup=agent_setup,
        )
        if back is None:
            raise CloudRefused(f"{named.runtime_name} is running but does not answer.")
        return back
    # A bare `agent` (``pick_agent``) offers the default agentspec as a
    # shortcut, not forced: ``Launch a new agent`` lists the agentspecs.
    offered_default = (
        default_agentspec()
        if pick_agent is not None and not agent_id and default_agentspec_is_set()
        else None
    )
    started = None
    draft: Optional[DraftPick] = None
    # `--run-as` asks for a new agent of that account: no running one is offered.
    if reconnect and not agentspec and not run_as:
        phases: dict[str, str] = {}
        sessions: list[dict[str, Any]] = []
        bare = asking and pick_agent is not None and not agent_id
        if bare:
            # A bare `agent`: your sessions and your agents, as the web lists
            # them (`start_lists`), then a launch. A list that cannot be read
            # refuses; a pick the start does not reach itself is gone on with
            # as `agent --connect` or `agent --resume` (`GoOnWith`).
            from agent_runtimes.agent.start_lists import (
                choose_at_start,
                read_start_lists,
            )

            with spinning("Reading your sessions and agents…"):
                lists = read_start_lists(client, token)
            phases = lists.phases
            started = choose_at_start(
                lists,
                offer.running,
                can_ask=asking,
                default=default_agent_label(offered_default)
                if offered_default
                else None,
            )
        elif asking:
            # The agents' phases and sessions are read before the question: said,
            # with a spinner, so the wait reads as work.
            from agent_runtimes.agent.cloud_sessions import (
                CloudSessionsRefused,
                live_sessions,
            )

            with spinning("Reading sessions…"):
                phases = runtime_phases(client)
                try:
                    sessions = asyncio.run(live_sessions(token))
                except CloudSessionsRefused as refused:
                    raise CloudRefused(str(refused)) from None
        if not bare:
            started = choose_start(
                offer.running,
                can_ask=asking,
                agent_id=agent_id,
                phases=phases,
                default=default_agent_label(offered_default)
                if offered_default
                else None,
                sessions=sessions,
            )
        # A draft picked: launched below as its own Agent, its definition
        # read now; nothing is made for it.
        if isinstance(started, DraftPick):
            draft = started
            started = None
            with spinning(f"Reading {draft.name or 'the draft'}…"):
                agent_id, agentspec = draft_to_launch(client, draft)
            label = draft.name or label
        # A session picked: its runtime reached, the session gone on with.
        session_pick = started if isinstance(started, SessionPick) else None
        if session_pick is not None:
            started = next(
                r for r in offer.running if r.runtime_name == session_pick.runtime_name
            )
        again = None if started in (None, LAUNCH_DEFAULT, LAUNCH_NEW) else started
        if again is not None and phases.get(str(again.runtime_name).lower()) == (
            "paused"
        ):
            again = resume_running(client, again, status)
        if again is not None:
            back = _attach(
                again,
                agent_spec_id=agent_id,
                client=client,
                token=token,
                status=status,
                agent_setup=agent_setup,
            )
            if back is not None:
                if session_pick is not None:
                    back.session = session_pick.session_uid
                    back.agent_uid = session_pick.agent_uid
                    # Open, it runs as it did before: left running at the
                    # end, nobody asked; paused, the end is as any launch's.
                    back.joined = session_pick.state == "open"
                    session_open(back.runtime_name, session_pick.session_uid)
                return back
            if session_pick is not None:
                # The session lives there: another agent holds none of it.
                raise CloudRefused(
                    f"{again.runtime_name} runs session {session_pick.address} but does not "
                    "answer: nothing was launched. Try again, or `agent runtimes get "
                    f"{again.runtime_name}`."
                )
            # A note, not a step: the environment may be asked next.
            note(f"{again.runtime_name} does not answer: launching a new agent.")
    if not agent_id and started == LAUNCH_DEFAULT and offered_default:
        agent_id = offered_default
    elif not agent_id and started == LAUNCH_NEW and pick_agent is not None:
        quiet_the_terminal()
        agent_id = pick_agent()
    if not agent_id:
        if pick_agent is not None and not default_agentspec_is_set():
            # A new agent, no default set: its agentspec asked now, after the
            # agents to go back to and before the environment.
            quiet_the_terminal()
            agent_id = pick_agent()
        else:
            agent_id = default_agentspec()
            note(
                f"The runtime's agent is {agent_id}, your default agentspec "
                "(`agent specs set-default <id>` sets another); -a <agentspec> for this launch."
            )
    name = agent_name_of(agent_definition(agent_id, agentspec)[1], agent_id, label)
    chosen = choose_environment(
        offer.environments, environment=environment, can_ask=asking, agent_name=name
    )
    # Imported here: the runtimes client loads the sandboxes and a kernel client
    # (half a second), which no other command of this module needs.
    from agent_runtimes.runtimes.client import unmetered_launch

    unmetered = unmetered_launch()
    if unmetered:
        # DATALAYER_MAGIC_API_KEY is set: the runtime is sent it, consumes no
        # credits and never expires, so no time is asked and no credit is
        # checked. A --minutes given is still validated, and sent: the
        # platform ignores it for an unmetered runtime.
        reserved = choose_minutes(chosen, minutes=minutes, can_ask=False)
        status(
            f"Launching {name} on Datalayer ({chosen.name}; unmetered: "
            "no credits used, no time limit)…"
        )
    else:
        reserved = choose_minutes(chosen, minutes=minutes, can_ask=asking)
        check_credits(offer.credits, chosen, reserved)
        status(
            f"Launching {name} on Datalayer ({chosen.name}; {reserved} min, "
            f"at most {credits_for(chosen, reserved):.2f} credits)…"
        )
    if draft is not None:
        # The draft is the Agent launched: it stays whatever happens.
        agent_uid = draft.agent_uid
        status(f"Starting your draft {name}…")
    else:
        agent_uid = make_agent(
            client,
            agent_id,
            max_credits=credits_for(chosen, reserved),
            agentspec=agentspec,
            label=label,
            run_as=run_as,
        )
        status(f"Agent {name} created; starting it…")
    try:
        created = client.create_runtime(
            environment=chosen.name,
            time_reservation=reserved,
            agent_spec_id=agent_id,
            agent_uid=agent_uid,
            **({"agentspec": dict(agentspec)} if agentspec else {}),
            **({"agent_setup": dict(agent_setup)} if agent_setup else {}),
        )
    except (RuntimeError, ValueError) as error:
        left = (
            f"{name} stays a draft."
            if draft is not None
            else draft_left(client, agent_uid)
        )
        raise CloudRefused(f"Datalayer refused the launch: {error} {left}") from None
    relay = Relay(
        target=build_agent_runtimes_base_url(created.ingress), token=token
    ).start()
    launch = CloudLaunch(
        runtime_name=str(created.runtime_name),
        environment=chosen.name,
        minutes=reserved,
        ingress=str(created.ingress),
        relay=relay,
        client=client,
        jupyter_token=str(created.jupyter_token),
        credits=0.0 if unmetered else credits_for(chosen, reserved),
        agent_spec_id=agent_id,
        app=bool(agentspec),
        unmetered=bool(unmetered),
        agent_name=name,
    )
    status(f"Starting {name}…")
    if not wait_until_ready(relay.url):
        launch.end()
        raise RuntimeError(
            f"The cloud runtime {launch.runtime_name} did not answer in time; it was deleted."
        )
    status(f"Setting up {name}…")

    def agent_failed() -> Optional[str]:
        try:
            return agent_failed_reason(client.get_agent(agent_uid))
        except Exception:  # noqa: BLE001 - an unread phase is read again
            return None

    try:
        set_up = wait_until_set_up(relay.url, failed=agent_failed)
    except CloudRefused as refused:
        launch.end()
        raise CloudRefused(f"{refused} The runtime was deleted.") from None
    if not set_up:
        launch.end()
        raise RuntimeError(
            f"Datalayer did not set up {launch.runtime_name} in time (the account's "
            "secrets and model token are given then); it was deleted."
        )
    if not speak_ag_ui(relay.url):
        missing = library_has(relay.url, agent_id) is False
        launch.end()
        if missing:
            why = unavailable(agent_id, launch.runtime_name)
            raise CloudRefused(f"{why} The runtime was deleted.")
        raise RuntimeError(
            f"The agent of {launch.runtime_name} did not come up; the runtime was deleted."
        )
    launch.agent_uid = runtime_agent_uid(relay.url)
    return launch


#: The runtimes whose session was transferred away from the prompt
#: (`/transfer`): left running as the prompt ends, without asking — a session
#: leaving its agent pauses it no more than a session's pause does.
_SESSION_MOVED: set[str] = set()


def session_moved(runtime_name: str) -> None:
    """Have a runtime left running as its prompt ends, its session
    transferred away from it: `agent runtimes pause` is the agent's own pause.
    """
    _SESSION_MOVED.add(runtime_name)


#: The runtimes whose session was paused from the prompt (`/pause`): left
#: running as the prompt ends, without asking — a session's pause is never
#: its agent's, which runs on with its other sessions.
_SESSION_PAUSED: set[str] = set()


def session_ended(runtime_name: str) -> None:
    """Have a runtime left running as its prompt ends, its session ended from
    the prompt: nothing goes on with that session.
    """
    _SESSION_PAUSED.add(runtime_name)


def session_paused(runtime_name: str) -> None:
    """Have a runtime left running as its prompt ends, its session paused
    from the prompt: `agent runtimes pause` is the agent's own pause.
    """
    _SESSION_PAUSED.add(runtime_name)


#: The session open on each runtime as its prompt left (`/exit`): said with
#: the question whether to pause the runtime, as the two belong together.
_LEFT_SESSIONS: dict[str, str] = {}


def session_paused_said(uid: str) -> str:
    """What becomes of a session open as the prompt leaves."""
    return (
        f"Session {uid} pauses as its runtime pauses: `agent` lists it as it "
        f"starts, and `/resume {uid}` goes on with it."
    )


#: The session each runtime's prompt is in, from its first message: the one
#: `agent --connect <uid>` goes on with when the runtime is left running,
#: however the prompt ended (/exit, Ctrl-C, Ctrl-D).
_OPEN_SESSIONS: dict[str, str] = {}


def session_open(runtime_name: str, uid: str) -> None:
    """Note the session a runtime's prompt is in."""
    _OPEN_SESSIONS[runtime_name] = uid


def session_left(runtime_name: str) -> tuple[str, bool]:
    """The session a runtime's prompt was in as it ended, ``""`` for none, and
    whether the prompt paused, ended or transferred it; asked once.
    """
    gone = runtime_name in _SESSION_PAUSED or runtime_name in _SESSION_MOVED
    left = _LEFT_SESSIONS.pop(runtime_name, "")
    opened = _OPEN_SESSIONS.pop(runtime_name, "")
    _SESSION_PAUSED.discard(runtime_name)
    _SESSION_MOVED.discard(runtime_name)
    return left or opened, gone


def leave_session(runtime_name: str, uid: str) -> None:
    """Have the session open on a runtime said as the runtime is finished."""
    _LEFT_SESSIONS[runtime_name] = uid


def _styled() -> bool:
    """Whether the lines said are drawn with a terminal's styles."""
    return sys.stdout.isatty() and not os.environ.get("NO_COLOR")


def command_line(command: str, what: str = "") -> str:
    """A command to type, on its own indented line: bold on a terminal, and
    what it does after it, as its legend, in the house teal and italic at the
    normal weight, so the eye goes to the command first.
    """
    legend = f"   {what}" if what else ""
    if _styled():
        if what:
            legend = f"   \033[3;38;2;26;188;156m{what}\033[0m"
        return f"    \033[1m{command}\033[0m{legend}"
    return f"    {command}{legend}"


def _agent_of_session(token: str, uid: str) -> str:
    """The ULID of the agent a session open on Datalayer runs, as the Operator
    says it; ``""`` when it does not say (the commands then fall back to the
    picker, which lists the session).
    """
    from agent_runtimes.agent.cloud_sessions import live_session

    try:
        answer = asyncio.run(live_session(token, uid))
    except Exception:  # noqa: BLE001 - a hint the picker stands in for
        return ""
    return str((answer or {}).get("agent_uid") or "")


def session_address(launch: CloudLaunch, session: Optional[str]) -> str:
    """The session as `agent --connect` names it, ``<agent-ulid>:<session-ulid>``,
    or ``""``: a session the prompt knows by its ULID alone is given the agent
    the launch runs, else the one the Operator says it runs.
    """
    if not session:
        return ""
    if ":" in session:
        return session
    if not launch.agent_uid:
        launch.agent_uid = _agent_of_session(launch.relay.token, session)
    return f"{launch.agent_uid}:{session}" if launch.agent_uid else ""


def left_running_said(
    launch: CloudLaunch, lead: str, session: Optional[str] = None
) -> str:
    """The ``lead`` sentence, then the commands for a cloud agent left running,
    each on its own line with what it does: this session reconnected to (`agent
    --connect <AGENT>:<SESSION>`), a new session created on the agent (`agent
    --connect <AGENT>`; the picker, `agent --resume`, when neither is known),
    this session paused (`agent sessions pause <AGENT>:<SESSION>`), the agent
    paused (`agent runtimes pause <RUNTIME>`). ULIDs are written uppercase.
    """
    address = session_address(launch, session).upper()
    agent = (address.partition(":")[0] or launch.agent_uid).upper()
    said = [
        *(
            [(f"agent --connect {address}", "Reconnect to this session")]
            if address
            else []
        ),
        *(
            [(f"agent --connect {agent}", "Create a new session on this agent")]
            if agent
            else []
        ),
        *([] if agent or address else [("agent --resume", "Reconnect to a session")]),
        *(
            [(f"agent sessions pause {address}", "Pause this session")]
            if address
            else []
        ),
        (f"agent runtimes pause {launch.runtime_name.upper()}", "Pause this agent"),
    ]
    width = max(len(command) for command, _ in said)
    return "\n".join(
        [
            lead,
            *(command_line(f"{command:<{width}}", what) for command, what in said),
        ]
    )


def finish_cloud(
    launch: CloudLaunch,
    *,
    keep: bool = False,
    can_ask: Optional[bool] = None,
    ask: Optional[Callable[..., Optional[bool]]] = None,
    say: Callable[[str], None] = print,
) -> None:
    """At the end of a session: pause the runtime, unless the person keeps it
    running. Every stop is a pause: its conversations are kept, and
    `agent runtimes resume` or the Datalayer UI carries on with it.

    A runtime whose session was paused from the prompt (`session_paused`),
    or transferred away from it (`session_moved`), is left running without
    asking, and said so with what it costs: a session's pause, or its move,
    is never its agent's. A session left open on it (`leave_session`) is
    said first, right above the question whether to pause it.
    """
    left = _LEFT_SESSIONS.pop(launch.runtime_name, None)
    opened = _OPEN_SESSIONS.pop(launch.runtime_name, None)
    # The session gone on with when it is left running: the one left at
    # /exit, else the one the prompt was in, else the one picked at the start.
    session = left or opened or launch.session or None
    if launch.runtime_name in _SESSION_PAUSED:
        _SESSION_PAUSED.discard(launch.runtime_name)
        launch.relay.stop()
        say(
            left_running_said(
                launch,
                # The paused session's own command is said with its pause.
                f"The {launch.said} {launch.named} runs on with its other sessions, "
                f"{'unmetered' if launch.unmetered else 'billed until its reservation ends'}.",
            )
        )
        return
    if launch.runtime_name in _SESSION_MOVED:
        _SESSION_MOVED.discard(launch.runtime_name)
        launch.relay.stop()
        # Its session is gone from it: only a new one, or its pause, is said.
        say(
            left_running_said(
                launch,
                f"The {launch.said} {launch.named} runs on without the session transferred, "
                f"{'unmetered' if launch.unmetered else 'billed until its reservation ends'}.",
            )
        )
        return
    if left and not launch.joined:
        say(session_paused_said(left))
    if launch.joined:
        # Joined for a session it was running: not this prompt's to pause.
        launch.relay.stop()
        say(
            left_running_said(
                launch,
                f"Left {launch.named}: it keeps running its session.",
                session,
            )
        )
        return
    asking = interactive() if can_ask is None else can_ask
    # An unmetered runtime consumes no credits and is never culled for time;
    # a metered one is billed until it is paused or its reservation ends.
    until = (
        "until you pause it (unmetered, it uses no credits)"
        if launch.unmetered
        else "until its reservation ends"
    )
    # A runtime this session went back to was running before it: without
    # somebody to ask, it is left as it was found.
    if keep or (launch.attached and not asking):
        launch.relay.stop()
        say(
            left_running_said(
                launch,
                f"The {launch.said} {launch.named} keeps running {until}.",
                session,
            )
        )
        return
    pause = True
    if asking:
        answer = (ask or _confirm)(
            f"Pause the {launch.said} {launch.named}? "
            + (
                "It is unmetered and runs until you pause it."
                if launch.unmetered
                else "It is billed until you do."
            ),
            True,
        )
        pause = answer is not False
    if not pause:
        launch.relay.stop()
        say(left_running_said(launch, f"Left running {until}.", session))
        return
    if launch.pause():
        say(paused_said(app=launch.app, name=launch.named, uid=launch.runtime_name))
    else:
        say(
            f"Could not pause {launch.said} {launch.named}: pause it with `agent runtimes pause {launch.runtime_name}`."
        )


def listed_runtimes(client: Any = None) -> list[Any]:
    """The person's runtimes on Datalayer (paused ones among them), strictly:
    a listing that fails is refused (`CloudRefused`), never read as none —
    what decides whether a runtime is gone, and another launched, is a
    listing that answered.
    """
    client = client or make_client()[0]
    try:
        return list(client.list_runtimes())
    except Exception as error:  # noqa: BLE001 - said in a sentence
        raise CloudRefused(f"Datalayer did not list your runtimes: {error}") from None


def running_runtimes(client: Any = None) -> list[str]:
    """The names and uids of the person's runtimes on Datalayer, from a
    listing that answered (`listed_runtimes`: one that fails raises).
    """
    return [
        str(getattr(runtime, attr, "") or "")
        for runtime in listed_runtimes(client)
        for attr in ("runtime_name", "uid", "name")
        if getattr(runtime, attr, "")
    ]


def runtime_of_agent(agent_uid: str, client: Any = None) -> str:
    """The runtime whose agent has this ULID, as the Operator records its
    agents (``agentUid``), whether or not it has a session; ``""`` when none
    of the person's runtimes holds it. A listing that fails raises
    (`listed_runtimes`).
    """
    wanted = str(agent_uid or "").strip().upper()
    for runtime in listed_runtimes(client):
        for agent in getattr(runtime, "agents", None) or []:
            held = str(agent.get("agentUid") or agent.get("agent_uid") or "")
            if wanted and held.upper() == wanted:
                return str(runtime.runtime_name)
    return ""


def join_runtime(
    runtime: str, *, status: Callable[[str], None] = lambda message: None
) -> CloudLaunch:
    """Reach the running runtime an open session runs on, to go on with it
    there: attached as ``--runtime`` attaches (`launch_cloud`), its agent
    left as it is, nothing launched, and left running when the prompt ends.

    Raises
    ------
    CloudRefused
        It is no longer running, or does not answer.
    """
    joined = launch_cloud(None, runtime=runtime, status=status)
    joined.joined = True
    return joined


def build_url(launch: CloudLaunch) -> str:
    """The runtime's own AG-UI address, for `agent connect`."""
    from agent_runtimes.client.agent_client import build_agent_runtimes_base_url

    return f"{build_agent_runtimes_base_url(launch.ingress)}/api/v1/ag-ui/{CLOUD_AGENT_NAME}/"


def runtime_of_url(url: str) -> Optional[str]:
    """The runtime a Datalayer runtime's address names (`build_url`'s), or None.

    ``https://<host>/agent-runtimes/<pool>/<uid>/…`` names runtime ``<uid>``:
    `agent connect` goes back to it as `agent --runtime <uid>` does, through a
    relay with the person's token.
    """
    import re
    from urllib.parse import urlparse

    found = re.search(r"/agent-runtimes/[^/]+/([^/]+)(?:/|$)", urlparse(url).path)
    return found.group(1) if found else None
