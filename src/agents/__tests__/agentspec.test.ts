/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The Agentspec as a file, and as the agent an editor holds.
 *
 * Three editors work on one file, so reading what was written has to give the
 * agent back, and writing what was read has to give the document back.
 * `AGENT_SOURCES` is each agent of the catalogue as agentspecs writes it:
 * what this has to read, and what it has to write.
 */

import { describe, expect, it } from 'vitest';
import { AGENT_CATALOGUE } from '../../specs/agentCatalogue';
import { AGENT_SOURCES } from '../../specs/agentSources';
import { PROTOCOL_CATALOGUE } from '../../specs/protocols';
import type { AgentSpec } from '../../types/agentspecs';
import {
  AGENTSPEC_KEY_ORDER,
  AGENT_SCHEMA,
  DEFAULT_EMOJI,
  PAP_PROFILES,
  dumpAgentspec,
  emptyAgentspec,
  parseAgentspec,
  retentionDays,
} from '../agents/agentspec';
import { documentShapeProblems } from '../agents/checks';

/** An agent without what the catalogue adds to it, nor what it keeps as written. */
const spec = (
  app: AgentSpec,
): Omit<AgentSpec, 'setup' | 'runSettings' | 'directives' | 'explicit'> => {
  const {
    setup: _setup,
    runSettings: _runSettings,
    directives: _directives,
    explicit: _explicit,
    ...rest
  } = app;
  // The catalogue holds its texts each line flattened, as agentspecs' readers do.
  const flat = (text: string) =>
    text
      .split('\n')
      .map(line => line.split(/\s+/).filter(Boolean).join(' '))
      .join('\n')
      .trim();
  return {
    ...rest,
    // The page's tools its UI plugins bring are added in the catalogue.
    frontendTools: [],
    description: flat(rest.description),
    systemPrompt: flat(rest.systemPrompt),
    goal: flat(rest.goal),
    welcomeMessage: flat(rest.welcomeMessage),
  };
};

const ids = Object.keys(AGENT_SOURCES);

