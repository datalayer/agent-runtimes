/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * What a server says to a conversation's page, as `reactor.ui` ops,
 * and what the page presses back (RU-W).
 *
 * The ops arrive on the conversation's ui socket (Reactor's `UiSocket`,
 * one per session, beside the run stream that carries the conversation's
 * text); `routeUiOp` says where each goes:
 *
 * - a `window` op to the page the conversation sits in (`agentWindow`);
 * - a step's display to its row (`agentStep`), patched as it streams;
 * - a display that says it shows in a panel or on a page to the elements
 *   open (`agentElement`), a `remove` of its id closing it;
 * - everything else to the messages (`withUiOp`): a display under a message
 *   (`data.message_id`) kept on it (`ChatMessage.displays`) and drawn by the
 *   renderer a plugin contributed for its type; a `meta` op's `author` the
 *   message's voice; a `remove` of a message's id the message gone;
 * - a `meta` op that says a message (`said`, `saidOf`) to the conversation:
 *   what another person in the session posted, and the agent's answer to
 *   them, told to everybody connected as their turn ends;
 * - a `meta` op that says an agent at work on a mention (`agent_working`,
 *   `agentWorkingOf`) to the page's list of agents at work;
 * - a `meta` op that says something happened in the session's agent team
 *   (`team_event`, `teamEventOf`) to whoever shows a part of the session,
 *   and one that says a task of an MCP tool call changed (`mcp_task`,
 *   `mcpTaskOf`) to the page's list of tasks that wait for somebody.
 *
 * An op about a message that has not arrived on the run stream yet — the
 * two are separate connections — waits until it has (`placeable`). A press
 * of what a display offered goes up the socket (`displayPressOf`), and the
 * run that answers it names it only (`withPress`).
 *
 * Pure: the chat applies it to what it draws, and to its store. Nothing it
 * was not told to expect is guessed at: an op it cannot place throws.
 *
 * @module chat/base/uiOps
 */

import {
  applyPatch,
  applyUiOp,
  type Display,
  type UiAction,
  type UiModel,
  type UiOp,
} from '@datalayer/reactor/ui';
import { messageAuthorOf } from '../../portable/authors';
import {
  agentWorkingOf,
  type AgentWorkingChange,
} from '../presence/agentWorking';
import {
  mcpTaskOf,
  teamEventOf,
  type McpTaskTold,
  type TeamChange,
} from '../presence/teamOps';
import {
  AWAY_KEY,
  PRESENCE_KEY,
  presentPeopleOf,
  type PresentPerson,
} from '../../portable/sessionPresence';
import type { MessageAuthor, MessageSpeaker } from '../../types/messages';
import { elementOfDisplay, type AgentElementChange } from './agentElement';
import { isStepDisplay, stepOfDisplay, type AgentStep } from './agentStep';
import { windowMessageOf } from './agentWindow';

/** The message a display is under: its `data.message_id`. */
export function messageOfDisplay(display: Display): string {
  const id = display.data?.message_id;
  if (typeof id !== 'string' || !id) {
    throw new Error(`Display ${display.id} says no message it is under`);
  }
  return id;
}

/** Who a message is by, as the chat draws a named voice. */
export function speakerOf(author: string): MessageSpeaker {
  return { id: `author:${author}`, name: author };
}

type WithDisplays = {
  id?: string;
  displays?: Display[];
  speaker?: MessageSpeaker;
};

/** The messages with one display changed by `change`, or taken away when it answers nothing. */
function changed<T extends WithDisplays>(
  items: T[],
  id: string,
  change: (display: Display) => Display | undefined,
): T[] {
  const at = items.findIndex(item =>
    (item.displays ?? []).some(display => display.id === id),
  );
  if (at < 0) {
    throw new Error(`Display ${id} is shown under no message here`);
  }
  return items.map((item, index) => {
    if (index !== at) return item;
    const displays: Display[] = [];
    for (const display of item.displays ?? []) {
      if (display.id !== id) {
        displays.push(display);
        continue;
      }
      const next = change(display);
      if (next) displays.push({ ...next, id });
    }
    return { ...item, displays };
  });
}

