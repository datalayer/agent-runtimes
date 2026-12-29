/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/*
 * Copyright (c) 2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Approvals, over the ai-agents websocket: the one way a surface reads what
 * waits for a person, answers it, and hears that it was answered elsewhere.
 *
 * One connection holds the lists of every scope being watched (a person's, an
 * organization's, a team's). A list is asked for (`tool-approvals-history`)
 * each time the connection opens, then kept by the `tool_approval_*` events.
 * A decision is a request with an answer: the approval as settled, or
 * `ApprovalRefused` with the sentence to show. Nothing is guessed: a list
 * changes when the server says so.
 *
 * No React and no host API: the host gives the address and how to open it.
 *
 * @module portable/approvalsSocket
 */

import { normalizeApproval, type ApprovalRecord } from './approvals';

/** Whose approvals: a person's own, an organization's or a team's. */
export type ApprovalScope = {
  level: 'personal' | 'organization' | 'team';
  org?: string;
  team?: string;
};

export const PERSONAL_APPROVALS: ApprovalScope = { level: 'personal' };

export type ApprovalsConnection = 'connecting' | 'connected' | 'closed';

/** The approvals of a scope: `null` until they were read once. */
export type ApprovalsList = {
  approvals: readonly ApprovalRecord[] | null;
  /** Why the list could not be read, or `''`. */
  error: string;
};

/** What a WebSocket must do here: the browser's, or `ws`'s. */
export type SocketLike = {
  send: (text: string) => void;
  close: () => void;
  onopen: ((event: never) => void) | null;
  onmessage: ((event: never) => void) | null;
  onclose: ((event: never) => void) | null;
  onerror: ((event: never) => void) | null;
};

/** What is said when the connection, and not the server, is why. */
export const APPROVALS_SOCKET_WORDS = {
  offline: 'You are offline from Datalayer. Nothing was sent: try again.',
  dropped:
    'The connection closed before this was answered. The list says where it stands.',
  late: 'This was not answered in time. The list says where it stands.',
} as const;

/** A request the server refused, or that had no answer (`status` 0). */
export class ApprovalRefused extends Error {
  readonly status: number;

  constructor(reason: string, status: number) {
    super(reason);
    this.name = 'ApprovalRefused';
    this.status = status;
  }
}

/** A scope as a key: two objects saying the same scope share one list. */
export const approvalScopeKey = (scope: ApprovalScope): string =>
  [scope.level, scope.org ?? '', scope.team ?? ''].join(':');

/** The channel an organization's or a team's are told on; `''` for a person's, subscribed by the server. */
export const approvalsChannel = (scope: ApprovalScope): string =>
  scope.level === 'organization'
    ? `approvals:organization:${scope.org ?? ''}`
    : scope.level === 'team'
      ? `approvals:team:${scope.org ?? ''}:${scope.team ?? ''}`
      : '';

/** The address of the websocket, from the ai-agents service's. */
export function approvalsSocketUrl(aiAgentsUrl: string, token: string): string {
  const base = aiAgentsUrl.replace(/\/+$/, '').replace(/^http/, 'ws');
  return `${base}/api/ai-agents/v1/ws?token=${encodeURIComponent(token)}`;
}

const ANSWER_MS = 15_000;
const LINGER_MS = 2_000;
const FIRST_RETRY_MS = 1_000;
const LAST_RETRY_MS = 30_000;

const NOT_READ: ApprovalsList = { approvals: null, error: '' };

type Message = Record<string, unknown>;

type Watched = {
  scope: ApprovalScope;
  watchers: number;
  list: ApprovalsList;
  /** What events said since the list was asked for: newer than the answer on its way. */
  since: Map<string, ApprovalRecord | null>;
};

type Waiting = {
  resolve: (data: Message) => void;
  reject: (error: ApprovalRefused) => void;
  timer: ReturnType<typeof setTimeout>;
};

const objectOf = (value: unknown): Message =>
  value && typeof value === 'object' && !Array.isArray(value)
    ? (value as Message)
    : {};

const newestFirst = (a: ApprovalRecord, b: ApprovalRecord): number =>
  b.created_at.localeCompare(a.created_at);

/** The list with one approval as it now stands, or without it (`null`). */
const withOne = (
  list: readonly ApprovalRecord[],
  id: string,
  record: ApprovalRecord | null,
): ApprovalRecord[] => {
  const others = list.filter(item => item.uid !== id);
  return record ? [...others, record].sort(newestFirst) : others;
};

