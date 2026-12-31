/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The plugins an Agent workspace normally has.
 *
 * A host builds a workspace by choosing plugins, which is the point of the
 * architecture and also a lot to get right before seeing anything. This is the
 * set the examples agent runs, as a function, so a third party can start from a
 * working Agent and take things out rather than assemble one from nothing.
 *
 * It exists because the landing page was importing the *example* to get it.
 * An example is written to be read: its props are demonstration switches, its
 * wiring is whatever made the demo clearest, and nothing about it is a promise.
 * A page that embeds Agent needs the plugins, not the demonstration — and the
 * two drifting apart should not be able to break somebody's home page.
 *
 * ```tsx
 * const reactor = buildAgentReactor(agentPlugins({ serverUrl, target: 'browser' }));
 * <AgentWorkspace reactor={reactor} serverUrl={serverUrl} agentId={agentId} />
 * ```
 *
 * The plugin graph is not among them: a host that shows it adds
 * `GraphViewPlugin` (`./plugins/graph`) to the list itself. It brings
 * `@datalayer/reactor-graph` and ECharts with it, which a workspace that never
 * draws the graph — an embedded agent — should not load.
 *
 * @module agents/presets
 */

import { configurePlugin, type PluginRef } from '@datalayer/reactor';
import { ThemePlugin } from '@datalayer/primer-addons/lib/reactor';
import { SubagentActivityPlugin } from './plugins/subagent-activity';
import { A2uiPlugin } from './plugins/a2ui';
import { ShellPlugin } from './plugins/shell';
import { PromptPlugin } from './plugins/prompt';
import { AgentspecsPlugin } from './plugins/agentspecs';
import {
  AgentsPlugin,
  type AgentsConfig,
  type SandboxTarget,
} from './plugins/agents';
import {
  ChatPlugin,
  type ChatPluginConfig,
  type ChatPresence,
} from './plugins/chat';
import { ChatHeaderPlugin } from './plugins/chat-header';
import { createA2uiSurfacePlugin } from './plugins/a2ui-surface';
import { createPapSignInPlugin } from './plugins/poppy-sign-in';
import { BrowserSessionPlugin } from './plugins/browser-session';
import { ShieldDisplaysPlugin } from './plugins/shield-displays';
import { createMcpAppsPlugin } from './plugins/mcp-apps';
import { AgentOutputsXlsxPlugin } from './plugins/agent-outputs/xlsx';
import { ChatViewPlugin } from './plugins/chat-view';
import { DocumentViewPlugin } from './plugins/document-view';
import { InputPromptPlugin } from './plugins/input-prompt';
import { NotebookViewPlugin } from './plugins/notebook-view';
import { SpreadsheetPlugin } from './plugins/spreadsheet';
import { SpreadsheetViewPlugin } from './plugins/spreadsheet-view';
import { AgentCommandsPlugin } from './plugins/commands';
import { ModelsPlugin } from './plugins/models';
import { PluginsPanelPlugin } from './plugins/plugins-panel';
import { WindowFramePlugin } from './plugins/window-frame';
import { DocumentExtension, NotebookExtension } from './extensions';
import { AgentPageLayoutPlugin, type PageSize } from './plugins/page-layout';
import type { ResumedThread, ThemeOverrides } from '../types/chat';
import {
  maxTurnsOf,
  type ChatCallToAction,
} from '../chat/anonymous/anonymousMode';
import {
  agentUiChoicesOf,
  agentUiPluginsFor,
  disabledUiOf,
  lockedUiPluginsFor,
} from './agentUiPlugins';
import type { AgentUiChoice } from './agentUiChoices';
import { limitedPreviewPlugin } from './plugins/limited-preview';
import { customUiPluginsFor } from './plugins/custom-ui';
import { getAgentspecs } from '../specs/agents';
import type { UiChoice } from '../types/agentspecs';

