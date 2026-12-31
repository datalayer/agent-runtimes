/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * An agent in another product's page, as a React component: what the `<datalayer-agent>` element draws, and what a
 * host that uses React mounts itself.
 *
 * Four modes, as the Agentspec says (`deployment.embedded.mode`) or the host:
 *
 * - **inline** — the agent where the component is: `AgentRenderer`, its
 *   page beside its conversation when it has one;
 * - **bubble** — a round button in the corner that opens the conversation in
 *   a popup, the copilot pattern;
 * - **panel** — the conversation at the right edge of the page, at full
 *   height;
 * - **assistant** — the agent's character on the page, speaking in a
 *   balloon: the one its Agentspec names (`interface.avatar`), else
 *   the paper clip, looked up in what is contributed — Datalayer's four and
 *   the host's own plugins; an id nothing contributes is said, never
 *   replaced.
 *
 * The three floating modes are `ChatFloating`'s chrome around the same
 * `AgentRenderer`: the agent's preset per kind and its layout in
 * the window, its agent created with its spec in its payload and spoken to
 * at its session endpoint, so the runtime enforces its rules there as
 * it does inline; the chrome told by the workspace what it is doing and
 * what it last said, for the balloon and the blink.
 *
 * In its theme (`agent` unless it names one) with the agent's accent
 * over it, whichever theme, which the
 * host may override with the face and the mode — around the
 * conversation and inside it, where the chat sets its theme again.
 *
 * On the host's server with the visit's embed token, its session is kept
 * in the host's storage and picked up again after the page reloads
 * (`useEmbedSession`): its conversation drawn again, and gone on with.
 *
 * @module agents/embed/EmbeddedAgent
 */

import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import type { CSSProperties, JSX, ReactNode } from 'react';
import { readAgentUid, useAgentUid } from '../runtimeAgent';
import { contribution, definePlugin, type PluginRef } from '@datalayer/reactor';
import { Text, registerPortalRoot } from '@primer/react';
import { useIAMStore } from '@datalayer/core/lib/state/substates/IAMState';
import {
  FluentEmoji,
  DatalayerThemeProvider,
  getThemeConfig,
  themeAccentVars,
} from '@datalayer/primer-addons';
import type {
  AgentAccent,
  AgentEmbedMode,
  AgentSpec,
  AgentThemeVariant,
} from '../../types/agentspecs';
import type { ResumedThread, ThemeOverrides } from '../../types/chat';
import type { ChatCallToAction } from '../../chat/anonymous/anonymousMode';
import { generateSessionUid } from '../../types/messages';
import type { AssistantCharacter } from '../../chat/assistant/characters';
import type { AssistantCharacterData } from '../../chat/assistant/formats/types';
import type { AssistantModel3D } from '../../chat/assistant/avatar3dModel';
import { ChatFloating } from '../../chat/ChatFloating';
import type { PresenceState } from '../../chat/presence/presenceStatus';
import {
  AgentRenderer,
  type AgentInstance,
  type AgentRendererProps,
} from '../agents/AgentRenderer';
import type { ChatSaid } from '../plugins/chat';
import {
  ASSISTANT_CHARACTER_PLUGINS,
  assistantCharacterFor,
  assistantCharactersFrom,
  type AssistantCharacterChosen,
} from '../plugins/assistant-characters';
import type { DatalayerVisitors } from '../agents/visitorToken';
import { floatingViewOf, type EmbedColorMode } from './embedConfig';
import {
  hostPlugin,
  hostUserRunProps,
  type AgentEmbedHost,
} from './hostBridge';
import { AgentRunProps } from '../core';
import { embedThemeOverrides, embedThemeStyles } from './embedTheme';
import {
  AGENT_UID_NOT_YET,
  WINDOW_NOT_YET,
  embedSessionKey,
  postWindowMessage,
  reattachSession,
  sessionGoneSentence,
  sessionKeeper,
  visitOfToken,
} from './embedSession';
import { onAgentWindowMessage } from '../../chat/base/agentWindow';
import { ChatLanguage, useChatWords } from '../../chat/ChatLanguage';

