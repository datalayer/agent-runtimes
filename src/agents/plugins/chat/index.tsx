/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The chat plugin: the first view, and the proof that chat is not special.
 *
 * @module agents/plugins/chat
 */

import {
  CommentDiscussionIcon,
  FoldIcon,
  SparkleFillIcon,
  SyncIcon,
} from '@primer/octicons-react';
import { contribution, definePlugin } from '@datalayer/reactor';
import type { ChatAnonymous } from '../../../chat/anonymous/anonymousMode';
import type { ToolbarItem } from '@datalayer/primer-addons';
import {
  AgentGate,
  AgentChatComposer,
  AgentChatExtras,
  AgentChatHeader,
  AgentChatSuggestion,
  AgentChatTurn,
  AgentCommand,
  AgentFrontendTool,
  AgentDocumentToolbarItem,
  AgentNotebookToolbarItem,
  AgentSessionAction,
  AgentViewType,
  type EditorToolbarContext,
} from '../../core';
import { createTurnFeed, feedWriters } from './turnState';
import { CHAT_SESSION_ACTIONS } from './sessionActions';
import type { PresenceState } from '../../../chat/presence/presenceStatus';
import type { AssistantSaying } from '../../../chat/assistant/state';
import type { ResumedThread, ThemeOverrides } from '../../../types/chat';
import type { ChatVoice } from '../../../voice';
import { uiManifestOf } from '../../uiManifest';

/**
 * An editor toolbar button that asks an agent to do something.
 *
 * These live here, on the chat, rather than on the editors — which is where
 * they were. A button that submits a prompt only works because there is a
 * conversation to submit it to, so the notebook was reaching into the chat to
 * draw it. Contributing them from this side inverts that: the editors offer a
 * toolbar and know nothing about agents, and switching the chat off takes its
 * buttons off both toolbars with it.
 *
 * The specialists are reached the way a person would reach them — by asking.
 * A button that called a private API would be a second way to invoke an agent,
 * free to drift from the one people type.
 */
function agentAction(
  context: EditorToolbarContext,
  item: {
    key: string;
    ariaLabel: string;
    title: string;
    icon: typeof FoldIcon;
    order: number;
    prompt: string;
  },
): ToolbarItem {
  const { prompt, ...rest } = item;
  return {
    ...rest,
    type: 'button',
    group: 'agent',
    onClick: () => context.workspace.prompts.submit(prompt),
  };
}

/** What a host may set on the chat. */
/** Who is answering, as the person meets them. */
export interface ChatPresence {
  name: string;
  /** An emoji: its face where only an icon goes. */
  face?: string;
  /** What it says before anyone writes. */
  welcome?: string;
  /**
   * Its deployment is paused: it says so beside its face, and
   * its assistant dozes, whatever its last turn left behind.
   */
  paused?: boolean;
  /**
   * Told what it is doing as it changes — idle, thinking, working, waiting
   * for you, paused — for a host that draws the face itself, in a frame of its own.
   * Read once, when the workspace is built: pass a stable function, such as
   * a state setter.
   */
  onPresence?: (state: PresenceState) => void;
  /**
   * Told what it last said, and whether its newest words are an answer, as
   * they change — for a host that says them outside the conversation, as the
   * embed's floating chrome does in its balloon and its blink.
   * Read once, when the workspace is built: pass a stable function, such as
   * a state setter.
   */
  onSaying?: (said: ChatSaid) => void;
}

/** What the chat last said, as `onSaying` tells it. */
export type ChatSaid = {
  /** The newest words of the agent, cut for a balloon. */
  saying?: AssistantSaying;
  /** Whether the newest item of the conversation is the agent's answer. */
  answering: boolean;
};

