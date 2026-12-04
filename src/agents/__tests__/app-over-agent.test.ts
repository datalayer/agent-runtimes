/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * An agent said over its agent, one rule in two languages: `mergeAgentOntoExtended` and agentspecs'
 * `merge_app_onto_agent` are held to the same cases, the fixture
 * `agent_runtimes/tests/fixtures/app_over_agent.json`, which the Python test
 * (`agent_runtimes/tests/test_app_over_agent.py`) reads too. An agent
 * is drawn with its agent's UI plugins and then its own (`effectiveUiOf`).
 */

import { readFileSync } from 'fs';
import { join } from 'path';
import { describe, expect, it } from 'vitest';
import {
  drawnUiOf,
  dumpAgentspec,
  mergeAgentOntoExtended,
  mergeOnto,
  parseAgentspec,
} from '../agents/agentspec';
import { resolveAgentOf, effectiveUiOf } from '../agentUiChoices';
import { documentShapeProblems } from '../agents/checks';
import { currentAgentRef, getCatalogueAgent } from '../../specs/agentCatalogue';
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

describe('an agent said over its agent', () => {
  it.each(CASES.map(c => [c.name, c] as const))('%s', (_name, c) => {
    expect(mergeAgentOntoExtended(c.agent, c.app)).toEqual(c.merged);
  });

  it('changes nothing it is given', () => {
    const agent = { ui: [{ plugin: 'books-header' }], tags: ['a'] };
    const app = { ui: [{ plugin: 'chat' }], tags: ['b'] };
    mergeAgentOntoExtended(agent, app);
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

describe('the UI plugins an agent is drawn with, over its agent', () => {
  it('draws Deck Maker with its own, its agent listing none', () => {
    const app = getCatalogueAgent('deck-maker');
    expect(app).toBeDefined();
    expect(getAgentspecs('deck-writer')?.ui ?? []).toEqual([]);
    expect(plugins(effectiveUiOf(app!))).toEqual(['chat']);
  });

  it("draws an agent with its agent's UI plugins first, then its own, each once", () => {
    const app = getCatalogueAgent('accounting')!;
    const agentUi = plugins(getAgentspecs('accountant')?.ui ?? []);
    expect(agentUi.length).toBeGreaterThan(0);
    expect(plugins(effectiveUiOf(app))).toEqual([
      ...agentUi,
      ...plugins(app.ui).filter(plugin => !agentUi.includes(plugin)),
    ]);
  });

  it("replaces its agent's entry for the same plugin in place", () => {
    const app = getCatalogueAgent('clouder-demo')!;
    const agentUi = getAgentspecs('clouder')?.ui ?? [];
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
          extends: 'no-such-agent:0.0.1',
          ui: [{ plugin: 'chat' }],
        }),
      ),
    ).toEqual(['chat']);
  });

  it("counts its agent's Composer button as listed", () => {
    const app = getCatalogueAgent('marketer')!;
    const drawn = plugins(drawnUiOf({ ...app, ui: effectiveUiOf(app) }));
    expect(drawn.filter(p => p === 'composer-portal')).toHaveLength(1);
    expect(drawn).toContain('social-header');
  });
});

describe('null resets, left out inherits', () => {
  const marketer = {
    schema: 'agent/v1',
    id: 'm',
    name: 'M',
    kind: 'chat',
    extends: 'marketer:0.0.1',
  };

  it('keeps null apart from left out, and writes it back', () => {
    const { app, problems } = parseAgentspec({
      ...marketer,
      memory: null,
      ui: null,
    });
    expect(problems).toEqual([]);
    expect(app.resets).toEqual(['memory', 'ui']);
    expect(app.memory).toBe('');
    const dumped = dumpAgentspec(app);
    expect(dumped.memory).toBeNull();
    expect(dumped.ui).toBeNull();
    expect(parseAgentspec(dumped).app.resets).toEqual(['memory', 'ui']);
    expect(parseAgentspec(marketer).app.resets).toBeUndefined();
  });

  it("inherits its agent's memory, tags, protocols and empty texts, unless it resets them", () => {
    const agent = getAgentspecs('marketer')!;
    const unsaid = resolveAgentOf(parseAgentspec(marketer).app);
    expect(unsaid.memory).toBe(agent.memory);
    expect(unsaid.description).toBe(agent.description);
    expect(unsaid.tags).toEqual(agent.tags);
    expect(plugins(unsaid.ui)).toEqual(plugins(agent.ui ?? []));
    const reset = resolveAgentOf(
      parseAgentspec({ ...marketer, memory: null, ui: null }).app,
    );
    expect(reset.memory).toBe('');
    expect(reset.ui).toEqual([]);
    // An empty list adds nothing: its agent's stay.
    const empty = resolveAgentOf(parseAgentspec({ ...marketer, ui: [] }).app);
    expect(plugins(empty.ui)).toEqual(plugins(agent.ui ?? []));
  });

  it('resets its agent memory in a public demo', () => {
    const app = getCatalogueAgent('marketer-demo')!;
    expect(app.resets).toContain('memory');
    expect(resolveAgentOf(app).memory).toBe('');
  });

  it('says a decision over its agent too', () => {
    const app = getCatalogueAgent('data-quality')!;
    expect(app.kind).toBe('decision');
    expect(plugins(effectiveUiOf(app))).toEqual([
      ...plugins(getAgentspecs('data-analyst')?.ui ?? []),
      'app-page',
    ]);
  });
});

