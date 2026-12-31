/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * An app is told, it does not ask again.
 *
 * An agent team's app (the members and who is present, a message that waits
 * for an answer, a chain with its stop, the board) never polls. The chat
 * follows the session already; when what it hears concerns what a drawn app
 * shows, the host reads that app's result once, for the person, through the
 * relay of the server the app came from, and hands it to the app
 * (`ui/notifications/tool-result`). What this module guarantees, counted in
 * its tests:
 *
 * - **One read for a change.** Changes that come together (a turn that ends
 *   says several) are one read: the first arms a short window, the read is
 *   made when it closes. No timer runs when nothing changed.
 * - **One read for the same question.** Two apps drawn from the same call
 *   (the same server, tool and arguments) share one request, and a change
 *   that comes while a read is in flight makes one more, after it.
 * - **Nothing for an app that is not there.** An app that is not drawn is
 *   never read; one that is drawn but not seen (scrolled away, its tab in
 *   the background) is read once when it is seen again, if something
 *   changed meanwhile.
 * - **Nothing handed when nothing changed.** A result that says what the
 *   app shows already is not sent to it.
 * - **A refusal is not asked again.** The runtime decides a host's read as
 *   any tool call of the agent, in the session. A read it refuses, or whose
 *   approval the person declined, is not made again for that tool in the
 *   conversation: the approval is asked once for the tool, and the app's
 *   own button still asks when its person presses it.
 *
 * What the host reads is said by a rule for the app's page ({@link PushRule}):
 * never the tool the app was opened by when that tool acts (`team_ask`
 * would ask again), always the read the page's own *Refresh* makes.
 *
 * @module agents/plugins/mcp-apps/push
 */

import type { CallToolResult } from '@modelcontextprotocol/client';
import type { SessionChange } from '../../../chat/base/sessionChanges';
import type { McpAppData } from './McpAppFrame';
import { RelayRefusal, type McpAppRelay } from './relay';

/** How long changes that come together are waited for, in milliseconds. */
export const PUSH_WINDOW_MS = 150;

/** The read that says again what an app shows. */
export type AppRead = { name: string; arguments: Record<string, unknown> };

/** What an app's page shows of a session, and how it is read again. */
export type PushRule = {
  /** The changes that concern the page. */
  shows: readonly SessionChange[];
  /** The read for one drawn app, or nothing when it cannot be told what to read. */
  read: (app: McpAppData) => AppRead | undefined;
};

/** A result's data: its structured content, or the JSON its text is. */
function dataOf(result: unknown): Record<string, unknown> {
  if (!result || typeof result !== 'object') {
    return {};
  }
  const { structuredContent, content } = result as {
    structuredContent?: unknown;
    content?: unknown;
  };
  if (structuredContent && typeof structuredContent === 'object') {
    return structuredContent as Record<string, unknown>;
  }
  if (Array.isArray(content)) {
    const text = content
      .map(part => (part as { text?: unknown })?.text)
      .filter((part): part is string => typeof part === 'string')
      .join('');
    try {
      const parsed: unknown = JSON.parse(text);
      if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
        return parsed as Record<string, unknown>;
      }
    } catch {
      // Words, not data.
    }
  }
  return {};
}

/** The session an app is of: named by its tool's input, or said by its result. */
function sessionOf(app: McpAppData): string | undefined {
  const asked = app.toolInput.session;
  if (typeof asked === 'string' && asked) {
    return asked;
  }
  const said = dataOf(app.result).session;
  return typeof said === 'string' && said ? said : undefined;
}

const ofSession =
  (name: string) =>
  (app: McpAppData): AppRead | undefined => {
    const session = sessionOf(app);
    return session ? { name, arguments: { session } } : undefined;
  };

/** The state of the one message a card is of. */
function requestRead(app: McpAppData): AppRead | undefined {
  const session = sessionOf(app);
  const asked = app.toolInput.request_id;
  const said = dataOf(app.result).request_id;
  const requestId =
    typeof said === 'string' && said
      ? said
      : typeof asked === 'string' && asked
        ? asked
        : undefined;
  return session && requestId
    ? {
        name: 'team_request_status',
        arguments: { session, request_id: requestId },
      }
    : undefined;
}

/**
 * The pages of an agent team's apps, as the Datalayer MCP server serves
 * them: what each shows, and the read its own *Refresh* makes.
 */
export const TEAM_APP_RULES: Readonly<Record<string, PushRule>> = {
  'ui://team/members.html': {
    shows: ['members'],
    read: ofSession('team_members'),
  },
  'ui://team/approval.html': { shows: ['requests'], read: requestRead },
  'ui://team/chain.html': { shows: ['requests'], read: requestRead },
  'ui://team/board.html': {
    shows: ['board'],
    read: ofSession('team_board_list'),
  },
};

/** What is compared to know a result says nothing new. */
export function resultSignatureOf(result: unknown): string {
  if (!result || typeof result !== 'object') {
    return '';
  }
  const { structuredContent, content } = result as {
    structuredContent?: unknown;
    content?: unknown;
  };
  return JSON.stringify(structuredContent ?? content ?? null);
}

/** A drawn app, as its frame gives it to the pusher. */
export type DrawnApp = {
  app: McpAppData;
  /** The relay of the server the app came from. */
  relay: McpAppRelay;
  /** Hand the app a result (`ui/notifications/tool-result`). */
  send: (result: CallToolResult) => void | Promise<void>;
  /** Whether the app is seen now; seen when unsaid. */
  visible?: boolean;
};

/** A drawn app's hold on the pusher. */
export type DrawnAppHandle = {
  /** The app came into view, or left it. */
  setVisible: (visible: boolean) => void;
  /** The app is no longer drawn. */
  remove: () => void;
};

