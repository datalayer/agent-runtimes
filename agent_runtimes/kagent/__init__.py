# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Kagent (https://kagent.dev): agent-runtimes as a Kagent BYO Harness.

- :mod:`.settings` — what ``agent-runtimes serve local: --target kagent`` is started
  with: the agentspec, and the model and MCP servers of Kagent's configuration.
- :mod:`.bridge` — the process Kagent talks to: A2A v1 over gRPC, readiness
  and Kagent's task store (kagent-core), each task forwarded to the
  agent-runtimes server beside it. It imports nothing of agent-runtimes and
  runs in its own environment, with kagent-core and a2a-sdk 1.x. In its
  Datalayer mode it forwards to a Datalayer runtime instead.
- :mod:`.datalayer` — that runtime, launched for the Agent and paused through
  the Datalayer client (``agent-runtimes Kagent launch-runtime`` and
  ``pause-runtime``, which the bridge runs).
"""
