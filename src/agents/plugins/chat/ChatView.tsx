/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The chat view: a conversation, a prompt, and whatever editors plugins add.
 *
 * The prompt lives here rather than in the shell. It is the chat's input — a
 * workspace with no chat plugin should have no input box — and putting it in
 * the base meant every workspace carried one whether or not anything answered
 * it. Slash commands still work, because dispatch stayed with the workspace:
 * `workspace.submit` sees every command every plugin contributed, which no
 * single plugin can.
 *
 * The editors beside the conversation are contributed, not built in. A notebook
 * and a document are what the conversation is *about*, so they belong next to
 * the reply rather than one tab away — and this view holds the point they
 * arrive through without knowing what either of them is.
 *
 * @module agents/plugins/chat/ChatView
 */

import type { JSX } from 'react';
import { NO_SURFACE, surfaceChoice } from './surfaceChoice';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { Button, IconButton, SegmentedControl, Text } from '@primer/react';
import {
  Box,
  agentShapeVars,
  useColorPalette,
  Truncate,
} from '@datalayer/primer-addons';
import { ScreenFullIcon, ScreenNormalIcon } from '@primer/octicons-react';
import { computed, signal } from '@datalayer/reactor';
import type { ChatLayoutContribution } from '../../core';

/* A signal to read when the layout publishes no live stance: the hook needs one. */
/* Read when no feed lends the composer: the hook needs a signal. */
const NO_COMPOSER_HOST = signal<HTMLElement | null>(null);
const NO_STANCE = signal<ChatLayoutContribution['prompt'] | undefined>(
  undefined,
);
import {
  useAgentToolBundles,
  useContributions,
  useSignalValue,
  useGate,
  useReactorPlatform,
  ReactorLazy,
  ReactorSlot,
  useSlotComponents,
} from '@datalayer/reactor/react';
import { ChatBase } from '../../../chat/base/ChatBase';
import { headerSlotItems } from './headerSlotItems';
import { useChatAvailability } from '../../../chat/base/ChatAvailability';
import {
  offeredModels as offeredModelsFor,
  readServerCatalogue,
  readServerDecisions,
  visitorsModels,
  type Decisions,
} from '../../../chat/base/modelChoice';
import { SUGGESTION_CHIP_WIDTH } from '../../../chat/display/EmptyState';
import { AnonymousKeyExpired } from '@datalayer/core/lib/components/anonymous/AnonymousKeyExpired';
import { useAnonymousSessionStore } from '../../../runtimes/browser/anonymousToken';
import { browserProtocolConfig } from '../../../runtimes/browser';
import { useBrowserInference } from '../../../hooks/useBrowserInference';
import {
  agentInstructions,
  inPageAgentRefusal,
  resolveAgentspec,
} from '../../agents/agent';
import type { ProtocolConfig } from '../../../types/protocol';
import { namedFrontendTools } from '../../../tools/frontendToolNames';
import { embedPolicedTools } from '../../embed/embedTools';
import {
  targetRunsAgentInPage,
  type SandboxTarget,
} from '../agents/switchable';
import { agentIcon } from '../agents/agentIcons';
import { specSubagents } from '../agents/specSubagents';
import { subagentsFor } from '../agents/team';
import { useOptionalTeamSelection } from '../agents/useTeamSelection';

/**
 * Stands in for a workspace with no team.
 *
 * `useSignalValue` needs a signal on every render, and a hook cannot be
 * skipped for the ordinary single-agent case.
 */
const EMPTY_SELECTION = signal('');
/* A signal to read when no example contributed chat extras, so the hook
   below always has one — a hook cannot be called conditionally. */
const EMPTY_CHAT_EXTRAS = signal<AgentChatExtrasValue>({});
import { useWorkspaceFullScreen } from '../../shell/useWorkspaceFullScreen';
import { CHAT_PLUGIN_NAME, type ChatPluginConfig } from './index';
import {
  INPUT_PROMPT_PLUGIN_NAME,
  type InputPromptPluginConfig,
} from '../input-prompt';
import {
  type FooterAgent,
  type InputPromptProps,
} from '../../../chat/prompt/InputPrompt';
import {
  agentRuntimeStore,
  useAgentRuntimeContextSnapshot,
  useAgentRuntimeMcpStatus,
  useAgentRuntimeWsState,
} from '../../../stores';
import { useIAMStore } from '../../../state';
import { useVisitorToken } from '../../agents/visitorToken';
import { useEquipment } from '../../../hooks/useEquipment';
import { useMcpToolSwitches } from '../../../hooks/useMcpToolSwitches';
import { useConversationSwitches } from '../../../hooks/useConversationSwitches';
import { EQUIPMENT_WORDS } from '../../../chat/prompt/menus/equipmentRows';
import {
  ANONYMOUS_MINUTES,
  ANONYMOUS_WORDS,
  type ChatAnonymous,
} from '../../../chat/anonymous/anonymousMode';
import {
  AnonymousChatProvider,
  AnonymousKeyClock,
  useAnonymousSignIn,
  useAnonymousTurns,
  type AnonymousChatState,
} from '../../../chat/anonymous/AnonymousChat';
import {
  AGENTS_PLUGIN_NAME,
  type AgentsConfig,
  type AgentsOutput,
} from '../agents/plugin';
import { serverTokenOf, type SandboxService } from '../agents/service';
import { visitorForOf } from '../agents/visitorFor';
import {
  conversationKeyOf,
  withConversation,
} from '../../pageTools/conversationScope';
import {
  holdsBrowserCodeTool,
  dataUrlBase64,
  givenFilesSentence,
  sandboxFileName,
  writeFilesCode,
  type SandboxFile,
} from '../../agents/browserSandbox';
import { useConfig } from '../../../hooks/useConfig';
import { runtimeAuthHeaders, runtimeModelsUrl } from '../../../hooks/ownRoutes';
import { useSkills, useSkillActions } from '../../../hooks/useSkills';
import type {
  AgentSuggestion,
  ContextSnapshotData,
  ModelConfig,
} from '../../../types';
import { AI_MODEL_CATALOGUE, isChatModel } from '../../../specs/models';
import { uiFrontendToolNamed } from '../../../specs/uiFrontendTools';
import {
  AgentBlueprint,
  AgentGate,
  AgentChatComposer,
  sendInstead,
  AgentChatExtras,
  AgentChatHeader,
  AgentChatLayout,
  AgentChatSuggestion,
  AgentEditorView,
  AgentChatTurn,
  AgentCommand,
  type SessionActionContext,
  type SessionFacts,
  AgentFrontendTool,
  AgentRunProps,
  mergeChatExtras,
  type ChatSuggestionItem,
  AgentSlots,
  agentServerOf,
  noRuntimeSaid,
  canOpenView,
  runForwardedProps,
  onPromptFocusRequest,
  onSurfaceRequest,
  useAgentPromptStore,
  type ChatSurfaceContribution,
  type AgentChatExtrasValue,
  type AgentViewProps,
} from '../../core';
import { messageText, turnWritersOf, type TurnFeed } from './turnState';
import { mergeFrontendTools } from './chatViewTools';
import {
  agentBundleToolDefinitions,
  useAgentCommandTools,
} from '../../../tools/adapters/commands';
import {
  NONE_EDITOR,
  seedEditorChoice,
  setEditorOptions,
} from '../shell/editorChoice';
import type { ChatMessage } from '../../../types/messages';
import { generateMessageId, generateSessionUid } from '../../../types/messages';
import {
  deploymentOfPayload,
  sessionOfSearch,
  threadOfVisit,
} from '../../agents/threads';
import { openThread, THREAD_WORDS } from '../../../portable/thread';
import {
  agentSessionsClient,
  sessionsPathOf,
} from '../../../portable/sessions';
import { useAgentUid } from '../../runtimeAgent';
import {
  SessionActionsMenu,
  SessionStateLine,
  TurnActions,
} from './SessionActionsMenu';
import { SessionChooseDialog, type SessionChoice } from './SessionChooseDialog';
import type { ResumedThread, ToolCallMessage } from '../../../types/chat';
import {
  FaceDrawing,
  PresenceFace,
  PresenceLine,
} from '../../../chat/presence/Presence';
import {
  presenceState,
  presenceToolOf,
  type PresenceTool,
} from '../../../chat/presence/presenceStatus';
import {
  latestSaying,
  newestIsAnswer,
  type AssistantSaying,
} from '../../../chat/assistant/state';
import { useChatLanguage, useChatWords } from '../../../chat/ChatLanguage';
import { ComposerVoice } from '../../../voice/ComposerVoice';
import { settledVoice, voiceAskedAs } from '../../../voice/chatVoice';
import { useVoiceSettings } from '../../../voice/useVoiceSettings';
import type { SpokenMetadata } from '../../../voice/types';
import {
  usePromptAttachments,
  type PromptAttachments,
} from '../../../chat/prompt/PromptAttachments';
import { DEFAULT_UPLOADS } from '../../agents/uploads';

type ChatControls = {
  send: (message: string, forwardedProps?: Record<string, unknown>) => void;
  stop: () => void;
  newChat: () => void;
  /** The conversation the next message goes to (AG-UI's thread). */
  thread: () => string;
  /** Stops the agent's voice: the chat's own speaker. */
  stopSpeaking?: () => void;
  /** Spoken over: the run ends, an agent's session stays open. */
  interrupt?: () => void;
  /** How loud that speaker plays now, 0 to 1: hands-free's barge-in is gated on it. */
  voiceLevel?: () => number;
  /** Marks the answer spoken over *interrupted*. */
  markInterrupted: () => void;
};

/** No editor: the conversation on its own. */

/** Said under the prompt while a message waits for its agent: sent by itself once the agent answers. */
export const MESSAGE_WAITS =
  'The agent is starting. Your message is sent as soon as it answers.';

/**
 * How fast the full-screen control breathes once it starts asking.
 *
 * Slow enough to read as breathing rather than blinking — a fast pulse on a
 * small control reads as an error state, and this one is an invitation.
 */
const FULLSCREEN_HINT_PERIOD_MS = 1400;

/**
 * An agent's face in the empty state: the page's size of the three a
 * face is drawn at (`--agent-face-large`, 72px).
 */
const FACE_LARGE = parseInt(agentShapeVars['--agent-face-large'], 10);

/** No anonymous visitor: one object, so that the sign-in hook never reads a change. */
const NO_ANONYMOUS: ChatAnonymous = {};

