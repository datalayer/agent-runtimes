/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * What an agent does when its agent calls a tool.
 *
 * The engine is the Shield's. `AGENT_BEHAVIOURS` is what agentspecs decided
 * for every agent of the catalogue: with the catalogue's tables, the engine
 * has to agree with it, tool for tool.
 */

import { describe, expect, it } from 'vitest';
import {
  BEHAVIOURS,
  DEFAULT_BEHAVIOURS,
  classesOf,
  gives,
  isReadOnly,
  toolBehaviours,
  toolEscalations,
} from '@datalayer/agent-shield';
import {
  AGENT_BEHAVIOURS,
  AGENT_ESCALATIONS,
  SERVER_ACTIONS,
  BACKEND_TOOL_ACTIONS,
} from '../../specs/actions';
import { AGENT_CATALOGUE } from '../../specs/agentCatalogue';
import type {
  ActionClass,
  AgentBehaviour,
  AgentSpec,
} from '../../types/agentspecs';
import { TABLES, behaviourFor, isMarked } from '../agents/rules';

const app = (
  changes: Partial<AgentSpec> = {},
): Pick<AgentSpec, 'mcpServers' | 'rules'> => ({
  mcpServers: [
    {
      server: 'google-workspace:0.0.1',
      access: 'write',
      as: 'owner',
      only: [],
    },
  ],
  rules: [],
  ...changes,
});

const rule = (appliesTo: string[], behaviour: AgentBehaviour) => ({
  action: `The rule on ${appliesTo.join(', ')}`,
  appliesTo,
  behaviour,
});

describe('action classes', () => {
  it('every tool of the catalogue has a class', () => {
    for (const [tool, classes] of Object.entries(BACKEND_TOOL_ACTIONS)) {
      expect(classes.length, tool).toBeGreaterThan(0);
    }
  });

  it('a server that was checked classes its tools, and one that was not classes nothing', () => {
    for (const [server, actions] of Object.entries(SERVER_ACTIONS)) {
      expect(Boolean(actions.checked), server).toBe(
        Object.keys(actions.tools).length > 0,
      );
    }
  });

  it('reads a class by reference, with or without a version', () => {
    expect(classesOf('tavily.tavily_search', TABLES)).toEqual(['read']);
    expect(
      classesOf('google-workspace:0.0.1.send_gmail_message', TABLES),
    ).toEqual(['send']);
    expect(classesOf('runtime-send-mail:0.0.1', TABLES)).toEqual(['send']);
    expect(classesOf('chart.generate_pie_chart', TABLES)).toEqual(['read']);
  });

  it('gives an unknown tool no class, and never takes it for a reader', () => {
    expect(classesOf('github.create_issue', TABLES)).toEqual([]);
    expect(classesOf('google-workspace.a_tool_added_tomorrow', TABLES)).toEqual(
      [],
    );
    expect(classesOf('constructor.toString', TABLES)).toEqual([]);
    expect(classesOf('toString', TABLES)).toEqual([]);
    expect(isReadOnly([])).toBe(false);
    expect(isReadOnly(['read'])).toBe(true);
    expect(isReadOnly(['read', 'write'])).toBe(false);
  });
});

