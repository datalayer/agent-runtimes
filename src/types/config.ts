/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

import { AgentLibrary } from './agents';
import { MCPServerConfig, ModelConfig } from './chat';
import type { Protocol } from './protocol';
import type { AgentValidationConfig } from './execution';
import { BuiltinTool } from './models';
import type { AgentSuggestion } from './agentspecs';
import type { AgentDecisions } from './decisions';

/**
 * Default agent configuration values.
 */
export const DEFAULT_AGENT_CONFIG: Required<
  Pick<
    AgentConfig,
    | 'name'
    | 'description'
    | 'model'
    | 'systemPrompt'
    | 'agentLibrary'
    | 'protocol'
  >
> = {
  name: 'ai-agent',
  description: 'AI Assistant',
  model: '',
  systemPrompt: 'You are a helpful AI assistant.',
  agentLibrary: 'pydantic-ai',
  protocol: 'vercel-ai',
};

/**
 * Configuration for creating an agent on a runtime.
 */
export interface AgentConfig {
  /** Agent name/ID (defaults to runtime pod name). */
  name?: string;
  /** Agent description. */
  description?: string;
  /** AI model to use. */
  model?: string;
  /** System prompt for the agent. */
  systemPrompt?: string;
  /** Agent library (defaults to `pydantic-ai`). */
  agentLibrary?: AgentLibrary;
  /** Transport protocol (defaults to `ag-ui`). */
  protocol?: Protocol;
  /** Optional agent spec ID for server-side spec-based creation. */
  agentSpecId?: string;
  /** Backend tool ids (agentspecs/backend-tools) to enable: they run on the runtime. */
  backendTools?: unknown[];
  /** Enable skills for this agent. */
  enableSkills?: boolean;
  /** Optional inference provider override (e.g. local, datalayer). */
  inferenceProvider?: string;
  /** Enable codemode if supported by the selected spec/runtime. */
  enableCodemode?: boolean;
  /** Optional sandbox variant (e.g. eval, jupyter, kaggle). */
  sandboxVariant?: string;
  /** Optional Jupyter sandbox URL for jupyter-backed sandbox mode. */
  jupyterSandbox?: string;
  /** Additional raw request fields merged into POST /api/v1/runtime-agents payload. */
  createPayload?: Record<string, unknown>;
}

/**
 * Remote configuration from server
 */
export interface RemoteConfig {
  /**
   * The models on offer — for an agent, its `model` and `model_additionals` —
   * each saying whether it can be used.
   */
  models: ModelConfig[];
  /**
   * Who decided which models can be used: ai-inference's own list, or the
   * runtime's configuration when it did not route through ai-inference or
   * ai-inference did not answer.
   */
  modelsSource?: 'ai-inference' | 'local';
  /** That decision in a sentence. */
  modelsNote?: string;
  /**
   * The typed-decision models ai-inference serves (Jev), apart from `models`:
   * a decision asks them, no agent runs on them, so they are never offered
   * as the agent's model.
   */
  decisionModels: ModelConfig[];
  /** What a typed-decision model is for, in a sentence. */
  decisionsNote: string;
  /**
   * The decisions of the agent the configuration was asked for: the decisions
   * spec its agentspec names and the model asked. Null or unsaid: its spec
   * names none, it does not decide, and nothing about decisions is offered.
   */
  agentDecisions?: AgentDecisions | null;
  defaultModel?: string;
  builtinTools: BuiltinTool[];
  mcpServers?: MCPServerConfig[];
  /**
   * What the server offers as openers.
   *
   * Either shape: a running agent may be older than the catalogue it was built
   * from, and a string is a suggestion with no marks.
   */
  suggestions?: (string | AgentSuggestion)[];
  welcomeMessage?: string;
  /**
   * What has been sent to this agent so far, oldest first — the runtime's
   * memory of it, for the composer's arrow keys to walk back through.
   */
  promptHistory?: string[];
}

/**
 * Configuration for connecting to an agent runtime.
 */
export interface AgentRuntimeConfig {
  /** URL of the agent runtime server */
  url: string;
  /** Optional agent ID to connect to */
  agentId?: string;
  /** Optional authentication token */
  authToken?: string;
  /** Optional protocol type (defaults handled by consumers) */
  protocol?: Protocol;
}

/**
 * Codemode configuration for an agent spec.
 */
export interface AgentCodemodeConfig {
  enabled?: boolean;
  token_reduction?: string;
  speedup?: string;
  [key: string]: string | number | boolean | undefined;
}

/**
 * Advanced configuration for an agent spec.
 */
export interface AgentAdvancedConfig {
  cost_limit?: string;
  time_limit?: string;
  max_iterations?: number;
  validation?: AgentValidationConfig | string;
  [key: string]: unknown;
}
