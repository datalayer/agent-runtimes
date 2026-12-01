/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * An agent in an Agent workspace: the agent created with the
 * agent in its payload, and the agent's starters on the empty
 * chat.
 */

import { describe, expect, it } from 'vitest';
import { AgentBlueprint, AgentChatSuggestion } from '../core';
import { AGENT_CATALOGUE } from '../../specs/agentCatalogue';
import { themeAccentVars } from '@datalayer/primer-addons';
import {
  agentIdOf,
  agentToSpeakToOf,
  agentDatalayerCreatePayload,
  agentThemeOverrides,
  defineAgentPlugin,
} from '../agents/AgentRenderer';
import { dumpAgentspec } from '../agents/agentspec';

const contributed = (
  plugin: ReturnType<typeof defineAgentPlugin>,
  point: unknown,
) =>
  (plugin.contributes ?? []).filter(
    (item: { point?: unknown }) => item.point === point,
  ) as Array<{ value: Record<string, any> }>;

describe('the agent plugin', () => {
  const research = AGENT_CATALOGUE['web-research'];
  const plugin = defineAgentPlugin(research);

  it('creates the agent’s base agent with the agent in its payload', () => {
    const [blueprint] = contributed(plugin, AgentBlueprint);
    expect(blueprint.value.specId).toBe('cog-crawler');
    expect(blueprint.value.createPayload.name).toBe('web-research');
    expect(blueprint.value.createPayload.app_spec).toEqual(
      dumpAgentspec(research),
    );
    expect(blueprint.value.createPayload.agent_library).toBe('pydantic-ai');
  });

  it('says the organization it belongs to on a Datalayer runtime, whose contexts its agent keeps to', () => {
    expect(
      agentDatalayerCreatePayload(research, {
        appUid: 'app-1',
        organizationUid: '01ORG',
      }).app_instance,
    ).toEqual({
      app_uid: 'app-1',
      deployment_uid: '',
      version: 0,
      organization_uid: '01ORG',
    });
    expect(
      agentDatalayerCreatePayload(research, { appUid: 'app-1' }).app_instance,
    ).not.toHaveProperty('organization_uid');
  });

  it('offers the agent’s starters on the empty chat', () => {
    const [suggestions] = contributed(plugin, AgentChatSuggestion);
    expect(suggestions.value.suggestions).toEqual(
      research.interface.starters.map(starter => ({
        text: starter.label,
        message: starter.message,
      })),
    );
  });

  it('offers nothing when the agent has no starter, and names itself', () => {
    const plain = defineAgentPlugin({
      ...research,
      interface: { ...research.interface, starters: [] },
    });
    expect(contributed(plain, AgentChatSuggestion)).toEqual([]);
    // The name of the pair, which the runtime's plugin has too.
    expect(plugin.name).toBe('agent-app-web-research');
    expect(plugin.requiredBackendPlugins).toEqual(['agent-app-web-research']);
    expect(plugin.displayName).toBe('Web Research');
  });

  it('names the agent without its version, a team when there is no agent', () => {
    expect(agentIdOf({ agent: 'cog-crawler:0.0.1', team: '' })).toBe(
      'cog-crawler',
    );
    expect(agentIdOf({ agent: '', team: 'jupyter:0.0.1' })).toBe('jupyter');
    expect(agentIdOf({ agent: 'x', team: '' })).toBe('x');
  });
});

describe('the agent’s accent in its conversation', () => {
  it('is laid over the theme the chat wears, in both modes', () => {
    const research = AGENT_CATALOGUE['web-research'];
    expect(research.interface.accent).toBe('sky');
    // The chat sets its theme again inside it: without this, its bubbles and
    // its links would wear the theme's mint whatever the page around it set.
    expect(agentThemeOverrides(research)).toEqual({
      light: themeAccentVars('sky', 'light'),
      dark: themeAccentVars('sky', 'dark'),
    });
    expect(agentThemeOverrides(research)?.light?.['--theme-accent']).toBe(
      '#8CCBF9',
    );
  });

  it('lays nothing over an agent that names none', () => {
    const research = AGENT_CATALOGUE['web-research'];
    const plain = {
      ...research,
      interface: { ...research.interface, accent: undefined },
    } as unknown as typeof research;
    expect(agentThemeOverrides(plain)).toBeUndefined();
  });

  it('is the same over every theme: the accents are the theme system’s (2026-10-07)', () => {
    // The overrides do not depend on the theme the chat wears.
    expect(
      agentThemeOverrides(AGENT_CATALOGUE['web-research'])?.light?.[
        '--button-primary-bgColor-rest'
      ],
    ).toBe('#8CCBF9');
  });
});

describe('the agent its chat speaks to', () => {
  const research = AGENT_CATALOGUE['web-research'];

  it('is its own, under its id', () => {
    expect(agentToSpeakToOf(research)).toEqual({ agentId: 'web-research' });
  });

  it('is, for a visitor, the one their token reaches', () => {
    expect(agentToSpeakToOf(research, 'web-research')).toEqual({
      agentId: 'web-research',
    });
    // At its address, whatever the agent's id.
    expect(agentToSpeakToOf(research, 'at:desk')).toEqual({
      agentId: 'at-desk',
    });
  });

  it('is a problem said, never another agent', () => {
    expect(agentToSpeakToOf(research, 'customer-interview')).toEqual({
      problem:
        'This visitor’s token is for customer-interview, not for web-research.',
    });
    expect(agentToSpeakToOf(research, 'at:Not A Slug')).toEqual({
      problem: '“at:Not A Slug” is no agent’s address.',
    });
  });
});