describe('what a rule decides', () => {
  it('agrees with agentspecs on every tool of every agent of the catalogue', () => {
    for (const [id, expected] of Object.entries(AGENT_BEHAVIOURS)) {
      expect(toolBehaviours(AGENT_CATALOGUE[id], TABLES), id).toEqual(expected);
    }
    for (const [id, expected] of Object.entries(AGENT_ESCALATIONS)) {
      expect(toolEscalations(AGENT_CATALOGUE[id], TABLES), id).toEqual(
        expected,
      );
    }
    expect(
      Object.keys(AGENT_ESCALATIONS['inbox-triage']).length,
    ).toBeGreaterThan(0);
    expect(Object.keys(AGENT_BEHAVIOURS).sort()).toEqual(
      Object.keys(AGENT_CATALOGUE).sort(),
    );
  });

  it('does the reading, and waits for a person on anything that acts', () => {
    expect(DEFAULT_BEHAVIOURS.read).toBe('do_it');
    for (const acting of [
      'write',
      'send',
      'buy',
      'delete',
      'publish',
    ] as ActionClass[]) {
      expect(DEFAULT_BEHAVIOURS[acting]).toBe('ask_first');
    }
    expect(behaviourFor(app(), 'google-workspace.search_gmail_messages')).toBe(
      'do_it',
    );
    expect(behaviourFor(app(), 'google-workspace.draft_gmail_message')).toBe(
      'ask_first',
    );
    expect(behaviourFor(app(), 'google-workspace.send_gmail_message')).toBe(
      'ask_first',
    );
  });

  it('lets a rule on a class decide every tool of that class', () => {
    for (const action of Object.keys(DEFAULT_BEHAVIOURS) as ActionClass[]) {
      for (const behaviour of BEHAVIOURS) {
        const ruled = app({ rules: [rule([action], behaviour)] });
        expect(
          behaviourFor(ruled, 'google-workspace.some_tool', {
            classes: [action],
          }),
        ).toBe(behaviour);
      }
    }
  });

  it('takes the most restricted class of a tool that does several things', () => {
    const ruled = app({
      rules: [rule(['write'], 'do_it'), rule(['delete'], 'leave_to_me')],
    });
    expect(behaviourFor(ruled, 'google-workspace.manage_event')).toBe(
      'leave_to_me',
    );
    expect(behaviourFor(ruled, 'google-workspace.draft_gmail_message')).toBe(
      'do_it',
    );
  });

  it('lets a rule that names a tool win over the rule on its class', () => {
    const ruled = app({
      rules: [
        rule(['write'], 'ask_first'),
        rule(['google-workspace:0.0.1.modify_gmail_message_labels'], 'do_it'),
      ],
    });
    const label = 'google-workspace.modify_gmail_message_labels';
    expect(
      behaviourFor(ruled, label, {
        arguments: { remove_label_ids: ['INBOX'] },
      }),
    ).toBe('do_it');
    expect(behaviourFor(ruled, 'google-workspace.draft_gmail_message')).toBe(
      'ask_first',
    );
  });

  it('asks first for a tool the catalogue marks, unless a rule names it', () => {
    const echo = 'runtime-sensitive-echo';
    expect(isMarked(`${echo}:0.0.1`)).toBe(true);
    expect(isMarked('runtime-echo')).toBe(false);
    // A server's tool of the same name is not the catalogue's.
    expect(isMarked(`google-workspace.${echo}`)).toBe(false);
    expect(behaviourFor(app(), 'runtime-echo')).toBe('do_it');
    expect(behaviourFor(app(), echo)).toBe('ask_first');
    const reads = rule(['read'], 'do_it');
    expect(behaviourFor(app({ rules: [reads] }), echo)).toBe('ask_first');
    const refuses = rule(['read'], 'leave_to_me');
    expect(behaviourFor(app({ rules: [refuses] }), echo)).toBe('leave_to_me');
    const named = rule([echo], 'do_it');
    expect(behaviourFor(app({ rules: [reads, named] }), echo)).toBe('do_it');
  });

  it('decides on what the tool is asked, and on the worst when nobody says', () => {
    const label = 'google-workspace.modify_gmail_message_labels';
    const drive = 'google-workspace.update_drive_file';
    expect(classesOf(label, TABLES, { remove_label_ids: ['INBOX'] })).toEqual([
      'write',
    ]);
    expect(
      classesOf(label, TABLES, { add_label_ids: ['STARRED', 'trash'] }),
    ).toEqual(['write', 'delete']);
    expect(classesOf(label, TABLES)).toEqual(['write', 'delete']);
    expect(classesOf(drive, TABLES, { trashed: 1 })).toEqual(['write']);
    expect(classesOf(drive, TABLES, { trashed: true })).toEqual([
      'write',
      'delete',
    ]);
    const ruled = app({ rules: [rule([label], 'do_it')] });
    const trash = { arguments: { add_label_ids: ['TRASH'] } };
    expect(
      behaviourFor(ruled, label, { arguments: { add_label_ids: ['STARRED'] } }),
    ).toBe('do_it');
    expect(behaviourFor(ruled, label, trash)).toBe('ask_first');
    expect(behaviourFor(ruled, label)).toBe('ask_first');
    const forbidden = app({
      rules: [rule([label], 'do_it'), rule(['delete'], 'leave_to_me')],
    });
    expect(behaviourFor(forbidden, label, trash)).toBe('leave_to_me');
  });

  it('takes a forward outside the organization for a publish, as Python does', () => {
    const send = 'google-workspace.send_gmail_message';
    const mailbox = { user_google_email: 'eric@datalayer.io' };
    expect(
      classesOf(send, TABLES, {
        ...mailbox,
        to: 'client@acme.com',
        thread_id: 't',
      }),
    ).toEqual(['send']);
    const forward = { ...mailbox, forward_message_id: 'm1' };
    expect(
      classesOf(send, TABLES, { ...forward, to: 'Ana <ana@datalayer.io>' }),
    ).toEqual(['send']);
    expect(
      classesOf(send, TABLES, { ...forward, to: 'lawyer@firm.com' }),
    ).toEqual(['send', 'publish']);
    expect(
      classesOf(send, TABLES, {
        ...forward,
        bcc: 'ana@datalayer.io, x@gmail.com',
      }),
    ).toEqual(['send', 'publish']);
    expect(
      classesOf(send, TABLES, {
        forward_message_id: 'm1',
        to: 'ana@datalayer.io',
      }),
    ).toEqual(['send', 'publish']);
    expect(classesOf(send, TABLES)).toEqual(['send']);
    const triage = AGENT_CATALOGUE['inbox-triage'];
    expect(
      behaviourFor(triage, send, {
        arguments: { ...forward, to: 'ana@datalayer.io' },
      }),
    ).toBe('ask_first');
    expect(
      behaviourFor(triage, send, {
        arguments: { ...forward, to: 'lawyer@firm.com' },
      }),
    ).toBe('leave_to_me');
  });

  it('leaves a tool nobody classed to the person, unless a rule names it', () => {
    expect(behaviourFor(app(), 'google-workspace.a_tool_added_tomorrow')).toBe(
      'leave_to_me',
    );
    const named = app({
      rules: [rule(['google-workspace.a_tool_added_tomorrow'], 'ask_first')],
    });
    expect(behaviourFor(named, 'google-workspace.a_tool_added_tomorrow')).toBe(
      'ask_first',
    );
  });

  it('reads the strictest of two rules on the same class, wherever it is written', () => {
    const send = 'google-workspace.send_gmail_message';
    const free = rule(['send'], 'do_it');
    const kept = rule(['send'], 'leave_to_me');
    expect(behaviourFor(app({ rules: [free, kept] }), send)).toBe(
      'leave_to_me',
    );
    expect(behaviourFor(app({ rules: [kept, free] }), send)).toBe(
      'leave_to_me',
    );
  });

  it('decides nothing from a rule it cannot read', () => {
    const wrong = rule(['send'], 'whatever' as AgentBehaviour);
    expect(() =>
      behaviourFor(app({ rules: [wrong] }), 'tavily.tavily_search'),
    ).toThrow('whatever');
  });

  it('reaches nothing the agent does not name', () => {
    expect(behaviourFor(app(), 'tavily.tavily_search')).toBe('leave_to_me');
    const scoped = app({
      mcpServers: [
        {
          server: 'google-workspace',
          access: 'write',
          as: 'user',
          only: ['*gmail*'],
        },
      ],
    });
    expect(behaviourFor(scoped, 'google-workspace.search_gmail_messages')).toBe(
      'do_it',
    );
    expect(behaviourFor(scoped, 'google-workspace.search_drive_files')).toBe(
      'leave_to_me',
    );
  });

  it('carries no tool that acts on a connection that only reads', () => {
    const reader = app({
      mcpServers: [
        { server: 'google-workspace', access: 'read', as: 'owner', only: [] },
      ],
      rules: [rule(['send'], 'do_it')],
    });
    expect(behaviourFor(reader, 'google-workspace.search_gmail_messages')).toBe(
      'do_it',
    );
    expect(behaviourFor(reader, 'google-workspace.send_gmail_message')).toBe(
      'leave_to_me',
    );
  });

  it('has Inbox triage read and draft alone, send on approval, and delete nothing', () => {
    const decided = toolBehaviours(AGENT_CATALOGUE['inbox-triage'], TABLES);
    expect(decided['google-workspace.search_gmail_messages']).toBe('do_it');
    expect(decided['google-workspace.draft_gmail_message']).toBe('do_it');
    expect(decided['google-workspace.send_gmail_message']).toBe('ask_first');
    expect(decided['google-workspace.manage_gmail_filter']).toBe('ask_first');
    const triage = AGENT_CATALOGUE['inbox-triage'];
    expect(
      behaviourFor(triage, 'google-workspace.modify_gmail_message_labels', {
        arguments: { add_label_ids: ['TRASH'] },
      }),
    ).toBe('leave_to_me');
    expect(
      behaviourFor(triage, 'google-workspace.manage_gmail_label', {
        arguments: { action: 'delete' },
      }),
    ).toBe('leave_to_me');
    expect(decided['google-workspace.search_drive_files']).toBe('leave_to_me');
    for (const [tool, behaviour] of Object.entries(decided)) {
      if (behaviour === 'do_it') {
        expect(tool).toContain('gmail');
        expect(
          classesOf(tool, TABLES, {}).every(
            item => item === 'read' || item === 'write',
          ),
          tool,
        ).toBe(true);
      }
    }
  });
});