export type AgentPresetOptions = {
  /** Where the agent runtimes service is. */
  serverUrl?: string;
  /** Where code runs: in the page, on a local server, or on Datalayer. */
  target?: SandboxTarget;
  /**
   * Which surface opens beside the chat.
   *
   * A surface id rather than a fixed union, because the surfaces are
   * contributed: an editor plugin the preset has never heard of is still a
   * valid answer, and `'none'` is how a host asks for the chat alone.
   *
   * The notebook when unsaid, and none when `editors` is off. Said with
   * `editors` off, it is honoured: the surface of a plugin the host mounts —
   * an agent's page — opens beside the chat without the notebook and
   * the document.
   */
  defaultEditor?: ChatPluginConfig['defaultSurface'];
  /** Whether the chat offers its surface switcher. */
  showViewSelector?: boolean;
  /** Whether the chat draws its own header. */
  hideChatHeader?: boolean;
  /**
   * Whether the chat's header offers `+` (a new chat) and the bin (clear).
   * Off by default; see `ChatPluginConfig.headerButtons`.
   */
  chatHeaderButtons?: boolean;
  /** Where the prompt sits. Passed through to the chat plugin. */
  promptPlacement?: ChatPluginConfig['promptPlacement'];
  /**
   * Whether the composer takes the caret when the workspace opens. True by
   * default — the workspace is there to be typed into. A host that embeds the
   * Agent workspace as one section of a longer page passes `false`, so that mounting it
   * does not scroll the reader into the middle of the page.
   */
  autoFocusPrompt?: boolean;
  /**
   * Whether the openers show as labels by the composer. True by default; the
   * composer's suggestions menu offers them either way. See
   * `ChatPluginConfig.suggestionLabels`.
   */
  suggestionLabels?: boolean;
  /**
   * Which elements the chat's empty state draws: the icon, the name, the
   * description and the suggestions. Each is drawn unless said `false`. See
   * `ChatPluginConfig.emptyState`.
   */
  emptyState?: import('../types/chat').EmptyStateShow;
  /**
   * Pixels to reserve at the top of the workspace when it goes full screen,
   * for a host's own fixed header. Passed through to the chat plugin — see
   * `ChatPluginConfig.fullScreenTopOffset` for what it changes and why
   * setting it also keeps full screen off the browser's real API.
   */
  fullScreenTopOffset?: number | string;
  /** Whether a person may choose between agent variants. */
  showAgentVariants?: boolean;
  /**
   * Whether the header offers the team's member picker. True by default; a
   * host that renders the choice itself passes `false`.
   */
  teamPicker?: boolean;
  /**
   * The page layout: the editor on a centred sheet, like a document, with
   * the composer docked above it at the sheet's own width and the
   * conversation in a panel beside it. Mounts `AgentPageLayoutPlugin`, which
   * hands the chat view's parts to primer-addons' page layout through the
   * `AgentChatLayout` point.
   */
  pageLayout?: boolean;
  /**
   * How the page layout arranges the parts: `page` (the default), the work
   * on a sheet with the conversation in a panel; or `split`, the
   * conversation and the work side by side with a hairline to drag. Only
   * read with `pageLayout`.
   */
  pageLayoutArrangement?: 'page' | 'split';
  /**
   * Where the page layout hangs the current turn on the composer: `below`
   * (the default), `above`, or `none`. Only read with `pageLayout`.
   */
  pageLayoutTurnPanel?: 'below' | 'above' | 'none';
  /**
   * How the page layout stands the composer over the page: `docked` (the
   * default) in a band above the canvas at the sheet's width, or `floating`
   * as a draggable card over the top of the canvas.
   */
  pageLayoutPrompt?: 'docked' | 'floating';
  /**
   * Which edge a floating composer starts at: `top` (the default) or
   * `bottom`. It is dragged from there either way. Only read with
   * `pageLayoutPrompt: 'floating'`.
   */
  pageLayoutPromptAnchor?: 'top' | 'bottom';
  /**
   * The page layout's sheet: free (the default) at its reading width, or a
   * paper — `{ format: 'letter' }`, `{ format: 'a4' }` — whose width it
   * takes and whose height it is at least; a free `width` or `height` over
   * either. Only read with `pageLayout`.
   */
  pageLayoutSize?: PageSize;
  /**
   * What the turn panel draws under the reply: the full turn footer
   * (counters, copy, dismiss — the default), `actions` only, or `none`.
   */
  pageLayoutTurnPanelFooter?: 'full' | 'actions' | 'none';
  /**
   * The agent summary badge in the workspace header. On by default; a host
   * whose page already introduces the agent switches it off.
   */
  agentSummary?: boolean;
  /** The team whose agents are offered. */
  teamId?: string;
  /**
   * What a visitor's key for an in-page agent is for: `team:<id>`,
   * `scene:<id>`, an agent (an example's id, `at:<slug>`,
   * `library:<uid>`) or `battle:<id>`; ai-inference serves the key the models
   * of what it names. Unsaid, the team's (`team:<teamId>`), else none.
   */
  visitorFor?: string;
  /** What a local agent is created from, when one is. */
  localAgent?: AgentsConfig['localAgent'];
  /** The agentspec a Datalayer runtime is allocated with (the `datalayer` target). */
  datalayerAgentSpecId?: string;
  /** What the agent on that runtime is created with besides its spec — an `agentspec`. */
  datalayerCreatePayload?: Record<string, unknown>;
  /** A conversation without an account, on the agent's own runtime. */
  datalayerVisitors?: AgentsConfig['datalayerVisitors'];
  /** A deployment's agent, already on its always-on runtime. */
  datalayerOnRuntime?: AgentsConfig['datalayerOnRuntime'];
  /** An embed token: the embedded agent's session, and nothing else. */
  embedToken?: string;
  /**
   * The token the server at `serverUrl` takes for its owner's routes
   * (`AgentsConfig.serverToken`): the signed-in person's for a runtime that
   * is theirs. Given as it is, or as a getter read each time it is sent.
   */
  serverToken?: AgentsConfig['serverToken'];
  /** The target is the host's to fix, even with the agent control hidden. */
  targetFixed?: boolean;
  /** The theme the conversation wears, by name; the person's unless said. */
  themeVariant?: string;
  /** Laid over that theme, by mode: an agent's accent. */
  themeOverrides?: ThemeOverrides;
  /** The mode the conversation is drawn in, when the host decides it; the person's unless said. */
  colorMode?: 'light' | 'dark';
  /** Who is answering, as the person meets them. */
  presence?: ChatPresence;
  /**
   * Run as an anonymous visitor: the chat
   * mints the temporary key itself on the agent's own runtime
   * (`datalayerVisitors`) and draws the limited preview — see
   * `ChatPluginConfig.anonymous`.
   */
  runAsAnonymous?: boolean;
  /**
   * With `runAsAnonymous`, the turns a visitor has today, as the chat counts
   * and shows them; unsaid, the chat enforces no limit (the runtime's holds).
   */
  maxTurns?: number;
  /** With `runAsAnonymous`, where *Sign in* goes; Datalayer's sign-in page, back here, unsaid. */
  signInUrl?: string;
  /** With `runAsAnonymous`, what *Sign in* does, in place of going to `signInUrl`. */
  onSignIn?: () => void;
  /** With `runAsAnonymous`, the box's call to action in the host's words, in place of *Sign in*. */
  callToAction?: ChatCallToAction;
  /** Whether the counters are shown under the prompt; on unless said. */
  showTokenUsage?: boolean;
  /** Whether the footer shows the MCP server menu; on unless said. */
  showMcpMenu?: boolean;
  /** Whether the footer shows the skills menu; on unless said. */
  showSkillsMenu?: boolean;
  /** Whether MCP and skills shortcuts are repeated inside the input box. */
  showInlineEquipmentMenus?: boolean;
  /** Whether the footer lists runtime and frontend tools. */
  showToolsMenu?: boolean;
  /** Its voice, when it has one: the chat's `voice`. */
  voice?: ChatPluginConfig['voice'];
  /** The conversation to go on with: an embed's session after a reload. */
  thread?: ResumedThread;
  /**
   * The agentspec the local agent is created from, by id.
   *
   * Shorthand for the `localAgent` payload every host was writing out by
   * hand; `localAgent`, when both are given, wins — it is the longhand.
   */
  localAgentSpec?: string;
  /**
   * The chat's composer in a floating, draggable card.
   *
   * Sets the chat's `promptPlacement` to `'floating'` — it is the same
   * composer, card included — and mounts `PromptPlugin` for the `/prompt`
   * command that focuses it: the two halves of one decision, taken together.
   * Wins over `promptPlacement` when both are given.
   */
  floatingPrompt?: boolean;
  /**
   * Whether the notebook, document and spreadsheet editors are mounted
   * beside the chat.
   *
   * True by default. A host that wants the chat alone passes `false`: the
   * editor plugins, their toolbars and the surface strip all stay out,
   * and the chat opens on no surface — rather than mounting editors and
   * hiding the way to them, which leaves a workspace that still speaks of
   * cells and documents.
   */
  editors?: boolean;
  /**
   * Whether the workspace holds a conversation at all.
   *
   * True by default. A host whose one view is a page of its own — an
   * agent that answers in its page and has no agent to talk to, a
   * decision — passes `false`: the chat and its composer, the
   * agents, the models, the editors and the page layout all stay out, so
   * that nothing is launched or fetched for a conversation nobody has, and
   * the workspace opens on the view a host's plugin contributes.
   */
  conversation?: boolean;
  /**
   * The editor choice in the workspace header rather than above the chat.
   *
   * Mounts `ShellPlugin` and switches the chat's own surface strip off —
   * again both halves of one decision: two controls offering the same choice
   * would eventually disagree about what is open.
   */
  editorSelector?: boolean;
  /** Ctrl-K over whatever the mounted plugins contribute. */
  commandPalette?: boolean;
  /** The sidebar that switches plugins on and off. */
  pluginsPanel?: boolean;
  /**
   * The window chrome's slots.
   *
   * The frame itself is composed by the host — see `WindowFrame` — but the
   * plugin is what opens its title bar to contributions, so a host that frames
   * Agent wants this on.
   */
  windowFrame?: boolean;
  /**
   * Called once, the first time a person sends a message through the
   * composer. Passed straight through to `InputPromptPlugin`'s own config —
   * see `InputPromptPluginConfig.firstPromptHook` for what it is for and
   * when it fires.
   */
  firstPromptHook?: () => void;
  /**
   * The agent's own UI plugins, by the ids its spec names under `ui`
   * (`agentUiPlugins`): the Marketer's post previews, the Shopper's
   * basket… Unsaid, those of the spec the workspace creates
   * (`datalayerAgentSpecId`, else `localAgentSpec`). An anonymous visitor
   * (`runAsAnonymous`, `datalayerVisitors`) gets only those that need no
   * connection of theirs, and those that need one and go in the chat's
   * chrome drawn locked in the title bar, each signing them in
   * (`lockedUiPluginsFor`).
   */
  uiPlugins?: ReadonlyArray<string | UiChoice>;
  /**
   * What the limited preview names as disabled for an anonymous visitor:
   * the UIs that keep from them what needs their own connection, by these
   * choices (`disabledUiOf`). An agent passes its own `ui` and its
   * agent's (`agentPreset`'s `workspace.disabledUi`), its workspace's spec
   * being the bootstrap one; unsaid, the agent's UI (`uiPlugins`, else the
   * spec's).
   */
  disabledUi?: ReadonlyArray<string | UiChoice | AgentUiChoice>;
};

