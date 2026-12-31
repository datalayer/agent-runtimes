/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * `@datalayer/agent-core` — the contracts, and nothing else.
 *
 * Everything the workspace can be extended with is declared here: the points
 * plugins contribute to, and the shapes they contribute. No React, no server
 * calls, no opinions about layout — a plugin depends on this and on the reactor,
 * never on the shell, so the shell can be replaced (a browser page, a JupyterLab
 * panel) without touching a single plugin.
 *
 * @module agents/core
 */

import { defineContributionPoint, defineGate } from '@datalayer/reactor';
import type { ReadonlySignal } from '@datalayer/reactor';
import type { ComponentType, ReactNode } from 'react';
/* Type only, so the core carries no runtime dependency on jupyter-react: the
   indicator's vocabulary is shared, its implementation is not. */
import type { ExecutionState } from '@datalayer/jupyter-react/kernel-indicator';
import type { ToolbarItem } from '@datalayer/primer-addons';
import type { FrontendToolDefinition } from '../../types/tools';
import type { AgentModeEffect, AgentSpec } from '../../types/agentspecs';
import type { ContextSnapshotData } from '../../types/context';
import type { AssistantCharacter } from '../../chat/assistant/characters';
import type { AssistantCharacterData } from '../../chat/assistant/formats/types';
import type { PresenceState } from '../../chat/presence/presenceStatus';
import type { ChatWords } from '../../chat/words';
import type { ChatViewMode } from '../../types/chat';
import type { SessionRow } from '../../portable/activity';
import type { SessionChangeChannel } from '../../chat/base/sessionChanges';

export {
  createSessionChangeChannel,
  SESSION_CHANGES,
  sessionChangesOfTool,
  type SessionChange,
  type SessionChangeChannel,
} from '../../chat/base/sessionChanges';

/** Lifecycle of the sandbox a workspace is attached to. */
export type SandboxState =
  'idle' | 'starting' | 'running' | 'stopping' | 'error';

/** What the workspace knows about the sandbox behind it. */
export type SandboxSnapshot = {
  state: SandboxState;
  /**
   * Why, when the state is `error`.
   *
   * Carried because `error` on its own is the least useful thing a sandbox
   * can say: the indicator drew "connected-dead" with every field unknown,
   * which tells a reader that something is wrong and nothing about what.
   * Whoever sets the state knows the reason; this is where it travels.
   */
  errorReason?: string;
  /**
   * Why there is no agent to talk to yet on a server of the host's own: it
   * is being made there, or could not be (the server's sentence). Unset once
   * the agent is there. The chat sends nothing meanwhile: a run posted
   * before its agent exists is answered 404.
   */
  agentAwaited?: string;
  variant?: string;
  kernelId?: string;
  jupyterUrl?: string;
  /**
   * The token that server wants, when it wants one.
   *
   * Carried beside the URL because the two are useless apart: a notebook
   * pointed at a tokened Jupyter server without its token is refused at the
   * first request, and the visible symptom is a cell that runs and produces
   * nothing rather than an error anybody can act on.
   */
  jupyterToken?: string;
  /**
   * Where it runs, as the sandbox plugin names it.
   *
   * Part of the snapshot rather than read from a signal, because this is the
   * path that already re-renders whoever is watching: the workspace holds the
   * snapshot in state, so a plugin asking "is there an agent here?" gets a
   * fresh answer when the target moves instead of a stale closure.
   */
  target?: string;
  /**
   * The agent-runtimes server backing this sandbox, when it is not the host's.
   *
   * A Datalayer runtime brings its own: the agent runs on the pod, not on the
   * server the workspace was opened against, so a chat addressed at
   * `workspace.serverUrl` would be talking to the wrong machine. Absent for
   * every other target, where the two are the same thing.
   */
  agentBaseUrl?: string;
};

/**
 * The agent-runtimes server a workspace's agent is on, or nothing while
 * there is none.
 *
 * On Datalayer the agent is on its runtime and nowhere else: until one is
 * assigned there is nothing to address, and the host's own server is not a
 * stand-in — on a hosted page it is the page's own origin, which answered a
 * question with a 404 while the pool had no runtime (round 9).
 * Every other target's agent is on the host's server, or on the one its
 * sandbox names.
 */
export function agentServerOf(
  sandbox: Pick<SandboxSnapshot, 'target' | 'agentBaseUrl'>,
  serverUrl: string,
): string | undefined {
  if (sandbox.target === 'datalayer') {
    return sandbox.agentBaseUrl || undefined;
  }
  return sandbox.agentBaseUrl || serverUrl;
}

/**
 * What is said while {@link agentServerOf} names no server: the runtime is
 * being assigned, or — its launch refused, the pool empty — none is, and
 * why. One sentence for the chat, the page and the computer alike.
 */
export function noRuntimeSaid(
  sandbox: Pick<SandboxSnapshot, 'state' | 'errorReason'>,
  words: Pick<ChatWords, 'noRuntime' | 'runtimeStarting'>,
): string {
  return sandbox.state === 'error'
    ? words.noRuntime(sandbox.errorReason ?? '')
    : words.runtimeStarting;
}

/**
 * What a view reads while the sandbox plugin is absent.
 *
 * Every plugin that watches the sandbox has to call `useSignalValue`
 * unconditionally — the plugin can be switched off from the sidebar, and hook
 * order cannot depend on that — so each needs something signal-shaped to read
 * instead, and that value must not be built inside `peek()`.
 *
 * `useSignalValue` is a `useSyncExternalStore`, so `peek()` *is* the snapshot
 * and React compares it by identity. A fresh object per call means the snapshot
 * never settles, and the page re-renders without bound.
 *
 * So: one frozen value, read by every caller. Typed rather than cast, because
 * the `as never` the four copies used is exactly what let the wrong shape
 * through without a word from the compiler.
 */
export const IDLE_SANDBOX_SNAPSHOT: SandboxSnapshot = Object.freeze({
  state: 'idle',
});

/** {@link IDLE_SANDBOX_SNAPSHOT}, shaped as a signal to be read like one. */
export const IDLE_SANDBOX_SNAPSHOT_SIGNAL: ReadonlySignal<SandboxSnapshot> = {
  value: IDLE_SANDBOX_SNAPSHOT,
  peek: () => IDLE_SANDBOX_SNAPSHOT,
};

/**
 * The target read while the sandbox plugin is absent.
 *
 * Typed as `undefined` rather than `string | undefined` so that
 * `service?.target ?? IDLE_SANDBOX_TARGET_SIGNAL` keeps whatever the service
 * says a target is: widening it here would quietly turn every caller's
 * `SandboxTarget` into a bare string.
 */
export const IDLE_SANDBOX_TARGET_SIGNAL: ReadonlySignal<undefined> = {
  value: undefined,
  peek: () => undefined,
};

/**
 * The id the workspace's surfaces are known by.
 *
 * One expression in one place, because three things have to agree on it: the
 * notebook that renders, the document that renders, and the frontend tools an
 * in-page agent is given to reach them. A tool addressed to a different id than
 * the surface on screen edits nothing and reports success, which is the worst
 * way for this to be wrong.
 *
 * Keyed on the *session*, never on the agent: keyed on the agent, every
 * switch would rename the surface, and a renamed surface is a new one, its
 * notebook remounted empty. The notebook belongs to the workspace; the agent
 * is only a visitor to it.
 */
export function agentSurfaceId(sessionId: string | undefined): string {
  return `agent-${sessionId || 'default'}`;
}

/**
 * What a view or a command is allowed to know about the session it runs in.
 *
 * Deliberately small: a plugin that needs more should get it from the plugin
 * that owns it (the sandbox service, the agent service), not from a context
 * object that grows to mean everything.
 */