describe('reading an Agentspec', () => {
  it('reads every agent of the catalogue as agentspecs does', () => {
    expect(ids.sort()).toEqual(Object.keys(AGENT_CATALOGUE).sort());
    for (const id of ids) {
      const { app, problems } = parseAgentspec(AGENT_SOURCES[id]);
      expect(problems, id).toEqual([]);
      // One that extends another is resolved over it in the catalogue.
      if (!AGENT_SOURCES[id].extends) {
        expect(spec(app), id).toEqual(spec(AGENT_CATALOGUE[id]));
      }
    }
  });

  it('reads the actions its code declares, typed', () => {
    const { app } = parseAgentspec(AGENT_SOURCES['customer-interview']);
    const [save, finish] = app.interface.actions ?? [];
    expect(save.name).toBe('save');
    expect(save.payload?.required).toEqual(['insight', 'quote']);
    expect(finish).toEqual({
      name: 'finish',
      description: 'End the interview, and record its result.',
    });
    expect(dumpAgentspec(app).interface).toMatchObject({
      actions: [{ name: 'save', payload: save.payload }, { name: 'finish' }],
    });
    // An agent without code declares none, and none is written.
    const plain = parseAgentspec({ id: 'a', name: 'A', kind: 'chat' }).app;
    expect(plain.interface.actions).toEqual([]);
    expect(dumpAgentspec(plain).interface ?? {}).not.toHaveProperty('actions');
  });

  it('reads and writes a connection its owner lends, said only when it is', () => {
    const lent = { server: 'odoo:0.0.1', as: 'user', lent: true };
    const own = { server: 'odoo-accounting:0.0.1', as: 'user', lent: false };
    const { app, problems } = parseAgentspec({
      id: 'a',
      name: 'A',
      kind: 'chat',
      mcp_servers: [lent, own],
    });
    expect(problems).toEqual([]);
    expect(app.mcpServers[0].lent).toBe(true);
    expect(app.mcpServers[1]).not.toHaveProperty('lent');
    expect(dumpAgentspec(app).mcp_servers).toEqual([
      lent,
      { server: 'odoo-accounting:0.0.1', as: 'user' },
    ]);
  });

  it('gives a kind its layout, and a retention its days', () => {
    const { app } = parseAgentspec({ id: 'w', name: 'W', kind: 'worker' });
    expect(app.interface.layout).toBe('split');
    expect(parseAgentspec({ kind: 'widget' }).app.interface.layout).toBe(
      'page',
    );
    expect(app.record.retentionDays).toBe(365);
    expect(retentionDays('90_days')).toBe(90);
    expect(retentionDays('18_months')).toBe(540);
    expect(retentionDays('forever')).toBe(0);
  });

  it('gives an agent its face, and nothing it was not granted', () => {
    const { app } = parseAgentspec({ id: 'a', name: 'A', kind: 'chat' });
    expect(app.emoji).toBe(DEFAULT_EMOJI);
    expect(app.permissions).toEqual({
      spaces: [],
      computer: { browse: false, files: false, shell: false },
    });
    expect(app.mcpServers).toEqual([]);
  });

  it('opens a draft whole, and says what is wrong with it', () => {
    const { app, problems } = parseAgentspec({
      schema: 'agent.app/v9',
      kind: 'robot',
      colour: 'red',
      record: { keep_for: 'forever' },
      rules: 'none',
      mcp_servers: [{ server: 'tavily', access: 'everything', as: 'me' }],
    });
    expect(problems).toEqual([
      'This reads agent/v1; the agent is written in agent.app/v9.',
      '`colour` is not a field of the spec.',
      '`robot` is not a kind: chat, widget, decision or worker.',
      'Cannot read the retention `forever`: write 90_days, 18_months or 1_years.',
    ]);
    // Whole, so that an editor can open it: what could not be read took its default.
    expect(app.kind).toBe('chat');
    expect(app.rules).toEqual([]);
    expect(app.mcpServers).toEqual([
      // Not optional unless it says so, as agentspecs reads it.
      {
        server: 'tavily',
        access: 'read',
        as: 'owner',
        only: [],
      },
    ]);
    expect(parseAgentspec('not an agent').problems).toEqual([
      'The document is not an agent.',
    ]);
    // Unsaid, its kind is a chat.
    expect(parseAgentspec({ id: 'a' }).problems).toEqual([]);
    // Another schema is refused, and so is a field the spec does not have.
    expect(
      parseAgentspec({ schema: 'agent/v0', colour: 'red' }).problems,
    ).toEqual([
      `This reads ${AGENT_SCHEMA}; the agent is written in agent/v0.`,
      '`colour` is not a field of the spec.',
    ]);
  });

  it('refuses a key that interface or deployment.hosted does not know', () => {
    expect(
      parseAgentspec({
        interface: { layout: 'chat', assistant: { name: 'Ada' } },
        deployment: { hosted: { slug: 'ada', character_alone: true } },
      }).problems,
    ).toEqual([
      '`interface.assistant` is not a field of the spec.',
      '`deployment.hosted.character_alone` is not a field of the spec.',
    ]);
    expect(
      parseAgentspec({
        interface: { layout: 'chat' },
        deployment: { hosted: { slug: 'ada', avatar_alone: true } },
      }).problems,
    ).toEqual([]);
  });

  it('reads a rule on one class written alone, or on several things', () => {
    const { app } = parseAgentspec({
      kind: 'chat',
      rules: [
        { action: 'Send', applies_to: 'send', behaviour: 'ask_first' },
        {
          action: 'Label',
          applies_to: ['s.label', 's.archive'],
          behaviour: 'do_it',
        },
      ],
    });
    expect(app.rules.map(rule => rule.appliesTo)).toEqual([
      ['send'],
      ['s.label', 's.archive'],
    ]);
  });
});

