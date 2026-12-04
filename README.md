<!--
  ~ Copyright (c) 2025-2026 Datalayer, Inc.
  ~
  ~ BSD 3-Clause License
-->

[![Datalayer](https://images.datalayer.io/legacy/datalayer-25.svg)](https://datalayer.ai)

[![Become a Sponsor](https://img.shields.io/static/v1?label=Become%20a%20Sponsor&message=%E2%9D%A4&logo=GitHub&style=flat&color=1ABC9C)](https://github.com/sponsors/datalayer)

# 🤖 🚀 Agent Runtimes

[![Github Actions Status](https://github.com/datalayer/agent-runtimes/actions/workflows/build.yaml/badge.svg)](https://github.com/datalayer/agent-runtimes/actions/workflows/build.yaml)
[![PyPI - Version](https://img.shields.io/pypi/v/agent-runtimes)](https://pypi.org/project/agent-runtimes)

**Agent Runtimes** runs AI agents and serves them over the protocols the agent world speaks. It is a Python server that hosts agents built from [agentspecs](https://agentspecs.datalayer.tech) (Pydantic AI by default), with their MCP tools, skills, code sandbox and guardrails. It is also a set of React components (chat, floating assistant, the Agent workspace) and a terminal, `agent`. It drives coding agents such as Claude Code as harnesses, behind the Shield. It runs on your machine with your own model keys, or on [Datalayer](https://datalayer.ai) runtimes.

![The examples gallery: a card for each example, by protocol, chat component, agent and tool](https://images.datalayer.io/products/agent-runtimes/agent-runtimes-examples-1.png)

## Install

```bash
pip install agent-runtimes              # Python 3.11 or later: the server and the `agent` CLI
npm install @datalayer/agent-runtimes   # the React components
```

## Quickstart

```bash
export ANTHROPIC_API_KEY=...              # or OPENAI_API_KEY, or AWS Bedrock credentials
agent --local -a conversationalist               # a local server with the conversationalist agent, and a chat in the terminal
agent sessions ls                         # your sessions, each by its address <agent>:<session>
agent --resume <agent>:<session>          # go on with one of them
agent-runtimes serve local: --port 8765   # the server alone, for the web components

# From a checkout, the examples gallery:
npm install && pip install -e .
make examples                             # the local server on :8765 and the gallery on :3000
```

## Documentation

Everything else is on the documentation site, **[agent-runtimes.datalayer.tech](https://agent-runtimes.datalayer.tech)**:

- [Features](https://agent-runtimes.datalayer.tech/features/): what the runtime does, area by area.
- [Agents](https://agent-runtimes.datalayer.tech/agents/): an agent spec or a Python `app.py` run, deployed at its address and embedded in a page; [the examples](https://agent-runtimes.datalayer.tech/agents/examples).
- [Sessions](https://agent-runtimes.datalayer.tech/sessions/): several sessions on one agent, local or on Datalayer, resumed, forked, exported and imported.
- [Harnesses](https://agent-runtimes.datalayer.tech/harnesses/) and [the Shield](https://agent-runtimes.datalayer.tech/shield/): Claude Code, Codex, OpenCode and pi over ACP, inside the boundary, the rules, the audit and the trace.
- [Protocols](https://agent-runtimes.datalayer.tech/protocols/): AG-UI, the Vercel AI SDK, ACP, A2A, A2UI, MCP-UI, MCP and the agent protocols.
- [Programmatic Tools](https://agent-runtimes.datalayer.tech/programmatic-tools/): MCP servers, skills, the code sandbox and Codemode.
- [Identity](https://agent-runtimes.datalayer.tech/identity/) and [Hooks](https://agent-runtimes.datalayer.tech/hooks/): guardrails, tool approvals, budgets, monitoring and OpenTelemetry.
- [Chat](https://agent-runtimes.datalayer.tech/chat/): the React chat components, the floating assistant, voice and presence.
- [Subagents](https://agent-runtimes.datalayer.tech/subagents/), [Scenes](https://agent-runtimes.datalayer.tech/scenes/) and [Agent Nodes](https://agent-runtimes.datalayer.tech/agent-nodes/).
- [CLI](https://agent-runtimes.datalayer.tech/cli/), [endpoints](https://agent-runtimes.datalayer.tech/endpoints/), [agentspecs](https://agent-runtimes.datalayer.tech/agentspecs/), [integrations](https://agent-runtimes.datalayer.tech/integrations/) and [plugins](https://agent-runtimes.datalayer.tech/plugins/).

## License

[BSD 3-Clause](LICENSE).