describe('the markers, in a list inside a block and in ui', () => {
  const demo = {
    schema: 'agent/v1',
    id: 'd',
    name: 'D',
    kind: 'chat',
    extends: 'clouder:0.0.2',
    ui: ['!replace', { plugin: 'chat' }],
    evals: { cases: ['!replace', { ask: 'Hello?', expect: 'It greets.' }] },
    record: { include: ['!replace', 'conversations'] },
  };

  it('keeps them by where they are said, and writes them back there', () => {
    const { app, problems } = parseAgentspec(demo);
    expect(problems).toEqual([]);
    expect(app.directives).toEqual({
      ui: ['!replace'],
      'evals.cases': ['!replace'],
      'record.include': ['!replace'],
    });
    expect(app.evals.cases.map(c => c.ask)).toEqual(['Hello?']);
    const dumped = dumpAgentspec(app) as Record<string, any>;
    expect(dumped.evals.cases[0]).toBe('!replace');
    expect(dumped.record.include).toEqual(['!replace', 'conversations']);
    expect(parseAgentspec(dumped).app.directives).toEqual(app.directives);
  });

  it('are no shape problem', () => {
    expect(documentShapeProblems(demo)).toEqual([]);
  });

  it('draws an agent that replaces its UI with its own alone', () => {
    const { app } = parseAgentspec(demo);
    expect(plugins(resolveAgentOf(app).ui)).toEqual(['chat']);
    const appended = parseAgentspec({ ...demo, ui: [{ plugin: 'chat' }] }).app;
    // Without the marker its list appends: chat, which clouder lists, in its place.
    expect(plugins(resolveAgentOf(appended).ui)).toEqual(
      plugins(getAgentspecs('clouder')?.ui ?? []),
    );
  });

  it('gives the public demos their own UI', () => {
    for (const id of ['clouder-demo', 'marketer-demo']) {
      const app = getCatalogueAgent(id)!;
      const own = getAgentspecs(id)!;
      expect(plugins(own.ui ?? [])[0]).toBe('chat');
      expect(plugins(own.ui ?? [])).not.toContain('public-library');
      expect(plugins(own.ui ?? [])).not.toContain('page-layout');
      expect(
        app.evals.cases.some(c => c.ask.startsWith('Scan the account')),
      ).toBe(false);
    }
  });
});

describe('a former id', () => {
  it('is the agent it is now', () => {
    expect(currentAgentRef('steward-aws:0.0.9')).toBe('clouder:0.0.2');
    expect(currentAgentRef('clouder:0.0.1')).toBe('clouder:0.0.1');
    expect(getCatalogueAgent('steward-aws')?.id).toBe('clouder');
    expect(getAgentspecs('aws-steward-agent:0.0.3')?.id).toBe('clouder');
    const stored = parseAgentspec({
      schema: 'agent/v1',
      id: 'mine',
      name: 'Mine',
      kind: 'chat',
      extends: 'steward-aws:0.0.9',
    }).app;
    expect(plugins(resolveAgentOf(stored).ui)).toEqual(
      plugins(getAgentspecs('clouder')?.ui ?? []),
    );
  });

  it("is refused when it is neither the catalogue's nor a former one", () => {
    expect(() => currentAgentRef('nobody-ever:0.0.1')).toThrow(
      /no agent 'nobody-ever'.*renamed_from_apps.json/,
    );
    expect(getCatalogueAgent('nobody-ever')).toBeUndefined();
    expect(getAgentspecs('nobody-ever')).toBeUndefined();
  });
});