describe('writing an Agentspec', () => {
  it('writes back the document it read, for every agent of the catalogue', () => {
    for (const id of ids) {
      expect(dumpAgentspec(parseAgentspec(AGENT_SOURCES[id]).app), id).toEqual(
        AGENT_SOURCES[id],
      );
    }
  });

  it('reads back the agent it wrote', () => {
    for (const id of ids) {
      const app = AGENT_CATALOGUE[id];
      expect(spec(parseAgentspec(dumpAgentspec(app)).app), id).toEqual(
        spec(app),
      );
    }
  });

  it('writes its keys in one order, whatever order they were read in', () => {
    for (const id of ids) {
      const source = AGENT_SOURCES[id];
      const shuffled = Object.fromEntries(Object.entries(source).reverse());
      const written = Object.keys(dumpAgentspec(parseAgentspec(shuffled).app));
      expect(written, id).toEqual(
        AGENTSPEC_KEY_ORDER.filter(key => written.includes(key)),
      );
      expect(JSON.stringify(dumpAgentspec(parseAgentspec(shuffled).app))).toBe(
        JSON.stringify(dumpAgentspec(parseAgentspec(source).app)),
      );
      // And it is the document agentspecs writes, key for key and in its order.
      expect(JSON.stringify(dumpAgentspec(parseAgentspec(source).app))).toBe(
        JSON.stringify(source),
      );
      expect(written[0]).toBe('schema');
    }
  });

  it('writes the keys the spec does not declare in one order too', () => {
    const tree = [
      { id: 'root', component: 'Column', children: ['go'] },
      {
        id: 'go',
        component: 'Button',
        variant: 'primary',
        action: { event: { name: 'run', context: { b: 1, a: 2 } } },
      },
    ];
    const reversedTree = [
      { children: ['go'], component: 'Column', id: 'root' },
      {
        action: { event: { context: { a: 2, b: 1 }, name: 'run' } },
        variant: 'primary',
        component: 'Button',
        id: 'go',
      },
    ];
    const document = (components: unknown, weights: unknown) => ({
      kind: 'decision',
      id: 'd',
      name: 'D',
      decision: { question: 'Which?', scenarios: [{ name: 'S', weights }] },
      interface: { surface: { components } },
    });
    const one = dumpAgentspec(
      parseAgentspec(document(tree, { Cost: 1, Accuracy: 2 })).app,
    );
    const other = dumpAgentspec(
      parseAgentspec(document(reversedTree, { Accuracy: 2, Cost: 1 })).app,
    );
    expect(JSON.stringify(one)).toBe(JSON.stringify(other));
    const written = one as {
      decision: { scenarios: Array<{ weights: object }> };
      interface: { surface: { components: Array<Record<string, unknown>> } };
    };
    expect(Object.keys(written.decision.scenarios[0].weights)).toEqual([
      'Accuracy',
      'Cost',
    ]);
    expect(Object.keys(written.interface.surface.components[1])).toEqual([
      'id',
      'component',
      'action',
      'variant',
    ]);
  });

  it('writes nothing that is at its default', () => {
    // A blank agent lists its kind's UI plugins (R8): what
    // it is drawn with is said, not a default, so it is written.
    expect(dumpAgentspec(emptyAgentspec('chat'))).toEqual({
      schema: AGENT_SCHEMA,
      id: '',
      name: '',
      ui: [{ plugin: 'chat' }],
    });
    const worker = emptyAgentspec('worker');
    // A worker's split layout is its kind's own: not written. A chat's would be.
    expect(dumpAgentspec(worker).interface).toBeUndefined();
    expect(
      dumpAgentspec({
        ...worker,
        interface: { ...worker.interface, layout: 'chat' },
      }).interface,
    ).toEqual({ layout: 'chat' });
  });

  it('writes why it is not offered only when it says so', () => {
    const off = AGENT_CATALOGUE['pipeline-report'];
    expect(off.enabled).toBe(false);
    expect(off.unavailableBecause).toMatch(/\.$/);
    const written = dumpAgentspec(off);
    expect(written.enabled).toBe(false);
    expect(written.unavailable_because).toBe(off.unavailableBecause);
    expect(parseAgentspec(written).app.unavailableBecause).toBe(
      off.unavailableBecause,
    );
    const on = AGENT_CATALOGUE['quote-calculator'];
    expect(on.enabled).toBe(true);
    expect(dumpAgentspec(on)).not.toHaveProperty('unavailable_because');
  });

  it('reads and writes a test that is a conversation, and refuses one that does not hold', () => {
    const interview = AGENT_CATALOGUE['customer-interview'];
    const [declined, , , finished] = interview.evals.cases;
    expect(declined.ask).toBe('');
    expect(declined.turns).toEqual([
      { choose: 'No' },
      { say: 'Ask me why I stopped after the trial.' },
    ]);
    expect(finished.turns?.map(turn => turn.press ?? '')).toEqual([
      '',
      '',
      '',
      'save',
      'finish',
    ]);
    const written = dumpAgentspec(interview) as {
      evals: { cases: Array<Record<string, unknown>> };
    };
    expect(written.evals.cases[0]).not.toHaveProperty('ask');
    expect(written.evals.cases[3].turns).toEqual(finished.turns);
    expect(parseAgentspec(written).app.evals.cases).toEqual(
      interview.evals.cases,
    );
    expect(documentShapeProblems(written)).toEqual([]);
    const shaped = (cases: unknown[]) =>
      documentShapeProblems({ ...written, evals: { cases } });
    expect(shaped([{ expect: 'x' }])).toEqual([
      'evals.cases.0: asks one message (ask) or has a conversation (turns).',
    ]);
    expect(
      shaped([{ turns: [{ say: 'Hi', press: 'save' }], expect: 'x' }]),
    ).toEqual(['evals.cases.0.turns.0: says, chooses or presses one thing.']);
    expect(
      shaped([{ turns: [{ say: 'Hi', payload: { a: 1 } }], expect: 'x' }]),
    ).toEqual(['evals.cases.0.turns.0.payload: goes with an action pressed.']);
  });

  it('writes the files a test gives, and none for a test in words alone', () => {
    const report = AGENT_CATALOGUE['report-from-a-file'];
    const [orders, , pdf] = report.evals.cases;
    expect(orders.files?.map(file => file.name)).toEqual(['orders.csv']);
    expect(pdf.files).toBeUndefined();
    const written = dumpAgentspec(report) as {
      evals: { cases: Array<Record<string, unknown>> };
    };
    expect(written.evals.cases[0].files).toEqual([
      { name: 'orders.csv', text: orders.files?.[0].text },
    ]);
    expect(written.evals.cases[2]).not.toHaveProperty('files');
    expect(parseAgentspec(written).app.evals.cases).toEqual(report.evals.cases);
  });

  it('writes that its conversations may suggest tests only when they may', () => {
    const chat = emptyAgentspec('chat');
    expect(chat.record.suggestTests).toBe(false);
    expect(parseAgentspec({ kind: 'chat' }).app.record.suggestTests).toBe(
      false,
    );
    const allowed = {
      ...chat,
      record: { ...chat.record, suggestTests: true },
    };
    expect(dumpAgentspec(allowed).record).toEqual({ suggest_tests: true });
    expect(parseAgentspec(dumpAgentspec(allowed)).app.record.suggestTests).toBe(
      true,
    );
    // Only `true` says yes: anything else is no.
    expect(
      parseAgentspec({ kind: 'chat', record: { suggest_tests: 'yes' } }).app
        .record.suggestTests,
    ).toBe(false);
  });

  it('writes a deployment that is there, even with nothing to say of it', () => {
    const app = {
      ...emptyAgentspec('chat'),
      deployment: { hosted: { visibility: 'private' as const, slug: '' } },
    };
    expect(dumpAgentspec(app).deployment).toEqual({ hosted: {} });
    expect(parseAgentspec(dumpAgentspec(app)).app.deployment).toEqual(
      app.deployment,
    );
  });

  it('shows only its avatar at its address when said, off unless said', () => {
    const alone = parseAgentspec({
      kind: 'chat',
      deployment: { hosted: { slug: 'desk', avatar_alone: true } },
    }).app;
    expect(alone.deployment.hosted).toEqual({
      visibility: 'private',
      slug: 'desk',
      avatarAlone: true,
    });
    expect(dumpAgentspec(alone).deployment).toEqual({
      hosted: { slug: 'desk', avatar_alone: true },
    });
    expect(
      parseAgentspec({
        kind: 'chat',
        deployment: { hosted: { slug: 'desk', avatar_alone: 'yes' } },
      }).app.deployment.hosted?.avatarAlone,
    ).toBeUndefined();
  });

  it('reads and writes a company that offers personal agents no sign-in, off unless said', () => {
    const company = {
      enabled: true,
      scopes: [{ name: 'orders:read', description: 'Read your orders' }],
    };
    const open = parseAgentspec({
      kind: 'chat',
      pap: { profile: 'draft-01', company },
    }).app;
    expect(open.pap?.company.signInDisabled).toBe(false);
    expect(dumpAgentspec(open).pap?.company).not.toHaveProperty(
      'sign_in_disabled',
    );
    const closed = parseAgentspec({
      kind: 'chat',
      pap: {
        profile: 'draft-01',
        company: { ...company, sign_in_disabled: true },
      },
    }).app;
    expect(closed.pap?.company.signInDisabled).toBe(true);
    expect(dumpAgentspec(closed).pap?.company).toMatchObject({
      enabled: true,
      sign_in_disabled: true,
    });
    // Its public skills published to personal agents: off unless said, written as publish_skills.
    const publishing = parseAgentspec({
      kind: 'chat',
      skills: ['accounting'],
      pap: {
        profile: 'draft-01',
        company: { ...company, publish_skills: true },
      },
    }).app;
    expect(open.pap?.company.publishSkills).toBe(false);
    expect(publishing.pap?.company.publishSkills).toBe(true);
    expect(dumpAgentspec(publishing).pap?.company).toMatchObject({
      publish_skills: true,
    });
    // Its website's flags at PAP draft 0.4: off unless said, written as web_unscoped / web_disabled.
    expect(open.pap?.company.webUnscoped).toBe(false);
    expect(open.pap?.company.webDisabled).toBe(false);
    const unscoped = parseAgentspec({
      kind: 'chat',
      pap: {
        profile: 'draft-01',
        company: {
          ...company,
          interfaces: ['agent', 'web'],
          web_unscoped: true,
        },
      },
    }).app;
    expect(unscoped.pap?.company.webUnscoped).toBe(true);
    expect(dumpAgentspec(unscoped).pap?.company).toMatchObject({
      web_unscoped: true,
    });
    expect(dumpAgentspec(unscoped).pap?.company).not.toHaveProperty(
      'web_disabled',
    );
  });

  it('leaves out what is not the spec', () => {
    const app = {
      ...emptyAgentspec('chat'),
      setup: ['The agent is not enabled.'],
    };
    expect(dumpAgentspec(app)).not.toHaveProperty('setup');
    expect(dumpAgentspec(app).record).toBeUndefined();
  });
  it('reads and writes the protocols it speaks, refusing what agentspecs refuses', () => {
    const { app, problems } = parseAgentspec({
      kind: 'chat',
      protocols: ['mcp', 'a2a'],
    });
    expect(problems).toEqual([]);
    expect(app.protocols).toEqual(['mcp', 'a2a']);
    expect(dumpAgentspec(app).protocols).toEqual(['mcp', 'a2a']);
    expect(dumpAgentspec(emptyAgentspec('chat'))).not.toHaveProperty(
      'protocols',
    );
    const said = (document: Record<string, unknown>) =>
      parseAgentspec({ kind: 'chat', ...document }).problems;
    expect(said({ protocols: ['smtp'] })[0]).toMatch(
      /no protocol named 'smtp'/,
    );
    expect(said({ protocols: ['mcp', 'mcp'] })).toEqual([
      "It lists the protocol 'mcp' twice.",
    ]);
    // TAP is shipped (a draft at test merchants): x402 alone is planned.
    expect(said({ protocols: ['ucp', 'tap'] })).toEqual([]);
    expect(
      Object.values(PROTOCOL_CATALOGUE)
        .filter(spec => spec.status === 'planned')
        .map(spec => spec.id),
    ).toEqual(['x402']);
    // The rule, held on TAP made planned for the test.
    const shipped = PROTOCOL_CATALOGUE.tap;
    PROTOCOL_CATALOGUE.tap = { ...shipped, status: 'planned' };
    try {
      expect(said({ protocols: ['tap'] })[0]).toMatch(/planned, not shipped/);
      expect(
        said({
          protocols: ['tap'],
          enabled: false,
          unavailable_because: 'Later.',
        }),
      ).toEqual([]);
    } finally {
      PROTOCOL_CATALOGUE.tap = shipped;
    }
    expect(
      said({
        pap: {
          profile: 'draft-01',
          connections: [{ id: 'o', company: 'manzanita.example' }],
        },
      }),
    ).toEqual([
      "Its `pap` block configures Poppy, which it does not list: add 'poppy' to `protocols`.",
    ]);
    expect(said({ a2a: { extensions: [{ uri: 'urn:x' }] } })[0]).toMatch(
      /add 'a2a' to `protocols`/,
    );
  });
  it('reads and writes its UI plugins, each with its renderer (R8)', () => {
    const ui = [
      { plugin: 'a2ui-surface', renderer: 'a2ui' },
      { plugin: 'page-mermaid', placement: 'right', tab: 'Diagram' },
      { plugin: 'chat' },
    ];
    const { app, problems } = parseAgentspec({ kind: 'chat', ui });
    expect(problems).toEqual([]);
    expect(dumpAgentspec(app).ui).toEqual(ui);
    // A blank chat starts with its kind's; a document that lists none reads none.
    expect(dumpAgentspec(emptyAgentspec('chat')).ui).toEqual([
      { plugin: 'chat' },
    ]);
    expect(parseAgentspec({ kind: 'chat' }).app.ui).toEqual([]);
    const said = (document: Record<string, unknown>) =>
      parseAgentspec({ kind: 'chat', ...document }).problems;
    // A bare id, a renderer named as a UI, is refused, never read as a plugin.
    expect(said({ ui: ['a2ui'] })).toEqual([
      '`ui` lists UI plugins, each as `{plugin, renderer}`: "a2ui" is not one ("a2ui" is a UI renderer: name the plugin it renders, and say it as its `renderer`).',
    ]);
    expect(said({ ui: ['chat'] })).toEqual([
      '`ui` lists UI plugins, each as `{plugin, renderer}`: "chat" is not one.',
    ]);
    expect(parseAgentspec({ kind: 'chat', ui: ['chat'] }).app.ui).toEqual([]);
    expect(said({ ui: [{ plugin: 'nope' }] })[0]).toMatch(
      /no UI plugin named 'nope'/,
    );
    expect(said({ ui: [{ plugin: 'chat' }, { plugin: 'chat' }] })).toEqual([
      "It lists the UI plugin 'chat' twice.",
    ]);
    expect(said({ ui: [{ plugin: 'chat', renderer: 'a2ui' }] })).toEqual([
      "The UI plugin Chat ('chat') is not exposed through A2UI: through no renderer.",
    ]);
    // MCP Apps is an enabled renderer: named by an agent that is offered.
    expect(
      said({ ui: [{ plugin: 'app-page', renderer: 'mcp-apps' }] }),
    ).toEqual([]);
    expect(said({ ui: [{ plugin: 'chat', tab: 'Conversation' }] })).toEqual([
      "The UI plugin Chat ('chat') names a `tab`, but it goes in the chat's message, not its left or right panel.",
    ]);
    expect(
      said({
        ui: [{ plugin: 'app-page', renderer: 'mcp-apps' }],
        enabled: false,
        unavailable_because: 'Later.',
      }),
    ).toEqual([]);
  });
  it('reads and writes the personal agents a company accepts', () => {
    const agent = 'https://agents.example/agent.json';
    const company = {
      enabled: true,
      scopes: [{ name: 'orders:read', description: 'Read your orders' }],
      interfaces: ['agent', 'mcp'],
      personal_agents: 'registered',
      registered_agents: [agent],
    };
    const { app, problems } = parseAgentspec({
      kind: 'chat',
      protocols: ['poppy'],
      pap: { profile: 'draft-01', company },
    });
    expect(problems).toEqual([]);
    expect(app.pap?.company.registeredAgents).toEqual([agent]);
    expect(app.pap?.company.interfaces).toEqual(['agent', 'mcp']);
    expect(dumpAgentspec(app).pap).toEqual({ profile: 'draft-01', company });
  });
  it('reads and writes Personal Agent Protocol', () => {
    const { app, problems } = parseAgentspec({
      kind: 'chat',
      protocols: ['poppy'],
      pap: {
        profile: 'draft-01',
        connections: [
          {
            id: 'orders',
            company: 'manzanita.example',
            access: 'write',
            scopes: ['orders:read'],
          },
        ],
        company: {
          enabled: true,
          scopes: [
            {
              name: 'orders:read',
              description: 'Read your orders',
              changes: 'none',
              personal_data: true,
            },
            { name: 'orders:write', description: 'Exchange an order' },
          ],
          excluded_tasks: [
            {
              task: 'Cancel an order',
              alternative: {
                instructions: 'Cancel it on the website.',
                references: [
                  { type: 'web', url: 'https://manzanita.example/orders' },
                  {
                    type: 'mcp',
                    url: 'https://manzanita.example/mcp',
                    tool: 'cancel_order',
                  },
                ],
              },
            },
            { task: 'Talk to the warehouse' },
          ],
        },
      },
    });
    expect(problems).toEqual([]);
    expect(app.pap).toEqual({
      profile: 'draft-01',
      connections: [
        {
          id: 'orders',
          company: 'manzanita.example',
          access: 'write',
          as: 'user',
          scopes: ['orders:read'],
          interfaces: ['agent'],
          signIn: ['direct', 'device'],
          extensions: [],
        },
      ],
      company: {
        enabled: true,
        signedOut: true,
        signInDisabled: false,
        publishSkills: false,
        webUnscoped: false,
        webDisabled: false,
        interfaces: ['agent'],
        scopes: [
          {
            name: 'orders:read',
            description: 'Read your orders',
            changes: 'none',
            personalData: true,
          },
          { name: 'orders:write', description: 'Exchange an order' },
        ],
        excludedTasks: [
          {
            task: 'Cancel an order',
            alternative: {
              instructions: 'Cancel it on the website.',
              references: [
                { type: 'web', url: 'https://manzanita.example/orders' },
                {
                  type: 'mcp',
                  url: 'https://manzanita.example/mcp',
                  tool: 'cancel_order',
                },
              ],
            },
          },
          { task: 'Talk to the warehouse' },
        ],
        extensions: [],
        personalAgents: 'any',
        registeredAgents: [],
        operations: [],
      },
    });
    // Nothing at its default is written; the profile always is.
    expect(dumpAgentspec(app).pap).toEqual({
      profile: 'draft-01',
      connections: [
        {
          id: 'orders',
          company: 'manzanita.example',
          access: 'write',
          scopes: ['orders:read'],
        },
      ],
      company: {
        enabled: true,
        scopes: [
          {
            name: 'orders:read',
            description: 'Read your orders',
            changes: 'none',
            personal_data: true,
          },
          { name: 'orders:write', description: 'Exchange an order' },
        ],
        excluded_tasks: [
          {
            task: 'Cancel an order',
            alternative: {
              instructions: 'Cancel it on the website.',
              references: [
                { type: 'web', url: 'https://manzanita.example/orders' },
                {
                  type: 'mcp',
                  url: 'https://manzanita.example/mcp',
                  tool: 'cancel_order',
                },
              ],
            },
          },
          { task: 'Talk to the warehouse' },
        ],
      },
    });
    // Without it, the agent has none.
    expect(parseAgentspec({ kind: 'chat' }).app.pap).toBeUndefined();
    expect(dumpAgentspec(emptyAgentspec('chat'))).not.toHaveProperty('pap');
  });
  it('refuses a Personal Agent Protocol profile it does not speak, in a sentence', () => {
    const connections = [{ id: 'orders', company: 'manzanita.example' }];
    const read = (pap: Record<string, unknown>) =>
      parseAgentspec({ kind: 'chat', protocols: ['poppy'], pap });
    expect(PAP_PROFILES).toEqual(['draft-01']);
    expect(read({ profile: 'draft-01', connections }).problems).toEqual([]);
    const unknown = read({ profile: 'draft-02', connections });
    expect(unknown.problems).toEqual([
      'This agent asks for Personal Agent Protocol profile “draft-02”; Datalayer speaks draft-01.',
    ]);
    expect(unknown.app.pap).toBeUndefined();
    expect(read({ connections }).problems).toEqual([
      'Its `pap` block names no Personal Agent Protocol profile: add `profile: draft-01`.',
    ]);
    // A block saying nothing is no block.
    expect(read({}).problems).toEqual([]);
    expect(read({}).app.pap).toBeUndefined();
  });
  it('reads and writes PACT businesses and A2A card extensions', () => {
    const document = {
      kind: 'chat',
      protocols: ['pact', 'a2a'],
      pact: {
        connections: [
          {
            id: 'air',
            brand: 'air.example',
            audience: 'https://provider.example/a2a',
            scopes: ['bookings:read'],
          },
        ],
      },
      a2a: {
        extensions: [
          {
            uri: 'https://shop.example/extensions/gift-wrap/v1',
            description: 'Wraps an order as a gift.',
            params: { papers: ['red', 'gold'] },
          },
          { uri: 'urn:example:loyalty', required: true },
        ],
      },
    };
    const { app, problems } = parseAgentspec(document);
    expect(problems).toEqual([]);
    expect(app.pact?.connections[0]).toEqual({
      ...document.pact.connections[0],
      access: 'read',
    });
    // No business said: none.
    expect(app.pact?.business?.enabled).toBe(false);
    expect(app.a2a?.extensions).toEqual([
      { ...document.a2a.extensions[0], required: false },
      {
        uri: 'urn:example:loyalty',
        description: '',
        required: true,
        params: {},
      },
    ]);
    // Written back as read: nothing at its default.
    const written = dumpAgentspec(app);
    expect(written.pact).toEqual(document.pact);
    expect(written.a2a).toEqual(document.a2a);
    // Without them, the agent has none.
    expect(parseAgentspec({ kind: 'chat' }).app.a2a).toBeUndefined();
    expect(dumpAgentspec(emptyAgentspec('chat'))).not.toHaveProperty('a2a');
    expect(dumpAgentspec(emptyAgentspec('chat'))).not.toHaveProperty('pact');
  });
  it('reads and writes the agent as a PACT business', () => {
    const document = {
      kind: 'chat',
      protocols: ['pact'],
      pact: {
        business: {
          enabled: true,
          brand: 'Example Air',
          scopes: {
            'bookings:read': 'See your bookings',
            'bookings:change': 'Change a booking',
          },
          registered_agents: [
            {
              issuer: 'https://agent.example/pact',
              jwks_uri: 'https://agent.example/pact/jwks.json',
            },
          ],
        },
      },
    };
    const { app, problems } = parseAgentspec(document);
    expect(problems).toEqual([]);
    expect(app.pact?.connections).toEqual([]);
    expect(app.pact?.business).toEqual({
      enabled: true,
      brand: 'Example Air',
      scopes: document.pact.business.scopes,
      registeredAgents: [
        {
          issuer: 'https://agent.example/pact',
          jwksUri: 'https://agent.example/pact/jwks.json',
        },
      ],
    });
    // Written back as read: nothing at its default.
    expect(dumpAgentspec(app).pact).toEqual(document.pact);
    // A business configures PACT: refused unless `pact` is listed.
    expect(
      parseAgentspec({ ...document, protocols: [] }).problems.join(' '),
    ).toMatch(/`pact` block configures/);
    // An agent without the block is no business.
    expect(parseAgentspec({ kind: 'chat' }).app.pact).toBeUndefined();
  });
  it('reads and writes the merchants it shops at, each listed protocol', () => {
    const document = {
      kind: 'chat',
      protocols: ['ucp', 'acp'],
      commerce: {
        merchants: [
          {
            id: 'store',
            protocol: 'ucp',
            merchant: 'store.example',
            access: 'write',
            limit: { amount: '50', currency: 'USD' },
          },
          { id: 'outfitters', protocol: 'acp', merchant: 'outfitters.example' },
        ],
      },
    };
    const { app, problems } = parseAgentspec(document);
    expect(problems).toEqual([]);
    expect(app.commerce?.merchants[1]).toEqual({
      ...document.commerce.merchants[1],
      access: 'read',
    });
    // Written back as read: nothing at its default.
    expect(dumpAgentspec(app).commerce).toEqual(document.commerce);
    expect(dumpAgentspec(emptyAgentspec('chat'))).not.toHaveProperty(
      'commerce',
    );
    // A merchant over a protocol it does not list is refused.
    expect(
      parseAgentspec({ ...document, protocols: ['ucp'] }).problems,
    ).toEqual([
      "Its `commerce` block shops over ACP, which it does not list: add 'acp' to `protocols`.",
    ]);
  });
  it('reads and writes the sites it reads signed, its protocol listed', () => {
    const document = {
      kind: 'chat',
      protocols: ['web-bot-auth'],
      signed_fetch: {
        sites: [{ id: 'verifier', site: 'verify.examples.datalayer.run' }],
      },
    };
    const { app, problems } = parseAgentspec(document);
    expect(problems).toEqual([]);
    expect(app.signedFetch?.sites).toEqual(document.signed_fetch.sites);
    // Written back as read; an agent reading no site says nothing of it.
    expect(dumpAgentspec(app).signed_fetch).toEqual(document.signed_fetch);
    expect(dumpAgentspec(emptyAgentspec('chat'))).not.toHaveProperty(
      'signed_fetch',
    );
    // Sites read without Web Bot Auth listed are refused.
    expect(parseAgentspec({ ...document, protocols: [] }).problems).toEqual([
      "Its `signed_fetch` block configures Web Bot Auth, which it does not list: add 'web-bot-auth' to `protocols`.",
    ]);
  });
  it('reads and writes one of a pair of examples', () => {
    const document = {
      kind: 'chat',
      protocols: ['pact'],
      pair: { id: 'guest-desk', role: 'personal_agent' },
    };
    const { app, problems } = parseAgentspec(document);
    expect(problems).toEqual([]);
    expect(app.pair).toEqual({ id: 'guest-desk', role: 'personal_agent' });
    // Written back as read; an agent of no pair says nothing of it.
    expect(dumpAgentspec(app).pair).toEqual(document.pair);
    expect(dumpAgentspec(emptyAgentspec('chat'))).not.toHaveProperty('pair');
    // A side that is not one is refused, in a sentence.
    expect(
      parseAgentspec({
        ...document,
        pair: { id: 'guest-desk', role: 'company' },
      }).problems,
    ).toEqual([
      'One of a pair is its business or its personal_agent, not "company".',
    ]);
  });
  it('reads what a company does once the person confirms from its openapi', () => {
    const operation = (id: string, xPap: Record<string, string>) => ({
      post: {
        operationId: id,
        summary: id,
        'x-pap': xPap,
        responses: {
          '200': {
            description: 'Done',
            content: { 'application/json': { schema: { type: 'object' } } },
          },
        },
      },
    });
    const openapi = {
      openapi: '3.1.0',
      info: { title: 'Orders', version: '1' },
      paths: {
        '/exchange': operation('exchange_order', {
          action: 'orders.exchange',
          tool: 'exchange_order',
          summary: 'Exchange order {order_id} for size {size}',
          scope: 'orders:write',
        }),
        '/cancel': operation('cancel_order', {
          action: 'orders.cancel',
          tool: 'cancel_order',
          summary: 'Cancel order {order_id}',
        }),
        '/ask': { get: { ...operation('ask', {}).post, 'x-pap': undefined } },
      },
    };
    const source = {
      kind: 'chat',
      protocols: ['poppy'],
      pap: {
        profile: 'draft-01',
        company: { enabled: true, extensions: ['operations'] },
      },
      openapi,
    };
    const { app, problems } = parseAgentspec(source);
    expect(problems).toEqual([]);
    expect(app.pap?.company.operations).toEqual([
      {
        action: 'orders.exchange',
        tool: 'exchange_order',
        summary: 'Exchange order {order_id} for size {size}',
      },
      {
        action: 'orders.cancel',
        tool: 'cancel_order',
        summary: 'Cancel order {order_id}',
      },
    ]);
    // Derived, never written back: openapi is the one source.
    expect(dumpAgentspec(app).pap).toEqual(source.pap);
    expect(dumpAgentspec(app).openapi).toEqual(openapi);
    expect(parseAgentspec(dumpAgentspec(app)).app.pap).toEqual(app.pap);
    // Written by hand, refused.
    expect(
      parseAgentspec({
        ...source,
        pap: {
          profile: 'draft-01',
          company: {
            enabled: true,
            extensions: ['operations'],
            operations: [],
          },
        },
      }).problems,
    ).toEqual([
      '`pap.company.operations` are not written: they come from `openapi`, each operation that a person approves carrying `x-pap`.',
    ]);
  });
});
