# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An agent's model settings, read off its spec, the model's output capacity when it says none.

The disaster-assessment rehearsal of 29 November 2026 ended as *Model token limit (provider
default) exceeded before any response was generated*: the spec's ``max_tokens`` never reached
the model, and Bedrock's own default cut a long-thinking answer before it began.
"""

from pathlib import Path

from agent_runtimes.capabilities import model_settings_from

ROUTES = Path(__file__).resolve().parents[1] / "routes" / "agents.py"


def test_the_spec_says_its_max_tokens_and_temperature():
    assert model_settings_from({"max_tokens": 16384, "temperature": 0.5}, "bedrock:us.anthropic.claude-sonnet-5-5") == {
        "max_tokens": 16384,
        "temperature": 0.5,
    }


def test_unsaid_the_models_own_output_capacity_is_asked_never_the_providers_default():
    assert model_settings_from(None, "bedrock:us.anthropic.claude-sonnet-5-5") == {"max_tokens": 64000}
    assert model_settings_from({"temperature": 0}, "alibaba:qwen-max") == {"max_tokens": 32768, "temperature": 0.0}


def test_nothing_is_set_for_a_model_nobody_knows_and_a_spec_that_says_nothing():
    assert model_settings_from(None, None) is None
    assert model_settings_from({}, "nobody:nothing") is None


def test_the_agent_is_made_with_them():
    source = ROUTES.read_text()
    assert 'agent_kwargs["model_settings"] = model_settings' in source
    assert "model_settings_from(" in source