function replaced(displays: Display[], display: Display): Display[] {
  const at = displays.findIndex(one => one.id === display.id);
  return at < 0
    ? [...displays, display]
    : displays.map((one, index) => (index === at ? display : one));
}

/**
 * The messages with an op applied: a display shown (or asked) kept on its
 * message, replacing one of its id; patched, appended to or removed where it
 * is. A `remove` of a message's own id takes the message away, with what it
 * showed; a `meta` op about a message gives it its `author`. `state` ops are
 * not about the messages: they come back as they were.
 *
 * Throws for a display under no message here, for a change to a display no
 * message shows, for a removal of nothing here, and for a `meta` op that
 * says anything but a message's author: the server said something the page
 * never saw, or does not read.
 */
export function withUiOp<T extends WithDisplays>(items: T[], op: UiOp): T[] {
  switch (op.op) {
    case 'show':
    case 'ask': {
      const shown = op.body;
      const messageId = messageOfDisplay(shown);
      if (!items.some(item => item.id === messageId)) {
        throw new Error(
          `Display ${shown.id} is under message ${messageId}, which is not here`,
        );
      }
      return items.map(item =>
        item.id === messageId
          ? { ...item, displays: replaced(item.displays ?? [], shown) }
          : item,
      );
    }
    case 'remove': {
      const showsIt = items.some(item =>
        (item.displays ?? []).some(display => display.id === op.id),
      );
      if (showsIt) return changed(items, op.id, () => undefined);
      if (!items.some(item => item.id === op.id)) {
        throw new Error(`Nothing here is ${op.id}: it cannot be removed`);
      }
      return items.filter(item => item.id !== op.id);
    }
    case 'patch': {
      const operations = op.body;
      return changed(items, op.id, display => applyPatch(display, operations));
    }
    case 'append': {
      const { path, value } = op.body;
      return changed(items, op.id, display =>
        applyPatch(display, [{ op: 'add', path: `${path}/-`, value }]),
      );
    }
    case 'meta': {
      const author = op.body.author;
      const keys = Object.keys(op.body);
      if (
        !op.id ||
        keys.length !== 1 ||
        typeof author !== 'string' ||
        !author.trim()
      ) {
        throw new Error(
          `A meta op says ${JSON.stringify(op.body)}: only a message's author is read`,
        );
      }
      if (!items.some(item => item.id === op.id)) {
        throw new Error(
          `Message ${op.id} is not here: it has no author to say`,
        );
      }
      return items.map(item =>
        item.id === op.id
          ? { ...item, speaker: speakerOf(author.trim()) }
          : item,
      );
    }
    case 'window':
      throw new Error('A window op is for the page, not the messages');
    default:
      return items;
  }
}

/** The key of a `meta` op's body that says a message a turn added. */
export const SAID_KEY = 'said';

/**
 * The key of a `meta` op's body that names the one reader it is told to
 * (`<kind>:<uid>`, `agent_teams.mentions.contract.ONLY_FOR`): a mention refused,
 * told to its poster alone.
 */
export const ONLY_FOR_KEY = 'only_for';

/**
 * A message a turn of the session added, as the runtime tells everybody
 * connected to it once the turn ended (`meta` op `{said, by}`): the person's
 * message with its author, or the agent's answer. `by` is the uid of who
 * posted the turn (`''` for nobody the runtime names): they have its
 * messages from their own run already.
 */
export interface SaidMessage {
  id: string;
  role: 'user' | 'assistant';
  text: string;
  /** Who wrote a person's message; `null` for none (and on an answer). */
  author: MessageAuthor | null;
  by: string;
  /**
   * The one reader it is told to (`<kind>:<uid>`): a mention refused, told
   * to its poster alone. Said by the runtime, never part of the poster's
   * own run, so it is drawn for them.
   */
  onlyFor?: string;
}

/**
 * The message a `meta` op says (`{said, by}`), or `null` for a `meta` op
 * that says something else (a message's `author`) or any other op.
 *
 * Throws for a said message that is not one: no id, not the op's, a role
 * but the person's or the assistant's, no words, no `by`.
 */
