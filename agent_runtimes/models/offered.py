# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The models an agent offers, and which of them datalayer-ai-inference serves.

An agentspec names its ``model`` and, optionally, ``model_additionals``: the
other models of the catalogue it may be switched to. Which of them can be
used is not the spec's to say. When the runtime routes inference through
datalayer-ai-inference, the service's own list decides: it is asked once, at
startup (``GET {ai-inference}/models``), and kept.

When the service is not asked (no ``DATALAYER_AI_INFERENCE_URL``) or does not
answer, that is said in a sentence — logged, and carried by the config the
chat and the CLI read (``source`` ``local`` and its ``note``) — and the models
are then those of this runtime's own configuration alone: its keys and the
catalogue's entitlement, unchecked against the service.

**The token.** A runtime calls ai-inference with a token. On Datalayer it is
the one the platform gives it when it is assigned to its user (``PUT
/configure/inference/token``, which the companion calls): that user's own,
narrowed by IAM to ai-inference and lasting as long as the runtime's
reservation. A pooled runtime is started before it has a user, so until then
it has none, says so in a sentence, and calls no model — it never falls back
to keys of its own. Elsewhere (a runtime started by hand) it is
``DATALAYER_AI_INFERENCE_API_KEY``, else ``DATALAYER_API_KEY``.

**Decisions.** ai-inference also lists, apart, the typed-decision models it
serves (``decision_models``: Jev on Workers AI). They answer a decision's
typed questions and nothing else, so they are kept apart from the models an
agent may run on: listed under their own name, never offered for a switch,
and an agent asked to run on one is refused in a sentence.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import logging
import os
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Iterator, Literal, Mapping, Optional

logger = logging.getLogger(__name__)

#: How long the one request to ai-inference may take at startup.
INFERENCE_MODELS_TIMEOUT = 10.0

#: ai-inference names a model as LiteLLM does; the catalogue as agentspecs does.
_LITELLM_PREFIXES = (
    ("bedrock/", "bedrock:"),
    ("azure/", "azure-openai:"),
    ("alibaba/", "alibaba:"),
)

ModelsSource = Literal["ai-inference", "local"]


@dataclass(frozen=True)
class InferenceModels:
    """What ai-inference said it serves, or why it was not asked or did not say."""

    #: Catalogue ids the service lists, in its order; ``None`` when unknown.
    served: tuple[str, ...] | None
    #: The service's v1 root, when one is configured.
    url: str | None
    #: The answer in a sentence, for the log and for whoever lists models.
    note: str
    #: Catalogue ids of the typed-decision models it lists; ``None`` when unknown.
    decisions: tuple[str, ...] | None = None


_state: InferenceModels | None = None
_lock = asyncio.Lock()


def catalogue_id(name: str) -> str | None:
    """The catalogue's id for a model as ai-inference names it, or ``None``.

    ``bedrock/us.anthropic.claude-sonnet-4-6`` → ``bedrock:us.anthropic.claude-sonnet-4-6``.
    """
    from agent_runtimes.specs.models import get_model

    value = (name or "").strip()
    for litellm_prefix, catalogue_prefix in _LITELLM_PREFIXES:
        if value.startswith(litellm_prefix):
            value = catalogue_prefix + value[len(litellm_prefix) :]
            break
    spec = get_model(value) if value else None
    return spec.id if spec is not None else None


def catalogue_id_of(model: Any) -> str | None:
    """The catalogue's id of the model a run is on, or ``None``.

    A string is read as `catalogue_id` reads it. A pydantic-ai model is read
    by its name: a call through ai-inference names the catalogue's id
    (``bedrock:…``) under the ``openai`` system, so its ``model_id`` is
    ``openai:bedrock:…``, which no catalogue knows; a provider called directly
    names its model apart from it (``system`` ``bedrock``, name
    ``us.anthropic.…``), so ``<system>:<name>`` is tried too.
    """
    if isinstance(model, str):
        return catalogue_id(model)
    name = str(getattr(model, "model_name", "") or "").strip()
    if not name:
        return None
    found = catalogue_id(name)
    if found is not None:
        return found
    system = str(getattr(model, "system", "") or "").strip()
    return catalogue_id(f"{system}:{name}") if system else None