export default function ChatView({ workspace }: AgentViewProps): JSX.Element {
  const chatText = useChatWords();
  const chatLanguage = useChatLanguage();
  /* The active theme's own colours. Read from the store rather than a
     provider, so a workspace mounted without the addons theme still gets the
     default palette instead of throwing. */
  const palette = useColorPalette();
  const controlsRef = useRef<ChatControls | null>(null);
  /** The token the thread's menu calls the session API with. */
  const iamTokenRef = useRef<string | undefined>(undefined);
  const { setViewControls } = workspace;
  /*
   * Say the thread a message goes on to the workspace: an agent's
   * thread is its session on the runtime, which the Rules card's *This
   * session* reads. Through a ref, as the senders below are built once.
   */
  const setThreadRef = useRef(workspace.setThread);
  setThreadRef.current = workspace.setThread;
  /** The workspace as it stands, for a tool called later (its thread). */
  const workspaceRef = useRef(workspace);
  workspaceRef.current = workspace;
  const sayThread = useCallback(() => {
    const thread = controlsRef.current?.thread();
    if (thread) {
      setThreadRef.current?.(thread);
    }
    return thread;
  }, []);
  const [transient, setTransient] = useState<ReactNode>(null);
  // Read from the reactor rather than taken as a prop: the placeholder and the
  // default editor are the chat plugin's own configuration, so a host sets them
  // where it sets anything else about this plugin.
  const reactor = useReactorPlatform();
  const config = reactor.getConfig<ChatPluginConfig>(CHAT_PLUGIN_NAME);
  const placeholder = config?.placeholder || chatText.placeholder;
  const defaultSurface = config?.defaultSurface ?? 'notebook';
  /*
   * The input-prompt plugin's own configuration, read from here rather than
   * from that plugin's component.
   *
   * `firstPromptHook` has to fire for *every* way a message reaches
   * `handleSend` below — typed and sent through the composer, a suggestion
   * chip clicked, or a host's own `suggestAgentPrompt(text, {submit: true})`
   * arriving through the prompt store — and this view is the only thing all
   * three of those already go through. The composer that renders is
   * swappable (a host may contribute a different one to `AgentChatComposer`
   * entirely) and does not see the other two paths at all, so watching for
   * the first send from inside it would miss most of what "first prompt"
   * needs to mean.
   */
  const inputPromptConfig = reactor.getConfig<InputPromptPluginConfig>(
    INPUT_PROMPT_PLUGIN_NAME,
  );

  /*
   * The default editor is the opening selection, not something switched on
   * later.
   *
   * What the host configured is true from the first render, before a
   * sandbox exists; what the surface can do about it yet is the surface's
   * business.
   */
  /*
   * Nothing open yet, whatever the host asked for.
   *
   * Opening the default on the first render puts an editor on screen before
   * its surface exists — plugins arrive as they activate — and before the
   * sandbox it needs is running. What the reader saw then was not the notebook
   * but the notebook's "needs a running sandbox" placeholder, which is a worse
   * answer than an empty chat that fills in a moment later.
   *
   * The effect below opens it the moment it can actually be opened.
   */
  const [surfaceId, setSurfaceId] = useState<string>(NO_SURFACE);
  const [suspendedId, setSuspendedId] = useState<string | null>(null);

  /**
   * Whether the reader has chosen a surface themselves.
   *
   * Once they have, the default is spent. Without this it re-applies every
   * time a new surface lands — so closing the notebook would reopen it as soon
   * as any other plugin activated, which reads as the close button not working.
   */
  const surfaceChosen = useRef(false);

  const surfaces = useContributions(AgentEditorView);
  /* The composer and the title bar arrive as plugins: this view assembles
     their props, whoever contributed renders them. First contribution wins —
     these are single-occupant surfaces, not lists. */
  const composerEntries = useContributions(AgentChatComposer);
  const headerEntries = useContributions(AgentChatHeader);
  /* Live per-example chat extras — an error banner, the codemode toggle, the
     footer's MCP/codemode status. Carried as a signal so the example can
     update it without the plugin being rebuilt; first contribution wins. */
  /* How the parts are arranged. No contribution: the split below. A layout
     plugin — the page layout — takes the same wired parts and arranges them
     its own way; first contribution wins. */
  const layoutEntries = useContributions(AgentChatLayout);
  const layout = layoutEntries[0]?.value;
  // The composer's stance: live when the layout publishes one (the page
  // layout, moving the composer as the display mode changes), its starting
  // stance otherwise.
  const liveStance = useSignalValue(layout?.promptStance ?? NO_STANCE);
  const promptStance = liveStance ?? layout?.prompt;
  /* The current turn, kept for whoever shows the conversation without the
     transcript. The chat plugin contributed the feed at build; this view is
     its writer — begin on send, the reply as it arrives, end when it stops. */
  const turnEntries = useContributions(AgentChatTurn);
  const turnFeed = turnWritersOf(turnEntries[0]?.value);
  /* Reached through a ref from the send and loading handlers, which are
     memoised with empty deps and must not go stale on it. */
  const turnFeedRef = useRef<TurnFeed | undefined>(turnFeed);
  turnFeedRef.current = turnFeed;
  /* Where the composer stands while lent (the floating assistant's open
     balloon): the same composer, draft and attached files, mounted there. */
  const composerLentTo = useSignalValue(
    turnFeed?.composer.host ?? NO_COMPOSER_HOST,
  );
  /* Who is working, for the activity line — read through a ref by a
     handler memoised with empty deps. Set once the spec is resolved below. */
  const agentNameRef = useRef<string>('');
  const extrasEntries = useContributions(AgentChatExtras);
  /*
   * Every contribution, merged, a later one winning a key both set — but
   * the frontend tools, which add up (`mergeChatExtras`).
   *
   * The Agent's own surface plugin contributes a tool-result renderer, and a
   * host example may contribute a banner beside it: neither silences the
   * other.
   */
  const mergedExtras = useMemo(
    () =>
      computed<AgentChatExtrasValue>(() =>
        extrasEntries.reduce<AgentChatExtrasValue>(
          (merged, entry) => mergeChatExtras(merged, entry.value.extras.value),
          {},
        ),
      ),
    [extrasEntries],
  );
  const chatExtras = useSignalValue(
    extrasEntries.length > 0 ? mergedExtras : EMPTY_CHAT_EXTRAS,
  );
  /* Which editors have ever been mounted; they are never unmounted after —
     see the render below. A ref, not state: adding to it during render is
     idempotent and must not schedule another one. */
  const everMounted = useRef<Set<string>>(new Set());
  // Asked, not assumed: the chat cannot know whether anything is listening,
  // and whichever plugin does answers the gate. Re-asked on every render with
  // the live workspace, so switching the sandbox switches the prompt.
  const usable = useGate(AgentGate, workspace);
  /* The sandbox's answer. It is not the only thing that can close the chat —
     an anonymous visitor's trial key runs out too — so the two are combined
     further down, once the key is known. */
  const gateBlocked = !usable.allowed;
  const gateReason = gateBlocked
    ? (usable.reason ?? 'Chat is unavailable for this sandbox')
    : undefined;

  // Stable: ChatBase calls these in effects, and a new identity every render
  // would make it re-publish on every render.
  /*
   * Whether the agent is working, held here rather than read back from the
   * shell.
   *
   * `onSendReady` fires again during a send, because ChatBase rebuilds its
   * `handleSend` when the send starts: a `workspace.viewControls` replaced
   * whole by each callback would lose `busy` one tick after the agent
   * started.
   *
   * Local state, and the shell is told from one place below.
   */
  const [busy, setBusy] = useState(false);
  const [sendReady, setSendReady] = useState(false);
  // The agent's voice speaks: the composer's *Stop speaking*.
  const [speaking, setSpeaking] = useState(false);
  const [presenceTool, setPresenceTool] = useState<PresenceTool>({
    open: false,
    pendingApproval: false,
  });
  const presenceNow = presenceState(
    busy,
    presenceTool,
    config?.presence?.paused === true,
  );
  const onPresence = config?.presence?.onPresence;
  // A host drawing the face in a frame of its own is told as it changes, and
  // so is whoever reads the turn: the floating assistant acts it out.
  useEffect(() => {
    onPresence?.(presenceNow);
    turnFeedRef.current?.setPresence(presenceNow);
  }, [onPresence, presenceNow]);
  // What it last said, for a host that says it outside the conversation —
  // the embed's floating chrome: its balloon and its blink.
  // Through a ref: the handler below is made once.
  const onSayingRef = useRef(config?.presence?.onSaying);
  onSayingRef.current = config?.presence?.onSaying;
  const saidRef = useRef<{ saying?: AssistantSaying; answering: boolean }>({
    answering: false,
  });

  const handleSendReady = useCallback((controls: ChatControls | null) => {
    controlsRef.current = controls;
    setSendReady(!!controls);
  }, []);

  /*
   * What the agent is doing, for the turn feed.
   *
   * The newest tool call that has not returned is the activity: "Analyst is
   * adding a cell…". Named by what the tool does in the page rather than by
   * the tool — a reader watching the notebook is told what to look for.
   * Cleared when nothing is running.
   */
  const handleDisplayItemsChange = useCallback(
    (items: Array<ChatMessage | ToolCallMessage>) => {
      // The newest tool call, for an agent's line of status.
      const { open, pendingApproval } = presenceToolOf(items);
      setPresenceTool(previous =>
        previous.open === open && previous.pendingApproval === pendingApproval
          ? previous
          : { open, pendingApproval },
      );
      const said = {
        saying: latestSaying(items),
        answering: newestIsAnswer(items),
      };
      const before = saidRef.current;
      if (
        before.saying?.id !== said.saying?.id ||
        before.saying?.text !== said.saying?.text ||
        before.answering !== said.answering
      ) {
        saidRef.current = said;
        onSayingRef.current?.(said);
      }
      const feed = turnFeedRef.current;
      if (!feed) {
        return;
      }
      // The whole conversation, for a page that shows it (a Chat block).
      feed.items(items);
      const SETTLED = new Set([
        'complete',
        'completed',
        'done',
        'error',
        'failed',
        'cancelled',
        'canceled',
        'rejected',
        'denied',
        'stopped',
      ]);
      const VERBS: Record<string, string> = {
        insertcell: 'adding a cell',
        updatecell: 'editing a cell',
        runcell: 'running a cell',
        deletecells: 'removing cells',
        readallcells: 'reading the notebook',
        readcell: 'reading a cell',
        executecode: 'running code',
        insertblock: 'adding a block',
        updateblock: 'editing a block',
        runblock: 'running a block',
        readdocument: 'reading the document',
      };
      let running: ToolCallMessage | undefined;
      for (let index = items.length - 1; index >= 0; index -= 1) {
        const item = items[index] as ToolCallMessage;
        if (typeof item.toolName === 'string' && item.toolCallId) {
          if (!SETTLED.has(String(item.status).toLowerCase())) {
            running = item;
          }
          break;
        }
      }
      if (!running) {
        feed.activity(undefined);
        return;
      }
      const key = running.toolName
        .toLowerCase()
        .replace(/^datalayer_/, '')
        .replace(/_lexical$/, '')
        .replace(/[^a-z]/g, '');
      const verb = VERBS[key] ?? `using ${running.toolName}`;
      feed.activity(`${agentNameRef.current || 'The agent'} is ${verb}…`);
    },
    [],
  );

  /* Read through a ref by the snapshot handler, memoised with empty deps. */
  const chatExtrasRef = useRef(chatExtras);
  chatExtrasRef.current = chatExtras;

  // The window, for the prompt band, the turn feed, and a host counting it.
  const handleContextSnapshot = useCallback(
    (snapshot: ContextSnapshotData | undefined) => {
      setChatUsage(snapshot);
      turnFeedRef.current?.usage(snapshot);
      chatExtrasRef.current.onUsage?.(snapshot);
    },
    [],
  );

  const handleLoadingChange = useCallback((next: boolean) => {
    setBusy(next);
    if (!next) {
      turnFeedRef.current?.end('done');
    }
  }, []);

  /*
   * The reply as it arrives, for the turn feed.
   *
   * `onMessagesChange` reports the conversation on every change of it,
   * streaming included; the last assistant message is the one the current
   * turn is about. Text only — a tool call is shown where it acted, in the
   * editor, and the panel is for what the agent *said*.
   */
  const handleMessagesChange = useCallback((messages: ChatMessage[]) => {
    const feed = turnFeedRef.current;
    if (!feed) {
      return;
    }
    /*
     * The whole reply since the person last spoke, not the latest segment.
     *
     * An agent that calls a tool speaks in more than one message per turn —
     * "I'll start…", the tool, "Good, the frame shows…" — and a reader
     * watching the panel wants all of it, in order. Text only: the tool's
     * work shows where it acted, in the editor.
     */
    let lastUser = -1;
    for (let index = messages.length - 1; index >= 0; index -= 1) {
      if (messages[index].role === 'user') {
        lastUser = index;
        break;
      }
    }
    const reply = messages
      .slice(lastUser + 1)
      .filter(message => message.role === 'assistant')
      .map(messageText)
      .filter(text => text.trim().length > 0)
      .join('\n\n');
    feed.assistant(reply);
  }, []);

  const heldForAdapter = useRef<
    Array<[string, Record<string, unknown> | undefined]>
  >([]);
  /** Whether the agent is turned in this page: read by `sendNow`, set below. */
  const inPageRef = useRef(false);
  /**
   * The page's sandbox, when the agent turned in the page runs its code
   * there (`executeCode`): what a file given on the page is
   * put in. Read by `sendNow`, set below.
   */
  const pageSandboxRef = useRef<SandboxService | undefined>(undefined);
  /**
   * Why its host closed the conversation (`ChatAvailabilityProvider`), or
   * nothing: a page's own send is refused with it as the composer is — a
   * stopped deployment, a visitor's turns all taken. Set below.
   */
  const hostClosedRef = useRef<string | undefined>(undefined);
  /** What goes with every run (an agent's modes), read when it is sent. */
  // How the words in the composer were heard, when they were said.
  const spokenRef = useRef<SpokenMetadata | undefined>(undefined);
  const runProps = useContributions(AgentRunProps);
  const runPropsRef = useRef(runProps);
  runPropsRef.current = runProps;
  /** The files attached in the composer: they go with the next message sent. */
  const attachmentsRef = useRef<PromptAttachments | undefined>(undefined);
  /*
   * Every message that goes to the agent goes through here: the composer's
   * (through the workspace's dispatch and the prompt channel), a host's, and
   * one sent from the agent's page (`viewControls.send`) — so each
   * begins its turn, and a page reading the turn sees it asked and answered.
   *
   * What the page did besides the message goes with it as AG-UI's
   * `forwardedProps` (`agent`): the agent's session takes a
   * file there. An agent turned in this page has no session: one that runs
   * its code in the page's sandbox has the files put there, and the message
   * names them; to any other no file is handed — said, rather
   * than dropped. What the workspace's plugins send with every run
   * (`AgentRunProps`: the modes the person is in) goes under it —
   * and an agent turned in this page applies the modes itself (`modeEffect`,
   * `BrowserAgentAdapter`).
   */
  const sendNow = useCallback(
    (message: string, given?: Record<string, unknown>): string | void => {
      if (hostClosedRef.current) {
        return hostClosedRef.current;
      }
      // Said into the composer, then sent: how it was heard rides on the
      // run, and the chat marks the message spoken.
      const spoken = spokenRef.current;
      spokenRef.current = undefined;
      // The files attached in the composer go with it, and its chips clear.
      const attached = attachmentsRef.current?.take() ?? [];
      const forwardedProps = runForwardedProps(
        [
          ...runPropsRef.current.map(entry => entry.value),
          ...(attached.length > 0
            ? [
                {
                  id: 'chat-attachments',
                  props: () => ({ agent: { files: attached } }),
                },
              ]
            : []),
        ],
        spoken ? { ...(given ?? {}), voice: spoken } : given,
      );
      // The page's files, or those attached in the composer.
      const agentProps = forwardedProps?.agent as
        { files?: unknown[] } | undefined;
      if (
        inPageRef.current &&
        agentProps?.files &&
        agentProps.files.length > 0
      ) {
        const sandbox = pageSandboxRef.current;
        if (!sandbox) {
          return 'A file is given to an agent running on a runtime: run it on Datalayer or on your machine to give it one.';
        }
        let files: SandboxFile[];
        try {
          files = (
            agentProps.files as Array<{ name?: unknown; data_url?: unknown }>
          ).map(file => ({
            file: sandboxFileName(String(file.name ?? '')),
            base64: dataUrlBase64(String(file.data_url ?? '')),
          }));
        } catch (error) {
          return error instanceof Error ? error.message : String(error);
        }
        // Put in the sandbox first, then sent: the message names where.
        void sandbox.execute(writeFilesCode(files)).then(written => {
          if (!written.success) {
            setTransient(
              `The files could not be put in the sandbox: ${written.error ?? 'it failed'}.`,
            );
            return;
          }
          // Sent as any message is, its files now in the sandbox.
          sendNow(
            `${message}\n\n${givenFilesSentence(files.map(file => file.file))}`,
            {
              ...forwardedProps,
              agent: Object.fromEntries(
                Object.entries(agentProps).filter(([key]) => key !== 'files'),
              ),
            },
          );
        });
        return;
      }
      // A new turn: whatever the panel showed is gone, this message is it.
      turnFeedRef.current?.begin(message, sayThread());
      const send = controlsRef.current?.send;
      if (!send) {
        heldForAdapter.current.push([message, forwardedProps]);
        setTransient(MESSAGE_WAITS);
        return;
      }
      send(message, forwardedProps);
    },
    [sayThread],
  );

  // One writer, so neither fact can erase the other.
  useEffect(() => {
    setViewControls(
      sendReady
        ? {
            busy,
            stop: controlsRef.current?.stop,
            newChat: controlsRef.current?.newChat,
            send: sendNow,
          }
        : null,
    );
  }, [busy, sendReady, setViewControls, sendNow]);

  // Stop reporting when the view goes away, or the shell would keep a stop
  // button for something that is no longer there.
  useEffect(() => () => setViewControls(null), [setViewControls]);

  /*
   * Said before the adapter could take it.
   *
   * The composer is live while the chat is still starting — the shell shows
   * it as soon as the view mounts — and a message sent in that moment used
   * to be dropped, on the grounds that sending it late and out of context
   * would be worse. It was worse: the message stood in the conversation with
   * no reply and no reason, and the only way to find out was to send it
   * again. Held instead, and sent the moment the adapter is ready, which is
   * the next second or two rather than minutes.
   */
  useEffect(
    () => workspace.prompts.subscribe(sendNow),
    [workspace.prompts, sendNow],
  );

  // The adapter arrived: whatever was said while it was starting goes now.
  useEffect(() => {
    if (!sendReady || heldForAdapter.current.length === 0) {
      return;
    }
    const held = heldForAdapter.current.splice(
      0,
      heldForAdapter.current.length,
    );
    setTransient(said => (said === MESSAGE_WAITS ? null : said));
    for (const [message, forwardedProps] of held) {
      sayThread();
      controlsRef.current?.send(message, forwardedProps);
    }
  }, [sendReady, sayThread]);

  /*
   * Fired once, on the first real send, for the life of this mounted chat —
   * a ref rather than a signal, because nothing here needs to re-render when
   * it flips; the host's hook is the only thing that reacts.
   */
  const firstPromptFired = useRef(false);
  const handleSend = useCallback(
    async (message: string) => {
      /*
       * Every way a message reaches this view runs through here — typed and
       * sent through the composer, a suggestion chip clicked, or a host's own
       * `suggestAgentPrompt(text, {submit: true})` arriving through the prompt
       * store (see the `suggestion.submit` effect below) — so this is the one
       * place "the first prompt" means the same thing regardless of which one
       * a person or a host used.
       */
      setTransient(null);
      /*
       * Words that go elsewhere than the agent (`sendInstead`):
       * a Direct Conversation with a company, the person's own words
       * sent as theirs. Neither a command nor a turn, and never the model's;
       * refused, the words stay where they were typed and the reason is said.
       */
      const elsewhere = await sendInstead(chatExtrasRef.current, message);
      if (elsewhere) {
        if (elsewhere.sent) {
          setDraft('');
        } else {
          setTransient(elsewhere.refused);
        }
        return;
      }
      if (!firstPromptFired.current) {
        firstPromptFired.current = true;
        inputPromptConfig?.firstPromptHook?.();
      }
      // The turn begins where the message goes out (`sendNow`): a command
      // the workspace runs is not one.
      const outcome = await workspace.submit(message);
      if (!outcome.handled) {
        /*
         * Nothing took it, so the words stay where they were typed.
         *
         * The reason appears under the prompt; emptying the box as well would
         * make a failed send look like a successful one and cost the person
         * the sentence they wrote.
         */
        setTransient(outcome.reason ?? null);
        return;
      }
      /*
       * Sent, so the composer is empty again.
       *
       * `InputPromptBase` clears itself only when it owns its own text. This
       * view hands it a controlled value — a page embedding the workspace can
       * offer a prompt, which needs somewhere outside the editor to put it —
       * and a controlled value is the owner's to clear. It was not being
       * cleared at all: the sentence stayed in the box after the agent had
       * answered it, so the next thing typed was appended to the last thing
       * asked, and the placeholder that suggests what to ask never came back.
       */
      setDraft('');
      if (outcome.result?.content) {
        setTransient(outcome.result.content as ReactNode);
      }
    },
    [workspace, inputPromptConfig?.firstPromptHook],
  );

  const active = useMemo(
    () => surfaces.find(entry => entry.value.surfaceId === surfaceId)?.value,
    [surfaces, surfaceId],
  );

  /**
   * The reader picking a surface, including picking none.
   *
   * It records the choice as well as making it: from here on the host's
   * default is spent, so a surface closed stays closed.
   */
  const chooseSurface = useCallback((next: string) => {
    surfaceChosen.current = true;
    // A choice of the reader's own: an editor waiting to come back is no
    // longer wanted, or it keeps the column and "Show the chat" shows nothing.
    const chosen = surfaceChoice(next);
    setSuspendedId(chosen.suspendedId);
    setSurfaceId(chosen.surfaceId);
  }, []);

  /*
   * A command asking for a surface — `/notebook`, `/document`, or their
   * shortcuts. Treated exactly like a reader picking one from the strip, so
   * the choice sticks the same way and the host's default is spent.
   */
  useEffect(() => onSurfaceRequest(chooseSurface), [chooseSurface]);

  /*
   * The editor choice store — what the shell's selector, the `/editor`
   * command and the reactor shell's cycle read — learns two things only the
   * chat knows: which editors exist, and which one is on screen. Nobody fed
   * it the options before, so "cycle the editors" cycled an empty list and
   * always landed on none; and a surface opened by a tool or a plugin, past
   * the store, left it pointing at the wrong one. Seeded, not chosen: the
   * chat already shows it, there is nothing to announce.
   */
  useEffect(() => {
    setEditorOptions(surfaces.map(entry => entry.value.surfaceId));
  }, [surfaces]);
  useEffect(() => {
    seedEditorChoice(
      surfaceId && surfaceId !== NO_SURFACE ? surfaceId : NONE_EDITOR,
    );
  }, [surfaceId]);

  /** The surface the host asked to open, once its plugin has contributed it. */
  const wanted = useMemo(
    () =>
      defaultSurface === NO_SURFACE || defaultSurface === 'none'
        ? undefined
        : surfaces.find(entry => entry.value.surfaceId === defaultSurface),
    [surfaces, defaultSurface],
  );

  /*
   * Open the default the moment it can be opened.
   *
   * Both conditions are the point. A surface arrives when its plugin
   * activates, so it may not exist on the first render; and these two need a
   * running sandbox, which takes as long as a Pyodide kernel takes to start.
   * Waiting for both is what turns "configured for the notebook" into a
   * notebook rather than a placeholder.
   */
  useEffect(() => {
    if (surfaceChosen.current || !wanted) {
      return;
    }
    if (canOpenView(wanted.value, workspace)) {
      setSurfaceId(defaultSurface);
    }
  }, [wanted, workspace, defaultSurface]);

  /*
   * An editor that stops being openable — its sandbox went away — should not
   * stay on screen claiming otherwise.
   *
   * Closed, but remembered: a sandbox blinking during a target switch hides
   * the notebook without spending the reader's choice, so the editor comes
   * back when it is openable again and the control never settles on None for
   * a workspace nobody asked to empty.
   */
  /* State, not a ref: the layout below keeps this surface's column while it
     is away, and a ref changing re-renders nothing. */

  /*
   * Full screen: the whole view, on the whole screen.
   *
   * Everything the workspace is showing goes — the editor as well as the
   * conversation: somebody working on a notebook who asks for more room is
   * asking for more room *for the work*.
   *
   * Done with the Fullscreen API rather than by drawing a big box, because a
   * component cannot know what it is inside of. `position: fixed` escapes only
   * as far as the nearest ancestor with a transform, and a page that animates
   * its sections in — the landing does — leaves one behind permanently, and a
   * fixed box would fill only the card it is in. The API
   * promotes the element to the browser's top layer, where no ancestor can
   * hold it, and unlike a portal it does not move in the DOM — so every
   * inherited theme variable the editors read still resolves.
   *
   * The CSS overlay is kept as the fallback for where the API is refused: an
   * iframe without `allow="fullscreen"`, mostly. Confined to a card is a worse
   * answer than full screen and a better one than nothing.
   */
  const viewRef = useRef<HTMLDivElement>(null);
  // A host's own fixed header, drawn outside this workspace entirely —
  // reserved at the top of the overlay below, and forcing full screen onto
  // the overlay door for good; see `ChatPluginConfig.fullScreenTopOffset`.
  const fullScreenTopOffset = config?.fullScreenTopOffset ?? 0;
  /* Shared with the workspace header's icon — same machinery, two doors in.
     See `useWorkspaceFullScreen` for why it is the browser's API rather than
     a big box, and for the CSS fallback the styling below paints. */
  const {
    fullScreen,
    usingApi: usingFullscreenApi,
    toggle: toggleFullScreen,
    topOffsetPx: fullScreenTopOffsetPx,
  } = useWorkspaceFullScreen(viewRef, {
    forceOverlay: Boolean(fullScreenTopOffset),
    topOffset: fullScreenTopOffset,
  });

  /*
   * The full-screen control, pointed at from the first run onwards.
   *
   * This view is usually a panel inside somebody else's page — a few hundred
   * pixels of a landing page or an example. The moment it becomes worth more
   * room is the moment it starts answering, and that is also the moment a
   * reader's attention is on the transcript rather than on a small grey icon
   * in a corner. So from the first answer the icon takes the theme's own
   * colour and breathes.
   *
   * It does not stop on a timer. A reader who is deep in the first answer has
   * not yet had the thought "this is too small", and a hint that has already
   * expired by the time they have it is a hint that was never given. What ends
   * it is the reader: taking the offer, or reaching the thing it was offering.
   *
   * `hinted` is a ref because it must not itself cause a render, and because
   * it has to survive `busy` going true again for the second message — this
   * starts once, on the first run, not on every turn.
   */
  const [hintFullScreen, setHintFullScreen] = useState(false);
  const hinted = useRef(false);
  useEffect(() => {
    if (!busy || hinted.current || fullScreen) {
      return;
    }
    hinted.current = true;
    setHintFullScreen(true);
  }, [busy, fullScreen]);

  // Arriving is the end of it, however they got there — the button, a
  // keyboard shortcut, the host promoting the workspace. There is nothing
  // left to point at, and it never comes back.
  useEffect(() => {
    if (fullScreen) {
      setHintFullScreen(false);
    }
  }, [fullScreen]);

  useEffect(() => {
    if (active && !canOpenView(active, workspace)) {
      setSuspendedId(active.surfaceId);
      setSurfaceId(NO_SURFACE);
    }
  }, [active, workspace]);

  /**
   * The surface that is closed but coming back.
   *
   * Held so the layout can keep its column: what is missing is the editor,
   * not the half of the workspace it lives in.
   */
  const waiting = useMemo(() => {
    if (suspendedId) {
      return surfaces.find(item => item.value.surfaceId === suspendedId)?.value;
    }
    /*
     * The host's default, before it has managed to open.
     *
     * It needs a sandbox, and a sandbox takes as long as a kernel takes to
     * start — so for the first seconds of every workspace there is a
     * configured notebook that is not open yet. Counting it as "waiting" is
     * what lets the control say Notebook from the outset and the column hold
     * its half of the split, instead of both saying None and then changing
     * their minds.
     *
     * Only until somebody chooses for themselves. After that the default is
     * spent, and a reader who picked None must not be shown Notebook.
     */
    if (!surfaceChosen.current && surfaceId === NO_SURFACE) {
      return wanted?.value;
    }
    return undefined;
  }, [surfaces, suspendedId, surfaceId, wanted]);

  // And opened again when it can be. The reader asked for it once; an
  // interruption is not them changing their mind.
  useEffect(() => {
    if (!suspendedId || surfaceId !== NO_SURFACE) {
      return;
    }
    const entry = surfaces.find(item => item.value.surfaceId === suspendedId);
    if (entry && canOpenView(entry.value, workspace)) {
      setSuspendedId(null);
      setSurfaceId(suspendedId);
    }
  }, [surfaces, surfaceId, suspendedId, workspace]);

  // The AG-UI mount is per agent, and `default` is the agent a server runs when
  // it was not told otherwise, so a workspace opened without one still talks to
  // something.
  const agentId = workspace.agentId?.trim() || 'default';

  /*
   * Which protocol, decided by where the sandbox is.
   *
   * On the browser target there is no server to mount an agent on, so the loop
   * turns in this page with the Vercel AI SDK and the chat calls it rather
   * than addressing it. Everywhere else the agent lives on the runtime and the
   * chat speaks AG-UI to it, exactly as before.
   *
   * The spec's own `harness` does not decide this. It says where the agent
   * normally runs, and a page cannot turn a pydantic-ai loop whatever it asks
   * for — so the location wins, which is the same rule the examples follow.
   */
  const inPage = targetRunsAgentInPage(
    (workspace.sandbox.target as SandboxTarget) ?? 'local',
  );
  inPageRef.current = inPage;

  /*
   * Who is being addressed, when this workspace runs a team.
   *
   * The team's own answer, not the workspace's: `workspace.agentId` is the
   * session's agent, and a team has several behind one front door. Picking a
   * member changes which spec the next prompt is answered by, and nothing
   * else — the sandbox, the notebook and the transcript stay where they are.
   */
  const team = useOptionalTeamSelection();
  const selectedMemberId = useSignalValue(team?.selected ?? EMPTY_SELECTION);
  const member = team?.members.find(entry => entry.id === selectedMemberId);

  /*
   * Looked up through `getAgentspecs`, not by subscripting the record.
   *
   * Agent ids reach this component versioned as often as not —
   * `data-analyst:0.0.1` — and the record is keyed on the bare id, so
   * a raw subscript on a versioned id silently misses. What follows from a
   * miss is not an error but a quiet wrong answer: no model, no openers, no
   * name. `getAgentspecs` strips the version and retries, which is the whole
   * reason the specs package exports it.
   */
  /*
   * The spec, found two ways.
   *
   * By the agent's id first — a team member's spec id, or a host that names
   * the spec as the agent, as the Agent Shell does. Failing that, by the
   * blueprint a capacity plugin contributed: an agent it created on a server
   * carries an instance name (`subagents-example-agent-…`), not a spec id, and
   * the same agent turned in this page had no prompt, no subagents and no
   * icon for want of this lookup — it used the document tools and called
   * nobody.
   */
  const blueprint = useContributions(AgentBlueprint)[0]?.value;
  const blueprintSpecId = blueprint?.specId;
  /*
   * An agent of the catalogue or a Cog's, as a runtime resolves it: an
   * agent on a Cog looked up among the agentspecs alone was turned in
   * the page with no instructions at all.
   */
  const spec =
    resolveAgentspec(member?.specId ?? agentId) ??
    (blueprintSpecId ? resolveAgentspec(blueprintSpecId) : undefined);
  /*
   * The blueprint's words and model — an agent's — on top of its
   * spec's, for the agent it contributes; never for a team's member.
   */
  const blueprintTurn = member ? undefined : blueprint;
  // Turned in the page, an agent that resolves to nothing is refused rather
  // than run bare.
  const inPageRefusal =
    inPage && !member ? inPageAgentRefusal(blueprintSpecId, spec) : undefined;
  /*
   * The team's name for a member first, then the spec's own.
   *
   * A spec is named for the catalogue — "Data Analyst" — and a team
   * names the same agent for the person working with it — "Analyst", which is
   * what the picker in the header says. The header, the empty state and the
   * openers' heading say the same word as the picker, or a person reads two
   * names for one agent on one screen.
   */
  agentNameRef.current = member?.name ?? spec?.name ?? agentId;

  /*
   * The openers: a capacity plugin's first, then the team's with the
   * addressed member's own beneath, then — with no team — the agent's own.
   *
   * A contribution to `AgentChatSuggestion` is a deliberate statement about
   * what this workspace is worth asking, so it replaces the spec's generic
   * list rather than joining it.
   *
   * With a team, its openers are always shown: they are what the *team* can
   * be asked, whoever is addressed, and a person who has just opened the
   * workspace should see the whole before the part. Under them, in a block
   * with its name on it, come the addressed member's own openers. An opener the team already lists is not
   * repeated.
   */
  const suggestionEntries = useContributions(AgentChatSuggestion);
  const hiddenOpeners = chatExtras.hiddenOpeners;
  const hideOpeners = chatExtras.hideOpeners;
  const liveOpeners = chatExtras.openers;
  const suggestions = useMemo((): (AgentSuggestion &
    Pick<ChatSuggestionItem, 'group' | 'description' | 'Icon'>)[] => {
    if (hideOpeners) {
      return [];
    }
    // What the host took off this page, by the chip's words — the same key
    // the two-group merge below uses to tell openers apart.
    const hidden = new Set(hiddenOpeners ?? []);
    const offered = <T extends { text: string }>(items: T[]): T[] =>
      hidden.size === 0 ? items : items.filter(item => !hidden.has(item.text));
    // What a plugin offers live (an agent's profile's starters)
    // wins over what was contributed when the reactor was built.
    if (liveOpeners) {
      return offered(liveOpeners);
    }
    const contributed = suggestionEntries.flatMap(
      entry =>
        entry.value.suggestionsIn?.(chatLanguage) ?? entry.value.suggestions,
    );
    if (contributed.length > 0) {
      return offered(contributed);
    }
    const own = offered(spec?.suggestions ?? []);
    const teams = offered(team?.team.suggestions ?? []);
    if (teams.length === 0) {
      return own;
    }
    // Two groups, named for the two levels the empty state draws: the
    // team's openers under the team's name, the member's own under its.
    const listed = new Set(teams.map(item => item.text));
    const teamName = team?.team.name ?? 'Team';
    const memberName = member?.name ?? spec?.name ?? agentId;
    return [
      ...teams.map(item => ({ ...item, group: teamName })),
      ...own
        .filter(item => !listed.has(item.text))
        .map(item => ({ ...item, group: memberName })),
    ];
  }, [
    suggestionEntries,
    chatLanguage,
    team,
    spec,
    member,
    agentId,
    hiddenOpeners,
    hideOpeners,
    liveOpeners,
  ]);

  /*
   * The same openers in the shape the chat's empty state asks for.
   *
   * `Suggestion` is a title and a message — what a chip shows and what it
   * sends. A spec's opener with a `summary` shows that and sends its text;
   * one without shows the whole request; a contributed opener may split the
   * two its own way.
   */
  const chatSuggestions = useMemo(
    () =>
      suggestions.map(item => ({
        title: item.summary ?? item.text,
        message: (item as { message?: string }).message ?? item.text,
        group: item.group,
        ...(item.description ? { description: item.description } : {}),
        ...(item.Icon ? { Icon: item.Icon } : {}),
      })),
    [suggestions],
  );

  /* The icon its spec asked for, at the size the empty state draws. */
  const BrandIcon = agentIcon(spec?.icon);
  const presence = config?.presence;
  /* And the team's, for the level above it. */
  const TeamIcon = agentIcon(team?.team.icon);

  /*
   * How an in-page agent reaches the notebook.
   *
   * On every other target the agent runs on a server with a sandbox of its
   * own, and "run this cell" happens there — in the same kernel the notebook
   * is bound to, which is why it appears to work by magic. In the browser
   * there is no server and no second kernel: the only way to touch the
   * notebook is a frontend tool, executed here.
   *
   * Without these the browser agent could hold a conversation and do nothing,
   * which is exactly how it behaved — it answered, and the cell never ran.
   *
   * From the chat's own extension point rather than a hard-wired notebook
   * import: the notebook plugin contributes its cell tools, the document its
   * lexical ones, and a chat mounted without either simply has fewer tools.
   * Each factory runs against the live workspace, so tools addressed by
   * `surfaceId` can never point at a different notebook than the one on
   * screen.
   */
  const toolContributions = useContributions(AgentFrontendTool);
  const notebookTools = useMemo(() => {
    /*
     * One tool per name, first contribution wins — so the order is decided
     * here rather than by which lazy import landed first. The notebook and
     * the document each ship a kernel tool — `executeCodeInNotebook` runs in the
     * sandbox and streams onto the conversation, the document's runs on the
     * document's own kernel and returns silently. The editor on screen owns
     * the shared names; with none on screen the notebook does, since its
     * outputs are what the conversation shows. The document's block tools
     * (runBlock, insertBlock…) keep their own names and are untouched.
     */
    return mergeFrontendTools({
      contributions: toolContributions,
      workspace,
      // Each extra's call told the conversation it is part of — this
      // workspace's surface and its thread, as they stand when it is
      // called — for the page's document and notebook, which are the
      // conversation's (`pageTools/conversationScope`).
      extras: withConversation(chatExtras.frontendTools ?? [], () =>
        conversationKeyOf(workspaceRef.current),
      ),
      surfaceIds: new Set(surfaces.map(entry => entry.value.surfaceId)),
      activeSurfaceId: active?.surfaceId,
    });
    // The workspace object is rebuilt when its facts change; surfaceId is
    // the one the factories address by.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    toolContributions,
    workspace.surfaceId,
    workspace.agentId,
    chatExtras.frontendTools,
    active?.surfaceId,
    surfaces,
  ]);

  /*
   * The commands the mounted plugins declared for an agent — the reactor's
   * `AgentTools` point — executed on this workspace's own reactor. Folded in
   * after the contributions, which keep their names, so a plugin with a
   * richer in-page implementation of the same tool (the decks plugin's) is
   * what the agent gets, and the bundle's command is the fallback. The agent
   * spec names none of these: they follow the plugin.
   */
  const commandTools = useAgentCommandTools();
  // Embedded, only what its owner offers, each exposed through WebMCP or
  // not as they said (`embed/embedTools`): applied where the lists are
  // made, so nothing downstream holds a tool the policy leaves out.
  const toolPolicy = chatExtras.toolPolicy;
  const agentTools = useMemo(() => {
    const taken = new Set(notebookTools.map(tool => tool.name));
    const named = namedFrontendTools(
      commandTools.length === 0
        ? notebookTools
        : [
            ...notebookTools,
            ...commandTools.filter(tool => !taken.has(tool.name)),
          ],
    );
    return toolPolicy ? embedPolicedTools(named, toolPolicy) : named;
  }, [notebookTools, commandTools, toolPolicy]);
  /*
   * The frontend tools for an agent on a server: the active surface's
   * contributions (the notebook's live cell tools, for example), a host
   * example's, and the tools of the `AgentTools` bundles its extras name
   * (the host page's functions, `host_<name>`, each running its command on
   * this reactor). `notebookTools` already folds the host extras into the
   * contributed tools and filters out inactive editors. Starting from the
   * host extras alone advertised notebook tools in the agentspec without
   * giving ChatBase the handlers that manipulate the notebook on screen.
   * An in-page agent has every contribution and bundle already (above).
   */
  const bundles = useAgentToolBundles();
  const handedBundles = chatExtras.agentToolBundles;
  const pageTools = useMemo(() => {
    const own = notebookTools;
    const handed = handedBundles?.length
      ? agentBundleToolDefinitions(
          bundles.filter(bundle => handedBundles.includes(bundle.id)),
          reactor,
        )
      : [];
    const taken = new Set(own.map(tool => tool.name));
    const named = namedFrontendTools([
      ...own,
      ...handed.filter(tool => !taken.has(tool.name)),
    ]);
    return toolPolicy ? embedPolicedTools(named, toolPolicy) : named;
  }, [notebookTools, handedBundles, bundles, reactor, toolPolicy]);
  // The page's sandbox, while the agent turned here runs its code in it.
  pageSandboxRef.current =
    inPage && holdsBrowserCodeTool(agentTools)
      ? reactor.getOutput<AgentsOutput>(AGENTS_PLUGIN_NAME)?.sandbox
      : undefined;

  /*
   * Where this workspace's agent actually lives.
   *
   * A Datalayer runtime brings its own agent-runtimes server: the agent is
   * created on the pod from an agentspec, not on the server the workspace was
   * opened against. Addressing the latter would be talking to a machine that
   * has never heard of it. The same value for every other target, where the
   * two are the same server.
   *
   * Nothing while a Datalayer runtime is not assigned (the pool had none, or
   * it is still being given): the chat is off and says so below, rather than
   * sending to the host's server — on a hosted page, the page's own origin.
   */
  const agentServerUrl = agentServerOf(workspace.sandbox, workspace.serverUrl);
  // The agent's ULID, under which its sessions are addressed: asked of the
  // runtime once (`useAgentUid`, below, once the agent is known); `''` until then.
  const agentUidRef = useRef('');

  /*
   * Who a single request may be addressed to.
   *
   * The same set the harness gets as tools, and deliberately so: a menu that
   * offered a name the model could not reach would be a menu that produces
   * silent no-ops. Derived here rather than in the plugin because it changes
   * with the selected member.
   */
  /*
   * The commands the composer lists while `/` is typed: those contributed for
   * it, an agent's. Picking one writes `/<name> `, and the
   * workspace runs it when the message is sent.
   */
  const commands = useContributions(AgentCommand);
  const composerCommands = useMemo(
    () =>
      commands
        .filter(entry => entry.value.composer)
        .map(entry => ({
          name: entry.value.name,
          description: entry.value.description,
        })),
    [commands],
  );
  const mentionable = useMemo(() => {
    if (!team || !member) {
      // No team: the spec's own subagents, which the in-page loop can reach
      // and a server-side one already could.
      return specSubagents(spec).map(subagent => ({
        name: subagent.name,
        description: subagent.description,
        icon: agentIcon(subagent.icon),
      }));
    }
    /*
     * The team, plus whatever specialists the selected member brings.
     *
     * Everyone the team contains is listed,
     * because "who is on this team" is the question a person types `@` to
     * ask; the one already being addressed is shown greyed rather than
     * dropped, so the list is stable as the selection moves.
     */
    const roster = team.members.map(entry => ({
      name: entry.name,
      description: entry.description,
      emoji: entry.emoji,
      icon: agentIcon(entry.icon),
      disabled: entry.id === member.id,
      disabledReason:
        entry.id === member.id
          ? `You are already talking to ${entry.name}`
          : undefined,
    }));
    const specialists = subagentsFor(team.team, member.id)
      .filter(subagent => !team.members.some(m => m.name === subagent.name))
      .map(subagent => ({
        name: subagent.name,
        description: subagent.description,
        icon: agentIcon(subagent.icon),
      }));
    return [...roster, ...specialists];
  }, [team, member, spec]);
  /*
   * Where the model is reached, and on whose key.
   *
   * Told whether an in-page agent is going to ask at all: a workspace on a
   * server-backed agent authenticates itself, and minting a visitor's one
   * trial key for it would start a clock against a conversation that never
   * spends it. A visitor's key names what it is for (`visitorForOf`): the
   * models it is served are that agent's, team's or scene's.
   */
  const visitorFor = visitorForOf(
    reactor.getConfig<AgentsConfig>(AGENTS_PLUGIN_NAME),
  );
  const { inference, anonymous } = useBrowserInference(inPage, visitorFor);
  /* Read from the store rather than passed in: the sign-in form inside the
     expiry panel writes here, so the same render that gains a member gains
     the wording that goes with one. */
  const signedInUser = useIAMStore(state => state.user);
  /* The trial is over, and this chat is the thing that stops working. Only
     for an in-page agent: everywhere else the runtime holds its own
     credentials and never saw the visitor's key. */
  const keyExpired = inPage && anonymous.status === 'expired';
  /*
   * Whose key ran out, which decides what the chat is allowed to call it.
   *
   * The anonymous store only ever holds the trial key, so reaching this
   * through `anonymous.status` means the reader never signed in. A member
   * whose own session expires arrives by a different route and must not be
   * told a temporary key ran out — they never had one, and would go looking
   * for something that was never theirs.
   */
  const expiredKeyIsTemporary = !signedInUser;
  /*
   * What its host said of whether there is anything to talk to
   * (`ChatAvailabilityProvider`): an agent whose model is not offered
   * or not served is switched off with the reason, by the
   * Studio's Preview and the hosted page, rather than left unanswered.
   */
  const ambient = useChatAvailability();
  hostClosedRef.current = ambient.disabled
    ? ambient.disableReason || 'This conversation is closed here.'
    : undefined;
  /*
   * No agent to talk to: a Datalayer runtime not assigned
   * (round 9). Said in a sentence — why, when its launch was refused — and
   * nothing is sent; the header does not say *Ready*.
   */
  const noRuntime =
    agentServerUrl === undefined
      ? noRuntimeSaid(workspace.sandbox, chatText)
      : undefined;
  /*
   * Without an account the agent runs on the agent's own
   * runtime, which answers a visitor's token for it and nobody signed in.
   */
  const visitors =
    reactor.getConfig<AgentsConfig>(AGENTS_PLUGIN_NAME)?.datalayerVisitors;
  const visitor = useVisitorToken(visitors);
  /*
   * Run as an anonymous visitor: the prompt
   * closed while the temporary key is asked for and checked — minted, and
   * the agent's base agent made on the agent's own runtime — then open until
   * the turns the host counts or the conversation's minutes are spent.
   */
  const anonymousConfig = config?.anonymous;
  // ai-inference resolves the caller's real address through the trusted
  // proxy chain and applies the deployment/admin allowlist. Do not retain a
  // host's browser-side turn ceiling when that authoritative token says the
  // address is exempt. The conversation clock still starts on its first turn.
  const effectiveAnonymousConfig =
    anonymousConfig && visitor.turnsUnlimited
      ? { ...anonymousConfig, maxTurns: undefined }
      : anonymousConfig;
  const anonymousTurns = useAnonymousTurns(
    effectiveAnonymousConfig?.maxTurns,
    ANONYMOUS_MINUTES,
    !visitor.turnsUnlimited,
  );
  const anonymousValidating = Boolean(
    anonymousConfig &&
    visitors &&
    !visitor.error &&
    workspace.sandbox.state !== 'error' &&
    (!visitor.token || agentServerUrl === undefined),
  );
  const anonymousRefused = effectiveAnonymousConfig
    ? anonymousTurns.refused
    : '';
  // A turn taken each time the agent sets to work on a question.
  const anonymousWasBusy = useRef(false);
  const takeAnonymousTurn = anonymousTurns.take;
  useEffect(() => {
    if (anonymousConfig && busy && !anonymousWasBusy.current) {
      takeAnonymousTurn();
    }
    anonymousWasBusy.current = busy;
  }, [anonymousConfig, busy, takeAnonymousTurn]);
  const signInAnonymous = useAnonymousSignIn(anonymousConfig ?? NO_ANONYMOUS);
  const chatDisabled =
    anonymousValidating ||
    Boolean(anonymousRefused) ||
    gateBlocked ||
    keyExpired ||
    Boolean(inPageRefusal) ||
    Boolean(noRuntime) ||
    ambient.disabled;
  const disabledReason = anonymousValidating
    ? ANONYMOUS_WORDS.validating
    : anonymousRefused
      ? anonymousRefused
      : keyExpired
        ? expiredKeyIsTemporary
          ? chatText.demoKeyExpired
          : chatText.keyExpired
        : (inPageRefusal ??
          noRuntime ??
          gateReason ??
          (ambient.disabled ? ambient.disableReason : undefined));

  /*
   * The prompt's text, held here rather than inside `InputPrompt`.
   *
   * A page embedding the workspace can offer a request — "try asking it
   * this" — and the only honest place to put such an offer is the box the
   * visitor would have typed it into, where they can read it, change their
   * mind, or send it. That needs a controlled prompt, which needs the text to
   * live somewhere both the suggestion and the composer can reach.
   */
  const [draft, setDraft] = useState('');
  /*
   * Its voice: the microphone in the
   * workspace's composer, which this view holds — the words written in it as
   * they are heard. The chat speaks its answers itself (`voice` below).
   */
  // The user's own settings, followed as the voice menu changes them.
  const [personVoice] = useVoiceSettings();
  const voice = useMemo(
    () => (config?.voice ? settledVoice(config.voice, personVoice) : undefined),
    [config?.voice, personVoice],
  );
  // The words in the box are still being heard: greyed until final.
  const [voiceInterim, setVoiceInterim] = useState(false);

  /*
   * The model this conversation is on.
   *
   * Three answers, and the order matters more than it looks. The reader's own
   * pick wins, then the *agent's spec*, then whatever the host mounted the
   * workspace with.
   *
   * `workspace.model` is a workspace-wide default, set once for whichever
   * agent happens to be addressed. An agent's spec is the definition of that
   * agent; a host default is a fallback for when there is no definition.
   *
   * Held here rather than in the workspace because the choice belongs to the
   * conversation: it is what the next message is sent with, and it resets when
   * the member being addressed changes.
   */
  const [pickedModel, setPickedModel] = useState<string>();
  const activeModel =
    pickedModel ?? blueprintTurn?.model ?? spec?.model ?? workspace.model ?? '';
  /*
   * The team, in the shape the footer asks for.
   *
   * The footer knows nothing about teamspecs, and should not: it renders a
   * list of names and reports which one was chosen. Everything that makes a
   * member a member stays on this side of the boundary.
   */
  /* What is left of the context window, as the runtime last reported it. The
     footer shows nothing at all until there is a real number, so a workspace
     whose agent has not answered yet simply has no bar. */
  /*
   * The window, and only for the agent being addressed now.
   *
   * The store keeps one snapshot rather than one per agent, so switching
   * member left the previous one's numbers on screen under the new one's
   * name. Ignored until the store hands back a different object, which is the
   * only evidence available that the new agent has reported.
   */
  const storedUsage = useAgentRuntimeContextSnapshot();
  const usageAtSwitch = useRef(storedUsage);
  const addressedAgent = useRef(selectedMemberId);
  const storedUsageRef = useRef(storedUsage);
  storedUsageRef.current = storedUsage;

  useEffect(() => {
    if (addressedAgent.current === selectedMemberId) {
      return;
    }
    addressedAgent.current = selectedMemberId;
    usageAtSwitch.current = storedUsageRef.current;
    // And the model goes back to whatever the new agent's spec asks for. A
    // pick made for one member is not a statement about the next.
    setPickedModel(undefined);
  }, [selectedMemberId]);

  const fromStore =
    storedUsage && storedUsage !== usageAtSwitch.current ? storedUsage : null;

  /*
   * What the chat itself accounts for, when nothing else does.
   *
   * A server-side runtime pushes a snapshot over the socket and that is what
   * `fromStore` holds. An in-page agent has no server to push one, and its
   * only account of the window is the totals its harness reports — which
   * `ChatBase` assembles and hands out: the browser agent's footer reads
   * them.
   */
  const [chatUsage, setChatUsage] = useState<ContextSnapshotData>();
  const contextUsage = fromStore ?? chatUsage ?? null;
  // Read to decide whether the strip exists at all, not to render it.
  const inpromptMenu = useSlotComponents(AgentSlots.inpromptMenu);
  // Buttons for the prompt's footer bar, beside the session menus. Asked
  // whether anyone contributed before anything is drawn, for the same reason
  // as the in-prompt menu: an empty slot is still an element.
  const promptActions = useSlotComponents(AgentSlots.promptAction);
  // What stays usable while the prompt is closed: a visitor's limited preview.
  const promptStatus = useSlotComponents(AgentSlots.promptStatus);
  // Same question for the chat's own title bar, which plugins may add to.
  const chatHeaderItems = useSlotComponents(AgentSlots.chatHeader);
  // The buttons that stay on it (`AgentSlots.chatHeaderAction`).
  const chatHeaderActionItems = useSlotComponents(AgentSlots.chatHeaderAction);
  // Its trailing end, after full screen (`AgentSlots.chatHeaderEnd`), and who
  // answers, when a plugin names the agent (`AgentSlots.chatHeaderTitle`).
  const chatHeaderEndItems = useSlotComponents(AgentSlots.chatHeaderEnd);
  const chatHeaderTitleItems = useSlotComponents(AgentSlots.chatHeaderTitle);
  // And for the band above the conversation (an agent's `banner` UI).
  const chatBannerItems = useSlotComponents(AgentSlots.chatBanner);

  const footerAgents = useMemo<FooterAgent[]>(
    () =>
      team?.members.map(entry => ({
        id: entry.id,
        name: entry.name,
        description: entry.description,
        icon: agentIcon(entry.icon),
      })) ?? [],
    [team],
  );
  const suggestion = useAgentPromptStore(state => state.pending);
  /*
   * `/prompt`, or its keystroke, asking for the caret.
   *
   * A command runs outside the component tree, so the ask arrives on the
   * focus channel; each one bumps a nonce that joins the suggestion's in
   * `focusTrigger` below. The chat answers wherever its composer is —
   * docked, in-column, or floating.
   */
  const [focusAsked, setFocusAsked] = useState(0);
  useEffect(
    () => onPromptFocusRequest(() => setFocusAsked(nonce => nonce + 1)),
    [],
  );

  useEffect(() => {
    if (!suggestion) {
      return;
    }
    setDraft(suggestion.text);
    // Taken, so a second click on the same button offers it again rather than
    // finding the store already holding it.
    useAgentPromptStore.getState().consume();
    if (suggestion.submit) {
      void handleSend(suggestion.text);
    }
    // `handleSend` is stable for the life of a connection; re-running this on
    // a new identity would resend the last suggestion.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [suggestion]);

  /*
   * An agent's session checks who is calling: its
   * chat says so with the person's token. The embed hands its own.
   */
  /*
   * Whether its host runs an agent here, said by the host — not by
   * whether the agent's plugin is up: while its runtime does not hold
   * it, its page plugin stands down, and its chat is then never sent
   * to the runtime's bare agent route — on the agent's own runtime one that is
   * not published. It speaks to the agent's session API,
   * whose refusal says why.
   */
  const hostCreatePayload =
    reactor.getConfig<AgentsConfig>(AGENTS_PLUGIN_NAME)?.datalayerCreatePayload;
  const runsAgent = Boolean(
    blueprintTurn?.createPayload?.agentspec || hostCreatePayload?.agentspec,
  );
  // The deployment its host runs, if it runs one: its agent is every visitor's.
  const deploymentUid = deploymentOfPayload(hostCreatePayload);
  const memberToken = useIAMStore(state => state.token);
  /*
   * Without an account the agent runs on the agent's own
   * runtime, which answers a visitor's token for it and nobody signed in.
   */
  // `visitors` and `visitor` are read above, with the anonymous visitor's state.
  // An embedded agent's own token, for a visitor the platform does
  // not know: it runs a session of its deployment, and no more.
  const embedToken =
    reactor.getConfig<AgentsConfig>(AGENTS_PLUGIN_NAME)?.embedToken;
  const iamToken = visitors ? visitor.token : embedToken || memberToken;
  iamTokenRef.current = iamToken || undefined;
  /*
   * The agent's ULID (`GET …/api/v1/runtime-agents`), under which its
   * sessions are addressed (`/api/v1/agents/{agent_uid}/sessions…`): asked
   * until the runtime lists the agent, with the token the runtime takes. Until
   * it is known, nothing of the agent's sessions is asked and the agent's
   * protocol is not made: the chat does not connect on a guess.
   */
  const agentUidFound = useAgentUid({
    url: runsAgent ? agentServerUrl : undefined,
    agentId,
    token: iamToken,
  });
  const agentUid =
    agentUidFound && 'agentUid' in agentUidFound ? agentUidFound.agentUid : '';
  agentUidRef.current = agentUid;
  const agentUidRefused =
    agentUidFound && 'error' in agentUidFound ? agentUidFound.error : '';
  const sessionsClient = useMemo(
    () =>
      agentSessionsClient({
        baseUrl: agentServerUrl ?? '',
        agentUid,
        getAccessToken: () => iamTokenRef.current,
        fetch: (input, init) => fetch(input, init),
      }),
    [agentServerUrl, agentUid],
  );
  /*
   * The token the agent's server takes for what is asked of it: the person's
   * on a Datalayer runtime and for an agent, the host's for its own
   * server (`AgentsConfig.serverToken`), none for a server on this machine.
   */
  const personToken =
    runsAgent || workspace.sandbox.target === 'datalayer'
      ? iamToken || undefined
      : undefined;
  const agentServerToken =
    personToken ??
    serverTokenOf(
      reactor.getConfig<AgentsConfig>(AGENTS_PLUGIN_NAME)?.serverToken,
    );
  /*
   * Its voice asked of the speech service as this chat speaks to its runtime:
   * the host's token, else this one — a visitor's,
   * an embed's or the person's; an embed's names its deployment.
   */
  const askedVoice = useMemo(
    () => voiceAskedAs(config?.voice, iamToken || undefined),
    [config?.voice, iamToken],
  );
  /*
   * A deployment's runtime, and the visitors', answer only the agent's
   * own routes (OwnRoutesOnly, the release gates): its chat calls
   * nothing else — Stop is its session's, no monitoring stream, no sandbox
   * socket, no runtime-wide model switch. A Preview runs on the Maker's.
   */
  const ownRoutesOnly = Boolean(deploymentUid || visitors);
  /*
   * What an agent runs with, for its composer's dots and menus: its
   * agent's MCP servers, skills and models, each with its state, read from
   * its runtime (`/api/v1/agents/agents/{agent}/equipment`, the models' own
   * read), its spec until the runtime answers. Its servers and skills are
   * switched in the conversation; its model is the agent's, read only.
   */
  const equipmentShown = Boolean(presence) && runsAgent && !inPage;
  const equipment = useEquipment({
    agentServerUrl,
    agentId,
    token: iamToken || undefined,
    specId: agentToSpeakToOf(
      blueprintTurn?.createPayload?.agentspec ?? hostCreatePayload?.agentspec,
    ),
    enabled: equipmentShown,
  });
  if (ownRoutesOnly && !runsAgent) {
    throw new Error(
      'A deployment’s page runs its agent: its host gave no agentspec.',
    );
  }
  /*
   * A thread opened from the person's history: its conversation
   * read from the runtime once it answers — held there, else resumed from
   * its record — then drawn and gone on with on the same thread. One that
   * cannot be opened is said, and a new one starts.
   */
  /*
   * A deployment's visit with no thread given opens a new one: its runtime's
   * agent holds every visitor's turns, never drawn as this person's.
   */
  const [visitThreadId] = useState(generateSessionUid);
  /*
   * The web's deep link: `?session=<uid>` on the chat's URL opens
   * that session as the thread when the host gave none — a malformed one is
   * said, not sent. And the thread an action opened: a
   * clone's, an import's, a resumed one's — drawn in place of the given.
   */
  const [deepLinked, deepLinkRefused] = useMemo((): [string, string] => {
    try {
      return [
        sessionOfSearch(
          typeof window === 'undefined' ? '' : window.location.search,
        ),
        '',
      ];
    } catch (error) {
      return ['', error instanceof Error ? error.message : String(error)];
    }
  }, []);
  const [actionThread, setActionThread] = useState<ResumedThread | undefined>(
    undefined,
  );
  const givenThread = useMemo(
    () =>
      actionThread ??
      threadOfVisit(
        config?.thread ??
          (deepLinked && runsAgent
            ? { id: deepLinked, messages: [], fromRuntime: true }
            : undefined),
        deploymentUid,
        visitThreadId,
      ),
    [
      actionThread,
      config?.thread,
      deepLinked,
      runsAgent,
      deploymentUid,
      visitThreadId,
    ],
  );
  const [openedThread, setOpenedThread] = useState<{
    given: string;
    thread: ResumedThread;
    said?: string;
  } | null>(null);
  const opening = Boolean(
    givenThread?.fromRuntime && openedThread?.given !== givenThread.id,
  );
  useEffect(() => {
    if (
      !givenThread?.fromRuntime ||
      !runsAgent ||
      !agentServerUrl ||
      !agentUid
    ) {
      return;
    }
    let current = true;
    void (async () => {
      let failure = '';
      for (let attempt = 0; attempt < 4 && current; attempt += 1) {
        try {
          const messages = await openThread({
            agentBaseUrl: agentServerUrl,
            agentUid,
            uid: givenThread.id,
            token: iamToken,
          });
          if (current) {
            setOpenedThread({
              given: givenThread.id,
              thread: { ...givenThread, fromRuntime: false, messages },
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
          given: givenThread.id,
          thread: {
            id: generateMessageId(),
            messages: [],
            onStarted: givenThread.onStarted,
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
    givenThread?.id,
    agentUid,
    givenThread?.fromRuntime,
    runsAgent,
    agentServerUrl,
    agentId,
    iamToken,
  ]);
  const chatThread = givenThread?.fromRuntime
    ? openedThread?.given === givenThread.id
      ? openedThread.thread
      : undefined
    : givenThread;
  /*
   * The session the thread is, as the runtime describes it: read
   * once the thread is known and again after each turn and each action, so
   * that the header's state words, the lineage line and the menu's entries
   * say the session as it stands. A thread the runtime holds no session of
   * yet — a visit before its first message — says nothing.
   */
  const threadUid = workspace.thread || chatThread?.id || '';
  const [facts, setFacts] = useState<SessionFacts | undefined>(undefined);
  const [factsTick, setFactsTick] = useState(0);
  // The thread a turn was sent on here: the runtime holds its session from
  // then on. Before it — a visit before its first message — the runtime
  // holds none, and asking answered an error (a 502 on the agent's own
  // runtime).
  const sentOn = useRef('');
  useEffect(() => {
    if (busy && threadUid) {
      sentOn.current = threadUid;
    }
  }, [busy, threadUid]);
  const held =
    Boolean(givenThread?.fromRuntime) ||
    Boolean(workspace.thread && workspace.thread === threadUid) ||
    sentOn.current === threadUid;
  useEffect(() => {
    if (!runsAgent || !agentServerUrl || !threadUid || busy || !held) {
      return undefined;
    }
    let current = true;
    sessionsClient.described(threadUid).then(
      row => current && setFacts(row),
      () => current && setFacts(undefined),
    );
    return () => {
      current = false;
    };
  }, [
    runsAgent,
    agentServerUrl,
    threadUid,
    busy,
    held,
    factsTick,
    sessionsClient,
  ]);
  /* What an action said — a swap's sentence, a refusal as the runtime said
     it — shown above the conversation until dismissed; and the picker and
     the file an action asks with (`choose`, `pickFile`). */
  const [actionSaid, setActionSaid] = useState(deepLinkRefused);
  // The runtime's refusal of the agent's ULID: said above the conversation,
  // which does not connect without it.
  useEffect(() => {
    if (agentUidRefused) {
      setActionSaid(agentUidRefused);
    }
  }, [agentUidRefused]);
  const [choice, setChoice] = useState<SessionChoice | null>(null);
  const chooseResolver = useRef<((id: string | undefined) => void) | null>(
    null,
  );
  const fileResolver = useRef<((text: string | undefined) => void) | null>(
    null,
  );
  const fileInput = useRef<HTMLInputElement>(null);
  const sessionContext = useMemo<SessionActionContext>(
    () => ({
      client: sessionsClient,
      say: sentence => {
        setActionSaid(sentence);
        setFactsTick(tick => tick + 1);
      },
      openThread: uid => {
        setActionThread({ id: uid, messages: [], fromRuntime: true });
        setFactsTick(tick => tick + 1);
      },
      download: (name, text, mediaType) => {
        const url = URL.createObjectURL(new Blob([text], { type: mediaType }));
        const link = document.createElement('a');
        link.href = url;
        link.download = name;
        link.click();
        URL.revokeObjectURL(url);
      },
      choose: question =>
        new Promise(resolve => {
          chooseResolver.current = resolve;
          setChoice(question);
        }),
      pickFile: accept =>
        new Promise(resolve => {
          const input = fileInput.current;
          if (!input) {
            resolve(undefined);
            return;
          }
          fileResolver.current = resolve;
          input.accept = accept;
          input.value = '';
          input.click();
        }),
    }),
    [sessionsClient],
  );
  /*
   * None without a server (`noRuntime`): the chat is off and connects to
   * nothing — no address is made up for it.
   */
  const protocol = useMemo<ProtocolConfig | undefined>(
    () =>
      inPage
        ? browserProtocolConfig({
            agentId: member?.specId ?? agentId,
            instructions: agentInstructions(spec, blueprintTurn?.instructions),
            model: activeModel || undefined,
            inference,
            // Who this member may hand work to, and what they are told. Both
            // come from the teamspec: the supervisor routes to the others, a
            // member reaches only its own specialists, and `context.sharing`
            // decides whether the child sees this conversation.
            // The agent runs them itself, so they go to the harness rather
            // than to the chat — handing them to both would run each tool
            // twice.
            frontendTools: agentTools,
            // A team's members and specialists when there is a team; the
            // spec's own subagents otherwise — a researcher and a writer are
            // as much the agent's as its prompt is.
            subagents:
              team && member
                ? subagentsFor(team.team, member.id)
                : specSubagents(spec),
            sharing: team?.sharing,
            // What a delegated run does lands in the same store the
            // server's monitoring stream fills, so the side panel and the
            // composer's pulse draw an in-page delegation like any other.
            onSubagentEvent: event =>
              agentRuntimeStore.getState().appendSubagentEvent(event),
            // An agent's modes: the options sent with a
            // run tell it their instructions, on the model one names, as
            // its session API does on a runtime.
            modeEffect: blueprintTurn?.modeEffect,
          })
        : agentServerUrl !== undefined && (!runsAgent || agentUid)
          ? {
              type: 'ag-ui',
              // An agent's base agent is spoken to through its session API:
              // each thread a session, recorded under its uid,
              // run in the name the agent runs in, and taking what the
              // page did besides the message — the same AG-UI events back.
              endpoint: runsAgent
                ? `${agentServerUrl}/api/v1/agents/agents/${encodeURIComponent(agentId)}/ag-ui/`
                : `${agentServerUrl}/api/v1/ag-ui/${agentId}/`,
              // The runtime's routes take the agent server's token: the
              // person's, else the host's for its own server (a Local or
              // Jupyter workspace). The platform's approvals stream takes the
              // person's alone, which the host's is not for.
              ...(agentServerToken ? { authToken: agentServerToken } : {}),
              aiAgentsToken: personToken ?? null,
              // Its session's ui channel (RU-W): what its answers
              // show, its steps and its elements, beside the run's text.
              ...(runsAgent
                ? {
                    uiSocket: `${agentServerUrl.replace(/^http/, 'ws')}/api/v1/agents/ui`,
                    // Its files, uploaded before what names them.
                    uiFiles: `${agentServerUrl}/api/v1/agents/agents/${encodeURIComponent(agentId)}/files`,
                    // Each thread a session of the agent, under its ULID: Stop is its session's.
                    agentSessions: `${agentServerUrl}${sessionsPathOf(agentUid)}`,
                    ...(ownRoutesOnly ? { ownRoutesOnly: true } : {}),
                  }
                : {}),
              agentId,
              // `/api/v1/configure`, not `/api/v1/configure/config`: the hooks
              // strip one trailing `config`/`configure` segment to find the API
              // base, so the longer form doubles it.
              configEndpoint: `${agentServerUrl}/api/v1/configure`,
              enableConfigQuery: true,
            }
          : undefined,
    [
      agentId,
      agentUid,
      inPage,
      inference,
      member,
      agentTools,
      team,
      spec,
      blueprintTurn,
      activeModel,
      agentServerUrl,
      runsAgent,
      personToken,
      agentServerToken,
      ownRoutesOnly,
    ],
  );

  /*
   * The model catalogue, and the builtin tools and skills the agent reports.
   *
   * Read here rather than left to `ChatBase`, because this view draws its own
   * prompt: the toolbar under it can only offer what this component hands it.
   *
   * `useSkills` reads the runtime's codemode status out of the store, so it
   * needs no endpoint and works for an in-page agent too. `useConfig` does
   * need one, and a browser agent has none — hence the menus below being
   * gated on the data rather than switched on unconditionally.
   */
  // Only once there is a server to ask (an AG-UI endpoint): while its
  // address is pending — a visitor's token being minted — `useConfig` with
  // no endpoint asked a Jupyter server's `configure`, a developer's
  // localhost on a public page (connection refused).
  const configQuery = useConfig(
    !inPage && protocol?.type === 'ag-ui',
    protocol?.type === 'ag-ui' ? protocol.configEndpoint : undefined,
    agentServerToken,
    agentId,
  );
  const skillsQuery = useSkills(true);
  const skillActions = useSkillActions(agentId);
  /*
   * The MCP servers' live status and the conversation's switches, over the
   * runtime's monitoring stream (opened by `ChatBase`): the host's status
   * when it feeds one. Without that stream — a runtime held to the
   * agent's own routes opens none — an agent's switches go
   * through its session API instead (`conversationSwitches`, below).
   */
  const storeMcpStatus = useAgentRuntimeMcpStatus();
  const mcpStatus = chatExtras.mcpStatusData ?? storeMcpStatus ?? undefined;
  const wsState = useAgentRuntimeWsState();
  const mcpSwitches = useMcpToolSwitches({
    agentId,
    status: mcpStatus,
    servers: configQuery.data?.mcpServers ?? [],
  });
  const viaStream = wsState === 'connected';
  const viaSessionApi = !viaStream && runsAgent && Boolean(agentServerUrl);
  // `undefined` until the runtime answers: its answer is then the list.
  const [catalogModels, setCatalogModels] = useState<ModelConfig[] | undefined>(
    undefined,
  );
  // The typed-decision models the runtime lists apart: shown, never picked.
  const [decisions, setDecisions] = useState<Decisions | undefined>(undefined);

  useEffect(() => {
    /*
     * Only where there is a server to ask.
     *
     * An in-page agent has none, and `agentServerUrl` then holds whatever the
     * host defaulted to — on a public page that was a developer's localhost,
     * so every visitor's console carried a connection-refused error for a
     * catalogue that was never going to arrive. The agentspecs catalogue below
     * is the answer for this case and needs no request at all.
     */
    if (inPage || agentServerUrl === undefined) {
      return undefined;
    }
    // A deployment's runtime does not answer it (OwnRoutesOnly): nothing to
    // offer, as when a runtime does not answer, and its selector is hidden.
    const modelsUrl = runtimeModelsUrl(agentServerUrl, agentId, ownRoutesOnly);
    if (!modelsUrl) {
      setCatalogModels([]);
      return undefined;
    }
    let cancelled = false;
    // The agent's own models (its model and model_additionals), each saying
    // whether its inference serves it.
    void fetch(modelsUrl, { headers: runtimeAuthHeaders(agentServerToken) })
      .then(response => (response.ok ? response.json() : null))
      .then(payload => {
        if (!cancelled) {
          // In the chat's shape: the route says `available`, the menu and
          // the opening pick read `isAvailable`, and an unmapped row passes
          // for usable. See `readServerCatalogue`.
          // A runtime that did not answer offers nothing: the agentspecs
          // catalogue is not its answer.
          setCatalogModels(payload ? readServerCatalogue(payload) : []);
          setDecisions(payload ? readServerDecisions(payload) : undefined);
        }
      })
      // No catalogue is not an error worth a banner: the menu simply has
      // nothing to offer, and the agent answers on whatever it was given.
      .catch(() => {
        if (!cancelled) {
          setCatalogModels([]);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [agentServerUrl, agentServerToken, agentId, inPage, ownRoutesOnly]);

  /*
   * What to offer when the server has no catalogue of its own.
   *
   * `/configure/models` answers for a server-backed agent and is
   * authoritative. An in-page agent has no server to ask, and a model menu
   * with nothing in it is a control that opens onto an empty list — so the
   * agentspecs catalogue stands in, filtered to the models marked available.
   */
  const offeredModels = useMemo<ModelConfig[]>(
    () =>
      // A visitor without an account is not offered the models kept for
      // people signed in (`visitorsModels`).
      visitorsModels(
        offeredModelsFor(catalogModels, () =>
          Object.values(AI_MODEL_CATALOGUE)
            // A typed-decision model answers typed questions, not a chat.
            .filter(model => model.available && isChatModel(model))
            .map(model => ({
              id: model.id,
              name: model.name,
              provider: model.provider,
            })),
        ),
        Boolean(signedInUser),
      ),
    [catalogModels, signedInUser],
  );

  /*
   * The tools the agent can call, from both sides.
   *
   * The server's builtins, and the notebook tools this workspace hands the
   * harness — which are the only ones an in-page agent has, and the reason
   * "run this cell" works at all. Listing a tool and running it are different
   * jobs, so a tool the chat does not execute still belongs in the menu.
   */
  const offeredTools = useMemo(() => {
    const fromServer = configQuery.data?.builtinTools ?? [];
    const seen = new Set(fromServer.map(tool => tool.name));
    // The runtime's, and the frontend tools this page runs: named apart.
    return {
      runtime: fromServer,
      frontend: agentTools
        .filter(tool => !seen.has(tool.name))
        // What each does, in its definition's words or its UI plugin's.
        .map(tool => ({
          id: tool.name,
          name: tool.name,
          description:
            (tool as { description?: string }).description?.trim() ||
            uiFrontendToolNamed(tool.name)?.description ||
            '',
        })),
    };
  }, [configQuery.data?.builtinTools, agentTools]);

  /* Which skills are on, as the runtime last reported them. Derived rather
     than held: the source of truth is the agent, and a local copy would drift
     the moment a skill was enabled from anywhere else. */
  const enabledSkills = useMemo(
    () =>
      new Set<string>(
        (skillsQuery.data?.skills ?? [])
          // `enabled` and `loaded` both mean the agent has it; `available`
          // means it could. There is no `disabled` — a skill that is off is
          // simply one that is merely available.
          .filter(
            skill => skill.status === 'enabled' || skill.status === 'loaded',
          )
          .map(skill => skill.id),
      ),
    [skillsQuery.data],
  );
  /* Which skills run without asking, as the runtime last reported them. */
  const approvedSkills = useMemo(
    () =>
      new Set<string>(
        (skillsQuery.data?.skills ?? [])
          .filter(skill => skill.approved === true)
          .map(skill => skill.id),
      ),
    [skillsQuery.data],
  );
  /*
   * An agent's switches through its session API, where no monitoring stream is open — the agent's own
   * runtime, a deployment's: for this conversation alone, read once its
   * session is held and again after each turn, a refused one said.
   */
  const conversationSwitches = useConversationSwitches({
    client: viaSessionApi ? sessionsClient : undefined,
    uid: threadUid,
    held,
    refresh: busy,
    skillOn: skillId =>
      enabledSkills.has(skillId) ||
      equipment.skills.some(
        skill => skill.id === skillId && skill.state === 'active',
      ),
  });
  const switchesLocked = viaStream
    ? undefined
    : viaSessionApi
      ? conversationSwitches.started
        ? undefined
        : EQUIPMENT_WORDS.locked.notStarted
      : EQUIPMENT_WORDS.locked.notConnected;

  /*
   * Taken here first, then told to the server.
   *
   * Locally, because an in-page agent has no server to tell and its model is
   * whatever this view hands the harness — without recording the choice, the
   * menu ticked a row for a moment and the next message went to the old model.
   * And on the server for the agents that live there, where the chip in its
   * header makes the same call: whichever control a person used, the other has
   * to agree.
   */
  const selectModel = useCallback(
    async (model: string) => {
      if (ownRoutesOnly) {
        // Runtime-wide, and not the agent's own: never offered here.
        throw new Error(
          'A deployment’s chat does not switch its runtime’s model.',
        );
      }
      setPickedModel(model);
      if (inPage || agentServerUrl === undefined) {
        return;
      }
      await fetch(`${agentServerUrl}/api/v1/configure/inference/provider`, {
        method: 'PUT',
        headers: {
          'content-type': 'application/json',
          ...runtimeAuthHeaders(agentServerToken),
        },
        body: JSON.stringify({ model }),
      }).catch(() => undefined);
    },
    [agentServerUrl, agentServerToken, inPage, ownRoutesOnly],
  );

  /* `bottom-chat` keeps the prompt in the chat column; `bottom`, the default,
     spans the workspace. */
  const besideChat = config?.promptPlacement === 'bottom-chat';
  /* `floating` renders the same composer in a draggable card over the
     workspace — the prompt below simply gains `draggable`, and the card takes
     itself out of the layout. */
  const floatingPrompt = config?.promptPlacement === 'floating';
  /* `top` puts the composer above the editors as a horizontal bar, with the
     openers as chips under it — for a host whose editor is the point. */
  const topPrompt = config?.promptPlacement === 'top';
  /* No prompt at all, for a workspace where something else owns the typing —
     by configuration, or live through the extras channel when the host
     changes its mind while the workspace is running. */
  const promptHidden =
    config?.hidePrompt === true || chatExtras.hidePrompt === true;

  /*
   * The composer, assembled here and rendered by whoever contributed to the
   * `AgentChatComposer` point — the input-prompt plugin, normally.
   *
   * The wiring is this view's knowledge: the controlled draft (so an outside
   * suggestion has somewhere to land, with `focusTrigger` putting the caret
   * back), the lexical variant (the `@` menu needs it), the menus' data with
   * every control drawn even when its list is empty (a menu that opens onto
   * "0" is a statement; a missing control is not), the `promptAction` and
   * `inpromptMenu` slots (asked whether anyone contributed first — an empty
   * `ReactorSlot` is still an element and would pad out a band of nothing).
   * The surface is the plugin's: no contribution, no composer, which is the
   * honest outcome for a workspace mounted without one.
   */
  const HeaderComponent = headerEntries[0]?.value.Component;
  const headerShown = !config?.hideHeader && !!HeaderComponent;
  const anonymousState: AnonymousChatState | null = effectiveAnonymousConfig
    ? {
        ...anonymousTurns,
        refused: anonymousRefused,
        config: effectiveAnonymousConfig,
        name: presence?.name ?? member?.name ?? spec?.name ?? '',
        validating: anonymousValidating,
        headerShown,
        minutes: ANONYMOUS_MINUTES,
        signIn: signInAnonymous,
      }
    : null;
  /*
   * Files attached in the composer: what the agent takes
   * (`AgentChatExtras.uploads`, its Agentspec's), else the default kinds;
   * offered where the chat can carry them — over AG-UI (uploaded to its
   * session, else in the message), or into the sandbox of an agent turned in
   * this page.
   */
  const attachments = usePromptAttachments(
    member?.name ?? spec?.name ?? 'This agent',
    protocol?.type === 'ag-ui' || inPage
      ? chatExtras.uploads === undefined
        ? DEFAULT_UPLOADS
        : chatExtras.uploads
      : null,
  );
  attachmentsRef.current = attachments;
  const composerFloats =
    floatingPrompt ||
    promptStance === 'floating' ||
    promptStance === 'floating-top' ||
    promptStance === 'floating-bottom';
  const composerProps: InputPromptProps = {
    onSend: () => void handleSend(draft),
    attachments,
    input: draft,
    setInput: setDraft,
    focusTrigger:
      suggestion || focusAsked
        ? (suggestion?.nonce ?? 0) + focusAsked
        : undefined,
    // In a draggable card over the workspace when the host asked for the
    // floating placement; the dragging is the prompt's own feature.
    placement: composerFloats ? 'floating' : 'docked',
    // Where a floating card starts: the page layout wants it over the top
    // of the sheet, like a document's title bar; everyone else, bottom.
    floatingAnchor: promptStance === 'floating-top' ? 'top' : 'bottom',
    // The agent is working: `isLoading` disables the editor and turns the
    // send button into a stop — the person keeps a way out.
    isLoading: busy,
    onStop: () => workspace.viewControls.stop?.(),
    // The reason where the typing would go, read before the person types;
    // where it goes when it goes elsewhere than the agent.
    placeholder: disabledReason ?? chatExtras.sendInstead?.says ?? placeholder,
    typingSuggestions: suggestions.map(item => item.text),
    // The same openers behind the composer's suggestions control.
    suggestions: chatSuggestions,
    disableInputPrompt: chatDisabled,
    connectionConfirmed: !chatDisabled,
    interim: voiceInterim,
    // Tighter on top: every pixel of the composer is a pixel of the editor
    // under it pushed down, and the bar reads as a command line at this size.
    // Both of the page layout's placements are that bar — one floating over
    // the page, one docked above it — so both take the tighter padding.
    padding:
      topPrompt ||
      promptStance === 'floating-top' ||
      promptStance === 'floating-bottom' ||
      promptStance === 'docked-top'
        ? 2
        : 3,
    promptVariant: 'lexical',
    // True unless the host asked otherwise: the workspace is there to be typed
    // into. A page that embeds the Agent workspace as one section among many turns it off,
    // because focusing an input on mount scrolls the browser to it.
    autoFocus: config?.autoFocusPrompt ?? true,
    mentionableAgents: mentionable,
    promptCommands: composerCommands,
    headerContent:
      inpromptMenu.length > 0 ? (
        <ReactorSlot slot={AgentSlots.inpromptMenu} props={{ workspace }} />
      ) : undefined,
    // Outside the footer's disabled region: once a visitor's turns are spent,
    // the limited preview still opens onto the refusal and Sign in.
    footerLive:
      promptStatus.length > 0 ? (
        <ReactorSlot slot={AgentSlots.promptStatus} props={{ workspace }} />
      ) : undefined,
    footerExtras:
      // No Anonymous label: a visitor's limited-preview indicator is in the
      // `promptStatus` slot.
      promptActions.length > 0 || (voice && voice.input !== 'off') ? (
        <>
          {promptActions.length > 0 ? (
            <ReactorSlot slot={AgentSlots.promptAction} props={{ workspace }} />
          ) : null}
          {voice && voice.input !== 'off' ? (
            <ComposerVoice
              voice={voice}
              input={draft}
              setInput={setDraft}
              disabled={chatDisabled}
              // The chat's own speaker, never a second one: the microphone
              // opening stops it, and *Stop speaking* while it speaks.
              speaking={speaking}
              onStopSpeaking={() => controlsRef.current?.stopSpeaking?.()}
              // Barge-in gated on how loud that speaker plays.
              playbackLevel={() => controlsRef.current?.voiceLevel?.() ?? 0}
              // Hands-free: the run in progress, stopped when
              // the person speaks over it, and the answer marked interrupted.
              running={busy}
              // Spoken over, the agent's session stays open.
              onStopRun={() =>
                (
                  controlsRef.current?.interrupt ?? controlsRef.current?.stop
                )?.()
              }
              onInterrupted={() => controlsRef.current?.markInterrupted()}
              onInterimChange={setVoiceInterim}
              // The menu offers when answers are heard where the
              // agent lets them be.
              answers={Boolean(
                config?.voice?.output &&
                config.voice.output !== 'off' &&
                config.voice.speechUrl,
              )}
              onSpoken={metadata => {
                spokenRef.current = metadata;
              }}
              send={(text, metadata) => {
                spokenRef.current = metadata;
                void handleSend(text);
              }}
            />
          ) : null}
        </>
      ) : undefined,
    /*
      An agent's conversation keeps no agent chooser, no model
      chooser and no tools list under its composer: its builder chose them
      in its spec, and its model is listed to read (`equipment`). Its MCP
      servers and skills are listed and switched like an agent's chat's, in
      the overlays the dots beside the send button open too, every server
      and skill with its state and why one is off.
    */
    showAgentsMenu: !presence,
    showInlineAgentsMenu: false,
    agents: footerAgents,
    selectedAgentId: selectedMemberId,
    onSelectAgent: id => team?.select(id),
    // On unless the host said otherwise: a public page turns the counters
    // off, because they answer questions a visitor is not asking.
    showTokenUsage: chatExtras.showTokenUsage ?? config?.showTokenUsage ?? true,
    showContextRing: true,
    agentUsage: contextUsage ?? undefined,
    // Nor on a deployment's page: the model is its runtime's, for everyone.
    showModelSelector: !presence && !ownRoutesOnly,
    models: offeredModels,
    decisions,
    selectedModel: activeModel,
    onModelSelect: model => void selectModel(model),
    // An anonymous agent still explains all the equipment its fixed
    // agent may use. The list belongs in the footer; only the compact dots in
    // the writing area stand down below.
    showToolsMenu:
      config?.showToolsMenu ?? (anonymousConfig ? true : !presence),
    availableTools: offeredTools.runtime,
    availableFrontendTools: offeredTools.frontend,
    mcpServers: configQuery.data?.mcpServers ?? [],
    mcpStatusData: mcpStatus,
    showMcpMenu: config?.showMcpMenu ?? true,
    showSkillsMenu: config?.showSkillsMenu ?? true,
    // The footer alone, unless a host asks for the dots.
    showInlineEquipmentMenus: config?.showInlineEquipmentMenus ?? false,
    // The model's icon alone, unless a host asks for its name.
    showModelName: config?.showModelName ?? false,
    skills: skillsQuery.data?.skills ?? [],
    skillsLoading: skillsQuery.isLoading,
    enabledSkills,
    ...(viaSessionApi
      ? {
          // This conversation's own switches, kept by its runtime.
          enabledMcpTools: conversationSwitches.enabledMcpTools,
          approvedMcpTools: conversationSwitches.approvedMcpTools,
          onToggleMcpTool: conversationSwitches.onToggleMcpTool,
          onToggleAllMcpServerTools:
            conversationSwitches.onToggleAllMcpServerTools,
          onToggleMcpToolApproval: conversationSwitches.onToggleMcpToolApproval,
          skillsSwitched: conversationSwitches.skillsSwitched,
          approvedSkills: conversationSwitches.approvedSkills,
          onToggleSkill: conversationSwitches.onToggleSkill,
          onToggleAllSkills: conversationSwitches.onToggleAllSkills,
          onToggleSkillApproval: conversationSwitches.onToggleSkillApproval,
          switchRefusal: conversationSwitches.refusal,
        }
      : {
          enabledMcpTools: mcpSwitches.enabledMcpTools,
          approvedMcpTools: mcpSwitches.approvedMcpTools,
          onToggleMcpTool: mcpSwitches.onToggleMcpTool,
          onToggleAllMcpServerTools: mcpSwitches.onToggleAllMcpServerTools,
          onToggleMcpToolApproval: mcpSwitches.onToggleMcpToolApproval,
          approvedSkills,
          onToggleSkill: skillId =>
            enabledSkills.has(skillId)
              ? skillActions.disableSkill(skillId)
              : skillActions.enableSkill(skillId),
          onToggleAllSkills: (skillIds, enable) =>
            skillIds.forEach(skillId =>
              enable
                ? skillActions.enableSkill(skillId)
                : skillActions.disableSkill(skillId),
            ),
          onToggleSkillApproval: skillId =>
            approvedSkills.has(skillId)
              ? skillActions.unapproveSkill(skillId)
              : skillActions.approveSkill(skillId),
        }),
    codemodeEnabled: chatExtras.codemodeEnabled ?? false,
    onToggleCodemode: chatExtras.onToggleCodemode,
    isA2AProtocol: false,
    hasConfigData: !!configQuery.data,
    hasSkillsData: !!skillsQuery.data,
    // An agent's equipment, as its runtime says it.
    ...(equipmentShown ? { equipment } : {}),
    switchesLocked,
    /*
      Lent to the floating assistant's balloon: mounted there, in the flow
      of the balloon whatever its stance on the page, tighter, and without
      the context band (the balloon is for writing). Disabled with no reason
      of its own, it says it is not ready yet.
    */
    ...(composerLentTo
      ? {
          container: composerLentTo,
          placement: 'docked' as const,
          padding: 2,
          showTokenUsage: false,
          placeholder:
            disabledReason ??
            (chatDisabled
              ? chatText.notReadyToWrite
              : (chatExtras.sendInstead?.says ?? placeholder)),
        }
      : {}),
  };
  const ComposerComponent = composerEntries[0]?.value.Component;
  /* A composer the balloon may borrow: the one on screen, or, where the
     chat hides its own (`hidePrompt`), one mounted only while borrowed. */
  const composerOffered = !!ComposerComponent;
  useEffect(() => {
    turnFeed?.offerComposer(composerOffered);
    return () => turnFeed?.offerComposer(false);
  }, [turnFeed, composerOffered]);
  const prompt = ComposerComponent ? (
    <ComposerComponent
      workspace={workspace}
      composer={composerProps}
      lent={
        composerLentTo
          ? {
              says: chatText.composerAway,
              back: chatText.composerBack,
              // *Write here*: back in its place, the caret in it, whether
              // or not this chat takes the caret when it opens.
              onBack: () => {
                turnFeed?.composer.recall();
                setFocusAsked(nonce => nonce + 1);
              },
              // A floating card, or a hidden prompt, left no gap on the page.
              inPlace: !composerFloats && !promptHidden,
            }
          : undefined
      }
    />
  ) : null;

  /*
   * The parts, named, so a layout can arrange them.
   *
   * Each is wired here — the surfaces' hidden mounts, the transcript's
   * stream, the composer's draft — and only *placed* below: by the split
   * this view has always drawn, or by whatever `AgentChatLayout` contributed.
   */
  const pickerEl =
    surfaces.length > 0 && config?.showSurfaceSelector !== false ? (
      <SurfacePicker
        surfaces={surfaces.map(entry => entry.value)}
        /*
            What is on screen, not what was asked for.
            
            It read `surfaceId` — the request — while the column beside it
            renders `active`, the surface that request actually resolved to.
            The two are the same once everything has settled and differ
            exactly while it has not: a surface still arriving, or one closed
            because its sandbox went away. So the control could say None over
            a notebook, which is the one thing a control must never do.
            
            Reporting the rendered surface makes them agree by construction.
          */
        active={active?.surfaceId ?? waiting?.surfaceId ?? NO_SURFACE}
        onChange={chooseSurface}
        workspace={workspace}
      />
    ) : null;
  const editorsEl = (
    <>
      {/*
        Every editor that can run is mounted; choosing one only reveals it.

        The agent's tools live in the editors — the notebook registers the
        cell tools, the document its lexical ones — so an editor that is
        not mounted is an editor the agent cannot touch. On the Agent Shell,
        which opens with no editor shown, that meant an agent with a
        notebook in its toolset and no notebook to use it on.

        A surface that is not on screen is therefore hidden, not gone:
        parked absolute over the row with `visibility: hidden`, which keeps
        real dimensions for the Lumino layout to measure, rather than
        `display: none`, which would zero them. Once mounted it stays
        mounted — `everMounted` — so a sandbox hiccup cannot throw away the
        work the agent has already put into it.

        This also keeps the column stable: a surface that cannot open while
        its sandbox is replaced keeps its place, and the reader's chat does
        not widen and narrow around the interruption.
      */}
      {surfaces.map(entry => {
        const surface = entry.value;
        const shown = active?.surfaceId === surface.surfaceId;
        const mount =
          shown ||
          everMounted.current.has(surface.surfaceId) ||
          canOpenView(surface, workspace);
        if (!mount) {
          return null;
        }
        everMounted.current.add(surface.surfaceId);
        return (
          <Box
            key={surface.surfaceId}
            sx={
              shown
                ? { flex: '1 1 0', minWidth: 0, minHeight: 0 }
                : {
                    position: 'absolute',
                    inset: 0,
                    visibility: 'hidden',
                    pointerEvents: 'none',
                    zIndex: -1,
                  }
            }
          >
            <ReactorLazy
              load={surface.load}
              props={{ surfaceId: surface.surfaceId, workspace }}
              fallback={<Centered>Loading {surface.title}…</Centered>}
              errorFallback={error => (
                <Centered>
                  {surface.title} failed to load: {error.message}
                </Centered>
              )}
            />
          </Box>
        );
      })}
      {!active && waiting ? (
        <Box flex="1 1 0" minWidth={0} minHeight={0}>
          <Centered>Starting {waiting.title}…</Centered>
        </Box>
      ) : null}
    </>
  );
  const transcriptEl = (
    <>
      {/* The chat sits to the right of whatever is being worked on: the
            editor is the subject, and the conversation is about it. The rule
            goes on this side for the same reason, and only when there is
            something to its left to be separated from. */}
      <Box
        /*
              Beside an editor, with the prompt on top, the conversation is
              the narrower column: the editor is what a `top` host put the
              prompt over, and the transcript reads fine at a third of the
              width. Every other placement splits the row evenly.
            */
        flex={topPrompt && active ? '0 0 34%' : '1 1 0'}
        maxWidth={topPrompt && active ? 460 : undefined}
        minWidth={0}
        minHeight={0}
        display="flex"
        flexDirection="column"
        borderLeft={active ? '1px solid' : undefined}
        borderColor="border.default"
        // So the expired-key panel below can cover exactly this column and
        // nothing else: the notebook beside it still works.
        position="relative"
      >
        {/* The host example's own banner, when it feeds one through the
              live chat-extras channel: its diagnostics, above the transcript. */}
        {chatExtras.errorBanner ? (
          <Box
            flexShrink={0}
            px={3}
            py={2}
            fontSize={1}
            borderBottom="1px solid"
            bg={
              chatExtras.errorBanner.variant === 'warning'
                ? 'attention.subtle'
                : 'danger.subtle'
            }
            color={
              chatExtras.errorBanner.variant === 'warning'
                ? 'attention.fg'
                : 'danger.fg'
            }
            borderColor={
              chatExtras.errorBanner.variant === 'warning'
                ? 'attention.muted'
                : 'danger.muted'
            }
          >
            {chatExtras.errorBanner.message}
          </Box>
        ) : null}
        {openedThread?.said && openedThread.given === givenThread?.id ? (
          <Text
            as="p"
            role="status"
            sx={{ m: 0, px: 3, py: 2, fontSize: 1, color: 'fg.muted' }}
          >
            {openedThread.said}
          </Text>
        ) : null}
        {/* What a session action said: a swap's sentence, a clone's
            new thread, a refusal as the runtime said it — until dismissed. */}
        {actionSaid ? (
          <Box
            display="flex"
            alignItems="baseline"
            gap={2}
            px={3}
            py={2}
            fontSize={1}
            color="fg.muted"
            role="status"
            data-session-said=""
          >
            <Text sx={{ flex: 1 }}>{actionSaid}</Text>
            <Button
              size="small"
              variant="invisible"
              onClick={() => setActionSaid('')}
            >
              Dismiss
            </Button>
          </Box>
        ) : null}
        {choice ? (
          <SessionChooseDialog
            question={choice}
            onPick={id => {
              setChoice(null);
              chooseResolver.current?.(id);
              chooseResolver.current = null;
            }}
          />
        ) : null}
        <input
          ref={fileInput}
          type="file"
          hidden
          data-session-file=""
          onChange={async event => {
            const file = event.target.files?.[0];
            const text = file ? await file.text() : undefined;
            fileResolver.current?.(text);
            fileResolver.current = null;
          }}
        />
        <Box flex="1 1 auto" minHeight={0} display="flex">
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
              // The theme it wears, when the host names one (an agent's).
              themeVariant={config?.themeVariant}
              themeOverrides={config?.themeOverrides}
              colorMode={config?.colorMode}
              // The session an embed goes on with after a reload,
              // or one opened from the person's history.
              key={chatThread?.id}
              thread={chatThread}
              // What changed in the session, for what shows a part of it
              // (an agent team's app is handed its new result, unasked).
              onSessionChange={workspace.sessionChanges?.publish}
              // Its voice, when its host gives one (an agent's `voice`):
              // the microphone in the
              // composer, its answers heard.
              voice={askedVoice}
              // The header says why, beside the title, for the same reason the
              // placeholder does: a dead control with no explanation is worse
              // than an absent one.
              disabled={chatDisabled}
              // While the visitor's key is asked for, the key's indicator
              // says so (its icon glows, its tooltip has the words): no line
              // that takes room under the title and then leaves.
              disableReason={anonymousValidating ? undefined : disabledReason}
              protocol={protocol}
              /*
                The page's own tools — a host page's functions, an
                example's client tool — run by this chat when the agent is on a
                server: sent with each run and executed here when it calls
                one. An in-page agent is handed them in its protocol instead
                (above); given to both, each would run twice.
              */
              frontendTools={inPage ? undefined : pageTools}
              /*
                The model this view is on, as the chat's opening pick.

                `ChatBase` keeps the model it sends with, and opened on the
                first row of whatever catalogue it had before the server
                answered — Alibaba — while the footer, drawn from
                `activeModel`, said Claude. Told the same model, both agree
                from the first message.
            */
              initialModel={activeModel || undefined}
              /*
                Who is answering, in the words its spec uses.

                `ChatBase` falls back to "Start a conversation with the AI
                agent", which is true of every chat ever built and says
                nothing about this one. The empty state is the first thing a
                person sees and the only place the agent introduces itself.
              */
              title={presence?.name ?? member?.name ?? spec?.name ?? agentId}
              description={presence?.welcome ?? spec?.description}
              /*
                Two sizes, because it is drawn in two places.

                The header wants a mark beside a line of text; the empty state
                wants the thing a person's eye lands on first. One `brandIcon`
                served both, so a 48px icon meant for the empty state sat in
                the header at three times the height of the words next to it.
              */
              // Big enough to read as the agent's mark rather than as
              // punctuation before its name, and still short enough not to
              // set the header's height.
              brandIcon={
                presence?.face ? (
                  <PresenceFace
                    face={presence.face}
                    size={20}
                    state={presenceNow}
                  />
                ) : (
                  <BrandIcon size={20} />
                )
              }
              // What the workspace leads the title bar with: its left
              // panel's toggle, on the side the panel opens from.
              headerLeading={workspace.chatHeaderLeading}
              // An agent says what it is doing, in plain words, beside
              // its name; an agent's chat keeps its header as it is.
              headerContent={
                // Not *Ready* with no runtime: the header says why instead.
                // Then the agent's `banner` UI, above the conversation.
                (presence && !noRuntime) || chatBannerItems.length > 0 ? (
                  <>
                    {presence && !noRuntime ? (
                      <PresenceLine state={presenceNow} />
                    ) : null}
                    {chatBannerItems.length > 0 ? (
                      <ReactorSlot
                        slot={AgentSlots.chatBanner}
                        props={{ workspace }}
                      />
                    ) : null}
                  </>
                ) : undefined
              }
              emptyState={{
                // The host's choice of what is drawn (all four by default).
                show: config?.emptyState,
                // An agent's own face, at the page's size of the three:
                // the thing a person's eye lands on first.
                icon: presence?.face ? (
                  <span
                    aria-hidden
                    style={{ fontSize: FACE_LARGE, lineHeight: 1 }}
                  >
                    <FaceDrawing face={presence.face} size={FACE_LARGE} />
                  </span>
                ) : (
                  <BrandIcon size={48} />
                ),
                // `ChatEmptyState` reads its heading from here and nowhere
                // else — the `title` above reaches the header only — so
                // without this the agent introduced itself as "Start a
                // conversation".
                title: presence?.name ?? member?.name ?? spec?.name ?? agentId,
                /*
                Two levels when there is a team: the team first — its name,
                what it is for, what it can be asked — and under it the
                member being addressed, with its own description and its
                own openers. The groups match the ones the openers carry.
              */
                ...(team && member
                  ? {
                      sections: [
                        {
                          group: team.team.name,
                          icon: <TeamIcon size={48} />,
                          title: team.team.name,
                          subtitle: team.team.description,
                        },
                        {
                          group: member.name,
                          icon: <BrandIcon size={32} />,
                          title: member.name,
                          subtitle: spec?.description,
                        },
                      ],
                    }
                  : null),
              }}
              /*
                And what it can be asked. From the team rather than the
                member: the supervisor answers first, and somebody who has
                just opened the workspace does not yet know there are two
                agents behind it.
              */
              // With the prompt on top the openers are already chips under
              // it; the empty state repeating them was the same three buttons
              // twice on one screen.
              suggestions={
                topPrompt || layout || config?.suggestionLabels === false
                  ? []
                  : chatSuggestions
              }
              /*
                The title bar arrives as a plugin: the chat-header plugin
                contributes the component, this view hands it the assembled
                props through `renderHeader`. No contribution — or a host
                that set `hideHeader` — means no bar.
              */
              showHeader={headerShown}
              // The `+` and the bin in the title bar, when the host asked for
              // them; the header draws whatever `ChatBase` assembles here.
              headerButtons={{
                showNewChat: config?.headerButtons?.newChat ?? false,
                showClear: config?.headerButtons?.clear ?? false,
              }}
              renderHeader={
                HeaderComponent
                  ? headerProps => (
                      <HeaderComponent
                        workspace={workspace}
                        header={{
                          ...headerProps,
                          /* The chat's view, when the host keeps it: the
                             title bar's toggle, given to the header only —
                             the chat itself stays where the workspace
                             places it, whichever view is picked. */
                          ...(workspace.chatViewModes
                            ? {
                                chatViewMode: workspace.chatViewModes.value,
                                onChatViewModeChange:
                                  workspace.chatViewModes.onChange,
                                offeredViewModes:
                                  workspace.chatViewModes.offered,
                              }
                            : null),
                          /* Who answers, when a plugin names the agent
                             (`AgentSlots.chatHeaderTitle`): in place of the
                             face and the name drawn here. */
                          ...(chatHeaderTitleItems.length > 0
                            ? {
                                headerTitle: (
                                  <ReactorSlot
                                    slot={AgentSlots.chatHeaderTitle}
                                    props={{ workspace }}
                                  />
                                ),
                              }
                            : null),
                        }}
                      />
                    )
                  : undefined
              }
              /*
                The (i), which opens the agent's details over the transcript.
                
                Worth having here in particular: this workspace can be moved
                between four runtimes and several agents, and the details pane
                is the only place that says which one is actually answering
                and where it is running.
              */
              showInformation
              /*
                Full screen: this view, on the whole screen, editor and all.
                See `toggleFullScreen` for why it is the browser's API rather
                than a big box.
              */
              headerItems={[
                /* The title bar is a primer-addons `Toolbar`: one item each,
                   so a narrow chat moves them into its "…" menu one by one.
                   The host's own additions first, then the plugins', then the
                   chat's — so what belongs to the page reads as part of the
                   page and the chat's controls stay together at the trailing
                   edge, where a reader looks for them. The host's additions,
                   the session menu and full screen stay on the bar
                   (`pinned`); the plugins' leave first (`priority: -1`). */
                ...(workspace.chatHeaderActions
                  ? [
                      {
                        key: 'workspace-actions',
                        type: 'custom' as const,
                        pinned: true,
                        render: () => workspace.chatHeaderActions,
                      },
                    ]
                  : []),
                // The temporary key's clock.
                ...(anonymousState && !anonymousState.refused
                  ? [
                      {
                        key: 'anonymous-key-clock',
                        type: 'custom' as const,
                        render: () => (
                          <AnonymousKeyClock state={anonymousState} />
                        ),
                      },
                    ]
                  : []),
                /* The thread's menu: what the `agent.session.action`
                   registry holds and applies to this session, read when it
                   opens — nothing for a thread that is no session; with the
                   session's state words and where it comes from.
                   */
                ...(runsAgent && agentServerUrl
                  ? [
                      {
                        key: 'session-state',
                        type: 'custom' as const,
                        render: () => <SessionStateLine facts={facts} />,
                      },
                      {
                        key: 'session-actions',
                        type: 'custom' as const,
                        pinned: true,
                        render: () => (
                          <SessionActionsMenu
                            uid={threadUid || undefined}
                            describe={uid => sessionsClient.described(uid)}
                            context={sessionContext}
                            // A visit's thread before its first message: the
                            // runtime holds no session of it, and is not asked.
                            held={held}
                          />
                        ),
                      },
                    ]
                  : []),
                /* What plugins put in the title bar (`AgentSlots.chatHeader`),
                   each contribution its own item — the slot's own list, so a
                   contribution that draws nothing takes no room. */
                ...headerSlotItems(chatHeaderItems, workspace, 'items'),
                ...headerSlotItems(chatHeaderActionItems, workspace, 'action'),
                /* The right panel's toggle, trailing the bar on the side
                   its panel opens from (`chatHeaderTrailing`): pinned, as
                   the left one leads it. */
                ...(workspace.chatHeaderTrailing
                  ? [
                      {
                        key: 'right-panel-toggle',
                        type: 'custom' as const,
                        pinned: true,
                        render: () => workspace.chatHeaderTrailing,
                      },
                    ]
                  : []),
                {
                  key: 'full-screen',
                  type: 'custom' as const,
                  pinned: true,
                  render: () => (
                    <IconButton
                      icon={fullScreen ? ScreenNormalIcon : ScreenFullIcon}
                      aria-label={
                        fullScreen ? 'Exit full screen' : 'Enter full screen'
                      }
                      variant="invisible"
                      size="small"
                      onClick={() => {
                        // Whether or not it takes, the hint has been answered:
                        // they found the control, which is all it was for.
                        setHintFullScreen(false);
                        toggleFullScreen();
                      }}
                      sx={
                        hintFullScreen
                          ? {
                              /*
                              Colour and opacity, never geometry.

                              The colour is the theme's own `primary` — the
                              same brand the page around this workspace is
                              already using — because a grey icon in a row of
                              grey icons cannot be picked out however hard it
                              fades. Colour is what makes it findable; the
                              fade is what makes it look like it is asking.

                              It never fades to nothing: a control that
                              vanishes and returns reads as a rendering fault,
                              not an invitation. And nothing here moves or
                              resizes, so the header does not reflow and the
                              controls beside it stay where a reader last saw
                              them.
                            */
                              '@keyframes dla-fullscreen-hint': {
                                '0%, 100%': { opacity: 1 },
                                '50%': { opacity: 0.4 },
                              },
                              /* `&&` doubles the specificity, because Primer
                               ships Button as a CSS module and
                               `prc-Button-*` outranks a single generated
                               class — without it the keyframes register and
                               the button sits there at `animation: none`.
                               The colour needs the same treatment: an
                               invisible IconButton sets `color` itself.

                               And no `:focus` or `:hover` clause to stop it:
                               anything that matches the button while it is
                               being pointed at would cancel the pointing —
                               which is exactly how the first version of this
                               silently did nothing. It ends when the reader
                               takes the offer, or arrives without it. */
                              '&&': {
                                /*
                                The brand on the box, not on the glyph.

                                Painting the icon `palette.primary` was the
                                obvious reading and it is measurably
                                backwards: in the theme this workspace ships
                                on, `primary` is #FFC107, which sits at 1.55
                                contrast against the header — where the
                                icon's ordinary olive sits at 5.07. Recolouring
                                the stroke made the control roughly three
                                times harder to see, and at the bottom of the
                                fade it was 1.2 and simply gone.

                                A ring and a wash carry the same colour on a
                                far larger area, and they do it without asking
                                the glyph to be legible in a brand colour that
                                changes with every theme — this palette has
                                six, from a dark teal to this amber, and a
                                rule that works for one fails for another. The
                                glyph keeps the colour it can be read in.
                              */
                                bg: `color-mix(in srgb, ${palette.primary} 16%, transparent)`,
                                boxShadow: `inset 0 0 0 1.5px ${palette.primary}`,
                                animation: `dla-fullscreen-hint ${FULLSCREEN_HINT_PERIOD_MS}ms ease-in-out infinite`,
                              },
                              // A reader who asked the machine to hold still
                              // keeps the colour and loses the knocking: the
                              // control is still the findable one, it just
                              // holds still.
                              '@media (prefers-reduced-motion: reduce)': {
                                '&&': { animation: 'none' },
                              },
                            }
                          : undefined
                      }
                    />
                  ),
                },
                /* And the bar's trailing end (`AgentSlots.chatHeaderEnd`):
                   after full screen, pinned — the agent chooser. */
                ...headerSlotItems(chatHeaderEndItems, workspace, 'end'),
              ]}
              // This view owns the prompt, below, so the chat does not draw a
              // second one: two input boxes on one screen is one too many.
              showInput={false}
              onSendReady={handleSendReady}
              /*
                The notebook tools' results, drawn into the transcript — the
                chat's own machinery, switched on only while no editor is on
                screen: the hidden notebook is where the agent works, and the
                transcript is then the one place the reader can see what a
                tool did. With an editor open the change is visible where it
                happened, and the default tool row is enough.
              */
              notebookToolSurfacesId={active ? undefined : workspace.surfaceId}
              showTurnFooter={
                chatExtras.showTokenUsage ?? config?.showTokenUsage ?? true
              }
              onContextSnapshot={handleContextSnapshot}
              onLoadingChange={handleLoadingChange}
              /* Each turn's row offers what the registry places on a turn:
                 *Clone from here*, naming the turn — under the
                 person's message, for an agent's session only. */
              renderMessageFooter={
                runsAgent && agentServerUrl
                  ? (message, at) =>
                      message.role === 'user' ? (
                        <TurnActions
                          facts={facts}
                          turn={at.turn}
                          context={sessionContext}
                        />
                      ) : null
                  : undefined
              }
              onSpeakingChange={setSpeaking}
              onItemsChange={handleMessagesChange}
              onDisplayItemsChange={handleDisplayItemsChange}
              enableStreaming
            />
          )}
        </Box>
        {/* With no title bar (an agent's chat), what plugins put in it
            is still mounted, out of sight: some hold the chat's `send` there
            for their cards — *I have signed in: check again*, a surface's
            submit — and without it those cards could never send. */}
        {!headerShown && chatHeaderItems.length > 0 ? (
          <Box hidden>
            <ReactorSlot slot={AgentSlots.chatHeader} props={{ workspace }} />
          </Box>
        ) : null}
        {besideChat && !promptHidden ? prompt : null}
      </Box>
    </>
  );
  // Off when the host asked for the menu alone: the composer's suggestions
  // control carries the same openers (`suggestions` above).
  const chipsEl =
    config?.suggestionLabels !== false && chatSuggestions.length > 0 ? (
      <Box
        aria-label={chatText.suggestedPrompts}
        display="flex"
        flexWrap="wrap"
        gap={2}
        px={2}
        pb="6px"
      >
        {chatSuggestions.map(item => (
          <Box
            key={item.title}
            as="button"
            type="button"
            // The whole request, where the chip shows only its summary.
            title={item.message}
            disabled={busy || chatDisabled}
            onClick={() => void handleSend(item.message)}
            appearance="none"
            font="inherit"
            fontSize={0}
            fontWeight="semibold"
            // Room for descenders: the truncated span clips what falls
            // below its line, and at a line-height of one that is the
            // tail of every "y".
            lineHeight={1.25}
            px="10px"
            py="5px"
            width={SUGGESTION_CHIP_WIDTH}
            flex={`0 0 ${SUGGESTION_CHIP_WIDTH}px`}
            borderRadius="999px"
            border="1px solid"
            bg="canvas.subtle"
            whiteSpace="nowrap"
            sx={{
              borderColor: 'border.default',
              color: 'fg.default',
              cursor: 'pointer',
              '&:hover:not(:disabled)': {
                borderColor: 'accent.fg',
                color: 'accent.fg',
              },
              '&:disabled': { opacity: 0.5, cursor: 'default' },
            }}
          >
            {/* Fixed, with the whole request in the title: see the width. */}
            <Truncate title={item.title} maxWidth="100%" sx={{ minWidth: 0 }}>
              {item.title}
            </Truncate>
          </Box>
        ))}
      </Box>
    ) : null;
  const transientEl = transient ? (
    <Box
      flex="0 0 auto"
      px={3}
      py={2}
      borderTop="1px solid"
      borderColor="border.default"
      bg="canvas.subtle"
      fontSize={1}
      maxHeight="40%"
      overflowY="auto"
    >
      {transient}
    </Box>
  ) : null;

  return (
    <AnonymousChatProvider value={anonymousState}>
      <Box
        ref={viewRef}
        sx={{
          height: '100%',
          minHeight: 0,
          display: 'flex',
          flexDirection: 'column',
          // The positioned root the expiry panel below covers.
          position: 'relative',
          /*
          A background of its own once it is full screen, in both modes.

          The element is promoted out of whatever was painting behind it — the
          browser's top layer, or the page — and a workspace that inherited its
          canvas from an ancestor would arrive transparent over black.
        */
          ...(fullScreen ? { bg: 'canvas.default' } : null),
          // The fallback, for a host where the API was refused, or where
          // `fullScreenTopOffset` asked for the overlay outright. Covers as
          // much as the nearest transformed ancestor allows; see the note
          // above. `top` leaves room for a host's own fixed header rather than
          // `inset: 0`'s full viewport — 0 (no offset given) is the same rect
          // either way.
          ...(fullScreen && !usingFullscreenApi.current
            ? {
                position: 'fixed',
                top: fullScreenTopOffsetPx,
                right: 0,
                bottom: 0,
                left: 0,
                // Over the `height: '100%'` above, which would otherwise win
                // over `top`/`bottom` and push the bottom off the window.
                height: 'auto',
                zIndex: 1000,
              }
            : null),
        }}
      >
        {/* No box on top: the limited preview is an indicator beside the
            composer (`limited-preview`). */}
        {layout ? (
          <layout.Component
            workspace={workspace}
            editors={editorsEl}
            hasEditor={!!active}
            transcript={transcriptEl}
            prompt={promptHidden ? null : prompt}
            chips={promptHidden ? null : chipsEl}
            picker={pickerEl}
            transient={transientEl}
          />
        ) : (
          <>
            {/*
            The prompt on top, when the host asked for it: the same composer
            the bottom placement renders, first in the column so it spans the
            workspace above the editors, with the openers as chips under it.
          */}
            {topPrompt && !promptHidden ? (
              <Box
                flex="0 0 auto"
                borderBottom="1px solid"
                borderColor="border.default"
              >
                {prompt}
                {chipsEl}
              </Box>
            ) : null}
            {pickerEl}
            <Box
              flex="1 1 auto"
              minHeight={0}
              display="flex"
              // The hidden editors position themselves against this row.
              position="relative"
            >
              {editorsEl}
              {transcriptEl}
            </Box>
            {transientEl}
            {besideChat || promptHidden || topPrompt ? null : prompt}
          </>
        )}
        {/*
        Over the whole workspace, not over the conversation alone.

        On the page layout the transcript is a side panel that starts
        closed: covering the workspace — chat, editors, prompt, picker — is
        what makes the end of the trial impossible to miss.

        Absolutely positioned, so everything stays mounted underneath: a
        visitor who signs in here gets their notebook and their transcript
        back exactly as they left them, rather than a fresh workspace that
        has forgotten the question they just asked.
      */}
        {/* A hidden prompt has no place in the chat: borrowed by the
            balloon, it is mounted from here, into the balloon. */}
        {promptHidden && composerLentTo ? prompt : null}
        {keyExpired ? (
          <Box
            position="absolute"
            inset={0}
            zIndex={5}
            bg="canvas.default"
            display="flex"
            flexDirection="column"
            minHeight={0}
          >
            <AnonymousKeyExpired
              agentName={member?.name ?? spec?.name}
              // On the browser target the kernel is in this page and owes the
              // inference service nothing, so the notebook is genuinely
              // unaffected and the panel may say so.
              sandboxStillRuns={inPage}
              temporary={expiredKeyIsTemporary}
              // The trial key is spent once somebody signs in, and a session
              // left `expired` would keep this panel over a working chat.
              onSignedIn={() => useAnonymousSessionStore.getState().clear()}
            />
          </Box>
        ) : null}
      </Box>
    </AnonymousChatProvider>
  );
}

/**
 * Which editor sits beside the conversation.
 *
 * Rendered only when a plugin contributed one — a chat on its own has nothing
 * to pick between, and a control with a single option is noise.
 */
/** The agent an agent's spec names (`shopper:0.0.1`), if it names one. */
function agentToSpeakToOf(agentspec: unknown): string | undefined {
  const agent = (agentspec as { agent?: unknown } | null | undefined)?.agent;
  return typeof agent === 'string' && agent ? agent : undefined;
}

function SurfacePicker({
  surfaces,
  active,
  onChange,
  workspace,
}: {
  surfaces: ChatSurfaceContribution[];
  active: string;
  onChange: (surfaceId: string) => void;
  workspace: AgentViewProps['workspace'];
}): JSX.Element {
  const ordered = [...surfaces].sort(
    (left, right) => (left.order ?? 100) - (right.order ?? 100),
  );

  return (
    <Box
      flex="0 0 auto"
      display="flex"
      alignItems="center"
      gap={2}
      px={3}
      py={2}
      borderBottom="1px solid"
      borderColor="border.default"
    >
      <Text sx={{ fontSize: 0, color: 'fg.muted' }}>Beside the chat</Text>
      <SegmentedControl aria-label="Editor beside the chat" size="small">
        <SegmentedControl.Button
          selected={active === NO_SURFACE}
          onClick={() => onChange(NO_SURFACE)}
        >
          {/* "Chat", not "None": the conversation is the view that remains. */}
          Chat
        </SegmentedControl.Button>
        {ordered.map(surface => {
          const openable = canOpenView(surface, workspace);
          const reason = openable
            ? undefined
            : (surface.unavailableReason?.(workspace) ??
              'Not available right now');
          return (
            <SegmentedControl.Button
              key={surface.surfaceId}
              selected={active === surface.surfaceId}
              // `aria-disabled` rather than `disabled`: a disabled button is
              // not focusable, so a keyboard or screen-reader user would never
              // hear *why* the editor is unavailable. It stays focusable, the
              // title explains, and the handler declines.
              aria-disabled={!openable}
              // The native attribute rather than Primer's `Tooltip`: that
              // component requires its child to *be* the interactive element,
              // and `SegmentedControl.Button` renders a list item around its
              // button — wrapping it throws before the workspace can paint.
              title={reason ?? surface.title}
              // Primer types this as its own icon shape; a contribution may
              // bring any component, which is the point of the extension point.
              leadingIcon={surface.icon as never}
              onClick={() => {
                if (openable) {
                  onChange(surface.surfaceId);
                }
              }}
            >
              {surface.title}
            </SegmentedControl.Button>
          );
        })}
      </SegmentedControl>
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
