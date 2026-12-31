/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The workspace: one view, and slots for whatever a plugin wants beside it.
 *
 * The base is blank. It renders no prompt, no chat, no editor — those are all
 * plugins, and a workspace mounted with none of them shows an empty frame,
 * which is the honest picture of what the shell actually is. Even the prompt
 * belongs to the chat plugin: it is the chat's input, and putting it in the
 * shell made a workspace without a chat carry an input box wired to nothing.
 *
 * What the shell keeps is what only it can do: hold the view host, render the
 * slots, and dispatch a typed message against every command every plugin
 * contributed. That last one stays here — as `workspace.submit` — because no
 * single plugin can see the others' commands.
 *
 * It mounts no providers of its own (no theme, no router, no query client): the
 * entry point owns those and the workspace inherits them, which is what lets
 * the same component run as a page, inside the Datalayer platform, and later inside
 * a JupyterLab panel.
 *
 * @module agents/shell/AgentWorkspace
 */

import type { JSX } from 'react';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import type { ReactNode } from 'react';
import { Box } from '@datalayer/primer-addons';
import {
  buildReactorFromPlugins,
  onView,
  type BuildOptions,
  type PlatformInput,
  type PluginRef,
  type ReactorPlatform,
} from '@datalayer/reactor';
import {
  ReactorSlot,
  ReactorViewHost,
  useContributions,
  useReactorEvent,
  useSlotComponents,
  useReactor,
} from '@datalayer/reactor/react';
import {
  AgentCommand,
  AgentSlots,
  AgentViewType,
  canOpenView,
  createPromptChannel,
  createSessionChangeChannel,
  parseCommand,
  agentSurfaceId,
  type AgentChatViewModes,
  type AgentWorkspaceContext,
  type SandboxSnapshot,
  type ViewControls,
} from '../core';
import { SIDEBAR_WIDTH } from '../plugins/plugins-panel';
import { ViewSwitcher } from './ViewSwitcher';
import { SidebarRail } from './SidebarRail';
import { SidePanel, SidePanelToggle, useSidePanels } from './SidePanel';