#: What `turn_model_id` warned of already: each said once per process.
_TURN_MODEL_WARNED: set[str] = set()


def _warn_once(key: str, message: str, *args: Any) -> None:
    if key in _TURN_MODEL_WARNED:
        return
    _TURN_MODEL_WARNED.add(key)
    logger.warning(message, *args)


def turn_model_id(agent_id: str | None, requested: Any) -> str | None:
    """The model a turn of this agent runs on, by the catalogue's id.

    Read when the turn starts, before its run, and kept for its metrics: a
    switch recreates the agent under the same id, so the stored spec read at
    the turn's end may name the model switched to, not the one it ran on.

    The model the request named (a string, or the model object a caller
    handed in), else the agent's own (its stored creation spec's ``model``,
    which a switch moves): an empty request model is the agent's own
    (`run_model_refusal`). What the turn's token metrics are counted under,
    so that OTEL prices them by the catalogue, as ai-inference meters the call.

    A model the catalogue does not know is said as given, warned of once;
    a turn whose model cannot be told names none, warned of once: no
    model is guessed.
    """
    if requested is not None and not isinstance(requested, str):
        said = catalogue_id_of(requested) or str(
            getattr(requested, "model_id", "") or ""
        )
        if said:
            return said
        requested = None
    said = requested.strip() if isinstance(requested, str) else ""
    if not said and agent_id:
        from agent_runtimes.routes.agents import get_stored_agent_spec

        own = (get_stored_agent_spec(agent_id) or {}).get("model")
        said = own.strip() if isinstance(own, str) else ""
    if not said:
        _warn_once(
            f"unknown-agent:{agent_id}",
            "The model of agent %s's turns is not known here (no model in the "
            "request, no creation spec): its token metrics name no model, and "
            "OTEL cannot price them.",
            agent_id,
        )
        return None
    found = catalogue_id(said)
    if found is None:
        _warn_once(
            f"unknown-model:{said}",
            "%s is not a model of the catalogue: its turns' token metrics name it "
            "as said, and OTEL cannot price them.",
            said,
        )
        return said
    return found


#: The key under which ai-inference lists its typed-decision models.
DECISION_MODELS_KEY = "decision_models"

#: What a language model is for, in the line that lists them.
LANGUAGE_NOTE = (
    "Runs the agent's conversation: reads what you write, calls its tools and answers."
)

#: What a typed-decision model is for, in the line that lists them.
DECISIONS_NOTE = (
    "Answers a decision's typed questions (yes or no, a choice, a score); "
    "agents do not chat with it."
)


def _catalogue_ids(names: list[Any], decisions: bool) -> list[str]:
    """The catalogue ids of ``names``: its chat models, or its decision models."""
    from agent_runtimes.specs.models import get_model, is_chat_model, is_decision_model

    ids: list[str] = []
    for name in names:
        if not isinstance(name, str):
            continue
        model_id = catalogue_id(name)
        if model_id is None:
            logger.debug(
                "ai-inference serves %s, which the catalogue does not know.", name
            )
            continue
        spec = get_model(model_id)
        if spec is None:
            continue
        if not (is_decision_model(spec) if decisions else is_chat_model(spec)):
            continue
        if model_id not in ids:
            ids.append(model_id)
    return ids


def read_served(payload: Mapping[str, Any]) -> list[str]:
    """The catalogue ids of the chat models in ai-inference's ``/models`` answer.

    The service lists its default provider's models in ``models`` and, beside
    them, each provider's chat models it serves under ``<provider>_models``
    (``bedrock_anthropic_models``, ``alibaba_models``, ``cloudflare_models``:
    Bedrock as ``bedrock/<id>``, Model Studio as ``alibaba/<id>``, Workers AI
    as ``cloudflare:wrk/<vendor>/<model>``). Its ``decision_models`` are not
    read here (``read_decisions``), and a typed-decision model listed anywhere
    is never a chat model; a name the catalogue does not know is left out.
    """
    names: list[Any] = list(payload.get("models") or [])
    for key, value in payload.items():
        if (
            key.endswith("_models")
            and key != DECISION_MODELS_KEY
            and isinstance(value, list)
        ):
            names.extend(value)
    return _catalogue_ids(names, decisions=False)


