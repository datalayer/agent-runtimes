# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""UI specs: a catalogue of their own, and what an agent spec names (`ui`)."""

from agent_runtimes.specs.ui import (
    UI_CATALOGUE,
    get_ui,
    list_ui,
)
from agent_runtimes.types import Agentspec


def test_the_catalogue_lists_every_plugin_with_its_implementation() -> None:
    # The A2UI renderer is two plugins since agentspecs 0.0.196: surfaces in the conversation, and views.
    assert {"a2ui-surface", "a2ui-view"} <= set(UI_CATALOGUE)
    for plugin in list_ui():
        assert plugin.name and plugin.implementation.module, plugin.id
    surface = get_ui("a2ui-surface")
    assert surface is not None and "a2ui" in surface.renderers
    assert get_ui("nope") is None


def test_an_agent_spec_names_its_ui_and_an_older_key_is_refused() -> None:
    import pytest
    from pydantic import ValidationError

    base = {"id": "x", "name": "X", "description": "x"}
    # A list of the UI plugins it brings, each by its id (and the renderer it is exposed through, when it is).
    spec = Agentspec.model_validate({**base, "ui": [{"plugin": "a2ui-surface", "renderer": "a2ui"}]})
    assert [choice.plugin for choice in spec.ui] == ["a2ui-surface"]
    assert spec.model_dump(by_alias=True)["ui"][0]["plugin"] == "a2ui-surface"
    # One plugin's name alone, as before, is refused: it is a list.
    with pytest.raises(ValidationError):
        Agentspec.model_validate({**base, "ui": "a2ui-surface"})
    # `ui_plugin` (and the UI extension before it) is `ui`: never read.
    for old in ("ui_plugin", "uiPlugin", "ui_extension", "uiExtension"):
        with pytest.raises(ValidationError, match="says `ui`"):
            Agentspec.model_validate({**base, old: "a2ui"})
