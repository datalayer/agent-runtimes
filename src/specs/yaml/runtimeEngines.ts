/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/*
 * This file is AUTO-GENERATED from YAML specifications.
 * DO NOT EDIT MANUALLY - run 'make specs' to regenerate.
 */

/** The runtime-engines of the catalogue, each id to the YAML of its file. */
const SPECS: Record<string, string> = {
  agentcore:
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\n# Runtime Engine Specification: AWS AgentCore\n#\n# What runs and hosts an agent (`runtime_engine`, on the line after\n# `harness` in an agent spec). `agents/clouder.yaml` runs on it.\n\nid: agentcore\nversion: 0.0.1\nname: AWS AgentCore\ndescription: >-\n  Amazon Bedrock AgentCore Runtime in the AWS account of the organization that launches the agent, the agent-runtimes image serving the spec (`agent-runtimes serve --target agentcore`); AgentCore starts it on each invocation, billed to that account.\ndocs_url: "https://aws.amazon.com/bedrock/agentcore/"\n# Where it is offered ("Where it runs"), the default first.\nposition: 3\n# It serves the agent through the agent-runtimes server.\nharnesses: [pydantic-ai]\n# Whether an agent may run on it today.\nenabled: true\n',
  datalayer:
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\n# Runtime Engine Specification: Datalayer\n#\n# What runs and hosts an agent (`runtime_engine`, on the line after\n# `harness` in an agent spec). The default: an agent built in code that names\n# no engine runs here.\n\nid: datalayer\nversion: 0.0.1\nname: Datalayer\ndescription: >-\n  A Datalayer agent runtime, launched from the platform\'s pools or on your own machine, metered in credits and known by its uid.\ndocs_url: "https://datalayer.ai/docs/agents/runtimes-engines"\n# Where it is offered ("Where it runs"), the default first.\nposition: 1\n# The harnesses it runs; null: any.\nharnesses: null\n# Whether an agent may run on it today.\nenabled: true\n',
  kagent:
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\n# Runtime Engine Specification: Kagent\n#\n# What runs and hosts an agent (`runtime_engine`, on the line after\n# `harness` in an agent spec). `agents/kagent-chat.yaml` runs on it, and\n# agent-runtimes\' `deploy/kagent` holds the three objects it needs.\n\nid: kagent\nversion: 0.0.1\nname: Kagent\ndescription: >-\n  Kagent, a Kubernetes control plane for agents. The agent is a Kagent Agent (an AgentTemplate and a Harness running `agent-runtimes serve --target kagent` behind the Kagent bridge), reached through Kagent\'s A2A gateway at /agents/{namespace}/{name}; each conversation is a session actor of Agent Substrate, suspended when idle and resumed on the next message.\ndocs_url: "https://kagent.dev"\n# Where it is offered ("Where it runs"), the default first.\nposition: 2\n# It serves the agent through the agent-runtimes server.\nharnesses: [pydantic-ai]\n# Whether an agent may run on it today.\nenabled: true\n',
};

export default SPECS;
