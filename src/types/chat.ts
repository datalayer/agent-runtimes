/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Type definitions for the ChatBase component and its sub-components.
 *
 * @module types/chat
 */

import type { ToolbarItem } from '@datalayer/primer-addons';
import type { ComponentType, ReactNode } from 'react';
import type {
  ICollaborationProvider,
  KernelIndicatorPosition,
} from '@datalayer/jupyter-react';
import type { ChatMessage, MessageHandler } from './messages';
import type { Protocol, ProtocolConfig } from './protocol';
import type { OtelLiveTracer } from '@datalayer/core/lib/otel/live';
import type { McpServerSelection } from './inference';
import type { MCPServerTool } from './mcp';
import type { AgentRuntimeConfig } from './config';
import type { AgentUploadsSpec } from './agentspecs';
import type { PresentPerson } from '../portable/sessionPresence';
import type { SessionChange } from '../chat/base/sessionChanges';
import type { ContextSnapshotData } from './context';
import type { InputPromptVariant } from '../chat/prompt/InputPromptBase';
import type { MentionableAgent } from '../chat/prompt/plugins/AgentMentionPlugin';
import type { PromptCommand } from '../chat/prompt/plugins/CommandPlugin';
import type { Icon } from '@primer/octicons-react';

/** One agent a chat may address, as its controls need it. */
export interface FooterAgent {
  id: string;
  name: string;
  description?: string;
  emoji?: string;
  /** The octicon its agentspec asked for, resolved by whoever built the list. */
  icon?: Icon;
}
import type { SandboxWsStatus } from './sandbox';
import type { FrontendToolDefinition } from './tools';
import type { PoweredByTagProps } from '../chat/display/PoweredByTag';
import type { EphemeralRuntimeOverride } from '../chat/notebook/EphemeralNotebook';
import type { EphemeralDocumentCollaboration } from '../chat/document/EphemeralDocument';
import type { ChatVoice } from '../voice';

// ---------------------------------------------------------------------------
// Tool invocation hooks
// ---------------------------------------------------------------------------

/**
 * Context passed to tool-call pre-hooks.
 * Fires when a tool call starts executing (backend or frontend).
 */
export interface ToolCallStartContext {
  /** The tool name as declared by the agent */
  toolName: string;
  /** Unique identifier for this tool invocation */
  toolCallId: string;
  /** Arguments passed to the tool */
  args: Record<string, unknown>;
}

/**
 * Context passed to tool-call post-hooks.
 * Fires when a tool result is received.
 */
export interface ToolCallCompleteContext {
  /** The tool name as declared by the agent */
  toolName: string;
  /** Unique identifier for this tool invocation */
  toolCallId: string;
  /** Arguments that were passed to the tool */
  args: Record<string, unknown>;
  /** The tool result (may be a string, object, or undefined on error) */
  result: unknown;
  /** Final status of the tool invocation */
  status: DisplayToolCallStatus;
  /** Error message, if the tool call failed */
  error?: string;
}

/**
 * A tool call said again while it runs: a native agent's
 * terminal output so far, a diff as it grows — the display its update
 * carries (`datalayer.harness.tool_call`), handed to the host as
 * the stream brings it, before `onToolCallComplete`.
 */
export interface ToolCallUpdateContext {
  /** The tool name as declared by the agent */
  toolName: string;
  /** Unique identifier for this tool invocation */
  toolCallId: string;
  /** Arguments passed to the tool, as far as they are known */
  args: Record<string, unknown>;
  /** The display the update carries, read strictly (`portable/displays`) */
  display: import('../portable/displays').ProtocolDisplay;
}

// ---------------------------------------------------------------------------
// View mode
// ---------------------------------------------------------------------------

/**
 * View mode for the chat component.
 * - 'floating': Full-height floating panel (pinned to the right edge with offset)
 * - 'floating-small': Standard floating popup
 * - 'floating-draggable': The popup with a handle, movable anywhere in the viewport
 * - 'sidebar': Docked sidebar panel — offered only where the host has a mount point for it
 */
export type ChatViewMode =
  | 'floating'
  | 'floating-small'
  | 'floating-draggable'
  | 'assistant'
  | 'sidebar';

/**
 * Companion "ephemeral surface" shown next to the chat.
 * - 'none': chat only, no companion surface
 * - 'notebook': in-memory Jupyter notebook
 * - 'document': in-memory Lexical rich-text document
 */
export type EphemeralSurfaceMode = 'none' | 'notebook' | 'document';

export type EphemeralNotebookToolbarComponent = ComponentType<any>;

// ---------------------------------------------------------------------------
// Tool call types
// ---------------------------------------------------------------------------

/**
 * Tool call status for tool rendering
 */
export type DisplayToolCallStatus =
  'inProgress' | 'executing' | 'complete' | 'error';

/**
 * Response callback type for human-in-the-loop interactions
 */
export type RespondCallback = (result: unknown) => void;

/**
 * A tool call, as the chat hands it to the renderer a Reactor plugin
 * contributed for it (`ReactorDisplay`'s `context`).
 */
export interface ToolCallRenderContext {
  /** Tool call ID */
  toolCallId: string;
  /** Tool name (e.g., "get_weather") */
  toolName: string;
  /** Alias for toolName */
  name: string;
  /** Tool arguments (may be incomplete during 'inProgress' status) */
  args: Record<string, unknown>;
  /** Tool result (only available when status is 'complete') */
  result?: unknown;
  /** Tool call status */
  status: DisplayToolCallStatus;
  /** Error message if status is 'error' */
  error?: string;
  /**
   * What the chat would have drawn for this tool call by itself.
   *
   * A renderer composes with it — `<>{defaultUI}<MyPanel /></>` — or falls
   * back to it for a status it does not draw (a failed call, one still
   * running).
   */
  defaultUI?: ReactNode;
  /**
   * Callback to send response back to the agent (human-in-the-loop).
   * Only available when status is 'executing'.
   * Calling this resolves the tool call with the provided result.
   */
  respond?: RespondCallback;
}

/**
 * Internal type for tracking tool calls in messages
 */
export interface ToolCallMessage {
  id: string;
  type: 'tool-call';
  toolCallId: string;
  toolName: string;
  args: Record<string, unknown>;
  result?: unknown;
  status: DisplayToolCallStatus;
  error?: string;
  /** Infrastructure/execution error message */
  executionError?: string;
  /** Code error details (Python exception) */
  codeError?: {
    name: string;
    value: string;
    traceback?: string;
  };
  /** Exit code when code called sys.exit() */
  exitCode?: number | null;
  /**
   * What the tool does, in its runtime's own words (`Asking Accounting…`):
   * shown in place of its arguments' summary.
   */
  summary?: string;
}

/**
 * Union type for all displayable items in the chat
 */
export type DisplayItem = ChatMessage | ToolCallMessage;

// ---------------------------------------------------------------------------
// Suggestion
// ---------------------------------------------------------------------------

/**
 * Suggestion item for quick actions
 */
export interface Suggestion {
  /** Display title for the suggestion */
  title: string;
  /** Message to send when clicked */
  message: string;
  /** What it does, in a line: with it or an icon, a larger choice than a chip. */
  description?: string;
  /** Its icon, an octicon. */
  Icon?: ComponentType<{ size?: number }>;
  /**
   * A heading this opener is offered under, where a surface draws headings.
   *
   * Ungrouped openers come first, as one row; each group follows as a block
   * of its own with its name on it. A team's openers are the first kind and
   * the addressed member's own are the second, so a person sees what the
   * team can be asked and, under it, what this member in particular can.
   */
  group?: string;
}

// ---------------------------------------------------------------------------
// Configuration types
// ---------------------------------------------------------------------------

/**
 * Avatar configuration
 */