export type ChatPluginConfig = {
  /**
   * The theme the conversation wears, by name: the person's unless said. An
   * agent says `agent` — the conversation then takes
   * the theme's bubbles, pills and colours whatever the page around it wears.
   */
  themeVariant?: string;
  /**
   * Laid over that theme, by mode: an agent's accent, so
   * that its bubbles and its one button wear its colour and not the theme's.
   */
  themeOverrides?: ThemeOverrides;
  /**
   * The mode the conversation is drawn in, when its host decides it — an
   * embed in another product's page, whose mode is the host's or its
   * visitor's system's, not the person's Datalayer setting. The person's
   * unless said.
   */
  colorMode?: 'light' | 'dark';
  /**
   * Who is answering, as the person meets them: a name, a face
   * and a welcome, in place of the agent's id and a generic icon. An
   * agent sets its own.
   */
  presence?: ChatPresence;
  /**
   * Run as an anonymous visitor: the temporary
   * key's clock in the header, *Sign in to use* a tool refused for want of an
   * account, and the
   * prompt closed while the key is checked and once the turns or the minutes
   * are spent. The limited preview itself (the turns left, *Sign in*) is the
   * limited-preview plugin's indicator beside the composer, mounted by the
   * preset. Set from `runAsAnonymous` (`agentPlugins`).
   */
  anonymous?: ChatAnonymous;
  /**
   * The conversation to go on with: an embedded agent's
   * session, reattached after its page reloaded, and what it holds.
   */
  thread?: ResumedThread;
  /**
   * Whether the counters — tokens, context — are shown under the prompt.
   * On unless said: a person using an agent is not asking.
   */
  showTokenUsage?: boolean;
  /** Whether the composer footer shows the MCP server menu; on unless said. */
  showMcpMenu?: boolean;
  /** Whether the composer footer shows the skills menu; on unless said. */
  showSkillsMenu?: boolean;
  /** Whether MCP and skills shortcuts are repeated inside the input box. */
  showInlineEquipmentMenus?: boolean;
  /** Whether the footer's model control shows the model's name beside its icon; off unless said, its tooltip naming it. */
  showModelName?: boolean;
  /** Whether the footer lists runtime and frontend tools. */
  showToolsMenu?: boolean;
  /**
   * Its voice: a microphone in the composer,
   * the words written in it as they are heard, and the answers said by
   * Datalayer's speech service — an agent's `voice`
   * (`chatVoiceOf`). None unless said.
   */
  voice?: ChatVoice;
  /**
   * What the empty prompt says.
   *
   * Configured on the plugin rather than passed to the workspace: the prompt
   * belongs to the chat, and a shell that has no chat plugin has no prompt to
   * put a placeholder in. A host that wants different words says so where the
   * words are. Empty, the chat's own, in the person's language.
   */
  placeholder: string;
  /**
   * Which editor is open beside the chat when the workspace opens.
   *
   * `'none'` leaves the chat full width. Any other value is the `surfaceId` of
   * a contributed chat surface — `'notebook'`, `'document'`, or one a plugin
   * this host mounts brings of its own; the field is a plain string rather
   * than a union so a new surface does not have to change this type to be
   * choosable.
   *
   * A surface that is not contributed, or cannot open yet, is simply not
   * opened: the default is a preference, not a demand, and a host that asks
   * for the notebook in a workspace with no notebook plugin gets a working
   * chat rather than an error.
   */
  defaultSurface: string;
  /**
   * Whether a person may change which editor sits beside the chat.
   *
   * True by default. False leaves `defaultSurface` open and removes the
   * control, for a host that has already decided what the workspace is for —
   * an embed showing one notebook does not want a strip inviting the reader
   * to swap it for a document or for nothing at all.
   */
  showSurfaceSelector: boolean;
  /**
   * Whether the chat draws its own title bar.
   *
   * False by default — the header carries the agent's name and the reason a
   * disabled chat is disabled, and both are worth having.
   *
   * True for a host that has already said what this is. On a landing page the
   * workspace sits under a heading that names it, and a second title bar
   * directly beneath repeats the point in a smaller font.
   */
  hideHeader: boolean;
  /**
   * Whether the title bar offers a way to start over.
   *
   * `newChat` is the `+`: a fresh thread, the transcript emptied. `clear`
   * is the bin: the same emptying, behind a confirmation, and drawn only
   * while there is something to empty. Both off by default — a workspace
   * embedded in a page is usually one conversation — and on for an example
   * whose reader will ask for one surface after another and want the last
   * one gone.
   */
  headerButtons: { newChat: boolean; clear: boolean };
  /**
   * Whether the chat renders a prompt at all.
   *
   * False by default: the prompt is most of what a chat is. True is for a
   * workspace where something else owns the typing — the floating prompt
   * plugin renders its own input and submits through the same
   * `workspace.submit`, and a second box under the transcript would be two
   * composers for one conversation.
   */
  hidePrompt: boolean;
  /**
   * Where the prompt sits.
   *
   * `bottom` (the default) spans the workspace: the notebook and the
   * conversation share one composer, which is right when what the agent is
   * doing is the document beside it.
   *
   * `bottom-chat` keeps it inside the chat column, under the transcript, where
   * every other example in this package puts it. The prompt then reads as part
   * of the conversation rather than as a bar the whole page rests on — better
   * for a host that embeds the workspace as a chat that happens to have a
   * notebook attached.
   *
   * `floating` takes it out of the layout entirely: the same composer — the
   * lexical editor, the tools/skills/model footer, all of it — in a draggable
   * card over the workspace, bottom-centre until somebody moves it. For a
   * shell that is mostly canvas. `agentPlugins({ floatingPrompt: true })` asks
   * for it together with the `/prompt` command that focuses it.
   *
   * `top` puts it above everything — a horizontal bar across the workspace,
   * with the openers as a row of chips directly under it. For a host whose
   * editor is the point: the notebook takes the rest of the height, the
   * prompt reads as its command line rather than as a chat's tail, and a
   * reader who has never seen the product knows what to type first.
   */
  promptPlacement: 'top' | 'bottom' | 'bottom-chat' | 'floating';

  /**
   * Whether the composer takes the caret when the workspace opens.
   *
   * True is right nearly everywhere: the workspace exists to be typed into,
   * and a person who opened it should not have to click first. It is wrong
   * where the loop is one section of a longer page — focusing an input on
   * mount scrolls the browser to it, so a visitor who came for the top of the
   * page is thrown into the middle of it, and a screen reader is moved with
   * them. Such a host passes `false` and lets the reader arrive at the prompt.
   */
  autoFocusPrompt: boolean;

  /**
   * Whether the openers are drawn as a row of labels by the composer.
   *
   * On by default: a person who has just opened the workspace sees what it is
   * worth asking without opening anything. The same openers are always behind
   * the composer's own suggestions menu, so a host with little room — a frame
   * on a landing page, where the labels would be a row of the first screen —
   * turns the labels off and loses nothing.
   */
  suggestionLabels: boolean;

  /**
   * Which elements the chat's empty state draws before the first message:
   * the agent's icon, its name, its description and its suggestions.
   *
   * All four by default. A host that already says the agent's name beside
   * the chat (a landing page with a card of the agent) leaves the name out
   * with `{ name: false }`.
   */
  emptyState: {
    icon: boolean;
    name: boolean;
    description: boolean;
    suggestions: boolean;
  };

  /**
   * Pixels to reserve at the top of the workspace when it goes full screen —
   * room for a host's own fixed header, drawn outside the workspace
   * entirely.
   *
   * Setting this also keeps full screen on the CSS-overlay door for good,
   * never the browser's real Fullscreen API: the API promotes the workspace
   * above *everything* on the page, that header included, and there is no
   * partial form of it that leaves a sibling element on screen — see
   * `useWorkspaceFullScreen`'s own `forceOverlay` for why. 0 (the default)
   * leaves full screen trying the API first, the way most hosts want it, and
   * filling the entire viewport when it falls back to the overlay.
   */
  /*
   * Pixels, or a CSS selector naming the header itself — its bottom edge is
   * measured when full screen opens and on resize, which is what a header
   * whose height depends on the width it wraps at needs.
   */
  fullScreenTopOffset: number | string;
};

