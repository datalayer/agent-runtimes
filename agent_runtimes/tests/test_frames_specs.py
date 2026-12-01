# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Frames: a catalogue generated from agentspecs.

A Frame is owned, scoped context that inherits, and arrives resolved: a
runtime reads a flat spec and keeps no inheritance logic. An agent names the
Frames it works under (`context`); the Cogs, agents equipped with Frames,
are gone: their dependents extend the agent each extended, with its Frames.
"""

import sys
from pathlib import Path

import pytest

from agent_runtimes.specs.agents import get_agent_spec
from agent_runtimes.specs.frames import FRAME_CATALOGUE, get_frame, list_frames
from agent_runtimes.types import FrameSpec

REPO = Path(__file__).resolve().parents[2]
CODEGEN = REPO / "scripts" / "codegen"
CLONE = REPO / "agentspecs" / "agentspecs"


def _ids(entries: list) -> list[str]:
    return [entry if isinstance(entry, str) else entry.id for entry in entries]


class TestTheFrameCatalogue:
    def test_it_lists_every_frame_owned_and_scoped(self) -> None:
        assert {
            "datalayer",
            "web-research",
            "sales-pipeline",
            "board-reporting",
            "customer-research",
        } <= set(FRAME_CATALOGUE)
        for frame in list_frames():
            assert isinstance(frame, FrameSpec)
            assert frame.owner and frame.scope and frame.rules

    def test_a_frame_is_found_by_id_and_by_versioned_reference(self) -> None:
        frame = FRAME_CATALOGUE["web-research"]
        assert get_frame("web-research") is frame
        assert get_frame("web-research:0.0.1") is frame
        assert get_frame("nope") is None

    def test_a_frame_arrives_with_what_it_inherits(self) -> None:
        company = FRAME_CATALOGUE["datalayer"]
        child = FRAME_CATALOGUE["web-research"]
        assert child.extends == "datalayer:0.0.1"
        assert child.lineage == ["datalayer"] and company.lineage == []
        assert child.rules[: len(company.rules)] == company.rules
        assert len(child.rules) > len(company.rules)
        assert set(company.terminology) < set(child.terminology)
        assert child.guards[0].id == "no-secrets"
        # Its own identity, owner and tags; not its parent's.
        assert child.owner != company.owner
        assert not set(company.tags) & set(child.tags)


class TestNoCogs:
    def test_a_former_cog_is_no_agent_and_its_dependents_extend_its_agent(self) -> None:
        from agentspecs.agents import renamed_ids

        cogs = renamed_ids()["cogs"]
        assert set(cogs) == {
            "cog-crawler",
            "cog-sales-pipeline-board-report",
            "cog-customer-interviewer",
        }
        for cog_id, became in cogs.items():
            assert get_agent_spec(cog_id) is None
            assert get_agent_spec(became["id"]) is not None
            for frame in became["frames"]:
                assert frame.split(":")[0] in FRAME_CATALOGUE


@pytest.mark.skipif(
    not (CLONE / "frames").is_dir(),
    reason="the agentspecs clone `make specs` checks out is not present",
)
class TestTheGenerators:
    """What `make specs` runs, against the clone it checked out."""

    @pytest.fixture(autouse=True)
    def _codegen_on_path(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.syspath_prepend(str(CODEGEN))
        kept = {
            name: module
            for name, module in sys.modules.items()
            if name == "agentspecs" or name.startswith("agentspecs.")
        }
        yield
        for name in [n for n in sys.modules if n.split(".")[0] == "agentspecs"]:
            del sys.modules[name]
        sys.modules.update(kept)

    def test_agentspecs_is_imported_from_the_clone_the_yaml_is_read_from(self) -> None:
        import agentspecs_clone

        frames = agentspecs_clone.import_from_clone(CLONE / "frames", "frames")
        assert CLONE.parent in Path(frames.__file__).resolve().parents

    def test_a_clone_without_frames_says_which_version_is_needed(
        self, tmp_path: Path
    ) -> None:
        import agentspecs_clone

        (tmp_path / "agentspecs" / "agents").mkdir(parents=True)
        with pytest.raises(SystemExit, match="agentspecs >= 0.0.12"):
            agentspecs_clone.import_from_clone(
                tmp_path / "agentspecs" / "frames", "frames"
            )

    def test_the_frames_generated_are_the_frames_committed(self) -> None:
        import generate_frames

        specs = generate_frames.load_frame_specs(CLONE / "frames")
        assert [spec["id"] for spec in specs] == sorted(FRAME_CATALOGUE)
        for spec in specs:
            committed = FRAME_CATALOGUE[spec["id"]]
            assert spec["rules"] == committed.rules
            assert spec["lineage"] == committed.lineage
        code = generate_frames.generate_typescript_code(specs)
        assert "export const WEB_RESEARCH_FRAME_0_0_1: FrameSpec = {" in code
        assert '"mcpServers": [' in code and "mcp_servers" not in code
