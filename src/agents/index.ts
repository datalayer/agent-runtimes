/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The Agent workspace: contracts, shell, and the plugins that come with it.
 *
 * A host embeds the workspace through this surface — never by deep import — so
 * what is public is a decision rather than an accident of file layout.
 *
 * @module agents
 */

// The contracts. A plugin depends on these and on the reactor, never on the shell.
export {
  AgentCommand,
  AgentDocumentToolbar,
  AgentMention,
  AgentNotebookToolbar,
  AgentRunProps,
  AgentSlots,
  AgentViewType,
  canOpenView,
  createPromptChannel,
  createSessionChangeChannel,
  parseCommand,
  runForwardedProps,
  type CommandArgSpec,
  type CommandContribution,
  type CommandResult,
  type EditorToolbarContext,
  type EditorToolbarContribution,
  type AgentCommandContext,
  type AgentViewProps,
  type AgentWorkspaceContext,
  type AgentChatViewModes,
  type MentionCandidate,
  type MentionContribution,
  type PromptChannel,
  type SessionChange,
  type SessionChangeChannel,
  type RunPropsContribution,
  type SandboxSnapshot,
  type SandboxState,
  type ViewControls,
  type ViewTypeContribution,
  useAgentPromptStore,
  suggestAgentPrompt,
  focusPrompt,
  onPromptFocusRequest,
  type AgentPromptState,
  type SuggestedPrompt,
} from './core';
export { useEditorToolbar } from './core/toolbar';

// The shell.
export {
  AgentWorkspace,
  PluginToggles,
  ViewSwitcher,
  WorkspaceFullScreenAction,
  buildAgentReactor,
  useWorkspaceFullScreen,
  type AgentWorkspaceProps,
  type PluginTogglesProps,
  type ViewSwitcherProps,
} from './shell';

