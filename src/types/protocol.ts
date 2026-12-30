/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Protocol adapter types for chat component.
 * Supports AG-UI (SSE), A2A (SSE), ACP (WebSocket), MCP-UI.
 *
 * @module types/protocol
 */

import { AgentCard } from './a2a';
import type { ChatMessage } from './messages';
import type {
  ToolDefinition,
  ToolCallRequest,
  ToolExecutionResult,
} from './tools';

/**
 * Supported protocol (communication protocols with agent backends).
 *
 * `browser-vercel-ai` is the odd one: there is no backend and no wire. It runs
 * the loop in the page with the Vercel AI SDK and reports it through the same
 * interface, so a chat component does not have to know the difference. See
 * {@link ../protocols/BrowserAgentAdapter}.
 */
export type Protocol =
  | 'ag-ui'
  | 'a2a'
  | 'acp'
  | 'vercel-ai'
  | 'vercel-ai-jupyter'
  | 'browser-vercel-ai';

/**
 * Protocol connection state
 */
export type ProtocolConnectionState =
  'disconnected' | 'connecting' | 'connected' | 'error' | 'reconnecting';

/**
 * Protocol transport mechanism
 */
export type ProtocolTransport = 'sse' | 'websocket' | 'http';

/**
 * UI format for interactive elements
 */
export type Extension = 'mcp-ui' | 'a2ui';

/**
 * Protocol configuration for ChatBase
 */
export interface ProtocolConfig {
  /** Protocol/transport type */
  type: Protocol;
  /** Endpoint URL */
  endpoint: string;
  /** Authentication token */
  authToken?: string;
  /**
   * The token presented to the platform's approvals stream (ai-agents'
   * `/ws`), when it is not `authToken`: a host's token for its own server is
   * sent to that server and nowhere else. `null` presents none; unsaid, the
   * stream takes `authToken`.
   */
  aiAgentsToken?: string | null;
  /** Agent ID */
  agentId?: string;
  /** Enable config query for models and tools */
  enableConfigQuery?: boolean;
  /** Config endpoint URL for non-Jupyter protocols (if not set, uses Jupyter requestAPI) */
  configEndpoint?: string;
  /**
   * The ui channel's WebSocket (`ws://` or `wss://`, RU-W): an
   * agent's session says on it what its messages show, its steps, its
   * elements, its authors and its window messages, and takes the presses of
   * what they offered. Set for an agent's base agent; one connection per
   * conversation, its thread the scope.
   */
  uiSocket?: string;
  /**
   * Where a file of a conversation is uploaded before the run or the press
   * that names it: Reactor's upload, the bytes as the body,
   * the conversation's thread its scope. A run carries the ref it answers,
   * never the bytes. Set for an agent's base agent.
   */
  uiFiles?: string;
  /**
   * The agent's sessions (`…/api/v1/agents/{agent_uid}/sessions`), each AG-UI thread
   * one of them: Stop is its session's (`{agentSessions}/{thread}/stop`). Set
   * for an agent's base agent. The runtime's generic `/ag-ui/terminate`
   * never knew a session's thread, and a deployment's runtime does not
   * answer it (OwnRoutesOnly).
   */
  agentSessions?: string;
  /**
   * The runtime answers only the agent's own routes (OwnRoutesOnly,
   * the release gates): it serves a deployment — always-on,
   * launched by a hosted page for it. Nothing
   * outside them is opened: not the monitoring stream (an agent's
   * session asks its approvals in the conversation, over `uiSocket`), not
   * the sandbox's socket, nor any runtime-wide setting. Needs `agentSessions`.
   */
  ownRoutesOnly?: boolean;
  /** Additional protocol options */
  options?: Record<string, unknown>;
}

/**
 * Transport adapter configuration
 */
export interface ProtocolAdapterConfig {
  /** Transport type */
  protocol: Protocol;

  /** Base URL for the protocol endpoint */
  baseUrl: string;

  /** Authentication token/key */
  authToken?: string;

  /**
   * The channel the client is (`web`, `desktop`, `vscode`, `mobile`), said
   * to a Datalayer runtime with each request (`X-Datalayer-Channel`): what
   * the others see a turn posted from, and what the agent's hints fit.
   */
  channel?: string;

