/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The page told which of an agent's plugins its runtime holds.
 *
 * The agent's page plugin requires the runtime's plugin of the same
 * name (`requiredBackendPlugins`). Reactor stands such a plugin down while
 * the plugin it requires is not running, and brings it back when it is — but
 * only a host that says what runs can make that true. Every place an
 * agent appears draws it with `AgentRenderer`, so this is said once, for
 * all of them — the Studio's Preview, its address, an embed, the browser
 * alone:
 *
 * - on a runtime, Reactor's `useBackendPluginStream` follows the runtime's
 *   `/api/v1/agents/<id>/plugins/state` (and its stream): the page's plugin
 *   stands down when the runtime no longer holds the agent, and comes
 *   back when it does;
 * - with no runtime — the browser alone, or one still starting — the page is
 *   its own runtime, and the pair is whole: nothing stands down, nothing is
 *   blank.
 *
 * An agent whose components are files of its folder has
 * its page side in its package, installed beside the server that runs it:
 * once on a runtime, the page reads it there with Reactor's
 * `bootstrapExtensions` (`<base>/plugins/frontend-extensions`) and installs
 * it into the running platform — the extension `agent-app-<id>`, the
 * agent's, its page-side plugin saying where the folder's files are
 * (`AgentAgentFiles`). A runtime with no package of it answers nothing, and its
 * components say so.
 *
 * A plugin of its own, with no backend requirement, so that it keeps
 * listening while the agent's plugin is stood down. It renders nothing.
 *
 * @module agents/agents/AgentRuntimePlugins
 */

import { useCallback, useEffect } from 'react';
import {
  bootstrapExtensions,
  definePlugin,
  type ReactorPlugin,
} from '@datalayer/reactor';
import {
  useBackendPluginStream,
  useReactorPlatform,
  useRegisterReactor,
  useSignalValue,
  type BackendPluginState,
} from '@datalayer/reactor/react';
import {
  IDLE_SANDBOX_SNAPSHOT_SIGNAL,
  IDLE_SANDBOX_TARGET_SIGNAL,
  AgentSlots,
} from '../core';
import { useOptionalSandboxService } from '../plugins/agents/useSandboxService';
import {
  agentPluginName,
  agentPluginsBase,
  agentRuntimeOf,
} from './pluginPair';

export const AGENT_RUNTIME_PLUGIN_NAME = '@datalayer/agent-plugin-app-runtime';

/** A host's answer to "is this runtime plugin running?", from a list. */
const runningOf =
  (names: readonly string[]) =>
  (name: string): boolean =>
    names.includes(name);

/** Follows the agent's runtime, and tells the page what it holds. */
export function AgentRuntimePlugins({
  appId,
  pageSide = false,
}: {
  appId: string;
  /** Its page side is packaged, to be read from its runtime. */
  pageSide?: boolean;
}): null {
  const reactor = useReactorPlatform();
  const registerReactor = useRegisterReactor();
  const service = useOptionalSandboxService();
  const target = useSignalValue(service?.target ?? IDLE_SANDBOX_TARGET_SIGNAL);
  const snapshot = useSignalValue(
    service?.snapshot ?? IDLE_SANDBOX_SNAPSHOT_SIGNAL,
  );
  const runtime = agentRuntimeOf({
    target,
    snapshot,
    serverUrl: service?.serverUrl,
  });
  const name = agentPluginName(appId);

  // No runtime: the page is its own, and the pair is whole.
  useEffect(() => {
    if (runtime) {
      return;
    }
    registerReactor(reactor, runningOf([name]));
    void reactor.setBackendPlugins([name]);
  }, [reactor, runtime, name, registerReactor]);

  // On one: what it says, for the slots gated on it too.
  const onState = useCallback(
    (state: BackendPluginState) =>
      registerReactor(
        reactor,
        runningOf(
          state.plugins
            .filter(plugin => plugin.enabled)
            .map(plugin => plugin.name),
        ),
      ),
    [reactor, registerReactor],
  );
  useBackendPluginStream(
    runtime ? agentPluginsBase(runtime, appId) : undefined,
    {
      onState,
    },
  );

  // Its packaged page side, installed from its runtime: the
  // agent's extension only, whatever else the server holds.
  useEffect(() => {
    if (!runtime || !pageSide) {
      return;
    }
    let current = true;
    void bootstrapExtensions(agentPluginsBase(runtime, appId)).then(found => {
      for (const extension of found.filter(item => item.name === name)) {
        if (current) {
          void reactor.install(extension);
        }
      }
    });
    return () => {
      current = false;
    };
  }, [reactor, runtime, appId, name, pageSide]);
  return null;
}

/** The plugin that follows an agent's runtime for its page. */
export function defineAgentRuntimePlugin(
  appId: string,
  { pageSide = false }: { pageSide?: boolean } = {},
): ReactorPlugin<Record<string, never>, unknown, unknown> {
  const Follow = () => (
    <AgentRuntimePlugins appId={appId} pageSide={pageSide} />
  );
  return definePlugin({
    name: AGENT_RUNTIME_PLUGIN_NAME,
    displayName: 'Its runtime',
    description:
      'Tells the agent’s page which of its plugins its runtime holds.',
    octicon: 'server',
    build: () => ({
      components: [
        {
          slot: AgentSlots.status,
          id: 'app-runtime-plugins',
          Component: Follow as never,
        },
      ],
    }),
  }) as unknown as ReactorPlugin<Record<string, never>, unknown, unknown>;
}