export interface AvatarConfig {
  /** User avatar icon or image */
  userAvatar?: ReactNode;
  /** Assistant avatar icon or image */
  assistantAvatar?: ReactNode;
  /** System avatar icon or image */
  systemAvatar?: ReactNode;
  /** Avatar size in pixels */
  avatarSize?: number;
  /** User avatar background color */
  userAvatarBg?: string;
  /** Assistant avatar background color */
  assistantAvatarBg?: string;
  /** Show avatars */
  showAvatars?: boolean;
}

/**
 * Header button configuration
 */
export interface HeaderButtonsConfig {
  /** Show new chat button */
  showNewChat?: boolean;
  /** Show clear button */
  showClear?: boolean;
  /** Show settings button */
  showSettings?: boolean;
  /** Callback when new chat clicked */
  onNewChat?: () => void;
  /** Callback when clear clicked */
  onClear?: () => void;
  /** Callback when settings clicked */
  onSettings?: () => void;
}

/** The elements of an empty state a host may leave out; all are drawn by default. */
export interface EmptyStateShow {
  /** The icon (an agent's face, or the brand's). */
  icon?: boolean;
  /** The name: the empty state's title. */
  name?: boolean;
  /** The description under the name. */
  description?: boolean;
  /** The openers, as chips. */
  suggestions?: boolean;
}

/**
 * Empty state configuration
 */
export interface EmptyStateConfig {
  /**
   * Which of the empty state's elements are drawn: the icon, the name, the
   * description and the suggestions. Each is drawn unless said `false`.
   */
  show?: EmptyStateShow;
  /** Custom empty state icon */
  icon?: ReactNode;
  /** Empty state title */
  title?: string;
  /** Empty state subtitle */
  subtitle?: string;
  /** Custom empty state renderer */
  render?: () => ReactNode;
  /**
   * The empty state in levels, each with its own openers.
   *
   * A workspace running a team introduces two things, not one: the team —
   * its name, what it is for, what it can be asked — and, under it, the
   * member being addressed with what that member in particular offers. Each
   * level is a section; the openers whose `group` is the section's are drawn
   * under it. Given, this replaces `icon`, `title` and `subtitle`.
   */
  sections?: EmptyStateSection[];
}

/** One level of an empty state: a heading, and the openers grouped under it. */
export interface EmptyStateSection {
  /** The `group` of the suggestions this section draws. */
  group: string;
  icon?: ReactNode;
  title: string;
  subtitle?: string;
}

// ---------------------------------------------------------------------------
// Model / Tool / MCP configuration
// ---------------------------------------------------------------------------

/**
 * Model configuration
 */
export interface ModelConfig {
  id: string;
  name: string;
  builtinTools?: string[];
  isAvailable?: boolean;
  /**
   * Why this model cannot be picked, when it cannot.
   *
   * "Missing API key" is right for a provider whose key is not set and wrong
   * for a model this deployment is not entitled to.
   */
  unavailableReason?: string;
}

/**
 * MCP Server configuration from backend
 */
export interface MCPServerConfig {
  id: string;
  name: string;
  description?: string;
  url?: string;
  enabled: boolean;
  tools: MCPServerTool[];
  command?: string;
  args?: string[];
  requiredEnvVars?: string[];
  isAvailable?: boolean;
  transport?: string;
  isConfig?: boolean;
  isRunning?: boolean;
  /** The icon, `<package>:<name>` (agentspecs.marks), as the runtime's catalogue says it. */
  icon?: string;
  /** Drawn where there is no icon. */
  emoji?: string;
  /**
   * Why its tools' approval cannot be switched in the chat; none when it can.
   * A server that decides itself what asks the person says so here.
   */
  approvalLocked?: string;
}

/**
 * An MCP server the chat's host holds itself, for an agent with no runtime
 * (its loop runs in the page): the host connects to it and hands the agent
 * its tools, and says here what the footer's MCP menu shows of it — its
 * name, its connection, its tools. The chat keeps which of its tools the
 * conversation has on, and offers the model the others of the agent's tools
 * only (`ChatBaseProps.hostMcpServers`).
 */
export interface HostMcpServer extends MCPServerConfig {
  /** Its connection, as the host holds it. */
  state: 'starting' | 'started' | 'failed';
  /** Why it failed, in a sentence the menu shows. */
  reason?: string;
  /**
   * Its tools that may ask the person before they act, as the server
   * decides; the others run without asking.
   */
  asks: string[];
}

// ---------------------------------------------------------------------------
// Data types
// ---------------------------------------------------------------------------

// ---------------------------------------------------------------------------
// ChatCommonProps — shared base for all Chat* wrapper components
// ---------------------------------------------------------------------------

/**
 * Common props shared by all Chat wrapper components
 * (Chat, ChatFloating, ChatSidebar, ChatStandalone, ChatPopupStandalone).
 *
 * These props represent the public API surface that consumers interact with.
 * Wrapper components forward most of them to ChatBase and translate others
 * (e.g. `showNewChatButton` → `headerButtons.showNewChat`).
 *
 * Each wrapper extends this interface with component-specific props
 * (e.g. `position`, `defaultOpen`, `width` for floating variants).
 *
 * Use `panelProps` as an escape hatch to pass any ChatBase prop not
 * directly surfaced in this interface.
 */
export interface ChatCommonProps {
  // ============ Protocol / Connection ============

  /**
   * Protocol type or full configuration.
   *
   * When a `Protocol` string is provided (e.g. `'vercel-ai'`), it is forwarded
   * to ChatBase. When a full `ProtocolConfig` object is provided, it is used
   * directly.
   *
   * @default 'vercel-ai'
   */
  protocol?: Protocol | ProtocolConfig;

  /**
   * Use Zustand store for state management instead of protocol endpoint.
   * @default true
   */
  useStore?: boolean;

  // ============ Display ============

  /** Chat title */
  title?: string;

  /** Chat subtitle (rendered under the title in the header) */
  subtitle?: string;

  /** Description shown in empty state */
  description?: string;

  /** Show header */
  showHeader?: boolean;

  /** Show input area */
  showInput?: boolean;

  /** Keep input visible but disabled */
  disableInputPrompt?: boolean;
  /**
   * Which editor the prompt uses — `'text'` (default) or `'lexical'`.
   *
   * There is one prompt component; this picks the editor inside it. Lexical
   * is the one with the `@` menu, so a chat offering agents to address needs
   * it.
   */
  promptVariant?: InputPromptVariant;
  /** Agents the prompt may address by typing `@`. Lexical only. */
  mentionableAgents?: MentionableAgent[];
  /**
   * Whether the prompt offers a chooser for who answers.
   *
   * True by default, and shown for a single agent as much as for several: the
   * control is a label before it is a switch, and in a chat with one agent
   * nothing else on screen says which one.
   */
  showAgentsMenu?: boolean;
  /** Who may answer. Defaults to the agent this chat is talking to. */
  agents?: FooterAgent[];
  /** Who is answering now. */
  selectedAgentId?: string;
  /** Address somebody else. */
  onSelectAgent?: (agentId: string) => void;

  /**
   * Whether the chat can be used at all.
   *
   * Different from `launching`, which says "not yet": this says "not here".
   * A sandbox with no agent behind it has nothing to chat with, and the honest answer
   * is to show the chat as it will look and say why it is off, rather than
   * hide it and leave the person wondering where it went.
   *
   * The input and the selectors go dead; the header stays readable.
   */
  disabled?: boolean;

  /**
   * Why the chat is off, in the person's terms — "No agent in browser mode".
   *
   * Shown in the header beside the title, because that is where someone looks
   * when a control does not respond. Ignored unless `disabled` is true.
   */
  disableReason?: string;