// The plugins that ship with it.
export { A2uiPlugin, A2UI_PLUGIN_NAME } from './plugins/a2ui';
export { AgentspecsPlugin, AGENTSPECS_PLUGIN_NAME } from './plugins/agentspecs';
export {
  ChatPlugin,
  CHAT_PLUGIN_NAME,
  type ChatPluginConfig,
} from './plugins/chat';
export {
  ChatHeaderPlugin,
  CHAT_HEADER_PLUGIN_NAME,
} from './plugins/chat-header';
export {
  InputPromptPlugin,
  INPUT_PROMPT_PLUGIN_NAME,
  type InputPromptPluginConfig,
} from './plugins/input-prompt';
export {
  createChatExtrasPlugin,
  CHAT_EXTRAS_PLUGIN_NAME,
  type ChatExtrasHandle,
} from './plugins/chat-extras';
// The live channels a host feeds the workspace through, and what it can
// read back: the chat extras, the opening notebook, and who the team is
// talking to. A page composing panels around a `AgentEmbed` needs all three.
export {
  AgentChatExtras,
  AgentChatLayout,
  AgentChatTurn,
  AgentOpeningDocument,
  AgentOpeningNotebook,
  AgentPromptPanel,
  type ChatLayoutContribution,
  type ChatLayoutParts,
  type ChatTurnContribution,
  type ConversationEntry,
  type ChatTurnSnapshot,
  type ChatTurnStatus,
  type AgentChatExtrasValue,
  type OpeningDocumentContribution,
  type OpeningNotebookContribution,
  type PromptPanelContribution,
} from './core';
export {
  AgentPageLayoutPlugin,
  AGENT_PAGE_LAYOUT_PLUGIN_NAME,
  openConversationPanel,
  pageLayoutSheet,
  pageLayoutPanelOpen,
  // How a host moves the composer: `sidebar` stands it in the conversation
  // panel, under what was said, and opens the panel to show it.
  setPageLayoutChatMode,
  SplitLayout,
  type AgentPageLayoutConfig,
} from './plugins/page-layout';
export { useOptionalTeamSelection } from './plugins/agents/useTeamSelection';
export type { TeamMember, TeamSelection } from './plugins/agents/team';
export { ChatViewPlugin, CHAT_VIEW_PLUGIN_NAME } from './plugins/chat-view';
export {
  NotebookViewPlugin,
  NOTEBOOK_VIEW_PLUGIN_NAME,
} from './plugins/notebook-view';
export {
  DocumentViewPlugin,
  DOCUMENT_VIEW_PLUGIN_NAME,
} from './plugins/document-view';
export {
  SpreadsheetViewPlugin,
  SPREADSHEET_VIEW_PLUGIN_NAME,
} from './plugins/spreadsheet-view';
export {
  defineViewPlugin,
  type ViewPluginOptions,
} from './plugins/view-switch';
export {
  defineAgentCapacityPlugin,
  type AgentCapacityOptions,
} from './plugins/agent-capacity';
// The agent-capacity plugins: one folder per capacity, one line each.
export {
  AgentCheckpointsPlugin,
  AGENT_CHECKPOINTS_PLUGIN_NAME,
} from './plugins/agent-checkpoints';
export {
  AgentCodeSandboxPlugin,
  AGENT_CODE_SANDBOX_PLUGIN_NAME,
} from './plugins/agent-code-sandbox';
export {
  AgentCodemodePlugin,
  AgentNoCodemodePlugin,
  AGENT_CODEMODE_PLUGIN_NAME,
  AGENT_NO_CODEMODE_PLUGIN_NAME,
} from './plugins/agent-codemode';
export {
  AgentCompactionPlugin,
  AGENT_COMPACTION_PLUGIN_NAME,
} from './plugins/agent-compaction';
export {
  AgentEvalsPlugin,
  AGENT_EVALS_PLUGIN_NAME,
} from './plugins/agent-evals';
export {
  AgentGuardrailsPlugin,
  AGENT_GUARDRAILS_PLUGIN_NAME,
} from './plugins/agent-guardrails';
export {
  AgentHooksPlugin,
  AGENT_HOOKS_PLUGIN_NAME,
} from './plugins/agent-hooks';
export {
  AgentInferencePlugin,
  AGENT_INFERENCE_PLUGIN_NAME,
} from './plugins/agent-inference';
export { AgentMcpPlugin, AGENT_MCP_PLUGIN_NAME } from './plugins/agent-mcp';
export {
  AgentMemoryPlugin,
  AGENT_MEMORY_PLUGIN_NAME,
} from './plugins/agent-memory';
export {
  AgentMonitoringPlugin,
  AGENT_MONITORING_PLUGIN_NAME,
} from './plugins/agent-monitoring';
export {
  AgentNotificationsPlugin,
  AGENT_NOTIFICATIONS_PLUGIN_NAME,
} from './plugins/agent-notifications';
export { AgentOtelPlugin, AGENT_OTEL_PLUGIN_NAME } from './plugins/agent-otel';
export {
  AgentOutputsPlugin,
  AGENT_OUTPUTS_PLUGIN_NAME,
} from './plugins/agent-outputs';
export {
  AgentParametersPlugin,
  AGENT_PARAMETERS_PLUGIN_NAME,
} from './plugins/agent-parameters';
export {
  AgentSkillsPlugin,
  AGENT_SKILLS_PLUGIN_NAME,
} from './plugins/agent-skills';
export {
  AgentSubagentsPlugin,
  AGENT_SUBAGENTS_PLUGIN_NAME,
} from './plugins/agent-subagents';
export { AgentA2APlugin, AGENT_A2A_PLUGIN_NAME } from './plugins/agent-a2a';
export {
  CheckpointsSidebarPlugin,
  CHECKPOINTS_SIDEBAR_PLUGIN_NAME,
  CheckpointsSidebar,
} from './plugins/checkpoints-sidebar';
export {
  A2ASidebarPlugin,
  A2ASidebar,
  A2A_SIDEBAR_PLUGIN_NAME,
  describeRemoteAgents,
  remoteStatusOf,
  type A2ARemoteAgentView,
  type A2ARemoteStatus,
} from './plugins/a2a-sidebar';
export {
  AgentToolApprovalsPlugin,
  AGENT_TOOL_APPROVALS_PLUGIN_NAME,
} from './plugins/agent-tool-approvals';
export {
  AgentTriggersPlugin,
  AGENT_TRIGGERS_PLUGIN_NAME,
} from './plugins/agent-triggers';
export {
  SANDBOX_CAPACITIES,
  SandboxCapacityPlugins,
} from './plugins/agent-code-sandboxes';
export { AgentA2uiPlugin, AGENT_A2UI_PLUGIN_NAME } from './plugins/agent-a2ui';
export {
  AgentA2uiJupyterOutputPlugin,
  AGENT_A2UI_JUPYTER_OUTPUT_PLUGIN_NAME,
} from './plugins/agent-a2ui-jupyter-output';
export {
  defineA2uiScenePlugin,
  type A2uiSceneOptions,
} from './plugins/a2ui-scene';
export {
  AGENT_KIND_PATHS,
  AGENT_PAGE_PLUGIN_NAME,
  AGENT_PAGE_SURFACE,
  AgentInterfacePage,
  agentKindPaths,
  agentPageAction,
  agentPageData,
  defineAgentPagePlugin,
  hasAgentPage,
  surfaceUnshown,
  type AgentKindPaths,
  type AgentPageAction,
  type AgentPageKind,
  type AgentPagePath,
} from './plugins/app-page';
export {
  agentComponentsPluginName,
  defineAgentComponentsPlugin,
  hasCustomComponents,
} from './plugins/app-components';
export {
  AGENT_RULES_PLUGIN_NAME,
  AGENT_RULES_WORDS,
  AgentRulesCard,
  defineAgentRulesPlugin,
} from './plugins/app-rules';
export {
  AGENT_ACTIVITY_PLUGIN_NAME,
  AGENT_ACTIVITY_WORDS,
  AgentActivity,
  defineAgentActivityPlugin,
} from './plugins/app-activity';
export {
  AGENT_COMPUTER_PLUGIN_NAME,
  AgentComputer,
  defineAgentComputerPlugin,
} from './plugins/app-computer';
export {
  GraphViewPlugin,
  GRAPH_PLUGIN_NAME,
  GRAPH_VIEW_TYPE,
} from './plugins/graph';
export {
  PluginsPanelPlugin,
  PLUGINS_PANEL_PLUGIN_NAME,
  PluginsPanel,
} from './plugins/plugins-panel';
export {
  AGENTS_PLUGIN_NAME,
  AgentsPlugin,
  DEFAULT_DATALAYER_AGENTSPEC,
  SandboxSelector,
  browserSource,
  createBrowserSandboxService,
  createServerSandboxService,
  createSwitchableSandboxService,
  suppliedSource,
  useOptionalSandboxService,
  useSandboxService,
  type AgentsConfig,
  type AgentsOutput,
  type SandboxExecution,
  type SandboxService,
  type SandboxTarget,
  type ServiceManagerSource,
  type SwitchableSandboxService,
} from './plugins/agents';
export { DocumentPlugin, DOCUMENT_PLUGIN_NAME } from './plugins/document';
export {
  DocumentToolbarPlugin,
  DOCUMENT_TOOLBAR_PLUGIN_NAME,
} from './plugins/document-toolbar';
export {
  ShellPlugin,
  EditorSelector,
  SHELL_PLUGIN_NAME,
  NONE_EDITOR,
  chooseEditor,
  type ShellPluginConfig,
} from './plugins/shell';
export { ModelsPlugin, MODELS_PLUGIN_NAME } from './plugins/models';
export { NotebookPlugin, NOTEBOOK_PLUGIN_NAME } from './plugins/notebook';
export {
  SpreadsheetPlugin,
  SPREADSHEET_PLUGIN_NAME,
  SPREADSHEET_SURFACE_ID,
} from './plugins/spreadsheet';
export {
  NotebookToolbarPlugin,
  NOTEBOOK_TOOLBAR_PLUGIN_NAME,
} from './plugins/notebook-toolbar';