export class ApprovalsSocket {
  private readonly open: () => SocketLike;
  private socket: SocketLike | null = null;
  private state: ApprovalsConnection = 'closed';
  private readonly watched = new Map<string, Watched>();
  private readonly waiting = new Map<string, Waiting>();
  private readonly listeners = new Set<() => void>();
  private asked = 0;
  private attempts = 0;
  private retry: ReturnType<typeof setTimeout> | null = null;
  private linger: ReturnType<typeof setTimeout> | null = null;

  /** @param open - Opens a websocket at the approvals' address (`approvalsSocketUrl`). */
  constructor(open: () => SocketLike) {
    this.open = open;
  }

  get connection(): ApprovalsConnection {
    return this.state;
  }

  /** The approvals of a scope, the same object until they change. */
  list(scope: ApprovalScope): ApprovalsList {
    return this.watched.get(approvalScopeKey(scope))?.list ?? NOT_READ;
  }

  /** Called at every change of a list or of the connection. */
  subscribe(listener: () => void): () => void {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  }

  /** Keep a scope's list up to date until the returned function is called; the connection lives while one is watched. */
  watch(scope: ApprovalScope): () => void {
    const key = approvalScopeKey(scope);
    let watched = this.watched.get(key);
    if (watched) {
      watched.watchers += 1;
    } else {
      watched = { scope, watchers: 1, list: NOT_READ, since: new Map() };
      this.watched.set(key, watched);
      if (this.state === 'connected') {
        this.ask(watched);
      }
    }
    if (this.linger) {
      clearTimeout(this.linger);
      this.linger = null;
    }
    if (!this.socket && !this.retry) {
      this.connect();
    }
    let left = false;
    return () => {
      if (left) {
        return;
      }
      left = true;
      this.unwatch(key);
    };
  }

  /** Approve or reject one: the approval as settled, or `ApprovalRefused`. */
  decide(
    approvalId: string,
    approved: boolean,
    note?: string,
  ): Promise<ApprovalRecord> {
    return this.about('tool_approval_decision', approvalId, {
      approved,
      ...(note ? { note } : {}),
    });
  }

  /** Mark one read, or unread, on every surface. */
  markRead(approvalId: string, read: boolean): Promise<ApprovalRecord> {
    return this.about('tool_approval_read', approvalId, { read });
  }

  /** Take one off the person's list; what waits on it is told nothing. */
  remove(approvalId: string): Promise<ApprovalRecord> {
    return this.about('tool_approval_delete', approvalId, {});
  }

  private async about(
    type: string,
    approvalId: string,
    said: Message,
  ): Promise<ApprovalRecord> {
    const data = await this.request({ type, approvalId, ...said });
    const record = normalizeApproval(data.approval);
    if (!record) {
      throw new ApprovalRefused('The answer names no approval.', 0);
    }
    return record;
  }

  private request(message: Message): Promise<Message> {
    const socket = this.socket;
    if (!socket || this.state !== 'connected') {
      return Promise.reject(
        new ApprovalRefused(APPROVALS_SOCKET_WORDS.offline, 0),
      );
    }
    this.asked += 1;
    const requestId = String(this.asked);
    return new Promise<Message>((resolve, reject) => {
      const timer = setTimeout(() => {
        this.waiting.delete(requestId);
        reject(new ApprovalRefused(APPROVALS_SOCKET_WORDS.late, 0));
      }, ANSWER_MS);
      this.waiting.set(requestId, { resolve, reject, timer });
      socket.send(JSON.stringify({ ...message, requestId }));
    });
  }

  /** Ask for a scope's list, and to be told of its changes. */
  private ask(watched: Watched): void {
    watched.since.clear();
    const channel = approvalsChannel(watched.scope);
    if (channel) {
      this.socket?.send(JSON.stringify({ subscribe: { channels: [channel] } }));
    }
    this.request({ type: 'tool-approvals-history', scope: watched.scope }).then(
      data => {
        const said = Array.isArray(data.approvals) ? data.approvals : [];
        let approvals = said
          .map(normalizeApproval)
          .filter((one): one is ApprovalRecord => one !== null)
          .sort(newestFirst);
        for (const [id, record] of watched.since) {
          approvals = withOne(approvals, id, record);
        }
        this.keep(watched, { approvals, error: '' });
      },
      (why: ApprovalRefused) => {
        // Closed: it is asked for again when the connection is back.
        if (this.state === 'connected') {
          this.keep(watched, { ...watched.list, error: why.message });
        }
      },
    );
  }