  /**
   * Whether the underlying agent runtime is still launching. When true, the
   * chat shell is rendered with the input and controls disabled and a spinner
   * overlay is shown, so the plain chat view appears as soon as the agent
   * starts being created and stays interactive-disabled until it is ready.
   */
  launching?: boolean;

  /**
   * Optional message shown next to the spinner while `launching` is true.
   */
  launchingMessage?: ReactNode;

  /**
   * Optional overlay rendered above the chat surface (messages + input).
   * Use this to show a gating UI such as a sign-in form for anonymous users
   * while keeping the chat visible and its controls disabled behind it.
   */
  overlay?: ReactNode;

  /** Custom class name */
  className?: string;

  /** Children to render in the messages area */
  children?: ReactNode;

  /** Custom brand icon for header / empty state */
  brandIcon?: ReactNode;

  /** Input placeholder */
  placeholder?: string;

  // ============ Header Buttons ============

  /** Show new chat button in header */
  showNewChatButton?: boolean;

  /** Show clear button in header */
  showClearButton?: boolean;

  /** Show settings button in header */
  showSettingsButton?: boolean;

  // ============ Powered By ============

  /** Show powered by tag */
  showPoweredBy?: boolean;

  /** Powered by tag props */
  poweredByProps?: Partial<PoweredByTagProps>;

  // ============ Callbacks ============

  /** Callback when settings is clicked */
  onSettingsClick?: () => void;

  /** Callback when new chat is triggered */
  onNewChat?: () => void;

  /** Callback when the component opens */
  onOpen?: () => void;

  /** Callback when the component closes */
  onClose?: () => void;

  // ============ Message Handling ============

  /**
   * Custom message handler.
   * When provided, uses this handler instead of protocol mode.
   */
  onSendMessage?: MessageHandler;

  /**
   * Enable streaming mode for custom message handler.
   * @default false
   */
  enableStreaming?: boolean;

  // ============ Model / Tool / Skill Selectors ============

  /** Show model selector */
  showModelSelector?: boolean;

  /** Show tools menu */
  showToolsMenu?: boolean;

  /** Show skills menu */
  showSkillsMenu?: boolean;

  /**
   * Show token usage bar.
   * @default true
   */
  showTokenUsage?: boolean;
  /**
   * Whether the usage bar draws its context ring.
   *
   * False by default: the ring earns its place where a person is likely to
   * fill a context window, not in every chat that reports usage.
   */
  showContextRing?: boolean;

  /** Indicate tools are accessed via Codemode meta-tools */
  codemodeEnabled?: boolean;

  /**
   * Callback fired when the user toggles codemode from the Tools menu.
   * When omitted, the toggle renders in read-only mode.
   */
  onToggleCodemode?: (enabled: boolean) => void | Promise<void>;

  /** Initial model ID to select (e.g., 'bedrock:us.anthropic.claude-sonnet-4-5-20250929-v1:0') */
  initialModel?: string;

  /**
   * Override the list of available models.
   * When provided, replaces models returned by the config endpoint.
   */
  availableModels?: ModelConfig[];

  /** MCP server selections to enable (others disabled) */
  mcpServers?: McpServerSelection[];

  /** Initial skill IDs to enable */
  initialSkills?: string[];

  // ============ Tool Rendering & Hooks ============
  //
  // Tool results are drawn by Reactor plugins: a renderer per display type
  // (`Renderers`) and the tools bound to it (`ToolBindings`), resolved for
  // each call with `resolveToolResult` (`@datalayer/reactor/ui`).

  /** Frontend tool definitions to register with the chat */
  frontendTools?: FrontendToolDefinition[];

  /**
   * Offer the chat's frontend tools to a browser's agent through WebMCP,
   * by default: each tool that says nothing of `webmcp` is registered with
   * the browser while the chat is mounted, and runs the same handler. A
   * tool's own `webmcp` decides for itself; one a person must approve is
   * never offered, and a consequential one only when it says `webmcp:
   * true`. Left out, the reactor platform's `webmcp` option decides
   * (`buildReactorFromPlugins(plugins, { webmcp: true })`), and that is off
   * by default. A browser without WebMCP ignores it.
   */
  webmcp?: boolean;

  /**
   * Show an in-memory "ephemeral notebook" next to the chat, toggled from the
   * input footer. The notebook model lives purely in memory (never persisted)
   * and its frontend tools are registered while visible. @default true
   */
  enableEphemeralNotebook?: boolean;

  /**
   * Enable the in-memory "ephemeral document" (Lexical rich-text) companion
   * surface. When enabled it appears as an option in the companion-surface
   * segmented control alongside the notebook. @default false
   */
  enableEphemeralDocument?: boolean;

  /**
   * Initial companion surface shown next to the chat. Defaults to 'notebook'
   * when `enableEphemeralNotebook` is true, otherwise 'none'.
   */
  initialEphemeralSurfaceMode?: EphemeralSurfaceMode;

  /** Controlled callback for companion surface mode changes. */
  onEphemeralSurfaceModeChange?: (mode: EphemeralSurfaceMode) => void;

  /** Collapse chat panel while keeping the ephemeral notebook visible. */
  collapsed?: boolean;

  /** Callback to reopen chat panel from collapsed notebook mode. */
  onExpandFromCollapsed?: () => void;

  /**
   * Optional toolbar component used by the ephemeral notebook.
   * Defaults to the toolbar from `@datalayer/jupyter-react` when omitted.
   */
  ephemeralNotebookToolbar?: EphemeralNotebookToolbarComponent;

  /**
   * Items added to the toolbar of the ephemeral notebook, e.g. the status of
   * the sandbox it runs on. Merged with the items of the toolbar and ordered
   * by the `order` of each item.
   */
  ephemeralNotebookToolbarExtraItems?: ToolbarItem[];

  /**
   * Items added to the toolbar of the ephemeral document, the same way as
   * {@link ChatProps.ephemeralNotebookToolbarExtraItems} for the notebook.
   */
  ephemeralDocumentToolbarExtraItems?: ToolbarItem[];

  /**
   * Optional real-time collaboration provider for the ephemeral notebook.
   * When supplied, the notebook joins a shared collaborative room so its state
   * transits over RTC (e.g. between an Agent Node and the SaaS UI) instead of
   * the tunnel. The caller owns the provider lifecycle.
   */
  ephemeralNotebookCollaborationProvider?: ICollaborationProvider;

  /**
   * Explicit collaboration room / document id for the ephemeral notebook. When
   * set it becomes the notebook id directly so multiple peers (e.g. an Agent
   * Node and the SaaS UI) share the same collaborative room and tool scope.
   */
  ephemeralNotebookCollaborationDocumentId?: string;

  /**
   * The room the ephemeral document is edited in with others (e.g. an Agent
   * Node and the platform's page): its id, and the room once its door
   * answered (`useDocumentRoom`). The id also becomes the document id, so
   * the agent's document tools work on the shared document.
   */
  ephemeralDocumentCollaboration?: EphemeralDocumentCollaboration;

  /**
   * Explicit runtime endpoint for the ephemeral notebook kernel. When set, the
   * notebook binds its kernel to this endpoint directly instead of resolving a
   * pod from the user's runtimes list — used to reach an Agent Node's Jupyter
   * server through the runtimes tunnel HTTP/WebSocket proxy.
   */
  ephemeralRuntimeOverride?: EphemeralRuntimeOverride;

  /** Pre-hook: fires when a tool call starts executing */
  onToolCallStart?: (context: ToolCallStartContext) => void;

  /** Post-hook: fires when a tool result is received */
  onToolCallComplete?: (context: ToolCallCompleteContext) => void;

