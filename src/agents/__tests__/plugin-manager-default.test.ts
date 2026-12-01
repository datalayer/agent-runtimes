/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The plugins manager's button on every agent (the user, 21 November
 * 2026: "all our apps should render with that plugin"), listed in its `ui`
 * or not, unless its spec leaves it out (`interface.plugin_manager_disabled`):
 * what `agentPreset` mounts, what its document keeps, what the checks refuse.
 */

import { describe, expect, it } from 'vitest';
import { agentPreset } from '../agents/AgentRenderer';
import {
  PLUGIN_MANAGER,
  drawnUiOf,
  dumpAgentspec,
  emptyAgentspec,
  parseAgentspec,
  uiProblems,
} from '../agents/agentspec';
import { checkAgentspec } from '../agents/checks';
import { PLUGIN_MANAGER_PLUGIN_NAME } from '../plugins/plugin-manager';
import { AGENT_CATALOGUE } from '../../specs/agentCatalogue';
import type { AgentSpec } from '../../types/agentspecs';

const names = (plugins: unknown[]) =>
  plugins.map(ref => (ref as { name: string }).name);

const leftOut = (app: AgentSpec): AgentSpec => ({
  ...app,
  interface: { ...app.interface, pluginManagerDisabled: true },
});

const research = (): AgentSpec => AGENT_CATALOGUE['web-research'];

describe('the plugins manager’s button, every agent’s', () => {
  it('is drawn for every agent of the catalogue but a decision, last', () => {
    for (const app of Object.values(AGENT_CATALOGUE)) {
      expect(
        app.ui.map(choice => choice.plugin),
        app.id,
      ).not.toContain(PLUGIN_MANAGER);
      const drawn = drawnUiOf(app);
      if (app.kind === 'decision') {
        expect(drawn, app.id).toEqual(app.ui);
      } else {
        expect(drawn.at(-1), app.id).toEqual({ plugin: PLUGIN_MANAGER });
      }
    }
  });

  it('is mounted by the preset, for the person and for a visitor, once', () => {
    for (const visitor of [false, true]) {
      const mounted = names(agentPreset(research(), { visitor }).plugins);
      expect(
        mounted.filter(name => name === PLUGIN_MANAGER_PLUGIN_NAME),
      ).toHaveLength(1);
    }
  });

  it('is drawn once for an agent that lists it, where it lists it', () => {
    const app = {
      ...research(),
      ui: [{ plugin: PLUGIN_MANAGER }, ...research().ui],
    };
    expect(drawnUiOf(app).filter(c => c.plugin === PLUGIN_MANAGER)).toEqual([
      { plugin: PLUGIN_MANAGER },
    ]);
    expect(drawnUiOf(app)[0]).toEqual({ plugin: PLUGIN_MANAGER });
    expect(
      names(agentPreset(app).plugins).filter(
        name => name === PLUGIN_MANAGER_PLUGIN_NAME,
      ),
    ).toHaveLength(1);
  });

  it('is left out by `interface.plugin_manager_disabled`', () => {
    const app = leftOut(research());
    expect(drawnUiOf(app).map(c => c.plugin)).not.toContain(PLUGIN_MANAGER);
    for (const visitor of [false, true]) {
      expect(names(agentPreset(app, { visitor }).plugins)).not.toContain(
        PLUGIN_MANAGER_PLUGIN_NAME,
      );
    }
  });

  it('is not drawn on a decision, which has no chat', () => {
    const decision = emptyAgentspec('decision');
    expect(drawnUiOf(decision)).toEqual(decision.ui);
  });

  it('stays out of the document: only leaving it out is written', () => {
    const app = emptyAgentspec('chat');
    expect(
      (dumpAgentspec(app).interface as Record<string, unknown> | undefined)
        ?.plugin_manager_disabled,
    ).toBeUndefined();
    expect(dumpAgentspec(app).ui).not.toContainEqual({
      plugin: PLUGIN_MANAGER,
    });
    const written = dumpAgentspec(leftOut(app));
    expect(written.interface).toMatchObject({ plugin_manager_disabled: true });
    expect(parseAgentspec(written).app.interface.pluginManagerDisabled).toBe(
      true,
    );
    expect(parseAgentspec(dumpAgentspec(app)).app.interface).not.toHaveProperty(
      'pluginManagerDisabled',
    );
  });

  it('is refused both listed and left out, and when said as other than true or false', () => {
    const both = leftOut({
      ...research(),
      ui: [...research().ui, { plugin: PLUGIN_MANAGER }],
    });
    expect(uiProblems(both)).toEqual([
      "It lists the UI plugin 'plugin-manager' and leaves it out (`interface.plugin_manager_disabled`): say one.",
    ]);
    expect(uiProblems(leftOut(research()))).toEqual([]);
    const written = dumpAgentspec(research());
    expect(
      checkAgentspec({
        ...written,
        interface: {
          ...(written.interface as object),
          plugin_manager_disabled: 'yes',
        },
      }).problems,
    ).toContain('interface.plugin_manager_disabled: is true or false.');
  });
});
