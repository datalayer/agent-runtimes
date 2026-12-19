/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The Agentspec as a YAML file a person also edits: what the Canvas writes back
 * keeps what the person wrote — the comments, the order, the quoting — and
 * changes only what changed.
 */

import { describe, expect, it } from 'vitest';
import { AGENT_CATALOGUE } from '../../specs/agentCatalogue';
import { AGENT_SOURCES } from '../../specs/agentSources';
import type { AgentSpec } from '../../types/agentspecs';
import { dumpAgentspec, parseAgentspec } from '../agents/agentspec';
import { readAgentspecYaml, writeAgentspecYaml } from '../agents/yaml';

const FILE = `# The support desk of the Cloud product.
schema: agent/v1
id: support-desk
name: Support Desk # shown in the header
kind: chat
emoji: "🛟"

# What it is told.
system_prompt: Answer from the documentation of the Cloud product.

mcp_servers:
  # Read only: it answers, it does not file.
  - tavily:0.0.1
  - server: google-workspace:0.0.1
    access: write
    only: ["*gmail*"] # mail, nothing else

rules:
  # Never without me.
  - action: Send a message
    applies_to: send
    behaviour: ask_first

suggestions:
  - text: >-
      How do I reset my password? I have lost the device I used to sign in with,
      and the recovery address is one I no longer read.
    summary: Reset my password

interface:
  accent: sky
`;

const edit = (change: (app: AgentSpec) => void): string => {
  const { app, problems } = readAgentspecYaml(FILE);
  expect(problems).toEqual([]);
  change(app);
  return writeAgentspecYaml(app, FILE);
};

describe('reading a YAML file', () => {
  it('reads the agent it holds', () => {
    const { app, problems } = readAgentspecYaml(FILE);
    expect(problems).toEqual([]);
    expect(app.name).toBe('Support Desk');
    expect(app.emoji).toBe('🛟');
    expect(app.mcpServers[1]).toEqual({
      server: 'google-workspace:0.0.1',
      access: 'write',
      as: 'owner',
      only: ['*gmail*'],
    });
    expect(app.suggestions[0].text).toBe(
      'How do I reset my password? I have lost the device I used to sign in with, and the recovery address is one I no longer read.',
    );
  });

  it('says where YAML itself is wrong, with the line', () => {
    const { problems, app } = readAgentspecYaml(
      'id: a\nkind: [chat\nname: A\n',
    );
    expect(problems.length).toBeGreaterThan(0);
    expect(problems[0]).toMatch(/^Line \d+: /);
    // Whole all the same: an editor opens it.
    expect(app.kind).toBe('chat');
  });

  it('reads every agent of the catalogue from the file it would write', () => {
    for (const [id, source] of Object.entries(AGENT_SOURCES)) {
      const text = writeAgentspecYaml(parseAgentspec(source).app);
      const { app, problems } = readAgentspecYaml(text);
      expect(problems, id).toEqual([]);
      expect(dumpAgentspec(app), id).toEqual(source);
    }
  });
});

describe('writing into a file that exists', () => {
  it('gives the file back untouched when nothing changed', () => {
    expect(edit(() => undefined)).toBe(FILE);
  });

  it('changes one field and keeps every comment', () => {
    const written = edit(app => {
      app.name = 'Help Desk';
    });
    expect(written).toBe(
      FILE.replace('name: Support Desk ', 'name: Help Desk '),
    );
    for (const comment of [
      '# The support desk of the Cloud product.',
      '# shown in the header',
      '# What it is told.',
      '# Read only: it answers, it does not file.',
      '# mail, nothing else',
      '# Never without me.',
    ]) {
      expect(written, comment).toContain(comment);
    }
  });

  it('keeps the order the person chose, and the way they quoted', () => {
    const written = edit(app => {
      app.interface.accent = 'rose';
    });
    // `emoji` stays where it was written, before its system prompt, though the spec puts it last.
    expect(written.indexOf('emoji:')).toBeLessThan(
      written.indexOf('system_prompt:'),
    );
    expect(written).toContain('emoji: "🛟"');
    expect(written).toContain('only: ["*gmail*"]');
    expect(written).toContain('accent: rose');
    expect(written).toContain(
      'text: >-\n      How do I reset my password? I have lost the device I used to sign in with,\n      and the recovery address is one I no longer read.',
    );
  });

  it('keeps a comment with its item when the list grows or is reordered', () => {
    const written = edit(app => {
      app.mcpServers = [
        { server: 'slack:0.0.1', access: 'read', as: 'owner', only: [] },
        app.mcpServers[1],
        app.mcpServers[0],
      ];
    });
    const { app } = readAgentspecYaml(written);
    expect(app.mcpServers.map(connection => connection.server)).toEqual([
      'slack:0.0.1',
      'google-workspace:0.0.1',
      'tavily:0.0.1',
    ]);
    // The comment written on the mail connection is still on it.
    expect(written).toContain('only: ["*gmail*"] # mail, nothing else');
    expect(written.indexOf('slack:0.0.1')).toBeLessThan(
      written.indexOf('server: google-workspace'),
    );
  });

  it('puts a field that is new where the spec puts it', () => {
    const written = edit(app => {
      app.description = 'Answers questions about the Cloud product.';
      app.goal = '';
      app.evals.cases = [{ ask: 'Hello?', expect: 'It greets.' }];
    });
    const keys = written
      .split('\n')
      .filter(line => /^[a-z_]+:/.test(line))
      .map(line => line.split(':')[0]);
    // After `name`, where the spec declares it (its kind, a chat, is the
    // default) — not at the end of the file.
    expect(keys.indexOf('description')).toBe(keys.indexOf('name') + 1);
    expect(keys.indexOf('evals')).toBeGreaterThan(keys.indexOf('interface'));
    expect(readAgentspecYaml(written).app.evals.cases).toHaveLength(1);
  });

  it('removes what is no longer said, and only that', () => {
    const written = edit(app => {
      app.rules = [];
    });
    expect(written).not.toContain('rules:');
    expect(written).not.toContain('Send a message');
    expect(written).toContain('# Read only: it answers, it does not file.');
    expect(readAgentspecYaml(written).app.rules).toEqual([]);
  });

  it('always reads back as the agent that was written', () => {
    const changes: Array<(app: AgentSpec) => void> = [
      app => {
        app.kind = 'worker';
        app.goal = 'Keep the desk tidy.';
        app.triggers = [
          {
            type: 'schedule',
            cron: '0 8 * * *',
            event: '',
            at: '',
            description: '',
            prompt: '',
          },
        ];
      },
      app => {
        app.rules.push({
          action: 'Delete',
          appliesTo: ['delete'],
          behaviour: 'leave_to_me',
        });
        app.rules.reverse();
      },
      app => {
        app.mcpServers = [];
        app.permissions.computer.browse = true;
      },
      app => {
        app.suggestions = [];
        app.interface.settings = {
          type: 'object',
          properties: {
            product: {
              type: 'string',
              title: 'Product',
              enum: ['Cloud', 'Desktop'],
            },
          },
        };
      },
    ];
    for (const change of changes) {
      const { app } = readAgentspecYaml(FILE);
      change(app);
      const written = writeAgentspecYaml(app, FILE);
      expect(dumpAgentspec(readAgentspecYaml(written).app)).toEqual(
        dumpAgentspec(app),
      );
    }
  });
});