  /**
   * Fires each time a running tool call's display is updated by the
   * stream (a terminal's output as it streams): a host drawing the
   * display elsewhere — an editor's terminal — follows it as it comes.
   */
  onToolCallUpdate?: (context: ToolCallUpdateContext) => void;

  // ============ Suggestions ============

  /** Suggestions to show in empty state */
  suggestions?: Suggestion[];

  /**
   * Whether to auto-submit when a suggestion is clicked.
   * @default true
   */
  submitOnSuggestionClick?: boolean;

  /**
   * Hide assistant messages that follow a rendered tool call UI.
   * @default false
   */
  hideMessagesAfterToolUI?: boolean;

  // ============ History / Persistence ============

  /** Runtime ID for conversation persistence */
  runtimeId?: string;

  /** Optional endpoint URL for fetching conversation history */
  historyEndpoint?: string;

  /** Auth token for the agent runtime */
  authToken?: string;

  /** Optional auth token for the history endpoint */
  historyAuthToken?: string;

  /**
   * A prompt to send after conversation history is loaded (sent once).
   */
  pendingPrompt?: string;

  // ============ Information ============

  /**
   * Show the information icon in the header.
   * @default false
   */
  showInformation?: boolean;

  /** Callback when the information icon is clicked */
  onInformationClick?: () => void;

  // ============ View Mode ============

  /** Current chat view mode for header segmented toggle */
  chatViewMode?: ChatViewMode;

  /** Callback when user switches chat view mode */
  onChatViewModeChange?: (mode: ChatViewMode) => void;

  /**
   * Modes the toggle shows but does not let anyone pick — the sidebar, on a
   * page that has no mount point for one. See `chat/viewModes`.
   */
  disabledViewModes?: readonly ChatViewMode[];

  // ============ External Data ============

  /** External context snapshot data for the token usage bar */
  contextSnapshot?: import('./context').ContextSnapshotData;

  /** External MCP toolsets status data */
  mcpStatusData?: import('./mcp').McpToolsetsStatusResponse | null;

  /** External codemode status data (e.g. from WebSocket stream). */
  codemodeStatusData?: import('./stream').CodemodeStatusData | null;

  /** Optional sandbox status override for immediate UI updates. */
  sandboxStatusData?: SandboxWsStatus | null;

  /** Horizontal placement for the header kernel indicator. @default 'left' */
  kernelIndicatorPlacement?: 'left' | 'center' | 'right';

  /**
   * Where the header kernel indicator's details open: `s` below it, centred
   * (the default); `se` below and to the right, for a chat whose indicator sits
   * at the left edge of a narrow panel (a sidebar), where a centred overlay is
   * cut by the panel's edge. @default 's'
   */
  kernelIndicatorPosition?: KernelIndicatorPosition;

  /**
   * Live kernel connection of the companion notebook/document sandbox.
   * When provided, it is forwarded to the chat header's `<KernelIndicator>`
   * so the indicator reflects the surface's runtime.
   */
  kernel?:
    import('@jupyterlab/services/lib/kernel/kernel').IKernelConnection | null;

  /**
   * Optional environment name displayed in the chat header's kernel
   * indicator details (e.g. the agent's local sandbox name). Defaults to
   * the indicator's own "browser-runtime" placeholder when omitted.
   */
  kernelEnvironmentName?: string;

  /** Optional CPU info displayed in the chat header's kernel indicator. */
  kernelCpu?: string;

  /** Optional memory info displayed in the chat header's kernel indicator. */
  kernelMemory?: string;

  /** Optional GPU info displayed in the chat header's kernel indicator. */
  kernelGpu?: string;

  /** Optional theme variant override for companion notebook/document surfaces. */
  themeVariant?: string;

  /** Optional color mode override for companion notebook/document surfaces. */
  colorMode?: 'light' | 'dark' | 'auto';

  /**
   * Disable ChatBase's internal JupyterReactTheme wrapper.
   * Use this when the host page already provides a JupyterReactTheme boundary.
   * @default false
   */
  disableInternalJupyterTheme?: boolean;

  // ============ Tool Approval Banner ============

  /**
   * Whether to render the top-of-chat tool approval banner when there are
   * pending approvals. @default true
   */
  showToolApprovalBanner?: boolean;

  /** Pending tool approval requests to render in the top banner. */
  pendingApprovals?: import('../chat/tools').PendingApproval[];

  /** Called when the user approves a pending request. */
  onApproveApproval?: (
    approvalId: string,
    note?: string,
  ) => void | Promise<boolean | void>;

  /** Called when the user rejects a pending request. */
  onRejectApproval?: (
    approvalId: string,
    note?: string,
  ) => void | Promise<boolean | void>;

  // ============ Header Content ============

  /** Custom header content (rendered below title row) */
  headerContent?: ReactNode;

  /**
   * What leads the title row, before the agent's face and name: a control
   * for what stands on the leading edge of the chat (the workspace's left
   * panel's toggle).
   */
  headerLeading?: ReactNode;

  /** Custom header actions (rendered in title row, right side) */
  headerActions?: ReactNode;

  /**
   * Items of the header's toolbar (a primer-addons `Toolbar`), beside the
   * chat's own controls: what the agent's UI plugins and the host add to the
   * title bar, each its own item, so what does not fit moves into the "…"
   * menu one item at a time. `pinned` keeps one on the bar; `priority`
   * orders who leaves first (the plugins' chips: -1).
   */
  headerItems?: ToolbarItem[];

  // ============ Misc ============

  /** Auto-focus the input on mount */
  autoFocus?: boolean;

  /** Callback for state updates */
  onStateUpdate?: (state: unknown) => void;

  /**
   * Additional ChatBase props (escape hatch).
   * Props set here are spread onto ChatBase as overrides.
   */
  panelProps?: Partial<ChatBaseProps>;
}

// ---------------------------------------------------------------------------
// ChatBase props
// ---------------------------------------------------------------------------

/**
 * ChatBase props
 */
/** Properties laid over a theme's own, by mode. */
export type ThemeOverrides = {
  light?: Record<string, string>;
  dark?: Record<string, string>;
};

/**
 * A conversation the chat goes on with: an embedded
 * agent's session, reattached after its page reloaded.
 */
export type ResumedThread = {
  /** Its id, AG-UI's `threadId`: the session's uid. */
  id: string;
  /** What it holds already; none for a new one. */
  messages: ChatMessage[];
  /**
   * Opened from a person's history: its conversation is read
   * from the runtime the agent's chat runs on as the chat mounts —
   * held there, else resumed from its record — in place of `messages`.
   */
  fromRuntime?: boolean;
  /**
   * Told the thread a message is first sent on — this one, or a new one
   * after the header's + — so that its host keeps it. A stable function.
   */
  onStarted?: (threadId: string) => void;
};

