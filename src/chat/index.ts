/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Chat - Next generation chat component for agent-runtimes.
 *
 * Features:
 * - Multiple transport support: AG-UI, A2A, ACP
 * - Hybrid tool execution (frontend/backend)
 * - Human-in-the-loop (HITL) tool approval
 * - Middleware pipeline for extensibility
 * - Extension registry for custom renderers
 * - Primer React UI components
 * - Zustand state management (NO provider required!)
 *
 * @module chat
 *
 * @example
 * ```tsx
 * import {
 *   useChatStore,
 *   ChatSidebar,
 *   useFrontendTool,
 *   DatalayerInferenceProvider,
 * } from './chat';
 *
 * // Setup inference provider (once at agent init)
 * const provider = new DatalayerInferenceProvider({
 *   apiKey: 'your-api-key',
 *   baseUrl: 'https://api.datalayer.io',
 * });
 * useChatStore.getState().setInferenceProvider(provider);
 *
 * function App() {
 *   return (
 *     <>
 *       <ToolRegistrar />
 *       <ChatSidebar title="Assistant" />
 *     </>
 *   );
 * }
 *
 * function ToolRegistrar() {
 *   useFrontendTool({
 *     name: 'greet',
 *     description: 'Greet a user',
 *     parameters: [{ name: 'name', type: 'string', required: true }],
 *     handler: async ({ name }) => ({ greeting: `Hello, ${name}!` }),
 *   });
 *   return null;
 * }
 * ```
 */

// Components - Chat elements
export { ChatMessages, type ChatMessagesProps } from './messages/ChatMessages';
// The transcript renderer `ChatBase` itself draws with — a `DisplayItem[]`
// straight in, no protocol underneath — for a host with its own transcript
// to show rather than a live runtime to talk to (a team's run, watched as
// its agents' own conversation).
export {
  ChatMessageList,
  type ChatMessageListProps,
} from './messages/ChatMessageList';
export { NotebookToolSurfaces } from './messages/NotebookToolSurfaces';
export { ChatSidebar, type ChatSidebarProps } from './ChatSidebar';
export { ChatStandalone } from './ChatStandalone';
export { ChatBase } from './base/ChatBase';
// Who the session a chat shows is for, and what its host offers on it: in the title bar.
export {
  ChatSessionHeaderProvider,
  SessionCollaborators,
  sessionCollaboratorsOf,
  useChatSessionHeader,
  type ChatSessionHeader,
  SessionHeaderBar,
  type SessionMember,
} from './base/SessionCollaborators';
// A session's mode (team or session), as a small label wherever a session is shown.
export { SESSION_MODE_ICONS, SessionModeLabel } from './base/SessionModeLabel';
// A session's Share: invite your own native agent (Claude Code, Codex, VS Code Copilot, OpenCode, Cursor), another MCP client or a local agent; it says what the agent reads in the session's mode.
export {
  SESSION_INVITE_WORDS,
  SessionInvites,
  type SessionInviteWays,
  type SessionWriter,
} from './base/SessionInvites';
// A session's information from the title bar's (i), and its name renamed in place.
export {
  SESSION_INFO_WORDS,
  SessionInfoButton,
  SessionInfoPanel,
  TokenMeter,
} from './base/SessionInfo';
export {
  SessionNameEditor,
  NAME_EDITOR_WORDS,
  nameKeyAction,
} from './base/SessionNameEditor';
// A conversation run as an anonymous visitor (`runAsAnonymous`, `maxTurns`).
export { ANONYMOUS_WORDS, type ChatAnonymous } from './anonymous/anonymousMode';
export {
  AnonymousKeyClock,
  type AnonymousChatState,
} from './anonymous/AnonymousChat';
export {
  InputPrompt,
  type InputPromptProps,
  InputPromptBase,
  type InputPromptBaseProps,
} from './prompt';
// The composer's own file limits (`ChatBase`'s `maxFileSize`, …): the
// defaults, to extend rather than retype.
export {
  DEFAULT_ACCEPTED_EXTENSIONS,
  DEFAULT_ACCEPTED_MIME_TYPES,
  DEFAULT_MAX_FILE_SIZE,
  DEFAULT_MAX_TOTAL_FILE_SIZE,
  type PromptFileLimits,
} from './prompt/promptFileLimits';
export {
  type McpServerStatus,
  type McpAggregateStatus,
  SandboxStatusIndicator,
  type SandboxStatusIndicatorProps,
  type SandboxAggregateStatus,
  type SandboxWsStatus,
} from './indicators';
export { PoweredByTag, type PoweredByTagProps } from './display/PoweredByTag';
export {
  FloatingBrandButton,
  type FloatingBrandButtonProps,
} from './display/FloatingBrandButton';
export { ChatHeader, type ChatHeaderProps } from './header/ChatHeader';
export {
  ChatViewModeToggle,
  VIEW_MODE_ICONS,
  type ChatViewModeToggleProps,
} from './header/ChatViewModeToggle';

