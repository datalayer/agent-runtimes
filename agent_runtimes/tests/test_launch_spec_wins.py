# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A launch's own spec wins over the library's for what the runtime reads from a spec."""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from agent_runtimes.routes.agents import _extract_trigger_config, launch_over_library
from agent_runtimes.specs.agents import get_agent_spec


@pytest.fixture
def library():
    return get_agent_spec("one-shot-task")


def test_no_launch_spec_is_the_library_s(library) -> None:
    assert launch_over_library(library, None) is library
    assert launch_over_library(library, {}) is library
    assert launch_over_library(library, {"evals": []}) is library


def test_the_launch_s_edits_win_as_new_agent_sends_them(library) -> None:
    launch = {
        **library.model_dump(by_alias=True, exclude_none=True),
        "systemPrompt": "Edited goal",
        "goal": "Edited goal",
        "triggers": [
            {"type": "once", "at": "launch", "prompt": "Reply with the word fired."}
        ],
        # What New Agent sends in its own form is not read here, never refused for it.
        "evals": [],
        "codemode": {"enabled": True},
        "output": {"formats": ["markdown"]},
    }
    made = launch_over_library(library, launch)
    assert made.system_prompt == "Edited goal" and made.goal == "Edited goal"
    assert (
        _extract_trigger_config(made, "once")["prompt"] == "Reply with the word fired."
    )
    # What it reaches stays the library's, which its secrets were declared for.
    assert made.skills == library.skills and made.id == library.id


def test_snake_case_is_read_as_well(library) -> None:
    made = launch_over_library(library, {"system_prompt": "S", "welcome_message": "W"})
    assert made.system_prompt == "S" and made.welcome_message == "W"


def test_a_field_said_in_a_form_a_spec_does_not_take_is_refused(library) -> None:
    with pytest.raises(HTTPException) as refused:
        launch_over_library(library, {"triggers": "once"})
    assert refused.value.status_code == 422 and "triggers" in str(refused.value.detail)
