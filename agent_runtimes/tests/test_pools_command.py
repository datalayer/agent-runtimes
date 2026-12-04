# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`pools ls`: the pools, then the runtimes assigned from them, the agents kept always on first."""

from rich.console import Console

from agent_runtimes.commands.pools import (
    anonymous_shared_rows,
    assigned_table,
    warnings_of,
)

ROWS = [
    {
        "runtime_uid": "01ondemand",
        "given_name": "a-notebook",
        "agent_spec_id": "",
        "kind": "sandbox",
        "started_at": "900",
    },
    {
        "runtime_uid": "01always",
        "agent_spec_id": "disaster-assessment",
        "kind": "agent",
        "started_at": "400",
        "deployment": {
            "slug": "disaster-assessment-stage",
            "always_on": True,
            "limit": 1200.0,
            "spent_today": 1394.67,
            "record": {"state": "running", "why": "Its sessions were not given back."},
        },
    },
]


def _text(table) -> str:
    console = Console(width=200, record=True)
    console.print(table)
    return console.export_text()


def test_the_assigned_runtimes_are_said_the_always_on_first() -> None:
    text = _text(assigned_table(ROWS, now=1000.0))
    assert "Assigned runtimes (2, 1 always on)" in text
    assert text.index("disaster-assessment-stage") < text.index("a-notebook")
    # Always on is an attribute with a column of its own, never a kind: the
    # kind of an agent's runtime is agent, always on or not.
    assert "always-on" not in text
    header, always, on_demand = (
        next(line for line in text.splitlines() if word in line)
        for word in ("Deployment", "disaster-assessment-stage", "a-notebook")
    )

    def cells(line: str) -> list[str]:
        return [cell.strip() for cell in line.strip("│┃ ").replace("┃", "│").split("│")]

    assert cells(header)[2:5] == ["Kind", "Always on", "Anonymous shared"]
    assert cells(always)[2:5] == ["agent", "yes", ""]
    assert cells(on_demand)[2:5] == ["sandbox", "", ""]
    assert "1,395 / 1,200" in text  # spent today against its limit
    assert "10m" in text and "1m" in text  # up since


def test_a_record_s_warning_is_marked_and_said_under_the_table() -> None:
    assert "running ⚠" in _text(assigned_table(ROWS, now=1000.0))
    assert warnings_of(ROWS) == [
        "[yellow]⚠ disaster-assessment-stage[/yellow]: Its sessions were not given back."
    ]


def test_the_anonymous_shared_runtimes_are_rows_like_the_others_with_both_attributes() -> (
    None
):
    shared = anonymous_shared_rows(
        {
            "anonymous_shared_runtimes": [
                {
                    "name": "anonymous-shared-0",
                    "display_name": "Demos 1",
                    "runtime_uid": "01shared",
                    "phase": "running",
                    "since": 700.0,
                }
            ]
        }
    )
    text = _text(assigned_table([*ROWS, *shared], now=1000.0))
    assert "Assigned runtimes (3, 2 always on)" in text
    line = next(line for line in text.splitlines() if "Demos 1" in line)
    cells = [cell.strip() for cell in line.strip("│┃ ").split("│")]
    assert cells[2:6] == ["agent", "yes", "yes", "running"]
    assert "01shared" in line and "anonymous-shared-0" not in text
    assert anonymous_shared_rows({"runtimes": []}) == []