/**
 * What the limited-preview indicator names as disabled: the agent's own UI when the host passes it
 * (`disabledUi`), else the agent's.
 */
export function limitedPreviewDisabled(
  options: Pick<
    AgentPresetOptions,
    'disabledUi' | 'uiPlugins' | 'datalayerAgentSpecId' | 'localAgentSpec'
  >,
): string[] {
  return disabledUiOf(
    options.disabledUi ??
      options.uiPlugins ??
      agentUiChoicesOf(options.datalayerAgentSpecId ?? options.localAgentSpec),
  );
}

/**
 * The standard set, with the options a host usually varies.
 *
 * Defaults are the embeddable ones: code runs in the page, so nothing has to
 * be installed or signed into, and the switches a demonstration wants are off.
 */
export function agentPlugins(options: AgentPresetOptions = {}): PluginRef[] {
  const {
    serverUrl,
    target = 'browser',
    defaultEditor: askedEditor,
    showViewSelector = true,
    hideChatHeader = false,
    chatHeaderButtons = false,
    promptPlacement,
    autoFocusPrompt = true,
    suggestionLabels = true,
    emptyState,
    fullScreenTopOffset = 0,
    showAgentVariants = false,
    agentSummary = true,
    teamId,
    visitorFor,
    teamPicker = true,
    pageLayout = false,
    pageLayoutArrangement = 'page',
    pageLayoutTurnPanel = 'below',
    pageLayoutPrompt = 'docked',
    pageLayoutPromptAnchor = 'top',
    pageLayoutSize,
    pageLayoutTurnPanelFooter = 'full',
    localAgent,
    localAgentSpec,
    datalayerAgentSpecId,
    datalayerCreatePayload,
    datalayerVisitors,
    datalayerOnRuntime,
    embedToken,
    serverToken,
    targetFixed,
    themeVariant,
    themeOverrides,
    colorMode,
    presence,
    runAsAnonymous = false,
    maxTurns,
    signInUrl,
    onSignIn,
    callToAction,
    showTokenUsage,
    showMcpMenu,
    showSkillsMenu,
    showInlineEquipmentMenus,
    showToolsMenu,
    voice,
    thread,
    floatingPrompt = false,
    editorSelector = false,
    editors = true,
    conversation = true,
    commandPalette = false,
    pluginsPanel = false,
    windowFrame = false,
    firstPromptHook,
    uiPlugins,
  } = options;
  // The agent's own UI, and whether a visitor's chat draws it.
  const agentUi =
    uiPlugins ?? agentUiChoicesOf(datalayerAgentSpecId ?? localAgentSpec);
  const visitorUi = runAsAnonymous || Boolean(datalayerVisitors);
  const defaultEditor = askedEditor ?? (editors ? 'notebook' : 'none');

  // A workspace without a conversation: the theme, the shell's points, and
  // the host's chrome; its view is a host's plugin's.
  if (!conversation) {
    return [
      ThemePlugin,
      configurePlugin(ShellPlugin, {
        defaultEditor: 'none',
        showSelector: false,
      }),
      ...(commandPalette ? [AgentCommandsPlugin] : []),
      ...(pluginsPanel ? [PluginsPanelPlugin] : []),
      ...(windowFrame ? [WindowFramePlugin] : []),
    ] as PluginRef[];
  }

  return [
    // The chat owns the editor beside it, so which one opens is its
    // configuration rather than the workspace's.
    configurePlugin(ChatPlugin, {
      defaultSurface: defaultEditor,
      // The chat's strip stands down when the header selector offers the
      // same choice; see `editorSelector` — and when there is no editor
      // to choose.
      showSurfaceSelector: editors && showViewSelector && !editorSelector,
      hideHeader: hideChatHeader,
      headerButtons: { newChat: chatHeaderButtons, clear: chatHeaderButtons },
      promptPlacement: floatingPrompt ? 'floating' : promptPlacement,
      autoFocusPrompt,
      suggestionLabels,
      emptyState: {
        icon: emptyState?.icon !== false,
        name: emptyState?.name !== false,
        description: emptyState?.description !== false,
        suggestions: emptyState?.suggestions !== false,
      },
      fullScreenTopOffset,
      themeVariant,
      themeOverrides,
      colorMode,
      presence,
      ...(runAsAnonymous
        ? {
            anonymous: {
              ...(maxTurnsOf(maxTurns)
                ? { maxTurns: maxTurnsOf(maxTurns) }
                : {}),
              ...(signInUrl ? { signInUrl } : {}),
              ...(onSignIn ? { onSignIn } : {}),
              ...(callToAction ? { callToAction } : {}),
            },
          }
        : {}),
      showTokenUsage,
      showMcpMenu,
      showSkillsMenu,
      showInlineEquipmentMenus,
      showToolsMenu,
      ...(voice ? { voice } : {}),
      ...(thread ? { thread } : {}),
    }),
    // The composer and the title bar are plugins of their own: the chat
    // assembles their props, these render them. In the preset by default —
    // a chat without a composer is a demonstration, not a chat — and each is
    // still switched individually in the plugins panel.
    configurePlugin(InputPromptPlugin, { firstPromptHook }),
    ChatHeaderPlugin,
    // An agent whose spec binds a tool to the `a2ui-surface` renderer gets
    // its surfaces drawn and submitted without a line of host code. Idle
    // for every other agent: it answers only for tools some spec bound. An
    // instance of this workspace's own, as the sign-in card's and the MCP
    // Apps' below: each holds its workspace's `send`.
    createA2uiSurfacePlugin(),
    // *Sign in at a company*, where the gateway's `pap_sign_in` answers: its
    // own renderer and binding, beside the surfaces rather than inside them.
    createPapSignInPlugin(),
    // *Sign in to LinkedIn* in the runtime's own browser, where its agents use
    // the linkedin server and it holds no session: nothing drawn otherwise —
    // a visitor gets it locked below instead.
    BrowserSessionPlugin,
    // A native agent's diff and terminal, where its tool results carry them:
    // two renderers, no binding — the display says what it is.
    ShieldDisplaysPlugin,
    // The app an MCP server ships with a tool, drawn where the tool call
    // is: one renderer, no binding. Its frame and the MCP Apps SDK load when
    // a first app is drawn. An instance of this workspace's own: it holds
    // the workspace's runtime, session and `send`, and two chats on a page
    // must not relay each other's apps.
    createMcpAppsPlugin(),
    // The agent's own: what its spec names under `ui` — each draws one of
    // its tools or one fact, so every other chat stays as it was.
    ...agentUiPluginsFor(agentUi, { anonymous: visitorUi }),
    // The UI its builder defined in the Studio, without code (`customUi`):
    // cards, buttons and indicators that only show and send turns, so a
    // visitor has them too.
    ...customUiPluginsFor(
      datalayerAgentSpecId || localAgentSpec
        ? getAgentspecs((datalayerAgentSpecId || localAgentSpec) as string)
            ?.customUi
        : undefined,
    ),
    // To a visitor, what of it needs their own connection, locked in the
    // title bar: *Sign in to LinkedIn*, *Sign in to post on X*…
    ...(visitorUi ? lockedUiPluginsFor(agentUi) : []),
    // To an anonymous visitor, the limited preview beside the composer —
    // the turns left today, what signing in keeps, what is disabled — with
    // the page tools that read and mark it.
    ...(runAsAnonymous
      ? [limitedPreviewPlugin(limitedPreviewDisabled(options))]
      : []),
    // An XLSX the agent gives, read-only in Cells in its message: the
    // renderer loads Cells when a workbook is drawn, so it costs a chat
    // with none nothing.
    AgentOutputsXlsxPlugin,
    // One footer icon per view, in the composer where the writing hand
    // already is. Each editor's icon withdraws while its editor is not
    // contributed, so mounting these unconditionally costs an absent editor
    // nothing.
    ChatViewPlugin,
    ...(editors
      ? [NotebookViewPlugin, DocumentViewPlugin, SpreadsheetViewPlugin]
      : []),
    configurePlugin(AgentsPlugin, {
      serverUrl,
      serverToken,
      target,
      datalayerAgentSpecId,
      datalayerCreatePayload,
      datalayerVisitors,
      datalayerOnRuntime,
      embedToken,
      targetFixed,
      showAgentVariants,
      showAgentSummary: agentSummary,
      teamId,
      visitorFor,
      showTeamPicker: teamPicker,
      localAgent:
        localAgent ??
        (localAgentSpec
          ? {
              createPayload: {
                description: `Local agent from the ${localAgentSpec} spec`,
                agent_library: 'pydantic-ai',
                agent_spec_id: localAgentSpec,
                enable_codemode: false,
              },
            }
          : undefined),
    }),
    // Two extensions rather than four plugins: each delivers an editor and the
    // toolbar that reports on it. Every member is still switched individually.
    // The spreadsheet has no toolbar plugin of its own (Cells draws its
    // chrome), so it is a plugin, not an extension; its view is lazy, so
    // Cells loads only when a workbook is opened.
    ...(editors
      ? [NotebookExtension, DocumentExtension, SpreadsheetPlugin]
      : []),
    A2uiPlugin,
    AgentspecsPlugin,
    ModelsPlugin,
    // The Primer portal root, kept in the agent's color mode, and the
    // command that toggles it. Unconditional: every workspace portals
    // something, and the palette's dependency alone would tie the theme to
    // whether Ctrl-K happens to be mounted.
    ThemePlugin,
    // A delegation, visible: the subagent's icon pulses in the prompt's
    // header while it works. Unconditional, because a parent that has handed
    // work off is otherwise indistinguishable from one that has stopped.
    SubagentActivityPlugin,
    // The shell plugin is unconditional: it declares the points the others
    // extend, and a workspace where extending works only if a selector
    // happens to be on is a workspace with a trap in it. The selector itself
    // stays behind the old switch.
    configurePlugin(ShellPlugin, {
      defaultEditor,
      showSelector: editors && editorSelector,
    }),
    ...(floatingPrompt ? [PromptPlugin] : []),
    ...(pageLayout
      ? [
          configurePlugin(AgentPageLayoutPlugin, {
            arrangement: pageLayoutArrangement,
            turnPanel: pageLayoutTurnPanel,
            turnPanelFooter: pageLayoutTurnPanelFooter,
            prompt: pageLayoutPrompt,
            promptAnchor: pageLayoutPromptAnchor,
            pageSize: pageLayoutSize,
          }),
        ]
      : []),
    ...(commandPalette ? [AgentCommandsPlugin] : []),
    ...(pluginsPanel ? [PluginsPanelPlugin] : []),
    ...(windowFrame ? [WindowFramePlugin] : []),
  ] as PluginRef[];
}

export default agentPlugins;