export type AgentWorkspaceContext = {
  /** Base URL of the agent-runtimes server backing this session. */
  serverUrl: string;
  /** Agent spec bound to the session. */
  agentId: string;
  /**
   * Point the session at a different agent.
   *
   * For whichever plugin offers the choice. Everything that matters — the
   * chat's endpoint, the sandbox connection, the notebook's id — reads
   * `agentId` from here, so a switch that does not reach this context is a
   * switch that did not happen.
   */
  setAgentId: (agentId: string) => void;
  /** Conversation being continued, when there is one. */
  conversationId?: string;
  /**
   * The thread the chat last sent on, once it has sent: an agent's
   * thread is its session on the runtime, so what reads a running session —
   * the Rules card's *This session* — reads it here. Without it a
   * workspace whose host named no conversation never knew its session, and
   * the card said *Start a conversation* after one had started.
   */
  thread?: string;
  /** For the chat to say which thread it sends on. */
  setThread?: (thread: string) => void;
  /**
   * The id the notebook and the document on screen are addressed by.
   *
   * Fixed for the life of the workspace, so it survives an agent switch — see
   * `agentSurfaceId`. Read this rather than deriving one, or the tools an agent
   * is handed will address a surface nobody is looking at.
   */
  surfaceId: string;
  /** Active model id, as an agentspecs catalog id. */
  model?: string;
  /** The sandbox, as last reported. */
  sandbox: SandboxSnapshot;
  /**
   * For whichever plugin owns the sandbox to keep the workspace informed.
   *
   * The shell does not know which plugin that is — it just needs the value,
   * because `canOpen` gates are asked about the live workspace and a stale
   * snapshot would grey out a notebook that has a perfectly good kernel.
   */
  setSandbox: (sandbox: SandboxSnapshot) => void;
  /** Which view is on screen. */
  activeViewType: string;
  /** Put another view on screen. */
  setActiveViewType: (viewType: string) => void;
  /** Prompts typed by whoever renders the prompt, for whichever view answers. */
  prompts: PromptChannel;
  /**
   * What changed in the session, as the chat that follows it says it
   * (`members`, `requests`, `board`): heard by whatever shows a part of the
   * session, which reads it again once when it changed and never on a
   * timer. The workspace's own; a context a host builds by hand may leave
   * it out, and nothing is then told.
   */
  sessionChanges?: SessionChangeChannel;
  /**
   * Run what a person typed: a slash command when it is one, the prompt
   * channel otherwise.
   *
   * The prompt is not the shell's — the chat plugin renders it — but
   * dispatch still belongs to the workspace, which is the only thing that can
   * see every command every plugin contributed. A plugin rendering a prompt
   * calls this and shows whatever comes back.
   */
  submit: (message: string) => Promise<SubmitOutcome>;
  /** What the active view is doing, as it last reported. */
  viewControls: ViewControls;
  /** For a view to report itself. Pass `null` on unmount. */
  setViewControls: (controls: ViewControls | null) => void;
  /**
   * Whatever the host wants in the chat's title bar.
   *
   * The plugin road to the same place is `AgentSlots.chatHeader`, and it is the
   * better one for anything that belongs to a capability. This is for the host
   * that is embedding the workspace and has one button to add — a page that
   * mounts `AgentWorkspace` should not have to write a plugin to put an icon
   * next to the agent's name.
   *
   * Rendered before the chat's own controls, so the host's additions read as
   * part of the page and the chat's stay together at the trailing edge.
   */
  chatHeaderActions?: ReactNode;
  /**
   * What leads the chat's title bar, before the agent's face and name: the
   * shell's own, the toggle of the workspace's left panel
   * (`AgentSlots.leftPanel`), on the side the panel opens from.
   */
  chatHeaderLeading?: ReactNode;
  /**
   * What trails the chat's title bar, after its controls: the toggle of the
   * workspace's right panel (`AgentSlots.rightPanel`), on the side the panel
   * opens from.
   */
  chatHeaderTrailing?: ReactNode;
  /**
   * The chat's view, as the host keeps it: the chat's title bar offers the
   * views with its view-mode toggle (`ChatViewModeToggle`). Unsaid, the
   * title bar offers none.
   */
  chatViewModes?: AgentChatViewModes;
};

/** The chat's view in a workspace whose host keeps it (`chatViewModes`). */
export type AgentChatViewModes = {
  /** The view the chat is in. */
  value: ChatViewMode;
  /** The person picked another view. */
  onChange: (mode: ChatViewMode) => void;
  /** The views offered, in the toggle's order; all of them when unsaid. */
  offered?: readonly ChatViewMode[];
};

/**
 * How a prompt typed in the shell reaches whatever should answer it.
 *
 * The prompt belongs to the shell and the answer belongs to a view, so
 * something has to carry a message across without the shell knowing which
 * plugin is listening. A channel does that in both directions: the shell
 * publishes, a mounted view subscribes, and neither imports the other.
 */
export type PromptChannel = {
  /**
   * Publish a prompt. Returns whether it will be answered: `false` only when
   * nothing is listening and nothing is coming — a view that has not mounted
   * yet holds the message instead (see {@link createPromptChannel}).
   */
  submit: (message: string) => boolean;
  /** Listen for prompts. Returns an unsubscribe. */
  subscribe: (listener: (message: string) => void) => () => void;
};

/**
 * Create a prompt channel. The shell owns one per workspace.
 *
 * The shell's composer is on screen before the view that answers it: the
 * editor and its sandbox are megabytes and take a moment, and the prompt is
 * ready to type into immediately. A message sent in that moment is held and
 * handed to the first view that subscribes, in the order it was sent.
 */
export function createPromptChannel(): PromptChannel {
  const listeners = new Set<(message: string) => void>();
  /** Said before anything was listening, waiting for the first view. */
  const waiting: string[] = [];
  return {
    submit(message: string) {
      if (listeners.size === 0) {
        waiting.push(message);
        // Heard, as far as the sender is concerned: it is going to be
        // answered, so the composer clears and no failure is reported.
        return true;
      }
      for (const listener of [...listeners]) {
        listener(message);
      }
      return true;
    },
    subscribe(listener) {
      listeners.add(listener);
      if (waiting.length > 0) {
        const held = waiting.splice(0, waiting.length);
        /*
         * Next tick, not now: `subscribe` is called from an effect as the
         * view mounts, and a listener that started answering inside it would
         * be setting state on a component in the middle of mounting.
         */
        queueMicrotask(() => {
          for (const message of held) {
            listener(message);
          }
        });
      }
      return () => {
        listeners.delete(listener);
      };
    },
  };
}

/**
 * What the active view tells the shell about itself.
 *
 * The prompt lives in the shell but the work happens in a view, so the spinner
 * and the stop button would otherwise be in the wrong place: a chat streaming a
 * reply, a notebook running a cell and a sandbox starting up all need the same
 * two facts said the same way.
 */
export type ViewControls = {
  /** Whether the view is working on something. */
  busy?: boolean;
  /** How to stop it, when it can be stopped. */
  stop?: () => void;
  /** Start the view's work over — the chat resets its conversation. */
  newChat?: () => void;
  /**
   * Say something as the reader: the chat sends it as the next turn.
   *
   * For whatever speaks on the reader's behalf — a form pressed on a
   * rendered surface, whose values the agent should answer. The chat had
   * this control from the start and kept it to itself; a host with a
   * message had no way in.
   *
   * `forwardedProps` go with the run as AG-UI's: an agent's page says
   * there what it did besides the message (`agent`). Answers why
   * the message cannot go, when it cannot.
   */
  send?: (
    message: string,
    forwardedProps?: Record<string, unknown>,
  ) => string | void;
};

/** Props every view receives. */
export type AgentViewProps = {
  viewType: string;
  workspace: AgentWorkspaceContext;
};