def read_decisions(payload: Mapping[str, Any]) -> list[str]:
    """The catalogue ids of the typed-decision models ai-inference lists.

    Its ``decision_models``, e.g. ``cloudflare:wrk/typesafe/jev``; a name the
    catalogue does not know, or knows as a chat model, is left out.
    """
    value = payload.get(DECISION_MODELS_KEY)
    return _catalogue_ids(list(value) if isinstance(value, list) else [], True)


class InferenceTokenMissing(RuntimeError):
    """A model call through ai-inference with no token this runtime may use."""


#: The token the platform gave this runtime, and when it expires (epoch
#: seconds; ``None`` when it does not say). Process memory only.
_given: dict[str, Any] = {"token": None, "expires_at": None}

#: How long whatever needs the runtime's token at once waits for it, in
#: seconds (`await_inference_token`): an always-on agent's first keep on a
#: fresh runtime starts its harness as the companion is still giving the
#: runtime its token.
INFERENCE_TOKEN_WAIT = float(
    os.environ.get("AGENT_RUNTIMES_INFERENCE_TOKEN_WAIT", "30")
)

#: Said while a runtime waits for its token: a pooled runtime has no user yet.
NO_TOKEN_NOTE = (
    "This runtime has no ai-inference token yet: it is given one, its user's "
    "own narrowed to ai-inference, when it is assigned to its user. Until then "
    "it offers no model and calls none."
)


def _expiry_of(token: str) -> float | None:
    """When a JWT says it expires, read without verifying it; ``None`` otherwise.

    Only to say in a sentence that the token ran out before ai-inference
    refuses it: ai-inference is what verifies the token.
    """
    parts = token.split(".")
    if len(parts) != 3:
        return None
    try:
        padded = parts[1] + "=" * (-len(parts[1]) % 4)
        claims = json.loads(base64.urlsafe_b64decode(padded))
    except (binascii.Error, ValueError):
        return None
    exp = claims.get("exp") if isinstance(claims, dict) else None
    return float(exp) if isinstance(exp, (int, float)) else None


def give_inference_token(token: str | None) -> float | None:
    """
    Keep the token this runtime calls ai-inference with; ``None`` forgets it.

    Parameters
    ----------
    token : str | None
        The token the platform gave this runtime as it was assigned.

    Returns
    -------
    float | None
        When it expires, in epoch seconds, when it says.
    """
    value = (token or "").strip() or None
    _given["token"] = value
    _given["expires_at"] = _expiry_of(value) if value else None
    return _given["expires_at"]


def given_inference_token() -> str | None:
    """
    The token the platform gave this runtime as it was assigned, or ``None``.

    Its owner's, whatever call is under way: what the runtime keeps of its
    own (its protocols' records, its budget counters) is kept as its owner's.

    Returns
    -------
    str | None
        The token, when one was given.
    """
    return _given["token"]


#: The token of the calls under way, when the request that started them
#: brought its own (an AgentCore invocation's exchanged token): it wins
#: over the one the runtime was given, for those calls only.
_CALL_TOKEN: ContextVar[Optional[str]] = ContextVar(
    "agent_runtimes_call_inference_token", default=None
)


@contextmanager
def use_inference_token(token: str) -> Iterator[None]:
    """
    Hold ``token`` as the ai-inference token of the calls made in the block.

    Parameters
    ----------
    token : str
        The caller's own token for ai-inference.

    Yields
    ------
    None
        Control, with the token held for the block's calls.
    """
    reset = _CALL_TOKEN.set((token or "").strip() or None)
    try:
        yield
    finally:
        _CALL_TOKEN.reset(reset)


#: The caller's token for the tasks of one A2A context, by context id: what an
#: A2A worker's task holds (`context_inference_token`), since the worker runs
#: its tasks apart from the request that sent them, which held its own token.
#: An AgentCore seat gives it for each call's context (its session). Bounded.
_CONTEXT_TOKENS: "dict[str, str]" = {}
_CONTEXT_TOKENS_MAX = 256


