# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Stages played from Python: a benchmark played case by case, its people in their own names.

- `agent_runtimes.agent.stages.desks`: where the agent a benchmark tests
  plays — on this machine, its calls decided by agent-shield's tool rules
  (`LocalDesk`), or on Datalayer in sessions of the agent on its runtime,
  each person with their own token (`CloudDesk`) — and the token each
  person plays with;
- `agent_runtimes.agent.stages.benchmark`: the cases played in order, each
  turn judged, a verdict per case and for the Stage.

`agent stages` (`agent_runtimes.commands.stages`) is the command.
"""