/** A view the workspace may open. */
export type ViewTypeContribution = {
  /** Stable id: 'chat' | 'notebook' | 'document' | 'sandbox' | 'a2ui'. */
  viewType: string;
  title: string;
  /** Drawn beside the title in the switcher. Any component: an octicon,
   *  a Datalayer icon, or something a plugin brings itself. */
  icon?: ComponentType<any>;
  /** Ordering in the view switcher. Lower is earlier. */
  order?: number;
  /**
   * Whether the view can be opened right now, judged against the live
   * workspace. A notebook says "only with a running sandbox"; the reactor
   * holds no opinion about it, and neither does the switcher.
   */
  canOpen?: (workspace: AgentWorkspaceContext) => boolean;
  /**
   * Why it cannot be opened, for a disabled tab's tooltip. A tab that is
   * greyed out with no explanation is worse than no tab.
   */
  unavailableReason?: (workspace: AgentWorkspaceContext) => string;
  /**
   * Lazy module. Non-negotiable: the document view pulls
   * `@datalayer/docs` and its Lumino side effects, and must not be
   * in the shell's bundle until someone opens it.
   */
  load: () => Promise<{ default: ComponentType<AgentViewProps> }>;
};

/**
 * What running a typed message did.
 *
 * `handled` distinguishes the two silences: a command that ran and printed
 * nothing, and a prompt nobody was listening for. Only the second is worth
 * telling the person about.
 */
export type SubmitOutcome = {
  /** Whether anything took the message — a command, or a listening view. */
  handled: boolean;
  /** The command's name, when it was one. */
  command?: string;
  /** What the command returned, for the caller to render. */
  result?: CommandResult;
  /** Why it was not handled, in the person's terms. */
  reason?: string;
};

/** What a command run produces. */
export type CommandResult = {
  /** Rendered by the shell as a transient panel. */
  content?: unknown;
  /** Sent to the agent as if the user had typed it. */
  prompt?: string;
};

/** One argument of a command, for completion in either front-end. */
export type CommandArgSpec = {
  name: string;
  description?: string;
  required?: boolean;
  choices?:
    readonly string[] | (() => readonly string[] | Promise<readonly string[]>);
};

/** What a command is given when it runs. */
export type AgentCommandContext = {
  workspace: AgentWorkspaceContext;
  /** The raw text after the command name. */
  argv: string;
};

/**
 * A slash command. Mirrored one-for-one by `SlashCommandSpec` in Python, so a
 * command is described the same way in the terminal and here even when the two
 * implementations differ — a Rich panel there, a React panel here.
 */
export type CommandContribution = {
  name: string;
  aliases?: readonly string[];
  description: string;
  /** Grouping in `/help`. */
  group?: string;
  /**
   * A keystroke that runs it, written once for every platform.
   *
   * `'Mod+Alt+G'` is ⌘⌥G on a Mac and Ctrl+Alt+G elsewhere. Optional, and most
   * commands have none: a slash command is reached by typing its name, and a
   * shortcut is worth spending only on the few things somebody does often.
   *
   * Bound by whichever surface owns the keyboard — the command palette, when
   * it is mounted. The Python side has no equivalent because a terminal has no
   * keystrokes to give away.
   */
  keybinding?: string;
  args?: readonly CommandArgSpec[];
  /**
   * Listed in the composer's `/` menu, as an agent's commands are.
   * Most commands are not: the menu is for what a person sends,
   * the palette and `/help` for the rest.
   */
  composer?: boolean;
  run: (ctx: AgentCommandContext) => Promise<CommandResult | void>;
};

/**
 * What goes with every run besides the message, as AG-UI's `forwardedProps`:
 * an agent's modes say there which option the person is in. Read when a message is sent, so it says what is true then; what a
 * page says with its own message (its action, its files) is merged over it,
 * the `agent` part key by key.
 */
export type RunPropsContribution = {
  id: string;
  props: () => Record<string, unknown>;
};

/** A candidate offered by an `@` namespace. */
export type MentionCandidate = {
  id: string;
  label: string;
  description?: string;
  emoji?: string;
};

/** What a resolved mention adds to the turn. */
export type MentionBinding = {
  /** Text substituted into the prompt. */
  text: string;
  /** Anything the shell should attach to the turn (a delegate, context). */
  payload?: unknown;
};

/** An `@` namespace: `@agent` first, `@file` and `@cell` later. */
export type MentionContribution = {
  namespace: string;
  trigger?: string;
  list: (
    workspace: AgentWorkspaceContext,
    query: string,
  ) => Promise<readonly MentionCandidate[]>;
  resolve: (
    workspace: AgentWorkspaceContext,
    id: string,
  ) => Promise<MentionBinding>;
};

/**
 * An editor the chat can host beside the conversation.
 *
 * A notebook and a document are not alternatives *to* the chat — they are what
 * the conversation is about, and a person reading a reply wants the cell it
 * just changed in view, not one tab away. So they are contributed to the chat
 * rather than to the workspace, and the chat decides where they sit.
 *
 * The shape is deliberately close to `ViewTypeContribution`: the same gating,
 * the same lazy `load`, so a plugin author who has written one has written the
 * other.
 */
export type ChatSurfaceContribution = {
  /** Stable id: 'notebook' | 'document'. */
  surfaceId: string;
  title: string;
  icon?: ComponentType<any>;
  /** Ordering in the chat's surface picker. Lower is earlier. */
  order?: number;
  /** Whether it can be opened right now, judged against the live workspace. */
  canOpen?: (workspace: AgentWorkspaceContext) => boolean;
  /** Why it cannot be, for the disabled control's tooltip. */
  unavailableReason?: (workspace: AgentWorkspaceContext) => string;
  /** Lazy module, for the same reason views are lazy. */
  load: () => Promise<{ default: ComponentType<ChatSurfaceProps> }>;
};

/** Props a chat surface receives. */
export type ChatSurfaceProps = {
  surfaceId: string;
  workspace: AgentWorkspaceContext;
};

/** Views the workspace may open. */
export const AgentViewType =
  defineContributionPoint<ViewTypeContribution>('agent.viewType');

/** Editors the chat hosts beside the conversation. */
/**
 * Editors the shell hosts beside the conversation.
 *
 * Owned by the shell plugin, not the chat: which editors exist is a fact
 * about the workspace, and the segmented control that offers them shows
 * nothing at all until a plugin contributes one. The chat renders the chosen
 * editor's column, but the choice is the shell's.
 */
export const AgentEditorView =
  defineContributionPoint<ChatSurfaceContribution>('agent.chat.surface');

/** The shape an editor contributes — one view in the shell's editor point. */
export type EditorViewContribution = ChatSurfaceContribution;

/**
 * Frontend tools the chat hands its agent.
 *
 * Opened by the chat plugin, filled by whoever owns a capability: the
 * notebook contributes its cell tools, the document its lexical ones, and a
 * host plugin can add its own. The factory runs against the live workspace,
 * so a tool addressed by `surfaceId` binds to the session on screen.
 */
export type FrontendToolContribution = {
  /** Stable id, for the registry and the graph. */
  id: string;
  /** Build the tools for this workspace. Called on mount and agent switch. */
  tools: (workspace: AgentWorkspaceContext) => FrontendToolDefinition[];
  /**
   * Whether these tools stay in the chat view — the conversation alone, no
   * editor on screen. Off by default: the chat view withholds tools that
   * change a notebook or a document the reader cannot see. A contribution
   * whose tools touch no editor — a deck the agent makes, say — says so here.
   */
  chatView?: boolean;
};

export const AgentFrontendTool =
  defineContributionPoint<FrontendToolContribution>('agent.frontendTool');

/**
 * The composer — the input prompt — arriving as a plugin.
 *
 * The chat view *assembles* everything the composer needs (the draft, the
 * send handler, the menus' data, the placement) and hands it over; the
 * plugin owns the component that renders it. Split this way round because
 * the wiring is the chat's knowledge and the surface is the plugin's: a
 * host can replace the composer's face without re-deriving a single query,
 * and unticking the input-prompt plugin removes the composer the way
 * unticking the notebook removes the editor.
 */