// Components - Message part renderers
export {
  MessagePart,
  type MessagePartProps,
  TextPart,
  type TextPartProps,
  ReasoningPart,
  type ReasoningPartProps,
  ToolPart,
  type ToolPartProps,
  DynamicToolPart,
  type DynamicToolPartProps,
} from './parts';

// Components - Tool UI
export { ToolCallDisplay, type ToolCallDisplayProps } from './tools';

// Marks: the icon (by package), else the emoji, of an MCP server, a skill, a
// frontend tool set or a runtime tool — and whose a tool call is.
export {
  ICON_PACKAGES,
  SpecMark,
  hasMark,
  marksOfFrontendTool,
  marksOfMcpServer,
  marksOfRuntimeTool,
  marksOfSkill,
  marksOfToolCall,
  parseIconRef,
  useMarkIcon,
  type IconPackage,
  type IconRef,
  type MarkIcon,
  type MarkedMcpServer,
  type Marks,
  type SpecMarkProps,
  type ToolKind,
  type ToolMarks,
} from './marks';
export {
  ToolApprovalDialog,
  useToolApprovalDialog,
  type ToolApprovalDialogProps,
} from './tools/ToolApprovalDialog';
export {
  ToolApprovalBanner,
  type ToolApprovalBannerProps,
  type PendingApproval,
} from './tools/ToolApprovalBanner';
export {
  ACTING_GRANT_REQUIRED,
  ACTING_PATH,
  ActingNoticePanel,
  actingNoticeOf,
  letActInMyName,
  type ActingNotice,
  type ActingNoticePanelProps,
} from './tools/ActingNotice';
export {
  IDENTITY_AUTHORIZATION_REQUIRED,
  IdentityAuthorizationPanel,
  declineIdentityAuthorization,
  identityAuthorizationOf,
  type IdentityAuthorization,
  type IdentityAuthorizationPanelProps,
} from './tools/IdentityAuthorization';

// Components - Transport-agnostic chat
export { Chat, type ChatProps, type ChatSessionActions } from './Chat';
export { ChatFloating, type ChatFloatingProps } from './ChatFloating';
export {
  ChatInline,
  type ChatInlineProps,
  type ChatInlineProtocolConfig,
} from './ChatInline';

// Generic full-page chat surface for a live agent runtime (with launching state)
export {
  AgentRuntimeChat,
  type AgentRuntimeChatProps,
} from '../agents/AgentRuntimeChat';
export * from './EphemeralSurfaceControl';

// The chat's own words in the person's language
export { ChatLanguage, useChatLanguage, useChatWords } from './ChatLanguage';
export {
  CHAT_WORDS,
  ENGLISH_CHAT_WORDS,
  chatLanguage,
  chatWords,
  type AroundName,
  type ChatWords,
} from './words';
