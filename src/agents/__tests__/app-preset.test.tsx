/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The preset per kind: which plugins an
 * agent's kind needs and how its workspace is laid out — a chat, a
 * widget or a worker as its agent, its page and the Canvas's blocks; a
 * decision as the page its host draws, in a workspace without a
 * conversation — and a decision drawn by the real workspace.
 */

import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, describe, expect, it } from 'vitest';
import { buildReactorFromPlugins } from '@datalayer/reactor';
import { emptyAgentspec } from '../agents/agentspec';
import { agentPreset, AgentRenderer } from '../agents/AgentRenderer';
import {
  AGENT_HOST_PAGE_VIEW,
  AGENT_PAGE_PLUGIN_NAME,
  type AgentHostPageProps,
} from '../plugins/app-page';
import { CANVAS_BLOCK_PLUGINS } from '../plugins/canvas-blocks';
import { CHAT_PLUGIN_NAME } from '../plugins/chat';
import { AgentViewType } from '../core';
import { agentPlugins } from '../presets';
import { effectiveUiOf } from '../agentUiChoices';
import { AGENT_CATALOGUE } from '../../specs/agentCatalogue';
import { AGENT_SOURCES } from '../../specs/agentSources';
import { parseAgentspec } from '../agents/agentspec';
import { listUI } from '../../specs/ui';
import type { AgentSpec } from '../../types/agentspecs';

(
  globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }
).IS_REACT_ACT_ENVIRONMENT = true;

const decision = (): AgentSpec => ({
  ...emptyAgentspec('decision'),
  id: 'pick-a-vendor',
  name: 'Pick a vendor',
  emoji: '⚖️',
});

/** A host's page: what a decision's run page is to the workspace. */
function DecisionPage({ app }: AgentHostPageProps): React.JSX.Element {
  return <div data-testid="decision-page">Deciding: {app.name}</div>;
}

/** A plugin's name, configured or not. */
const names = (plugins: unknown[]) =>
  plugins.map(
    ref =>
      (ref as { name?: string; plugin?: { name: string } }).name ??
      (ref as { plugin: { name: string } }).plugin.name,
  );

afterEach(() => {
  document.body.replaceChildren();
});

describe('the preset per kind', () => {
  it('runs a chat as its agent and the feedback its record keeps, laid out as a conversation', () => {
    const preset = agentPreset(AGENT_CATALOGUE['web-research']);
    expect(names(preset.plugins)).toEqual([
      // Its page plugin, named as its runtime's is, and what tells
      // it which of them its runtime holds.
      'agent-app-web-research',
      '@datalayer/agent-plugin-app-runtime',
      // Its code in the browser's sandbox, when it turns in the page.
      '@datalayer/agent-plugin-app-browser-sandbox-web-research',
      '@datalayer/agent-plugin-app-feedback-web-research',
      '@datalayer/agent-plugin-app-elements',
      // The Composer's button, every agent's unless it leaves it out
      // (21 November 2026).
      '@datalayer/agent-plugin-composer-portal',
      // The plugins manager's button, every agent's unless it leaves
      // it out (21 November 2026).
      '@datalayer/agent-plugin-plugin-manager',
    ]);
    expect(preset.workspace).toEqual({
      editors: false,
      showViewSelector: false,
    });
  });

  it('gives a page its plugin and the Canvas’s blocks, which are what it draws', () => {
    const preset = agentPreset(AGENT_CATALOGUE['quote-calculator']);
    const mounted = names(preset.plugins);
    expect(mounted).toContain(`${AGENT_PAGE_PLUGIN_NAME}-quote-calculator`);
    for (const blocks of names(CANVAS_BLOCK_PLUGINS)) {
      expect(mounted).toContain(blocks);
    }
    expect(preset.workspace.pageLayoutArrangement).toBe('page');
  });

  it('leaves out the blocks of a UI plugin its organization turned off', () => {
    const preset = agentPreset(AGENT_CATALOGUE['quote-calculator'], {
      pluginsOff: ['a2ui'],
    });
    expect(names(preset.plugins)).not.toContain(
      '@datalayer/agent-plugin-ui-a2ui',
    );
    expect(names(preset.plugins)).toContain(
      `${AGENT_PAGE_PLUGIN_NAME}-quote-calculator`,
    );
  });

  it('draws a decision as its host’s page, with no conversation', () => {
    const preset = agentPreset(decision(), { page: DecisionPage });
    expect(names(preset.plugins)).toEqual([
      `${AGENT_PAGE_PLUGIN_NAME}-pick-a-vendor`,
    ]);
    expect(preset.workspace.conversation).toBe(false);
    const reactor = buildReactorFromPlugins(preset.plugins);
    reactor.start();
    expect(
      reactor
        .getContributions(AgentViewType)
        .map(entry => entry.value.viewType),
    ).toEqual([AGENT_HOST_PAGE_VIEW]);
  });

  it('refuses a decision without its host’s page, in a sentence', () => {
    expect(() => agentPreset(decision())).toThrow(
      /is a decision, whose page is drawn by where it runs/,
    );
  });
});