export type AgentChatComposerProps = {
  workspace: AgentWorkspaceContext;
  /** The standard composer's props, fully assembled by the chat view. */
  composer: import('../../chat/prompt/InputPrompt').InputPromptProps;
  /**
   * The composer stands elsewhere for now (`composer.container`: the
   * floating assistant's balloon): what the chat says in its place, and the
   * way to bring it back. Nothing is said in place of a composer that
   * floated over the page (`inPlace` false): it left no gap.
   */
  lent?: {
    says: string;
    back: string;
    onBack: () => void;
    inPlace: boolean;
  };
};

export type ChatComposerContribution = {
  /** Stable id, for the registry and the graph. */
  id: string;
  Component: ComponentType<AgentChatComposerProps>;
};

export const AgentChatComposer =
  defineContributionPoint<ChatComposerContribution>('agent.chat.composer');

/**
 * The chat's title bar, arriving as a plugin.
 *
 * Same shape as the composer point: the chat assembles the header's full
 * props — title, kernel indicator, runtime status, the actions row — and the
 * plugin renders them, by default with the standard `ChatBaseHeader`. No
 * contribution, no title bar.
 */
export type AgentChatHeaderProps = {
  workspace: AgentWorkspaceContext;
  /** The standard header's props, fully assembled by the chat. */
  header: import('../../chat/header/ChatHeaderBase').ChatBaseHeaderProps;
};

export type ChatHeaderContribution = {
  /** Stable id, for the registry and the graph. */
  id: string;
  Component: ComponentType<AgentChatHeaderProps>;
};

export const AgentChatHeader =
  defineContributionPoint<ChatHeaderContribution>('agent.chat.header');

/**
 * A session of an agent, as the runtime's session API describes it
 * (`GET /api/v1/agents/{agent_uid}/sessions/{session_uid}`) and as the platform lists it: one
 * shape, `SessionRow` (`portable/activity`), read through `sessionRowOf` —
 * what a thread's menu entry reads to say whether it applies, and what the
 * thread's header says of the session (its state, where it comes from).
 */
export type SessionFacts = SessionRow;

/** What a menu entry may do when run: the session API, and the page's ways. */
export type SessionActionContext = {
  /** The runtime's session API for this agent (`agentSessionsClient`). */
  client: import('../../portable/sessions').AgentSessionsClient;
  /** Open another session as a thread, when the page can. */
  openThread?: (uid: string) => void;
  /** Hand the person a file to save, when the page can. */
  download?: (name: string, text: string, mediaType: string) => void;
  /**
   * Ask the person to pick one of several — an agent to switch to — and
   * say what the pick does; `undefined` when they decline. A page with no
   * picker leaves it out, and the entry says so.
   */
  choose?: (question: {
    title: string;
    options: { id: string; label: string; description?: string }[];
    /** What the pick does, shown before it is sent. */
    says?: (id: string) => Promise<string>;
  }) => Promise<string | undefined>;
  /**
   * Ask the person for a file — a session file to import — and give its
   * text; `undefined` when they decline. A page with no picker leaves it
   * out, and the entry says so.
   */
  pickFile?: (accept: string) => Promise<string | undefined>;
  /** Say a sentence to the person: a refusal, what was done. */
  say: (sentence: string) => void;
  /** The turn a *Clone from here* was pressed on, when it was; else the last. */
  atTurn?: number;
  /**
   * Show the person a panel of the session — its Rules — over the
   * thread: a title and what is drawn in it. The thread's menu shows it in a
   * dialog of its own when the host gives no other way.
   */
  show?: (panel: SessionPanel) => void;
};

/** A panel an entry shows over the thread (`SessionActionContext.show`). */
export type SessionPanel = {
  title: string;
  /** What the panel draws, rendered while it is open. */
  render: () => import('react').ReactNode;
};

/** Where an entry is offered: the thread's `⋯` menu, each turn's row, or both. */
export type SessionActionPlacement = 'thread' | 'turn' | 'both';

/**
 * A menu entry on a thread (the thread's `⋯`): *Switch agent…*, *Clone from
 * here*, *Export*, *Resume* are the chat plugin's; a host adds its own
 * (*Open in the Studio*) by contributing here. `when` hides an entry that
 * does not apply to the session as it stands — no *Resume* on an open
 * thread, no *Switch agent* while a turn runs.
 */
export type SessionActionContribution = {
  /** Stable id, for the registry and the graph. */
  id: string;
  label: string;
  /** Whether the entry applies to this session now. */
  when: (session: SessionFacts) => boolean;
  run: (
    session: SessionFacts,
    context: SessionActionContext,
  ) => Promise<void> | void;
  /** Drawn in this order, lowest first. */
  order?: number;
  /** Set apart from what precedes it. */
  divider?: boolean;
  /** Where it is offered; the thread's menu when unsaid. */
  placement?: SessionActionPlacement;
};

export const AgentSessionAction =
  defineContributionPoint<SessionActionContribution>('agent.session.action');

/** The entries that apply to a session now, for one placement, in their order. */
export function sessionActionsFor(
  entries: readonly { value: SessionActionContribution }[],
  session: SessionFacts | undefined,
  placement: 'thread' | 'turn' = 'thread',
): SessionActionContribution[] {
  if (!session) {
    return [];
  }
  return entries
    .map(entry => entry.value)
    .filter(entry => {
      const offered = entry.placement ?? 'thread';
      return offered === 'both' || offered === placement;
    })
    .filter(entry => {
      try {
        return entry.when(session);
      } catch {
        return false;
      }
    })
    .sort((a, b) => (a.order ?? 100) - (b.order ?? 100));
}

/**
 * The agent a capacity plugin wants the workspace to run.
 *
 * A capacity plugin — codemode, hooks, guardrails — is a statement about
 * *which agent* answers and *how it is created*: an agentspec id and the
 * create-payload details the server needs. Contributed here rather than
 * configured on the agents plugin, so mounting the capacity is the whole
 * gesture: the agents plugin reads the first blueprint when its Local
 * target creates the agent, and a workspace with no blueprint behaves as
 * before. The workspace's `agentId` still names the instance; the blueprint
 * says what that instance is made from.
 */
export type AgentBlueprintContribution = {
  /** Stable id, for the registry and the graph. */
  id: string;
  /** The agentspec the agent is created from. */
  specId?: string;
  /** Extra fields merged into the server's create-agent payload. */
  createPayload?: Record<string, unknown>;
  /**
   * What the agent is told on top of its spec's system prompt — an
   * agent's instructions — when the page turns it, as a runtime
   * appends them.
   */
  instructions?: string;
  /** The model it runs on in the page, in place of its spec's. */
  model?: string;
  /**
   * What the modes chosen in the composer (`forwardedProps.agent.modes`)
   * tell a run turned in the page, and the model it runs on — as the
   * runtime's session API applies them. Unsaid for an agent with no modes.
   */
  modeEffect?: (
    chosen: Record<string, string>,
    profile?: string,
  ) => AgentModeEffect;
};

export const AgentBlueprint =
  defineContributionPoint<AgentBlueprintContribution>('agent.blueprint');

/** One conversation opener a plugin offers on the empty chat. */
export type ChatSuggestionItem = {
  /** The chip's words. */
  text: string;
  /** What is submitted; the chip's words when absent. */
  message?: string;
  emoji?: string;
  /**
   * The heading it is offered under: openers of one group together, under
   * its name, those without one first — an agent's starter's category.
   */
  group?: string;
  /** What it does, in a line: with it or an icon, the empty chat offers a larger choice than a chip. */
  description?: string;
  /** Its icon, an octicon. */
  Icon?: ComponentType<{ size?: number }>;
};

/**
 * Conversation openers, contributed ahead of the spec's own.
 *
 * A capacity plugin knows what its agent is worth asking; when anything is
 * contributed here the chat shows it instead of the spec's generic list.
 */