export type EmbeddedAgentProps = {
  /** The agent. */
  app: AgentSpec;
  /** How it sits in the page; the Agentspec's `deployment.embedded.mode` by default. */
  mode?: AgentEmbedMode;
  /** The host's accent; the agent's own by default. */
  accent?: AgentAccent;
  /**
   * Light, dark, or the visitor's system: the host's, else the one the
   * Agentspec names (`interface.theme.mode`), else the system's.
   */
  colorMode?: EmbedColorMode;
  /** The host's face, a CSS font family; the theme's by default. */
  font?: string;
  /**
   * The language the visitor reads it in, as BCP 47 tags it (`fr`, `pt-BR`):
   * its translation into it and the chat's own words. The
   * visitor's browser's by default.
   */
  language?: string;
  /**
   * An agent-runtimes server the agent's base agent runs on. Without one,
   * it runs on a Datalayer runtime, launched with the visitor's Datalayer
   * credentials.
   */
  serverUrl?: string;
  /** What its record is kept under, on Datalayer. */
  instance?: AgentInstance;
  /**
   * The embed token the host's server was issued for this visit:
   * what the chat speaks to the agent's session with on the
   * agent-runtimes server that runs its deployment (`serverUrl`). It runs a
   * session of that deployment, and reaches nothing else.
   */
  embedToken?: string;
  /**
   * A conversation without an account: a public
   * agent run on the agent's own runtime, which the chat speaks to with
   * a visitor's token it mints from ai-inference for that one agent —
   * what the element gives a public `app` with no token. Nothing is launched
   * and nothing is kept; the visitor's limits are the runtime's.
   */
  visitors?: DatalayerVisitors;
  /**
   * With `visitors`, run as an anonymous visitor: the chat draws the limited preview — the indicator beside the
   * composer with the turns left and *Sign in*, and the temporary key's
   * clock. What the element gives a public
   * agent unless its host writes `anonymous="false"`.
   */
  runAsAnonymous?: boolean;
  /**
   * A person's own agent, already on a runtime of theirs (`Agent`'s
   * runtime mode): the runtime's agent-runtimes address (`url`) and its
   * name, the agent by its name there (`agentId`), spoken to with the
   * person's own token. Nothing is launched or made.
   */
  kept?: { url: string; name?: string };
  /** With `kept`, the agent that answers, by its name on that runtime. */
  agentId?: string;
  /** The conversation to go on with: a session the runtime holds or resumed (`fromRuntime`). */
  thread?: ResumedThread;
  /**
   * Drawn in the host's own page and theme (a React host's `Agent`):
   * no theme of its own around it unless its Agentspec names one
   * (`interface.theme`) or the host says a mode or a face — the page's
   * primer-addons theme, the agent's accent over it in its
   * conversation. Off, in its own theme (`agent` unless it names one), as the
   * element draws it in its shadow root.
   */
  followHost?: boolean;
  /** What else the host gives its renderer (`AgentRendererExtras`). */
  renderer?: AgentRendererExtras;
  /** With `runAsAnonymous`, the turns a visitor has today as the preview counts them; none: no limit counted. */
  maxTurns?: number;
  /** With `runAsAnonymous`, where *Sign in* goes. */
  signInUrl?: string;
  /** With `runAsAnonymous`, what *Sign in* does, in place of `signInUrl` (a React host). */
  onSignIn?: () => void;
  /**
   * With `runAsAnonymous`, the preview box's call to action in the host's
   * words, in place of *Sign in* (a React host whose viewer is signed in).
   */
  callToAction?: ChatCallToAction;
  /**
   * Where its voice runs: Datalayer's speech service and
   * the browser's models, in every mode, when its Agentspec's `voice`
   * is on — the microphone in its composer, its answers heard, asked with
   * the conversation's own token. None, it is drawn without a voice.
   */
  speech?: AgentRendererProps['speech'];
  /** Height of an inline agent. */
  height?: number | string;
  /**
   * Draw overlays — menus, dialogs — inside the embed's own root rather than
   * in Primer's, in the host's `<body>`: what the element asks for, since a
   * shadow root's styles stop at its edge. A React host leaves it off.
   */
  ownPortal?: boolean;
  /**
   * The host's plugins, for the assistant's character: what they contribute
   * to `agent.assistant.character` is there beside Datalayer's four. The
   * element passes none.
   */
  plugins?: PluginRef[];
  /**
   * What the page gives the agent: the values it passes,
   * its functions, and what it is told — read for the names the Agentspec
   * gives under `deployment.embedded.host`.
   */
  host?: AgentEmbedHost;
  /**
   * Keep the visit's session in the host's storage, and pick it up again
   * after the page reloads; on by default. Off, the session
   * lasts as long as the page.
   */
  resume?: boolean;
};

/**
 * What else a host gives the agent's renderer: its own plugins in the
 * workspace (cards, panels, actions of its menus), the UI plugins its
 * organization turned off, its computer or its builder's sidebar beside its
 * page, whether its composer takes the caret, where its capability menus
 * are drawn, and what the chat's first view draws — Datalayer's own page
 * at an agent's address passes these (`Agent`'s `renderer`). On a server of
 * the host's own (`serverUrl`), the token that server takes for its owner's
 * routes (`serverToken`).
 */
