/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The Composer, full screen from the chat's toolbar (the user, 21 November
 * 2026: "a reactor plugin to show in a full screen portal the composer
 * (canvas, spec, python) … add that plugin to all the anonymous seed agents
 * … a new button to the agent toolbar"): its plugin is an agent UI that
 * needs no connection, the eight agents of the public home and their demos
 * name it, its button opens a labelled full-screen dialog that Escape closes,
 * giving the focus back, and the dialog shows its host's Composer when the
 * host contributes one, its own spec and Python otherwise.
 */

// @vitest-environment jsdom
import React from 'react';
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { ThemeProvider, BaseStyles } from '@primer/react';
import {
  buildReactorFromPlugins,
  definePlugin,
  type PluginRef,
} from '@datalayer/reactor';
import { registerReactor } from '@datalayer/reactor/react';
import {
  AGENT_UI_PLUGINS,
  agentUiChromeOf,
  agentUiIdsOf,
  agentUiPluginsFor,
} from '../agentUiPlugins';
import { AgentSlots } from '../core';
import { workspaceAgentPlugin } from '../agents/AgentRenderer';
import {
  COMPOSER_PORTAL_PLUGIN_NAME,
  COMPOSER_PORTAL_WORDS,
  ComposerPortalButton,
  ComposerViewProvider,
} from '../plugins/composer-portal';
import {
  ComposerSource,
  composerPython,
} from '../plugins/composer-portal/ComposerSource';
import { composedAgent } from '../plugins/composer-portal/ComposerPortal';
import { AGENT_CATALOGUE } from '../../specs/agentCatalogue';
import type { AgentSpec } from '../../types/agentspecs';

// jsdom has no ResizeObserver, which Primer's dialog sizes its body with.
if (!('ResizeObserver' in globalThis)) {
  (globalThis as { ResizeObserver?: unknown }).ResizeObserver = class {
    observe(): void {}
    unobserve(): void {}
    disconnect(): void {}
  };
}

afterEach(() => {
  cleanup();
  registerReactor(null);
});

/** The agents of the public home, and their demos. */
const SEED_AGENTS: Record<string, string> = {
  marketer: 'marketer-anonymous-shared',
  shopper: 'shopper-anonymous-shared',
  accountant: 'accountant-anonymous-shared',
  traveller: 'traveller-anonymous-shared',
  terra: 'terra-anonymous-shared',
  'steward-aws': 'aws-steward-anonymous-shared',
  'data-analyst': 'data-analyst-anonymous-shared',
  'functional-analyst': 'functional-analyst-anonymous-shared',
};

const themed = (node: React.ReactNode) => (
  <ThemeProvider>
    <BaseStyles>{node}</BaseStyles>
  </ThemeProvider>
);

function withPlatform(plugins: PluginRef[]) {
  const reactor = buildReactorFromPlugins(plugins);
  registerReactor(reactor);
  act(() => {
    reactor.start();
  });
  return reactor;
}

describe('the Composer’s plugin', () => {
  it('is an agent UI a visitor has, in the toolbar by default', () => {
    const entry = AGENT_UI_PLUGINS['composer-portal'];
    expect(entry.needsConnection).toBe(false);
    const [plugin] = agentUiPluginsFor(['composer-portal'], {
      anonymous: true,
    });
    expect((plugin as { name: string }).name).toBe(COMPOSER_PORTAL_PLUGIN_NAME);
    expect(
      agentUiChromeOf(['composer-portal'], { anonymous: true }).toolbar,
    ).toEqual(['composer-portal']);
  });

  it.each(Object.entries(SEED_AGENTS))(
    'is named by %s and by its demo %s',
    (agent, demo) => {
      expect(agentUiIdsOf(agent)).toContain('composer-portal');
      expect(AGENT_CATALOGUE[demo].ui.map(choice => choice.plugin)).toContain(
        'composer-portal',
      );
    },
  );
});

