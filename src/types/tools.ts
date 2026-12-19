/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Runtime binding metadata for a tool implementation.
 */
import type { UiChoice } from './agentspecs';
export interface BackendToolRuntimeSpec {
  /** Implementation language */
  language: 'python' | 'typescript';
  /** Module/package containing the implementation */
  package: string;
  /** Callable/function name in the package */
  method: string;
}

/**
 * Specification for a runtime tool.
 */
export interface BackendToolSpec {
  /**
   * The UI plugins it brings to the chat that uses it (agentspecs 0.0.196):
   * injected after the agent's own while it is in use (`agents/agentUiPlugins`).
   */
  ui?: UiChoice[];
  /** Unique tool identifier */
  id: string;
  /** Version */
  version?: string;
  /** Display name for the tool */
  name: string;
  /** Tool description */
  description: string;
  /** Tags for categorization */
  tags: string[];
  /** Whether the tool is enabled */
  enabled: boolean;
  /** Approval policy for this tool */
  approval: 'auto' | 'manual';
  /** Approval timeout duration (e.g. 0h5m0s, 2d6h, 1mo2d3h4m5s) */
  timeout?: string;
  /** Whether tool requires human approval before execution */
  requiresApproval?: boolean;
  /** Runtime binding metadata */
  runtime: BackendToolRuntimeSpec;
  /**
   * The accounts the person links in Settings that set it up, one of them
   * enough (`x`, `bluesky`; agentspecs 0.0.189): no secret is pasted for it.
   */
  linkedAccounts?: string[];
  /** The icon, `<package>:<name>` — `@datalayer/icons-react:odoo` (agentspecs.marks; see `SpecMark`) */
  icon?: string;
  /** Drawn where there is no icon */
  emoji?: string;
}

/**
 * Binds a backend tool to a frontend renderer.
 *
 * Lets an agent declare, in its spec, which backend tool results should be
 * rendered inline by the frontend, which renderer to use, and an optional CSS
 * file to load. Frontend examples read this instead of hardcoding the tool
 * name or CSS filename.
 */
export interface FrontendRenderToolSpec {
  /** Name of the backend tool whose result is rendered inline */
  tool: string;
  /** Renderer key the frontend maps to a component */
  renderer: string;
  /** Optional CSS filename the frontend loads for this renderer */
  css?: string;
}

/**
 * Specification for a frontend tool set.
 */
export interface FrontendToolSpec {
  /** Unique frontend tool identifier */
  id: string;
  /** Version */
  version?: string;
  /** Display name for the frontend tool */
  name: string;
  /** Frontend tool description */
  description: string;
  /** Tags for categorization */
  tags: string[];
  /** Whether the frontend tool is enabled */
  enabled: boolean;
  /**
   * Which tools of the underlying toolset this bundle grants: `'all'`, or an
   * explicit list of tool names.
   *
   * A list is how a specialist takes only what it needs — an agent that may
   * read and edit a notebook but must never delete from it.
   */
  toolset: string | string[];
  /**
   * The tools of the set that stream: called once,
   * each keeps pushing events the harness tells the model as turns it did
   * not ask for — an arena's `arena_watch`.
   */
  streams?: string[];
  /** The icon, `<package>:<name>` — `@datalayer/icons-react:odoo` (agentspecs.marks; see `SpecMark`) */
  icon?: string;
  /** Drawn where there is no icon */
  emoji?: string;
}

import type { ReactNode } from 'react';
import type { ToolAnnotations } from '@datalayer/reactor/tools';

export type { ToolAnnotations };

/**
 * Tool execution location
 * - 'frontend': Executes in browser (default if not specified)
 * - 'backend': Executes on server via inference provider
 */
export type ToolLocation = 'frontend' | 'backend';

/**
 * Tool parameter definition (CopilotKit-compatible format)
 */