export type AgentWorkspaceProps = {
  /** Server backing this session. */
  serverUrl: string;
  /** Agent bound to the session. */
  agentId: string;
  conversationId?: string;
  model?: string;
  sandbox?: SandboxSnapshot;
  /** Plugins to mount. Ignored when `reactor` is given. */
  extensions?: PluginRef[];
  /** A prebuilt platform, for hosts that assemble their own. */
  reactor?: ReactorPlatform;
  /**
   * Whether the workspace registers and starts the platform.
   *
   * A host that renders its own reactor-aware UI *around* the workspace — a
   * plugin checkbox list, say — has to register the platform before that UI
   * renders, and therefore owns the lifecycle. Passing `false` stops the
   * workspace from starting it a second time.
   */
  manageReactor?: boolean;
  /** View to open on. Defaults to the first that can be opened. */
  initialViewType?: string;
  /**
   * Where a prompt goes when no view answers it.
   *
   * A host embedding the workspace in something that already has a
   * conversation — the Datalayer platform — takes the message itself.
   */
  onSend?: (message: string, workspace: AgentWorkspaceContext) => void;
  /**
   * How much room there is.
   *
   * `page` is the default: the shell owns the viewport. `panel` is a
   * JupyterLab side panel — a column, not a page — where the switcher shows
   * icons rather than labels and the header wraps instead of overflowing. The
   * views are the same views; only the chrome around them gives way.
   */
  layout?: 'page' | 'panel';
  /**
   * Whether the header offers a choice of view.
   *
   * True by default. False when the host has already decided what the
   * workspace is for — an embed that exists to show one notebook does not
   * want a tab strip inviting the reader somewhere else — and the workspace
   * opens on `initialViewType` and stays there.
   */
  showViewSelector?: boolean;
  /**
   * Whether the workspace draws its header row.
   *
   * True by default. False removes the row entirely — the view switcher and
   * every control a plugin contributed to it — for a host whose own page
   * already frames the workspace and does not want a second bar of chrome
   * inside it.
   *
   * The plugins stay switched on: this hides where their controls are
   * rendered, not what they do. A plugin that contributes a header button and
   * a service keeps the service, and the button is simply never mounted.
   */
  showHeader?: boolean;
  /** Override the plugins' default open panels for this workspace. */
  initialSidePanel?: 'left' | 'right';
  /**
   * Extra controls for the chat's own title bar.
   *
   * For a host with something to add beside the agent's name — a link back to
   * its page, a close button — without writing a plugin to add it. Anything
   * that belongs to a capability rather than to this embed should contribute
   * to `AgentSlots.chatHeader` instead, and both end up in the same row.
   */
  chatHeaderActions?: ReactNode;
  /**
   * The chat's view, kept by the host: offered in the chat's title bar by
   * its view-mode toggle. The host draws the view picked — for the
   * assistant, a chat layout (`AgentChatLayout`) that hands the transcript
   * and the composer to `ChatFloating`'s assistant mode.
   */
  chatViewModes?: AgentChatViewModes;
  /**
   * The host's own controls for the workspace header row.
   *
   * The same bargain as `chatHeaderActions`, for the other header: a page
   * embedding the workspace should not have to write a plugin to put its two
   * menus in the row. Rendered before the plugins' contributions, so the
   * host's additions read as part of the page; plugins reach the same row
   * through `AgentSlots.header`.
   */
  headerActions?: ReactNode;
  /**
   * Where the header's controls go, when not in a row of their own.
   *
   * A host that already draws a bar above the workspace — a window's title
   * bar, a frame with its own tabs — hands over an element in it, and the
   * controls the header would have carried (the host's `headerActions`, every
   * plugin's `AgentSlots.header` contribution, the view switcher) are rendered
   * there instead, and the workspace draws no header row. They stay inside
   * the workspace's React tree, so they keep their context and their state.
   *
   * `null` while the host's element is not mounted yet: nothing is rendered,
   * and no row is drawn in its place.
   */
  headerContainer?: HTMLElement | null;
  /**
   * The sidebar as a rail: a narrow column of line icons, one per
   * panel, and the chosen panel beside it — rather than every panel stacked
   * in one column. False by default; an agent's shell asks for it. In
   * a `panel` layout the sidebar stays a stack under the view.
   */
  sidebarRail?: boolean;
  /**
   * Offer the page's frontend tools to a browser's agent through WebMCP,
   * by default: the `webmcp` option of the platform the workspace builds
   * (`buildReactorFromPlugins(extensions, { webmcp: true })`), which its
   * chat reads. A host that hands its own `reactor` builds it with the
   * option itself. False by default.
   */
  webmcp?: boolean;
};

/** What the workspace says where its view goes, while there is none to draw. */
export const WORKSPACE_WORDS = {
  /** A view's code on its way, or the platform still starting. */
  loading: 'Loading…',
  /** The platform started, and no plugin contributed a view. */
  noView: 'No view is available yet.',
} as const;

/** Build the platform for a set of plugins, and of extensions grouping them. */
export function buildAgentReactor(
  extensions: PlatformInput[],
  options: BuildOptions = {},
): ReactorPlatform {
  return buildReactorFromPlugins(extensions, options);
}