export interface ChatBaseProps {
  /**
   * What the composer's paper clip takes: the agent's `interface.uploads`.
   * The default kinds (`DEFAULT_UPLOADS`: images, recordings, PDFs, text
   * files) unless said; `null` offers no paper clip. Offered only where the
   * chat can carry a file: a conversation with an upload route
   * (`protocol.uiFiles`), else AG-UI, the files in the message itself.
   */
  uploads?: AgentUploadsSpec | null;
  /**
   * The largest file attached in the composer (picked, dropped or pasted),
   * in bytes. A larger one is not attached: a chip says it is too large,
   * its size and this limit. Checked before the agent's own `uploads`.
   * @default 10485760 (10 MB, `DEFAULT_MAX_FILE_SIZE`)
   */
  maxFileSize?: number;
  /**
   * The most the files attached to one message weigh together, in bytes.
   * @default 26214400 (25 MB, `DEFAULT_MAX_TOTAL_FILE_SIZE`: the runtime's
   * own ceiling for one message)
   */
  maxTotalFileSize?: number;
  /**
   * The media types the composer takes (`image/*` takes a family). A file is
   * taken when its type is one of these, or its extension one of
   * `acceptedExtensions`; a browser giving no type leaves it to the
   * extension. Also the file picker's `accept`. `[]` with `[]` extensions
   * takes any kind.
   * @default `DEFAULT_ACCEPTED_MIME_TYPES`: text and code, PDF and office
   * documents (docx, xlsx, pptx, odt, ods), images (png, jpeg, gif, webp,
   * svg), recordings
   */
  acceptedMimeTypes?: readonly string[];
  /**
   * The extensions the composer takes, with or without their dot
   * (`.csv` or `csv`). See `acceptedMimeTypes`.
   * @default `DEFAULT_ACCEPTED_EXTENSIONS`: txt, md, csv, tsv, json, jsonl,
   * yaml, yml, xml, html, css, js, jsx, ts, tsx, py, ipynb, sql, sh, log,
   * pdf, docx, xlsx, pptx, odt, ods, png, jpg, jpeg, gif, webp, svg, mp3,
   * wav, ogg, m4a
   */
  acceptedExtensions?: readonly string[];
  /**
   * Hands an imperative send function to the host, once the chat is able to
   * send.
   *
   * `pendingPrompt` deliberately sends a given text only once, which makes it
   * unusable as a live input channel: a user asking the same question twice
   * would be ignored the second time. A host that owns the input box — the Agent
   * workspace, whose prompt is the shell — needs a channel with no such memory.
   *
   * Called again with `null` when the chat can no longer send.
   */
  onSendReady?: (
    controls: {
      /** Send a message; `forwardedProps` go with its run (AG-UI's). */
      send: (message: string, forwardedProps?: Record<string, unknown>) => void;
      stop: () => void;
      /** Start the conversation over — what the header's + does. */
      newChat: () => void;
      /**
       * The conversation the next message goes to, as the runtime knows it
       * (AG-UI's thread): what an agent's record keeps it under.
       */
      thread: () => string;
      /**
       * Stops the agent's voice: the chat's own speaker,
       * for a host whose composer holds the microphone and *Stop speaking*.
       * Absent while its answers are not heard.
       */
      stopSpeaking?: () => void;
      /**
       * How loud the chat's speaker plays now, 0 to 1: a
       * host's hands-free gates barge-in on it. Absent while its answers
       * are not heard by a speaker that gives a level.
       */
      voiceLevel?: () => number;
      /**
       * Marks the answer the person spoke over *interrupted*,
       * for a host whose composer holds the microphone.
       */
      markInterrupted: () => void;
      /**
       * The person spoke over the run: it ends as Stop ends
       * it, but an agent's session is told it was spoken over and
       * stays open for what is said next — Stop leaves it to be resumed.
       */
      interrupt?: () => void;
    } | null,
  ) => void;

  /**
   * Reports whether the agent's voice is speaking, for a host that draws the
   * composer and so its *Stop speaking*.
   */
  onSpeakingChange?: (speaking: boolean) => void;

  /**
   * Reports whether the chat is streaming a reply, so a host that owns the
   * input box can show the spinner and the stop button where the user is
   * actually looking.
   */
  onLoadingChange?: (isLoading: boolean) => void;
  /**
   * What the context window is holding, as this chat last accounted for it.
   *
   * For a host that draws its own prompt and therefore its own usage bar. The
   * chat is the one thing that sees every source — a snapshot pushed over the
   * socket by a server-side runtime, and the totals an in-page harness reports
   * as it finishes a turn — so it hands on the answer rather than making every
   * host reassemble it.
   */
  onContextSnapshot?: (usage: ContextSnapshotData | undefined) => void;

  /** Chat title */
  title?: string;

  /** Chat subtitle (rendered under the title in the header) */
  subtitle?: string;

  /** Show header */
  showHeader?: boolean;

  /**
   * Show token usage bar (input/output token counts from the backend).
   * Rendered independently of showHeader, so usage is visible even without a title bar.
   * Requires the protocol to have enableConfigQuery=true and an agentId.
   * @default true
   */
  showTokenUsage?: boolean;
  /**
   * Whether the usage bar draws its context ring.
   *
   * False by default: the ring earns its place where a person is likely to
   * fill a context window, not in every chat that reports usage.
   */
  showContextRing?: boolean;

  /**
   * External context snapshot data for the token usage bar.
   * When provided, this overrides the built-in useContextSnapshot hook
   * (a no-op: there is no REST endpoint).
   * Pass live data received from the monitoring WebSocket.
   */
  contextSnapshot?: import('./context').ContextSnapshotData;

  /**
   * External MCP toolsets status data for the MCP dot and menu.
   * When provided, their rows show its live status.
   */
  mcpStatusData?: import('./mcp').McpToolsetsStatusResponse | null;

  /**
   * The MCP servers the chat's host holds itself, for an agent with no
   * runtime to serve any: listed in the footer's MCP menu after the
   * runtime's, with the state the host says. Their tools are among the
   * agent's own (its protocol's frontend tools); one switched off in the
   * menu is not offered to the model from the next message on, and they are
   * not repeated in the Tools menu.
   */
  hostMcpServers?: HostMcpServer[];

  /**
   * Whether the footer has its MCP servers' menu. As `showToolsMenu` unless
   * said.
   */
  showMcpMenu?: boolean;

  /**
   * External codemode status data. When provided, it is forwarded to
   * AgentDetails so the info panel can render a live codemode status
   * without waiting for the global WebSocket stream.
   */
  codemodeStatusData?: import('./stream').CodemodeStatusData | null;

  /**
   * External sandbox status data for the sandbox indicator.
   * When provided, this data is preferred over the indicator's local
   * WebSocket state, which allows optimistic variant updates.
   */
  sandboxStatusData?: SandboxWsStatus | null;

  /** Show loading indicator */
  showLoadingIndicator?: boolean;

  /** Show error messages */
  showErrors?: boolean;

  /** Show input area */
  showInput?: boolean;

  /** Keep input visible but disabled */
  disableInputPrompt?: boolean;
  /**
   * Which editor the prompt uses — `'text'` (default) or `'lexical'`.
   *
   * There is one prompt component; this picks the editor inside it. Lexical
   * is the one with the `@` menu, so a chat offering agents to address needs
   * it.
   */
  promptVariant?: InputPromptVariant;
  /** Agents the prompt may address by typing `@`. Lexical only. */
  mentionableAgents?: MentionableAgent[];
  /**
   * Commands the prompt lists while `/` is typed, before its own: an
   * agent's. Picking one writes `/<name> `. Lexical only.
   */
  promptCommands?: PromptCommand[];
  /**
   * Whether the prompt offers a chooser for who answers.
   *
   * True by default, and shown for a single agent as much as for several: the
   * control is a label before it is a switch, and in a chat with one agent
   * nothing else on screen says which one.
   */
  showAgentsMenu?: boolean;
  /** Who may answer. Defaults to the agent this chat is talking to. */
  agents?: FooterAgent[];
  /** Who is answering now. */
  selectedAgentId?: string;
  /** Address somebody else. */
  onSelectAgent?: (agentId: string) => void;

  /**
   * Whether the chat can be used at all — see `ChatCommonProps.disabled`.
   *
   * `launching` says "not yet"; this says "not here". A sandbox with no agent
   * behind it has nothing to chat with.
   */
  disabled?: boolean;

  /** Why the chat is off, shown in the header. Ignored unless `disabled`. */
  disableReason?: string;

  /**
   * Whether the underlying agent runtime is still launching. When true, the
   * chat shell renders with input and controls disabled and a spinner overlay.
   */
  launching?: boolean;

  /** Optional message shown next to the spinner while `launching` is true. */
  launchingMessage?: React.ReactNode;

