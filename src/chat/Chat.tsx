/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Chat - A transport-agnostic chat component.
 *
 * This component provides a unified interface for multiple agent transports,
 * automatically configuring the appropriate inference provider and transport adapter.
 *
 * Supported transports:
 * - ACP (Agent Client Protocol) - WebSocket-based with JSON-RPC 2.0
 * - AG-UI - Pydantic AI's POST-based transport
 * - A2A (Agent-to-Agent) - JSON-RPC for inter-agent communication
 * - Vercel AI - HTTP/SSE streaming (via SelfHostedInferenceProvider)
 * - Vercel AI Jupyter - Same as Vercel AI but served by Jupyter server
 *
 * @module chat/Chat
 */

import { useEffect, useMemo, useState, useRef, useCallback } from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Text, Button, Spinner, ThemeProvider } from '@primer/react';
import { AlertIcon, SyncIcon } from '@primer/octicons-react';
import { Box, type ToolbarItem } from '@datalayer/primer-addons';
import type { OAuthProvider, OAuthProviderConfig, Identity } from '../identity';
import { useConnectedIdentities } from '../identity';
import { useOptionalReactorPlatform } from '@datalayer/reactor/react';
import { buildReactorFromPlugins } from '@datalayer/reactor';
import { AgentUiPlatformContext } from '../agents/toolCards/kit';
import {
  AGENT_UI_PLUGINS,
  agentUiChoicesOf,
  agentUiChromeOf,
  agentUiOpenersOf,
  agentUiPluginsFor,
  lockedUiOf,
  placementOf,
  type AgentUiChoice,
} from '../agents/agentUiPlugins';
import { useChatLanguage } from './ChatLanguage';
import { uiChromeHeaderItems } from './header/uiChromeItems';
import type { ChromePlacement } from '../agents/toolCards/chrome';
import {
  ToolResultsContext,
  ToolResultsStore,
} from '../agents/toolCards/toolResults';
import type {
  ChatBaseProps,
  ChatCommonProps,
  Extension,
  Protocol,
  ProtocolConfig,
  ResumedThread,
} from '../types';
import { ChatBase } from './base/ChatBase';
import { AgentDetails } from '../agents/AgentDetails';
import { SessionActionsMenu } from '../agents/plugins/chat/SessionActionsMenu';
import { BrowserSessionButton } from '../agents/plugins/browser-session/BrowserSessionButton';
import type { SessionActionContext } from '../agents/core';
import { agentSessionsClient } from '../portable/sessions';
import { useAgentUid } from '../agents/runtimeAgent';
import { openThread, THREAD_WORDS } from '../portable/thread';
import { generateMessageId } from '../types/messages';

// Try to get Jupyter settings if available
let getJupyterSettings: (() => { baseUrl: string; token: string }) | undefined;
try {
  // Dynamic import to avoid hard dependency on JupyterLab
  const ServerConnection = require('@jupyterlab/services').ServerConnection;
  getJupyterSettings = () => {
    const settings = ServerConnection.makeSettings();
    return {
      baseUrl: settings.baseUrl,
      token: settings.token || '',
    };
  };
} catch {
  // JupyterLab not available, try to read from page config
  try {
    const configEl = document.getElementById('jupyter-config-data');
    if (configEl) {
      const config = JSON.parse(configEl.textContent || '{}');
      if (config.baseUrl) {
        getJupyterSettings = () => ({
          baseUrl: config.baseUrl,
          token: config.token || '',
        });
      }
    }
  } catch {
    // No Jupyter config available
  }
}

// Shared QueryClient for AgentDetails and ChatBase
const queryClient = new QueryClient();

/**
 * Get transport endpoint path
 */
function getEndpointPath(protocol: Protocol, agentId?: string): string {
  const resolvedAgentId =
    typeof agentId === 'string' && agentId.trim().length > 0
      ? agentId.trim()
      : 'default';

  switch (protocol) {
    case 'vercel-ai':
      return `/api/v1/vercel-ai/${resolvedAgentId}`;
    case 'vercel-ai-jupyter':
      // Jupyter server endpoint - same protocol as vercel-ai
      // Note: no leading slash - will be joined with baseUrl that may have trailing slash
      return 'agent_runtimes/chat';
    case 'ag-ui':
      return `/api/v1/ag-ui/${resolvedAgentId}/`;
    case 'a2a':
      // A2A requires trailing slash for FastA2A compatibility
      return `/api/v1/a2a/agents/${resolvedAgentId}/`;
    case 'acp':
      return `/api/v1/acp/ws/${resolvedAgentId}`;
    default:
      return `/api/v1/runtime-agents/${resolvedAgentId}/chat`;
  }
}

/**
 * Map transport type to protocol type.
 *
 * Only `vercel-ai-jupyter` collapses: it is the same wire protocol reached
 * through Jupyter's request machinery. Everything else, `browser-vercel-ai`
 * included, is its own adapter and passes through.
 */
function getProtocolType(
  protocol: Protocol,
): Exclude<Protocol, 'vercel-ai-jupyter'> {
  switch (protocol) {
    case 'vercel-ai-jupyter':
      return 'vercel-ai';
    default:
      return protocol;
  }
}