/** Where frames say the apps they draw. */
export type AppPushes = {
  drawn: (drawn: DrawnApp) => DrawnAppHandle;
};

export type AppPusher = AppPushes & {
  /** Something of the session changed. */
  changed: (change: SessionChange) => void;
  /** Another conversation: what was refused, and what waits, are forgotten. */
  forget: () => void;
};

export type AppPusherOptions = {
  /** The rules, by page; the agent teams' own when unsaid. */
  rules?: Readonly<Record<string, PushRule>>;
  /** The window changes are gathered in. */
  windowMs?: number;
};

type Entry = DrawnApp & {
  rule: PushRule;
  read: AppRead;
  /** The read, as one string: entries with the same one share a request. */
  key: string;
  visible: boolean;
  /** Changed while unseen. */
  stale: boolean;
  /** What the app shows now. */
  signature: string;
};

/**
 * The pusher of one workspace's apps.
 *
 * Idle until a change is said: it holds no timer and asks nothing by itself.
 */
export function createAppPusher(options: AppPusherOptions = {}): AppPusher {
  const rules = options.rules ?? TEAM_APP_RULES;
  const windowMs = options.windowMs ?? PUSH_WINDOW_MS;
  const entries = new Set<Entry>();
  /** Reads waiting for the window to close, by key. */
  const waiting = new Set<string>();
  /** Reads in flight, by key: whether one more is owed after. */
  const flying = new Map<string, { again: boolean }>();
  /** Tools the runtime refused a read of, by server: not asked again. */
  const refused = new Set<string>();
  let timer: ReturnType<typeof setTimeout> | undefined;
  let generation = 0;

  const toolKey = (entry: Entry): string =>
    `${entry.app.serverId}\n${entry.read.name}`;

  const arm = (): void => {
    if (timer === undefined && waiting.size > 0) {
      timer = setTimeout(flush, windowMs);
    }
  };

  const ask = (key: string): void => {
    const asked = [...entries].filter(entry => entry.key === key);
    const first = asked.find(entry => entry.visible);
    if (!first || refused.has(toolKey(first))) {
      return;
    }
    const flight = flying.get(key);
    if (flight) {
      flight.again = true;
      return;
    }
    const mine = { again: false };
    const born = generation;
    flying.set(key, mine);
    first.relay
      .callTool(first.read.name, first.read.arguments)
      .then(result => {
        if (born !== generation) {
          return;
        }
        if (result.isError) {
          refused.add(toolKey(first));
          return;
        }
        const signature = resultSignatureOf(result);
        for (const entry of entries) {
          if (entry.key !== key || entry.signature === signature) {
            continue;
          }
          if (!entry.visible) {
            // Read for the ones seen: this one is told when it is seen.
            entry.stale = true;
            continue;
          }
          entry.signature = signature;
          void Promise.resolve(entry.send(result)).catch(() => undefined);
        }
      })
      .catch((error: unknown) => {
        if (born === generation) {
          // A refusal is the runtime's decision, kept; a request that did
          // not reach it is asked again at the next change, not before.
          if (
            error instanceof RelayRefusal &&
            error.status >= 400 &&
            error.status < 500
          ) {
            refused.add(toolKey(first));
          }
          console.error(
            `[MCP App of ${first.app.serverId}] ${first.read.name} was not read again:`,
            error,
          );
        }
      })
      .finally(() => {
        if (flying.get(key) === mine) {
          flying.delete(key);
          if (mine.again && born === generation) {
            waiting.add(key);
            arm();
          }
        }
      });
  };

  function flush(): void {
    timer = undefined;
    const keys = [...waiting];
    waiting.clear();
    for (const key of keys) {
      ask(key);
    }
  }

  const want = (entry: Entry): void => {
    if (refused.has(toolKey(entry))) {
      return;
    }
    if (!entry.visible) {
      entry.stale = true;
      return;
    }
    waiting.add(entry.key);
    arm();
  };

  return {
    drawn(drawn) {
      const rule = rules[drawn.app.resourceUri];
      const read = rule?.read(drawn.app);
      if (!rule || !read) {
        // Not an app the host is told anything of: nothing is held for it.
        return { setVisible: () => undefined, remove: () => undefined };
      }
      const entry: Entry = {
        ...drawn,
        rule,
        read,
        key: `${drawn.app.serverId}\n${read.name}\n${JSON.stringify(read.arguments)}`,
        visible: drawn.visible !== false,
        stale: false,
        // What its own tool answered, when that is the read; anything else
        // (a board drawn from one item) is told whole at the first change.
        signature:
          read.name === drawn.app.toolName
            ? resultSignatureOf(drawn.app.result)
            : '',
      };
      entries.add(entry);
      return {
        setVisible(visible) {
          if (entry.visible === visible || !entries.has(entry)) {
            return;
          }
          entry.visible = visible;
          if (visible && entry.stale) {
            entry.stale = false;
            want(entry);
          }
        },
        remove() {
          entries.delete(entry);
          if (entries.size === 0 && timer !== undefined) {
            clearTimeout(timer);
            timer = undefined;
            waiting.clear();
          }
        },
      };
    },
    changed(change) {
      for (const entry of entries) {
        if (entry.rule.shows.includes(change)) {
          want(entry);
        }
      }
    },
    forget() {
      generation += 1;
      refused.clear();
      waiting.clear();
      flying.clear();
      if (timer !== undefined) {
        clearTimeout(timer);
        timer = undefined;
      }
      for (const entry of entries) {
        entry.stale = false;
      }
    },
  };
}