export type ChatSuggestionContribution = {
  /** Stable id, for the registry and the graph. */
  id: string;
  suggestions: ChatSuggestionItem[];
  /** The same in the language the chat speaks, read in place of `suggestions` when given. */
  suggestionsIn?: (language: string) => ChatSuggestionItem[];
};

export const AgentChatSuggestion =
  defineContributionPoint<ChatSuggestionContribution>('agent.chat.suggestion');

/**
 * A character the floating assistant may show: a drawing — one
 * of Datalayer's own or a plugin's — or a character read from a file
 * a person holds the rights to. The catalogue of characters is what
 * the enabled plugins contribute here, and nothing else; an agent
 * names one by id (`interface.avatar`).
 */
export type AssistantCharacterContribution = {
  /** Stable id, what an agent names. */
  id: string;
  character: AssistantCharacter | AssistantCharacterData;
};

export const AgentAssistantCharacter =
  defineContributionPoint<AssistantCharacterContribution>(
    'agent.assistant.character',
  );

/**
 * An entry of the floating assistant's own menu (right-click, Shift+F10, a
 * long press): a plugin's, beside what the assistant offers itself. Its
 * `group` is the heading it is listed under; `checked` makes it one of a
 * choice.
 */
export type AssistantMenuContribution = {
  /** Stable id, for the registry and the graph. */
  id: string;
  label: string;
  description?: string;
  onSelect: () => void;
  checked?: boolean;
  disabled?: boolean;
  group?: string;
};

export const AgentAssistantMenu =
  defineContributionPoint<AssistantMenuContribution>('agent.assistant.menu');

// A block the Canvas may place, in a module of its own so that
// the palette is read without the rest of the contracts.
export { AgentCanvasBlock, type CanvasBlockContribution } from './canvasBlocks';

// A part of an agent the Canvas may place, beside the blocks.
export {
  AgentCanvasPart,
  type CanvasPartContribution,
  type CanvasPartKind,
} from './canvasParts';

// A component an agent adds to the catalog it is drawn with: the components its developer wrote, for its workspace alone.
export {
  AgentA2uiComponent,
  type A2uiComponentContribution,
} from './a2uiComponents';

// Where the files of an agent's folder are served: said
// by the page side its package carries.
export { AgentAgentFiles, type AgentFilesContribution } from './agentFiles';

/**
 * The per-example chat extras a host feeds the Agent's conversation live.
 *
 * An example that keeps its bespoke panels around a `AgentEmbed` still has
 * things to say to the chat *column* — an error banner it computes from its
 * own state, the codemode toggle and the MCP/codemode status the footer
 * shows. These change over the life of the page, so the contribution carries
 * a **signal** rather than a value: the example updates `.value`, and the
 * chat view re-renders through `useSignalValue`. `createChatExtrasPlugin`
 * builds the plugin and hands back the setter.
 */
export type AgentChatExtrasValue = {
  /** A banner drawn above the transcript — the example's own diagnostics. */
  errorBanner?: { message: string; variant: 'danger' | 'warning' };
  /** Whether the codemode toggle in the footer reads as on. */
  codemodeEnabled?: boolean;
  /** Called when the reader flips the codemode toggle. */
  onToggleCodemode?: (enabled: boolean) => void | Promise<void>;
  /** Live MCP toolset status for the footer indicator. */
  mcpStatusData?: import('../../types/mcp').McpToolsetsStatusResponse | null;
  /** Live codemode status for the footer indicator. */
  codemodeStatusData?: import('../../types/stream').CodemodeStatusData | null;
  /**
   * Extra frontend tools the agent may call, from the host example.
   *
   * Folded into the Agent's frontend-tool set alongside the notebook and
   * document tools (first name wins). For an example whose demo is a bespoke
   * client tool — A2UI Jupyter Output's `run_jupyter_output_demo`.
   */
  frontendTools?: FrontendToolDefinition[];
  /**
   * The ids of the `AgentTools` bundles (Reactor's) the chat hands its agent
   * wherever it runs — on a runtime too, where the plugins' bundles are not
   * otherwise given — each tool running its command on this workspace's
   * reactor: the host page's (`host`), which an embedded
   * agent calls as `host_<name>`.
   */
  agentToolBundles?: string[];
  /**
   * The tools an embedded agent offers, as its owner decided on the
   * server (`@datalayer/reactor/embed`): the chat hands its agent, and
   * registers through WebMCP, only what the policy lists. Left out, every
   * tool is offered as it says itself.
   */
  toolPolicy?: import('@datalayer/reactor/embed').EmbedToolPolicy;
  /**
   * Take the composer off the screen, live.
   *
   * The chat plugin's `hidePrompt` is configuration — set once when the
   * reactor is built. This is the same switch as a signal, for a host whose
   * page changes what owns the typing while the workspace is running: a
   * landing page that swaps the prompt for a connection panel when the
   * visitor chooses to bring their own agent, without rebuilding the reactor
   * and losing the notebook the visitor was just working in.
   */
  hidePrompt?: boolean;
  /**
   * What the composer's paper clip takes: an agent's own
   * (`interface.uploads`), contributed by its composer plugin; `null` when it
   * takes none there (its page asks for its files). The default kinds
   * (`DEFAULT_UPLOADS`) unless said.
   */
  uploads?: import('../../types/agentspecs').AgentUploadsSpec | null;
  /**
   * Whether the composer draws its usage band — context, session, turn.
   * True unless a host says otherwise: a public page turns the counters off,
   * because they answer questions a visitor is not asking.
   */
  showTokenUsage?: boolean;
  /**
   * Openers the host has taken off its page, by their words.
   *
   * A team's spec offers the requests its members answer; a page that
   * mounts the team without one member's tools — a landing page with no
   * decks plugin — would otherwise offer a chip that leads nowhere. Matched
   * on the chip's text, which is how the chat tells openers apart already.
   */
  hiddenOpeners?: string[];
  /**
   * Every opener off, however many there are.
   *
   * `hiddenOpeners` takes a page's exceptions by name; this is the page that
   * wants none of them — a landing page whose composer has moved under a
   * conversation that has started, where a row of openers over it would be
   * offering a first question to somebody who has already asked one.
   */
  hideOpeners?: boolean;
  /**
   * Openers in place of the contributed ones, live: what an agent
   * offers with the profile picked in its composer — the empty
   * chat offers these, and changes them when the profile changes, without
   * rebuilding the reactor. `hiddenOpeners` still applies.
   */
  openers?: ChatSuggestionItem[];
  /**
   * Told what the agent has used, each time the chat learns it.
   *
   * The composer's usage band is for a reader who wants the numbers in the
   * chat. A host that draws its own — a landing page counting what a
   * question cost under the notebook it was asked in — needs the same
   * snapshot outside the chat, without turning the band back on. Called with
   * every snapshot the chat receives, `undefined` included.
   */
  onUsage?: (snapshot: ContextSnapshotData | undefined) => void;
  /**
   * What the person types goes somewhere else than the agent, live.
   *
   * While set, the composer's placeholder is `says` and sending hands the
   * words to `send`, never to the model or the runtime: a person talking with
   * a company themselves in a Direct Conversation, their
   * own words sent as theirs. A refusal `send` throws is said under the
   * composer and the words stay where they were typed. Unset, the composer
   * talks to the agent again.
   */
  sendInstead?: {
    /** Where the words go, in the person's words, in place of the placeholder. */
    says: string;
    send: (text: string) => Promise<void>;
  };
};

/**
 * The words sent where the extras say instead of to the agent
 * (`sendInstead`): `null` when they go to the agent as usual; else whether
 * they were taken, and the refusal in a sentence when they were not.
 */
export async function sendInstead(
  extras: Pick<AgentChatExtrasValue, 'sendInstead'>,
  message: string,
): Promise<{ sent: true } | { sent: false; refused: string } | null> {
  if (!extras.sendInstead) {
    return null;
  }
  try {
    await extras.sendInstead.send(message);
    return { sent: true };
  } catch (error) {
    return {
      sent: false,
      refused: error instanceof Error ? error.message : String(error),
    };
  }
}

