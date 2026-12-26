/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A tool provided by an MCP server.
 */
import type { UiChoice } from './agentspecs';
import type { InstallSpec } from './skills';
export interface MCPServerTool {
  /** Tool name/identifier */
  name: string;
  /** Tool description */
  description: string;
  /** Whether the tool is enabled */
  enabled: boolean;
  /** JSON schema for tool input parameters */
  inputSchema?: Record<string, unknown>;
}

/**
 * How a remote MCP server's bearer is minted for the run.
 */
export interface MCPServerAuth {
  /** Who mints it: an Amazon Bedrock AgentCore Gateway's inbound authorizer trusts the identity */
  kind: 'agentcore-gateway';
  /** The identity of the identities catalogue the server trusts, by id */
  identity: string;
}

/**
 * Configuration for an MCP server.
 */
export interface MCPServer {
  /**
   * The UI plugins it brings to the chat that uses it (agentspecs 0.0.196):
   * injected after the agent's own while it is in use (`agents/agentUiPlugins`).
   */
  ui?: UiChoice[];
  /** Unique server identifier */
  id: string;
  /** Version */
  version?: string;
  /** Display name for the server */
  name: string;
  /** Server description */
  description?: string;
  /** Server URL (for HTTP-based servers) */
  url: string;
  /** Whether the server is enabled */
  enabled: boolean;
  /** List of available tools */
  tools: MCPServerTool[];
  /** Command to run a local MCP server (e.g., 'npx', 'uvx'); a remote one names none and is reached at `url` */
  command?: string;
  /** Command arguments for the MCP server */
  args: string[];
  /** The headers a remote server is sent with every request, `${VAR}` expanded as it starts: the bearer among them */
  headers?: Record<string, string>;
  /** A bearer minted for the run instead of one in `headers`: an AgentCore Gateway trusting the identity named */
  auth?: MCPServerAuth;
  /** Whether the server is available (based on tool discovery) */
  isAvailable: boolean;
  /** Transport type: 'stdio', 'http', or 'streamable-http' — a remote server reached at `url` with its `headers` when it has no `command`, a command run as a local HTTP process at `url` when it has one */
  transport: 'stdio' | 'http' | 'streamable-http';
  /** Environment variables required by this server (e.g., API keys) */
  requiredEnvVars?: string[];
  /** The icon, `<package>:<name>` — `@datalayer/icons-react:odoo` (agentspecs.marks; see `SpecMark`) */
  icon?: string;
  /** Drawn where there is no icon */
  emoji?: string;
  /** Tags for categorization */
  tags?: string[];
  /**
   * Whether an agent's owner may lend an `as: user` connection to it
   * (`lent: true`). Said only when it is.
   */
  lendable?: boolean;
  /** The environment the server's process is given, `${VAR}` expanded as it starts */
  env?: Record<string, string>;
  /** The variables the code its tools write reads in the code sandbox, never the server (a download's script) */
  sandboxEnvVars?: string[];
  /** The variables the runtime is given when the account has them, never required (LinkedIn's `LINKEDIN_LI_AT`, the person's session pasted in Settings › LinkedIn) */
  optionalEnvVars?: string[];
  /** Where to read about it */
  documentationUrl?: string;
  /** Where to sign up for the service behind it */
  signupUrl?: string;
  /** Where to make the key or token it needs */
  apiKeyUrl?: string;
  /** How it is set up, in a sentence: which key, where it goes */
  setup?: string;
  /** How it is installed where an agent runs it */
  install?: InstallSpec;
  /** What each tool does to the world (agentspecs.actions): its class by tool name, when it was checked, and a note */
  actions?: MCPServerActions;
}

/** What an MCP server's tools do to the world, as its spec classes them. */
export interface MCPServerActions {
  /** The day the classes were read off the running server; none when they were not yet */
  checked?: string;
  note?: string;
  /** Each tool's class: `read`, `write`, `send`, `pay`, …; a tool not named is unknown, the most restricted */
  tools: Record<string, string>;
}

/**
 * MCP server tool configuration for an agent spec.
 */
export interface AgentMCPServerToolConfig {
  server?: string;
  tool?: string;
  enabled?: boolean;
  approval_required?: boolean;
  [key: string]: unknown;
}

/**
 * Lightweight MCP server tool shape used by MCP management views.
 */
export interface MCPServerManagerTool {
  name: string;
  description?: string;
}

/**
 * Aggregate status of all MCP servers.
 */
export type McpAggregateStatus =
  'none' | 'not_started' | 'starting' | 'failed' | 'started';

/**
 * Per-server status entry returned by the MCP toolsets-status endpoint.
 */
export interface McpServerStatus {
  id: string;
  status: 'none' | 'not_started' | 'starting' | 'failed' | 'started';
  error?: string;
  /** Why it failed, in a sentence a page shows: "tavily could not start: the runtime cannot reach registry.npmjs.org." */
  reason?: string | null;
  tools_count?: number;
  tools?: Array<{ name: string; description?: string; enabled?: boolean }>;
}

/**
 * Full response from `/api/v1/configure/mcp-toolsets-status`.
 */
export interface McpToolsetsStatusResponse {
  /** The agent asked about (`?agent_id=`), and whether it answers with its model now. */
  agent_id?: string;
  agent_ready?: boolean;
  initialized: boolean;
  ready_count: number;
  failed_count: number;
  ready_servers: string[];
  failed_servers: Record<string, string>;
  servers: McpServerStatus[];
  enabled_tools_by_server?: Record<string, string[]>;
  enabled_tools_count?: number;
  approved_tools_by_server?: Record<string, string[]>;
  /**
   * The tools that run without asking unless the person turns approval on:
   * those the catalogue classes read only, on a server it vouches for.
   */
  read_only_tools_by_server?: Record<string, string[]>;
}

import { defaultIndicatorColors } from '@datalayer/primer-addons/lib/theme';

/**
 * Primer-addon indicator colours for each aggregate MCP status.
 * Uses the shared indicator palette so colours stay consistent
 * across themes and components.
 */
export const MCP_STATUS_COLORS: Record<McpAggregateStatus, string> = {
  none: defaultIndicatorColors.neutral,
  not_started: defaultIndicatorColors.muted,
  starting: defaultIndicatorColors.warning,
  failed: defaultIndicatorColors.danger,
  started: defaultIndicatorColors.success,
};

/**
 * Human-readable labels for each aggregate MCP status.
 */
export const MCP_STATUS_LABELS: Record<McpAggregateStatus, string> = {
  none: 'No MCP servers',
  not_started: 'MCP servers not started',
  starting: 'MCP servers starting\u2026',
  failed: 'MCP server error',
  started: 'MCP servers ready',
};

/**
 * MCP server shape used by MCP management views and /available endpoint payloads.
 */
export interface MCPServerManager {
  id: string;
  name: string;
  description?: string;
  url?: string;
  enabled: boolean;
  tools: MCPServerManagerTool[];
  command?: string;
  args?: string[];
  requiredEnvVars?: string[];
  isAvailable?: boolean;
  transport?: string;
  /** True if this server is from mcp.json config (not in catalog) */
  isConfig?: boolean;
  /** True if this server is currently running */
  isRunning?: boolean;
}