/**
 * What a host lends the thread's `⋯` menu: the ways an
 * entry may use that only the page has — a file saved, a pick, a file
 * picked — and what it is told. The menu itself is drawn from the
 * `agent.session.action` registry of the Reactor registered on the page
 * (`SessionActionsMenu`, the one the apps' chat view draws): nothing of it
 * is copied here, and no Reactor registered means no menu.
 */
export interface ChatSessionActions {
  /** Hand the person a file to save, when the host can. */
  download?: SessionActionContext['download'];
  /** Ask the person to pick one of several, when the host can. */
  choose?: SessionActionContext['choose'];
  /** Ask the person for a file, when the host can. */
  pickFile?: SessionActionContext['pickFile'];
  /** Told what an entry said: a swap's sentence, a refusal as the runtime said it. */
  onSaid?: (sentence: string) => void;
  /**
   * Told the thread an entry opened (a clone's, an import's, a resumed
   * one's) — which this chat opens in place too.
   */
  onOpenThread?: (uid: string) => void;
}

/**
 * Chat props — extends ChatCommonProps with transport-specific configuration.
 */
export interface ChatProps extends ChatCommonProps {
  /**
   * The conversation to go on with: an agent's session,
   * read from its runtime by uid when `fromRuntime` is set (`GET
   * …/agents/sessions/{uid}/messages`, else resumed from its record), and
   * drawn in place of the runtime's history. The chat is remounted on
   * another thread's id; a thread that cannot be opened is said, and a
   * new one starts.
   */
  thread?: ResumedThread;

  /**
   * The thread's `⋯` menu, drawn when a Reactor is registered on the page:
   * what the host lends its entries. Absent, no menu is drawn.
   */
  sessionActions?: ChatSessionActions;

  /** Hands the chat's send, stop, new-chat and thread to the host (`ChatBase`'s). */
  onSendReady?: ChatBaseProps['onSendReady'];

  /**
   * *Sign in to LinkedIn* in the header, when the runtime at `baseUrl` (asked
   * with `authToken`) has agents using the linkedin server and holds no live
   * session: the browser-session plugin's button. A person's own chat sets it; never an anonymous visitor's.
   */
  browserSessions?: boolean;

  /**
   * The agent's own UI plugins, by the ids its spec names under `ui`
   * (`agents/agentUiPlugins`): the Marketer's linked accounts, X budget and
   * post previews, the Shopper's basket, the Accountant's reconciliation…
   * Mounted on a platform of the chat's own, so the transcript draws their
   * tools and the header their chips without an Agent workspace around it.
   * With `uiPluginsAnonymous`, only those that need no connection.
   */
  uiPlugins?: readonly string[];

  /**
   * The chat is an anonymous visitor's: `uiPlugins` keeps only those that
   * need no connection, and those that need one and go in the chrome are
   * drawn locked in the header, each signing the visitor in.
   */
  uiPluginsAnonymous?: boolean;

  /**
   * The agent spec whose UI the chat injects when `uiPlugins` is unsaid:
   * its own `ui`, then that of each MCP server running (`mcpStatusData`'s
   * ready servers once initialized), each skill and each backend tool
   * (`agentUiIdsOf`). A server that stops takes its UI with it.
   */
  uiAgentSpecId?: string;

  /**
   * Transport to use — REQUIRED.
   *
   * A `Protocol` string is the usual form: this component then builds the
   * endpoint, the config endpoint and the auth token from `baseUrl` and
   * `agentId`, which is what makes it convenient.
   *
   * A full `ProtocolConfig` is taken as given instead, for an adapter whose
   * configuration cannot be derived from a base URL — the in-page harness
   * carries live objects (its instructions, its tools, where to reach a model)
   * rather than an address. `ChatFloating` has always accepted both; this is
   * the same seam.
   */
  protocol: Protocol | ProtocolConfig;

  /** Extensions for chat features */
  extensions?: Extension[];

  /** Base URL of the server (for HTTP-based protocols) */
  baseUrl?: string;

  /**
   * Explicit endpoint URL override. When set, it is used verbatim instead of
   * deriving `${baseUrl}${getEndpointPath(protocol, agentId)}`. Useful for
   * proxied endpoints such as the Agent Node tunnel proxy.
   */
  endpoint?: string;

  /**
   * Explicit config endpoint override. When provided (including `null`/empty
   * to disable), it replaces the default `${baseUrl}/api/v1/configure`.
   */
  configEndpoint?: string;

  /** Override whether the protocol queries the backend for models/tools. */
  enableConfigQuery?: boolean;

  /** WebSocket URL (for WebSocket-based protocols like ACP) */
  wsUrl?: string;

  /** Agent ID */
  agentId?: string;

  /** Whether to auto-connect on mount */
  autoConnect?: boolean;

  /** Whether to use streaming (for protocols that support it) */
  streaming?: boolean;

  /** Callback when a message is sent */
  onMessageSent?: (content: string) => void;

  /** Callback when a response is received */
  onMessageReceived?: (message: unknown) => void;

  /** Callback when disconnect is clicked */
  onDisconnect?: () => void;

  /** Callback when logout is clicked */
  onLogout?: () => void;

  /** Callback when collapse panel is clicked */
  onCollapsePanel?: () => void;

  /** Height of the chat container */
  height?: string | number;

  /** Clear messages when component mounts or agentId changes */
  clearOnMount?: boolean;

