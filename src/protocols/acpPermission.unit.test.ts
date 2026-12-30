/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A person's answer to an ACP permission request is sent as what it is:
 * an approval selects the option that allows the call once, a rejection the
 * option that rejects it once, a cancel is `cancelled`. A rejection is never
 * sent as a grant, whatever the order of the options the agent offered.
 */

import { describe, expect, it } from 'vitest';
import type { PermissionOption } from '@agentclientprotocol/sdk';
import { ACPAdapter } from './ACPAdapter';
import { decisionOfToolResult, permissionOutcome } from './acpPermission';

const OPTIONS: PermissionOption[] = [
  { optionId: 'always', name: 'Always allow', kind: 'allow_always' },
  { optionId: 'once', name: 'Allow', kind: 'allow_once' },
  { optionId: 'no', name: 'Reject', kind: 'reject_once' },
  { optionId: 'never', name: 'Never', kind: 'reject_always' },
];

const CALL = 'call-1';
const OPEN = 1;

/** An adapter on a socket that keeps what is sent, asked permission for a call. */
function asked(options: PermissionOption[] = OPTIONS): {
  adapter: ACPAdapter;
  sent: Array<Record<string, any>>;
} {
  const sent: Array<Record<string, any>> = [];
  const adapter = new ACPAdapter({
    protocol: 'acp',
    baseUrl: 'http://localhost:8765',
    agentId: 'demo',
  } as any);
  const inside = adapter as any;
  inside.ws = {
    readyState: OPEN,
    send: (text: string) => sent.push(JSON.parse(text)),
    close: () => undefined,
  };
  inside.session = { sessionId: 's-1', agentId: 'demo', status: 'active' };
  inside.handleMessage({
    data: JSON.stringify({
      jsonrpc: '2.0',
      id: 7,
      method: 'session/request_permission',
      params: {
        sessionId: 's-1',
        toolCall: { toolCallId: CALL, title: 'github__create_issue' },
        options,
      },
    }),
  });
  expect(adapter.getPendingPermission()?.requestId).toBe(7);
  return { adapter, sent };
}

describe('what a decision is sent as', () => {
  it('approves with the option that allows once, never the first or a standing one', () => {
    expect(permissionOutcome(OPTIONS, 'approve')).toEqual({
      outcome: 'selected',
      optionId: 'once',
    });
    // A standing grant only when it is named.
    expect(permissionOutcome(OPTIONS, 'approve', 'always')).toEqual({
      outcome: 'selected',
      optionId: 'always',
    });
  });

  it('refuses an approval the options cannot say', () => {
    expect(() => permissionOutcome(OPTIONS, 'approve', 'no')).toThrow(
      'no option no that allows',
    );
    expect(() => permissionOutcome(OPTIONS, 'approve', 'absent')).toThrow();
    expect(() =>
      permissionOutcome([OPTIONS[0], OPTIONS[2]], 'approve'),
    ).toThrow('allows this call once');
  });

  it('rejects with the option that rejects once, cancelled when none is offered', () => {
    expect(permissionOutcome(OPTIONS, 'reject')).toEqual({
      outcome: 'selected',
      optionId: 'no',
    });
    expect(permissionOutcome([OPTIONS[0], OPTIONS[1]], 'reject')).toEqual({
      outcome: 'cancelled',
    });
  });

  it('cancels as cancelled', () => {
    expect(permissionOutcome(OPTIONS, 'cancel')).toEqual({
      outcome: 'cancelled',
    });
  });

  it('reads an approval only from a result that says it', () => {
    expect(
      decisionOfToolResult({ success: true, result: { approved: true } }),
    ).toBe('approve');
    expect(
      decisionOfToolResult({ success: false, result: { approved: false } }),
    ).toBe('reject');
    expect(
      decisionOfToolResult({ success: false, result: { cancelled: true } }),
    ).toBe('cancel');
    // A failure, a result with no decision: no grant.
    expect(
      decisionOfToolResult({ success: false, error: 'Unknown tool' }),
    ).toBe('reject');
    expect(decisionOfToolResult({ success: true, result: 'done' })).toBe(
      'reject',
    );
    expect(
      decisionOfToolResult({ success: false, result: { approved: true } }),
    ).toBe('reject');
  });
});

describe('the ACP adapter answers a permission request', () => {
  it('approve: the option that allows once is selected', async () => {
    const { adapter, sent } = asked();
    await adapter.sendToolResult(CALL, {
      toolCallId: CALL,
      success: true,
      result: { approved: true, message: 'Tool call approved by user.' },
    });
    expect(sent).toEqual([
      {
        jsonrpc: '2.0',
        id: 7,
        result: { outcome: { outcome: 'selected', optionId: 'once' } },
      },
    ]);
    expect(adapter.getPendingPermission()).toBeNull();
  });

  it('reject: the option that rejects once is selected, never a grant', async () => {
    const { adapter, sent } = asked();
    await adapter.sendToolResult(CALL, {
      toolCallId: CALL,
      success: false,
      result: { approved: false, message: 'Tool call rejected by user.' },
      error: 'Tool approval rejected by user',
    });
    expect(sent).toEqual([
      {
        jsonrpc: '2.0',
        id: 7,
        result: { outcome: { outcome: 'selected', optionId: 'no' } },
      },
    ]);
    expect(adapter.getPendingPermission()).toBeNull();
  });

  it('cancel: the request is answered cancelled', async () => {
    const { adapter, sent } = asked();
    await adapter.sendToolResult(CALL, {
      toolCallId: CALL,
      success: false,
      result: { cancelled: true },
    });
    expect(sent[0].result).toEqual({ outcome: { outcome: 'cancelled' } });

    const direct = asked();
    direct.adapter.cancelPermission();
    expect(direct.sent[0].result).toEqual({
      outcome: { outcome: 'cancelled' },
    });
    expect(direct.adapter.getPendingPermission()).toBeNull();
  });

  it('a failed result of the call grants nothing', async () => {
    const { adapter, sent } = asked();
    await adapter.sendToolResult(CALL, {
      toolCallId: CALL,
      success: false,
      error: 'Unknown tool',
    });
    expect(sent[0].result).toEqual({
      outcome: { outcome: 'selected', optionId: 'no' },
    });
  });

  it('the result of another call leaves the request waiting', async () => {
    const { adapter, sent } = asked();
    await adapter.sendToolResult('call-2', {
      toolCallId: 'call-2',
      success: true,
      result: { approved: true },
    });
    expect(sent).toEqual([]);
    expect(adapter.getPendingPermission()?.requestId).toBe(7);
  });

  it('grant, reject and cancel by name say the same', () => {
    const granted = asked();
    granted.adapter.grantPermission();
    expect(granted.sent[0].result.outcome).toEqual({
      outcome: 'selected',
      optionId: 'once',
    });
    const rejected = asked();
    rejected.adapter.rejectPermission();
    expect(rejected.sent[0].result.outcome).toEqual({
      outcome: 'selected',
      optionId: 'no',
    });
  });

  it('a session cancelled answers the request cancelled first', async () => {
    const { adapter, sent } = asked();
    await adapter.terminateSession();
    expect(sent[0].result).toEqual({ outcome: { outcome: 'cancelled' } });
    expect(sent[1].method).toBe('session/cancel');
  });
});