describe('a workspace without a conversation', () => {
  it('mounts no chat, no agents and no editors', () => {
    const mounted = names(agentPlugins({ conversation: false }));
    expect(mounted).not.toContain(CHAT_PLUGIN_NAME);
    expect(
      mounted.some(name => /agents|notebook|document|models/.test(name)),
    ).toBe(false);
    expect(mounted).toContain('@datalayer/agent-plugin-shell');
  });
});

describe('a decision, on the workspace', () => {
  async function render(element: React.ReactElement) {
    const container = document.createElement('div');
    document.body.appendChild(container);
    const root = createRoot(container);
    await act(async () => root.render(element));
    // The view is loaded lazily: a turn for it to arrive.
    for (let i = 0; i < 5; i += 1) {
      await act(async () => new Promise(resolve => setTimeout(resolve, 0)));
    }
    return { container, root };
  }

  it('is its host’s page, as the one view, with no composer', async () => {
    const { container, root } = await render(
      <AgentRenderer app={decision()} page={DecisionPage} />,
    );
    expect(
      container.querySelector('[data-testid="decision-page"]')?.textContent,
    ).toBe('Deciding: Pick a vendor');
    expect(container.querySelector('textarea')).toBeNull();
    await act(async () => root.unmount());
  });

  it('says why it is not drawn when its host gave no page', async () => {
    const { container, root } = await render(
      <AgentRenderer app={decision()} />,
    );
    expect(container.textContent).toMatch(
      /Pick a vendor” is a decision, whose page is drawn by where it runs/,
    );
    await act(async () => root.unmount());
  });
});

/**
 * The UI plugins (R8) a workspace mounts for an agent: its
 * preset's plugins and the workspace's own (`agentPlugins`) as its layout
 * says, each read as the UI spec it registers under — once per agent,
 * source or UI when the spec says so (`<plugin>-<id>`).
 */
function uiDrawnWith(app: AgentSpec): Set<string> {
  const preset = agentPreset(app, { page: DecisionPage });
  const mounted = names([
    ...preset.plugins,
    ...agentPlugins({ ...preset.workspace }),
  ]);
  return new Set(
    listUI()
      .filter(spec =>
        mounted.some(name =>
          spec.per ? name.startsWith(`${spec.plugin}-`) : name === spec.plugin,
        ),
      )
      .map(spec => spec.id),
  );
}

describe('the UI plugins an agent of the catalogue lists', () => {
  // What every agent with a conversation is drawn with: the chat and
  // the plugins it comes with, the A2UI surfaces and the sign-in card idle
  // until an answer needs them.
  const everyConversation = uiDrawnWith(AGENT_CATALOGUE['web-research']);

  // The agents that say their kind (what an application was before
  // 1 December 2026).
  it.each(
    Object.keys(AGENT_CATALOGUE).filter(id => 'kind' in AGENT_SOURCES[id]),
  )('%s lists what its preset mounts for it, and nothing it does not', id => {
    // As its file says it: the catalogue's is resolved over what it extends.
    const app = parseAgentspec(AGENT_SOURCES[id]).app;
    const drawn = uiDrawnWith(app);
    // What it lists, said over what its agent lists (`effectiveUiOf`,
    // the user, 29 November 2026): its agent's UI plugins, then its own.
    // A decision has no conversation for its agent's to go in: its host's
    // page alone is drawn.
    const listed = (app.kind === 'decision' ? app.ui : effectiveUiOf(app)).map(
      choice => choice.plugin,
    );
    // Nothing it lists is left out of its workspace…
    expect(listed.filter(plugin => !drawn.has(plugin))).toEqual([]);
    // …it lists the conversation when it has one…
    expect(listed.includes('chat')).toBe(drawn.has('chat'));
    // …and every plugin its kind, layout and blocks add to a conversation's.
    expect(
      [...drawn].filter(plugin => !everyConversation.has(plugin)).sort(),
    ).toEqual(listed.filter(plugin => !everyConversation.has(plugin)).sort());
  });
});