export const CHAT_PLUGIN_NAME = '@datalayer/agent-plugin-chat';

export const ChatPlugin = definePlugin<ChatPluginConfig>({
  name: CHAT_PLUGIN_NAME,
  ...uiManifestOf('chat'),
  config: {
    // The chat's own words, in the person's language (`chat/words`).
    placeholder: '',
    // The notebook: it is what most of these agents work on, and a workspace
    // that opens on an empty chat hides the half of itself that does the work.
    defaultSurface: 'notebook',
    showSurfaceSelector: true,
    hideHeader: false,
    headerButtons: { newChat: false, clear: false },
    hidePrompt: false,
    promptPlacement: 'bottom',
    autoFocusPrompt: true,
    suggestionLabels: true,
    emptyState: {
      icon: true,
      name: true,
      description: true,
      suggestions: true,
    },
    fullScreenTopOffset: 0,
  },
  // Declared, not merely used: the registry knows who contributed to a point,
  // it cannot know who opened it, and a point nobody has filled yet is exactly
  // when knowing it exists is most useful. `AgentFrontendTool` is the chat's
  // own opening: the tools its agent is handed, filled by the notebook, the
  // document, and whoever else owns a capability. The composer and the title
  // bar are openings too: the chat assembles their props, and the
  // input-prompt and chat-header plugins render them.
  contributionPoints: [
    AgentGate,
    AgentFrontendTool,
    AgentChatComposer,
    AgentChatHeader,
    AgentChatSuggestion,
    AgentChatExtras,
    AgentChatTurn,
  ],
  /*
   * The current turn, contributed at build so it is one per reactor.
   *
   * The chat both opens `AgentChatTurn` and fills it: the point is how anyone
   * else reads the turn (the page layout's panel under the prompt), and the
   * chat view is what keeps it current. The feed's writers travel with the
   * contribution so the view can find its own reactor's feed without a
   * module-level singleton two workspaces on one page would share.
   */
  build: ctx => {
    const feed = createTurnFeed();
    ctx.contribute(
      AgentChatTurn,
      {
        id: 'chat-turn',
        turn: feed.turn,
        conversation: feed.conversation,
        presence: feed.presence,
        composer: feed.composer,
        ...feedWriters(feed),
      },
      { id: 'chat-turn' },
    );
    return {};
  },
  contributes: [
    // The thread's menu entries: each says with `when` whether it
    // applies; the chat draws what the registry holds, a host adds its own.
    ...CHAT_SESSION_ACTIONS.map(entry =>
      contribution(AgentSessionAction, entry, {
        id: entry.id,
        order: entry.order,
      }),
    ),
    contribution(
      AgentViewType,
      {
        viewType: 'chat',
        title: 'Chat',
        icon: CommentDiscussionIcon,
        order: 0,
        load: () => import('./ChatView'),
      },
      { id: 'chat', order: 0 },
    ),
    contribution(
      AgentCommand,
      {
        name: 'chat',
        description: 'Show the conversation',
        group: 'Session',
        keybinding: 'Mod+Alt+K',
        run: async ({ workspace }) => {
          workspace.setActiveViewType('chat');
        },
      },
      { id: 'chat' },
    ),
    // What the chat puts on the notebook's toolbar. The bar belongs to the
    // toolbar plugin, which opens this point; the notebook knows about neither.
    // With the toolbar plugin switched off there is no bar, so these have
    // nowhere to sit and are not drawn — which is the honest outcome.
    contribution(
      AgentNotebookToolbarItem,
      {
        items: (context: EditorToolbarContext) => [
          agentAction(context, {
            key: 'agent-compact',
            ariaLabel: 'Compact this notebook',
            title:
              'Ask @NotebookCompactor to shorten it without changing results',
            icon: FoldIcon,
            order: 200,
            prompt:
              '@NotebookCompactor compact this notebook without changing what it computes.',
          }),
          agentAction(context, {
            key: 'agent-reproduce',
            ariaLabel: 'Check reproducibility',
            title: 'Ask @NotebookReproducer to run it on a fresh sandbox',
            icon: SyncIcon,
            order: 201,
            prompt:
              '@NotebookReproducer run this notebook top to bottom on a fresh sandbox and report what does not reproduce.',
          }),
        ],
      },
      { id: 'agent-actions', order: 200 },
    ),
    // And on the document's, which had no agent actions at all before there
    // was a point to put them on.
    contribution(
      AgentDocumentToolbarItem,
      {
        items: (context: EditorToolbarContext) => [
          agentAction(context, {
            key: 'agent-summarise',
            ariaLabel: 'Summarise this document',
            title: 'Ask the agent for a summary of what this document says',
            icon: SparkleFillIcon,
            order: 200,
            prompt: 'Summarise this document in a short paragraph.',
          }),
        ],
      },
      { id: 'agent-actions', order: 200 },
    ),
  ],
});

export default ChatPlugin;
