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


# --- a launch's spec as written: the Operator's definition of an agent ---------------

#: What the runtime reads from a launch's spec, compared as the made agent holds it.
_READ = ("name", "goal", "system_prompt", "model", "triggers")


def _asked(spec) -> list[tuple[str, str]]:
    """Return its suggestions as a person sees them (a file may say more: their category)."""
    return [(one.summary, one.text) for one in spec.suggestions]


def test_a_catalogue_agent_as_written_is_its_library_spec() -> None:
    """Every catalogue agent, sent as its file writes it (`agent --cloud --spec`,
    an Operator-declared agent), is made as the library's: its directives of
    composition (`!replace` first in its suggestions) resolved, never refused."""
    from agentspecs.agents import load_raw_agents

    from agent_runtimes.specs.agents import AGENTSPECS

    written = load_raw_agents()
    compared = 0
    for spec_id in sorted(set(AGENTSPECS) & set(written)):
        library = get_agent_spec(spec_id)
        made = launch_over_library(library, written[spec_id])
        for field in _READ:
            assert getattr(made, field) == getattr(library, field), (spec_id, field)
        assert _asked(made) == _asked(library), spec_id
        compared += 1
    assert compared > 100


def test_the_demo_s_replaced_suggestions_are_its_own() -> None:
    from agentspecs.agents import load_raw_agents

    written = load_raw_agents()["data-analyst-demo"]
    assert written["suggestions"][0] == "!replace"
    library = get_agent_spec("data-analyst-demo")
    made = launch_over_library(library, written)
    assert _asked(made) == _asked(library)
    assert all(not isinstance(one, str) for one in made.suggestions)


def test_an_edit_of_a_document_as_written_wins() -> None:
    from agentspecs.agents import load_raw_agents

    written = {**load_raw_agents()["data-analyst-demo"], "goal": "Edited goal"}
    library = get_agent_spec("data-analyst-demo")
    made = launch_over_library(library, written)
    assert made.goal == "Edited goal"
    assert _asked(made) == _asked(library)


def test_a_field_said_as_the_library_says_it_is_not_said(library) -> None:
    said = library.model_dump(mode="json", by_alias=False)
    launch = {key: said[key] for key in ("name", "model", "suggestions") if said[key]}
    assert launch_over_library(library, launch) is library


def test_a_document_that_does_not_resolve_is_refused(library) -> None:
    with pytest.raises(HTTPException) as refused:
        launch_over_library(
            library,
            {
                "schema": "agent/v1",
                "id": "one-shot-task",
                "extends": "no-such-agent:0.0.1",
                "suggestions": ["!replace", {"summary": "S", "text": "T"}],
            },
        )
    assert refused.value.status_code == 422
    assert "does not resolve" in str(refused.value.detail)


def test_a_saved_version_of_a_library_agent_says_its_own_prompt() -> None:
    """A saved agent whose id is the library's (`pharmacy-accounting`) comes as
    `agentspec`, written over what it extends: its own prompt and welcome are
    what it runs with, never the library's of the same id.
    """
    from agent_runtimes.routes.agents import launch_spec_flat

    library = get_agent_spec("pharmacy-accounting")
    assert library is not None
    saved = {
        "schema": "agent/v1",
        "id": "pharmacy-accounting",
        "version": "0.0.1",
        "name": "Pharmacy Accounting Agent",
        "extends": "shared-accounting:0.0.1",
        "system_prompt_append": "Answer every question in English alone.",
        "welcome_message": "Hello.",
    }
    made = launch_over_library(library, launch_spec_flat(saved))
    assert made.system_prompt.rstrip().endswith(
        "Answer every question in English alone."
    )
    assert made.system_prompt != library.system_prompt
    assert made.welcome_message == "Hello."