  /** Identity providers configuration for OAuth */
  identityProviders?: {
    [K in OAuthProvider]?: {
      clientId: string;
      scopes?: string[];
      config?: Partial<OAuthProviderConfig>;
    };
  };

  /** Callback when identity connects */
  onIdentityConnect?: (identity: Identity) => void;

  /** Callback when identity disconnects */
  onIdentityDisconnect?: (provider: OAuthProvider) => void;

  /**
   * Error banner to display at the top of the chat.
   * Use this to show sandbox connection errors or other warnings.
   */
  errorBanner?: {
    message: string;
    variant?: 'danger' | 'warning';
  };
}

/**
 * Chat Component
 *
 * A unified chat interface that supports multiple transports.
 * Uses ChatBase internally for consistent UI and behavior.
 *
 * Note: Different transports connect to different servers:
 * - vercel-ai, vercel-ai-jupyter: Connect to Jupyter server (default: localhost:8888)
 * - ag-ui, acp, a2a: Connect to agent-runtimes server (default: localhost:8765)
 *
 * @example
 * ```tsx
 * // AG-UI Transport (connects to agent-runtimes server)
 * <Chat
 *   transport="ag-ui"
 *   baseUrl="http://localhost:8765"
 *   agentId="demo-agent"
 * />
 *
 * // ACP Transport (WebSocket to agent-runtimes server)
 * <Chat
 *   transport="acp"
 *   wsUrl="ws://localhost:8765/api/v1/acp/ws"
 *   agentId="demo-agent"
 * />
 *
 * // Vercel AI Transport (connects to Jupyter server)
 * <Chat
 *   transport="vercel-ai"
 *   baseUrl="http://localhost:8888"
 *   agentId="demo-agent"
 * />
 *
 * // Vercel AI (Jupyter) Transport with model/tools selection
 * <Chat
 *   transport="vercel-ai-jupyter"
 *   showModelSelector={true}
 *   showToolsMenu={true}
 * />
 * ```
 */
