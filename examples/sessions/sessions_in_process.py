#!/usr/bin/env python3
# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A session's life, on an in-process runtime: open, swap, fork, export,
delete, import, resume.

The runtime's own routes, in this process, on an agent whose model answers
what it was told (no key, nothing running); its sessions kept by its
`SessionsCapability` in files under a folder of this run's own. What a
person does on the web or with `agent sessions` is done here over the
session API, under the agent's ULID::

    python sessions_in_process.py

Every session is addressed ``<AGENT_ULID>:<SESSION_ULID>``. Against a
runtime on Datalayer, the same verbs are `agent sessions … <address>`.

The swap binds another agent to the session through `configure-from-spec`
on a real runtime; here, with no model, a stand-in registers the agent again
with a second answering model, so the swap's own work — the refusals, the
sentence, the record's row — is the runtime's.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List

os.environ.setdefault(
    "AGENT_RUNTIMES_SESSIONS_PATH", tempfile.mkdtemp(prefix="sessions-example-")
)

from fastapi.testclient import TestClient  # noqa: E402
from pydantic_ai import Agent  # noqa: E402
from pydantic_ai.messages import (  # noqa: E402
    ModelMessage,
    ModelResponse,
    TextPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel  # noqa: E402

from agent_runtimes.adapters.pydantic_ai_adapter import PydanticAIAdapter  # noqa: E402
from agent_runtimes.agents import opening, plugins, principal, sessions  # noqa: E402
from agent_runtimes.agents.agent import app_capabilities  # noqa: E402
from agent_runtimes.agents.loading import load_agent  # noqa: E402
from agent_runtimes.agents.record import (  # noqa: E402
    AgentRecorder,
    keep_agent_recorder,
)
from agent_runtimes.app import create_app  # noqa: E402
from agent_runtimes.routes import agents as agent_routes  # noqa: E402
from agent_runtimes.routes import agentspecs as app_routes  # noqa: E402
from agent_runtimes.routes.agui import register_agui_agent  # noqa: E402
from agent_runtimes.sessions import new_sessions, sessions_of  # noqa: E402
from agent_runtimes.transports import AGUITransport  # noqa: E402

#: The agent: a chat, its conversations kept.
NOTES: Dict[str, Any] = {
    "schema": "agent/v1",
    "id": "notes",
    "name": "Notes",
    "kind": "chat",
    "extends": "crawler:0.0.1",
    "record": {
        "keep_for": "30_days",
        "include": ["conversations", "actions", "outputs"],
    },
}
AGENT = "notes"
HEADERS = {"Authorization": "Bearer ada"}


class Answers:
    """A model that answers in its own voice what it was last told."""

    def __init__(self, voice: str) -> None:
        self.voice = voice

    def said(self, messages: List[ModelMessage]) -> str:
        asked = [
            part.content
            for message in messages
            for part in getattr(message, "parts", [])
            if isinstance(part, UserPromptPart) and isinstance(part.content, str)
        ]
        return f"{self.voice}: {asked[-1].splitlines()[0] if asked else ''}"

    def __call__(self, messages: List[ModelMessage], info: AgentInfo) -> ModelResponse:
        return ModelResponse(parts=[TextPart(self.said(messages))])

    async def stream(
        self, messages: List[ModelMessage], info: AgentInfo
    ) -> AsyncIterator[str]:
        """A run streams: the answer in two pieces, as a model's would come.

        Yields
        ------
        str
            A piece of the answer.
        """
        text = self.said(messages)
        yield text[:5]
        yield text[5:]


def bind(voice: str, spec_id: str) -> None:
    """Register the agent with a model and its sessions, as the create route does."""
    app = load_agent(NOTES)
    plugins.register_app(app)
    recorder = AgentRecorder(app=app, agentspec_uid="app-notes", version=1)
    # Its sessions: one capability, the same across a swap.
    kept = sessions_of(AGENT) or new_sessions(AGENT, NOTES["id"])
    model = Answers(voice)
    agent = Agent(
        FunctionModel(model, stream_function=model.stream),
        capabilities=app_capabilities(
            app, recorder=recorder, agent_id=AGENT, given=[kept]
        ),
    )
    register_agui_agent(
        AGENT, AGUITransport(PydanticAIAdapter(agent, agent_id=AGENT), agent_id=AGENT)
    )
    agent_routes._agentspecs[AGENT] = {
        "agent_spec_id": spec_id,
        "agentspec": NOTES,
        "agentspec_instance": {"agentspec_uid": "app-notes", "version": 1},
    }
    keep_agent_recorder(AGENT, recorder)


class Verifier:
    """Every token is the person it names."""

    async def verify(self, token: str, agentspec_uid: str = "") -> Any:
        from agent_runtimes.agents.callers import Caller

        return Caller(kind="person", uid=token)


async def _everybody(deployment: str, bearer: str) -> Any:
    return 200, ""


async def _preview_token(
    agentspec_uid: str, grants: Any, bearer: Any
) -> Dict[str, Any]:
    """A Preview's own token, narrowed by the platform on a real runtime; nothing to narrow here."""
    return {"access_token": "ada-preview", "expires_in": 3600}


async def _rebind(live: Any, agent: str, request: Any) -> None:
    """The stand-in for configure-from-spec: the second model answers from here."""
    bind("Second", agent)


def another_agent() -> str:
    """A framework agentspec of the library to swap to: no key, no policy to pull for a harness."""
    from agent_runtimes.specs.agents.agents import list_agentspecs

    return next(
        spec.id
        for spec in list_agentspecs()
        if spec.harness in ("pydantic-ai", "vercel-ai")
    )


def events_of(text: str) -> List[Dict[str, Any]]:
    found = []
    for block in text.split("\n\n"):
        data = "".join(
            line[5:].strip() for line in block.splitlines() if line.startswith("data:")
        )
        if data:
            found.append(json.loads(data))
    return found


def answer_of(text: str) -> str:
    return "".join(
        str(e.get("delta") or "")
        for e in events_of(text)
        if e.get("type") == "TEXT_MESSAGE_CONTENT"
    )


def turns(count: int) -> str:
    return f"{count} turn{'s' if count != 1 else ''}"


def main() -> int:
    app_routes.VERIFIER = Verifier()  # type: ignore[assignment]
    opening.use_opener(_everybody)
    principal.use_preview_asker(_preview_token)
    sessions.use_rebinder(_rebind)
    bind("Claude", "notes-claude")
    base = f"/api/v1/agents/{sessions_of(AGENT).agent_uid}/sessions"
    with TestClient(create_app(), client=("10.0.0.4", 50000)) as client:
        opened = client.post(
            base,
            headers=HEADERS,
            json={
                "agentspec_uid": "app-notes",
                "version": 1,
                "opener": "Plan the refactor",
            },
        )
        session = events_of(opened.text)[0]["value"]
        uid, address = session["uid"], session["address"]
        print(f"opened     {address}: {answer_of(opened.text)}")
        second = client.post(
            f"{base}/{uid}/messages",
            headers=HEADERS,
            json={"text": "Start with the tests"},
        )
        print(f"turn 2     {answer_of(second.text)}")

        swapped = client.post(
            f"{base}/{uid}/agent", headers=HEADERS, json={"agent": another_agent()}
        )
        if swapped.status_code != 200:
            print(f"refused    {swapped.json().get('detail')}")
            return 1
        print(
            f'swapped    {swapped.json()["agent"]} is told: "{swapped.json()["said"]}"'
        )
        third = client.post(
            f"{base}/{uid}/messages", headers=HEADERS, json={"text": "Go on"}
        )
        print(f"turn 3     {answer_of(third.text)}")

        fork = client.post(
            f"{base}/{uid}/fork",
            headers=HEADERS,
            json={"at": 2, "title": "Before the tests"},
        ).json()
        print(
            f"forked     {fork['address']} ({turns(fork['turns'])}, from {fork['forked_from']})"
        )

        exported = client.get(f"{base}/{uid}/conversation", headers=HEADERS).json()
        out = Path(os.environ["AGENT_RUNTIMES_SESSIONS_PATH"]) / f"{uid}.session.json"
        out.write_text(json.dumps(exported), encoding="utf-8")
        print(f"exported   {len(exported['messages'])} messages → {out.name}")

        # Deleted for good: its export answered, nothing of it kept.
        deleted = client.delete(f"{base}/{uid}", headers=HEADERS)
        gone = client.get(f"{base}/{uid}", headers=HEADERS).status_code
        print(f"deleted    {deleted.json()['address']} (then {gone})")

        imported = client.put(
            f"{base}/{uid}/conversation",
            headers=HEADERS,
            json=json.loads(out.read_text(encoding="utf-8")),
        ).json()
        print(
            f"imported   {imported['address']} ({imported['state']}, {turns(imported['turns'])})"
        )
        resumed = client.post(f"{base}/{uid}/resume", headers=HEADERS, json={})
        replayed = sum(
            1
            for e in events_of(resumed.text)
            if e.get("type") == "MESSAGES_SNAPSHOT"
            for m in e["messages"]
            if m["role"] == "user"
        )
        print(f"resumed    {address}: {turns(replayed)} replayed")

        for listed in client.get(base, headers=HEADERS).json()["sessions"]:
            forked = listed.get("forked_from")
            print(
                f"listed     {listed['address']}  {listed['state']:<6}  {turns(listed['turns'])}"
                + (f"  forked from {forked}" if forked else "")
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