export function saidOf(op: UiOp): SaidMessage | null {
  if (op.op !== 'meta' || !(SAID_KEY in op.body)) {
    return null;
  }
  const said = op.body[SAID_KEY];
  const by = op.body.by;
  const onlyFor = op.body[ONLY_FOR_KEY];
  const { id, role, content, author } =
    said && typeof said === 'object' && !Array.isArray(said)
      ? (said as Record<string, unknown>)
      : ({} as Record<string, unknown>);
  if (
    typeof id !== 'string' ||
    !id ||
    id !== op.id ||
    (role !== 'user' && role !== 'assistant') ||
    typeof content !== 'string' ||
    typeof by !== 'string' ||
    (onlyFor !== undefined && onlyFor !== null && typeof onlyFor !== 'string')
  ) {
    throw new Error(
      `A meta op says ${JSON.stringify(op.body)}: not a message said`,
    );
  }
  return {
    id,
    role,
    text: content,
    author: role === 'user' ? messageAuthorOf(author) : null,
    by,
    ...(onlyFor ? { onlyFor } : {}),
  };
}

/**
 * Whether a message said on the ui socket came on the viewer's own run
 * already, and is not drawn again: posted by them (`by`), not an agent's
 * answer to a mention (nobody's own run), and not told to them alone
 * (`onlyFor`: a mention refused, said by the runtime, never on their run).
 */
export function saidOnOwnRun(said: SaidMessage, viewerUid: string): boolean {
  return (
    !said.onlyFor && said.author?.kind !== 'agent' && said.by === viewerUid
  );
}

/**
 * Who is in the session now, as a `meta` op of id `presence` says it
 * (`{presence: [...]}`, the whole list each time), or `null` for any other op.
 */
export function presenceOf(op: UiOp): PresentPerson[] | null {
  if (
    op.op !== 'meta' ||
    op.id !== PRESENCE_KEY ||
    !(PRESENCE_KEY in op.body)
  ) {
    return null;
  }
  return presentPeopleOf(op.body[PRESENCE_KEY]);
}

/**
 * The session's attached agents that are away, as the same op says them
 * (`{presence: [...], away: [...]}`); none when it lists none.
 */
export function awayOf(op: UiOp): PresentPerson[] {
  return op.op === 'meta' && op.id === PRESENCE_KEY
    ? presentPeopleOf(op.body[AWAY_KEY])
    : [];
}

/** Where an op goes (`routeUiOp`). */
export type RoutedUiOp =
  | { to: 'window'; data: unknown }
  | { to: 'step'; step: AgentStep }
  | { to: 'element'; change: AgentElementChange }
  | { to: 'said'; said: SaidMessage }
  | { to: 'presence'; people: PresentPerson[]; away: PresentPerson[] }
  | { to: 'working'; change: AgentWorkingChange }
  | { to: 'team'; session: string; changes: TeamChange[] }
  | { to: 'task'; task: McpTaskTold }
  | { to: 'messages'; op: UiOp };

/**
 * Where an op goes, and the steps kept after it: a step's display is kept
 * (in a Reactor `UiModel`) so a patch of its output applies to it.
 *
 * `elements` is the ids of the elements shown in this conversation: a
 * `remove` of one closes it (a no-op when the person closed it already).
 */
