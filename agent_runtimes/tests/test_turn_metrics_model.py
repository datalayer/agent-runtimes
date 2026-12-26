# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A turn's token metrics name the model it ran on, by the catalogue's id.

OTEL prices ``agent_runtimes.prompt.turn.*_tokens`` per ``model``, from the
agentspecs catalogue: a turn counted without one is never priced. A request
that names no model runs on the agent's own, so its metrics name the
agent's own (its creation spec's ``model``); a request that names one, that
one; a model said as ai-inference says it (``bedrock/…``) is named by the
catalogue's id. The agent's cost counter prices its runs the same way: by
the catalogue's list price of the run's model, read through ai-inference's
``openai:bedrock:…`` too.
"""

from __future__ import annotations

import logging
from types import SimpleNamespace
from typing import Any, Dict, Iterator, List, cast

import pytest

from agent_runtimes.models import offered
from agent_runtimes.otel import prompt_turn_metrics
from agent_runtimes.routes import agents as agent_routes

SONNET = "bedrock:us.anthropic.claude-sonnet-5-5"
QWEN = "alibaba:qwen-max"


def _pricing(model_id: str) -> Any:
    """A catalogue model's list price; the test fails where it has none."""
    from agent_runtimes.specs.models import get_model

    model = get_model(model_id)
    assert model is not None and model.pricing is not None, model_id
    return model.pricing


class _Recorder:
    """The prompt-turn emitter, kept here: what each turn would export."""

    def __init__(self) -> None:
        self.turns: List[Dict[str, Any]] = []

    def record(self, **kwargs: Any) -> None:
        self.turns.append(kwargs)


@pytest.fixture()
def recorded(monkeypatch: pytest.MonkeyPatch) -> _Recorder:
    recorder = _Recorder()
    monkeypatch.setattr(
        prompt_turn_metrics, "_get_emitter", lambda user_jwt_token=None: recorder
    )
    return recorder