def give_context_inference_token(context_id: str, token: str) -> None:
    """Hold ``token`` as the ai-inference token of the tasks of ``context_id``."""
    if not context_id or not (token or "").strip():
        return
    _CONTEXT_TOKENS.pop(context_id, None)
    while len(_CONTEXT_TOKENS) >= _CONTEXT_TOKENS_MAX:
        _CONTEXT_TOKENS.pop(next(iter(_CONTEXT_TOKENS)))
    _CONTEXT_TOKENS[context_id] = token.strip()


def context_inference_token(context_id: str | None) -> str | None:
    """The ai-inference token given for the tasks of an A2A context, or ``None``."""
    return _CONTEXT_TOKENS.get(context_id or "")


def forget_context_inference_tokens() -> None:
    """Forget every context's token (a test)."""
    _CONTEXT_TOKENS.clear()


def inference_token() -> str | None:
    """
    The token this runtime calls ai-inference with, or ``None``.

    Returns
    -------
    str | None
        The one held for the calls under way (`use_inference_token`), else
        the one the platform gave it, else ``DATALAYER_AI_INFERENCE_API_KEY``,
        else ``DATALAYER_API_KEY``.
    """
    call = _CALL_TOKEN.get()
    if call:
        return call
    given = _given["token"]
    if given:
        return str(given)
    return os.getenv("DATALAYER_AI_INFERENCE_API_KEY") or os.getenv("DATALAYER_API_KEY")


def inference_token_refusal() -> str | None:
    """
    Why this runtime cannot call ai-inference now, in a sentence, or ``None``.

    Returns
    -------
    str | None
        It has no token, or the one it was given expired.
    """
    if not inference_token():
        return NO_TOKEN_NOTE
    call = _CALL_TOKEN.get()
    if call:
        call_expiry = _expiry_of(call)
        if call_expiry is not None and call_expiry <= time.time():
            return "The caller's ai-inference token expired: invoke again."
        return None
    expires_at = _given["expires_at"]
    if _given["token"] and expires_at is not None and expires_at <= time.time():
        when = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(expires_at))
        return (
            f"The ai-inference token this runtime was given expired at {when}: "
            "it calls no model any more. Start a new runtime."
        )
    return None


async def await_inference_token(
    timeout: float | None = None, *, poll: float = 0.1
) -> str | None:
    """
    Wait, bounded, for the token this runtime calls ai-inference with.

    Parameters
    ----------
    timeout : float | None
        How long to wait at most, in seconds; `INFERENCE_TOKEN_WAIT` when
        ``None``.
    poll : float
        How often the token is looked for, in seconds.

    Returns
    -------
    str | None
        The token, as soon as the runtime has one; ``None`` when it still
        has none at the deadline. An expired token is returned as it is:
        what refuses it says so (`inference_token_refusal`).
    """
    deadline = time.monotonic() + (INFERENCE_TOKEN_WAIT if timeout is None else timeout)
    while True:
        token = inference_token()
        if token:
            return token
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        await asyncio.sleep(min(poll, remaining))


async def inference_api_key() -> str:
    """
    The token for the next call to ai-inference, read as the call is made.

    The OpenAI client asks it before each request, so a model built before the
    runtime was assigned calls with the token it was given since.

    Returns
    -------
    str
        The token.

    Raises
    ------
    InferenceTokenMissing
        When there is none, or it expired: the call is not made.
    """
    refusal = inference_token_refusal()
    if refusal:
        raise InferenceTokenMissing(refusal)
    return str(inference_token())


