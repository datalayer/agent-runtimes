/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * An application said over its agent, one rule in two languages (the user,
 * 29 November 2026): `mergeAppOntoAgent` and agentspecs'
 * `merge_app_onto_agent` are held to the same cases, the fixture
 * `agent_runtimes/tests/fixtures/app_over_agent.json`, which the Python test
 * (`agent_runtimes/tests/test_app_over_agent.py`) reads too. An application
 * is drawn with its agent's UI plugins and then its own (`effectiveUiOf`).
 */

import { readFileSync } from 'fs';
import { join } from 'path';
import { describe, expect, it } from 'vitest';
import {
  drawnUiOf,
  dumpAppspec,
  mergeAppOntoAgent,
  mergeOnto,
  parseAppspec,
} from '../agents/appspec';
import { effectiveAppOf, effectiveUiOf } from '../agentUiChoices';
import { getApp } from '../../specs/apps';
import { getAgentspecs } from '../../specs/agents';

interface MergeCase {
  name: string;
  agent: Record<string, unknown>;
  app: Record<string, unknown>;
  merged: Record<string, unknown>;
}

const CASES = (
  JSON.parse(
    readFileSync(
      join(
        __dirname,
        '../../../agent_runtimes/tests/fixtures/app_over_agent.json',
      ),
      'utf8',
    ),
  ) as { cases: MergeCase[] }
).cases;

const plugins = (choices: { plugin: string }[]) => choices.map(c => c.plugin);

describe('an application said over its agent', () => {
  it.each(CASES.map(c => [c.name, c] as const))('%s', (_name, c) => {
    expect(mergeAppOntoAgent(c.agent, c.app)).toEqual(c.merged);
  });

  it('changes nothing it is given', () => {
    const agent = { ui: [{ plugin: 'books-header' }], tags: ['a'] };
    const app = { ui: [{ plugin: 'chat' }], tags: ['b'] };
    mergeAppOntoAgent(agent, app);
    expect(agent).toEqual({ ui: [{ plugin: 'books-header' }], tags: ['a'] });
    expect(app).toEqual({ ui: [{ plugin: 'chat' }], tags: ['b'] });
  });

  it('knows the same object whatever the order of its keys', () => {
    expect(
      mergeOnto(
        [{ text: 'Present it', emoji: '🎬' }],
        [{ emoji: '🎬', text: 'Present it' }],
      ),
    ).toEqual([{ emoji: '🎬', text: 'Present it' }]);
  });
});

describe('the UI plugins an application is drawn with, over its agent', () => {
  it('draws Deck Maker with its own, its agent listing none', () => {
    const app = getApp('deck-maker');
    expect(app).toBeDefined();
    expect(getAgentspecs('deck-writer')?.ui ?? []).toEqual([]);
    expect(plugins(effectiveUiOf(app!))).toEqual(['chat']);
  });

  it("draws an application with its agent's UI plugins first, then its own, each once", () => {
    const app = getApp('accounting')!;
    const agentUi = plugins(getAgentspecs('accountant')?.ui ?? []);
    expect(agentUi.length).toBeGreaterThan(0);
    expect(plugins(effectiveUiOf(app))).toEqual([
      ...agentUi,
      ...plugins(app.ui).filter(plugin => !agentUi.includes(plugin)),
    ]);
  });

  it("replaces its agent's entry for the same plugin in place", () => {
    const app = getApp('aws-steward-anonymous-shared')!;
    const agentUi = getAgentspecs('steward-aws')?.ui ?? [];
    const drawn = effectiveUiOf(app);
    expect(plugins(drawn)).toEqual(
      plugins(mergeOnto(agentUi, app.ui) as { plugin: string }[]),
    );
    for (const choice of app.ui) {
      expect(drawn.find(c => c.plugin === choice.plugin)).toEqual(choice);
    }
  });

  it('draws its own alone for an agent the page does not know', () => {
    expect(
      plugins(
        effectiveUiOf({
          agent: 'no-such-agent:0.0.1',
          ui: [{ plugin: 'chat' }],
        }),
      ),
    ).toEqual(['chat']);
  });

  it("counts its agent's Composer button as listed", () => {
    const app = getApp('marketer')!;
    const drawn = plugins(drawnUiOf({ ...app, ui: effectiveUiOf(app) }));
    expect(drawn.filter(p => p === 'composer-portal')).toHaveLength(1);
    expect(drawn).toContain('social-header');
    expect(drawn).toContain('chat');
  });
});

describe('null resets, left out inherits', () => {
  const marketer = {
    schema: 'agent.app/v1',
    id: 'm',
    name: 'M',
    kind: 'chat',
    agent: 'marketer:0.0.1',
  };

  it('keeps null apart from left out, and writes it back', () => {
    const { app, problems } = parseAppspec({
      ...marketer,
      memory: null,
      ui: null,
    });
    expect(problems).toEqual([]);
    expect(app.resets).toEqual(['memory', 'ui']);
    expect(app.memory).toBe('');
    const dumped = dumpAppspec(app);
    expect(dumped.memory).toBeNull();
    expect(dumped.ui).toBeNull();
    expect(parseAppspec(dumped).app.resets).toEqual(['memory', 'ui']);
    expect(parseAppspec(marketer).app.resets).toBeUndefined();
  });

  it("inherits its agent's memory, tags, protocols and empty texts, unless it resets them", () => {
    const agent = getAgentspecs('marketer')!;
    const unsaid = effectiveAppOf(parseAppspec(marketer).app);
    expect(unsaid.memory).toBe(agent.memory);
    expect(unsaid.description).toBe(agent.description);
    expect(unsaid.tags).toEqual(agent.tags);
    expect(plugins(unsaid.ui)).toEqual(plugins(agent.ui ?? []));
    const reset = effectiveAppOf(
      parseAppspec({ ...marketer, memory: null, ui: null }).app,
    );
    expect(reset.memory).toBe('');
    expect(reset.ui).toEqual([]);
    // An empty list adds nothing: its agent's stay.
    const empty = effectiveAppOf(parseAppspec({ ...marketer, ui: [] }).app);
    expect(plugins(empty.ui)).toEqual(plugins(agent.ui ?? []));
  });

  it('resets its agent memory in a public demo', () => {
    const app = getApp('marketer-anonymous-shared')!;
    expect(app.resets).toContain('memory');
    expect(effectiveAppOf(app).memory).toBe('');
  });

  it('says a decision over its agent too', () => {
    const app = getApp('data-quality')!;
    expect(app.kind).toBe('decision');
    expect(plugins(effectiveUiOf(app))).toEqual([
      ...plugins(getAgentspecs('data-analyst')?.ui ?? []),
      'app-page',
    ]);
  });
});
