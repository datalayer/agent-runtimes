/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * AG-UI protocol adapter using SSE transport.
 *
 * @module protocols/AGUIAdapter
 */

import type { ProtocolAdapterConfig, AGUI } from '../types';
import type { ChatMessage, ContentPart } from '../types/messages';
import type { ToolDefinition, ToolExecutionResult } from '../types/tools';
import {
  generateMessageId,
  generateSessionUid,
  createAssistantMessage,
} from '../types/messages';
import { agUiRefusal, refusalBody } from '../portable/agUiRefusal';
import {
  AgUiFrames,
  type AgUiEvent,
  endsRun,
  REACTOR_UI_NAME,
  RUN_CUT_SHORT,
  toolResultOf,
  UI_ON_RUN,
} from '../portable/agui';
import { BaseProtocolAdapter } from './BaseProtocolAdapter';

/**
 * AG-UI specific configuration
 */
export interface AGUIAdapterConfig extends ProtocolAdapterConfig {
  /** Runtime URL (e.g., /api/copilotkit) */
  runtimeUrl?: string;
  /**
   * An agent's sessions (`…/api/v1/agents/{agent_uid}/sessions`): Stop is the
   * thread's session's (`ProtocolConfig.agentSessions`).
   */
  agentSessions?: string;
}

/**
 * AG-UI protocol adapter
 * Uses HTTP POST with SSE streaming for responses
 */
export class AGUIAdapter extends BaseProtocolAdapter {
  readonly protocol = 'ag-ui' as const;
  readonly protocolTransport = 'sse' as const;

  private aguiConfig: AGUIAdapterConfig;
  private abortController: AbortController | null = null;

  /**
   * Every in-flight request's abort controller, not just the newest.
   *
   * A turn is rarely one request. Each tool result starts a continuation
   * through `sendMessage`, and that overwrites `abortController` — so the
   * moment two streams overlap, the earlier one's controller is reachable
   * only here, for `stopGeneration` to abort. A set, however many are open.
   */
  private inFlight = new Set<AbortController>();
  private currentThreadId: string | null = null;

  // Track in-progress tool calls to accumulate args and emit results
  private pendingToolCalls: Map<
    string,
    {
      toolCallId: string;
      toolName: string;
      argsJson: string;
    }
  > = new Map();

  // Collect tool results for batching — when the agent makes multiple tool
  // calls in a single run, we must wait for ALL results before sending one
  // combined continuation request.  Without this, each sendToolResult would
  // fire its own sendMessage → SSE stream, causing duplicate/concurrent
  // continuation runs, corrupted shared state, and duplicate agent responses.
  private collectedToolResults: Map<
    string,
    {
      toolCallId: string;
      toolName: string;
      parsedArgs: Record<string, unknown>;
      result: ToolExecutionResult;
    }
  > = new Map();

  // The calls of the server's tools the run under way made, in order, with
  // what each answered as the run streamed it: carried in the continuation a
  // page tool's result starts, so the model sees what it already did (it
  // priced a basket again, run after run, when it could not see its quote).
  private runServerCalls: Array<{
    toolCallId: string;
    toolName: string;
    argsJson: string;
    content: string;
  }> = [];

  // Store conversation history for tool result continuation
  private messageHistory: ChatMessage[] = [];
  private lastAssistantContent: string = '';
  // Text from the current turn only (not accumulated across continuations).
  // Used for the message history sent to the LLM so each assistant message
  // contains only its own text, preventing the LLM from seeing duplicated
  // context that confuses it into making extra tool calls.
  private lastTurnContent: string = '';
  private lastTools: ToolDefinition[] = [];

  // Continuation tracking — each continuation creates a new message bubble
  // that appears after the tool calls in the chat display.
  private isContinuation = false;

  // Stream parsing depth counter — prevents premature continuations.
  // When parseSSEStream is active (depth > 0), the SSE stream may still
  // emit more tool calls.  A fast tool handler could resolve between
  // reader.read() yields, causing sendToolResult to see allResolved=true
  // when only a subset of tool calls have been dispatched.  This counter
  // lets sendToolResult defer the continuation until parsing finishes.
  private _streamParsingDepth = 0;
  private _streamDonePromise: Promise<void> | null = null;
  private _streamDoneResolve: (() => void) | null = null;