async def load_inference_models(*, refresh: bool = False) -> InferenceModels:
    """Ask ai-inference which models it serves — once, then keep the answer."""
    global _state
    async with _lock:
        if _state is not None and not refresh:
            return _state
        from agent_runtimes.models.models import _normalize_ai_inference_base_url

        raw_url = (os.getenv("DATALAYER_AI_INFERENCE_URL") or "").strip()
        if not raw_url:
            _state = InferenceModels(
                served=None,
                url=None,
                note=(
                    "No ai-inference is configured (DATALAYER_AI_INFERENCE_URL is "
                    "unset): the models offered are those this runtime is "
                    "configured for."
                ),
            )
            logger.info(_state.note)
            return _state

        url = _normalize_ai_inference_base_url(raw_url)
        from agent_runtimes.models.models import effective_inference_provider

        refusal = inference_token_refusal()
        if refusal and effective_inference_provider() == "datalayer":
            # Asked again when the token is given (``refresh``).
            _state = InferenceModels(served=None, url=url, note=refusal)
            logger.info(_state.note)
            return _state
        token = inference_token()
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        try:
            import httpx

            async with httpx.AsyncClient(timeout=INFERENCE_MODELS_TIMEOUT) as client:
                response = await client.get(f"{url}/models", headers=headers)
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict):
                raise ValueError("its answer is not an object")
            served = read_served(payload)
            decisions = read_decisions(payload)
        except Exception as error:  # noqa: BLE001 - said in a sentence, below
            _state = InferenceModels(
                served=None,
                url=url,
                note=(
                    f"ai-inference at {url} did not list its models ({error}): "
                    "the models offered are only those this runtime is "
                    "configured for, unchecked against it."
                ),
            )
            logger.warning(_state.note)
            return _state

        _state = InferenceModels(
            served=tuple(served),
            decisions=tuple(decisions),
            url=url,
            note=(
                f"ai-inference at {url} serves {', '.join(served)}."
                if served
                else f"ai-inference at {url} serves none of the catalogue's models."
            ),
        )
        logger.info(_state.note)
        return _state


def inference_models() -> InferenceModels | None:
    """The kept answer, or ``None`` before ai-inference was asked."""
    return _state


def set_inference_models(state: InferenceModels | None) -> None:
    """Replace the kept answer (tests, and a deliberate refresh)."""
    global _state
    _state = state


def models_source(inference_provider: str | None = None) -> tuple[ModelsSource, str]:
    """Who decides which models can be used, and that in a sentence."""
    from agent_runtimes.models.models import effective_inference_provider

    provider = inference_provider or effective_inference_provider()
    if provider != "datalayer":
        return (
            "local",
            "This runtime calls the providers itself: the models offered are "
            "those its own keys reach.",
        )
    refusal = inference_token_refusal()
    if refusal:
        return "ai-inference", refusal
    state = _state
    if state is None:
        return (
            "local",
            "ai-inference has not been asked yet: the models offered are those "
            "this runtime is configured for.",
        )
    if state.served is None:
        return "local", state.note
    return "ai-inference", state.note


def availability(
    model_id: str, inference_provider: str | None = None
) -> tuple[bool, str | None]:
    """Whether a model can be used here, and why not when it cannot."""
    from agent_runtimes.models.models import (
        called_directly,
        credentials_ready,
        effective_inference_provider,
    )
    from agent_runtimes.specs.models import get_model

    spec = get_model(model_id)
    if spec is None:
        return False, "Not in the models catalogue"
    provider = inference_provider or effective_inference_provider()
    # A direct provider's model (OpenRouter…) never goes through ai-inference:
    # neither its token nor its list decides; the person's key does, below.
    direct = called_directly(model_id)
    if (
        provider == "datalayer"
        and not spec.local
        and not direct
        and inference_token_refusal()
    ):
        return False, "No ai-inference token"
    state = _state
    if (
        provider == "datalayer"
        and not spec.local
        and not direct
        and state is not None
        and state.served is not None
    ):
        if spec.id in state.served:
            return True, None
        return False, "Not served by ai-inference"
    entitled = getattr(spec, "available", True)
    if not entitled:
        return False, "Not enabled for this deployment"
    if not credentials_ready(spec, provider):
        return False, "Missing API key"
    return True, None


