/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * An agent's two plugins, named once: the page's
 * plugin is `agent-app-<id>`, as its runtime's is, and requires it; the page's
 * plugins are delivered as one extension of that name; the page follows what
 * its runtime holds, and a run in the browser alone is never blank. Written
 * as a spec or round-tripped through the Canvas, an agent is the same
 * pair (the runtime's half, and the `app.py` that eject writes, in
 * `agent_runtimes/tests/test_app_plugin_pair.py`).
 */

import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  buildReactorFromPlugins,
  definePlugin,
  describePluginGraph,
  extensionNodeId,
  pluginNodeId,
  backendNodeId,
  signal,
} from '@datalayer/reactor';
import { registerReactor } from '@datalayer/reactor/react';
import {
  agentExtension,
  agentPreset,
  defineAgentPlugin,
} from '../agents/AgentRenderer';
import {
  AGENT_RUNTIME_PLUGIN_NAME,
  AgentRuntimePlugins,
} from '../agents/AgentRuntimePlugins';
import {
  agentPluginName,
  agentPluginPair,
  agentPluginsBase,
  agentRuntimeOf,
} from '../agents/pluginPair';
import { readAgentspecYaml, writeAgentspecYaml } from '../agents/yaml';
import { AgentBlueprint, AgentChatSuggestion } from '../core';
import { AGENTS_PLUGIN_NAME } from '../plugins/agents/plugin';
import { AGENT_CATALOGUE } from '../../specs/agentCatalogue';
import type { AgentSpec } from '../../types/agentspecs';

(
  globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }
).IS_REACT_ACT_ENVIRONMENT = true;

const research = AGENT_CATALOGUE['web-investigator'];
const NAME = 'agent-app-web-investigator';

/** The pair the page's plugin of an agent says. */
const pagePairOf = (app: AgentSpec) => {
  const plugin = defineAgentPlugin(app);
  return {
    name: plugin.name,
    requiredBackendPlugins: plugin.requiredBackendPlugins,
  };
};

afterEach(() => {
  vi.unstubAllGlobals();
  registerReactor(null);
  document.body.replaceChildren();
});

describe('the pair, named once', () => {
  it('is the agent’s name on both tiers, each declaring the other', () => {
    expect(agentPluginName('web-investigator')).toBe(NAME);
    expect(agentPluginPair('web-investigator')).toEqual({
      page: { name: NAME, requiredBackendPlugins: [NAME] },
      server: { name: NAME, frontendDependencies: [NAME] },
      extension: NAME,
    });
    expect(pagePairOf(research)).toEqual(agentPluginPair(research.id).page);
  });

  it('delivers the page’s plugins as one extension of that name, the runtime’s too', () => {
    const preset = agentPreset(research);
    const reactor = buildReactorFromPlugins([
      agentExtension(research, research, preset.plugins),
    ]);
    expect(reactor.listExtensions()).toEqual([NAME]);
    expect(reactor.getExtensionManifest(NAME)).toMatchObject({
      displayName: research.name,
      emoji: research.emoji,
    });
    expect(reactor.getManifest(NAME)?.extension).toBe(NAME);
    expect(reactor.getManifest(AGENT_RUNTIME_PLUGIN_NAME)?.extension).toBe(
      NAME,
    );
    // The graph draws one agent: its extension groups both tiers, and
    // each plugin of the pair names the other.
    const graph = describePluginGraph(reactor, {
      plugins: [{ name: NAME, extension: NAME, frontend_dependencies: [NAME] }],
    });
    const edge = (source: string, target: string) =>
      graph.edges.find(e => e.source === source && e.target === target)?.kind;
    expect(edge(extensionNodeId(NAME), pluginNodeId(NAME))).toBe('groups');
    expect(edge(extensionNodeId(NAME), backendNodeId(NAME))).toBe('groups');
    expect(edge(pluginNodeId(NAME), backendNodeId(NAME))).toBe(
      'requires-backend',
    );
    expect(edge(backendNodeId(NAME), pluginNodeId(NAME))).toBe(
      'requires-frontend',
    );
  });

  it('stands the page’s plugin down while its runtime does not hold it, and brings it back', async () => {
    const reactor = buildReactorFromPlugins(agentPreset(research).plugins);
    reactor.start();
    await reactor.whenReady();
    const blueprints = () => reactor.getContributions(AgentBlueprint);
    expect(blueprints()).toHaveLength(1);
    await reactor.setBackendPlugins([]);
    expect(blueprints()).toHaveLength(0);
    expect(reactor.getContributions(AgentChatSuggestion)).toHaveLength(0);
    // What tells it so is not stood down with it.
    expect(reactor.getManifest(AGENT_RUNTIME_PLUGIN_NAME)?.activated).toBe(
      true,
    );
    await reactor.setBackendPlugins([NAME]);
    expect(blueprints()).toHaveLength(1);
  });
});