describe('the Composer’s button', () => {
  it('draws nothing where there is no agent to show', () => {
    const { container } = render(themed(<ComposerPortalButton />));
    expect(container.querySelector('[data-composer-portal-open]')).toBeNull();
  });

  it('opens the agent’s base agent full screen in a `Chat`, and Escape closes it, the focus back on the button', async () => {
    render(themed(<ComposerPortalButton agentSpecId="marketer" />));
    const button = screen.getByRole('button', {
      name: COMPOSER_PORTAL_WORDS.open,
    });
    expect(button.getAttribute('aria-haspopup')).toBe('dialog');
    act(() => button.click());
    const dialog = await screen.findByRole('dialog');
    expect(dialog.getAttribute('aria-labelledby')).toBeTruthy();
    expect(
      document.getElementById(dialog.getAttribute('aria-labelledby')!)
        ?.textContent,
    ).toBe(COMPOSER_PORTAL_WORDS.title('Marketer'));
    // Its own content: no host contributed one.
    expect(
      dialog.querySelector('[data-composer-canvas="marketer"]'),
    ).toBeTruthy();
    // Escape closes it (the focus held inside it is Primer's trap, which
    // jsdom cannot lay out: the browser check proves it).
    fireEvent.keyDown(dialog, { key: 'Escape' });
    expect(screen.queryByRole('dialog')).toBeNull();
    await waitFor(() => expect(document.activeElement).toBe(button));
  });

  it('shows the workspace’s agent, drawn by its host’s Composer when it contributes one', async () => {
    const app = AGENT_CATALOGUE['terra-anonymous-shared'];
    const hosted: string[] = [];
    const HostComposer = ({ app: shown }: { app: AgentSpec }) => {
      hosted.push(shown.id);
      return <p data-host-composer="">{shown.name}</p>;
    };
    withPlatform([
      workspaceAgentPlugin(app, app),
      definePlugin({
        name: 'host-composer',
        build: () => ({
          components: [
            {
              id: 'host-composer',
              slot: AgentSlots.composerView,
              Component: HostComposer as never,
            },
          ],
        }),
      }) as PluginRef,
    ]);
    render(themed(<ComposerPortalButton />));
    act(() =>
      screen.getByRole('button', { name: COMPOSER_PORTAL_WORDS.open }).click(),
    );
    const dialog = await screen.findByRole('dialog');
    expect(
      dialog.querySelector('[data-composer-portal="terra-anonymous-shared"]'),
    ).toBeTruthy();
    expect(dialog.querySelector('[data-host-composer]')?.textContent).toBe(
      app.name,
    );
    expect(dialog.querySelector('[data-composer-canvas]')).toBeNull();
    expect(hosted).toContain('terra-anonymous-shared');
  });

  it('shows the view its host hands through the context where no workspace hosts the chat', async () => {
    const HostView = ({ app }: { app: AgentSpec }) => (
      <p data-context-composer="">{app.id}</p>
    );
    render(
      themed(
        <ComposerViewProvider value={HostView}>
          <ComposerPortalButton agentSpecId="terra" />
        </ComposerViewProvider>,
      ),
    );
    act(() =>
      screen.getByRole('button', { name: COMPOSER_PORTAL_WORDS.open }).click(),
    );
    const dialog = await screen.findByRole('dialog');
    expect(dialog.querySelector('[data-context-composer]')?.textContent).toBe(
      'terra',
    );
    expect(dialog.querySelector('[data-composer-canvas]')).toBeNull();
  });

  it('closes with its close button', async () => {
    const app = AGENT_CATALOGUE['marketer-anonymous-shared'];
    withPlatform([workspaceAgentPlugin(app, app)]);
    render(themed(<ComposerPortalButton />));
    act(() =>
      screen.getByRole('button', { name: COMPOSER_PORTAL_WORDS.open }).click(),
    );
    const dialog = await screen.findByRole('dialog');
    const close = within(dialog).getByRole('button', { name: 'Close' });
    act(() => close.click());
    expect(screen.queryByRole('dialog')).toBeNull();
  });
});

describe('the Composer’s own content', () => {
  it('reads the agent on the Composer’s own editors: its Canvas, its YAML and its Python, read only', async () => {
    const app = AGENT_CATALOGUE['marketer-anonymous-shared'];
    const { container } = render(themed(<ComposerSource app={app} />));
    const canvas = container.querySelector(
      '[data-composer-canvas="marketer-anonymous-shared"]',
    );
    expect(canvas).toBeTruthy();
    // The Canvas editor, loaded on first view, as a picture: its graph and its panels
    // (React Flow lays its nodes out in a browser; the browser check proves them).
    await waitFor(
      () =>
        expect(
          canvas!.querySelector('[data-designer-mock] [data-designer-graph]'),
        ).toBeTruthy(),
      { timeout: 10_000 },
    );
    act(() => screen.getByRole('button', { name: 'YAML' }).click());
    const yaml = container.querySelector('[data-composer-code="yaml"]');
    await waitFor(() =>
      expect(yaml?.querySelector('[data-agent-yaml-editor]')).toBeTruthy(),
    );
    expect(yaml?.textContent).toContain('id: marketer-anonymous-shared');
    // Read only: no checks under the text, which is not being written.
    expect(yaml?.querySelector('[role="status"]')).toBeNull();
    act(() => screen.getByRole('button', { name: 'Python' }).click());
    const python = container.querySelector('[data-composer-code="python"]');
    await waitFor(() =>
      expect(
        python?.querySelector('[data-agent-python-editor="app.py"]'),
      ).toBeTruthy(),
    );
    expect(python?.textContent).toContain('Agent');
    expect(screen.getByText(COMPOSER_PORTAL_WORDS.pythonEjected)).toBeTruthy();
  }, 30_000);

  it('knows the Python of the catalogue’s agents only', () => {
    expect(composerPython({ id: 'marketer-anonymous-shared' }).how).toBe(
      'ejected',
    );
    expect(composerPython({ id: 'nobody-of-the-catalogue' })).toEqual({
      code: null,
      how: 'none',
    });
  });

  it('shows the workspace’s agent, else the chat’s agent as one', () => {
    const app = AGENT_CATALOGUE['shopper-anonymous-shared'];
    expect(composedAgent(app, 'marketer')).toBe(app);
    expect(composedAgent(undefined, 'marketer')?.id).toBe('marketer');
    expect(composedAgent(undefined, undefined)).toBeUndefined();
  });
});