// The window a page puts around Agent, and the slots that make its title bar
// extensible.
export {
  WindowFrame,
  WindowFramePlugin,
  WINDOW_ACTIONS_SLOT,
  WINDOW_CONTROLS_SLOT,
  WINDOW_FRAME_PLUGIN_NAME,
  type WindowFrameProps,
} from './plugins/window-frame';
export { AgentCommandsPlugin, COMMANDS_PLUGIN_NAME } from './plugins/commands';
export {
  AgentScrollbarPlugin,
  SCROLLBAR_PLUGIN_NAME,
} from './plugins/scrollbar';
export { PromptPlugin, PROMPT_PLUGIN_NAME } from './plugins/prompt';
// The UI plugins a builder defines in the Studio, without code (`customUi`):
// the rules, the views the Studio previews with a sample result, the plugins.
export {
  CUSTOM_UI_FORMATS,
  CUSTOM_UI_ICONS,
  CUSTOM_UI_ICON_COMPONENTS,
  CUSTOM_UI_KINDS,
  CUSTOM_UI_LIMITS,
  CUSTOM_UI_PLACEMENTS,
  CUSTOM_UI_WORDS,
  CustomUiButton,
  CustomUiIndicator,
  CustomUiMessageCard,
  customUiPlacementOf,
  customUiPluginId,
  customUiPluginsFor,
  fillCustomUiTurn,
  formatCustomUiValue,
  isCustomUiPath,
  readCustomUiPath,
  validateCustomUi,
  type CustomUiIcon,
  type CustomUiPlacement,
  type CustomUiViewProps,
} from './plugins/custom-ui';
// Agent, ready to drop into somebody else's page.
export { AgentEmbed, type AgentEmbedProps } from './embed/AgentEmbed';
// An agent as a React component of the host's own page, in visitor,
// runtime, server or Datalayer mode: what `<datalayer-agent>` wraps.
export {
  Agent,
  AgentSkeleton,
  specOfAgent,
  resolveAgent,
  resolvedSpec,
  visitorApiOf,
  visitorInferenceOf,
  type AgentOnDatalayer,
  type AgentProps,
  type AgentRunsOn,
  type AgentOnRuntime,
  type AgentOnServer,
  type AgentAsVisitor,
  type ResolvedAgent,
} from './Agent';
// What an agent is, from its spec's `presentation`, in the left panel:
// a host's plugin, added to the agent it shows.
export {
  AgentPresentationPlugin,
  AGENT_PRESENTATION_PLUGIN_NAME,
  agentPresentationPlugin,
  presentationLabel,
  presentationOf,
  type PresentationLinks,
} from './plugins/agent-presentation';
// The agent that answers on a runtime, and the session it holds.
export {
  NO_SUCH_AGENT,
  OLDER_RUNTIME,
  readAgentSessions,
  readAgentUid,
  readRuntimeAgents,
  readRuntimeSessions,
  runtimeAgentAnswering,
  runtimeAgentsOf,
  useAgentUid,
  useRuntimeAgent,
  type AgentUidFound,
  type RuntimeAgentEntry,
  type RuntimeAgentFound,
  type RuntimeSessions,
} from './runtimeAgent';
// An agent in another product's page: the React component, the
// `<datalayer-agent>` element, and the snippet a host pastes.
export {
  EmbeddedAgent,
  AgentFloating,
  embedAssistantCharacter,
  type EmbeddedAgentProps,
  type AgentRendererExtras,
  type AgentFloatingProps,
  type EmbedSession,
  useEmbedSession,
  useHostBridge,
} from './embed/EmbeddedAgent';
export {
  EMBED_SESSION_KEY_PREFIX,
  embedSessionKey,
  visitOfToken,
} from './embed/embedSession';
// The host page and an embedded agent, talking.
export {
  HOST_CONTEXT_COMMAND,
  HOST_CONTEXT_TOOL,
  HOST_TOOLS_BUNDLE,
  hostAgentTools,
  hostCommand,
  hostCommands,
  hostPlugin,
  hostNotAllowed,
  hostRefused,
  hostTool,
  hostToolsOf,
  hostUserRunProps,
  fetchUserToken,
  signedUser,
  type SignedUserToken,
  type AgentEmbedHost,
  type HostEvent,
  type HostFunction,
  type HostQuestion,
} from './embed/hostBridge';
export {
  defineDatalayerAgentElement,
  type DatalayerAgentElementOptions,
} from './embed/element';
export {
  EMBED_ATTRIBUTES,
  EMBED_HOST_VARIABLES,
  EMBED_TAG,
  embedLookOf,
  embedSnippetOf,
  floatingViewOf,
  languageOf,
  resumeOf,
  type EmbedLook,
  type EmbedSnippetOptions,
} from './embed/embedConfig';
export {
  SubagentActivityPlugin,
  SubagentPulse,
  SUBAGENT_ACTIVITY_PLUGIN_NAME,
} from './plugins/subagent-activity';

