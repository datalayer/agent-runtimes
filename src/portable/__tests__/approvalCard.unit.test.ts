/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * An approval as every card says it: a message whole, anything
 * else every argument, why it asked apart.
 *
 * @module portable/__tests__/approvalCard
 */

import { describe, expect, it } from 'vitest';
import {
  APPROVAL_CARD_WORDS,
  APPROVE_WORDS,
  approvalCardOf,
  cutOf,
  approveHint,
  approveLabel,
  standingOf,
  standsOf,
  normalizeApproval,
  notesOf,
  seatOfApproval,
} from '..';

describe('an approval that stands for its tool, in its conversation', () => {
  const standing = {
    tool_name: 'create_issue',
    tool_args: { title: 'Bug', _stands: 'github__create_issue' },
  };

  it('says so on its button, with the tool by its full name', () => {
    const card = approvalCardOf(standing);
    expect(card.stands).toBe('github__create_issue');
    expect(card.approve).toBe('Approve for this conversation');
    expect(card.approveHint).toBe(
      'github__create_issue runs without asking again in this conversation.',
    );
    // No argument of the call: never among them.
    expect(JSON.parse(card.raw)).toEqual({ title: 'Bug' });
  });

  it('says Approve, and nothing more, of an approval that covers its call alone', () => {
    const card = approvalCardOf({
      tool_name: 'create_issue',
      tool_args: { title: 'Bug' },
    });
    expect(card).toMatchObject({
      stands: '',
      approve: 'Approve',
      approveHint: '',
    });
    expect(approveLabel('')).toBe(APPROVE_WORDS.approve);
    expect(approveHint('')).toBe('');
    expect(standsOf({ toolArgs: { _stands: 7 } })).toBe('');
  });

  it('is kept by a tool of a server, or by a skill: never by a bare name', () => {
    expect(standingOf('github__create_issue')).toEqual({
      kind: 'tool',
      server: 'github',
      tool: 'create_issue',
    });
    // The server is what comes first: the rest is the tool, whole.
    expect(standingOf('my-server__send__now')).toEqual({
      kind: 'tool',
      server: 'my-server',
      tool: 'send__now',
    });
    expect(standingOf('skill:pdf')).toEqual({ kind: 'skill', skill: 'pdf' });
    expect(standingOf('create_issue')).toBeNull();
    expect(standingOf('__create_issue')).toBeNull();
    expect(standingOf('github__')).toBeNull();
    expect(standingOf('skill:')).toBeNull();
    expect(standingOf('')).toBeNull();
  });
});

describe("the runtime's own notes among what an approval was filed with", () => {
  const notes = {
    _rule: 'Ask first',
    _app: 'desk',
    _agentspec_uid: '01MBB7Q2W3E4R5T6Y7V8X9Z0AB',
    _stands: 'github__create_issue',
    _action_class: 'delete',
    _annotations: { destructiveHint: true },
    _cut: ['title'],
  };

  it('are known by their names and the shape the runtime gives them', () => {
    expect([...notesOf({ title: 'Bug', ...notes })].sort()).toEqual(
      Object.keys(notes).sort(),
    );
    expect([...notesOf({ _check: 'Deletes', _app: 'desk' })]).toEqual([
      '_check',
      '_app',
    ]);
    // Each argument whole, and nothing known of the call: still a note.
    expect([...notesOf({ title: 'Bug', _cut: [] })]).toEqual(['_cut']);
  });

  it.each([
    { _private: 'x' },
    { _rule: 'Why, asked by nobody' },
    { _app: 'desk' },
    { _rule: 'Why', _app: 'a text to read, which no id is' },
    { _rule: ['a'], _app: 'desk' },
    { _agentspec_uid: '01MBB7Q2W3E4R5T6Y7V8X9Z0AB' },
    { _stands: 'on its own' },
    { _cut: '[]' },
    { _cut: ['nowhere'] },
    { _action_class: 'delete' },
    { _annotations: { readOnlyHint: true } },
  ])('are never an argument that only looks like one: %j', given => {
    expect([...notesOf(given)]).toEqual([]);
    const card = approvalCardOf({ tool_name: 'tidy', tool_args: given });
    expect(JSON.parse(card.raw)).toEqual(given);
    expect(card.stands).toBe('');
  });

  it('say which arguments are shown cut, the body of a message too', () => {
    const cutCard = approvalCardOf({
      tool_name: 'update_page',
      tool_args: {
        title: 'T',
        text: 'The start',
        note: 'N',
        _cut: ['text', 'note'],
      },
    });
    expect(cutCard.cut).toBe('Only the beginning is shown: text, note.');
    expect(JSON.parse(cutCard.raw)).not.toHaveProperty('_cut');
    const mail = { to: 'ada@example.com', body: 'The start' };
    const message = approvalCardOf({
      tool_name: 'send_email',
      tool_args: { ...mail, _cut: ['body'] },
    });
    expect(message.message?.body).toBe('The start');
    expect(message.cut).toBe('Only the beginning is shown: body.');
    for (const whole of [
      mail,
      { ...mail, _cut: [] },
      { ...mail, _cut: 'body' },
    ])
      expect(approvalCardOf({ tool_args: whole }).cut).toBe('');
    expect(cutOf({ _cut: ['nowhere'] })).toEqual([]);
  });

  it('leaves an argument of another shape beside them', () => {
    const given = {
      _cut: [],
      _action_class: 'anything',
      _annotations: { title: 'Read this' },
    };
    expect([...notesOf(given)]).toEqual(['_cut']);
  });
});