def listed(model_id: str, inference_provider: str | None = None) -> bool:
    """
    Whether a model is listed among those an agent may run on.

    Parameters
    ----------
    model_id : str
        A model the agent offers (its ``model`` or a ``model_additionals``).
    inference_provider : str | None
        Where the agent's inference goes; the runtime's when ``None``.

    Returns
    -------
    bool
        When ai-inference decides, only the models it serves: never a local
        one, and none it said it does not serve; before it answered (a runtime
        waiting for its token), every hosted model, each marked. A direct
        provider's model (OpenRouter…) is listed whatever it serves: the agent
        calls it itself. Otherwise every model.
    """
    from agent_runtimes.models.models import called_directly
    from agent_runtimes.specs.models import get_model

    source, _ = models_source(inference_provider)
    if source != "ai-inference":
        return True
    spec = get_model(model_id)
    if spec is None or spec.local:
        return False
    if called_directly(model_id):
        # Listed wherever the agent may call it, when the catalogue offers it;
        # `availability` says whether the person's key is there.
        return bool(getattr(spec, "available", True))
    _, reason = availability(model_id, inference_provider)
    return reason != "Not served by ai-inference"


def decision_refusal(model_id: str, *, switch: bool) -> str | None:
    """
    Why an agent cannot run on a typed-decision model, in a sentence, or ``None``.

    Parameters
    ----------
    model_id : str
        The model an agent was asked to run on.
    switch : bool
        Whether it was asked as a switch: the sentence then says nothing was
        switched.

    Returns
    -------
    str | None
        The sentence, for a typed-decision model (Jev); ``None`` for any other.
    """
    from agent_runtimes.specs.models import get_model, is_decision_model

    spec = get_model(model_id)
    if spec is None or not is_decision_model(spec):
        return None
    outcome = ", so nothing was switched" if switch else ""
    return (
        f"{spec.id} answers typed decisions, not a conversation: an agent "
        f"cannot run on it{outcome}. A decision asks it through /decisions."
    )


def decision_model_ids(inference_provider: str | None = None) -> list[str]:
    """
    The typed-decision models to list, apart from the models an agent may run on.

    Parameters
    ----------
    inference_provider : str | None
        Where the agent's inference goes; the runtime's when ``None``.

    Returns
    -------
    list[str]
        Those ai-inference listed when it answered. A runtime on Datalayer
        waiting for its token, which has not asked, lists the catalogue's,
        none usable. Otherwise none: only ai-inference serves them.
    """
    from agent_runtimes.models.models import effective_inference_provider
    from agent_runtimes.specs.models import is_decision_model, list_models

    state = _state
    if state is not None and state.decisions is not None:
        return list(state.decisions)
    provider = inference_provider or effective_inference_provider()
    if provider == "datalayer" and inference_token_refusal():
        return [model.id for model in list_models() if is_decision_model(model)]
    return []


def decision_availability(
    model_id: str, inference_provider: str | None = None
) -> tuple[bool, str | None]:
    """
    Whether a decision can ask a typed-decision model here, and why not.

    Parameters
    ----------
    model_id : str
        A typed-decision model of the catalogue.
    inference_provider : str | None
        Where the agent's inference goes; the runtime's when ``None``.

    Returns
    -------
    tuple[bool, str | None]
        Usable when ai-inference lists it and the runtime may call it; the
        reason otherwise, in the words the chat models' rows use.
    """
    from agent_runtimes.models.models import effective_inference_provider

    provider = inference_provider or effective_inference_provider()
    if provider == "datalayer" and inference_token_refusal():
        return False, "No ai-inference token"
    state = _state
    if state is None or state.decisions is None:
        return False, "Not listed by ai-inference"
    if model_id in state.decisions:
        return True, None
    return False, "Not served by ai-inference"


def decision_rows(inference_provider: str | None = None) -> list[dict[str, Any]]:
    """
    The typed-decision models listed apart, each saying whether it can be used.

    Parameters
    ----------
    inference_provider : str | None
        Where the agent's inference goes; the runtime's when ``None``.

    Returns
    -------
    list[dict[str, Any]]
        ``id``, ``name`` and ``description`` from the catalogue, ``available``
        and, when not, ``reason``; ``refusal`` is what a switch to it answers.
    """
    from agent_runtimes.specs.models import get_model

    rows: list[dict[str, Any]] = []
    for model_id in decision_model_ids(inference_provider):
        spec = get_model(model_id)
        if spec is None:
            continue
        usable, reason = decision_availability(spec.id, inference_provider)
        rows.append(
            {
                "id": spec.id,
                "name": spec.name,
                "description": spec.description,
                "provider": spec.provider,
                "available": usable,
                "reason": reason,
                "refusal": decision_refusal(spec.id, switch=True),
            }
        )
    return rows