export type AgentRendererExtras = Partial<
  Pick<
    AgentRendererProps,
    | 'plugins'
    | 'pluginsOff'
    | 'computer'
    | 'sidebar'
    | 'autoFocusPrompt'
    | 'initialSidePanel'
    | 'showMcpMenu'
    | 'showSkillsMenu'
    | 'showInlineEquipmentMenus'
    | 'showToolsMenu'
    | 'emptyState'
    | 'serverToken'
  >
>;

/** The bridge's plugins and the host's, once each; the bridge's alone when the host gives none. */
function useWorkspacePlugins(
  bridged: PluginRef[],
  own: PluginRef[] | undefined,
): PluginRef[] {
  return useMemo(
    () => (own && own.length > 0 ? [...bridged, ...own] : bridged),
    [bridged, own],
  );
}

/** What `useEmbedSession` gives the conversation. */
export type EmbedSession = {
  /** Whether the kept session was asked for: nothing is drawn before. */
  ready: boolean;
  /** The thread the chat goes on with; none where no session is kept. */
  thread?: ResumedThread;
  /** The agent's ULID on the server, under which the thread's session is addressed; `''` until the server said it. */
  agentUid?: string;
  /** Said once, when the session kept is gone: a new one started. */
  said?: string;
};

/**
 * The visit's session, kept and picked up again: on the host's
 * server with an embed token that names its visit, the session the chat
 * opens is kept under the agent version and the visit — in the host's
 * storage unless `resume` is off, in memory always — and, when the
 * agent is drawn again (the page reloaded, or a token renewed for the
 * visit), its conversation is asked for and drawn again. One that is gone
 * or refused is forgotten, said once, and a new one starts. Elsewhere —
 * on a Datalayer runtime, without a token — nothing is kept.
 */
