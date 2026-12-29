/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/*
 * Copyright (c) 2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  ApprovalRefused,
  ApprovalsSocket,
  APPROVALS_SOCKET_WORDS,
  approvalsChannel,
  approvalsSocketUrl,
  PERSONAL_APPROVALS,
  type ApprovalScope,
} from '../approvalsSocket';

type Sent = Record<string, unknown>;

class FakeSocket {
  static all: FakeSocket[] = [];
  sent: Sent[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((event: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;
  onerror: (() => void) | null = null;
  closed = false;
  constructor() {
    FakeSocket.all.push(this);
  }
  send(text: string) {
    this.sent.push(JSON.parse(text));
  }
  close() {
    this.closed = true;
    this.onclose?.();
  }
  say(message: unknown) {
    this.onmessage?.({ data: JSON.stringify(message) });
  }
  last(type: string): Sent {
    return this.sent.filter(message => message.type === type).at(-1)!;
  }
  answer(type: string, fields: Sent) {
    this.say({ type, requestId: this.last(type).requestId, ...fields });
  }
}

const one = (id: string, status = 'pending', at = '2026-12-17T10:00:00Z') => ({
  uid: id,
  status,
  created_at: at,
  tool_name: 'send_email',
});
const ORG: ApprovalScope = { level: 'organization', org: 'o1' };
const HISTORY = 'tool-approvals-history';

let socket: ApprovalsSocket;
const opened = () => FakeSocket.all.at(-1)!;
const listed = (scope = PERSONAL_APPROVALS) =>
  socket.list(scope).approvals?.map(a => `${a.uid} ${a.status}`);
const read = async (approvals: unknown[]) => {
  opened().answer(HISTORY, { data: { approvals } });
  await Promise.resolve();
  await Promise.resolve();
};

beforeEach(() => {
  vi.useFakeTimers();
  FakeSocket.all = [];
  socket = new ApprovalsSocket(() => new FakeSocket() as never);
});
afterEach(() => vi.useRealTimers());

describe('the approvals connection', () => {
  it('is one, whoever watches, closed a moment after the last leaves', () => {
    const first = socket.watch(PERSONAL_APPROVALS);
    const second = socket.watch({ level: 'personal' });
    expect(FakeSocket.all).toHaveLength(1);
    opened().onopen?.();
    expect(opened().sent).toHaveLength(1);
    first();
    first();
    vi.advanceTimersByTime(5000);
    expect(opened().closed).toBe(false);
    second();
    vi.advanceTimersByTime(5000);
    expect(opened().closed).toBe(true);
    vi.advanceTimersByTime(60_000);
    expect(FakeSocket.all).toHaveLength(1);
  });

  it('reads a list, then follows it by its events', async () => {
    socket.watch(PERSONAL_APPROVALS);
    opened().onopen?.();
    expect(listed()).toBeUndefined();
    await read([one('a')]);
    expect(listed()).toEqual(['a pending']);
    const told = (event: string, data: unknown) =>
      opened().say({ channel: 'user:u1', event, data });
    told('tool_approval_created', one('b', 'pending', '2026-12-17T11:00:00Z'));
    told('tool_approval_approved', one('a', 'approved'));
    expect(listed()).toEqual(['b pending', 'a approved']);
    told('tool_approval_deleted', one('a', 'deleted'));
    expect(listed()).toEqual(['b pending']);
  });

  it('keeps what it was told while the list was on its way', async () => {
    socket.watch(PERSONAL_APPROVALS);
    opened().onopen?.();
    opened().say({
      channel: 'user:u1',
      event: 'tool_approval_approved',
      data: one('a', 'approved'),
    });
    await read([one('a', 'pending')]);
    expect(listed()).toEqual(['a approved']);
  });

  it('keeps an organization’s apart from the person’s, on its own channel', async () => {
    socket.watch(PERSONAL_APPROVALS);
    opened().onopen?.();
    await read([]);
    socket.watch(ORG);
    expect(opened().sent.at(-2)).toEqual({
      subscribe: { channels: [approvalsChannel(ORG)] },
    });
    expect(opened().last(HISTORY).scope).toEqual(ORG);
    await read([one('h')]);
    opened().say({
      channel: approvalsChannel(ORG),
      event: 'tool_approval_rejected',
      data: one('h', 'rejected'),
    });
    expect([listed(), listed(ORG)]).toEqual([[], ['h rejected']]);
  });

  it('says why a list could not be read', async () => {
    socket.watch(ORG);
    opened().onopen?.();
    opened().answer(HISTORY, { error: 'Owners only.', status: 403 });
    await vi.advanceTimersByTimeAsync(1);
    expect(socket.list(ORG)).toEqual({
      approvals: null,
      error: 'Owners only.',
    });
  });
});

describe('a decision', () => {
  it('ends with the server’s answer, the approval or the refusal', async () => {
    socket.watch(PERSONAL_APPROVALS);
    opened().onopen?.();
    const yes = socket.decide('a', true, 'Go ahead');
    expect(opened().last('tool_approval_decision')).toMatchObject({
      approvalId: 'a',
      approved: true,
      note: 'Go ahead',
    });
    opened().answer('tool_approval_decision', {
      data: { approval: one('a', 'approved') },
    });
    expect((await yes).status).toBe('approved');
    const late = socket.decide('a', false);
    opened().answer('tool_approval_decision', {
      error: 'Approval is already approved.',
      status: 409,
    });
    await expect(late).rejects.toMatchObject({
      message: 'Approval is already approved.',
      status: 409,
    });
  });

  it('is never left unanswered: offline, dropped or late', async () => {
    await expect(socket.decide('a', true)).rejects.toThrow(
      APPROVALS_SOCKET_WORDS.offline,
    );
    socket.watch(PERSONAL_APPROVALS);
    opened().onopen?.();
    const dropped = socket.decide('a', true);
    opened().onclose?.();
    await expect(dropped).rejects.toBeInstanceOf(ApprovalRefused);
    // Back by itself, and the list read again.
    vi.advanceTimersByTime(1000);
    expect(FakeSocket.all).toHaveLength(2);
    opened().onopen?.();
    expect(opened().last(HISTORY)).toBeTruthy();
    const late = socket.decide('a', true);
    const said = expect(late).rejects.toThrow(APPROVALS_SOCKET_WORDS.late);
    vi.advanceTimersByTime(20_000);
    await said;
  });
});

it('has its address from the service’s', () => {
  expect(approvalsSocketUrl('https://run1.example/', 'a b')).toBe(
    'wss://run1.example/api/ai-agents/v1/ws?token=a%20b',
  );
});