describe('an approval card', () => {
  it('shows a message whole, its row by recipients and subject, never its body', () => {
    const card = approvalCardOf({
      tool_name: 'send_email',
      tool_args: {
        to: 'ada@example.com',
        subject: 'Report',
        body: 'Attached.',
        _rule: 'Mail asks first',
      },
    });
    expect(card).toMatchObject({
      action: 'Send email',
      why: 'Mail asks first',
      raw: '',
      summary: 'ada@example.com · Report',
    });
    expect(card.message).toMatchObject({
      to: 'ada@example.com',
      body: 'Attached.',
    });
  });

  it('falls back to every argument, complete, without the notes of the runtime', () => {
    const card = approvalCardOf({
      toolName: 'delete-file',
      toolArgs: {
        path: '/a',
        recursive: true,
        _check: 'Deletes',
        _app: 'desk',
      },
    });
    expect(card).toMatchObject({
      action: 'Delete file',
      why: 'Deletes',
      message: null,
      summary: 'Deletes',
    });
    expect(JSON.parse(card.raw)).toEqual({ path: '/a', recursive: true });
    expect(approvalCardOf({ tool_name: '', tool_args: {} })).toMatchObject({
      action: 'An action',
      raw: APPROVAL_CARD_WORDS.noArguments,
    });
  });

  it('names the team seat that asked, on the card and its row', () => {
    const card = approvalCardOf({
      agent_id: 'team:coding-agents/coder',
      tool_name: 'python3 hello.py',
      tool_args: { command: 'python3 hello.py', _rule: 'run a command' },
    });
    expect(card).toMatchObject({
      seat: 'The coder seat of the coding-agents team',
      summary: 'The coder seat of the coding-agents team · run a command',
    });
    expect(
      approvalCardOf({ tool_name: 'x', tool_args: { _rule: 'r' } }).seat,
    ).toBe('');
    expect(seatOfApproval({ team: 'a-team', seat: 'reviewer' })).toEqual({
      team: 'a-team',
      seat: 'reviewer',
    });
    expect(seatOfApproval({ agent_id: 'example-agent' })).toBeNull();
    const record = normalizeApproval({
      uid: 'apr_1',
      agent_id: 'team:coding-agents/coder',
      execution_id: 'exec_1',
      tool_name: 'python3 hello.py',
    });
    expect(record).toMatchObject({
      executionId: 'exec_1',
      team: 'coding-agents',
      seat: 'coder',
    });
  });
});

describe('a call an organization holds', () => {
  it('keeps who asked, whose rule holds it, who answers and on what evidence', () => {
    const record = normalizeApproval({
      uid: 'h-1',
      kind: 'step_up',
      org_uid: 'o-1',
      requester_uid: 'o-1',
      asker_uid: 'u-leo',
      asker_handle: 'leo',
      layer: 'team',
      rule: 'approvalPolicy',
      sentence: 'The team’s rules ask first.',
      settled_by: 'An owner of the organization, never the person who asked.',
      server: 'odoo-accounting',
      resolved_with: { credential: 'pat', client_id: '', ownership: 'iam' },
    });
    expect(record).toMatchObject({
      askerUid: 'u-leo',
      askerHandle: 'leo',
      layer: 'team',
      rule: 'approvalPolicy',
      sentence: 'The team’s rules ask first.',
      settledBy: 'An owner of the organization, never the person who asked.',
      server: 'odoo-accounting',
      resolvedWith: { credential: 'pat', ownership: 'iam' },
    });
    expect(normalizeApproval({ uid: 'apr_2' })).toMatchObject({
      askerUid: '',
      layer: '',
      resolvedWith: {},
    });
  });
});
