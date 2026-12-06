# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A stored application spec (agent.app/v1) rewritten as an agent spec (agent/v1)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from agentspecs.agents import (
    agent_problems,
    dump_agent,
    get_agent,
    parse_agent,
    resolve_agent,
)

from agent_runtimes.migrations.agentspecs import (
    MigrationError,
    main,
    migrate_spec,
    migrate_text,
)

APP = {
    "schema": "agent.app/v1",
    "id": "support-desk-of-mine",
    "version": "0.0.4",
    "name": "Support desk",
    "kind": "chat",
    "description": "Answers questions on the handbook.",
    "agent": "data-analyst:0.0.1",
    "instructions": "Answer from the handbook only.",
    "connections": [
        {
            "server": "tavily:0.0.1",
            "access": "read",
            "as": "owner",
            "only": ["tavily_search"],
        },
        {"server": "github:0.0.1", "access": "read", "optional": True},
    ],
    "tools": [
        {
            "name": "lookup_order",
            "description": "Looks an order up.",
            "parameters": {"type": "object", "properties": {}},
            "does": ["read"],
        }
    ],
    "tests": {"ready_at": 0.9, "cases": [{"ask": "Hello?", "expect": "It greets."}]},
    "interface": {
        "welcome": "Hello!",
        "starters": [
            {"label": "Pricing", "message": "What does it cost?", "category": "Sales"},
            {"label": "Hello", "message": "Hello"},
        ],
        "voice": {"enabled": True},
        "profiles": [
            {
                "id": "a",
                "label": "A",
                "starters": [{"label": "Go", "message": "Go on"}],
            },
            {"id": "b", "label": "B"},
        ],
        "translations": {
            "fr": {
                "welcome": "Bonjour !",
                "starters": {"Pricing": {"label": "Tarifs", "message": "Combien ?"}},
            }
        },
        "accent": "sky",
    },
    "rules": [{"action": "Search", "applies_to": "read", "behaviour": "do_it"}],
}


def test_every_field_is_said_as_the_agent_says_it() -> None:
    migrated = migrate_spec(APP)
    assert migrated["schema"] == "agent/v1"
    assert migrated["id"] == "support-desk-of-mine" and migrated["version"] == "0.0.4"
    assert migrated["extends"] == "data-analyst:0.0.1"
    assert migrated["system_prompt_append"] == "Answer from the handbook only."
    assert migrated["mcp_servers"] == [
        "!replace",
        {
            "server": "tavily:0.0.1",
            "access": "read",
            "as": "owner",
            "only": ["tavily_search"],
        },
        {"server": "github:0.0.1", "access": "read"},
    ]
    assert migrated["optional"] == {"mcp_servers": ["github"]}
    assert migrated["code_tools"][0]["name"] == "lookup_order"
    assert migrated["evals"] == {
        "ready_at": 0.9,
        "cases": [{"ask": "Hello?", "expect": "It greets."}],
    }
    assert migrated["welcome_message"] == "Hello!"
    assert migrated["suggestions"] == [
        {"text": "What does it cost?", "summary": "Pricing", "category": "Sales"},
        {"text": "Hello"},
    ]
    assert migrated["voice"] == {"enabled": True}
    assert migrated["interface"]["profiles"][0]["suggestions"] == [
        {"text": "Go on", "summary": "Go"}
    ]
    assert migrated["interface"]["translations"]["fr"] == {
        "welcome_message": "Bonjour !",
        "suggestions": {"Pricing": {"summary": "Tarifs", "text": "Combien ?"}},
    }
    assert migrated["interface"]["accent"] == "sky"
    for gone in ("agent", "instructions", "connections", "tools", "tests"):
        assert gone not in migrated
    for gone in ("welcome", "starters", "voice"):
        assert gone not in migrated["interface"]
    # Its input untouched.
    assert APP["schema"] == "agent.app/v1" and "connections" in APP


def test_what_it_writes_is_an_agent_agentspecs_runs() -> None:
    agent = resolve_agent(parse_agent(migrate_spec(APP)))
    assert agent_problems(agent) == []
    # It reaches what it named, and nothing the agent it extends would bring.
    assert [connection.server for connection in agent.mcp_servers] == [
        "tavily:0.0.1",
        "github:0.0.1",
    ]
    assert agent.system_prompt.endswith("Answer from the handbook only.")


def test_an_agent_spec_is_given_back_as_it_is() -> None:
    once = migrate_spec(APP)
    assert migrate_spec(once) == once
    assert migrate_spec(once) is not once