export function useEmbedSession({
  app,
  serverUrl,
  embedToken,
  agentId,
  resume = true,
}: {
  app: Pick<AgentSpec, 'id' | 'name' | 'version'>;
  serverUrl?: string;
  embedToken?: string;
  /** The agent by its name on the server; `default` unsaid, as the chat speaks to it. */
  agentId?: string;
  resume?: boolean;
}): EmbedSession {
  const visit = serverUrl && embedToken ? visitOfToken(embedToken) : undefined;
  const key = visit ? embedSessionKey(app.id, app.version, visit) : undefined;
  // The agent's ULID on the server, under which the kept session is addressed.
  const agentUidFound = useAgentUid({
    url: key ? serverUrl : undefined,
    agentId: agentId?.trim() || 'default',
    token: embedToken,
  });
  const agentUid =
    agentUidFound && 'agentUid' in agentUidFound ? agentUidFound.agentUid : '';
  const agentUidRefused =
    agentUidFound && 'error' in agentUidFound ? agentUidFound.error : '';
  const keeper = useMemo(() => sessionKeeper({ persist: resume }), [resume]);
  // What was found, for the token it was found with: a renewed token asks again.
  const [found, setFound] = useState<{
    token: string;
    thread: ResumedThread;
    said?: string;
  }>();
  useEffect(() => {
    if (!key || !serverUrl || !embedToken) {
      return undefined;
    }
    if (!agentUid && !agentUidRefused) {
      // The agent's ULID is still being asked: nothing to reattach to yet.
      return undefined;
    }
    let cancelled = false;
    const onStarted = (uid: string) => {
      keeper.keep(key, uid);
      setFound(before =>
        before?.said ? { ...before, said: undefined } : before,
      );
    };
    const fresh = (said?: string) =>
      setFound({
        token: embedToken,
        thread: { id: generateSessionUid(), messages: [], onStarted },
        ...(said ? { said } : {}),
      });
    const kept = keeper.read(key);
    if (!kept) {
      fresh();
      return undefined;
    }
    if (!agentUid) {
      // The server did not say the agent's ULID: the kept session cannot be addressed, a new one starts.
      keeper.forget(key);
      fresh(sessionGoneSentence(app.name));
      return undefined;
    }
    void reattachSession({
      serverUrl,
      agentUid,
      uid: kept,
      token: embedToken,
    }).then(reattached => {
      if (cancelled) {
        return;
      }
      if (reattached.kind === 'resumed') {
        setFound({
          token: embedToken,
          thread: { id: kept, messages: reattached.messages, onStarted },
        });
        return;
      }
      keeper.forget(key);
      fresh(sessionGoneSentence(app.name));
    });
    return () => {
      cancelled = true;
    };
    // The application's name is only said.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, serverUrl, embedToken, keeper, agentUid, agentUidRefused]);
  if (!key) {
    return { ready: true };
  }
  if (!found || found.token !== embedToken) {
    return { ready: false };
  }
  return {
    ready: true,
    thread: found.thread,
    agentUid,
    ...(found.said ? { said: found.said } : {}),
  };
}

/**
 * Window messages from the page: on the host's own server, the
 * page is handed how to post one to the agent's session
 * (`host.onWindowPort`) — the session the chat goes on with, its uid known
 * from its first message — and what the code answers is raised on the page
 * as `window-message` events. The session returned is the one to draw: its
 * thread told when it starts.
 */
export function useWindowPort({
  serverUrl,
  embedToken,
  agentId,
  session,
  host,
}: {
  serverUrl?: string;
  embedToken?: string;
  /** The agent by its name on the server; `default` unsaid. */
  agentId?: string;
  /** The session's agent's ULID is the session's (`agentUid`), read of the server when it is not known yet. */
  session: EmbedSession;
  host?: AgentEmbedHost;
}): EmbedSession {
  const hostRef = useRef(host);
  hostRef.current = host;
  // The agent's ULID read for a window message, kept for the next ones.
  const agentUidRef = useRef('');
  const given = session.thread;
  const uid = useRef<string | undefined>(
    given?.messages.length ? given.id : undefined,
  );
  // A thread of its own where the embed keeps none, so that its uid is known.
  const own = useMemo<ResumedThread>(
    () => ({ id: generateSessionUid(), messages: [] }),
    [],
  );
  const base = given ?? (serverUrl && session.ready ? own : undefined);
  const thread = useMemo<ResumedThread | undefined>(
    () =>
      base && {
        ...base,
        onStarted: (id: string) => {
          uid.current = id;
          base.onStarted?.(id);
        },
      },
    [base],
  );
  useEffect(() => {
    const port = host?.onWindowPort;
    if (!serverUrl || !port) {
      return undefined;
    }
    const known = session.agentUid;
    port(async data => {
      if (!uid.current) {
        throw new Error(WINDOW_NOT_YET);
      }
      // The agent's ULID, under which the session is addressed: the one the
      // kept session was read under, else asked of the server now.
      let agentUid = known || agentUidRef.current;
      if (!agentUid) {
        try {
          agentUid = await readAgentUid({
            baseUrl: serverUrl,
            agentId: agentId?.trim() || 'default',
            token: embedToken,
          });
        } catch (error) {
          throw new Error(
            `${AGENT_UID_NOT_YET} ${error instanceof Error ? error.message : String(error)}`,
            { cause: error },
          );
        }
        agentUidRef.current = agentUid;
      }
      // What its code answers comes on the ui socket, raised as any
      // window message is (RU-W).
      await postWindowMessage({
        serverUrl,
        agentUid,
        uid: uid.current,
        ...(embedToken ? { token: embedToken } : {}),
        data,
      });
    });
    return () => port(null);
  }, [serverUrl, embedToken, agentId, host, session.agentUid]);
  return thread ? { ...session, thread } : session;
}

/** What the embed says once of its session, above the conversation. */
function SessionSaid({ said }: { said?: string }): JSX.Element | null {
  return said ? (
    <Text as="p" role="status" sx={{ px: 3, py: 2, m: 0, fontSize: 1 }}>
      {said}
    </Text>
  ) : null;
}

/** No plugins for the renderer: one array, so that it never reads as a change. */
const NO_HOST_PLUGINS: PluginRef[] = [];

/**
 * The page and the agent talking: the tools of the host
 * the Agentspec names, given to its agent through a chat-extras plugin made
 * once — the page's newest values and functions read at each call — and
 * `message` said to the page when an answer is done.
 */
export function useHostBridge(
  app: AgentSpec,
  host: AgentEmbedHost | undefined,
): {
  plugins: PluginRef[];
  onPresence: (state: PresenceState) => void;
  onSaying: (said: ChatSaid) => void;
} {
  const hostRef = useRef(host);
  hostRef.current = host;
  const bridge = app.deployment.embedded?.host;
  const key = JSON.stringify([bridge ?? null, app.rules, app.mcpServers]);
  // The host's plugin: the page's functions as its
  // commands, named for the agent by its agent tools bundle — made again
  // when what the Agentspec names, or the rules that decide them, change.
  const hosting = useMemo(
    () => hostPlugin(app, () => hostRef.current ?? {}) as PluginRef | null,
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [app.id, key],
  );
  // Who its user is: the token the host's server signed goes with
  // every run, for an agent that takes only a signed user.
  const signed = bridge?.user === 'signed';
  const userPlugin = useMemo(() => {
    const runProps = hostUserRunProps(app, () => hostRef.current ?? {});
    return runProps
      ? (definePlugin({
          name: `agent-host-user-${app.id}`,
          displayName: `${app.name}: who its user is`,
          description: `The token naming its user that the host's server signed, sent with every run of ${app.name}.`,
          octicon: 'person',
          emoji: '\u{1F464}',
          contributes: [
            contribution(AgentRunProps, runProps, { id: 'host-user' }),
          ],
        }) as PluginRef)
      : undefined;
    // Made again only when whether it is signed changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [app.id, signed]);
  const plugins = useMemo(
    () =>
      hosting
        ? [hosting, ...(userPlugin ? [userPlugin] : [])]
        : NO_HOST_PLUGINS,
    [hosting, userPlugin],
  );
  // What its code tells the page during a turn, raised on it.
  useEffect(
    () =>
      onAgentWindowMessage(data =>
        hostRef.current?.onEvent?.({
          type: 'window-message',
          detail: { data },
        }),
      ),
    [],
  );
  const said = useRef<ChatSaid>({ answering: false });
  const before = useRef<PresenceState>('idle');
  const told = useRef('');
  const onSaying = useCallback((next: ChatSaid) => {
    said.current = next;
  }, []);
  const onPresence = useCallback((state: PresenceState) => {
    const was = before.current;
    before.current = state;
    const done = state === 'idle' || state === 'waiting';
    const saying = said.current.saying;
    if (
      done &&
      was !== 'idle' &&
      was !== 'waiting' &&
      said.current.answering &&
      saying &&
      saying.id !== told.current
    ) {
      told.current = saying.id;
      hostRef.current?.onEvent?.({
        type: 'message',
        detail: { id: saying.id, text: saying.markdown || saying.text },
      });
    }
  }, []);
  return { plugins, onPresence, onSaying };
}

/** No host plugins: one array, so that it never reads as a change. */
const NO_PLUGINS: PluginRef[] = [];

/**
 * The avatar the assistant mode draws: the agent's own
 * (`interface.avatar`), else the paper clip, from what Datalayer's
 * avatars (the clippy.js characters among them) and the host's plugins contribute — as a page decides it, with
 * no person's choice, since a visitor to another product has none here.
 */
export function embedAssistantCharacter(
  app: AgentSpec,
  plugins: PluginRef[] = NO_PLUGINS,
): AssistantCharacterChosen {
  return assistantCharacterFor(
    assistantCharactersFrom([
      ...ASSISTANT_CHARACTER_PLUGINS.filter(
        plugin => !plugins.includes(plugin),
      ),
      ...plugins,
    ]),
    { app: app.interface.avatar },
  );
}

/** What a floating agent says to a visitor Datalayer does not know. */
export const signedOutSentence = (app: Pick<AgentSpec, 'name'>): string =>
  `${app.name} runs on Datalayer, which needs you signed in. An agent embedded for visitors who are not needs its embed token (D-14), or an agent-runtimes server of the host's own (the "server" attribute).`;

/** The agent's face, as the floating window's button and header draw it. */
function Face({ emoji }: { emoji: string }): JSX.Element {
  // In Fluent Emoji, at a line's size.
  return <FluentEmoji emoji={emoji} size={20} label="" />;
}

export type AgentFloatingProps = {
  app: AgentSpec;
  view: 'floating-small' | 'panel' | 'assistant';
  colorMode: 'light' | 'dark';
  /** The theme it is drawn in; the page's when unsaid. */
  themeVariant?: AgentThemeVariant;
  /** The accent and face inside the conversation. */
  themeOverrides: ThemeOverrides;
  /** The assistant's avatar, in the assistant mode. */
  character?: AssistantCharacter | AssistantCharacterData | AssistantModel3D;
  /** The host's agent-runtimes server, when it names one. */
  serverUrl?: string;
  instance?: AgentInstance;
  /** The visit's embed token, on the host's server. */
  embedToken?: string;
  /**
   * What else the host gives the agent's `AgentRenderer`: Datalayer's
   * own page at an agent's address passes the UI plugins its
   * organization turned off, the agent's own runtime and the always-on one.
   */
  renderer?: Partial<
    Pick<
      AgentRendererProps,
      | 'pluginsOff'
      | 'datalayerVisitors'
      | 'datalayerOnRuntime'
      | 'agentId'
      | 'thread'
      | 'speech'
      | 'runAsAnonymous'
      | 'maxTurns'
      | 'signInUrl'
      | 'onSignIn'
      | 'callToAction'
    >
  > &
    AgentRendererExtras;
  /** What the page gives the agent. */
  host?: AgentEmbedHost;
  /** The visit's session, picked up again after a reload. */
  session?: EmbedSession;
  /** The language the visitor reads it in; the browser's by default. */
  language?: string;
};

/**
 * The bubble, the panel and the assistant: `ChatFloating`'s chrome in that
 * mode — the button, its blink and its balloon, the panel at the edge, the
 * character dragged about and sent away — holding the agent as
 * `AgentRenderer` draws it inline: its kind's preset, its layout, its
 * agent created with its spec and spoken to at its session endpoint.
 * The workspace tells the chrome what the agent is doing and what it
 * last said (`onPresence`, `onSaying`).
 */
export function AgentFloating({
  app,
  view,
  colorMode,
  themeVariant,
  themeOverrides,
  character,
  serverUrl,
  instance,
  embedToken,
  renderer,
  host,
  session,
  language,
}: AgentFloatingProps): JSX.Element {
  const chatText = useChatWords();
  const [presence, setPresence] = useState<PresenceState>('idle');
  const [said, setSaid] = useState<ChatSaid>({ answering: false });
  const bridge = useHostBridge(app, host);
  const { plugins: ownPlugins, ...rendered } = renderer ?? {};
  const workspacePlugins = useWorkspacePlugins(bridge.plugins, ownPlugins);
  const onPresence = useCallback(
    (state: PresenceState) => {
      setPresence(state);
      bridge.onPresence(state);
    },
    [bridge.onPresence],
  );
  const onSaying = useCallback(
    (next: ChatSaid) => {
      setSaid(next);
      bridge.onSaying(next);
    },
    [bridge.onSaying],
  );
  const welcome = app.welcomeMessage || app.description;
  // A runtime is somebody's to pay for: on Datalayer, only for a visitor
  // Datalayer knows — said, and nothing launched, for one it does not.
  const token = useIAMStore(state => state.token);
  // Signed out on the agent's own runtime is somebody's too.
  const signedOut = !serverUrl && !token && !renderer?.datalayerVisitors;
  return (
    <ChatFloating
      defaultViewMode={view}
      {...(character ? { assistantCharacter: character } : {})}
      {...(app.interface.balloon
        ? { balloonDisplay: app.interface.balloon }
        : {})}
      title={app.name}
      description={welcome}
      brandIcon={<Face emoji={app.emoji} />}
      buttonIcon={<Face emoji={app.emoji} />}
      buttonTooltip={chatText.talkTo(app.name)}
      colorMode={colorMode}
      useStore={false}
      conversation={{
        body: signedOut ? (
          <Text as="p" role="status" sx={{ p: 3, m: 0, fontSize: 1 }}>
            {signedOutSentence(app)}
          </Text>
        ) : session && !session.ready ? null : (
          <>
            <SessionSaid said={session?.said} />
            <AgentRenderer
              app={app}
              target={serverUrl ? 'local' : 'datalayer'}
              {...(serverUrl ? { serverUrl } : {})}
              {...(serverUrl && embedToken ? { embedToken } : {})}
              instance={instance}
              // The host's accent and face over the agent's own, inside
              // its conversation too, in the embed's mode.
              themeOverrides={themeOverrides}
              colorMode={colorMode}
              {...(themeVariant ? { themeVariant } : {})}
              // The window draws its face, its name and close.
              hideChatHeader
              // Mounted closed: the caret goes in when the window opens.
              autoFocusPrompt={false}
              onPresence={onPresence}
              onSaying={onSaying}
              plugins={workspacePlugins}
              {...(session?.thread ? { thread: session.thread } : {})}
              {...(language ? { language } : {})}
              {...rendered}
            />
          </>
        ),
        presence,
        saying: said.saying,
        answering: said.answering,
      }}
    />
  );
}

/**
 * Overlays — menus, dialogs — drawn inside the embed's own root, under the
 * theme's element, so that they wear its theme: what the element asks for,
 * since Primer's own portal root is in the host's `<body>`, outside the
 * shadow root and its styles.
 */
function OwnPortalRoot(): JSX.Element {
  const ref = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (ref.current) {
      registerPortalRoot(ref.current);
    }
  }, []);
  return <div ref={ref} className="datalayer-agent-portal" />;
}

/** The visitor's system mode, followed while it changes. */
function useSystemMode(): 'light' | 'dark' {
  const query =
    typeof window !== 'undefined' && typeof window.matchMedia === 'function'
      ? window.matchMedia('(prefers-color-scheme: dark)')
      : null;
  const [dark, setDark] = useState(Boolean(query?.matches));
  useEffect(() => {
    if (!query) {
      return undefined;
    }
    const follow = () => setDark(query.matches);
    query.addEventListener?.('change', follow);
    return () => query.removeEventListener?.('change', follow);
  }, [query]);
  return dark ? 'dark' : 'light';
}

/** The agent's theme (`agent` unless it names one), with its (or the host's) accent and face. */
export function EmbedThemed({
  accent,
  colorMode,
  font,
  variant,
  children,
  style,
}: {
  accent?: AgentAccent;
  colorMode: 'light' | 'dark';
  font?: string;
  variant: AgentThemeVariant;
  children: ReactNode;
  style?: CSSProperties;
}): JSX.Element {
  const themeStyles = useMemo(
    () => embedThemeStyles({ accent, font, variant }),
    [accent, font, variant],
  );
  return (
    /*
     * Marked as themed above the provider, so that the provider counts
     * itself nested and leaves the host's <body> and Primer's portal root
     * alone: it would otherwise write the theme's tokens, colour and face on
     * the host's page. A wrapper of no box.
     */
    <div data-color-mode={colorMode} style={{ display: 'contents' }}>
      <DatalayerThemeProvider
        colorMode={colorMode}
        theme={getThemeConfig(variant).primerTheme}
        themeStyles={themeStyles}
        baseStyles={style}
      >
        {children}
      </DatalayerThemeProvider>
    </div>
  );
}

export function EmbeddedAgent({
  app,
  mode,
  accent,
  colorMode,
  font,
  language,
  serverUrl,
  instance,
  embedToken,
  visitors,
  runAsAnonymous = false,
  maxTurns,
  signInUrl,
  onSignIn,
  callToAction,
  speech,
  kept,
  agentId,
  thread,
  followHost = false,
  renderer: extras,
  height = 640,
  ownPortal = false,
  plugins = NO_PLUGINS,
  host,
  resume = true,
}: EmbeddedAgentProps): JSX.Element {
  const shownAs = mode ?? app.deployment.embedded?.mode ?? 'inline';
  // Inline, the page is bridged here; in a bubble, a panel or the assistant,
  // `AgentFloating` bridges it itself. Bridged twice, every window message of a
  // turn reached the page twice.
  const bridge = useHostBridge(app, shownAs === 'inline' ? host : undefined);
  // Where a visitor without an account runs it, and where its voice
  // runs: one object, so that the renderer never reads a change.
  // A visitor's limited preview with it.
  const anonymous = Boolean(visitors && runAsAnonymous);
  const { plugins: ownPlugins, ...extrasRest } = extras ?? {};
  const extrasKey = JSON.stringify(extrasRest);
  const renderer = useMemo(
    () =>
      visitors || speech || kept || thread || extrasKey !== '{}'
        ? {
            ...extrasRest,
            ...(visitors ? { datalayerVisitors: visitors } : {}),
            // A person's own agent on its runtime: nothing launched.
            ...(kept && !visitors
              ? { datalayerOnRuntime: kept, ...(agentId ? { agentId } : {}) }
              : {}),
            ...(thread ? { thread } : {}),
            ...(anonymous
              ? {
                  runAsAnonymous: true,
                  ...(maxTurns ? { maxTurns } : {}),
                  ...(signInUrl ? { signInUrl } : {}),
                  ...(onSignIn ? { onSignIn } : {}),
                  ...(callToAction ? { callToAction } : {}),
                }
              : {}),
            ...(speech ? { speech } : {}),
          }
        : undefined,
    [
      visitors,
      speech,
      anonymous,
      maxTurns,
      signInUrl,
      onSignIn,
      callToAction,
      kept,
      agentId,
      thread,
      // By content: a host that writes them inline hands a new object each render.
      extrasKey,
    ],
  );
  const workspacePlugins = useWorkspacePlugins(bridge.plugins, ownPlugins);
  const keptSession = useEmbedSession({
    app,
    serverUrl,
    embedToken,
    agentId,
    resume,
  });
  // Window messages from the page, on the host's own server.
  const session = useWindowPort({
    serverUrl,
    embedToken,
    agentId,
    session: keptSession,
    host,
  });
  const system = useSystemMode();
  // In the host's theme (a React host's `Agent`): the page's, unless
  // the agent names one or the host says a mode or a face.
  const hostThemed = followHost && !app.interface.theme && !colorMode && !font;
  // The theme the agent names, `agent` when none; its mode
  // the host's, else the agent's, else the visitor's system's.
  const variant = app.interface.theme?.variant ?? 'agent';
  const asked = colorMode ?? app.interface.theme?.mode ?? 'auto';
  const resolvedMode = asked === 'auto' ? system : asked;
  const view = floatingViewOf(shownAs);
  const worn = accent ?? app.interface.accent;
  const themeOverrides = useMemo(
    () => embedThemeOverrides({ accent: worn, font, variant }),
    [worn, font, variant],
  );
  // In the host's theme, the host's accent alone over it, in both modes;
  // the agent's own the renderer lays itself.
  const hostAccent = useMemo(
    () =>
      accent
        ? {
            light: themeAccentVars(accent, 'light'),
            dark: themeAccentVars(accent, 'dark'),
          }
        : undefined,
    [accent],
  );
  const named = JSON.stringify(app.interface.avatar ?? null);
  const assistant = useMemo(
    () =>
      view === 'assistant' ? embedAssistantCharacter(app, plugins) : undefined,
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [view, named, plugins],
  );
  if (assistant && 'problem' in assistant) {
    return (
      <p role="status" className="datalayer-agent-said">
        {assistant.problem}
      </p>
    );
  }
  const character = assistant?.character;
  /*
   * Inline: the renderer, its session picked up again. In its own
   * theme, the host's accent and face over the agent's inside its
   * conversation, in the embed's mode — the host's or its visitor's
   * system's, not a Datalayer setting; in the host's, the page's theme
   * with the agent's accent (or the host's) laid over it.
   */
  const inline = !session.ready ? null : (
    <>
      <SessionSaid said={session.said} />
      <AgentRenderer
        app={app}
        target={serverUrl ? 'local' : 'datalayer'}
        {...(serverUrl ? { serverUrl } : {})}
        // Only on the host's server: a Datalayer runtime is launched with
        // a person's credentials, which an embed token never stands for.
        {...(serverUrl && embedToken ? { embedToken } : {})}
        // A visitor without an account, on the agent's own runtime; a
        // person's own agent on its runtime.
        {...(renderer ?? {})}
        instance={instance}
        {...(hostThemed
          ? hostAccent
            ? { themeOverrides: hostAccent }
            : {}
          : { themeOverrides, colorMode: resolvedMode, themeVariant: variant })}
        // What the page gives it, and what it tells the page, and
        // the host's own plugins in its workspace.
        plugins={workspacePlugins}
        onPresence={bridge.onPresence}
        onSaying={bridge.onSaying}
        // Its session, picked up again after a reload.
        {...(session.thread ? { thread: session.thread } : {})}
        // The visitor's language, when the host says it.
        {...(language ? { language } : {})}
        // In someone else's page: the caret stays where the reader is, or
        // the page scrolls down to the embed as it loads.
        autoFocusPrompt={false}
      />
    </>
  );
  if (hostThemed && !view) {
    return (
      <ChatLanguage language={language}>
        <div
          className="datalayer-agent-inline"
          style={{
            height,
            width: '100%',
            flex: '1 1 auto',
            minWidth: 0,
            display: 'flex',
            flexDirection: 'column',
            minHeight: 0,
          }}
        >
          {ownPortal ? <OwnPortalRoot /> : null}
          {inline}
        </div>
      </ChatLanguage>
    );
  }
  return (
    <ChatLanguage language={language}>
      <EmbedThemed
        accent={worn}
        colorMode={resolvedMode}
        font={font}
        variant={variant}
        style={
          view
            ? // Floating: nothing in the page's flow, nothing painted behind.
              { backgroundColor: 'transparent' }
            : { height, display: 'flex', flexDirection: 'column' }
        }
      >
        {ownPortal ? <OwnPortalRoot /> : null}
        {view ? (
          <AgentFloating
            app={app}
            view={view}
            serverUrl={serverUrl}
            instance={instance}
            embedToken={embedToken}
            colorMode={resolvedMode}
            themeVariant={variant}
            themeOverrides={themeOverrides}
            character={character}
            host={host}
            session={session}
            {...(renderer || ownPlugins
              ? {
                  renderer: {
                    ...(renderer ?? {}),
                    ...(ownPlugins ? { plugins: ownPlugins } : {}),
                  },
                }
              : {})}
            {...(language ? { language } : {})}
          />
        ) : (
          inline
        )}
      </EmbedThemed>
    </ChatLanguage>
  );
}

export default EmbeddedAgent;
