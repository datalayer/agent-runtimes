/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The Composer's button on every agent's chat (the user, 21 November
 * 2026), listed in its `ui` or not, unless its spec leaves it out
 * (`interface.composer_portal_disabled`): what `agentPreset` mounts, what its
 * document keeps, what the checks refuse.
 */

import { describe, expect, it } from 'vitest';
import { agentPreset } from '../agents/AgentRenderer';
import {
  COMPOSER_PORTAL,
  PLUGIN_MANAGER,
  drawnUiOf,
  dumpAgentspec,
  emptyAgentspec,
  parseAgentspec,
  uiProblems,
} from '../agents/agentspec';
import { checkAgentspec } from '../agents/checks';
import { COMPOSER_PORTAL_PLUGIN_NAME } from '../plugins/composer-portal';
import { AGENT_CATALOGUE } from '../../specs/agentCatalogue';
import type { AgentSpec } from '../../types/agentspecs';

const names = (plugins: unknown[]) =>
  plugins.map(ref => (ref as { name: string }).name);

const leftOut = (app: AgentSpec): AgentSpec => ({
  ...app,
  interface: { ...app.interface, composerPortalDisabled: true },
});

const research = (): AgentSpec => AGENT_CATALOGUE['web-research'];

describe('the Composer’s button, every agent’s', () => {
  it('is drawn for an agent that does not list it, last', () => {
    const app = research();
    expect(app.ui.map(choice => choice.plugin)).not.toContain(COMPOSER_PORTAL);
    expect(drawnUiOf(app)).toEqual([
      ...app.ui,
      { plugin: COMPOSER_PORTAL },
      { plugin: PLUGIN_MANAGER },
    ]);
    for (const visitor of [false, true]) {
      expect(names(agentPreset(app, { visitor }).plugins)).toContain(
        COMPOSER_PORTAL_PLUGIN_NAME,
      );
    }
  });

  it('is drawn once for an agent that lists it, where it lists it', () => {
    const app = AGENT_CATALOGUE['accountant-anonymous-shared'];
    expect(drawnUiOf(app)).toEqual([...app.ui, { plugin: PLUGIN_MANAGER }]);
    expect(
      names(agentPreset(app).plugins).filter(
        name => name === COMPOSER_PORTAL_PLUGIN_NAME,
      ),
    ).toHaveLength(1);
  });

  it('is left out by `interface.composer_portal_disabled`', () => {
    const app = leftOut(research());
    expect(drawnUiOf(app)).toEqual([...app.ui, { plugin: PLUGIN_MANAGER }]);
    for (const visitor of [false, true]) {
      expect(names(agentPreset(app, { visitor }).plugins)).not.toContain(
        COMPOSER_PORTAL_PLUGIN_NAME,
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
        ?.composer_portal_disabled,
    ).toBeUndefined();
    expect(dumpAgentspec(app).ui).not.toContainEqual({
      plugin: COMPOSER_PORTAL,
    });
    const written = dumpAgentspec(leftOut(app));
    expect(written.interface).toMatchObject({
      composer_portal_disabled: true,
    });
    expect(parseAgentspec(written).app.interface.composerPortalDisabled).toBe(
      true,
    );
    expect(parseAgentspec(dumpAgentspec(app)).app.interface).not.toHaveProperty(
      'composerPortalDisabled',
    );
  });

  it('is refused both listed and left out, and when said as other than true or false', () => {
    const both = leftOut({
      ...research(),
      ui: [...research().ui, { plugin: COMPOSER_PORTAL }],
    });
    expect(uiProblems(both)).toEqual([
      "It lists the UI plugin 'composer-portal' and leaves it out (`interface.composer_portal_disabled`): say one.",
    ]);
    expect(uiProblems(leftOut(research()))).toEqual([]);
    const written = dumpAgentspec(research());
    expect(
      checkAgentspec({
        ...written,
        interface: {
          ...(written.interface as object),
          composer_portal_disabled: 'yes',
        },
      }).problems,
    ).toContain('interface.composer_portal_disabled: is true or false.');
  });
});
