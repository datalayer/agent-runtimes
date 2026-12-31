# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`agent runtimes resume <uid> --wait` while the runtime moves to a new pod.

A resume runs the runtime on a new pod, under a uid of its own. For a moment
Runtimes answers no runtime under the uid asked: the wait reads again, and
says the uid it runs as once it runs.
"""

from __future__ import annotations

from typing import Any, Dict

import pytest
from typer.testing import CliRunner

from agent_runtimes.commands import runtimes as command
from agent_runtimes.tests.test_runtimes_command import (  # noqa: F401 - fixtures
    PAUSED,
    FakeRuntimes,
    fakes,
)

runner = CliRunner()
NOW = "01madck0t7waygz54vnz9w9y8s"
NOT_THERE = {
    "success": False,
    "message": f"Failed to get runtime: HTTP 404 - No runtime {PAUSED.lower()}",
}


class Moving(FakeRuntimes):
    """Runtimes whose next reads of a uid answer no runtime, then the record."""

    def __init__(self, records: Dict[str, Dict[str, Any]], missing: int) -> None:
        super().__init__(records)
        self.missing = missing
        self.reads = 0

    def get(self, uid: str) -> Dict[str, Any]:
        self.reads += 1
        if self.missing:
            self.missing -= 1
            return dict(NOT_THERE)
        return super().get(uid)


def _moving(fakes: Dict[str, Any], missing: int) -> Moving:  # noqa: F811
    moving = Moving(fakes["runtimes"].records, missing)
    fakes["datalayer"].runtimes = moving
    return moving


def test_a_resume_waits_through_the_moment_no_runtime_answers_its_uid(
    fakes: Dict[str, Any],  # noqa: F811
) -> None:
    runtimes = _moving(fakes, missing=2)
    runtimes.will(PAUSED, {"phase": "running", "uid": NOW, "runtime_name": NOW})
    result = runner.invoke(command.app, ["resume", PAUSED, "--wait"])
    assert result.exit_code == 0, result.output
    assert "No runtime" not in result.output
    said = result.stdout.strip()
    assert said.startswith(f"Runtime {PAUSED} is running, as runtime {NOW}: ")
    # Two reads that found no runtime, then the one that found it running.
    assert runtimes.reads == 3


def test_a_resume_nobody_can_read_says_so_once_its_time_is_over(
    fakes: Dict[str, Any],  # noqa: F811
) -> None:
    _moving(fakes, missing=10**6)
    result = runner.invoke(command.app, ["resume", PAUSED, "--wait", "--timeout", "0"])
    assert result.exit_code == 1
    assert "Runtimes answers no runtime under that uid" in result.output
    assert "`agent runtimes ls` lists it under the uid it runs as now" in (
        result.output
    )


def test_a_read_of_no_runtime_is_a_refusal_when_nothing_was_asked_of_it(
    fakes: Dict[str, Any],  # noqa: F811
) -> None:
    _moving(fakes, missing=1)
    with pytest.raises(command.RuntimeNotThere, match="HTTP 404"):
        command.wait_for_phase(fakes["datalayer"], PAUSED, "running", timeout=5)