describe('what the review asked', () => {
  it('puts a new nested field where the spec puts it, not at the end', () => {
    const written = edit(app => {
      app.welcomeMessage = 'Ask me about the Cloud product.';
    });
    expect(written.indexOf('welcome_message:')).toBeLessThan(
      written.indexOf('suggestions:'),
    );
    expect(written.indexOf('welcome_message:')).toBeGreaterThan(
      written.indexOf('rules:'),
    );
  });

  it('keeps a default its author wrote out, when nothing changed', () => {
    const spelled = FILE.replace(
      'kind: chat\n',
      'kind: chat\nenabled: true # on by default\n',
    )
      .replace(
        '  - server: google-workspace:0.0.1\n    access: write\n',
        '  - server: google-workspace:0.0.1\n    access: write\n    as: owner\n',
      )
      .concat('tags: []\n');
    const { app, problems } = readAgentspecYaml(spelled);
    expect(problems).toEqual([]);
    expect(writeAgentspecYaml(app, spelled)).toBe(spelled);
    // And when something else changes, the defaults stay too.
    app.name = 'Help Desk';
    const changed = writeAgentspecYaml(app, spelled);
    expect(changed).toContain('enabled: true # on by default');
    expect(changed).toContain('    as: owner\n');
    expect(changed).toContain('tags: []');
  });

  it('removes a key whose value went back to the default', () => {
    const off = FILE.replace('kind: chat\n', 'kind: chat\nenabled: false\n');
    const { app } = readAgentspecYaml(off);
    app.enabled = true;
    const written = writeAgentspecYaml(app, off);
    expect(written).not.toContain('enabled:');
    expect(readAgentspecYaml(written).app.enabled).toBe(true);
  });
});

describe('what the first save settles', () => {
  it('puts one space before a comment and folds long text, once', () => {
    const loose = FILE.replace(
      'name: Support Desk # shown',
      'name: Support Desk      # shown',
    ).replace(
      'I have lost the device I used to sign in with,\n      and',
      'I have lost the device\n      I used to sign in with, and',
    );
    expect(loose).not.toBe(FILE);
    const { app } = readAgentspecYaml(loose);
    const once = writeAgentspecYaml(app, loose);
    expect(once).toBe(FILE);
    expect(writeAgentspecYaml(readAgentspecYaml(once).app, once)).toBe(once);
  });
});

describe('writing a file afresh', () => {
  it('writes the canonical document: the spec’s keys in the spec’s order', () => {
    const text = writeAgentspecYaml(AGENT_CATALOGUE['web-investigator']);
    expect(text.startsWith('schema: agent/v1\nid: web-investigator\n')).toBe(
      true,
    );
    expect(text.indexOf('\nname:')).toBeLessThan(
      text.indexOf('\nsystem_prompt:'),
    );
    expect(text.indexOf('\nmcp_servers:')).toBeLessThan(
      text.indexOf('\ninterface:'),
    );
  });

  it('assumes no accent when it names none, and writes one when it does', () => {
    const plain = parseAgentspec({ id: 'a', name: 'A', kind: 'chat' }).app;
    expect(plain.interface.accent).toBeUndefined();
    expect(writeAgentspecYaml(plain)).not.toContain('accent:');
    const green = parseAgentspec({
      id: 'a',
      name: 'A',
      kind: 'chat',
      interface: { accent: 'green' },
    }).app;
    expect(green.interface.accent).toBe('green');
    expect(writeAgentspecYaml(green)).toContain('accent: green');
  });

  it('writes afresh when what was there cannot be read', () => {
    const app = parseAgentspec({ id: 'a', name: 'A', kind: 'chat' }).app;
    const fresh = writeAgentspecYaml(app);
    expect(writeAgentspecYaml(app, 'kind: [chat\n')).toBe(fresh);
    expect(writeAgentspecYaml(app, '')).toBe(fresh);
    expect(writeAgentspecYaml(app, '- a list\n- not a mapping\n')).toBe(fresh);
  });
});