describe('the runtime a page follows', () => {
  const running = { state: 'running' as const };

  it('is none in the browser alone, nor while one starts', () => {
    expect(
      agentRuntimeOf({
        target: 'browser',
        snapshot: running,
        serverUrl: 'http://x',
      }),
    ).toBeUndefined();
    expect(
      agentRuntimeOf({
        target: undefined,
        snapshot: running,
        serverUrl: 'http://x',
      }),
    ).toBeUndefined();
    expect(
      agentRuntimeOf({
        target: 'local',
        snapshot: { state: 'starting' },
        serverUrl: 'http://x',
      }),
    ).toBeUndefined();
    expect(
      agentRuntimeOf({
        target: 'datalayer',
        snapshot: { state: 'starting' },
        serverUrl: 'http://x',
      }),
    ).toBeUndefined();
  });

  it('is the runtime its agent was made on, else the server once it runs', () => {
    expect(
      agentRuntimeOf({
        target: 'datalayer',
        snapshot: { state: 'idle', agentBaseUrl: 'https://run1/agent' },
        serverUrl: '',
      }),
    ).toBe('https://run1/agent');
    expect(
      agentRuntimeOf({
        target: 'local',
        snapshot: running,
        serverUrl: 'http://x',
      }),
    ).toBe('http://x');
    expect(agentPluginsBase('https://run1/agent/', 'web research')).toBe(
      'https://run1/agent/api/v1/agents/web%20research',
    );
  });
});

describe('a host telling the page what its runtime holds', () => {
  /** A workspace with a sandbox where the test says, and the agent. */
  async function mounted(target: 'browser' | 'local') {
    const sandbox = {
      target: signal(target),
      snapshot: signal({ state: 'running' as const }),
      serverUrl: 'http://runtime',
    };
    const agents = definePlugin({
      name: AGENTS_PLUGIN_NAME,
      build: () => ({ sandbox }),
    });
    const reactor = buildReactorFromPlugins([
      agents,
      defineAgentPlugin(research),
    ]);
    reactor.start();
    await reactor.whenReady();
    registerReactor(reactor);
    const host = document.createElement('div');
    document.body.append(host);
    const root = createRoot(host);
    await act(async () => {
      root.render(<AgentRuntimePlugins appId={research.id} />);
    });
    return { reactor, root };
  }

  it('leaves a run in the browser alone whole: nothing is asked, nothing stands down', async () => {
    const fetcher = vi.fn();
    vi.stubGlobal('fetch', fetcher);
    const { reactor, root } = await mounted('browser');
    await act(async () => {
      await reactor.setBackendPlugins([]);
    });
    // Mounted again on no runtime: the page is its own, and says so.
    await act(async () => {
      root.render(<AgentRuntimePlugins appId={`${research.id}`} key="again" />);
    });
    expect(fetcher).not.toHaveBeenCalled();
    expect(reactor.getManifest(NAME)?.activated).toBe(true);
    root.unmount();
  });

  it('follows the runtime’s plugins of the agent', async () => {
    let held: string[] = [];
    const fetcher = vi.fn(async (url: string) => ({
      ok: true,
      json: async () => ({
        revision: held.length,
        plugins: held.map(name => ({ name, enabled: true, activated: true })),
      }),
      url,
    }));
    vi.stubGlobal('fetch', fetcher);
    vi.stubGlobal('EventSource', undefined);
    const { reactor, root } = await mounted('local');
    await act(async () => undefined);
    expect(fetcher).toHaveBeenCalledWith(
      'http://runtime/api/v1/agents/web-investigator/plugins/state',
    );
    expect(reactor.getManifest(NAME)?.activated).toBe(false);
    held = [NAME];
    root.unmount();
    const again = await mounted('local');
    await act(async () => undefined);
    expect(again.reactor.getManifest(NAME)?.activated).toBe(true);
    again.root.unmount();
  });
});

describe('the editors give the same pair', () => {
  it('a spec, and the spec the Canvas writes back after an edit, are one pair', () => {
    for (const app of Object.values(AGENT_CATALOGUE)) {
      if (!app.extends) {
        continue;
      }
      const text = writeAgentspecYaml(app);
      const spec = readAgentspecYaml(text);
      expect(spec.problems, app.id).toEqual([]);
      // The Canvas edits the agent and saves it into the same file.
      const edited = {
        ...spec.app,
        interface: { ...spec.app.interface, welcome: 'Edited on the Canvas.' },
      };
      const roundTripped = readAgentspecYaml(writeAgentspecYaml(edited, text));
      expect(roundTripped.problems, app.id).toEqual([]);
      expect(pagePairOf(spec.app), app.id).toEqual(
        agentPluginPair(app.id).page,
      );
      expect(pagePairOf(roundTripped.app), app.id).toEqual(
        pagePairOf(spec.app),
      );
    }
  });
});