describe('what a connection gives', () => {
  const at = (server: string, access: 'read' | 'write') =>
    app({ mcpServers: [{ server, access, as: 'owner', only: [] }] });

  it('a read connection gives no tool that writes, anywhere in the catalogue', () => {
    for (const [server, actions] of Object.entries(SERVER_ACTIONS)) {
      for (const name of Object.keys(actions.tools)) {
        const ref = `${server}.${name}`;
        expect(gives(at(server, 'read'), ref, TABLES), ref).toBe(
          isReadOnly(classesOf(ref, TABLES)),
        );
        expect(gives(at(server, 'write'), ref, TABLES), ref).toBe(true);
      }
    }
  });

  it('takes a tool nobody classed to write', () => {
    expect(gives(at('github', 'read'), 'github.create_issue', TABLES)).toBe(
      false,
    );
    expect(gives(at('github', 'write'), 'github.create_issue', TABLES)).toBe(
      true,
    );
  });

  it('gives nothing without a connection, nor outside its only', () => {
    const triage = AGENT_CATALOGUE['inbox-triage'];
    expect(gives(triage, 'tavily.tavily_search', TABLES)).toBe(false);
    expect(gives(triage, 'google-workspace.search_drive_files', TABLES)).toBe(
      false,
    );
    expect(gives(triage, 'google-workspace.send_gmail_message', TABLES)).toBe(
      true,
    );
    expect(() => gives(triage, 'runtime-echo', TABLES)).toThrow(
      'not a tool of a server',
    );
  });
});