export function routeUiOp(
  op: UiOp,
  steps: UiModel,
  elements: ReadonlySet<string>,
): { routed: RoutedUiOp; steps: UiModel } {
  switch (op.op) {
    case 'window':
      return { routed: { to: 'window', data: windowMessageOf(op) }, steps };
    case 'show':
    case 'ask': {
      if (isStepDisplay(op.body)) {
        const kept = applyUiOp(steps, op);
        return {
          routed: { to: 'step', step: stepOfDisplay(op.body) },
          steps: kept,
        };
      }
      const element = elementOfDisplay(op.body);
      if (element) {
        return { routed: { to: 'element', change: element }, steps };
      }
      return { routed: { to: 'messages', op }, steps };
    }
    case 'patch':
    case 'append': {
      if (op.id in steps.displays) {
        const kept = applyUiOp(steps, op);
        return {
          routed: { to: 'step', step: stepOfDisplay(kept.displays[op.id]) },
          steps: kept,
        };
      }
      return { routed: { to: 'messages', op }, steps };
    }
    case 'remove': {
      if (op.id in steps.displays) {
        throw new Error(`Step ${op.id} is never removed: it ends`);
      }
      if (elements.has(op.id)) {
        return {
          routed: { to: 'element', change: { id: op.id, closed: true } },
          steps,
        };
      }
      return { routed: { to: 'messages', op }, steps };
    }
    case 'meta': {
      // Who is in the session now: for the page's presence, never a message's.
      const people = presenceOf(op);
      if (people) {
        return { routed: { to: 'presence', people, away: awayOf(op) }, steps };
      }
      // An agent at work on a mention, or done: for the page, never a message's.
      const change = agentWorkingOf(op);
      if (change) return { routed: { to: 'working', change }, steps };
      // Something happened in the session's agent team: read again, never drawn.
      const event = teamEventOf(op);
      if (event) {
        return {
          routed: {
            to: 'team',
            session: event.session,
            changes: event.changes,
          },
          steps,
        };
      }
      // A task of an MCP tool call changed: for the page, never a message's.
      const task = mcpTaskOf(op);
      if (task) return { routed: { to: 'task', task }, steps };
      const said = saidOf(op);
      return said
        ? { routed: { to: 'said', said }, steps }
        : { routed: { to: 'messages', op }, steps };
    }
    default:
      return { routed: { to: 'messages', op }, steps };
  }
}

/**
 * Whether the messages hold what an op is about: the message a display is
 * under, the message a `meta` op names, the display a change is to, what a
 * `remove` takes away. An op about what has not arrived yet waits.
 */
export function placeable<T extends WithDisplays>(
  items: readonly T[],
  op: UiOp,
): boolean {
  const hasItem = (id: string | null | undefined) =>
    !!id && items.some(item => item.id === id);
  const hasDisplay = (id: string | null | undefined) =>
    !!id &&
    items.some(item =>
      (item.displays ?? []).some(display => display.id === id),
    );
  switch (op.op) {
    case 'show':
    case 'ask': {
      const under = op.body.data?.message_id;
      return typeof under === 'string' && hasItem(under);
    }
    case 'meta':
      return hasItem(op.id);
    case 'patch':
    case 'append':
      return hasDisplay(op.id);
    case 'remove':
      return hasDisplay(op.id) || hasItem(op.id);
    default:
      return true;
  }
}

/**
 * The press a run's `forwardedProps` carries for a display's button — what
 * `AnswerShowsView` hands the chat — or `null` for a run that presses
 * nothing of a display's. It goes up the ui socket, never in the run.
 */
export function displayPressOf(
  forwardedProps: Record<string, unknown> | undefined,
): UiAction | null {
  const agentProps = forwardedProps?.agent as
    Record<string, unknown> | undefined;
  const action = agentProps?.action as Record<string, unknown> | undefined;
  if (!action || typeof action.display_id !== 'string') return null;
  if (typeof action.name !== 'string' || typeof action.token !== 'string') {
    throw new Error('A press of a display says its action and its token');
  }
  return {
    action: action.name,
    display_id: action.display_id,
    token: action.token,
    payload: (action.payload as Record<string, unknown> | undefined) ?? {},
  };
}

/**
 * The run's `forwardedProps` once its press was checked on the socket: the
 * press named by the id the runtime answered, the action itself gone.
 */
export function withPress(
  forwardedProps: Record<string, unknown>,
  answered: unknown,
): Record<string, unknown> {
  const press = (answered as { press?: unknown } | null)?.press;
  if (typeof press !== 'string' || !press) {
    throw new Error('The runtime checked the press but named none');
  }
  const agentProps = { ...(forwardedProps.agent as Record<string, unknown>) };
  delete agentProps.action;
  return { ...forwardedProps, agent: { ...agentProps, press } };
}