export function AgentWorkspace(props: AgentWorkspaceProps): JSX.Element {
  const {
    serverUrl,
    agentId,
    conversationId,
    model,
    sandbox = { state: 'idle' as const },
    extensions = [],
    reactor: providedReactor,
    manageReactor = true,
    initialViewType,
    onSend,
    layout = 'page',
    showViewSelector = true,
    showHeader = true,
    chatHeaderActions,
    chatViewModes,
    headerActions,
    headerContainer,
    sidebarRail = false,
    initialSidePanel,
    webmcp = false,
  } = props;

  // Building the platform is a one-time act: rebuilding it on every render
  // would restart every plugin.
  const reactor = useMemo(
    () => providedReactor ?? buildAgentReactor(extensions, { webmcp }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [providedReactor],
  );
  useReactor(reactor, { autoStart: manageReactor });

  // Whether the platform's startup pass is over (`whenReady`): until it is, a
  // workspace with no view yet is loading, not empty — "No view is available
  // yet." is for a platform that started and contributed none. After
  // `useReactor`'s effects, so a platform it starts is awaited, not a resolved
  // promise from before its start. A platform its host leaves unstarted has
  // no startup pass: nothing is coming, and it says so.
  const [started, setStarted] = useState(false);
  useEffect(() => {
    let live = true;
    setStarted(false);
    const settle = () => {
      if (live) {
        setStarted(true);
      }
    };
    reactor.whenReady().then(settle, settle);
    return () => {
      live = false;
    };
  }, [reactor]);

  return (
    <WorkspaceBody
      starting={!started}
      serverUrl={serverUrl}
      agentId={agentId}
      conversationId={conversationId}
      model={model}
      initialSandbox={sandbox}
      initialViewType={initialViewType}
      onSend={onSend}
      layout={layout}
      showViewSelector={showViewSelector}
      showHeader={showHeader}
      chatHeaderActions={chatHeaderActions}
      chatViewModes={chatViewModes}
      headerActions={headerActions}
      headerContainer={headerContainer}
      sidebarRail={sidebarRail}
      initialSidePanel={initialSidePanel}
    />
  );
}

type BodyProps = Omit<
  AgentWorkspaceProps,
  'extensions' | 'reactor' | 'sandbox'
> & {
  initialSandbox: SandboxSnapshot;
  /** The platform's startup pass is not over: no view yet is loading, not none. */
  starting?: boolean;
};

/**
 * Split from `AgentWorkspace` so the hooks below run with the platform already
 * registered — `useContributions` needs a reactor in the store, and `useReactor`
 * registers it during the parent's render.
 */
function WorkspaceBody({
  serverUrl,
  agentId: initialAgentId,
  conversationId,
  model,
  initialSandbox,
  initialViewType,
  onSend,
  layout = 'page',
  showViewSelector = true,
  showHeader = true,
  chatHeaderActions,
  chatViewModes,
  headerActions,
  headerContainer,
  sidebarRail = false,
  initialSidePanel,
  starting = false,
}: BodyProps): JSX.Element {
  /*
   * Which agent the session is talking to.
   *
   * State rather than the prop straight through, because it can change from
   * inside: a picker in the header points the session at another agent, and
   * everything downstream — the chat's endpoint, the sandbox connection, the
   * notebook's id — reads it from the workspace.
   */
  const [agentId, setAgentId] = useState(initialAgentId);
  /* Minted once per mount, and deliberately not derived from `agentId`: the
   * surfaces outlive whichever agent is currently attached to them. */
  const surfaceIdRef = useRef(
    agentSurfaceId(conversationId ?? `session-${Date.now().toString(36)}`),
  );
  // A host that re-mounts the workspace on a different agent wins: its prop is
  // the session it means to open, and a stale in-page choice must not survive.
  useEffect(() => {
    setAgentId(initialAgentId);
  }, [initialAgentId]);
  // The thread the chat sends on, said by the chat (its session).
  const [thread, setThreadState] = useState<string | undefined>(undefined);
  const setThread = useCallback((next: string) => {
    setThreadState(current => (current === next ? current : next));
  }, []);

  const [activeViewType, setActiveViewType] = useState(initialViewType ?? '');
  // Seeded by the host (a handoff carries what the terminal knew), then kept
  // current by whichever plugin owns the sandbox.
  const [sandbox, setSandbox] = useState<SandboxSnapshot>(initialSandbox);
  // One channel per workspace, created once: recreating it would drop whatever
  // the mounted view had subscribed with.
  const [prompts] = useState(createPromptChannel);
  // As the prompts: one for the workspace, for the life of it.
  const [sessionChanges] = useState(createSessionChangeChannel);
  const [viewControls, setViewControlsState] = useState<ViewControls>({});

  const setViewControls = useCallback((controls: ViewControls | null) => {
    setViewControlsState(controls ?? {});
  }, []);

  const views = useContributions(AgentViewType);
  const commands = useContributions(AgentCommand);
  // Read to decide whether the column exists at all, not to render it: the
  // slot does that.
  const sidebar = useSlotComponents(AgentSlots.sidebar);
  // The side panels: what a host says about the work on the leading edge
  // (`AgentSlots.leftPanel`), what the agent builds beside the conversation
  // on the trailing one (`AgentSlots.rightPanel`). Closed until the person
  // or the agent opens them; decided together, so that two never leave the
  // view too narrow (`useSidePanels`).
  const rowRef = useRef<HTMLDivElement | null>(null);
  const sidePanels = useSidePanels(rowRef, initialSidePanel);
  const leftPanel = sidePanels.left;
  const rightPanel = sidePanels.right;
  const leftPanelToggle = useMemo(
    () =>
      leftPanel.components.length > 0 ? (
        <SidePanelToggle panel={leftPanel} />
      ) : null,
    // The toggle is drawn again when what it says changes, not on every render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [
      leftPanel.components.length,
      leftPanel.open,
      leftPanel.label,
      leftPanel.icon,
      leftPanel.panelId,
      leftPanel.setOpen,
    ],
  );
  const rightPanelToggle = useMemo(
    () =>
      rightPanel.components.length > 0 ? (
        <SidePanelToggle panel={rightPanel} />
      ) : null,
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [
      rightPanel.components.length,
      rightPanel.open,
      rightPanel.label,
      rightPanel.icon,
      rightPanel.panelId,
      rightPanel.setOpen,
    ],
  );
  /*
   * Where the toggles go: in the workspace's header when it draws one, else
   * in the chat's title bar — the left one leading it, before the agent's
   * face and name, the right one trailing it — each on the side its panel
   * opens from.
   */
  const chatHeaderLeading = showHeader ? null : leftPanelToggle;
  const chatHeaderTrailing = showHeader ? null : rightPanelToggle;
  const commandsRef = useRef(commands);
  const currentWorkspace = useRef<AgentWorkspaceContext | null>(null);
  const compact = layout === 'panel';

  // Dispatch stays with the shell because only the shell sees every command
  // every plugin contributed. Whoever renders a prompt calls this.
  const submit = useCallback<AgentWorkspaceContext['submit']>(
    async message => {
      const command = parseCommand(message);
      if (!command) {
        onSend?.(message, currentWorkspace.current!);
        const heard = prompts.submit(message);
        return heard || onSend
          ? { handled: true }
          : {
              handled: false,
              reason: 'Nothing is listening for prompts in this view yet.',
            };
      }

      const match = commandsRef.current.find(
        entry =>
          entry.value.name === command.name ||
          (entry.value.aliases ?? []).includes(command.name),
      );
      if (!match) {
        return {
          handled: false,
          command: command.name,
          reason: `Unknown command: /${command.name}. Type /help to see what there is.`,
        };
      }

      const result = await match.value.run({
        workspace: currentWorkspace.current!,
        argv: command.argv,
      });
      // What a command sends goes to the agent as if typed: an
      // agent's command sends its prompt.
      if (result?.prompt) {
        onSend?.(result.prompt, currentWorkspace.current!);
        prompts.submit(result.prompt);
      }
      return {
        handled: true,
        command: command.name,
        result: result ?? undefined,
      };
    },
    [onSend, prompts],
  );

  const workspace = useMemo<AgentWorkspaceContext>(
    () => ({
      serverUrl,
      agentId,
      surfaceId: surfaceIdRef.current,
      setAgentId,
      conversationId,
      thread,
      setThread,
      model,
      sandbox,
      setSandbox,
      activeViewType,
      setActiveViewType,
      prompts,
      sessionChanges,
      submit,
      viewControls,
      setViewControls,
      chatHeaderActions,
      chatHeaderLeading,
      chatHeaderTrailing,
      chatViewModes,
    }),
    [
      serverUrl,
      agentId,
      conversationId,
      thread,
      model,
      sandbox,
      activeViewType,
      prompts,
      sessionChanges,
      submit,
      viewControls,
      setViewControls,
      chatHeaderActions,
      chatHeaderLeading,
      chatHeaderTrailing,
      chatViewModes,
    ],
  );

  // `submit` must not be rebuilt whenever the workspace object changes — the
  // chat holds on to it — so it reads the current values through refs.
  currentWorkspace.current = workspace;
  commandsRef.current = commands;

  // With nothing chosen, open the first view that can be opened. Falling back
  // to "nothing" would leave a shell that looks broken on first paint.
  const effectiveViewType = useMemo(() => {
    if (activeViewType) {
      return activeViewType;
    }
    const openable = views.find(entry => canOpenView(entry.value, workspace));
    return openable?.value.viewType ?? '';
  }, [activeViewType, views, workspace]);

  // Tell the reactor which view is open, so plugins that only matter inside
  // one can wait for it and stand down when it closes. One line, and it is
  // both halves: `fire` deactivates whatever declared this event before it
  // activates whatever was waiting for it. A plugin that declares neither is
  // untouched, so this costs nothing until somebody uses it.
  useReactorEvent(effectiveViewType ? onView(effectiveViewType) : undefined);

  /*
   * The header's controls: the host's first, then the plugins', then the
   * view switcher on the trailing edge. Drawn in the header row, or in the
   * host's own bar when it handed one over (`headerContainer`).
   */
  const headerControls = (
    <>
      {showHeader ? leftPanelToggle : null}
      {headerActions}
      <ReactorSlot slot={AgentSlots.header} props={{ workspace }} />
      {showViewSelector ? (
        <ViewSwitcher views={views} workspace={workspace} compact={compact} />
      ) : null}
      {showHeader ? rightPanelToggle : null}
    </>
  );

  return (
    <Box
      /*
        Marked so a plugin inside can find the workspace it is part of.

        The chat's full-screen button promotes *this* element rather than its
        own view, which is what keeps the header's controls — the agent picker,
        where the code runs — reachable at full screen instead of leaving them
        behind on the page underneath. A data attribute rather than a ref
        through the context: the plugin needs a DOM node and nothing else, and
        the shell should not have to publish one to be found.
      */
      data-agent-workspace=""
      display="flex"
      flexDirection="column"
      height="100%"
      minHeight={0}
      // The containing block for anything in the root slot that positions
      // itself absolutely — the floating prompt does. Without this it would
      // resolve against whatever ancestor happens to be positioned, and
      // float over the host's page instead of over the workspace.
      position="relative"
      bg="canvas.default"
      color="fg.default"
    >
      {/*
        Not rendered at all when the host asked for no header.

        Emptying it would have left a bordered strip of nothing, and — more to
        the point — leaving the slot mounted would keep every contributed
        control on screen with only the switcher gone. Not rendering the slot
        is what takes the plugins' controls with it, while the plugins
        themselves stay running.
      */}
      {showHeader && headerContainer
        ? createPortal(
            <Box display="flex" alignItems="center" flexWrap="wrap" gap={2}>
              {headerControls}
            </Box>,
            headerContainer,
          )
        : null}
      {/* A host still mounting its bar (`null`) gets no row in its place. */}
      {showHeader && headerContainer === undefined ? (
        <Box
          as="header"
          display="flex"
          alignItems="center"
          // In a column there is no room for a row: the header wraps rather
          // than pushing the model chip off the edge.
          justifyContent={compact ? 'flex-start' : 'space-between'}
          /*
              Allowed to wrap at any width.
              
              `nowrap` meant the row absorbed whatever a plugin put in it by
              squeezing everything else — a sandbox failure message, a long
              agent name — instead of taking a second line. The controls stayed
              on one row and got narrower, which is the wrong trade: a header
              two lines tall is legible, a compressed one is not.
            */
          flexWrap="wrap"
          gap={2}
          px={compact ? 2 : 3}
          py={2}
          borderBottom="1px solid"
          borderColor="border.default"
          flex="0 0 auto"
        >
          {/* The plugins first, the switcher last.
              
              `space-between` puts the first child at the leading edge, so with
              the switcher first it sat on the left and the plugins' controls
              crowded into it as they were added. The switcher is chrome about
              *this* workspace rather than about the message being written, and
              it reads better held to the trailing edge. */}
          {/* The host's controls first — see `headerActions`. A plugin that
              must lead anyway (the landing page's links) sets `order` on its
              own component. */}
          {headerControls}
        </Box>
      ) : null}

      <Box
        ref={rowRef}
        flex="1 1 auto"
        minHeight={0}
        display="flex"
        // What the left panel opens over, in a narrow workspace.
        position="relative"
      >
        <SidePanel
          panel={leftPanel}
          narrow={sidePanels.narrow}
          props={{ workspace }}
        />
        <Box flex="1 1 auto" minWidth={0} minHeight={0} position="relative">
          {/* What slides in over the view, inside its bounds: the agent's notices. */}
          <ReactorSlot slot={AgentSlots.viewOverlay} props={{ workspace }} />
          <ReactorViewHost
            point={AgentViewType}
            active={effectiveViewType}
            props={{ viewType: effectiveViewType, workspace }}
            fallback={<Centered>{WORKSPACE_WORDS.loading}</Centered>}
            empty={
              <Centered>
                {starting ? WORKSPACE_WORDS.loading : WORKSPACE_WORDS.noView}
              </Centered>
            }
            errorFallback={error => (
              <Centered>This view failed to load: {error.message}</Centered>
            )}
          />
        </Box>
        <SidePanel
          panel={rightPanel}
          narrow={sidePanels.narrow}
          props={{ workspace }}
        />
        {sidebar.length > 0 && sidebarRail && !compact ? (
          <SidebarRail
            components={sidebar}
            props={{ workspace }}
            width={SIDEBAR_WIDTH}
          />
        ) : sidebar.length > 0 ? (
          <Box
            as="aside"
            flex="0 0 auto"
            // Wide enough for a plugin's name, its description and a switch
            // on one line. The panel truncates to the same number, and takes
            // it from `SIDEBAR_WIDTH` so the two cannot drift.
            width={compact ? '100%' : `${SIDEBAR_WIDTH}px`}
            minWidth={0}
            // On the trailing edge: the work is what a person reads first,
            // and the switches belong beside it rather than in front of it.
            borderLeft={compact ? 'none' : '1px solid'}
            borderTop={compact ? '1px solid' : 'none'}
            borderColor="border.default"
            bg="canvas.subtle"
            overflowY="auto"
            // The shell's chrome, not the plugins': a contributed panel
            // should not have to guess how far its host keeps things from
            // the edge, and two of them would guess differently.
            px={3}
            py={3}
          >
            <ReactorSlot slot={AgentSlots.sidebar} props={{ workspace }} />
          </Box>
        ) : null}
      </Box>

      {/* Whatever a plugin puts under the view: the chat's prompt lands here. */}
      <Box flex="0 0 auto">
        <ReactorSlot slot={AgentSlots.footer} props={{ workspace }} />
        <ReactorSlot slot={AgentSlots.status} props={{ workspace }} />
      </Box>

      {/* Plugins that paint their own position, from a portal. Without this
          the command palette is contributed to a slot nobody renders, never
          mounts, and binds no keys — which looks exactly like a shortcut that
          does not work. */}
      <ReactorSlot slot={AgentSlots.root} props={{ workspace }} />
    </Box>
  );
}

function Centered({ children }: { children: ReactNode }): JSX.Element {
  return (
    <Box
      height="100%"
      display="flex"
      alignItems="center"
      justifyContent="center"
      color="fg.muted"
      fontSize={1}
      px={3}
      textAlign="center"
    >
      {children}
    </Box>
  );
}