export interface ToolParameter {
  name: string;
  type?:
    | 'string'
    | 'number'
    | 'boolean'
    | 'object'
    | 'object[]'
    | 'string[]'
    | 'number[]';
  description?: string;
  required?: boolean;
  attributes?: ToolParameter[];
  enum?: string[];
  default?: unknown;
}

/**
 * Tool call status for render props
 */
export type ToolRenderStatus =
  'inProgress' | 'executing' | 'complete' | 'failed';

/**
 * Props passed to tool render function
 */
export interface ToolRenderProps<
  TArgs = Record<string, unknown>,
  TResult = unknown,
> {
  /** Current execution status */
  status: ToolRenderStatus;

  /** Tool arguments from the LLM */
  args: TArgs;

  /** Result after execution (only when status is 'complete') */
  result?: TResult;

  /** Error message (only when status is 'failed') */
  error?: string;
}

/**
 * Props passed to renderAndWaitForResponse (HITL pattern)
 */
export interface ToolRenderAndWaitProps<
  TArgs = Record<string, unknown>,
  TResult = unknown,
> extends ToolRenderProps<TArgs, TResult> {
  /** Call this to respond with a result (for HITL approval) */
  respond: (result: TResult) => Promise<void>;
}

/**
 * One event a streaming frontend tool pushes: where it comes from, when, and
 * the state in words a model acts on beside the data.
 */
export interface ToolStreamEvent {
  /** What pushed it: the arena's id, `arena-pong`. */
  source: string;
  /** The source's own clock, when it has one: the arena's tick. */
  tick?: number;
  /** When it was pushed, as a time in milliseconds. */
  at: number;
  /** The state, in words a model acts on. */
  says: string;
  /** The state, as data. */
  state?: unknown;
}

/**
 * What the chat says of a frontend tool's call besides its arguments: the
 * conversation it is part of, by a key unique to the chat's workspace and
 * thread (`agents/pageTools/conversationScope`). Absent outside a workspace.
 */
export type FrontendToolCallContext = {
  conversation?: string;
};

/**
 * Frontend tool definition (compatible with CopilotKit useFrontendTool)
 */
export interface FrontendToolDefinition<
  TArgs = Record<string, unknown>,
  TResult = unknown,
> {
  /** Unique tool name */
  name: string;

  /** Description for the LLM */
  description: string;

  /**
   * Parameter definitions.
   * Accepts either CopilotKit-style ToolParameter[] or JSON Schema format.
   */
  parameters: ToolParameter[] | Record<string, unknown>;

  /**
   * Execution location
   * @default 'frontend'
   */
  location?: ToolLocation;

  /**
   * Handler function for frontend execution
   * Required when location is 'frontend' (default). The chat that runs it
   * may say which conversation the call is part of (`context`), for a tool
   * whose state is the conversation's (the page's document and notebook).
   */
  handler?: (
    args: TArgs,
    context?: FrontendToolCallContext,
  ) => Promise<TResult>;

  /**
   * Whether the tool streams: its call returns at once, *subscribed*, and
   * the page keeps pushing events through `subscribe` until the
   * subscription ends. The harness tells the model each event as a turn it
   * did not ask for (an arena says where the ball is rather than waiting to
   * be asked).
   */
  streams?: boolean;

  /**
   * For a streaming tool: start pushing events for a call, and return how
   * to stop. Required when `streams` is set.
   */
  subscribe?: (
    args: TArgs,
    push: (event: ToolStreamEvent) => void,
  ) => Promise<() => void> | (() => void);

  /**
   * What its card says in place of its arguments' summary, from what it
   * returned (`on analysis.ipynb`, the file a host's editor tool ran on);
   * `undefined` keeps the arguments' summary. Asked only once it returned.
   */
  summaryOf?: (args: TArgs, result: TResult) => string | undefined;

  /**
   * Optional render function for custom UI during execution
   */
  render?: (props: ToolRenderProps<TArgs, TResult>) => ReactNode;

  /**
   * Render function that waits for user response (HITL pattern)
   * Mutually exclusive with 'render'
   */
  renderAndWaitForResponse?: (
    props: ToolRenderAndWaitProps<TArgs, TResult>,
  ) => ReactNode;

  /**
   * What it says of its own effects, in WebMCP's words: `readOnlyHint`,
   * `untrustedContentHint`, `consequentialHint`. Hints for a caller, never
   * a protection of the handler.
   */
  annotations?: ToolAnnotations;

  /**
   * The JSON Schema of what its handler returns, for a caller that reads
   * one (WebMCP's `outputSchema`). Left out, any JSON value is announced.
   */
  outputSchema?: Record<string, unknown>;

  /**
   * A person must approve each call: the definition's
   * `config.requiresConfirmation` (`@datalayer/reactor/tools`), as a host
   * that confirms reads it. Such a tool, like one that waits for a person
   * (`renderAndWaitForResponse`), is never registered with WebMCP,
   * whatever `webmcp` says: a browser's agent has nobody to ask.
   */
  requiresApproval?: boolean;

  /**
   * Whether a browser's agent may call it too, through WebMCP, while the
   * page is open, with this same `handler`: `true` registers it, `false`
   * never does, and left out it follows the chat's default (`webmcp` on
   * the chat, else on the reactor platform; see `tools/webmcp`). A
   * consequential tool is registered only when it says `true` itself.
   */
  webmcp?: boolean;
}