export function Chat({
  protocol: transport,
  extensions: _extensions,
  baseUrl = 'http://localhost:8765',
  endpoint: endpointProp,
  configEndpoint: configEndpointProp,
  enableConfigQuery: enableConfigQueryProp,
  wsUrl,
  agentId,
  authToken: authTokenProp,
  placeholder = 'Type your message...',
  title,
  subtitle,
  brandIcon,
  autoConnect = true,
  streaming: _streaming = true,
  onMessageSent: _onMessageSent,
  onMessageReceived: _onMessageReceived,
  onDisconnect,
  onLogout: _onLogout,
  onCollapsePanel: _onCollapsePanel,
  className,
  height = '600px',
  showHeader = true,
  showNewChatButton = true,
  showClearButton = true,
  showModelSelector = true,
  showToolsMenu = true,
  showInput = true,
  disableInputPrompt = false,
  disabled,
  disableReason,
  overlay,
  launching = false,
  launchingMessage,
  showSkillsMenu = true,
  codemodeEnabled = false,
  onToggleCodemode,
  showTokenUsage = true,
  initialModel,
  availableModels,
  mcpServers,
  initialSkills,
  clearOnMount: _clearOnMount = true,
  suggestions,
  submitOnSuggestionClick = true,
  description,
  headerContent,
  headerLeading,
  headerActions,
  autoFocus = false,
  identityProviders,
  onIdentityConnect,
  onIdentityDisconnect,
  runtimeId,
  historyEndpoint,
  pendingPrompt,
  errorBanner,
  showInformation = true,
  chatViewMode,
  onChatViewModeChange,
  frontendTools,
  webmcp,
  enableEphemeralNotebook,
  enableEphemeralDocument,
  initialEphemeralSurfaceMode,
  onEphemeralSurfaceModeChange,
  collapsed = false,
  onExpandFromCollapsed,
  ephemeralNotebookToolbar,
  ephemeralNotebookToolbarExtraItems,
  ephemeralDocumentToolbarExtraItems,
  ephemeralNotebookCollaborationProvider,
  ephemeralNotebookCollaborationDocumentId,
  ephemeralDocumentCollaboration,
  ephemeralRuntimeOverride,
  onToolCallStart,
  onToolCallComplete,
  hideMessagesAfterToolUI = false,
  contextSnapshot,
  mcpStatusData,
  codemodeStatusData,
  sandboxStatusData,
  kernel,
  kernelIndicatorPlacement,
  kernelIndicatorPosition,
  kernelEnvironmentName,
  kernelCpu,
  kernelMemory,
  kernelGpu,
  themeVariant,
  colorMode,
  showToolApprovalBanner,
  pendingApprovals,
  onApproveApproval,
  onRejectApproval,
  disableInternalJupyterTheme = false,
  thread: givenThread,
  sessionActions,
  onSendReady,
  browserSessions = false,
  uiPlugins: givenUiPlugins,
  uiPluginsAnonymous = false,
  uiAgentSpecId,
  onToolCallUpdate,
}: ChatProps) {
  const resolvedAgentId =
    typeof agentId === 'string' && agentId.trim().length > 0
      ? agentId.trim()
      : 'default';

  const [error, setError] = useState<string | null>(null);
  const [isInitializing, setIsInitializing] = useState(true);
  const [showDetails, setShowDetails] = useState(false);
  const [messageCount, setMessageCount] = useState(0);
  const [focusTrigger, setFocusTrigger] = useState(0);
  const lastMessageCountRef = useRef<number | null>(null);

  // Get connected identities to pass to backend for skill execution
  const connectedIdentities = useConnectedIdentities();

  // Map identities to the format expected by ChatBase
  // Filter out identities without tokens (not fully connected)
  const identitiesForChat = useMemo(() => {
    return connectedIdentities
      .filter(identity => identity.token?.accessToken)
      .map(identity => ({
        provider: identity.provider,
        accessToken: identity.token!.accessToken,
      }));
  }, [connectedIdentities]);

  // Focus the input when returning from details view
  useEffect(() => {
    if (!showDetails) {
      // Small delay to ensure the chat view is visible before focusing
      const timer = setTimeout(() => {
        setFocusTrigger(prev => prev + 1);
      }, 100);
      return () => clearTimeout(timer);
    }
  }, [showDetails]);

  /** The protocol's name, whichever form it was given in. */
  const transportName: Protocol =
    typeof transport === 'object' && transport !== null
      ? transport.type
      : transport;

  // Build protocol config based on transport.
  // Keep this pure: never call React state setters inside this memo.
  const protocolConfigResult = useMemo((): {
    config?: ProtocolConfig;
    error: string | null;
  } => {
    try {
      // A config given outright is used as it stands: there is nothing here
      // that could improve on an adapter's own description of itself.
      if (typeof transport === 'object' && transport !== null) {
        return { config: transport, error: null };
      }

      let endpoint: string;
      let authToken: string | undefined = authTokenProp;
      let options: Record<string, unknown> | undefined;

      switch (transport) {
        case 'vercel-ai-jupyter': {
          // For vercel-ai-jupyter, try to get Jupyter settings
          let jupyterBaseUrl = baseUrl;

          if (getJupyterSettings) {
            try {
              const jupyterSettings = getJupyterSettings();
              jupyterBaseUrl = jupyterSettings.baseUrl;
              if (jupyterSettings.token) {
                authToken = jupyterSettings.token;
                options = {
                  headers: {
                    Authorization: `token ${jupyterSettings.token}`,
                    'X-XSRFToken': jupyterSettings.token,
                  },
                  fetchOptions: {
                    mode: 'cors',
                    credentials: 'include',
                  },
                };
              }
            } catch (err) {
              console.warn('[Chat] Could not get Jupyter settings:', err);
            }
          }

          // Properly join baseUrl and endpoint path
          const endpointPath = getEndpointPath(transport);
          endpoint = jupyterBaseUrl.endsWith('/')
            ? `${jupyterBaseUrl}${endpointPath}`
            : `${jupyterBaseUrl}/${endpointPath}`;
          break;
        }

        case 'acp': {
          endpoint = `${baseUrl}${getEndpointPath(transport, resolvedAgentId)}`;
          const acpWsUrl =
            wsUrl ||
            `${baseUrl.replace('http', 'ws')}/api/v1/acp/ws/${resolvedAgentId}`;
          options = { wsUrl: acpWsUrl };
          break;
        }

        default: {
          endpoint = `${baseUrl}${getEndpointPath(transport, resolvedAgentId)}`;
          break;
        }
      }

      // Explicit endpoint override (e.g. Agent Node tunnel proxy).
      if (endpointProp) {
        endpoint = endpointProp;
      }

      return {
        config: {
          type: getProtocolType(transport),
          endpoint,
          agentId: resolvedAgentId,
          authToken,
          options,
          // Enable config query for all protocols to fetch models and tools
          enableConfigQuery: enableConfigQueryProp ?? true,
          // For Jupyter-based transports, use Jupyter requestAPI (configEndpoint undefined)
          // For FastAPI-based transports, use direct fetch to the configure endpoint
          configEndpoint:
            configEndpointProp !== undefined
              ? configEndpointProp
              : transport === 'vercel-ai-jupyter'
                ? undefined // Use Jupyter requestAPI
                : `${baseUrl}/api/v1/configure`,
        },
        error: null,
      };
    } catch (err) {
      console.error('[Chat] Error building protocol config:', err);
      return {
        config: undefined,
        error: err instanceof Error ? err.message : 'Failed to configure',
      };
    }
  }, [
    transport,
    baseUrl,
    wsUrl,
    resolvedAgentId,
    authTokenProp,
    endpointProp,
    configEndpointProp,
    enableConfigQueryProp,
  ]);

  const protocolConfig = protocolConfigResult.config;
  // The token the runtime's routes are sent: the one given, else the one a
  // transport configuration given outright carries (returned unchanged
  // above). The details panel, the thread's reads and the sessions take it.
  const runtimeToken =
    authTokenProp ??
    (typeof transport === 'object' && transport !== null
      ? transport.authToken
      : undefined);
  // The agent's ULID on the runtime, under which its sessions are addressed
  // (`/api/v1/agents/{agent_uid}/sessions…`): asked once; nothing of its
  // sessions is asked before it is known.
  const agentUidFound = useAgentUid({
    url: baseUrl,
    agentId: resolvedAgentId,
    token: runtimeToken,
  });
  const agentUid =
    agentUidFound && 'agentUid' in agentUidFound ? agentUidFound.agentUid : '';

  // Set initialized once protocol config is built
  useEffect(() => {
    if (protocolConfigResult.error) {
      setError(protocolConfigResult.error);
      setIsInitializing(false);
      return;
    }
    if (protocolConfig) {
      setIsInitializing(false);
      setError(null);
    }
  }, [protocolConfig, protocolConfigResult.error]);

  // Handle reconnect
  const handleReconnect = () => {
    setError(null);
    setIsInitializing(true);
    // Force re-render by toggling initialization
    setTimeout(() => setIsInitializing(false), 100);
  };

  // Handle new chat
  const handleNewChat = () => {
    onDisconnect?.();
  };

  const handleInformationClick = useCallback(() => {
    setShowDetails(true);
  }, []);

  const handleBackFromDetails = useCallback(() => {
    setShowDetails(false);
  }, []);

  const handleMessagesChange = useCallback((messages: Array<unknown>) => {
    const nextCount = messages.length;
    if (lastMessageCountRef.current === nextCount) {
      return;
    }
    lastMessageCountRef.current = nextCount;
    setMessageCount(nextCount);
  }, []);

  /*
   * The thread: the host's, or the one a menu entry opened in its
   * place (a clone's, an import's). One read from its runtime is opened
   * here first — held there, else resumed from its record — and drawn in
   * place of the runtime's history; one that cannot be opened is said, and
   * a new one starts.
   */
  const [actionThread, setActionThread] = useState<ResumedThread | undefined>(
    undefined,
  );
  const wantedThread = actionThread ?? givenThread;
  const [openedThread, setOpenedThread] = useState<{
    given: string;
    thread: ResumedThread;
    said: string;
  } | null>(null);
  const opening = Boolean(
    wantedThread?.fromRuntime && openedThread?.given !== wantedThread.id,
  );
  useEffect(() => {
    if (!wantedThread?.fromRuntime || !agentUid) {
      return undefined;
    }
    let current = true;
    void (async () => {
      let failure = '';
      for (let attempt = 0; attempt < 4 && current; attempt += 1) {
        try {
          const messages = await openThread({
            agentBaseUrl: baseUrl,
            agentUid,
            uid: wantedThread.id,
            token: runtimeToken,
          });
          if (current) {
            setOpenedThread({
              given: wantedThread.id,
              thread: { ...wantedThread, fromRuntime: false, messages },
              said: '',
            });
          }
          return;
        } catch (error) {
          failure = error instanceof Error ? error.message : String(error);
          // The runtime may still be making the agent's base agent.
          await new Promise(resolve => setTimeout(resolve, 1500));
        }
      }
      if (current) {
        setOpenedThread({
          given: wantedThread.id,
          thread: {
            id: generateMessageId(),
            messages: [],
            onStarted: wantedThread.onStarted,
          },
          said: THREAD_WORDS.notOpened(failure),
        });
      }
    })();
    return () => {
      current = false;
    };
    // By the thread's id: its object is the host's.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    wantedThread?.id,
    wantedThread?.fromRuntime,
    baseUrl,
    resolvedAgentId,
    runtimeToken,
    agentUid,
  ]);
  const chatThread = wantedThread?.fromRuntime
    ? openedThread?.given === wantedThread.id
      ? openedThread.thread
      : undefined
    : wantedThread;
  const threadSaid =
    wantedThread?.fromRuntime && openedThread?.given === wantedThread.id
      ? openedThread.said
      : '';

  /*
   * The thread's menu: the `agent.session.action` entries of the
   * Reactor registered on the page, for the session the thread is — the
   * uid the next message goes to, as the chat says it (`onSendReady`'s
   * `thread`), kept here so the menu follows the header's +.
   */
  const reactor = useOptionalReactorPlatform();
  const [threadId, setThreadId] = useState<string>(chatThread?.id ?? '');
  const hostSendReadyRef = useRef(onSendReady);
  hostSendReadyRef.current = onSendReady;
  const handleSendReady = useCallback<
    NonNullable<ChatBaseProps['onSendReady']>
  >(controls => {
    if (controls) {
      setThreadId(controls.thread());
    }
    hostSendReadyRef.current?.(controls);
  }, []);
  const threadForBase = useMemo<ResumedThread | undefined>(
    () =>
      chatThread
        ? {
            ...chatThread,
            onStarted: started => {
              setThreadId(started);
              chatThread.onStarted?.(started);
            },
          }
        : undefined,
    [chatThread],
  );
  const [actionSaid, setActionSaid] = useState('');
  const sessionsClient = useMemo(
    () =>
      agentSessionsClient({
        baseUrl,
        agentUid,
        getAccessToken: () => runtimeToken,
        fetch: (input, init) => fetch(input, init),
      }),
    [baseUrl, agentUid, runtimeToken],
  );
  const sessionActionsRef = useRef(sessionActions);
  sessionActionsRef.current = sessionActions;
  const sessionContext = useMemo<SessionActionContext>(
    () => ({
      client: sessionsClient,
      say: sentence => {
        setActionSaid(sentence);
        sessionActionsRef.current?.onSaid?.(sentence);
      },
      openThread: uid => {
        setActionThread({ id: uid, messages: [], fromRuntime: true });
        sessionActionsRef.current?.onOpenThread?.(uid);
      },
      ...(sessionActionsRef.current?.download
        ? { download: sessionActionsRef.current.download }
        : {}),
      ...(sessionActionsRef.current?.choose
        ? { choose: sessionActionsRef.current.choose }
        : {}),
      ...(sessionActionsRef.current?.pickFile
        ? { pickFile: sessionActionsRef.current.pickFile }
        : {}),
    }),
    [sessionsClient],
  );
  const describeSession = useCallback(
    (uid: string) => sessionsClient.described(uid),
    [sessionsClient],
  );
  const menuDrawn = Boolean(sessionActions && reactor);
  // The agent's own UI and its components' (`agentUiIdsOf`), by id.
  // The servers the runtime starts for it (starting, started or failed to
  // start: in use); one removed takes its UI with it.
  const runningKey = mcpStatusData?.initialized
    ? (mcpStatusData.servers ?? [])
        .filter(server => server.status !== 'none')
        .map(server => server.id)
        .sort()
        .join(',')
    : undefined;
  const uiChoices = useMemo<AgentUiChoice[]>(
    () =>
      givenUiPlugins
        ? givenUiPlugins.map(plugin => ({
            plugin,
            placement: placementOf({ plugin }),
          }))
        : agentUiChoicesOf(uiAgentSpecId, {
            running:
              runningKey === undefined
                ? undefined
                : runningKey.split(',').filter(Boolean),
          }),
    [givenUiPlugins, uiAgentSpecId, runningKey],
  );
  const uiPluginsKey = uiChoices
    .map(choice => `${choice.plugin}@${choice.placement}`)
    .join(',');
  // Where each chrome UI goes (`header`, `toolbar`, `footer`, `banner`).
  const uiChrome = useMemo(
    () => agentUiChromeOf(uiChoices, { anonymous: uiPluginsAnonymous }),
    [uiChoices, uiPluginsAnonymous],
  );
  // What the agent's UI offers to ask: in place of the chat's own openers,
  // as an Agent workspace does with what is contributed.
  const chatLanguage = useChatLanguage();
  const uiOpeners = useMemo(
    () =>
      agentUiOpenersOf(uiChoices, chatLanguage, {
        anonymous: uiPluginsAnonymous,
      }).map(({ text, message, ...item }) => ({
        ...item,
        title: text,
        message: message ?? text,
      })),
    [uiChoices, chatLanguage, uiPluginsAnonymous],
  );
  // This chat's answered calls, for its chrome to read.
  const toolResults = useMemo(() => new ToolResultsStore(), []);
  const chromeOf = (placement: ChromePlacement) => {
    const ids = uiChrome[placement].filter(id => id !== 'browser-session');
    return ids.length > 0 ? (
      <Box
        display="inline-flex"
        alignItems="center"
        gap={1}
        flexWrap="wrap"
        data-chat-ui-placement={placement}
      >
        {ids.map(id => {
          const Chrome = AGENT_UI_PLUGINS[id]?.Chrome;
          return Chrome ? (
            <Chrome
              key={id}
              placement={placement}
              agentSpecId={uiAgentSpecId}
              settings={
                uiChoices.find(choice => choice.plugin === id)?.settings
              }
            />
          ) : null;
        })}
      </Box>
    ) : null;
  };
  const sessionPlace = useMemo(
    () =>
      (browserSessions || uiChrome.header.includes('browser-session')) &&
      baseUrl
        ? {
            serverUrl: baseUrl,
            ...(runtimeToken ? { token: runtimeToken } : {}),
          }
        : undefined,
    [browserSessions, uiChrome, baseUrl, runtimeToken],
  );
  /*
   * The agent's own UI plugins (`uiPlugins`), on a platform of this chat's:
   * built once per list, started so their renderers and bindings register.
   */
  const agentUiPlatform = useMemo(() => {
    // The message UIs: their cards drawn where their tools land.
    const plugins = agentUiPluginsFor(
      uiChoices.filter(choice => choice.placement === 'message'),
      { anonymous: uiPluginsAnonymous },
    );
    return plugins.length > 0 ? buildReactorFromPlugins(plugins) : null;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [uiPluginsKey, uiPluginsAnonymous]);
  useEffect(() => {
    void agentUiPlatform?.start();
  }, [agentUiPlatform]);
  // To a visitor, what needs their own connection, locked: *Sign in to
  // LinkedIn*… — of every server and skill the spec names, whatever runs
  // (a visitor's runtime never runs those).
  const lockedUi = useMemo(
    () =>
      uiPluginsAnonymous
        ? lockedUiOf(
            givenUiPlugins ? uiChoices : agentUiChoicesOf(uiAgentSpecId),
          )
        : [],
    [uiChoices, uiPluginsAnonymous, givenUiPlugins, uiAgentSpecId],
  );
  /*
   * The header's toolbar items (a primer-addons `Toolbar`): each header
   * chrome UI of the agent's, each locked UI a visitor could sign in for, the
   * browser-session button, the host's actions and the session menu — one
   * item each, so a narrow chat moves them into the "…" menu one by one. The
   * plugins' chips leave first (`priority: -1`); the host's actions and the
   * session menu stay (`pinned`).
   */
  const headerItems = useMemo<ToolbarItem[]>(() => {
    const items = uiChromeHeaderItems(uiChrome.header, lockedUi);
    if (sessionPlace) {
      items.push({
        key: 'browser-session',
        type: 'custom',
        render: () => <BrowserSessionButton place={sessionPlace} />,
      });
    }
    if (headerActions) {
      items.push({
        key: 'host-actions',
        type: 'custom',
        pinned: true,
        render: () => headerActions,
      });
    }
    if (menuDrawn) {
      items.push({
        key: 'session-actions',
        type: 'custom',
        pinned: true,
        render: () => (
          <SessionActionsMenu
            uid={threadId || chatThread?.id || undefined}
            describe={describeSession}
            context={sessionContext}
          />
        ),
      });
    }
    return items;
  }, [
    menuDrawn,
    sessionPlace,
    uiChrome,
    lockedUi,
    headerActions,
    threadId,
    chatThread?.id,
    describeSession,
    sessionContext,
  ]);

  const headerButtons = useMemo(
    () => ({
      showNewChat: showNewChatButton,
      showClear: showClearButton,
      onNewChat: handleNewChat,
    }),
    [showNewChatButton, showClearButton],
  );

  const avatarConfig = useMemo(() => ({ showAvatars: true }), []);

  // Render error state
  if (error) {
    return (
      <ThemeProvider>
        <QueryClientProvider client={queryClient}>
          <Box
            className={className}
            display="flex"
            flexDirection="column"
            alignItems="center"
            justifyContent="center"
            height={height}
            p={4}
            bg="canvas.default"
          >
            <AlertIcon size={48} />
            <Text sx={{ mt: 3, color: 'danger.fg', fontSize: 2 }}>
              Connection Error
            </Text>
            <Text sx={{ mt: 1, color: 'fg.muted', fontSize: 1 }}>{error}</Text>
            <Button
              variant="primary"
              sx={{ mt: 3 }}
              leadingVisual={SyncIcon}
              onClick={handleReconnect}
            >
              Retry
            </Button>
          </Box>
        </QueryClientProvider>
      </ThemeProvider>
    );
  }

  // Render loading state
  if (isInitializing || !protocolConfig) {
    return (
      <ThemeProvider>
        <QueryClientProvider client={queryClient}>
          <Box
            className={className}
            display="flex"
            flexDirection="column"
            alignItems="center"
            justifyContent="center"
            height={height}
            p={4}
            bg="canvas.default"
          >
            <Spinner size="large" />
            <Text sx={{ mt: 3, color: 'fg.muted' }}>
              Connecting to {transportName.toUpperCase().replace('-', ' ')}{' '}
              agent...
            </Text>
          </Box>
        </QueryClientProvider>
      </ThemeProvider>
    );
  }

  return (
    <ToolResultsContext.Provider value={toolResults}>
      <AgentUiPlatformContext.Provider value={agentUiPlatform}>
        <ThemeProvider>
          <QueryClientProvider client={queryClient}>
            <Box
              className={className}
              position="relative"
              height={height}
              bg="canvas.default"
              display="flex"
              flexDirection="column"
            >
              {/* Agent details view - shown/hidden via CSS to preserve chat state */}
              <Box
                display={showDetails ? 'flex' : 'none'}
                flexDirection="column"
                height="100%"
              >
                <AgentDetails
                  name={title || 'AI Agent'}
                  icon={brandIcon}
                  protocol={transportName}
                  url={protocolConfig?.endpoint || baseUrl}
                  messageCount={messageCount}
                  agentId={agentId}
                  apiBase={baseUrl}
                  authToken={runtimeToken}
                  identityProviders={identityProviders}
                  onIdentityConnect={onIdentityConnect}
                  onIdentityDisconnect={onIdentityDisconnect}
                  onBack={handleBackFromDetails}
                  mcpStatusData={mcpStatusData}
                  codemodeStatusData={codemodeStatusData}
                />
              </Box>
              {/* Chat view - shown/hidden via CSS to preserve message state */}
              <Box
                display={showDetails ? 'none' : 'flex'}
                flexDirection="column"
                height="100%"
              >
                {/* Error banner for sandbox/connection issues */}
                {errorBanner && (
                  <Box
                    display="flex"
                    alignItems="center"
                    gap={2}
                    px={3}
                    py={2}
                    bg={
                      errorBanner.variant === 'warning'
                        ? 'attention.subtle'
                        : 'danger.subtle'
                    }
                    borderBottom="1px solid"
                    borderColor={
                      errorBanner.variant === 'warning'
                        ? 'attention.muted'
                        : 'danger.muted'
                    }
                  >
                    <AlertIcon
                      size={16}
                      fill={
                        errorBanner.variant === 'warning'
                          ? 'attention.fg'
                          : 'danger.fg'
                      }
                    />
                    <Text
                      sx={{
                        fontSize: 1,
                        color:
                          errorBanner.variant === 'warning'
                            ? 'attention.fg'
                            : 'danger.fg',
                        flex: 1,
                      }}
                    >
                      {errorBanner.message}
                    </Text>
                  </Box>
                )}
                {threadSaid || actionSaid ? (
                  // What opening the thread, or a menu entry, said: a refusal
                  // as the runtime said it, a swap's sentence — until dismissed.
                  <Box
                    display="flex"
                    alignItems="center"
                    gap={2}
                    px={3}
                    py={2}
                    bg="attention.subtle"
                    borderBottom="1px solid"
                    borderColor="attention.muted"
                    data-testid="chat-thread-said"
                  >
                    <Text sx={{ fontSize: 1, color: 'attention.fg', flex: 1 }}>
                      {actionSaid || threadSaid}
                    </Text>
                    <Button
                      size="small"
                      variant="invisible"
                      onClick={() => setActionSaid('')}
                    >
                      Dismiss
                    </Button>
                  </Box>
                ) : null}
                {opening ? (
                  <Text
                    as="p"
                    role="status"
                    sx={{ m: 0, p: 3, fontSize: 1, color: 'fg.muted' }}
                  >
                    {THREAD_WORDS.opening}
                  </Text>
                ) : (
                  <ChatBase
                    // Another thread is another conversation: remounted on its id.
                    key={chatThread?.id ?? 'own'}
                    thread={threadForBase}
                    onSendReady={handleSendReady}
                    onToolCallUpdate={onToolCallUpdate}
                    title={title}
                    subtitle={subtitle}
                    brandIcon={brandIcon}
                    showHeader={showHeader}
                    protocol={protocolConfig}
                    placeholder={placeholder}
                    description={description}
                    suggestions={uiOpeners.length > 0 ? uiOpeners : suggestions}
                    submitOnSuggestionClick={submitOnSuggestionClick}
                    autoFocus={autoFocus}
                    runtimeId={runtimeId}
                    historyEndpoint={historyEndpoint}
                    pendingPrompt={pendingPrompt}
                    showInformation={showInformation}
                    onInformationClick={handleInformationClick}
                    headerContent={
                      headerContent || uiChrome.banner.length > 0 ? (
                        <>
                          {headerContent}
                          {chromeOf('banner')}
                        </>
                      ) : undefined
                    }
                    headerLeading={headerLeading}
                    footerContent={chromeOf('footer') ?? undefined}
                    toolbarExtras={chromeOf('toolbar') ?? undefined}
                    headerItems={headerItems}
                    showModelSelector={showModelSelector}
                    showToolsMenu={showToolsMenu}
                    showInput={showInput}
                    disableInputPrompt={disableInputPrompt}
                    disabled={disabled}
                    disableReason={disableReason}
                    overlay={overlay}
                    launching={launching}
                    launchingMessage={launchingMessage}
                    autoConnect={autoConnect}
                    showSkillsMenu={showSkillsMenu}
                    showTokenUsage={showTokenUsage}
                    codemodeEnabled={codemodeEnabled}
                    onToggleCodemode={onToggleCodemode}
                    initialModel={initialModel}
                    availableModels={availableModels}
                    mcpServers={mcpServers}
                    initialSkills={initialSkills}
                    connectedIdentities={identitiesForChat}
                    onNewChat={handleNewChat}
                    onMessagesChange={handleMessagesChange}
                    headerButtons={headerButtons}
                    avatarConfig={avatarConfig}
                    backgroundColor="canvas.default"
                    focusTrigger={focusTrigger}
                    chatViewMode={chatViewMode}
                    onChatViewModeChange={onChatViewModeChange}
                    frontendTools={frontendTools}
                    webmcp={webmcp}
                    enableEphemeralNotebook={enableEphemeralNotebook}
                    enableEphemeralDocument={enableEphemeralDocument}
                    initialEphemeralSurfaceMode={initialEphemeralSurfaceMode}
                    onEphemeralSurfaceModeChange={onEphemeralSurfaceModeChange}
                    collapsed={collapsed}
                    onExpandFromCollapsed={onExpandFromCollapsed}
                    ephemeralNotebookToolbar={ephemeralNotebookToolbar}
                    ephemeralNotebookToolbarExtraItems={
                      ephemeralNotebookToolbarExtraItems
                    }
                    ephemeralDocumentToolbarExtraItems={
                      ephemeralDocumentToolbarExtraItems
                    }
                    ephemeralNotebookCollaborationProvider={
                      ephemeralNotebookCollaborationProvider
                    }
                    ephemeralNotebookCollaborationDocumentId={
                      ephemeralNotebookCollaborationDocumentId
                    }
                    ephemeralDocumentCollaboration={
                      ephemeralDocumentCollaboration
                    }
                    ephemeralRuntimeOverride={ephemeralRuntimeOverride}
                    onToolCallStart={onToolCallStart}
                    onToolCallComplete={onToolCallComplete}
                    hideMessagesAfterToolUI={hideMessagesAfterToolUI}
                    contextSnapshot={contextSnapshot}
                    mcpStatusData={mcpStatusData}
                    sandboxStatusData={sandboxStatusData}
                    kernel={kernel}
                    kernelIndicatorPlacement={kernelIndicatorPlacement}
                    kernelIndicatorPosition={kernelIndicatorPosition}
                    kernelEnvironmentName={kernelEnvironmentName}
                    kernelCpu={kernelCpu}
                    kernelMemory={kernelMemory}
                    kernelGpu={kernelGpu}
                    themeVariant={themeVariant}
                    colorMode={colorMode}
                    showToolApprovalBanner={showToolApprovalBanner}
                    pendingApprovals={pendingApprovals}
                    onApproveApproval={onApproveApproval}
                    onRejectApproval={onRejectApproval}
                    disableInternalJupyterTheme={disableInternalJupyterTheme}
                  />
                )}
              </Box>
            </Box>
          </QueryClientProvider>
        </ThemeProvider>
      </AgentUiPlatformContext.Provider>
    </ToolResultsContext.Provider>
  );
}

export default Chat;