  /** Agent ID or name */
  agentId?: string;

  /** Auto-reconnect on disconnect */
  autoReconnect?: boolean;

  /** Reconnect delay in milliseconds */
  reconnectDelay?: number;

  /** Max reconnection attempts */
  maxReconnectAttempts?: number;

  /** Request timeout in milliseconds */
  timeout?: number;

  /** The fetch to use; a phone passes one whose response body streams (e.g. `expo/fetch`). Default: the global `fetch`. */
  fetch?: typeof fetch;

  /** Additional protocol-specific options */
  options?: Record<string, unknown>;
}

/**
 * Token usage statistics from a protocol event
 */
export interface ProtocolUsage {
  promptTokens: number;
  completionTokens: number;
  totalTokens?: number;
}

/**
 * Protocol event
 */
export interface ProtocolEvent {
  type: ProtocolEventType;
  data?: unknown;
  message?: ChatMessage;
  toolCall?: ToolCallRequest;
  toolResult?: ToolExecutionResult;
  activity?: {
    type: string;
    data: unknown;
  };
  /** Token usage for this event (emitted on finish/run-complete events) */
  usage?: ProtocolUsage;
  error?: Error;
  timestamp: Date;
}

/**
 * Protocol event types
 */
export type ProtocolEventType =
  | 'connected'
  | 'disconnected'
  | 'message'
  | 'tool-call'
  | 'tool-result'
  | 'activity'
  | 'state-update'
  | 'done'
  | 'error';

/**
 * Callback for handling protocol events
 */
export type ProtocolEventHandler = (event: ProtocolEvent) => void;

/**
 * Abstract protocol adapter interface
 */
export interface ProtocolAdapter {
  /** Protocol */
  readonly protocol: Protocol;

  /** Transport mechanism used */
  readonly protocolTransport: ProtocolTransport;

  /** Current connection state */
  readonly connectionState: ProtocolConnectionState;

  /**
   * Connect to the protocol endpoint
   */
  connect(): Promise<void>;

  /**
   * Disconnect from the endpoint
   */
  disconnect(): void;

  /**
   * Send a message through the protocol
   */
  sendMessage(
    message: ChatMessage,
    options?: {
      tools?: ToolDefinition[];
      threadId?: string;
      metadata?: Record<string, unknown>;
      /** Full conversation history to send with the message */
      messages?: ChatMessage[];
      /** Model to use for this request (overrides agent default) */
      model?: string;
      /** Built-in MCP tool names to enable */
      builtinTools?: string[];
      /** Skill IDs to enable */
      skills?: string[];
      /**
       * The agent's own tools the model is not offered for this run, by
       * name: an in-page agent's, switched off in the chat.
       */
      withoutTools?: string[];
      /** Connected identity tokens to pass to backend for tool execution */
      identities?: Array<{
        provider: string;
        accessToken: string;
      }>;
      /** What goes with the run besides the conversation (AG-UI's `forwardedProps`). */
      forwardedProps?: Record<string, unknown>;
    },
  ): Promise<void>;

  /**
   * Send tool execution result back
   */
  sendToolResult(
    toolCallId: string,
    result: ToolExecutionResult,
  ): Promise<void>;

  /**
   * Subscribe to protocol events
   */
  subscribe(handler: ProtocolEventHandler): () => void;

  /**
   * Get agent card (for A2A protocol)
   */
  getAgentCard?(): Promise<AgentCard | null>;

  /**
   * The chat was cleared: what the adapter holds of the conversation is let
   * go of, the id it named it with included, so the next message opens a new
   * conversation — a new session of the agent — where the old id would go
   * on with the one the runtime keeps, behind an empty chat.
   */
  resetConversation?(): void;

  /**
   * Check if protocol supports a specific feature
   */
  supportsFeature(feature: string): boolean;
}

/**
 * Factory function type for creating protocol adapters
 */
export type ProtocolAdapterFactory = (
  config: ProtocolAdapterConfig,
) => ProtocolAdapter;

/**
 * Protocol-specific message format converters
 */
export interface ProtocolMessageConverter {
  /** Convert internal message to protocol format */
  toProtocol(message: ChatMessage): unknown;

  /** Convert protocol message to internal format */
  fromProtocol(data: unknown): ChatMessage | null;
}