/**
 * Backend tool definition (tool runs on server)
 */
export interface BackendToolDefinition {
  /** Unique tool name */
  name: string;

  /** Description for the LLM */
  description: string;

  /** Parameter definitions */
  parameters: ToolParameter[];

  /** Must be 'backend' */
  location: 'backend';

  /**
   * Optional render function for custom UI during execution
   */
  render?: (props: ToolRenderProps) => ReactNode;
}

/**
 * Union type for all tool definitions
 */
export type ToolDefinition = FrontendToolDefinition | BackendToolDefinition;

/**
 * Tool execution result
 */
export interface ToolExecutionResult<T = unknown> {
  /** Tool call ID from the original request */
  toolCallId?: string;
  success: boolean;
  result?: T;
  error?: string;
  executionTime?: number;
}

/**
 * Tool call request (from LLM)
 */
export interface ToolCallRequest {
  toolCallId: string;
  toolName: string;
  args: Record<string, unknown>;
  /**
   * Whether `args` is the complete argument set.
   *
   * Protocols that stream arguments (AG-UI) emit a first tool-call with
   * `{}` and the real args later — those mark `false`, and execution waits.
   * Protocols whose tool-call event is terminal (Vercel) mark `true`: an
   * empty `args` there means the model chose to pass nothing, which is
   * legal for a tool whose parameters are all optional — waiting on more
   * would wait forever. Absent, the executor falls back to heuristics.
   */
  argsComplete?: boolean;
}

/**
 * Tool registry entry (internal)
 */
export interface ToolRegistryEntry {
  definition: ToolDefinition;
  registeredAt: Date;
}

/**
 * Type guard to check if tool is frontend tool
 */
export function isFrontendTool(
  tool: ToolDefinition,
): tool is FrontendToolDefinition {
  return tool.location !== 'backend';
}

/**
 * Type guard to check if tool is backend tool
 */
export function isBackendTool(
  tool: ToolDefinition,
): tool is BackendToolDefinition {
  return tool.location === 'backend';
}

/**
 * Type guard to check if tool has HITL render
 */
export function hasHitlRender(
  tool: ToolDefinition,
): tool is FrontendToolDefinition & {
  renderAndWaitForResponse: NonNullable<
    FrontendToolDefinition['renderAndWaitForResponse']
  >;
} {
  return (
    'renderAndWaitForResponse' in tool &&
    tool.renderAndWaitForResponse !== undefined
  );
}