  constructor(config: AGUIAdapterConfig) {
    super(config);
    // Ensure baseUrl ends with trailing slash (required for mounted Starlette agents)
    this.aguiConfig = {
      ...config,
      baseUrl: config.baseUrl.endsWith('/')
        ? config.baseUrl
        : `${config.baseUrl}/`,
    };
  }

  /**
   * Connect to AG-UI endpoint (SSE doesn't require persistent connection)
   */
  async connect(): Promise<void> {
    this.setConnectionState('connecting');
    // AG-UI uses request-based SSE, no persistent connection needed
    // Just mark as connected - the actual endpoint will be verified on first message
    this.setConnectionState('connected');
  }

  /**
   * Disconnect and terminate any ongoing agent execution
   */
  disconnect(): void {
    // Abort every ongoing fetch request, not merely the newest.
    this.stopGeneration();

    // Send terminate request to backend if we have a thread ID. Never an
    // agent's session: a page going away, or the chat rebuilt with a
    // fresh token, is not the person's Stop — it waits for them to come back.
    if (this.currentThreadId && !this.aguiConfig.agentSessions) {
      this.terminateAgent(this.currentThreadId).catch(err => {
        console.warn('[AGUIAdapter] Failed to terminate agent:', err);
      });
    }

    this.setConnectionState('disconnected');
  }

  /**
   * Terminate a running agent thread on the backend
   */
  async terminateAgent(threadId?: string): Promise<void> {
    const sessions = this.aguiConfig.agentSessions;
    if (sessions) {
      await this.stopSession(sessions, threadId || this.currentThreadId);
      return;
    }
    try {
      // Derive the terminate endpoint from the base URL
      // e.g., http://localhost:8765/api/v1/ag-ui/default -> http://localhost:8765/api/v1/ag-ui/terminate
      const baseUrl = new URL(this.aguiConfig.baseUrl);
      const terminateUrl = `${baseUrl.origin}/api/v1/ag-ui/terminate`;

      const response = await this.fetchOf()(terminateUrl, {
        method: 'POST',
        headers: this.buildHeaders(),
        body: JSON.stringify({
          thread_id: threadId || this.currentThreadId,
        }),
      });

      if (!response.ok) {
        console.warn(
          `[AGUIAdapter] Terminate request failed: ${response.status}`,
        );
      }
      // else: Successfully terminated, no action needed
    } catch {
      // Ignore errors - agent may have already completed
    }
  }

  /**
   * The person spoke over the agent: an agent's
   * session is told (`POST {sessions}/{uid}/interrupt`) — what runs is
   * cancelled, its code's `@agent.interrupted` runs, and it stays open for
   * what is said next, where Stop would leave it waiting to be resumed.
   * Another agent's run is stopped, as Stop stops it.
   */
  async interruptSession(threadId?: string): Promise<void> {
    const sessions = this.aguiConfig.agentSessions;
    const thread = threadId || this.currentThreadId;
    if (!sessions) {
      await this.terminateAgent(threadId);
      return;
    }
    if (!thread) {
      return;
    }
    const url = `${sessions.replace(/\/+$/, '')}/${encodeURIComponent(thread)}/interrupt`;
    const response = await this.fetchOf()(url, {
      method: 'POST',
      headers: this.buildHeaders(),
    });
    if (!response.ok) {
      throw new Error(
        `The session ${thread} could not be told it was spoken over (${response.status}).`,
      );
    }
  }

  /**
   * Stop an agent's session (`POST {sessions}/{uid}/stop`): what runs
   * is cancelled and it waits to be resumed. Its thread is the session; with
   * none, nothing was sent and there is nothing to stop.
   */
  private async stopSession(
    sessions: string,
    threadId: string | null | undefined,
  ): Promise<void> {
    if (!threadId) {
      return;
    }
    const url = `${sessions.replace(/\/+$/, '')}/${encodeURIComponent(threadId)}/stop`;
    const response = await this.fetchOf()(url, {
      method: 'POST',
      headers: this.buildHeaders(),
    });
    if (!response.ok) {
      throw new Error(
        `The session ${threadId} could not be stopped (${response.status}).`,
      );
    }
  }

