# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

# The ACP SDK agent of agent-shield's tests (tests/fixtures/fake_agent.py at
# 75e60f2), carried here because the published package ships no tests: the
# harness ACPAgent's tests run against without a funded key.
"""A small ACP agent on the official SDK, for the tests and for a keyless spike.

On a prompt it streams a thought and an answer; when the prompt says
``edit``, it asks permission to edit ``hello.txt``, writes it through the
client's ``fs/write_text_file`` and reports the diff; ``read [<path>]`` reads
``README.md``, or the path named, through ``fs/read_text_file``; ``write
<path>`` writes the path through ``fs/write_text_file``; ``run <command>`` opens a
terminal through ``terminal/create`` and waits for it; ``push`` asks
permission for a ``git push``; ``fetch`` says a fetch tool call; ``bad``
sends an update ACP does not describe; ``slow`` waits until cancelled;
``mcp`` says which MCP servers its session was given, by name and shape
(never a header). With ``FAKE_AGENT_MCP_HTTP=1`` in its environment it
advertises ``mcpCapabilities.http``.

``subagent: {"server": <name>, "calls": [[<tool>, {<arguments>}], ...]}``
spawns a sub-agent — a process of its own, as a harness's Task sub-agent is —
handed the MCP server its session was lent by that name, as a harness hands
its sub-agents its own servers; the sub-agent calls each tool in turn over
MCP and the agent says each answer (``subagent: <tool>: allowed|refused …``).
Nothing else of the prompt is read.

``tool: {"server": <name>, "tool": <tool>, "arguments": {...}}`` is the agent
calling a lent tool itself, as a harness does: a tool call named
``<server>_<tool>`` (kind ``other``), permission asked, and only when allowed
the call made over MCP, its answer the call's content;
``tool: {"kind": "fetch", "url": <url>}`` says a fetch of that URL. Nothing
else of the prompt is read.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from typing import Any

from acp import (
    PROTOCOL_VERSION,
    Agent,
    Client,
    InitializeResponse,
    NewSessionResponse,
    PromptResponse,
    RequestError,
    run_agent,
    text_block,
    tool_content,
    tool_diff_content,
    tool_terminal_ref,
    update_agent_message_text,
    update_agent_thought_text,
    update_tool_call,
)
from acp.helpers import plan_entry, start_tool_call, update_plan
from acp.schema import (
    AgentCapabilities,
    Implementation,
    LoadSessionResponse,
    McpCapabilities,
    PermissionOption,
    PromptCapabilities,
    SetSessionModeResponse,
    ToolCallLocation,
    ToolCallUpdate,
)


class FakeAgent(Agent):
    def __init__(self) -> None:
        self._client: Client | None = None
        self._sessions: dict[str, str] = {}
        self._given: dict[str, list[str]] = {}
        self._servers: dict[str, list[Any]] = {}
        self._cancelled: set[str] = set()
        self._counter = 0
        self._turns: dict[str, int] = {}

    def _ids_of(self, session_id: str) -> dict[str, str]:
        """Return this turn's tool call ids: unique within the session, as ACP says.

        The first turn's calls are c0..c6; a later turn's are c1.2, c4.3, ...
        """
        turn = self._turns.get(session_id, 0) + 1
        self._turns[session_id] = turn
        return {f"c{n}": f"c{n}" if turn == 1 else f"c{n}.{turn}" for n in range(7)}

    def on_connect(self, conn: Client) -> None:
        self._client = conn

    @property
    def client(self) -> Client:
        assert self._client is not None
        return self._client

    async def initialize(
        self,
        protocol_version: int,
        client_capabilities=None,
        client_info=None,
        **kwargs: Any,
    ):
        # Any requested version is answered with the one supported (ACP-INIT-003).
        return InitializeResponse(
            protocol_version=PROTOCOL_VERSION,
            agent_capabilities=AgentCapabilities(
                load_session=True,
                prompt_capabilities=PromptCapabilities(
                    image=False, audio=False, embedded_context=True
                ),
                mcp_capabilities=McpCapabilities(
                    http=os.environ.get("FAKE_AGENT_MCP_HTTP") == "1", sse=False
                ),
            ),
            agent_info=Implementation(
                name="fake-agent", title="Fake agent", version="0.0.1"
            ),
        )

    async def new_session(
        self, cwd: str, mcp_servers: list, **kwargs: Any
    ) -> NewSessionResponse:
        self._counter += 1
        session_id = f"fake_{self._counter}"
        self._sessions[session_id] = cwd
        names = [getattr(server, "name", "?") for server in mcp_servers]
        self._servers[session_id] = list(mcp_servers)
        self._given[session_id] = [
            f"{name}:{'http' if getattr(server, 'type', None) == 'http' else 'stdio'}"
            for name, server in zip(names, mcp_servers)
        ]
        print(
            f"fake-agent: session {session_id} in {cwd} with mcp {names}",
            file=sys.stderr,
            flush=True,
        )
        if os.environ.get("FAKE_AGENT_SESSION_META"):
            # The vendor's own session id beside the ACP one.
            return NewSessionResponse(
                session_id=session_id,
                _meta={"claudeSessionId": f"vendor-{session_id}"},
            )
        return NewSessionResponse(session_id=session_id)

    async def load_session(
        self, cwd: str, mcp_servers: list, session_id: str, **kwargs: Any
    ):
        if session_id not in self._sessions:
            raise RequestError.resource_not_found(session_id)
        await self.client.session_update(
            session_id=session_id, update=update_agent_message_text("loaded")
        )
        return LoadSessionResponse()

    async def set_session_mode(self, mode_id: str, session_id: str, **kwargs: Any):
        return SetSessionModeResponse()

    async def authenticate(self, method_id: str, **kwargs: Any):
        return None

    async def cancel(self, session_id: str, **kwargs: Any) -> None:
        self._cancelled.add(session_id)

    async def ext_method(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        raise RequestError.method_not_found(f"_{method}")

    async def ext_notification(self, method: str, params: dict[str, Any]) -> None:
        return None

    async def prompt(
        self, prompt: list, session_id: str, **kwargs: Any
    ) -> PromptResponse:
        if session_id not in self._sessions:
            raise RequestError.resource_not_found(session_id)
        self._cancelled.discard(session_id)
        ids = self._ids_of(session_id)
        texts = [
            block.text for block in prompt if getattr(block, "type", None) == "text"
        ]
        # The command is the last text block; what comes before it is the
        # instructions a harness reads first, said back by their first line.
        text = texts[-1] if texts else ""
        say = self.client.session_update
        await say(session_id=session_id, update=update_agent_thought_text("thinking"))
        for given in texts[:-1]:
            first = given.strip().splitlines()[0] if given.strip() else ""
            await say(
                session_id=session_id,
                update=update_agent_message_text(f"instructions: {first}\n"),
            )
        if text.startswith("tool:"):
            await self._tool(session_id, json.loads(text.split(":", 1)[1]))
            return PromptResponse(stop_reason="end_turn")
        if text.startswith("shell:"):
            await self._shell(session_id, text.split(":", 1)[1].strip(), ids["c6"])
            return PromptResponse(stop_reason="end_turn")
        if text.startswith("subagent:"):
            for line in await self._subagent(
                session_id, json.loads(text.split(":", 1)[1])
            ):
                await say(
                    session_id=session_id,
                    update=update_agent_message_text(f"subagent: {line}\n"),
                )
            return PromptResponse(stop_reason="end_turn")
        if "bad" in text:
            await say(
                session_id=session_id, update=start_tool_call(ids["c0"], "Mystery")
            )
        if "mcp" in text:
            await say(
                session_id=session_id,
                update=update_agent_message_text(
                    f"mcp: {self._given.get(session_id, [])}"
                ),
            )
        if "plan" in text:
            await say(
                session_id=session_id,
                update=update_plan([plan_entry("step one", status="in_progress")]),
            )
        if "edit" in text:
            await say(
                session_id=session_id,
                update=start_tool_call(
                    ids["c1"],
                    "Edit hello.txt",
                    kind="edit",
                    status="pending",
                    locations=[ToolCallLocation(path="hello.txt")],
                    raw_input={"path": "hello.txt"},
                ),
            )
            answer = await self.client.request_permission(
                session_id=session_id,
                tool_call=ToolCallUpdate(
                    tool_call_id=ids["c1"],
                    title="Edit hello.txt",
                    kind="edit",
                    status="pending",
                ),
                options=[
                    PermissionOption(
                        option_id="allow", name="Allow", kind="allow_once"
                    ),
                    PermissionOption(
                        option_id="always", name="Always", kind="allow_always"
                    ),
                    PermissionOption(
                        option_id="reject", name="Reject", kind="reject_once"
                    ),
                ],
            )
            outcome = answer.outcome
            chosen = getattr(outcome, "option_id", None)
            if chosen in ("allow", "always"):
                await self.client.write_text_file(
                    session_id=session_id, path="hello.txt", content="hello, shield\n"
                )
                await say(
                    session_id=session_id,
                    update=update_tool_call(
                        ids["c1"],
                        status="completed",
                        content=[tool_diff_content("hello.txt", "hello, shield\n", "")],
                    ),
                )
            else:
                await say(
                    session_id=session_id,
                    update=update_tool_call(ids["c1"], status="failed"),
                )
                await say(
                    session_id=session_id,
                    update=update_agent_message_text(f"edit refused: {outcome}"),
                )
        if "read" in text:
            named = (
                text.split("read", 1)[1].strip().split(" ")[0] if "read" in text else ""
            )
            path = named or "README.md"
            await say(
                session_id=session_id,
                update=start_tool_call(
                    ids["c2"], f"Read {path}", kind="read", status="in_progress"
                ),
            )
            try:
                content = await self.client.read_text_file(
                    session_id=session_id, path=path
                )
                await say(
                    session_id=session_id,
                    update=update_tool_call(
                        ids["c2"],
                        status="completed",
                        content=[tool_content(text_block(content.content[:40]))],
                    ),
                )
            except RequestError as exc:
                await say(
                    session_id=session_id,
                    update=update_tool_call(ids["c2"], status="failed"),
                )
                await say(
                    session_id=session_id,
                    update=update_agent_message_text(f"read refused: {exc}"),
                )
        if text.startswith("write "):
            path = text.split("write ", 1)[1].strip().split(" ")[0]
            try:
                await self.client.write_text_file(
                    session_id=session_id, path=path, content="written by the agent\n"
                )
                await say(
                    session_id=session_id,
                    update=update_agent_message_text(f"written {path}"),
                )
            except RequestError as exc:
                await say(
                    session_id=session_id,
                    update=update_agent_message_text(f"write refused: {exc}"),
                )
        if "outside" in text:
            try:
                await self.client.read_text_file(
                    session_id=session_id, path="/etc/hostname"
                )
                await say(
                    session_id=session_id,
                    update=update_agent_message_text("outside read happened"),
                )
            except RequestError as exc:
                await say(
                    session_id=session_id,
                    update=update_agent_message_text(f"outside refused: {exc}"),
                )
        if "run " in text:
            command = text.split("run ", 1)[1].strip()
            await say(
                session_id=session_id,
                update=start_tool_call(
                    ids["c3"], f"Run {command}", kind="execute", status="pending"
                ),
            )
            try:
                terminal = await self.client.create_terminal(
                    session_id=session_id, command=command
                )
                await say(
                    session_id=session_id,
                    update=update_tool_call(
                        ids["c3"],
                        status="in_progress",
                        content=[tool_terminal_ref(terminal.id)],
                    ),
                )
                exit_status = await terminal.wait_for_exit()
                output = await terminal.current_output()
                await terminal.release()
                await say(
                    session_id=session_id,
                    update=update_tool_call(
                        ids["c3"],
                        status="completed",
                        raw_output={
                            "exit": exit_status.exit_code,
                            "output": output.output,
                        },
                    ),
                )
            except RequestError as exc:
                await say(
                    session_id=session_id,
                    update=update_tool_call(ids["c3"], status="failed"),
                )
                await say(
                    session_id=session_id,
                    update=update_agent_message_text(f"run refused: {exc}"),
                )
        if "push" in text:
            answer = await self.client.request_permission(
                session_id=session_id,
                tool_call=ToolCallUpdate(
                    tool_call_id=ids["c4"],
                    title="git push origin main",
                    kind="execute",
                    status="pending",
                    raw_input={"command": "git push origin main"},
                ),
                options=[
                    PermissionOption(
                        option_id="allow", name="Allow", kind="allow_once"
                    ),
                    PermissionOption(
                        option_id="reject", name="Reject", kind="reject_once"
                    ),
                ],
            )
            await say(
                session_id=session_id,
                update=update_agent_message_text(f"push: {answer.outcome}"),
            )
        if "fetch" in text:
            await say(
                session_id=session_id,
                update=start_tool_call(
                    ids["c5"],
                    "Fetch https://example.com/",
                    kind="fetch",
                    status="pending",
                    raw_input={"url": "https://example.com/"},
                ),
            )
        if "slow" in text:
            for _ in range(200):
                if session_id in self._cancelled:
                    return PromptResponse(stop_reason="cancelled")
                await asyncio.sleep(0.05)
        await say(session_id=session_id, update=update_agent_message_text("done"))
        return PromptResponse(stop_reason="end_turn")

    async def _shell(self, session_id: str, command: str, call_id: str) -> None:
        """A shell tool as OpenCode 1.19 says it: pending with no command, then asked with it."""
        say = self.client.session_update
        cwd = self._sessions[session_id]
        await say(
            session_id=session_id,
            update=start_tool_call(
                call_id,
                "bash",
                kind="execute",
                status="pending",
                locations=[ToolCallLocation(path=cwd)],
                raw_input={"cwd": cwd},
            ),
        )
        answer = await self.client.request_permission(
            session_id=session_id,
            tool_call=ToolCallUpdate(
                tool_call_id=call_id,
                title=command,
                kind="execute",
                status="pending",
                locations=[ToolCallLocation(path=cwd)],
                raw_input={"command": command, "cwd": cwd},
            ),
            options=[
                PermissionOption(
                    option_id="once", name="Allow once", kind="allow_once"
                ),
                PermissionOption(option_id="reject", name="Reject", kind="reject_once"),
            ],
        )
        chosen = getattr(answer.outcome, "option_id", None)
        if chosen == "once":
            await say(
                session_id=session_id,
                update=update_tool_call(call_id, status="completed"),
            )
            await say(
                session_id=session_id,
                update=update_agent_message_text("shell: allowed"),
            )
            return
        await say(
            session_id=session_id, update=update_tool_call(call_id, status="failed")
        )
        await say(
            session_id=session_id,
            update=update_agent_message_text(f"shell: refused {answer.outcome}"),
        )

    async def _tool(self, session_id: str, asked: dict[str, Any]) -> None:
        """A lent tool called by the agent itself, asked first; or a fetch said."""
        say = self.client.session_update
        self._counter += 1
        call_id = f"t{self._counter}"
        if asked.get("kind") == "fetch":
            await say(
                session_id=session_id,
                update=start_tool_call(
                    call_id,
                    f"Fetch {asked['url']}",
                    kind="fetch",
                    status="pending",
                    raw_input={"url": asked["url"]},
                ),
            )
            await say(
                session_id=session_id,
                update=update_agent_message_text(f"tool: fetched {asked['url']}\n"),
            )
            return
        name = f"{asked['server']}_{asked['tool']}"
        arguments = dict(asked.get("arguments") or {})
        call = ToolCallUpdate(
            tool_call_id=call_id,
            title=name,
            kind="other",
            status="pending",
            raw_input={"name": name, **arguments},
        )
        await say(
            session_id=session_id,
            update=start_tool_call(
                call_id,
                name,
                kind="other",
                status="pending",
                raw_input={"name": name, **arguments},
            ),
        )
        answer = await self.client.request_permission(
            session_id=session_id,
            tool_call=call,
            options=[
                PermissionOption(option_id="allow", name="Allow", kind="allow_once"),
                PermissionOption(option_id="reject", name="Reject", kind="reject_once"),
            ],
        )
        if getattr(answer.outcome, "option_id", None) != "allow":
            await say(
                session_id=session_id, update=update_tool_call(call_id, status="failed")
            )
            await say(
                session_id=session_id,
                update=update_agent_message_text(f"tool: {name}: not made\n"),
            )
            return
        lines = await self._subagent(
            session_id,
            {"server": asked["server"], "calls": [[asked["tool"], arguments]]},
        )
        said = "\n".join(lines)
        await say(
            session_id=session_id,
            update=update_tool_call(
                call_id,
                status="completed",
                content=[tool_content(text_block(said[:2000]))],
            ),
        )
        await say(
            session_id=session_id,
            update=update_agent_message_text(f"tool: {said}\n"),
        )

    async def _subagent(self, session_id: str, asked: dict[str, Any]) -> list[str]:
        """Spawn the sub-agent with the lent server named, and answer what it said."""
        server = next(
            (
                one
                for one in self._servers.get(session_id, [])
                if getattr(one, "name", None) == asked["server"]
            ),
            None,
        )
        if server is None:
            return [f"{asked['server']}: not lent to this session"]
        handed = {
            "calls": asked["calls"],
            "server": server.model_dump(mode="json", by_alias=True),
        }
        child = await asyncio.create_subprocess_exec(
            sys.executable,
            __file__,
            "--subagent",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
        )
        out, _ = await child.communicate(json.dumps(handed).encode())
        return out.decode().splitlines()


async def subagent(handed: dict[str, Any]) -> None:
    """The sub-agent: each call made through the server its parent handed it, each answer one line."""
    from mcp import ClientSession
    from mcp import types as T

    try:
        from mcp.shared.exceptions import MCPError
    except ImportError:  # the 1.x spelling
        from mcp.shared.exceptions import McpError as MCPError

    server = handed["server"]

    async def calls(session: ClientSession) -> None:
        await session.initialize()
        for tool, arguments in handed["calls"]:
            # Asked raw: a refusal is text content, which the SDK's call_tool
            # refuses for a tool with an output schema; a refusal may also be
            # the call's JSON-RPC error.
            try:
                answer = await session.send_request(
                    T.CallToolRequest(
                        method="tools/call",
                        params=T.CallToolRequestParams(name=tool, arguments=arguments),
                    ),
                    T.CallToolResult,
                )
            except MCPError as exc:
                print(f"{tool}: refused {str(exc)[:400]}", flush=True)
                continue
            said = " ".join(
                c.text for c in answer.content if getattr(c, "type", None) == "text"
            )
            verdict = "refused" if answer.is_error else "allowed"
            print(f"{tool}: {verdict} {said[:400]}", flush=True)

    try:
        if server.get("type") == "http":
            from mcp.client.streamable_http import streamable_http_client
            from mcp.shared._httpx_utils import create_mcp_http_client

            headers = {h["name"]: h["value"] for h in server.get("headers") or []}
            client = create_mcp_http_client(headers=headers)
            async with streamable_http_client(server["url"], http_client=client) as (
                read,
                write,
                *_,
            ):
                async with ClientSession(read, write) as session:
                    await calls(session)
        else:
            from mcp.client.stdio import StdioServerParameters, stdio_client

            parameters = StdioServerParameters(
                command=server["command"],
                args=list(server.get("args") or []),
                env={e["name"]: e["value"] for e in server.get("env") or []} or None,
            )
            async with stdio_client(parameters) as (read, write):
                async with ClientSession(read, write) as session:
                    await calls(session)
    except Exception as exc:  # noqa: BLE001 - whatever stopped it is what it says
        while getattr(exc, "exceptions", None):
            exc = exc.exceptions[0]
        message = str(exc) or type(exc).__name__
        print(f"error: {type(exc).__name__}: {message[:400]}", flush=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["--subagent"]:
        asyncio.run(subagent(json.loads(sys.stdin.read())))
    else:
        asyncio.run(run_agent(FakeAgent()))