  /**
   * Whether to auto-connect the chat protocol adapter on mount. Defaults to
   * `true`. Set to `false` to render the chat shell (header, disabled input,
   * companion notebook/document, launching overlay) without opening a protocol
   * connection — e.g. while the agent runtime endpoint is still being created.
   */
  autoConnect?: boolean;

  /**
   * Optional overlay rendered above the chat surface (messages + input).
   * Use this to show a gating UI such as a sign-in form for anonymous users
   * while keeping the chat visible and its controls disabled behind it.
   */
  overlay?: React.ReactNode;

  /** Show model selector (for protocols that support it) */
  showModelSelector?: boolean;

  /** Show tools menu (for protocols that support it) */
  showToolsMenu?: boolean;

  /** Show skills menu (for protocols that support it) */
  showSkillsMenu?: boolean;

  /** Indicate tools are accessed via Codemode meta-tools */
  codemodeEnabled?: boolean;

  /**
   * Callback fired when the user toggles codemode from the Tools menu.
   * When omitted, the toggle renders in read-only mode.
   */
  onToggleCodemode?: (enabled: boolean) => void | Promise<void>;

  /** Initial model ID to select (e.g., 'bedrock:us.anthropic.claude-sonnet-4-5-20250929-v1:0') */
  initialModel?: string;

  /**
   * Override the list of available models.
   * When provided, this list replaces the models returned by the config endpoint.
   * Use this to restrict the model selector to a specific subset of models.
   */
  availableModels?: ModelConfig[];

  /** MCP servers to enable (others will be disabled) */
  mcpServers?: McpServerSelection[];

  /** Initial skill IDs to enable */
  initialSkills?: string[];

  /** Custom class name */
  className?: string;

  /** Custom loading state */
  loadingState?: React.ReactNode;

  /** Header actions */
  headerActions?: React.ReactNode;

  /**
   * Items of the header's toolbar (a primer-addons `Toolbar`), beside the
   * chat's own controls: what the agent's UI plugins and the host add to the
   * title bar, each its own item, so what does not fit moves into the "…"
   * menu one item at a time. `pinned` keeps one on the bar; `priority`
   * orders who leaves first (the plugins' chips: -1).
   */
  headerItems?: ToolbarItem[];

  /** Notebook kernel indicator state override for the chat header. */
  kernelIndicatorState?: import('@datalayer/jupyter-react').ExecutionState;

  /** Horizontal placement for the header kernel indicator. @default 'left' */
  kernelIndicatorPlacement?: 'left' | 'center' | 'right';

  /**
   * Where the header kernel indicator's details open: `s` below it, centred
   * (the default); `se` below and to the right, for a chat whose indicator sits
   * at the left edge of a narrow panel (a sidebar), where a centred overlay is
   * cut by the panel's edge. @default 's'
   */
  kernelIndicatorPosition?: KernelIndicatorPosition;

  /**
   * Live notebook kernel connection. When provided, the chat header
   * renders the same `<KernelIndicator>` as the notebook toolbar so
   * the colour and tooltip remain in sync with the notebook runtime.
   */
  kernel?:
    import('@jupyterlab/services/lib/kernel/kernel').IKernelConnection | null;

  /**
   * Disable ChatBase's internal JupyterReactTheme wrapper.
   * Use this when the host page already provides a JupyterReactTheme boundary.
   * @default false
   */
  disableInternalJupyterTheme?: boolean;

  /** Optional environment name displayed in kernel indicator details. */
  kernelEnvironmentName?: string;

  /** Optional CPU info displayed in kernel indicator details. */
  kernelCpu?: string;

  /** Optional memory info displayed in kernel indicator details. */
  kernelMemory?: string;

  /** Optional GPU info displayed in kernel indicator details. */
  kernelGpu?: string;

  /** Optional theme variant override for companion notebook/document surfaces. */
  themeVariant?: string;

  /**
   * Properties laid over the theme's own, by mode — an agent's accent
   * over the theme it wears: without them the chat would wear the
   * theme's default accent whatever the page around it set.
   */
  themeOverrides?: ThemeOverrides;

  /** Optional color mode override for companion notebook/document surfaces. */
  colorMode?: 'light' | 'dark' | 'auto';

  /**
   * Current chat view mode.
   * When provided, a segmented view-mode toggle is rendered in the header
   * with icons for each mode: floating (popup), floating-small (compact),
   * floating-draggable (movable popup), sidebar (docked).
   */
  chatViewMode?: ChatViewMode;

  /**
   * Callback when the user clicks a different view mode in the header toggle.
   */
  onChatViewModeChange?: (mode: ChatViewMode) => void;

  /**
   * Modes the toggle shows but does not let anyone pick — the sidebar, on a
   * page that has no mount point for one. See `chat/viewModes`.
   */
  disabledViewModes?: readonly ChatViewMode[];

  // ============ Mode Selection ============

  /**
   * Use Zustand store for state management.
   * When true, uses the shared store. When false with protocol, uses protocol mode.
   * @default true
   */
  useStore?: boolean;

  /**
   * Protocol configuration for connecting to backend.
   * When provided and useStore is false, enables protocol mode.
   *
   * Accepts either a full `ProtocolConfig` object or a simple `Protocol` string
   * (e.g. `'vercel-ai'`). When a string is provided, it is used as the protocol
   * type and combined with other props (endpoint, agentRuntimeConfig) to build
   * the full configuration.
   *
   * @default 'vercel-ai'
   */
  protocol?: Protocol | ProtocolConfig;

  /**
   * Simplified agent runtime configuration.
   * A convenience wrapper that creates a ProtocolConfig internally.
   * When provided, will automatically set useStore=false and configure protocol mode.
   *
   * @example
   * ```tsx
   * <ChatBase
   *   agentRuntimeConfig={{
   *     url: 'http://localhost:8765',
   *     agentId: 'my-agent',
   *     authToken: 'my-token',
   *   }}
   * />
   * ```
   */
  agentRuntimeConfig?: AgentRuntimeConfig;

  /**
   * Custom message handler (for props-based mode).
   * When provided, uses custom handler instead of store or protocol.
   * Supports streaming via options callbacks.
   */
  onSendMessage?: MessageHandler;

  /**
   * Enable streaming mode for custom message handler.
   * When true, will provide streaming callbacks to onSendMessage.
   * @default false
   */
  enableStreaming?: boolean;

  // ============ Extended Props for UI Customization ============

  /** Custom brand icon for header */
  brandIcon?: ReactNode;

  /** Avatar configuration */
  avatarConfig?: AvatarConfig;

  /** Header buttons configuration */
  headerButtons?: HeaderButtonsConfig;

  /** Show powered by tag */
  showPoweredBy?: boolean;

  /** Powered by tag props */
  poweredByProps?: Partial<PoweredByTagProps>;

  /** Empty state configuration */
  emptyState?: EmptyStateConfig;