def test_an_agent_spec_extending_a_former_id_extends_the_agent_it_is_now() -> None:
    stored = {
        "schema": "agent/v1",
        "id": "my-crawler",
        "name": "My crawler",
        "extends": "cog-crawler:0.0.9",
    }
    migrated = migrate_spec(stored)
    assert migrated["extends"] == "crawler:0.0.1" and migrated["id"] == "my-crawler"
    assert migrate_spec(migrated) == migrated
    # A stored copy under a former id is the agent's id now.
    assert migrate_spec({**stored, "id": "cog-crawler"})["id"] == "crawler"
    # Its engine is the new agent's.
    agent, crawler = (
        resolve_agent(parse_agent(migrated)),
        resolve_agent(get_agent("crawler")),
    )
    assert agent.runtime_engine == crawler.runtime_engine


def test_an_agent_spec_extending_an_unknown_id_is_refused() -> None:
    with pytest.raises(
        MigrationError, match="no agent 'nobody-ever'.*renamed_from_apps.json"
    ):
        migrate_spec(
            {
                "schema": "agent/v1",
                "id": "x",
                "name": "X",
                "extends": "nobody-ever:0.0.1",
            }
        )
    with pytest.raises(MigrationError, match="no agent 'nobody-ever'"):
        migrate_spec({**APP, "agent": "nobody-ever:0.0.1"})


def test_one_that_extends_nothing_says_its_own_system_prompt() -> None:
    alone = {key: value for key, value in APP.items() if key != "agent"}
    migrated = migrate_spec(alone)
    assert migrated["system_prompt"] == "Answer from the handbook only."
    assert "extends" not in migrated and migrated["mcp_servers"][0] == "!replace"


def test_one_that_named_no_connections_reaches_none_of_what_it_extends() -> None:
    bare = {key: value for key, value in APP.items() if key != "connections"}
    migrated = migrate_spec(bare)
    assert migrated["mcp_servers"] == ["!replace"]
    assert "optional" not in migrated
    agent = resolve_agent(parse_agent(migrated))
    assert agent_problems(agent) == []
    assert list(agent.mcp_servers) == []


def test_a_cogs_application_extends_its_agent_with_the_cogs_frames() -> None:
    migrated = migrate_spec(
        {**APP, "agent": "cog-crawler:0.0.1", "context": ["sales-pipeline:0.0.1"]}
    )
    assert migrated["extends"] == "crawler:0.0.1"
    assert migrated["context"] == ["web-research:0.0.1", "sales-pipeline:0.0.1"]


def test_the_shoppers_application_is_folded_into_the_shopper() -> None:
    migrated = migrate_spec({**APP, "id": "shopper", "agent": "shopper:0.0.1"})
    assert migrated == dump_agent(get_agent("shopper"))
    # Over another agent, it keeps its id: the agent's.
    assert (
        migrate_spec({**APP, "id": "shopper", "agent": "crawler:0.0.1"})["id"]
        == "shopper"
    )


def test_a_folded_application_is_its_agent_as_the_catalogue_says_it() -> None:
    migrated = migrate_spec(
        {**APP, "id": "change-detection", "agent": "change-detection:0.0.1"}
    )
    assert migrated == dump_agent(get_agent("change-detection"))


def test_a_team_and_an_unknown_spec_are_refused() -> None:
    with pytest.raises(MigrationError, match="team spec"):
        migrate_spec({**APP, "team": "buy-from-a-shop:0.0.1"})
    with pytest.raises(MigrationError, match="only agent.app/v1 is rewritten"):
        migrate_spec({"schema": "agent.scene/v1", "id": "x"})
    with pytest.raises(MigrationError, match="a mapping"):
        migrate_spec(["not", "a", "spec"])  # type: ignore[arg-type]


def test_the_text_keeps_its_format() -> None:
    as_yaml = yaml.safe_load(migrate_text(yaml.safe_dump(APP)))
    as_json = json.loads(migrate_text(json.dumps(APP), as_json=True))
    assert as_yaml == as_json == migrate_spec(APP)


def test_the_command_rewrites_files_in_place(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    spec = tmp_path / "app.yaml"
    spec.write_text(yaml.safe_dump(APP))
    broken = tmp_path / "team.json"
    broken.write_text(json.dumps({**APP, "team": "t"}))
    assert main(["--in-place", str(spec), str(broken)]) == 1
    assert yaml.safe_load(spec.read_text()) == migrate_spec(APP)
    assert "team spec" in capsys.readouterr().err
    assert main([str(spec)]) == 0
    assert yaml.safe_load(capsys.readouterr().out) == migrate_spec(APP)