def spec_model_ids(spec: Any) -> list[str]:
    """A spec's ``model`` and ``model_additionals``, in that order.

    The spec is an ``Agentspec`` or a mapping in either spelling.
    """
    if spec is None:
        return []
    if isinstance(spec, Mapping):
        model = spec.get("model")
        additionals = spec.get("model_additionals")
        if additionals is None:
            additionals = spec.get("modelAdditionals")
    else:
        model = getattr(spec, "model", None)
        additionals = getattr(spec, "model_additionals", None)
    ids = [model] if isinstance(model, str) and model.strip() else []
    ids.extend(m for m in additionals or [] if isinstance(m, str) and m.strip())
    return ids


def agent_inference_provider(agent_id: str | None) -> str:
    """Where an agent's inference goes.

    The runtime's override (a Datalayer runtime routes every agent through
    ai-inference), else its creation spec's ``inference_provider``, else the
    runtime's (as the Vercel AI transport resolves it).
    """
    from agent_runtimes.models.models import effective_inference_provider
    from agent_runtimes.routes.configure import configured_inference_provider_override

    override = configured_inference_provider_override()
    if override is not None:
        return override
    if agent_id:
        from agent_runtimes.routes.agents import get_stored_agent_spec

        stored = get_stored_agent_spec(agent_id) or {}
        provider = str(stored.get("inference_provider") or "").strip().lower()
        if provider in {"local", "datalayer"}:
            return provider
    return effective_inference_provider()


def offered_of(*specs: Any) -> list[str]:
    """The models these specs name (`spec_model_ids`), each once, in order."""
    ids: list[str] = []
    for spec in specs:
        for model_id in spec_model_ids(spec):
            if model_id not in ids:
                ids.append(model_id)
    return ids


def offered_model_ids(agent_id: str | None) -> list[str] | None:
    """The models an agent of this runtime may run on, or ``None`` for no such agent.

    Its library spec's ``model`` and ``model_additionals``, those of the spec
    forwarded at its creation, and the model it was created with — the set
    stays the same when a switch moves ``model`` to one of the others.
    """
    if not agent_id:
        return None
    from agent_runtimes.routes.agents import (
        get_library_agent_spec,
        get_stored_agent_spec,
    )

    stored = get_stored_agent_spec(agent_id)
    if stored is None:
        return None
    library = None
    spec_id = stored.get("agent_spec_id")
    if isinstance(spec_id, str) and spec_id:
        library = get_library_agent_spec(spec_id)
    return offered_of(library, stored.get("agent_spec"), {"model": stored.get("model")})


def _is_offered(model_id: str, offered: list[str]) -> bool:
    """Whether a model is one of these, each read as the catalogue's id."""
    return _canonical(model_id) in {_canonical(m) for m in offered}


def run_model_refusal(agent_id: str | None, model: Any) -> str | None:
    """Why a run of this agent may not be on ``model``, in a sentence, or ``None``.

    The one check of a run's model, wherever the run comes from (AG-UI,
    Vercel AI, ACP, an agent's session): it must be one of the models
    the agent offers — its ``model`` or one of its ``model_additionals``
    (`offered_model_ids`, what ``GET /configure/models`` lists). No model, or
    an empty one, is the agent's own and always answered. Fail closed: when
    the agent's models cannot be told, a run names none.

    Parameters
    ----------
    agent_id : str | None
        The agent the run is of.
    model : Any
        The model the run names, as the request says it.

    Returns
    -------
    str | None
        The refusal, for a ``400``; ``None`` when the run may go on.
    """
    if model is None or (isinstance(model, str) and not model.strip()):
        return None
    if not isinstance(model, str):
        return "A run names its model by its id: the run was refused."
    offered = offered_model_ids(agent_id)
    if not offered:
        return (
            "The models this agent offers are not known here, so a run names "
            f"none: {model} was refused."
        )
    if not _is_offered(model, offered):
        return (
            f"{model} is not one of the models this agent offers "
            f"({', '.join(offered)}): the run was refused."
        )
    return None