/**
 * Two contributions' extras as one: a later one wins a key both set, but
 * the frontend tools add up, each name once and the first kept — a header
 * UI's tool beside a host example's, neither silencing the other.
 */
export function mergeChatExtras(
  merged: AgentChatExtrasValue,
  next: AgentChatExtrasValue,
): AgentChatExtrasValue {
  const tools = [...(merged.frontendTools ?? [])];
  for (const tool of next.frontendTools ?? []) {
    if (!tools.some(taken => taken.name === tool.name)) {
      tools.push(tool);
    }
  }
  return {
    ...merged,
    ...next,
    ...(tools.length > 0 ? { frontendTools: tools } : {}),
  };
}

export type ChatExtrasContribution = {
  /** Stable id, for the registry and the graph. */
  id: string;
  /** The live extras. Updated by the example; read by the chat view. */
  extras: ReadonlySignal<AgentChatExtrasValue>;
};

export const AgentChatExtras =
  defineContributionPoint<ChatExtrasContribution>('agent.chat.extras');

/**
 * What the notebook already holds when the workspace opens.
 *
 * The notebook plugin ships one opening cell with a result in it, so a visitor
 * never meets a blank editor. A host whose argument needs more — a landing
 * page showing several cells and an output in the first viewport — contributes
 * its own here, and the notebook view opens on that instead. First
 * contribution wins.
 *
 * `notebook` is a factory rather than a document: `EphemeralNotebook` keeps
 * the object it is first given and edits it in place, so a shared literal
 * would be a shared notebook. `prime` is the code the view runs on the sandbox
 * as soon as one is ready, so the kernel agrees with the cells on screen —
 * without it a variable the cells show is undefined the first time anyone
 * uses it. Left unset, the code cells' own source is run, top to bottom.
 */
export type OpeningNotebookContribution = {
  /** Stable id, for the registry and the graph. */
  id: string;
  /** The document to open on, built fresh per mount. */
  notebook: () => import('@jupyterlab/nbformat').INotebookContent;
  /** Code to run on the sandbox so it matches the cells; defaults to them. */
  prime?: string;
};

export const AgentOpeningNotebook =
  defineContributionPoint<OpeningNotebookContribution>(
    'agent.notebook.opening',
  );

/**
 * What the document editor holds when it opens.
 *
 * The document's twin of {@link AgentOpeningNotebook}: a host that wants the
 * editor to open on something — a heading, a paragraph, a cell that has
 * already run — contributes it here, as a serialised Lexical editor state
 * built fresh per mount. Nothing contributed means the document plugin's own
 * opening document, which is a short one of exactly that shape.
 */
export type OpeningDocumentContribution = {
  /** Stable id, for the registry and the graph. */
  id: string;
  /** The editor state to open on, built fresh per mount. */
  document: () => import('lexical').SerializedEditorState;
  /**
   * Whether the document takes the caret when it mounts. Defaults to `true`.
   *
   * A host that also asks the *chat's* composer to focus on mount (see
   * `AgentPresetOptions.autoFocusPrompt`) should set this to `false`: the
   * chat's own autofocus runs the moment its composer paints, but the
   * document waits on a sandbox and a kernel to start first, so its autofocus
   * would move the caret to the document a beat after the composer claimed
   * it.
   */
  autoFocus?: boolean;
};

export const AgentOpeningDocument =
  defineContributionPoint<OpeningDocumentContribution>(
    'agent.document.opening',
  );

/**
 * Whether there is anything to chat with.
 *
 * A gate rather than an extension point of its own: `defineGate` is the
 * reactor's primitive for exactly this — one plugin asking the others whether
 * something may happen, and being told why not in words it can show. The chat
 * asks; the sandbox plugin answers, because only some of the places code runs
 * bring an agent with them. Neither imports the other.
 *
 * Nothing answering means allowed, so a workspace with no sandbox plugin has a
 * working chat.
 */
export const AgentGate = defineGate<AgentWorkspaceContext>('agent.available');

/**
 * What an editor hands a toolbar contributor.
 *
 * The workspace, so an item can submit a prompt or switch views, and the id of
 * the editor instance, so an item that reports on *this* editor — a kernel
 * light, a dirty marker — can find it. Deliberately not the editor's adapter:
 * a toolbar item that could reach inside the editor would couple every
 * contributor to the editor's internals, and the point of the split is that
 * they do not know each other.
 */
export type EditorToolbarContext = {
  workspace: AgentWorkspaceContext;
  /** The id of the editor this toolbar belongs to. */
  editorId: string;
};

/**
 * The toolbar of an editor, provided by a plugin.
 *
 * A contribution here does not decorate a toolbar — it *is* the toolbar. An
 * editor with nothing contributed to its toolbar point renders no toolbar at
 * all, which is the difference between a toolbar plugin and a plugin that adds
 * a button: switch this off and the bar goes, not just what was on it.
 *
 * `items` is what the providing plugin puts on its own toolbar. Everyone else
 * uses the item point below, so that "who owns the toolbar" and "who is
 * allowed to add to it" stay separate questions.
 */
export type EditorToolbarContribution = {
  items?: (context: EditorToolbarContext) => ToolbarItem[];
};

/**
 * Something a plugin adds to a toolbar another plugin provides.
 *
 * `items` is called during the editor's render and must be pure — build the
 * descriptors, do the work in `onClick` or inside a `render` component. It
 * returns a list rather than a single item so one plugin can contribute a
 * spacer and the thing after it as one indivisible unit.
 *
 * Nothing is rendered from here when no plugin provides the toolbar. That is
 * deliberate: a button with no bar to sit on has nowhere to go, and drawing
 * one anyway would make the toolbar plugin look optional when it is not.
 */
export type EditorToolbarItemContribution = {
  items: (context: EditorToolbarContext) => ToolbarItem[];
};

/**
 * The notebook editor's toolbar.
 *
 * Offered by the notebook plugin and filled by the notebook toolbar plugin.
 * The notebook names neither the toolbar nor anything on it.
 */
export const AgentNotebookToolbar =
  defineContributionPoint<EditorToolbarContribution>('agent.notebook.toolbar');

/**
 * What goes on the notebook's toolbar, once something provides one.
 *
 * Offered by the *toolbar* plugin, not by the editor: the bar is what accepts
 * buttons, so the plugin that owns the bar is the one that opens the point.
 * The chat puts its agent actions here.
 */
export const AgentNotebookToolbarItem =
  defineContributionPoint<EditorToolbarItemContribution>(
    'agent.notebook.toolbar.item',
  );

/** The document editor's toolbar. The same arrangement, for prose. */
export const AgentDocumentToolbar =
  defineContributionPoint<EditorToolbarContribution>('agent.document.toolbar');

/** What goes on the document's toolbar, once something provides one. */
export const AgentDocumentToolbarItem =
  defineContributionPoint<EditorToolbarItemContribution>(
    'agent.document.toolbar.item',
  );

// Asking the chat to open a surface, from a command that runs outside it.
export {
  onSurfaceRequest,
  requestSurface,
  type SurfaceRequestListener,
} from './surfaceRequests';

// Asking whatever renders the prompt to focus it, the same way.
export { focusPrompt, onPromptFocusRequest } from './focusRequests';

/** Slash commands, shared in shape with the CLI. */
export const AgentCommand =
  defineContributionPoint<CommandContribution>('agent.command');

/**
 * The agent a workspace draws, as its renderer says it: its Agentspec in
 * the words the person reads. What a host's plugin reads of the agent
 * it was added to — its name, its face, its `presentation` — without the
 * host having read the spec itself (`<Agent agent="marketer-demo">`
 * reads a name). One per workspace, contributed by `AgentRenderer`; none in a
 * workspace that draws no agent.
 */
export type WorkspaceAgentContribution = {
  app: AgentSpec;
};

