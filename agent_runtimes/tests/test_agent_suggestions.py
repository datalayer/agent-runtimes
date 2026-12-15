# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An agentspec's suggestions, served with its agent and offered by ``/suggestions``.

On Datalayer the pod companion creates the agent through ``configure-from-spec``
with the agentspec's id and the spec the platform forwards, which need not
carry them: the agent serves its agentspec's suggestions all the same.
"""

from __future__ import annotations

import asyncio
from typing import Any, cast

import httpx
import pytest
from fastapi import FastAPI

from agent_runtimes.chat.commands import suggestions as suggestions_command
from agent_runtimes.models.offered import InferenceModels, set_inference_models
from agent_runtimes.routes import agents as agents_route
from agent_runtimes.routes.agents import get_library_agent_spec

from .test_agents_create_integration import creation_spy  # noqa: F401
from .test_model_switch import (  # noqa: F401
    AGENT,
    QWEN,
    SONNET,
    SPEC,
    _configure,
    _given_a_token,
    _models,
    _said,
    _tux,
    runtime,
)


def _library_suggestions() -> list[dict[str, Any]]:
    """Return the library agentspec's suggestions, as records."""
    spec = get_library_agent_spec(SPEC)
    assert spec is not None
    return [item.model_dump() for item in spec.suggestions]


#: The client itself: ``_tux`` points ``httpx.AsyncClient`` at the runtime.
_CLIENT = httpx.AsyncClient


def _served_spec(app: FastAPI, agent_id: str) -> dict[str, Any]:
    """Return the agent's creation spec, as the runtime serves it."""

    async def read() -> dict[str, Any]:
        """Read it over the runtime's route."""
        async with _CLIENT(
            transport=httpx.ASGITransport(app=app), base_url="http://runtime"
        ) as client:
            response = await client.get(f"/api/v1/configure/agents/{agent_id}/spec")
            response.raise_for_status()
            return cast(dict[str, Any], response.json())

    return asyncio.run(read())


@pytest.mark.parametrize(
    "forwarded",
    [None, {"id": SPEC, "name": "Assistant", "model": SONNET}],
    ids=["no-spec", "a-spec-without-suggestions"],
)
def test_the_companions_agent_serves_its_agentspecs_suggestions(
    runtime: FastAPI,  # noqa: F811
    forwarded: dict[str, Any] | None,
) -> None:
    """As the companion calls it: the agentspec's id, the platform's spec."""
    _configure(runtime, agent_spec=forwarded)

    served = _served_spec(runtime, "default")
    assert served["agent_spec_id"] == SPEC
    assert served["suggestions"] == _library_suggestions()
    assert len(served["suggestions"]) == 7
    assert served["suggestions"][0] == {
        "text": "Tell me a joke",
        "summary": "Tell a joke",
        "category": "",
        "icon": None,
        "emoji": None,
    }


def test_a_switch_keeps_them(
    runtime: FastAPI,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A switch forwards the stored spec: its suggestions stay."""
    set_inference_models(
        InferenceModels(served=(SONNET, QWEN), url="u", note="serves both")
    )
    _configure(runtime, agent_id=AGENT, agent_spec={"inference_provider": "datalayer"})
    _models(_tux(runtime, monkeypatch), QWEN)

    assert agents_route._agentspecs[AGENT]["model"] == QWEN
    assert _served_spec(runtime, AGENT)["suggestions"] == _library_suggestions()


def test_listed_under_prompt_with_the_flags_and_nothing_asked(
    runtime: FastAPI,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Under ``agent --prompt`` the next line is the next prompt, not a choice."""
    _configure(runtime, agent_id=AGENT)
    tux = _tux(runtime, monkeypatch)
    tux.extra_suggestions = ["What is new?"]
    tux.scripted = True

    def no_input(prompt: str = "") -> str:
        """Refuse to be asked."""
        raise AssertionError("asked under --prompt")

    monkeypatch.setattr("builtins.input", no_input)
    chosen = asyncio.run(suggestions_command.execute(cast(Any, tux)))

    said = _said(tux)
    assert chosen is None
    assert "Suggestions (8):" in said
    assert "1. Tell a joke Tell me a joke" in said
    assert "5. Decide: is it urgent? Is this support ticket urgent?" in said
    assert "8. What is new?" in said
    assert "{" not in said


@pytest.mark.parametrize(
    ("typed", "sent"),
    [
        ("5", "Is this support ticket urgent? 'Payouts have failed for 3 days.'"),
        ("8", "What is new?"),
    ],
)
def test_the_chosen_suggestions_text_is_sent(
    runtime: FastAPI,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    typed: str,
    sent: str,
) -> None:
    """The text is sent, not the summary nor the record."""
    _configure(runtime, agent_id=AGENT)
    tux = _tux(runtime, monkeypatch)
    tux.extra_suggestions = ["What is new?"]
    tux.scripted = False
    monkeypatch.setattr("builtins.input", lambda prompt="": typed)

    assert asyncio.run(suggestions_command.execute(cast(Any, tux))) == sent


def test_a_catalogue_agent_as_written_serves_its_own_suggestions(
    runtime: FastAPI,  # noqa: F811
) -> None:
    """The companion forwards an agent's definition as written (`agent --cloud
    --spec`, an Operator-declared agent): its suggestions opening with
    `!replace` are configured as the agent's own, never refused (HTTP 422)."""
    from agentspecs.agents import load_raw_agents

    from agent_runtimes.routes.agents import (
        ConfigureFromSpecRequest,
        configure_from_spec_endpoint,
    )

    from .test_model_switch import _request

    written = load_raw_agents()["customer-interview"]
    assert written["suggestions"][0] == "!replace"
    asyncio.run(
        configure_from_spec_endpoint(
            _request(runtime),
            ConfigureFromSpecRequest(
                agent_spec_id="customer-interview", agent_spec=written
            ),
        )
    )

    library = get_library_agent_spec("customer-interview")
    assert library is not None
    served = _served_spec(runtime, "default")
    assert [(one["summary"], one["text"]) for one in served["suggestions"]] == [
        (one.summary, one.text) for one in library.suggestions
    ]


def test_a_suggestions_category_reaches_the_served_spec(
    runtime: FastAPI,  # noqa: F811
) -> None:
    """A suggestion written under a category keeps it in the generated
    library spec and in the spec the runtime serves, so a client can group
    the suggestions by it; one written without a category has none."""
    library = get_library_agent_spec("support-desk")
    assert library is not None
    assert [(one.summary, one.category) for one in library.suggestions] == [
        ("Reset my password", "Account"),
        ("Returns", "Orders"),
        ("Plans", "Account"),
    ]
    unsaid = get_library_agent_spec(SPEC)
    assert unsaid is not None
    assert {one.category for one in unsaid.suggestions} == {""}

    from agent_runtimes.routes.agents import (
        ConfigureFromSpecRequest,
        configure_from_spec_endpoint,
    )

    from .test_model_switch import _request

    asyncio.run(
        configure_from_spec_endpoint(
            _request(runtime), ConfigureFromSpecRequest(agent_spec_id="support-desk")
        )
    )
    served = _served_spec(runtime, "default")
    assert [one["category"] for one in served["suggestions"]] == [
        "Account",
        "Orders",
        "Account",
    ]