def mode_model_problems(app: Any, offered: list[str]) -> list[str]:
    """The modes' options and the profiles of an agent spec that name a model its agent does not offer.

    A mode's or a profile's model is the Maker's choice, run when a person
    chooses it: it must be one of the agent's models (``offered``, the
    library agent's ``model`` and ``model_additionals`` and the
    agent's own ``model``), as a run that names one must. Said when
    the agent spec is loaded, never when a run is refused.
    """
    said = ", ".join(offered)
    problems: list[str] = []
    for mode in app.interface.modes:
        for option in mode.options:
            if option.model and not _is_offered(option.model, offered):
                problems.append(
                    f"The option {option.label or option.id} of the mode "
                    f"{mode.label or mode.id} runs on {option.model}, which is not "
                    f"one of the models its agent offers ({said})."
                )
    for profile in app.interface.profiles:
        if profile.model and not _is_offered(profile.model, offered):
            problems.append(
                f"The profile {profile.label or profile.id} runs on {profile.model}, "
                f"which is not one of the models its agent offers ({said})."
            )
    return problems


def _canonical(model_id: str) -> str:
    """The catalogue's id for a model, versioned or not; what was given otherwise."""
    from agent_runtimes.specs.models import get_model

    spec = get_model(model_id)
    return spec.id if spec is not None else model_id


def model_refusal(
    agent_id: str | None,
    model_id: str,
    inference_provider: str | None = None,
) -> str | None:
    """Why an agent may not be switched to a model, in a sentence, or ``None``.

    A typed-decision model is refused first, whoever names it; a model that
    is not one of the agent's is refused; so is one the agent's inference
    does not serve, when ai-inference said what it serves.
    """
    decision = decision_refusal(model_id, switch=True)
    if decision:
        return decision
    offered = offered_model_ids(agent_id)
    if offered is not None and not _is_offered(model_id, offered):
        return (
            f"{model_id} is not one of this agent's models "
            f"({', '.join(offered)}): nothing was switched."
        )
    refusal = inference_refusal(model_id, inference_provider)
    return f"{refusal}: nothing was switched." if refusal else None


def inference_refusal(
    model_id: str, inference_provider: str | None = None
) -> str | None:
    """Why ai-inference cannot run a model, in a sentence, or ``None``.

    Only when it was asked and answered: without its answer the runtime
    cannot tell, and says so in the config rather than here.
    """
    source, _ = models_source(inference_provider)
    if source != "ai-inference":
        return None
    usable, reason = availability(model_id, inference_provider)
    if usable or reason != "Not served by ai-inference":
        return None
    served = _state.served if _state is not None and _state.served else ()
    return f"ai-inference does not serve {model_id}" + (
        f" (it serves {', '.join(served)})" if served else ""
    )


def model_rows(
    model_ids: list[str],
    tool_ids: list[str],
    inference_provider: str | None = None,
) -> list[Any]:
    """The config's rows for these models, each with whether it can be used and why not.

    Two reasons are not interchangeable and travel with the row: a missing
    key is something the reader can fix, a model this deployment is not
    entitled to is not. A model ai-inference does not serve is not listed
    when it decides (``listed``).
    """
    from agent_runtimes.specs.models import get_model, is_chat_model
    from agent_runtimes.types import AIModelRuntime

    rows: list[AIModelRuntime] = []
    for model_id in model_ids:
        if not listed(model_id, inference_provider):
            continue
        spec = get_model(model_id)
        if spec is not None and not is_chat_model(spec):
            # A typed-decision model is listed apart (``decision_rows``); an
            # embedding model is no model an agent runs on.
            continue
        usable, reason = availability(model_id, inference_provider)
        rows.append(
            AIModelRuntime(
                id=spec.id if spec is not None else model_id,
                name=spec.name if spec is not None else model_id,
                builtin_tools=tool_ids,
                required_env_vars=list(spec.required_env_vars) if spec else [],
                is_available=usable,
                unavailable_reason=reason,
            )
        )
    logger.debug(
        "%d of %d models can be used.",
        sum(1 for r in rows if r.is_available),
        len(rows),
    )
    return rows