/** The agent the workspace draws (`WorkspaceAgentContribution`). */
export const WorkspaceAgent =
  defineContributionPoint<WorkspaceAgentContribution>('agent.application');

/** What goes with every run besides the message (`forwardedProps`). */
export const AgentRunProps =
  defineContributionPoint<RunPropsContribution>('agent.runProps');

/**
 * The `forwardedProps` of a run: what the contributions say, then what the
 * sender gave, the `agent` part merged key by key, and its `header` (the
 * title bar's drop-downs) by header UI.
 */
export function runForwardedProps(
  contributed: readonly RunPropsContribution[],
  given?: Record<string, unknown>,
): Record<string, unknown> | undefined {
  let merged: Record<string, unknown> | undefined;
  for (const part of [...contributed.map(entry => entry.props()), given]) {
    if (!part) continue;
    const before = (merged?.agent as Record<string, unknown> | undefined) ?? {};
    const given = (part.agent as Record<string, unknown> | undefined) ?? {};
    const agentProps: Record<string, unknown> = { ...before, ...given };
    // The title bar's drop-downs, by header UI: each header says its own.
    if (before.header && given.header) {
      agentProps.header = {
        ...(before.header as Record<string, unknown>),
        ...(given.header as Record<string, unknown>),
      };
    }
    merged = { ...merged, ...part };
    if (Object.keys(agentProps).length > 0) {
      merged.agent = agentProps;
    }
  }
  return merged;
}

/** `@` namespaces. */
export const AgentMention =
  defineContributionPoint<MentionContribution>('agent.mention');

/** Slot names the shell renders. Slots render everything; points choose one. */
export const AgentSlots = {
  /** Agent picker, model chip, status indicators. */
  header: 'agent.header',
  /**
   * The chat's own title bar, beside the agent's name.
   *
   * Distinct from `header`, which is the workspace's row above every view: a
   * host can hide one and keep the other, and what belongs here is what is
   * true of the *conversation* rather than of the workspace — how long the
   * visitor's trial key has left, say.
   *
   * Empty for most workspaces, and the chat asks whether anyone contributed
   * before it draws anything, so an unfilled slot costs nothing.
   */
  chatHeader: 'agent.chatHeader',
  /**
   * Who answers, in the chat's title bar: what stands in place of the agent's
   * face and name the chat draws itself (`agents/plugins/agent-identity`: the
   * agent's emoji, name and what it does, from its presentation). The status
   * beside it (*Ready*) and the (i) stay the chat's. Empty, the chat names the
   * agent as it always has.
   */
  chatHeaderTitle: 'agent.chatHeader.title',
  /**
   * The trailing end of the chat's title bar: items placed after the chat's
   * own controls, full screen included, and kept on the bar however narrow
   * it is (pinned, never in its "…" menu) — what must be found at the right
   * edge, such as the agent chooser (`agents/plugins/agent-chooser`). The same
   * toolbar as `chatHeader`'s items, at its end.
   */
  chatHeaderEnd: 'agent.chatHeader.end',
  /**
   * A button in the chat's title bar that acts in the conversation: it stands
   * among the chat's own and stays on the bar however narrow it is (pinned,
   * never in its "…" menu), so it draws itself as an icon alone there. It
   * speaks as the person through the chat it stands in (`useToolCardSend`,
   * `useToolCardBusy`), as a card does.
   */
  chatHeaderAction: 'agent.chatHeader.action',
  /**
   * Above the conversation, under the chat's title bar: a band, as the
   * anonymous preview's box stands (the `banner` placement of an agent's UI:
   * *Link LinkedIn in Settings*). Empty, nothing drawn.
   */
  chatBanner: 'agent.chatBanner',
  /** Buttons beside the prompt. */
  promptAction: 'agent.promptAction',
  /**
   * A status beside the prompt's buttons that stays usable while the prompt
   * is closed — never dimmed, never inert: a visitor's limited preview,
   * whose refusal and *Sign in* must be reached once their turns are spent.
   * Empty, nothing drawn.
   */
  promptStatus: 'agent.promptStatus',
  /**
   * The strip inside the prompt, above where the typing goes.
   *
   * Kept and rendered, and nothing contributes to it today: the controls that
   * decide what the next message does — agent, tools, skills, model — live in
   * the footer under the prompt, which already had three of the four. This is
   * for whatever wants to sit *in* the prompt rather than under it, and it
   * draws nothing while it is empty.
   */
  inpromptMenu: 'agent.inpromptMenu',
  /**
   * Under the view, above the status line.
   *
   * Where the chat plugin puts its prompt. A slot rather than a fixed place in
   * the shell, so a workspace mounted without a chat has nothing there instead
   * of an input box wired to nothing.
   */
  footer: 'agent.footer',
  /** Small status items under the prompt. */
  status: 'agent.status',
  /**
   * A mount point for plugins that position themselves.
   *
   * Rendered once, with no layout of its own. What goes here paints over the
   * workspace from a portal — the command palette does — so the slot only has
   * to exist somewhere the reactor is running. It is `root` rather than
   * `agent.root` because it is the reactor's convention rather than the Agent's:
   * the music and CMS agents render the same name for the same plugins.
   */
  root: 'root',
  /**
   * The trailing edge, beside the view: the plugin list, and anything else
   * that belongs next to the work rather than in front of it.
   *
   * A slot, so a workspace with no sidebar plugin has no sidebar at all — the
   * column is not drawn when nothing fills it.
   */
  sidebar: 'agent.sidebar',
  /**
   * The leading edge, beside the view: what is said *about* the work rather
   * than part of it — a host's presentation of the agent, a guide.
   *
   * Closed until the person opens it: the shell draws its toggle (leading
   * the chat's title bar, before the agent's name, or leading the
   * workspace's header when it has one), the view
   * keeps the whole width meanwhile, and in a narrow workspace the panel
   * opens over the view. A component names its toggle and says whether it
   * has anything to show with its `panel` (`AgentLeftPanelComponent`); with
   * nothing to show there is no toggle and no panel.
   */
  leftPanel: 'agent.leftPanel',
  /**
   * The trailing edge, beside the view: what the agent builds beside the
   * conversation — its UI placed `right`, such as the deck or the sheet it
   * makes in the page. The left panel's twin (`agents/shell/SidePanel`): closed
   * until the person or the agent opens it, its toggle trailing the chat's
   * title bar, over the view in a narrow workspace.
   */
  rightPanel: 'agent.rightPanel',
  /**
   * Over the view, inside its bounds: what slides in from one of its edges
   * for a moment — the agent's notices (`agents/plugins/notices`). Never over
   * the page around the workspace.
   */
  viewOverlay: 'agent.viewOverlay',
  /**
   * Inside the Composer's full-screen portal (`agents/plugins/composer-portal`):
   * how the agent is built, drawn by its host — the Studio's Canvas,
   * its spec and its Python, read only. Given `{ agent }`, the Agentspec shown.
   * Empty, the portal draws its own spec and Python (`ComposerSource`).
   */
  composerView: 'agent.composerView',
} as const;

/**
 * The sandbox's lifecycle, in the vocabulary a kernel indicator speaks.
 *
 * Here rather than beside either renderer because two of them draw the same
 * fact — the control in the workspace header, and the chat's own header for a
 * host that hides the workspace's. Two copies of this mapping would eventually
 * disagree about what `starting` looks like, and a workspace showing two
 * indicators that disagree is worse than one showing none.
 *
 * The execution state is the finer answer and wins when there is one: a
 * running sandbox is either working or waiting, and which of the two is the
 * thing a person actually watches for.
 */
export function sandboxIndicatorState(
  state: SandboxState,
  executionState?: string,
  isExecuting?: boolean,
): ExecutionState {
  if (state === 'error') return 'connected-dead';
  if (state === 'starting') return 'connected-starting';
  if (state === 'stopping') return 'disconnecting';
  if (state !== 'running') return 'disconnected';
  return executionState === 'busy' || isExecuting
    ? 'connected-busy'
    : 'connected-idle';
}

