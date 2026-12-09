# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The flow generator writes Python literals from values, not from JSON text."""

import ast
import importlib.util
from pathlib import Path
from types import ModuleType

GENERATOR = (
    Path(__file__).resolve().parents[2] / "scripts" / "codegen" / "generate_flows.py"
)


def _generator() -> ModuleType:
    spec = importlib.util.spec_from_file_location("generate_flows", GENERATOR)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_prompt_keeps_its_words_and_a_list_its_booleans() -> None:
    value = {
        "prompt": "Return flag: true, never value: null or done: false",
        "overrides": [True, False, None],
        "nested": {"enabled": True, "note": None},
    }
    written = _generator()._py(value)
    assert ast.literal_eval(written) == value
    assert "Return flag: true, never value: null or done: false" in written


def test_the_generated_module_imports_with_every_flow() -> None:
    from agent_runtimes.specs.flows import FLOW_SPECS

    assert FLOW_SPECS
    assert all(spec.id == key for key, spec in FLOW_SPECS.items())
