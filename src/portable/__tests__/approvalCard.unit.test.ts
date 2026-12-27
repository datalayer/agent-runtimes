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
  approvalCardOf,
  normalizeApproval,
  seatOfApproval,
} from '..';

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

  it('falls back to every non-private argument, complete', () => {
    const card = approvalCardOf({
      toolName: 'delete-file',
      toolArgs: { path: '/a', recursive: true, _check: 'Deletes' },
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