  /**
   * Send a message through AG-UI protocol
   * @param message - The new message to send
   * @param options - Options including full message history
   */
  async sendMessage(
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
      /** Connected identity tokens to pass to backend for tool execution */
      identities?: Array<{
        provider: string;
        accessToken: string;
      }>;
      /** What goes with the run besides the conversation (AG-UI's). */
      forwardedProps?: Record<string, unknown>;
    },
  ): Promise<void> {
    // Held in a local as well as the field: by the time the `finally` below
    // runs, a continuation may already have replaced the field, and this
    // request must only ever retire its own controller.
    const controller = new AbortController();
    this.abortController = controller;
    this.inFlight.add(controller);

    const threadId =
      options?.threadId || this.currentThreadId || generateSessionUid();
    this.currentThreadId = threadId;

    // Use full message history if provided, otherwise just the new message
    // AG-UI expects the complete conversation history
    const allMessages = options?.messages || [message];

    // Store message history and tools for potential tool result continuation
    this.messageHistory = [...allMessages];
    // A new run: the server's calls kept are the previous run's, carried in
    // `allMessages` already when this is its continuation.
    this.runServerCalls = [];
    this.lastTools = options?.tools || [];
    // Only clear assistant content for fresh user messages, not continuations.
    // For continuations, lastTurnContent is used in sendToolResult to build
    // the assistant message content in the LLM history.
    if (!this.isContinuation) {
      this.lastAssistantContent = '';
      this.lastTurnContent = '';
    }

    // Convert ChatMessages to AG-UI message format
    // AG-UI expects:
    // - Assistant messages with tool_calls array for tool invocations
    // - Tool messages with tool_call_id at top level (snake_case per OpenAI format)
    const aguiMessages = allMessages.map(msg => {
      const baseMessage: {
        id: string;
        role: string;
        content: string | ContentPart[] | null;
        tool_call_id?: string;
        error?: string;
        tool_calls?: Array<{
          id: string;
          type: string;
          function: {
            name: string;
            arguments: string;
          };
        }>;
      } = {
        id: msg.id,
        role: msg.role,
        content: msg.content,
      };

      // For tool messages, add the tool_call_id (snake_case for AG-UI/OpenAI format)
      if (msg.role === 'tool' && msg.metadata?.toolCallId) {
        baseMessage.tool_call_id = msg.metadata.toolCallId as string;
      }
      // A failed tool's result: AG-UI's `error` on its tool message.
      if (msg.role === 'tool' && msg.metadata?.isError) {
        baseMessage.error =
          typeof msg.metadata.error === 'string' && msg.metadata.error
            ? msg.metadata.error
            : typeof msg.content === 'string'
              ? msg.content
              : 'The tool failed.';
      }

      // For assistant messages with tool calls, convert to AG-UI format
      // Content should be null when there are tool calls (OpenAI format)
      if (
        msg.role === 'assistant' &&
        msg.toolCalls &&
        msg.toolCalls.length > 0
      ) {
        baseMessage.content =
          typeof msg.content === 'string' && msg.content.trim()
            ? msg.content
            : null;
        baseMessage.tool_calls = msg.toolCalls.map(tc => ({
          id: tc.toolCallId,
          type: 'function',
          function: {
            name: tc.toolName,
            arguments: JSON.stringify(tc.args || {}),
          },
        }));
      }

      return baseMessage;
    });

    const runAgentInput: AGUI.RunAgentInput & {
      builtinTools?: string[];
      skills?: string[];
    } = {
      threadId,
      runId: generateMessageId(),
      messages: aguiMessages as ChatMessage[],
      state: null,
      tools: options?.tools || [],
      ...(options?.builtinTools !== undefined && {
        builtinTools: options.builtinTools,
      }),
      ...(options?.skills !== undefined && {
        skills: options.skills,
      }),
      context: [],
      forwardedProps: options?.forwardedProps ?? null,
      // Include model for per-request model override
      ...(options?.model && { model: options.model }),
      // Include identities for tool execution with OAuth tokens
      ...(options?.identities &&
        options.identities.length > 0 && { identities: options.identities }),
    };

    if (options?.model) {
      console.log('[AGUIAdapter] Sending with model:', options.model);
    }
    if (options?.identities && options.identities.length > 0) {
      console.log(
        '[AGUIAdapter] Sending with identities:',
        options.identities.map(i => i.provider),
      );
    }

    try {
      const response = await this.fetchOf()(this.aguiConfig.baseUrl, {
        method: 'POST',
        headers: this.buildHeaders({
          Accept: 'text/event-stream',
        }),
        body: JSON.stringify(runAgentInput),
        signal: controller.signal,
      });

      if (!response.ok) {
        // Why, in the page's own words: a 404 at an agent's AG-UI
        // address means the agent is not on this runtime, which the status
        // alone never said.
        throw new Error(
          agUiRefusal(
            response.status,
            response.statusText,
            await refusalBody(response),
          ),
        );
      }

      // Parse SSE stream
      await this.parseSSEStream(response);
    } catch (error) {
      if ((error as Error).name === 'AbortError') {
        return;
      }
      this.emit({
        type: 'error',
        error: error instanceof Error ? error : new Error(String(error)),
        timestamp: new Date(),
      });
      throw error;
    } finally {
      // This request's own controller, captured before any continuation could
      // have replaced the field — clearing the field itself would drop a
      // newer, still-running request's handle on the floor.
      this.inFlight.delete(controller);
      if (this.abortController === controller) {
        this.abortController = null;
      }
    }
  }

  /**
   * Send tool result back through AG-UI and continue the conversation.
   *
   * When the agent makes multiple tool calls in a single run, each call
   * triggers an independent async execution in ChatBase.  This method
   * **batches** the results: it stores each result as it arrives and only
   * sends ONE continuation request once ALL pending tool calls have been
   * resolved.  This prevents duplicate/concurrent SSE streams, corrupted
   * shared state, and duplicate agent responses.
   */
  async sendToolResult(
    toolCallId: string,
    result: ToolExecutionResult,
  ): Promise<void> {
    // 1. Emit local event for UI updates
    this.emit({
      type: 'tool-result',
      toolResult: result,
      timestamp: new Date(),
    });

    // 2. Retrieve tool metadata from pending map
    const pendingToolCall = this.pendingToolCalls.get(toolCallId);
    if (!pendingToolCall) {
      console.warn(
        '[AGUIAdapter] No pending tool call found for ID:',
        toolCallId,
      );
    }
    const toolName = pendingToolCall?.toolName || 'unknown';

    let parsedArgs: Record<string, unknown> = {};
    if (pendingToolCall?.argsJson) {
      try {
        parsedArgs = JSON.parse(pendingToolCall.argsJson);
      } catch (e) {
        console.warn('[AGUIAdapter] Failed to parse tool args:', e);
      }
    }

    // 3. Collect this result (batching)
    this.collectedToolResults.set(toolCallId, {
      toolCallId,
      toolName,
      parsedArgs,
      result,
    });

    // 4. Check whether ALL pending tool calls now have results
    let allResolved = Array.from(this.pendingToolCalls.keys()).every(id =>
      this.collectedToolResults.has(id),
    );

    if (!allResolved) {
      // Other tool calls are still executing — wait for them
      return;
    }

    // 4b. Guard against premature continuations.  If the SSE stream is
    //     still being parsed, more TOOL_CALL events may arrive.  A fast
    //     tool handler can resolve between reader.read() yields, causing
    //     allResolved=true when only a subset of tool calls have been
    //     dispatched.  We wait for the current stream to finish, then
    //     re-check — by then all tool calls from this stream are in
    //     pendingToolCalls.
    if (this._streamParsingDepth > 0 && this._streamDonePromise) {
      await this._streamDonePromise;
      // Re-check: the stream may have emitted additional tool calls
      allResolved = Array.from(this.pendingToolCalls.keys()).every(id =>
        this.collectedToolResults.has(id),
      );
      if (!allResolved) {
        return;
      }
    }

    // ── All tool results collected — build ONE combined continuation ──

    // 5. Build a single assistant message containing ALL tool calls: the
    //    server's of this run first, with their results below, then the
    //    page's — so the model sees what it already did.
    const serverCalls = this.runServerCalls;
    const argsOf = (json: string): Record<string, unknown> => {
      try {
        const parsed = json ? JSON.parse(json) : {};
        return parsed && typeof parsed === 'object' ? parsed : {};
      } catch {
        return {};
      }
    };
    const toolCalls = [
      ...serverCalls.map(call => ({
        type: 'tool-call' as const,
        toolCallId: call.toolCallId,
        toolName: call.toolName,
        args: argsOf(call.argsJson),
        status: 'completed' as const,
      })),
      ...Array.from(this.collectedToolResults.values()).map(tr => ({
        type: 'tool-call' as const,
        toolCallId: tr.toolCallId,
        toolName: tr.toolName,
        args: tr.parsedArgs,
        status: 'completed' as const,
      })),
    ];

    const assistantMessageWithToolCalls: ChatMessage = {
      id: generateMessageId(),
      role: 'assistant',
      // Use turn-only content for the history so the LLM doesn't see
      // accumulated text from previous turns (which causes duplicate context
      // and spurious extra tool calls).
      content: this.lastTurnContent || this.lastAssistantContent || '',
      createdAt: new Date(),
      toolCalls,
    };

    // 6. Build individual tool-result messages (one per tool call): the
    //    server's as the run streamed them, word for word (the runtime
    //    checks them), then the page's.
    const serverResults: ChatMessage[] = serverCalls.map(call => ({
      id: generateMessageId(),
      role: 'tool' as const,
      content: call.content,
      createdAt: new Date(),
      metadata: { toolCallId: call.toolCallId, toolName: call.toolName },
    }));
    const pageResults: ChatMessage[] = Array.from(
      this.collectedToolResults.values(),
    ).map(tr => ({
      id: generateMessageId(),
      role: 'tool' as const,
      // A failed page tool answers why, as its content and as AG-UI's
      // `error` (below): the runtime counts it, and ends a turn whose
      // page tool failed twice.
      content: !tr.result.success
        ? tr.result.error || `${tr.toolName} failed`
        : typeof tr.result.result === 'string'
          ? tr.result.result
          : JSON.stringify(tr.result.result),
      createdAt: new Date(),
      metadata: {
        toolCallId: tr.toolCallId,
        toolName: tr.toolName,
        isError: !tr.result.success,
        ...(!tr.result.success
          ? { error: tr.result.error || `${tr.toolName} failed` }
          : {}),
      },
    }));

    const toolResultMessages = [...serverResults, ...pageResults];

    // 7. Assemble full continuation history
    const continuationMessages = [
      ...this.messageHistory,
      assistantMessageWithToolCalls,
      ...toolResultMessages,
    ];

    // 8. Clear batching state BEFORE the async sendMessage call
    //    (pendingToolCalls will be repopulated by the next stream if needed)
    this.pendingToolCalls.clear();
    this.collectedToolResults.clear();

    // 9. Update stored message history
    this.messageHistory = continuationMessages;

    // DEBUG: Log continuation messages to inspect what the LLM sees
    console.log('[AGUIAdapter] === CONTINUATION MESSAGES ===');
    continuationMessages.forEach((msg, i) => {
      const toolCallInfo = msg.toolCalls
        ? ` [${msg.toolCalls.length} tool_calls: ${msg.toolCalls.map(tc => tc.toolName).join(', ')}]`
        : '';
      const metaInfo = msg.metadata?.toolCallId
        ? ` [tool_call_id=${msg.metadata.toolCallId}]`
        : '';
      const contentPreview =
        typeof msg.content === 'string' ? msg.content.slice(0, 80) : '';
      console.log(
        `[AGUIAdapter]   [${i}] role=${msg.role}${toolCallInfo}${metaInfo} content="${contentPreview}"`,
      );
    });
    console.log('[AGUIAdapter] === END CONTINUATION MESSAGES ===');

    // 10. Mark as continuation (for internal tracking; the continuation
    //     will create a new message bubble that appears after the tool calls).
    this.isContinuation = true;

    // 11. Send ONE continuation request with all tool results
    const lastToolResultMsg = toolResultMessages[toolResultMessages.length - 1];
    await this.sendMessage(lastToolResultMsg, {
      messages: continuationMessages,
      tools: this.lastTools,
      threadId: this.currentThreadId || undefined,
    });
  }

  /**
   * The chat was cleared: a new conversation. The thread kept for the one
   * before is let go of — the next message mints a new ULID, a new session
   * of the agent — with what was held for its continuations; a host that
   * names its thread names the new one itself.
   */
  resetConversation(): void {
    this.stopGeneration();
    this.currentThreadId = null;
    this.messageHistory = [];
    this.pendingToolCalls.clear();
    this.collectedToolResults.clear();
    this.runServerCalls = [];
    this.lastAssistantContent = '';
    this.lastTurnContent = '';
    this.isContinuation = false;
  }

  /**
   * Stop generation / abort the in-flight SSE stream without tearing down
   * the adapter connection.
   */
  stopGeneration(): void {
    for (const controller of this.inFlight) {
      controller.abort();
    }
    this.inFlight.clear();
    this.abortController = null;
  }

  /**
   * Check feature support
   */
  supportsFeature(feature: string): boolean {
    const supportedFeatures = [
      'streaming',
      'tools',
      'frontend-tools',
      'backend-tools',
      'activity-messages',
    ];
    return supportedFeatures.includes(feature);
  }

  /**
   * Parse SSE stream from AG-UI response
   */
  private async parseSSEStream(response: Response): Promise<void> {
    const reader = response.body?.getReader();
    if (!reader) {
      throw new Error('Response body is not readable');
    }

    const decoder = new TextDecoder();
    // The stream's frames, read as every client reads them (portable/agui).
    const frames = new AgUiFrames(data =>
      console.warn('[AGUIAdapter] Failed to parse event data:', data),
    );

    // Always start fresh — each turn gets its own message bubble.
    // Continuations will naturally appear AFTER the tool calls in the
    // display because they create a new message that is appended at the
    // end of displayItems.
    let currentMessageId: string | null = null;
    let currentContent = '';
    // Track just the current turn's text (not accumulated) for the message
    // history sent to the LLM on the next continuation.
    let currentTurnContent = '';
    // Consume the flag — it was set by sendToolResult for this call only
    this.isContinuation = false;

    // Track stream parsing depth so that sendToolResult can defer
    // premature continuations while the stream is still emitting events.
    if (this._streamParsingDepth === 0) {
      this._streamDonePromise = new Promise<void>(resolve => {
        this._streamDoneResolve = resolve;
      });
    }
    this._streamParsingDepth++;

    // Whether the run said how it ended. A stream that closes without
    // RUN_FINISHED or RUN_ERROR is a run cut short — by the runtime, a proxy
    // or the network — and the page says so instead of waiting for an answer
    // that is not coming.
    let ended = false;

    const handle = (events: AgUiEvent[]) => {
      for (const event of events) {
        if (endsRun(event)) {
          ended = true;
        }
        this.handleAGUIEvent(event, {
          getCurrentMessageId: () => currentMessageId,
          setCurrentMessageId: id => {
            currentMessageId = id;
          },
          getCurrentContent: () => currentContent,
          appendContent: content => {
            currentContent += content;
          },
          resetContent: () => {
            currentContent = '';
          },
          appendTurnContent: content => {
            currentTurnContent += content;
          },
          getCurrentTurnContent: () => currentTurnContent,
        });
      }
    };

    try {
      while (true) {
        const { done, value } = await reader.read();
        if (done) {
          handle(frames.end());
          if (!ended) {
            throw new Error(RUN_CUT_SHORT);
          }
          break;
        }
        handle(frames.push(decoder.decode(value, { stream: true })));
      }
    } finally {
      reader.releaseLock();
      this._streamParsingDepth--;
      if (this._streamParsingDepth === 0) {
        // All stream parsing is done — wake up any sendToolResult callers
        // that deferred their continuation because the stream was still active.
        const resolve = this._streamDoneResolve;
        this._streamDonePromise = null;
        this._streamDoneResolve = null;
        resolve?.();
      }
    }
  }

  /**
   * A `reactor.ui` op on the run stream: refused, and said as an error. The
   * ops come over the conversation's ui socket (RU-W).
   */
  private refuseUiOnRun(): void {
    this.emit({
      type: 'error',
      error: new Error(UI_ON_RUN),
      timestamp: new Date(),
    });
  }

  /**
   * Handle individual AG-UI events
   *
   * AG-UI event format:
   * - type: Event type (e.g., "TEXT_MESSAGE_CONTENT")
   * - timestamp: Event timestamp
   * - messageId: Message ID (for message events)
   * - delta: Content delta (for TEXT_MESSAGE_CONTENT)
   * - Other fields at top level, NOT nested in 'data'
   */
  private handleAGUIEvent(
    event: Record<string, unknown>,
    context: {
      getCurrentMessageId: () => string | null;
      setCurrentMessageId: (id: string) => void;
      getCurrentContent: () => string;
      appendContent: (content: string) => void;
      resetContent: () => void;
      appendTurnContent: (content: string) => void;
      getCurrentTurnContent: () => string;
    },
  ): void {
    const eventType = event.type as string;

    switch (eventType) {
      case 'RUN_STARTED':
        if (!context.getCurrentMessageId()) {
          context.setCurrentMessageId(generateMessageId());
        }
        if (!context.getCurrentContent()) {
          context.resetContent();
        }
        break;

      case 'TEXT_MESSAGE_START': {
        const messageId = event.messageId as string | undefined;
        // Always generate a fresh message ID and reset content for each
        // TEXT_MESSAGE_START.  When backend tools execute, the entire flow
        // (pre-tool text → tool call → post-tool text) happens in a single
        // SSE stream.  Without resetting here, the post-tool text would
        // reuse the same message ID and update IN PLACE at the original
        // position BEFORE the tool call indicators, instead of appearing
        // as a new message AFTER them.
        context.setCurrentMessageId(messageId || generateMessageId());
        context.resetContent();
        break;
      }

      case 'TEXT_MESSAGE_CONTENT': {
        // AG-UI sends delta at top level, not nested in data
        const delta = event.delta as string | undefined;
        if (delta) {
          context.appendContent(delta);
          context.appendTurnContent(delta);
          const message = createAssistantMessage(context.getCurrentContent());
          message.id = context.getCurrentMessageId() || generateMessageId();
          this.emit({
            type: 'message',
            message,
            timestamp: new Date(),
          });
        }
        break;
      }

      case 'TEXT_MESSAGE_END': {
        const finalMessage = createAssistantMessage(
          context.getCurrentContent(),
        );
        finalMessage.id = context.getCurrentMessageId() || generateMessageId();
        // Store assistant content and message ID for continuations
        this.lastAssistantContent = context.getCurrentContent();
        // Store just this turn's text for the message history
        this.lastTurnContent = context.getCurrentTurnContent();
        this.emit({
          type: 'message',
          message: finalMessage,
          timestamp: new Date(),
        });
        break;
      }

      case 'TOOL_CALL_START': {
        // AG-UI protocol uses camelCase (toolCallId, toolCallName)
        const toolCallId =
          (event.toolCallId as string) ||
          (event.tool_call_id as string) ||
          generateMessageId();
        const toolName =
          (event.toolCallName as string) ||
          (event.tool_call_name as string) ||
          (event.name as string) ||
          '';

        // Initialize pending tool call
        this.pendingToolCalls.set(toolCallId, {
          toolCallId,
          toolName,
          argsJson: '',
        });

        this.emit({
          type: 'tool-call',
          toolCall: {
            toolCallId,
            toolName,
            args: {},
            // TOOL_CALL_START: the args stream in afterwards.
            argsComplete: false,
          },
          timestamp: new Date(),
        });
        break;
      }

      case 'TOOL_CALL_ARGS': {
        // Accumulate tool call arguments (streamed as JSON deltas)
        // AG-UI uses camelCase (toolCallId)
        const toolCallId =
          (event.toolCallId as string) || (event.tool_call_id as string);
        const delta = event.delta as string | undefined;

        if (toolCallId && delta && this.pendingToolCalls.has(toolCallId)) {
          const pending = this.pendingToolCalls.get(toolCallId);
          if (pending) {
            pending.argsJson += delta;
          }
        }
        break;
      }

      case 'TOOL_CALL_END': {
        // Tool call completed - emit tool-call event with accumulated args
        // AG-UI uses camelCase (toolCallId)
        const toolCallIdEnd =
          (event.toolCallId as string) || (event.tool_call_id as string);
        if (toolCallIdEnd && this.pendingToolCalls.has(toolCallIdEnd)) {
          const pending = this.pendingToolCalls.get(toolCallIdEnd);
          if (pending) {
            // Parse accumulated args JSON
            let parsedArgs: Record<string, unknown> = {};
            if (pending.argsJson) {
              try {
                parsedArgs = JSON.parse(pending.argsJson);
              } catch {
                // Keep empty if JSON parsing fails
              }
            }

            // Emit tool-call event with the parsed arguments
            // This updates the tool call with the complete args
            this.emit({
              type: 'tool-call',
              toolCall: {
                toolCallId: pending.toolCallId,
                toolName: pending.toolName,
                args: parsedArgs,
                // TOOL_CALL_END: this is the full argument set.
                argsComplete: true,
              },
              timestamp: new Date(),
            });
          }
        }
        break;
      }

      case 'TOOL_CALL_RESULT': {
        // Tool execution result with actual output
        // AG-UI uses camelCase (toolCallId)
        const toolCallId =
          (event.toolCallId as string) || (event.tool_call_id as string);

        if (toolCallId) {
          // Read as every client reads it (portable/agui): JSON when it is,
          // failed when the execution result says so.
          const said = toolResultOf(event.content);
          // A call of the server's tools: kept, with what it answered as
          // the run streamed it, for the continuation.
          const call = this.pendingToolCalls.get(toolCallId);
          if (call) {
            this.runServerCalls.push({
              toolCallId,
              toolName: call.toolName,
              argsJson: call.argsJson,
              content:
                typeof event.content === 'string'
                  ? event.content
                  : JSON.stringify(event.content ?? null),
            });
          }
          this.emit({
            type: 'tool-result',
            toolResult: {
              toolCallId,
              success: said.success,
              result: said.result,
              error: said.error,
            },
            timestamp: new Date(),
          });

          // Clean up
          this.pendingToolCalls.delete(toolCallId);
        }
        break;
      }

      case 'STATE_SNAPSHOT': {
        const state = event.snapshot;
        this.emit({
          type: 'state-update',
          data: state,
          timestamp: new Date(),
        });
        break;
      }

      case 'STATE_DELTA': {
        // State delta contains JSON Patch operations (RFC 6902)
        // Emit as state-update with the delta for the ChatBase to handle
        const delta = event.delta;
        this.emit({
          type: 'state-update',
          data: { __delta: delta },
          timestamp: new Date(),
        });
        break;
      }

      case 'ACTIVITY_SNAPSHOT':
      case 'ACTIVITY_DELTA': {
        // `reactor.ui` ops come over the conversation's ui socket, never
        // the run stream (RU-W): one here is refused. Any other
        // activity is nobody's here.
        if (event.activityType === REACTOR_UI_NAME) {
          this.refuseUiOnRun();
        }
        break;
      }

      case 'CUSTOM': {
        const name = event.name as string | undefined;
        if (name === REACTOR_UI_NAME) {
          this.refuseUiOnRun();
          break;
        }
        this.emit({
          type: 'activity',
          activity: {
            type: name || 'custom',
            data: event.value,
          },
          timestamp: new Date(),
        });
        break;
      }

      case 'RUN_FINISHED': {
        // Run completed successfully — extract usage data if available
        const usage = event.usage as
          | {
              promptTokens?: number;
              completionTokens?: number;
              totalTokens?: number;
            }
          | undefined;
        if (usage) {
          this.emit({
            type: 'message',
            usage: {
              promptTokens: usage.promptTokens ?? 0,
              completionTokens: usage.completionTokens ?? 0,
              totalTokens:
                usage.totalTokens ??
                (usage.promptTokens ?? 0) + (usage.completionTokens ?? 0),
            },
            timestamp: new Date(),
          });
        }
        // Signal that this run is done.  If there are pending frontend
        // tool calls the continuation triggered by sendToolResult will
        // start a new run — the 'done' event will be emitted at the end
        // of that final run instead.
        if (this.pendingToolCalls.size === 0) {
          this.emit({
            type: 'done',
            timestamp: new Date(),
          });
        }
        break;
      }

      case 'RUN_ERROR': {
        const errorMessage = event.message as string | undefined;
        this.emit({
          type: 'error',
          error: new Error(errorMessage || 'Run failed'),
          timestamp: new Date(),
        });
        break;
      }

      default:
        // Unknown event type - ignore
        break;
    }
  }
}