  /**
   * Draw the chat's title bar from these fully assembled props.
   *
   * Called instead of the built-in `ChatBaseHeader` whenever `showHeader` is
   * true — with everything the built-in would have received: title, kernel
   * indicator, runtime status, the actions row. The Agent's chat-header
   * plugin hangs off this: the bar then arrives as a plugin without this
   * component giving up any of what only it knows.
   */
  renderHeader?: (
    props: import('../chat/header/ChatHeaderBase').ChatBaseHeaderProps,
  ) => ReactNode;
  /**
   * Whether each turn closes with its accounting row.
   *
   * True by default: a quiet `ctx · turn ▲▼` line after every exchange —
   * live while the turn streams, frozen with copy/remove actions once it is
   * over. False for a host that wants the transcript bare.
   */
  showTurnFooter?: boolean;
  /**
   * The host's row under a message, beside the chat's own (*interrupted*,
   * read aloud): nothing when it draws nothing. `at.turn` is the person's
   * turn the message belongs to — the count of their messages up to and
   * including it — so that an action on a turn's row names the turn
   * (*Clone from here*).
   */
  renderMessageFooter?: (
    message: ChatMessage,
    at: { turn: number },
  ) => ReactNode;
  /**
   * Show notebook tool results as read-only surfaces in the transcript,
   * addressed to this notebook document id.
   *
   * For a chat whose agent works a notebook the reader cannot see. A cell
   * that was inserted, updated or run appears under its tool row — source
   * first, then its outputs streaming from the live model; `executeCodeInNotebook`
   * shows only what came back. A tool a Reactor plugin renders is drawn by
   * that plugin instead.
   */
  notebookToolSurfacesId?: string;

  /** Custom footer content (rendered above input) */
  footerContent?: ReactNode;

  /**
   * Controls at the trailing edge of the input toolbar, beside the session's
   * menus: the agent's `toolbar` UI (`agents/agentUiPlugins`).
   */
  toolbarExtras?: ReactNode;

  /**
   * The agent's welcome, said as the first message of the history: drawn as
   * the chat draws the agent's messages, and never sent nor kept. The floating
   * assistant's balloon opens on it.
   */
  welcome?: string;

  /**
   * What follows the last message, inside the history and scrolled with it:
   * the floating assistant's balloon holds an approval there, as a message
   * with *Approve* and *Deny*.
   */
  trailingContent?: ReactNode;

  /**
   * Its voice (V1): a microphone in the composer, push-to-talk,
   * what is said heard on the device and put in the composer — or sent, with
   * *Send what I say* — marked as spoken.
   */
  voice?: ChatVoice;

  /** The agent is speaking: the composer offers *Stop speaking* (`Esc`). */
  voiceSpeaking?: boolean;

  /**
   * The sentence the host's speaker is saying, marked in the conversation;
   * a chat that speaks for itself marks its own.
   */
  voiceSentence?: string;

  /** Stops the agent's voice: the composer's *Stop speaking*, and the microphone opening. */
  onStopSpeaking?: () => void;

  /**
   * How loud the host's speaker plays now, between 0 and 1 (`useVoiceSpeaker`'s
   * `level`): hands-free's barge-in counts speech only above what the answer's
   * own sound can leave in the microphone. A chat that speaks
   * for itself reads its own.
   */
  voiceLevel?: () => number;

  /**
   * Reads an answer aloud: given, each answer the agent has
   * finished writing has a *Read aloud* under it, which calls it with the
   * answer's text.
   */
  onReadAloud?: (answer: string) => void;

  /**
   * Show the information icon in the header.
   * When clicked, fires onInformationClick.
   * @default false
   */
  showInformation?: boolean;

  /** Callback when the information icon is clicked */
  onInformationClick?: () => void;

  /**
   * Who is in this conversation's session now, and from where, as its ui
   * socket tells it (`portable/sessionPresence`): told each time it
   * changes, the whole list (the owner first). A host draws it where it
   * likes; the chat draws a strip under its header unless
   * `showSessionPresence` is false.
   */
  onPresenceChange?: (people: PresentPerson[]) => void;

  /**
   * What changed in this conversation's session, as the chat that follows
   * it hears it (`chat/base/sessionChanges`): `members`, `requests` or
   * `board`, told once for an event, never for the past of a conversation
   * reopened and never for a presence told again unchanged. For what shows
   * a part of the session and reads it again when it changed, not on a timer.
   */
  onSessionChange?: (change: SessionChange) => void;

  /**
   * Draw who is in the session now under the header, when somebody besides
   * the viewer is there.
   * @default true
   */
  showSessionPresence?: boolean;

  /**
   * The channel this chat says it is on the session's ui socket: what the
   * others see it connected from (`web`, `vscode`, `desktop`, `mobile`).
   * @default 'web'
   */
  presenceChannel?: string;

  /** Custom header content (rendered below title row) */
  headerContent?: ReactNode;

  /**
   * What leads the title row, before the agent's face and name: a control
   * for what stands on the leading edge of the chat (the workspace's left
   * panel's toggle).
   */
  headerLeading?: ReactNode;

  /** Children to render in the messages area (for custom content) */
  children?: ReactNode;

  /** Border radius for the panel container */
  borderRadius?: string | number;

  /** Panel background color */
  backgroundColor?: string;

  /** Border style */
  border?: string;

  /** Box shadow */
  boxShadow?: string;

  /** Compact mode (reduced padding) */
  compact?: boolean;

  /** Input placeholder override */
  placeholder?: string;

  /** Description shown in empty state (protocol mode) */
  description?: string;

  /** Callback for state updates (for shared state) */
  onStateUpdate?: (state: unknown) => void;

  /** Callback when new chat is triggered */
  onNewChat?: () => void;

  /** Callback when messages are cleared */
  onClear?: () => void;

  /** Callback when messages change (for tracking message count) */
  onMessagesChange?: (messages: ChatMessage[]) => void;

  /**
   * Called on *every* change to the conversation, streaming included.
   *
   * `onMessagesChange` fires when the number of messages changes, which is
   * right for counting and wrong for following a reply as it arrives — the
   * assistant's message exists from its first token and only grows. This is
   * the streaming-aware sibling: same messages, every change.
   */
  onItemsChange?: (messages: ChatMessage[]) => void;

  /**
   * Every change to the transcript, tool calls included, streaming included.
   *
   * `onItemsChange` reports the messages; this reports everything the
   * transcript holds — the tool calls the agent is making, with their status
   * — for a caller that wants to say what the agent is *doing*, not only what
   * it has said.
   */
  onDisplayItemsChange?: (items: Array<ChatMessage | ToolCallMessage>) => void;

  /** Auto-focus the input on mount */
  autoFocus?: boolean;

  /**
   * Suggestions to show in empty state.
   * When clicked, the suggestion message is sent to the chat.
   */
  suggestions?: Suggestion[];

  /**
   * Whether to automatically submit the message when a suggestion is clicked.
   * @default true
   */
  submitOnSuggestionClick?: boolean;

  /**
   * Whether to hide assistant messages that follow a rendered tool call UI.
   * When true, assistant messages after tool UI are hidden to avoid duplicate information.
   * @default false
   */
  hideMessagesAfterToolUI?: boolean;

  /**
   * Trigger to refocus the input field.
   * When this value changes, the input will be focused.
   * Useful for refocusing after view mode changes.
   */
  focusTrigger?: number;

  /**
   * Frontend tools to register with the agent.
   * These tools execute in the browser and their results are sent back to the agent.
   */
  frontendTools?: FrontendToolDefinition[];

  /**
   * Offer the chat's frontend tools to a browser's agent through WebMCP,
   * by default: each tool that says nothing of `webmcp` is registered with
   * the browser while the chat is mounted, and runs the same handler. A
   * tool's own `webmcp` decides for itself; one a person must approve is
   * never offered, and a consequential one only when it says `webmcp:
   * true`. Left out, the reactor platform's `webmcp` option decides
   * (`buildReactorFromPlugins(plugins, { webmcp: true })`), and that is off
   * by default. A browser without WebMCP ignores it.
   */
  webmcp?: boolean;

  // ============ Ephemeral Notebook ============

  /**
   * Enable the "Ephemeral Notebook" feature. When true, a toggle is rendered in
   * the input footer that shows/hides an in-memory notebook next to the chat.
   * The notebook model lives purely in memory (never persisted) and is backed
   * by a sandbox kernel. While visible, its frontend tools are registered so
   * the agent can drive the notebook cells. @default true
   */
  enableEphemeralNotebook?: boolean;