// The set a workspace normally has, so a host starts from a working Agent
// rather than assembling one — and never from the example.
export { agentPlugins, type AgentPresetOptions } from './presets';

// The extensions that group them, for hosts that would rather install a
// capability than assemble one.
export { DocumentExtension, NotebookExtension } from './extensions';

// Agents: what one does when its agent calls a tool — the rules a
// person wrote, decided on what the tool does.
export {
  BEHAVIOURS as AGENT_BEHAVIOUR_ORDER,
  DEFAULT_BEHAVIOURS as AGENT_DEFAULT_BEHAVIOURS,
  behaviourFor,
  classesOf,
  isReadOnly,
  toolBehaviours,
  toolEscalations,
  type BehaviourOptions,
  type ToolArguments,
  AGENT_SCHEMA,
  AGENTSPEC_KEY_ORDER,
  DEFAULT_LAYOUTS as AGENT_DEFAULT_LAYOUTS,
  dumpAgentspec,
  emptyAgentspec,
  parseAgentspec,
  AgentRenderer,
  checkAgent,
  checkAgentspec,
  isOrganizationFrame,
  ORGANIZATION_FRAME_PREFIX,
  type AgentCheck,
  type CheckContext,
  defineAgentPlugin,
  type AgentRendererProps,
  type AgentInstance,
  agentLayoutOptions,
  readAgentspecYaml,
  writeAgentspecYaml,
  type ParsedAgentspec,
  agentComponents,
  customComponentEntry,
  customComponentOf,
  customComponentProblems,
  customComponentsProblems,
  folderSourceUrl,
  hasFolderModules,
  isFolderSource,
  pageOutputShows,
} from './agents';
