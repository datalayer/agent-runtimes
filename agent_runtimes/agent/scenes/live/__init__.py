# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Live stages: a scene's actors in one process, playing episodes continuously against mock worlds.

- `plan`: the scene read once into what the stage plays (`stage_plan_of`);
- `runner`: the actors on loopback A2A, the episode loop (`StageRunner`);
- `actions`: each skill call checked against its ``emits``, made, told (`ActionGate`);
- `worlds`: the mock AWS account, UCP sellers, ledger and datasets;
- `memory_space`: the main actor's documents, spreadsheets, notebooks and decks;
- `stream`: the live events and the ``/live/*`` routes (`LiveStream`);
- `spend`: the day's spend against the always-on limit (`SpendMeter`);
- `serve`: the stage served as a process.
"""