  /**
   * Enable the in-memory "ephemeral document" (Lexical rich-text) companion
   * surface. When enabled it appears as an option in the companion-surface
   * segmented control alongside the notebook. @default false
   */
  enableEphemeralDocument?: boolean;

  /**
   * Initial companion surface shown next to the chat. Defaults to 'notebook'
   * when `enableEphemeralNotebook` is true, otherwise 'none'.
   */
  initialEphemeralSurfaceMode?: EphemeralSurfaceMode;

  /** Controlled callback for companion surface mode changes. */
  onEphemeralSurfaceModeChange?: (mode: EphemeralSurfaceMode) => void;

  /** Collapse chat panel while keeping the ephemeral notebook visible. */
  collapsed?: boolean;

  /** Callback to reopen chat panel from collapsed notebook mode. */
  onExpandFromCollapsed?: () => void;

  /**
   * Optional toolbar component used by the ephemeral notebook.
   * Defaults to the toolbar from `@datalayer/jupyter-react` when omitted.
   */
  ephemeralNotebookToolbar?: EphemeralNotebookToolbarComponent;

  /**
   * Items added to the toolbar of the ephemeral notebook, e.g. the status of
   * the sandbox it runs on. Merged with the items of the toolbar and ordered
   * by the `order` of each item.
   */
  ephemeralNotebookToolbarExtraItems?: ToolbarItem[];

  /**
   * Items added to the toolbar of the ephemeral document, the same way as
   * {@link ChatProps.ephemeralNotebookToolbarExtraItems} for the notebook.
   */
  ephemeralDocumentToolbarExtraItems?: ToolbarItem[];

  /**
   * Optional real-time collaboration provider for the ephemeral notebook.
   * When supplied, the notebook joins a shared collaborative room so its state
   * transits over RTC (e.g. between an Agent Node and the SaaS UI) instead of
   * the tunnel. The caller owns the provider lifecycle.
   */
  ephemeralNotebookCollaborationProvider?: ICollaborationProvider;

  /**
   * Explicit collaboration room / document id for the ephemeral notebook. When
   * set it becomes the notebook id directly so multiple peers (e.g. an Agent
   * Node and the SaaS UI) share the same collaborative room and tool scope.
   */
  ephemeralNotebookCollaborationDocumentId?: string;

  /**
   * The room the ephemeral document is edited in with others (e.g. an Agent
   * Node and the platform's page): its id, and the room once its door
   * answered (`useDocumentRoom`). The id also becomes the document id, so
   * the agent's document tools work on the shared document.
   */
  ephemeralDocumentCollaboration?: EphemeralDocumentCollaboration;

  /**
   * Explicit runtime endpoint for the ephemeral notebook kernel. When set, the
   * notebook binds its kernel to this endpoint directly instead of resolving a
   * pod from the user's runtimes list — used to reach an Agent Node's Jupyter
   * server through the runtimes tunnel HTTP/WebSocket proxy.
   */
  ephemeralRuntimeOverride?: EphemeralRuntimeOverride;

  // ============ Identity/Authorization Support ============

  /**
   * Callback when the agent requests authorization for an external service.
   * This is called when a tool needs OAuth access to a service like GitHub.
   *
   * @param provider - The OAuth provider name (e.g., 'github', 'google')
   * @param scopes - The requested OAuth scopes
   * @param context - Additional context about why authorization is needed
   * @returns Promise resolving to the access token, or null if user cancels
   *
   * @example
   * ```tsx
   * <ChatBase
   *   onAuthorizationRequired={async (provider, scopes, context) => {
   *     // Show UI to user to authorize
   *     const token = await showAuthDialog(provider, scopes);
   *     return token;
   *   }}
   * />
   * ```
   */
  onAuthorizationRequired?: (
    provider: string,
    scopes: string[],
    context?: { toolName?: string; reason?: string },
  ) => Promise<string | null>;

  /**
   * Connected identities to pass to agent tools.
   * When provided, access tokens for these identities are automatically
   * included in tool calls that need them.
   *
   * @example
   * ```tsx
   * const { identities, getAccessToken } = useIdentity();
   * <ChatBase connectedIdentities={identities} />
   * ```
   */
  connectedIdentities?: Array<{
    provider: string;
    userId?: string;
    accessToken?: string;
  }>;

  /**
   * The conversation to go on with: its AG-UI thread — an
   * agent's session — and what it holds, drawn in place of the
   * runtime's history, which is its agent's and not one session's. Read
   * when the chat mounts; a new thread (the header's +) is the chat's own.
   */
  thread?: ResumedThread;

  /**
   * Runtime ID for conversation persistence.
   * When provided, messages are restored from websocket snapshot data on
   * reload and prevents message mixing between different agent runtimes.
   */
  runtimeId?: string;

  /**
   * Optional endpoint URL for history backfill. History loading is
   * websocket-first.
   */
  historyEndpoint?: string;

  /**
   * Optional auth token for the history endpoint.
   */
  historyAuthToken?: string;

  /**
   * A prompt to append and send after the conversation history is loaded.
   * The message is shown in the chat and sent to the agent exactly once.
   */
  pendingPrompt?: string;

  // ============ Tool Invocation Hooks ============

  /**
   * Pre-hook: fires when a tool call starts executing.
   * Called for both backend and frontend tools.
   *
   * @example
   * ```tsx
   * <Chat
   *   onToolCallStart={({ toolName, args }) => {
   *     console.log(`Tool ${toolName} started`, args);
   *   }}
   * />
   * ```
   */
  onToolCallStart?: (context: ToolCallStartContext) => void;

  /**
   * Post-hook: fires when a tool result is received.
   * Called for both backend and frontend tools.
   * Use this to react to specific tool outcomes (e.g. update UI state
   * when a `load_skill` tool completes).
   *
   * @example
   * ```tsx
   * <Chat
   *   onToolCallComplete={({ toolName, result, status }) => {
   *     if (toolName === 'load_skill' && status === 'complete') {
   *       // Update skills sidebar from load_skill result
   *       updateSkillsFromResult(result);
   *     }
   *   }}
   * />
   * ```
   */
  onToolCallComplete?: (context: ToolCallCompleteContext) => void;

  /**
   * Fires each time a running tool call's display is updated by the
   * stream (a terminal's output as it streams): a host drawing the
   * display elsewhere — an editor's terminal — follows it as it comes.
   */
  onToolCallUpdate?: (context: ToolCallUpdateContext) => void;

  /**
   * The Agent Inspector's tracer: the agent's turns (`invoke_agent` spans:
   * its model, its tokens) and its tool calls (`execute_tool` spans), from
   * start to end, are recorded there. Without it, the tracer of the nearest
   * `AgentInspectorProvider`, if any.
   */
  inspector?: OtelLiveTracer | null;

  // ============ Tool Approval Banner ============

  /**
   * Whether to render the top-of-chat tool approval banner (and its review
   * dialog) when `pendingApprovals` is non-empty. The banner/dialog render
   * only when approvals are actually pending; this flag lets integrators opt
   * out entirely.
   * @default true
   */
  showToolApprovalBanner?: boolean;

  /**
   * Pending tool approval requests to render in the built-in banner.
   * Typically sourced from the approvals websocket in the hosting agent.
   */
  pendingApprovals?: import('../chat/tools').PendingApproval[];

  /**
   * Called when the user approves a pending request (from banner "Approve All"
   * or from the review dialog).
   */
  onApproveApproval?: (
    approvalId: string,
    note?: string,
  ) => void | Promise<boolean | void>;

  /**
   * Called when the user rejects a pending request from the review dialog.
   */
  onRejectApproval?: (
    approvalId: string,
    note?: string,
  ) => void | Promise<boolean | void>;
}