  private keep(watched: Watched, list: ApprovalsList): void {
    watched.list = list;
    this.changed();
  }

  private changed(): void {
    for (const listener of [...this.listeners]) {
      listener();
    }
  }

  private move(state: ApprovalsConnection): void {
    if (this.state !== state) {
      this.state = state;
      this.changed();
    }
  }

  private connect(): void {
    this.retry = null;
    const socket = this.open();
    this.socket = socket;
    this.move('connecting');
    socket.onopen = () => {
      if (this.socket !== socket) {
        return;
      }
      this.attempts = 0;
      this.move('connected');
      for (const watched of this.watched.values()) {
        this.ask(watched);
      }
    };
    socket.onmessage = (event: never) => {
      if (this.socket === socket) {
        this.heard((event as { data?: unknown }).data);
      }
    };
    // A close follows an error, and is where it is tried again.
    socket.onerror = () => undefined;
    socket.onclose = () => {
      if (this.socket === socket) {
        this.lost();
      }
    };
  }

  private lost(): void {
    this.socket = null;
    this.move('closed');
    for (const [id, waiting] of [...this.waiting]) {
      clearTimeout(waiting.timer);
      this.waiting.delete(id);
      waiting.reject(new ApprovalRefused(APPROVALS_SOCKET_WORDS.dropped, 0));
    }
    if (this.watched.size > 0) {
      const wait = Math.min(FIRST_RETRY_MS * 2 ** this.attempts, LAST_RETRY_MS);
      this.attempts += 1;
      this.retry = setTimeout(() => this.connect(), wait);
    }
  }

  private unwatch(key: string): void {
    const watched = this.watched.get(key);
    if (!watched) {
      return;
    }
    watched.watchers -= 1;
    if (watched.watchers > 0) {
      return;
    }
    // A moment, so a page opened after another keeps the list and the connection.
    if (this.linger) {
      clearTimeout(this.linger);
    }
    this.linger = setTimeout(() => this.sweep(), LINGER_MS);
  }

  private sweep(): void {
    this.linger = null;
    for (const [key, watched] of [...this.watched]) {
      if (watched.watchers === 0) {
        this.watched.delete(key);
        const channel = approvalsChannel(watched.scope);
        if (channel && this.state === 'connected') {
          this.socket?.send(
            JSON.stringify({ unsubscribe: { channels: [channel] } }),
          );
        }
      }
    }
    if (this.watched.size > 0) {
      return;
    }
    if (this.retry) {
      clearTimeout(this.retry);
      this.retry = null;
    }
    const socket = this.socket;
    if (socket) {
      this.lost();
      socket.close();
    }
  }

  private heard(text: unknown): void {
    let message: Message;
    try {
      message = objectOf(JSON.parse(String(text)));
    } catch {
      return;
    }
    const { requestId, event } = message;
    if (typeof requestId === 'string') {
      const waiting = this.waiting.get(requestId);
      if (waiting) {
        this.waiting.delete(requestId);
        clearTimeout(waiting.timer);
        if (typeof message.error === 'string') {
          waiting.reject(
            new ApprovalRefused(message.error, Number(message.status) || 0),
          );
        } else {
          waiting.resolve(objectOf(message.data));
        }
      }
      return;
    }
    if (typeof event === 'string' && event.startsWith('tool_approval_')) {
      this.told(String(message.channel ?? ''), message.data);
    }
  }

  /** An approval changed, in the scope its channel names. */
  private told(channel: string, raw: unknown): void {
    const record = normalizeApproval(raw);
    if (!record) {
      return;
    }
    const now = record.status === 'deleted' ? null : record;
    for (const watched of this.watched.values()) {
      const its = approvalsChannel(watched.scope);
      if (its ? its !== channel : !channel.startsWith('user:')) {
        continue;
      }
      watched.since.set(record.uid, now);
      if (watched.list.approvals) {
        this.keep(watched, {
          approvals: withOne(watched.list.approvals, record.uid, now),
          error: '',
        });
      }
    }
  }
}
