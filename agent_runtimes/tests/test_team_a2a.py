# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A mention sent to an agent over A2A with the mentions extension (`agent_teams.mentions.a2a`).

ai-agents sends Bob's mention of *Notes Assistant* (a deployment of Ada's)
in another agent's session S as Bob: the agent's card declares the
extension; ``message/send`` opens a session of its own for Bob under S and
answers the turn as the task's artifact, its ``contextId`` that session;
the next mention continues it; ``message/stream`` says the task working
first; a retry runs nothing; what is not a mention, or not Bob's to send,
is refused in a sentence.
"""

from __future__ import annotations

import json
from typing import Any, Dict, Iterator, List, Optional

import pytest
from agent_teams.mentions import relay
from agent_teams.mentions.contract import EXTENSION_URI, EXTENSIONS_HEADER
from fastapi.testclient import TestClient

from agent_runtimes.agents import opening
from agent_runtimes.agents import sessions as held_sessions
from agent_runtimes.sessions import agent_uid_of
from agent_runtimes.tests.test_app_sessions import (  # noqa: F401 - fixtures
    Runtime,
    as_,
    remote,
    runtime,
    uid,
)
from agent_runtimes.tests.test_session_owner_reads import (  # noqa: F401 - fixtures
    _open,
    owned,
)
from agent_runtimes.utils.ulid import new_ulid

fasta2a_schema = pytest.importorskip("fasta2a.schema")


def _url() -> str:
    """Where Notes Assistant is sent a mention, once the runtime made it."""
    return f"/api/v1/agents/{agent_uid_of('notes-assistant')}/a2a/"


#: The session S the mentions are posted in: another agent's.
S = f"{new_ulid()}:{new_ulid()}"


@pytest.fixture()
def handed() -> Iterator[List[Any]]:
    """
    What the relay would hand ai-agents from the sessions mentions open: nothing.

    Yields
    ------
    list
        What was handed.
    """
    seen: List[Any] = []

    async def hand_off(address: str, body: Dict[str, Any], bearer: str) -> Any:
        seen.append(body)
        yield {}  # pragma: no cover - never handed

    relay.use(hand_off=hand_off)
    yield seen
    relay.forget()


def _message(
    message_id: str,
    text: str = "From Bob in session S: what is a monad?",
    *,
    poster: str = "bob",
    context: str = "",
    extensions: Optional[List[str]] = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    message: Dict[str, Any] = {
        "role": "user",
        "messageId": f"team:{S}:{message_id}",
        "parts": [{"text": text}],
        "metadata": {
            EXTENSION_URI: metadata
            if metadata is not None
            else {
                "mentioned_in": S,
                "poster": poster,
                "message_id": message_id,
                "runs_as": {"kind": "user", "handle": "ada"},
            }
        },
    }
    if extensions is not None:
        message["extensions"] = extensions
    if context:
        message["contextId"] = context
    return message


def _send(
    client: TestClient,
    message: Dict[str, Any],
    *,
    person: str = "bob",
    method: str = "message/send",
    activated: bool = True,
) -> Any:
    headers = {
        **as_(person),
        **({EXTENSIONS_HEADER: EXTENSION_URI} if activated else {}),
    }
    return client.post(
        _url(),
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": "r-1",
            "method": method,
            "params": {
                "message": message,
                "configuration": {"acceptedOutputModes": ["text/plain"]},
            },
        },
    )


def _task(response: Any) -> Dict[str, Any]:
    assert response.status_code == 200, response.text
    fasta2a_schema.send_message_response_ta.validate_json(response.content)
    assert response.headers[EXTENSIONS_HEADER] == EXTENSION_URI
    body = response.json()
    assert "error" not in body, body
    return body["result"]["task"]


def _answer(task: Dict[str, Any]) -> str:
    return "".join(
        part["text"]
        for artifact in task.get("artifacts", [])
        for part in artifact["parts"]
    )


def _refusal(response: Any, status: int = 200) -> str:
    assert response.status_code == status, response.text
    body = response.json()
    assert "result" not in body, body
    return str(body["error"]["message"])


def test_the_card_declares_the_mention_extension(
    owned: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    read = remote.get(f"{_url()}.well-known/agent-card.json")
    assert read.status_code == 200, read.text
    card = fasta2a_schema.agent_card_ta.validate_json(read.content)
    [extension] = card["capabilities"]["extensions"]
    assert extension["uri"] == EXTENSION_URI and extension["required"] is True
    assert extension["params"]["metadata"] == [
        "mentioned_in",
        "message_id",
        "poster",
        "runs_as",
    ]
    assert card["supported_interfaces"][0]["url"].endswith(_url())


def test_a_mention_opens_a_session_of_its_own_under_s_and_the_next_continues_it(
    owned: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
    handed: List[Any],
) -> None:
    task = _task(_send(remote, _message("m-1", "@researcher what is a monad?")))
    assert task["status"]["state"] == "completed"
    assert _answer(task).startswith("Heard 1: @researcher what is a monad?")
    own = held_sessions.session_of(task["contextId"])
    assert own is not None
    # Under S, opened for Bob as if he opened it, run as the deployment's principal.
    assert own.runs_on == {"kind": relay.RELAYED, "address": S}
    assert own.opened_by.uid == "bob"
    assert own.acts_as["kind"] == "principal"
    assert task["metadata"][EXTENSION_URI] == {
        "session": own.address,
        "replayed": False,
    }
    # It names an agent: nothing is relayed from a session a mention opened.
    assert handed == [] and relay._TASKS == set()
    again = _task(
        _send(remote, _message("m-2", "and a functor?", context=task["contextId"]))
    )
    assert again["contextId"] == task["contextId"]
    assert _answer(again).startswith("Heard 2: and a functor?")


def test_a_stream_says_the_task_working_then_its_answer(
    owned: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    streamed = _send(remote, _message("m-s"), method="message/stream")
    assert streamed.status_code == 200, streamed.text
    results: List[Dict[str, Any]] = []
    for block in streamed.text.split("\n\n"):
        if block.startswith("data: "):
            fasta2a_schema.stream_message_response_ta.validate_json(block[6:])
            results.append(json.loads(block[6:])["result"])
    assert [next(iter(result)) for result in results] == [
        "task",
        "artifactUpdate",
        "statusUpdate",
    ]
    assert results[0]["task"]["status"]["state"] == "working"
    assert results[1]["artifactUpdate"]["artifact"]["parts"][0]["text"].startswith(
        "Heard 1"
    )
    assert results[2]["statusUpdate"]["status"]["state"] == "completed"
    assert {result[next(iter(result))]["contextId"] for result in results} == {
        results[0]["task"]["contextId"]
    }


def test_the_same_mention_runs_once(
    owned: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    first = _task(_send(remote, _message("m-once")))
    again = _task(_send(remote, _message("m-once")))
    assert again["contextId"] == first["contextId"]
    assert again["status"]["state"] == "completed" and "artifacts" not in again
    assert again["metadata"][EXTENSION_URI]["replayed"] is True
    [prompt] = owned.models["notes-assistant"].prompts
    assert prompt.startswith("From Bob in session S: what is a monad?")


def test_a_context_no_longer_held_opens_a_new_session(
    owned: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    task = _task(_send(remote, _message("m-gone", context=new_ulid())))
    own = held_sessions.session_of(task["contextId"])
    assert own is not None and own.runs_on == {"kind": relay.RELAYED, "address": S}


def test_what_is_no_mention_or_not_the_posters_is_refused_in_a_sentence(
    owned: Runtime,  # noqa: F811 - the fixture
    remote: TestClient,  # noqa: F811 - the fixture
) -> None:
    prompts = owned.models["notes-assistant"].prompts
    assert "activate" in _refusal(_send(remote, _message("m-a"), activated=False))
    # Activated in the message's own extensions is enough.
    assert (
        _task(
            _send(remote, _message("m-b", extensions=[EXTENSION_URI]), activated=False)
        )["status"]["state"]
        == "completed"
    )
    assert "does not hold" in _refusal(
        _send(remote, _message("m-c", metadata={"mentioned_in": "nowhere"}))
    )
    assert "as text" in _refusal(_send(remote, _message("m-d", text="  ")))
    assert "not tasks/get" in _refusal(
        _send(remote, _message("m-e"), method="tasks/get")
    )
    # Bob's token sending a mention that names Carol as its poster.
    assert "not theirs" in _refusal(_send(remote, _message("m-f", poster="carol")), 403)
    # A context that is a session of Bob's no mention opened.
    _open(remote, "bob-own", "bob")
    assert "was not opened by a mention" in _refusal(
        _send(remote, _message("m-g", context=uid("bob-own"))), 409
    )
    held = len(prompts)

    async def refuses(deployment: str, bearer: str) -> Any:
        return 403, "Ada did not share Notes Assistant with you."

    opening.use_opener(refuses)
    assert _refusal(_send(remote, _message("m-h")), 403) == (
        "Ada did not share Notes Assistant with you."
    )
    assert len(prompts) == held