/** Whether a view or a chat surface can be opened right now. */
export function canOpenView(
  contribution: Pick<ViewTypeContribution, 'canOpen'>,
  workspace: AgentWorkspaceContext,
): boolean {
  return contribution.canOpen ? contribution.canOpen(workspace) : true;
}

/** Parse `/name rest` into its parts. Returns undefined when it is not a command. */
export function parseCommand(
  input: string,
): { name: string; argv: string } | undefined {
  const text = input.trimStart();
  if (!text.startsWith('/')) {
    return undefined;
  }
  const [head, ...rest] = text.slice(1).split(/\s+/);
  if (!head) {
    return undefined;
  }
  return { name: head.toLowerCase(), argv: rest.join(' ').trim() };
}

export {
  useAgentPromptStore,
  suggestAgentPrompt,
  type AgentPromptState,
  type SuggestedPrompt,
} from './promptStore';

/**
 * How the chat view arranges its parts.
 *
 * The chat view assembles everything — the editor surfaces, the transcript
 * column, the composer, the openers, the surface picker — and by default lays
 * them out as a split: editor beside transcript, prompt underneath. A layout
 * contribution takes those same parts, already wired, and arranges them
 * differently: the page-layout plugin puts the editor on a centred sheet like
 * a document and floats the prompt at the top of it. First contribution wins.
 *
 * The parts are elements, not data: the composer's draft, the transcript's
 * streaming, the surfaces' hidden mounts all stay the view's business. A
 * layout decides where things go, never what they do.
 */
export type ChatLayoutParts = {
  workspace: AgentWorkspaceContext;
  /** The editor surfaces — every mountable surface, the active one shown. */
  editors: ReactNode;
  /** Whether an editor surface is on screen (false: the transcript is all). */
  hasEditor: boolean;
  /** The conversation column: transcript, banner, expired-key cover. */
  transcript: ReactNode;
  /** The composer, or null when hidden. Floating when the layout asked. */
  prompt: ReactNode;
  /** The openers as chips, or null. */
  chips: ReactNode;
  /** The surface picker strip, or null. */
  picker: ReactNode;
  /** A transient notice (a command's output), or null. */
  transient: ReactNode;
};

export type ChatLayoutContribution = {
  /** Stable id, for the registry and the graph. */
  id: string;
  /** Arranges the parts. */
  Component: ComponentType<ChatLayoutParts>;
  /**
   * How this layout wants the composer built.
   *
   * `floating-top` and `floating-bottom` are a floating card anchored to
   * that edge of the layout rather than
   * the bottom — a command line over the document, sized by the card.
   * `docked-top` is that same command line standing in the flow instead: the
   * layout gives it a mount point and the composer fills it, so its width is
   * the layout's to decide and the page below starts under it rather than
   * behind it.
   */
  prompt?:
    'docked' | 'floating' | 'floating-top' | 'floating-bottom' | 'docked-top';
  /**
   * The same, live, for a layout whose stance changes while it is on
   * screen — the page layout moves the composer between a floating card
   * and its side panel as the person picks a display mode. Read over
   * `prompt` by the chat view whenever it is given; `prompt` is then only
   * the stance the layout starts in.
   */
  promptStance?: ReadonlySignal<
    'docked' | 'floating' | 'floating-top' | 'floating-bottom' | 'docked-top'
  >;
};

export const AgentChatLayout =
  defineContributionPoint<ChatLayoutContribution>('agent.chat.layout');

/**
 * A panel attached to the composer, above or below it.
 *
 * The input-prompt plugin opens this point and renders every contribution
 * inside the prompt's own card — so on a floating composer the panel floats
 * with it. The page layout uses it to show the current turn beside a prompt
 * whose transcript is out of sight; a host could hang anything else there.
 */
export type PromptPanelContribution = {
  /** Stable id, for the registry and the graph. */
  id: string;
  /** Which side of the composer. `below` when unsaid. */
  placement?: 'above' | 'below';
  /** Among panels on the same side; lower first. */
  order?: number;
  Component: ComponentType<{ workspace: AgentWorkspaceContext }>;
};

export const AgentPromptPanel =
  defineContributionPoint<PromptPanelContribution>('agent.prompt.panel');

/**
 * The conversation's current turn, as a live value.
 *
 * What was just asked and what is being answered — the last user message,
 * the assistant's reply as it streams, and where the turn stands. The chat
 * plugin contributes one of these and its view keeps it current; anything
 * that shows a conversation without the transcript (the page layout's turn
 * panel) reads it. A new turn replaces the old one entirely, which is what
 * "cleared on each turn" means for a reader.
 */
export type ChatTurnStatus =
  'idle' | 'thinking' | 'streaming' | 'done' | 'error';

export type ChatTurnSnapshot = {
  /** Counts up per turn, so a reader can tell a new turn from an edit. */
  id: number;
  /** What the person sent. */
  user?: string;
  /** What the agent has said so far. */
  assistant?: string;
  /**
   * The conversation the turn belongs to, as the runtime knows it (AG-UI's
   * thread) — what an agent's record keeps its session under, and
   * what feedback on it names. Absent when the chat does not say.
   */
  thread?: string;
  status: ChatTurnStatus;
  /**
   * The context window as the agent last reported it — what a turn footer
   * draws: the window's fill, and this turn's tokens in and out.
   */
  usage?: import('../../types').ContextSnapshotData;
  /**
   * What the agent is doing right now, in a short line — "Analyst is adding
   * a cell…" — while a tool runs; cleared when it returns. For a layout that
   * shows the work rather than the transcript.
   */
  activity?: string;
};

/**
 * One message of the conversation, as a page shows it: a
 * person's or the assistant's words, or a tool the assistant called — what
 * the Chat component draws, bound to a chat agent's `/messages`.
 */
export type ConversationEntry =
  | { role: 'user' | 'assistant'; text: string }
  | {
      role: 'tool';
      name: string;
      args: Record<string, unknown>;
      result?: unknown;
    };

export type ChatTurnContribution = {
  /** Stable id, for the registry and the graph. */
  id: string;
  /** The turn, live. */
  turn: ReadonlySignal<ChatTurnSnapshot>;
  /**
   * The whole conversation, live: every message and tool call in order, the
   * reply as it streams included; empty again when the chat starts over.
   */
  conversation: ReadonlySignal<ConversationEntry[]>;
  /**
   * What the agent is doing, as its chat says it beside its face
   * — waiting for the person on an approval, paused when its
   * deployment is — for whoever acts it out away from the chat: the
   * floating assistant.
   */
  presence: ReadonlySignal<PresenceState>;
  /**
   * The chat's composer, lent to whoever shows it away from the chat: the
   * floating assistant's open balloon. One composer, one draft, one set of
   * attached files — the chat view's own, standing elsewhere for a while.
   * Absent when the contributor has no composer to lend.
   */
  composer?: ChatComposerLoan;
};

/**
 * The chat's composer, lent: the chat view says whether it has one
 * (`offered`), a borrower gives the element it should stand in (`lend`),
 * and the chat view mounts it there in place of its own place until the
 * borrower gives it back (`lend(null)`). The chat may ask for it back
 * (`recall`): the borrower then closes what held it.
 */
export type ChatComposerLoan = {
  /** The chat has a composer on screen to lend. */
  offered: ReadonlySignal<boolean>;
  /** Where the composer stands while lent; `null` in its own place. */
  host: ReadonlySignal<HTMLElement | null>;
  /** Mount the composer in this element; `null` gives it back. */
  lend: (host: HTMLElement | null) => void;
  /** Counts each time the chat asked for its composer back. */
  recalled: ReadonlySignal<number>;
  /** The chat asks for its composer back: the borrower closes. */
  recall: () => void;
};

export const AgentChatTurn =
  defineContributionPoint<ChatTurnContribution>('agent.chat.turn');