@pytest.fixture()
def desk(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """An agent made on Sonnet, which may be switched to Qwen.

    Yields
    ------
    str
        The agent's id.
    """
    monkeypatch.setitem(
        agent_routes._agentspecs,
        "desk",
        {
            "model": SONNET,
            "agent_spec_id": None,
            "agent_spec": {"model": SONNET, "model_additionals": [QWEN]},
        },
    )
    monkeypatch.setattr(offered, "_TURN_MODEL_WARNED", set())
    yield "desk"


# --- the model of a turn ---------------------------------------------------------------


def test_a_turn_naming_no_model_is_on_the_agents_own(desk: str) -> None:
    assert offered.turn_model_id(desk, None) == SONNET
    assert offered.turn_model_id(desk, "") == SONNET
    assert offered.turn_model_id(desk, QWEN) == QWEN


def test_a_model_said_as_ai_inference_says_it_is_named_by_the_catalogue(
    desk: str,
) -> None:
    assert (
        offered.turn_model_id(desk, "bedrock/us.anthropic.claude-sonnet-5-5") == SONNET
    )


def test_a_turn_whose_model_cannot_be_told_names_none_and_says_so_once(
    desk: str, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger=offered.logger.name):
        assert offered.turn_model_id("nobody", None) is None
        assert offered.turn_model_id("nobody", None) is None
        assert offered.turn_model_id(desk, "acme:unlisted") == "acme:unlisted"
        assert offered.turn_model_id(desk, "acme:unlisted") == "acme:unlisted"
    # Only its own warnings: a background exporter may log in the meantime.
    warned = [r.getMessage() for r in caplog.records if r.name == offered.logger.name]
    assert len(warned) == 2
    assert "nobody" in warned[0] and "acme:unlisted" in warned[1]


def test_the_baseline_names_the_agents_own_model(
    desk: str, recorded: _Recorder
) -> None:
    agent_routes._emit_initial_otel_baseline(desk, SimpleNamespace(headers={}))
    assert [t["model"] for t in recorded.turns] == [SONNET]


# --- an agent's AG-UI transport ----------------------------------------------------------


def _agui_run(agent_id: str, model: Any, agent_model: Any = None) -> Any:
    from pydantic_ai import Agent
    from pydantic_ai.models.test import TestModel
    from starlette.testclient import TestClient

    from agent_runtimes.transports.agui import AGUITransport

    class Adapter:
        _agent = Agent(agent_model or TestModel(custom_output_text="Hello back"))
        _agent_id = agent_id

    run: Dict[str, Any] = {
        "threadId": "t",
        "runId": "r",
        "messages": [{"id": "m", "role": "user", "content": "Hello"}],
        "tools": [],
        "context": [],
        "state": None,
        "forwardedProps": None,
    }
    if model is not None:
        run["model"] = model
    app = AGUITransport(cast(Any, Adapter()), agent_id=agent_id).get_app()
    return TestClient(app).post("/", json=run)


def test_an_agui_turn_naming_no_model_counts_its_tokens_under_the_agents_own(
    desk: str, recorded: _Recorder
) -> None:
    response = _agui_run(desk, None)
    assert response.status_code == 200
    assert len(recorded.turns) == 1
    turn = recorded.turns[0]
    assert turn["protocol"] == "ag-ui" and turn["model"] == SONNET
    assert turn["input_tokens"] > 0 and turn["output_tokens"] > 0


def test_an_agui_turn_naming_a_model_counts_its_tokens_under_it(
    desk: str, recorded: _Recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pydantic_ai.models.test import TestModel

    from agent_runtimes.models import models

    monkeypatch.setattr(models, "model_of_request", lambda agent, asked: TestModel())
    response = _agui_run(desk, QWEN)
    assert response.status_code == 200
    assert [t["model"] for t in recorded.turns] == [QWEN]


# --- an agent's Vercel AI transport ------------------------------------------------------


def _vercel_run(
    agent_id: str,
    model: Any,
    monkeypatch: pytest.MonkeyPatch,
    agent_model: Any = None,
    provider: str = "local",
) -> Any:
    from pydantic_ai import Agent
    from pydantic_ai.models.test import TestModel
    from starlette.applications import Starlette
    from starlette.routing import Route
    from starlette.testclient import TestClient

    from agent_runtimes.transports.vercel_ai import VercelAITransport

    monkeypatch.setenv("AGENT_RUNTIMES_INFERENCE_PROVIDER_OVERRIDE", provider)

    class Adapter:
        _agent = Agent(agent_model or TestModel(custom_output_text="Hello back"))
        _agent_id = agent_id

    transport = VercelAITransport(cast(Any, Adapter()), agent_id=agent_id)

    async def chat(request: Any) -> Any:
        return await transport.handle_vercel_request(request)

    run: Dict[str, Any] = {
        "trigger": "submit-message",
        "id": "chat-1",
        "messages": [
            {"id": "m", "role": "user", "parts": [{"type": "text", "text": "Hello"}]}
        ],
    }
    if model is not None:
        run["model"] = model
    app = Starlette(routes=[Route("/", chat, methods=["POST"])])
    return TestClient(app).post("/", json=run)


def test_a_vercel_ai_turn_naming_no_model_counts_its_tokens_under_the_agents_own(
    desk: str, recorded: _Recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    response = _vercel_run(desk, None, monkeypatch)
    assert response.status_code == 200
    assert len(recorded.turns) == 1
    turn = recorded.turns[0]
    assert turn["protocol"] == "vercel-ai" and turn["model"] == SONNET
    assert turn["input_tokens"] > 0 and turn["output_tokens"] > 0


def test_a_vercel_ai_turn_naming_a_model_through_ai_inference_counts_under_it(
    desk: str, recorded: _Recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On Datalayer inference the requested model is wrapped in the model
    object that calls ai-inference: the turn is still counted under the
    model it named, not the agent's own."""
    from pydantic_ai.models.test import TestModel

    from agent_runtimes.models import models

    wrapped: List[str] = []

    def through_ai_inference(model: str, *args: Any, **kwargs: Any) -> Any:
        wrapped.append(model)
        return TestModel(custom_output_text="On Qwen")

    monkeypatch.setattr(
        models, "resolve_model_for_inference_provider", through_ai_inference
    )
    monkeypatch.setattr(offered, "inference_refusal", lambda *args, **kwargs: None)
    response = _vercel_run(desk, QWEN, monkeypatch, provider="datalayer")
    assert response.status_code == 200
    assert wrapped == [QWEN]
    assert [t["model"] for t in recorded.turns] == [QWEN]


# --- a switch during a turn ---------------------------------------------------------------


def _switching_model(agent_id: str) -> Any:
    """A model that switches its agent to Qwen while it answers, as the
    configure-from-spec route does: the stored spec names Qwen from then on.
    """
    from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart
    from pydantic_ai.models.function import AgentInfo, FunctionModel

    def switch() -> None:
        agent_routes._agentspecs[agent_id] = {
            **agent_routes._agentspecs[agent_id],
            "model": QWEN,
        }

    def answer(messages: List[ModelMessage], info: AgentInfo) -> ModelResponse:
        switch()
        return ModelResponse(parts=[TextPart("Hello back")])

    async def stream(messages: List[ModelMessage], info: AgentInfo) -> Any:
        switch()
        yield "Hello back"

    return FunctionModel(answer, stream_function=stream)


def test_an_agui_turn_switched_from_keeps_the_model_it_started_on(
    desk: str, recorded: _Recorder
) -> None:
    response = _agui_run(desk, None, agent_model=_switching_model(desk))
    assert response.status_code == 200
    assert agent_routes._agentspecs[desk]["model"] == QWEN
    assert [t["model"] for t in recorded.turns] == [SONNET]


def test_a_vercel_ai_turn_switched_from_keeps_the_model_it_started_on(
    desk: str, recorded: _Recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    response = _vercel_run(desk, None, monkeypatch, agent_model=_switching_model(desk))
    assert response.status_code == 200
    assert agent_routes._agentspecs[desk]["model"] == QWEN
    assert [t["model"] for t in recorded.turns] == [SONNET]


# --- the agent's cost counter ------------------------------------------------------------


def _ai_inference_model(name: str) -> Any:
    """The model a Datalayer runtime calls: ai-inference's, under ``openai``."""
    from pydantic_ai.models.openai import OpenAIChatModel
    from pydantic_ai.providers.openai import OpenAIProvider

    return OpenAIChatModel(
        name, provider=OpenAIProvider(api_key="unused", base_url="http://inference/v1")
    )


@pytest.mark.asyncio
async def test_the_cost_counter_prices_a_run_through_ai_inference_by_the_catalogue(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent_runtimes.monitoring import cost_monitoring
    from agent_runtimes.monitoring.cost_monitoring import CostMonitoringCapability

    kept: List[Dict[str, Any]] = []

    class Store:
        def register_agent(self, *args: Any, **kwargs: Any) -> None:
            pass

        def record_run(self, **kwargs: Any) -> Any:
            kept.append(kwargs)
            return SimpleNamespace(cumulative_cost_usd=kwargs["run_cost_usd"])

    monkeypatch.setattr(cost_monitoring, "get_cost_store", lambda: Store())
    monitor = CostMonitoringCapability(agent_id="desk", model_name=SONNET)
    model = _ai_inference_model(SONNET)
    assert model.model_id == f"openai:{SONNET}"
    ctx = SimpleNamespace(
        model=model, usage=SimpleNamespace(input_tokens=1_000_000, output_tokens=0)
    )
    await monitor.before_run(ctx)
    await monitor.after_run(ctx, result=None)

    pricing = _pricing(SONNET)
    assert kept[0]["model"] == SONNET
    assert kept[0]["pricing_resolved"] is True
    assert kept[0]["run_cost_usd"] == pytest.approx(
        float(pricing.input_usd_per_million)
    )


@pytest.mark.asyncio
async def test_the_cost_counter_prices_each_run_by_its_own_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent_runtimes.monitoring import cost_monitoring
    from agent_runtimes.monitoring.cost_monitoring import CostMonitoringCapability

    kept: List[Dict[str, Any]] = []

    class Store:
        def register_agent(self, *args: Any, **kwargs: Any) -> None:
            pass

        def record_run(self, **kwargs: Any) -> Any:
            kept.append(kwargs)
            return SimpleNamespace(cumulative_cost_usd=0.0)

    monkeypatch.setattr(cost_monitoring, "get_cost_store", lambda: Store())
    monitor = CostMonitoringCapability(agent_id="desk", model_name=SONNET)
    for name in (SONNET, QWEN):
        ctx = SimpleNamespace(
            model=_ai_inference_model(name),
            usage=SimpleNamespace(input_tokens=0, output_tokens=1_000_000),
        )
        await monitor.before_run(ctx)
        await monitor.after_run(ctx, result=None)
    assert [k["model"] for k in kept] == [SONNET, QWEN]
    assert [k["run_cost_usd"] for k in kept] == [
        pytest.approx(float(_pricing(m).output_usd_per_million)) for m in (SONNET, QWEN)
    ]


@pytest.mark.asyncio
async def test_a_model_whose_price_was_not_found_is_looked_up_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A miss is not kept: the run is unpriced (pricingResolved false), and the
    next run of the model, once a price is found, is priced."""
    from agent_runtimes.monitoring import cost_monitoring
    from agent_runtimes.monitoring.cost_monitoring import CostMonitoringCapability

    kept: List[Dict[str, Any]] = []

    class Store:
        def register_agent(self, *args: Any, **kwargs: Any) -> None:
            pass

        def record_run(self, **kwargs: Any) -> Any:
            kept.append(kwargs)
            return SimpleNamespace(cumulative_cost_usd=0.0)

    monkeypatch.setattr(cost_monitoring, "get_cost_store", lambda: Store())
    answers = iter([(None, None), (None, None), (1e-6, 2e-6), (9.0, 9.0)])
    asked: List[str] = []

    def prices_of(self: Any, model_name: str) -> Any:
        asked.append(model_name)
        return next(answers)

    monkeypatch.setattr(CostMonitoringCapability, "_prices_of", prices_of)
    monitor = CostMonitoringCapability(agent_id="desk", model_name=SONNET)
    for _ in range(3):
        ctx = SimpleNamespace(
            model=_ai_inference_model(SONNET),
            usage=SimpleNamespace(input_tokens=1_000_000, output_tokens=1_000_000),
        )
        await monitor.before_run(ctx)
        await monitor.after_run(ctx, result=None)
    assert [k["pricing_resolved"] for k in kept] == [False, True, True]
    assert kept[0]["run_cost_usd"] == 0.0
    assert kept[1]["run_cost_usd"] == pytest.approx(3.0)
    assert kept[2]["run_cost_usd"] == pytest.approx(3.0)
    # Asked at each step until found (before and after the first run, then
    # before the second), and never again once found.
    assert asked == [SONNET, SONNET, SONNET]
