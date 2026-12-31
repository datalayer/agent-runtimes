/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * `@datalayer/agent-plugin-mcp-apps` — MCP Apps, drawn in the conversation.
 *
 * An MCP server ships an interface with a tool (the `io.modelcontextprotocol/ui`
 * extension): the tool's `_meta.ui.resourceUri` names a `ui://` page. The
 * runtime hands a call's app to the page as a display beside the result
 * (`application/vnd.datalayer.mcp-app+json`: the server, the page's address,
 * the tool's input and its whole result), and this plugin draws it where the
 * tool call is: in a sandboxed frame, on the MCP Apps SDK's `AppBridge`.
 *
 * What the app then asks goes to the server it came from, through the
 * runtime, and to nothing else (`./relay`, `./bridge`). A tool call an app
 * makes is its person's act: the runtime decides it as any tool call of the
 * agent, in the session the app is drawn in.
 *
 * In the preset: an agent with an MCP server that ships apps needs no host
 * code. The host says once where its sandbox proxy is served
 * (`configureMcpAppsSandbox`); where it did not, or the page cannot be read,
 * the tool's result is drawn as the chat draws any, with the reason under it.
 *
 * @module agents/plugins/mcp-apps
 */

import type { JSX } from 'react';
import { useEffect, useSyncExternalStore } from 'react';
import { contribution, definePlugin } from '@datalayer/reactor';
import type { ReactorPlugin } from '@datalayer/reactor';
import { Renderers } from '@datalayer/reactor/ui';
import type { Display } from '@datalayer/reactor/ui';
import {
  defineRenderer,
  type RendererProps,
} from '@datalayer/reactor/ui/react';
import { useIAMStore } from '@datalayer/core/lib/state/substates/IAMState';
import { Text } from '@primer/react';
import type { ToolCallRenderContext } from '../../../types/chat';
import {
  agentServerOf,
  AgentSlots,
  type AgentWorkspaceContext,
} from '../../core';
import { NO_SUCH_AGENT, readRuntimeAgents } from '../../runtimeAgent';
import { McpAppFrame } from './lazy';
import type { McpAppData } from './McpAppFrame';
import { createAppPusher, type PushRule } from './push';
import type { SessionChange } from '../../../chat/base/sessionChanges';
import {
  forgetAppPages,
  openInNewTab,
  relayOf,
  type McpAppRelay,
  type McpAppsRuntime,
  type McpAppsRuntimeSource,
} from './relay';

export const MCP_APPS_PLUGIN_NAME = '@datalayer/agent-plugin-mcp-apps';

/** The display type this plugin draws: a tool call's MCP App. */
export const MCP_APP_TYPE = 'application/vnd.datalayer.mcp-app+json';

/** The app in a display's data, or nothing when it does not read as one. */
export function appOf(display: Display): McpAppData | undefined {
  const data = display.data ?? {};
  const { serverId, resourceUri, toolName, toolInput, result } = data;
  if (
    typeof serverId !== 'string' ||
    !serverId ||
    typeof resourceUri !== 'string' ||
    !resourceUri.startsWith('ui://')
  ) {
    return undefined;
  }
  return {
    serverId,
    resourceUri,
    toolName: typeof toolName === 'string' ? toolName : '',
    toolInput:
      toolInput && typeof toolInput === 'object' && !Array.isArray(toolInput)
        ? (toolInput as Record<string, unknown>)
        : {},
    result,
  };
}

/** Where a workspace's agent runs and the session it is in, as the relay asks it. */
export type McpAppsWorkspace = {
  serverUrl: string;
  agentId: string;
  /** The session under way: the conversation the host continued, or the thread the chat sent on. */
  sessionUid?: string;
  token?: string;
};

/**
 * The runtime of a workspace, found when an app is first drawn.
 *
 * An agent that keeps sessions has a ULID, and its thread is its session:
 * what an app asks is decided there. An agent the runtime lists without one
 * keeps no sessions: it is the runtime's own, asked by its name. A runtime
 * that could not be asked, or does not list the agent yet, is no answer:
 * the app is told so, and the runtime is asked again for the next one.
 */
export function runtimeSourceOf(
  workspace: McpAppsWorkspace,
  fetcher?: typeof fetch,
): McpAppsRuntimeSource {
  let found: Promise<McpAppsRuntime> | undefined;
  const base: McpAppsRuntime = {
    serverUrl: workspace.serverUrl,
    agentId: workspace.agentId,
    ...(workspace.token ? { token: workspace.token } : {}),
    ...(fetcher ? { fetcher } : {}),
  };
  return () => {
    if (!found) {
      const { sessionUid } = workspace;
      const asked: Promise<McpAppsRuntime> = !sessionUid
        ? Promise.resolve(base)
        : readRuntimeAgents({
            baseUrl: workspace.serverUrl,
            token: workspace.token,
            fetcher,
          }).then(entries => {
            const entry = entries.find(each => each.id === workspace.agentId);
            if (!entry) {
              throw new Error(NO_SUCH_AGENT(workspace.agentId));
            }
            return entry.agentUid
              ? { ...base, session: { agentUid: entry.agentUid, sessionUid } }
              : base;
          });
      found = asked;
      // Not kept: the session's routes are never given up for the runtime's
      // own because it could not be asked once.
      asked.catch(() => {
        if (found === asked) {
          found = undefined;
        }
      });
    }
    return found;
  };
}

export type McpAppsPluginOptions = {
  /**
   * The runtime the apps are relayed through, for a host that draws a chat
   * outside the Agent workspace: the workspace's own otherwise.
   */
  runtime?: McpAppsRuntimeSource;
  /** Say something as the person, for such a host. */
  say?: (text: string) => boolean;
  /**
   * What changed in the session, for such a host: it follows its own chat
   * and says each change here (`subscribe` answers its unsubscribe). The
   * workspace's own channel (`workspace.sessionChanges`) otherwise.
   */
  changes?: (listener: (change: SessionChange) => void) => () => void;
  /**
   * What each app's page shows of a session and how it is read again, by
   * page: the agent teams' own pages when unsaid (`TEAM_APP_RULES`).
   */
  pushRules?: Readonly<Record<string, PushRule>>;
};

let counter = 0;

/**
 * An instance of the plugin.
 *
 * As the surfaces' plugin does, it keeps a silent component in the chat's
 * title-bar slot, which draws nothing and holds what the workspace it is in
 * says of its agent: its runtime, its session, its `send`.
 */
export function createMcpAppsPlugin(
  options: McpAppsPluginOptions = {},
): ReactorPlugin<Record<string, never>, unknown, unknown> {
  const id = `mcp-apps-${(counter += 1)}`;
  let currentSend:
    | ((
        message: string,
        forwardedProps?: Record<string, unknown>,
      ) => string | void)
    | undefined;
  let source: McpAppsRuntimeSource | undefined = options.runtime;
  let relays = new Map<string, McpAppRelay>();
  // Hands a drawn app its new result when the session changed what it
  // shows: idle, with no timer, until a change is said.
  const pusher = createAppPusher({ rules: options.pushRules });
  const pushes = { drawn: pusher.drawn };
  const listeners = new Set<() => void>();
  const subscribe = (listener: () => void): (() => void) => {
    listeners.add(listener);
    return () => listeners.delete(listener);
  };
  const setSource = (next: McpAppsRuntimeSource | undefined): void => {
    if (next === source) {
      return;
    }
    source = next;
    relays = new Map();
    // Another runtime or another session: another conversation's refusals.
    pusher.forget();
    listeners.forEach(listener => listener());
  };
  /** One relay for a server, for as long as the runtime is the same. */
  const relayFor = (
    of: McpAppsRuntimeSource,
    serverId: string,
  ): McpAppRelay => {
    let relay = relays.get(serverId);
    if (!relay) {
      relay = relayOf(of, serverId);
      relays.set(serverId, relay);
    }
    return relay;
  };
  const say = (text: string): boolean => {
    if (options.say) {
      return options.say(text);
    }
    if (!currentSend) {
      return false;
    }
    // The chat answers why it could not send, when it could not.
    return !currentSend(text);
  };
  function Capture({
    workspace,
  }: {
    workspace?: AgentWorkspaceContext;
  }): JSX.Element | null {
    const token = useIAMStore(state => state.token) ?? '';
    const workspaceSend = workspace?.viewControls.send;
    const serverUrl = workspace
      ? agentServerOf(workspace.sandbox, workspace.serverUrl)
      : undefined;
    const agentId = workspace?.agentId;
    const sessionUid =
      workspace?.conversationId || workspace?.thread || undefined;
    const hear = options.changes ?? workspace?.sessionChanges?.subscribe;
    // The session's changes, heard for as long as this chat is drawn.
    useEffect(() => hear?.(pusher.changed), [hear]);
    useEffect(() => {
      currentSend = workspaceSend;
      return () => {
        if (currentSend === workspaceSend) {
          currentSend = undefined;
        }
      };
    }, [workspaceSend]);
    // A sign-out, or another person signing in: what the one before read is forgotten.
    useEffect(() => () => forgetAppPages(), [token]);
    useEffect(() => {
      if (options.runtime || !serverUrl || !agentId) {
        return;
      }
      const mine = runtimeSourceOf({ serverUrl, agentId, sessionUid, token });
      setSource(mine);
      return () => {
        if (source === mine) {
          setSource(undefined);
        }
      };
    }, [serverUrl, agentId, sessionUid, token]);
    return null;
  }

  function App({
    display,
    context,
  }: RendererProps<ToolCallRenderContext>): JSX.Element {
    const runtime = useSyncExternalStore(
      subscribe,
      () => source,
      () => source,
    );
    // What a host that cannot draw the app shows: the chat's own row for
    // the call, or the result's words.
    const fallback = context?.defaultUI ?? (
      <Text sx={{ whiteSpace: 'pre-wrap' }}>{display.text}</Text>
    );
    const app = appOf(display);
    if (!app || !runtime || context?.status === 'error') {
      return <>{fallback}</>;
    }
    return (
      <McpAppFrame
        key={display.id}
        app={app}
        relay={relayFor(runtime, app.serverId)}
        actions={{ say, openLink: openInNewTab }}
        fallback={fallback}
        pushes={pushes}
      />
    );
  }

  const plugin = definePlugin({
    // The plugin of a reactor by its own name; one a host adds beside it,
    // for a chat of its own, by a name of its own.
    name:
      options.runtime || options.say
        ? `${MCP_APPS_PLUGIN_NAME}-${id}`
        : MCP_APPS_PLUGIN_NAME,
    displayName: 'MCP Apps',
    description:
      'The interactive apps an MCP server ships with its tools, drawn in the conversation in a sandboxed frame.',
    octicon: 'apps',
    emoji: '\u{1F9E9}',
    contributes: [
      contribution(
        Renderers,
        defineRenderer({
          type: MCP_APP_TYPE,
          component: App,
          rank: options.runtime ? 1 : 0,
        }),
        { id },
      ),
    ],
    build() {
      return {
        components: [
          { slot: AgentSlots.chatHeader, id, Component: Capture as never },
        ],
      };
    },
  });
  return plugin as unknown as ReactorPlugin<
    Record<string, never>,
    unknown,
    unknown
  >;
}

/**
 * An instance, for a page with one workspace. The preset makes one per
 * workspace (`createMcpAppsPlugin()`): an instance holds its workspace's
 * runtime, session and `send`, which two chats on a page must not share.
 */
export const McpAppsPlugin = createMcpAppsPlugin();

export {
  configureMcpAppsSandbox,
  mcpAppsSandboxConfigured,
  mcpAppsSandboxUrl,
  NO_SANDBOX,
} from './sandbox';
export {
  APP_MIME_TYPE,
  forgetAppPages,
  openInNewTab,
  opensAsLink,
  pageOf,
  relayOf,
  relayUrlOf,
  RelayRefusal,
  type McpAppPage,
  type McpAppRelay,
  type McpAppsRuntime,
  type McpAppsRuntimeSource,
  type RelayMethod,
} from './relay';
export {
  createAppPusher,
  PUSH_WINDOW_MS,
  resultSignatureOf,
  TEAM_APP_RULES,
  type AppPusher,
  type AppPusherOptions,
  type AppPushes,
  type AppRead,
  type DrawnApp,
  type DrawnAppHandle,
  type PushRule,
} from './push';
export { McpAppFrame } from './lazy';
export type { McpAppData, McpAppFrameProps } from './McpAppFrame';
export default McpAppsPlugin;
