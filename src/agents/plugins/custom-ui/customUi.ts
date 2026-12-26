/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A UI plugin a builder defines in the Studio, without code (`customUi` of
 * the agent's spec): what it may say, and how a value is read, shown and
 * filled into a turn. Pure — no React — so that the spec's parser, the
 * Studio's editor and the generic plugins share one set of rules.
 *
 * Data only, never code: a definition is a few words, dotted paths into a
 * tool's result and the turns a click sends in the person's name. No HTML,
 * no Markdown link, no address: each is refused with a sentence naming the
 * definition. What a result holds is shown as text, and a value filled into
 * a turn is plain text that no Markdown reader turns into a link or a tag.
 *
 * The same rules, in the same sentences, are agentspecs' and the runtime's
 * (`agent_runtimes/types/custom_ui.py`).
 *
 * @module agents/plugins/custom-ui/customUi
 */

import type { CustomUi, CustomUiFormat } from '../../../types/agentspecs';

export type {
  CustomUi,
  CustomUiAction,
  CustomUiField,
  CustomUiFormat,
} from '../../../types/agentspecs';

/** The kinds of custom UI. */
export const CUSTOM_UI_KINDS = ['message', 'button', 'indicator'] as const;

/** How a value may be shown. */
export const CUSTOM_UI_FORMATS: readonly CustomUiFormat[] = [
  'text',
  'number',
  'money',
  'percent',
  'date',
];

/** Where a button or an indicator may go. */
export const CUSTOM_UI_PLACEMENTS = ['header', 'toolbar', 'footer'] as const;

export type CustomUiPlacement = (typeof CUSTOM_UI_PLACEMENTS)[number];

/**
 * The octicons a button or an indicator may show, by their octicon names:
 * a fixed list, drawn by `agents/plugins/custom-ui` (`CUSTOM_UI_ICON_COMPONENTS`).
 */
export const CUSTOM_UI_ICONS = [
  'alert',
  'bell',
  'briefcase',
  'calendar',
  'check',
  'check-circle',
  'clock',
  'comment',
  'credit-card',
  'database',
  'file',
  'globe',
  'graph',
  'heart',
  'inbox',
  'info',
  'list-unordered',
  'location',
  'package',
  'paper-airplane',
  'people',
  'person',
  'rocket',
  'search',
  'shield-check',
  'star',
  'sync',
  'tag',
  'tasklist',
  'trophy',
  'x-circle',
  'zap',
] as const;

export type CustomUiIcon = (typeof CUSTOM_UI_ICONS)[number];

/** The limits of a definition. */
export const CUSTOM_UI_LIMITS = {
  /** Custom UIs per agent. */
  perAgent: 12,
  /** Characters of a name. */
  name: 60,
  /** Characters of a field's or an action's label. */
  label: 60,
  /** Fields of a message card. */
  fields: 12,
  /** Actions of a message card. */
  actions: 3,
  /** Characters of a turn sent. */
  send: 2000,
  /** Characters of a path. */
  path: 200,
  /** Characters of a tool's name. */
  tool: 128,
  /** Characters of one value filled into a turn. */
  filled: 200,
} as const;

/** An id: lower-case letters, digits and hyphens, a letter first, 2 to 48 characters. */
export const CUSTOM_UI_ID = /^[a-z][a-z0-9-]{1,47}$/;

/** A tool's name, bare or with its server's prefix. */
const TOOL_NAME = /^[A-Za-z_][A-Za-z0-9_.:-]*$/;

/** One step of a path: a key, or an index into a list. */
const PATH_STEP = /^(?:[A-Za-z_][A-Za-z0-9_-]*|0|[1-9][0-9]*)$/;

/** Keys a path never reads: an object's own machinery. */
const FORBIDDEN_STEPS = new Set(['__proto__', 'prototype', 'constructor']);

/** `{{ path }}` in a turn. */
const TEMPLATE = /\{\{\s*([^{}]*?)\s*\}\}/g;

/** The keys each kind may say. */
const KEYS: Record<CustomUi['kind'], readonly string[]> = {
  message: ['id', 'kind', 'name', 'tool', 'fields', 'actions'],
  button: ['id', 'kind', 'name', 'icon', 'send', 'placement'],
  indicator: [
    'id',
    'kind',
    'name',
    'tool',
    'icon',
    'path',
    'format',
    'placement',
  ],
};

const FIELD_KEYS = ['label', 'path', 'format'];
const ACTION_KEYS = ['label', 'send'];

const isData = (value: unknown): value is Record<string, unknown> =>
  value !== null && typeof value === 'object' && !Array.isArray(value);

/** Whether a dotted path is one a custom UI may read. */
export function isCustomUiPath(path: unknown): path is string {
  if (
    typeof path !== 'string' ||
    path.length === 0 ||
    path.length > CUSTOM_UI_LIMITS.path
  ) {
    return false;
  }
  return path
    .split('.')
    .every(step => PATH_STEP.test(step) && !FORBIDDEN_STEPS.has(step));
}

/**
 * What a builder's words may not hold, in a sentence's end; nothing when
 * they are plain words: no HTML, no Markdown link or image, no address, no
 * control character.
 */
function unsafeWords(value: string): string | undefined {
  // Tab and new line are words; any other control character is not.
  // eslint-disable-next-line no-control-regex
  if (/[\u0000-\u0008\u000B-\u001F\u007F]/.test(value)) {
    return 'a control character';
  }
  if (/<\s*\/?\s*[A-Za-z!?]/.test(value)) {
    return 'HTML';
  }
  if (/\]\s*\(|\]\s*\[|!\[/.test(value)) {
    return 'a Markdown link';
  }
  if (
    /[A-Za-z][A-Za-z0-9+.-]*:\/\//.test(value) ||
    /\bwww\./i.test(value) ||
    /\b(?:javascript|data|vbscript|file|mailto):/i.test(value)
  ) {
    return 'an address';
  }
  return undefined;
}

/**
 * What is wrong with an agent's custom UIs, each a sentence naming the
 * definition; none when every one may be drawn. Refused: a list that is not
 * one or holds more than 12, a key its kind does not take, an unknown kind,
 * a bad or repeated id, a name or a label empty or too long, words holding
 * HTML, a Markdown link or an address, a tool, a path or a send missing
 * where its kind needs it, a path that is not a dotted one, a `{{path}}` in
 * a button's turn, an icon off the list, a format or a placement that is not
 * one, more than 12 fields or 3 actions, two message cards for one tool.
 */
export function validateCustomUi(list: unknown): string[] {
  if (list === undefined) {
    return [];
  }
  if (!Array.isArray(list)) {
    return ['`custom_ui` lists custom UIs: it is not a list.'];
  }
  const problems: string[] = [];
  if (list.length > CUSTOM_UI_LIMITS.perAgent) {
    problems.push(
      `An agent has at most ${CUSTOM_UI_LIMITS.perAgent} custom UIs: this one has ${list.length}.`,
    );
  }
  const seen = new Set<string>();
  // The message card of each tool: one card draws a call.
  const cards = new Map<string, string>();
  list.forEach((entry, index) => {
    if (!isData(entry)) {
      problems.push(
        `The custom UI #${index + 1} is not a definition: ${JSON.stringify(entry)}.`,
      );
      return;
    }
    const id = typeof entry.id === 'string' ? entry.id : '';
    const named = id ? `The custom UI '${id}'` : `The custom UI #${index + 1}`;
    if (!CUSTOM_UI_ID.test(id)) {
      problems.push(
        `${named} has no valid id: lower-case letters, digits and hyphens, a letter first, 2 to 48 characters.`,
      );
    } else if (seen.has(id)) {
      problems.push(`The custom UI '${id}' is defined twice.`);
    } else {
      seen.add(id);
    }
    const kind = entry.kind;
    if (!(CUSTOM_UI_KINDS as readonly unknown[]).includes(kind)) {
      problems.push(
        `${named} is of no kind: message, button or indicator, not ${JSON.stringify(kind ?? null)}.`,
      );
      return;
    }
    const allowed = KEYS[kind as CustomUi['kind']];
    for (const key of Object.keys(entry)) {
      if (!allowed.includes(key)) {
        problems.push(
          `${named} says \`${key}\`, which a ${kind} does not take: ${allowed.join(', ')}.`,
        );
      }
    }
    problems.push(
      ...wordsProblems(named, 'name', entry.name, CUSTOM_UI_LIMITS.name),
    );
    if (kind === 'message' || kind === 'indicator') {
      if (
        typeof entry.tool !== 'string' ||
        entry.tool.length === 0 ||
        entry.tool.length > CUSTOM_UI_LIMITS.tool ||
        !TOOL_NAME.test(entry.tool)
      ) {
        problems.push(
          `${named} names no tool whose result it reads: a tool's name, as the agent calls it.`,
        );
      }
    }
    if (kind === 'message') {
      problems.push(...messageProblems(named, entry));
      if (typeof entry.tool === 'string' && entry.tool) {
        const other = cards.get(entry.tool);
        if (other !== undefined) {
          problems.push(
            `${named} draws the result of ${entry.tool}, which ${other} draws already: one message card per tool.`,
          );
        } else {
          cards.set(entry.tool, named.replace(/^The /, 'the '));
        }
      }
    }
    if (kind === 'button') {
      problems.push(...sendProblems(named, entry.send, false));
    }
    if (kind === 'indicator') {
      if (!isCustomUiPath(entry.path)) {
        problems.push(
          `${named} names no valid path to the value it shows: a dotted path into the result, such as total, invoice.amount or items.0.name.`,
        );
      }
      if (entry.format !== undefined && entry.format !== null) {
        problems.push(...formatProblems(named, entry.format));
      }
    }
    if (kind === 'button' || kind === 'indicator') {
      if (
        entry.icon !== undefined &&
        entry.icon !== null &&
        !(CUSTOM_UI_ICONS as readonly unknown[]).includes(entry.icon)
      ) {
        problems.push(
          `${named} shows the icon ${JSON.stringify(entry.icon)}, which is not one of ${CUSTOM_UI_ICONS.join(', ')}.`,
        );
      }
      if (
        entry.placement !== undefined &&
        entry.placement !== null &&
        !(CUSTOM_UI_PLACEMENTS as readonly unknown[]).includes(entry.placement)
      ) {
        problems.push(
          `${named} goes in the chat's header, toolbar or footer, not ${JSON.stringify(entry.placement)}.`,
        );
      }
    }
  });
  return problems;
}

function wordsProblems(
  named: string,
  what: string,
  value: unknown,
  max: number,
): string[] {
  if (typeof value !== 'string' || value.trim().length === 0) {
    return [`${named} has no ${what}.`];
  }
  if (value.length > max) {
    return [
      `${named}'s ${what} is ${value.length} characters long: at most ${max}.`,
    ];
  }
  const unsafe = unsafeWords(value);
  return unsafe
    ? [`${named}'s ${what} holds ${unsafe}: plain words only.`]
    : [];
}

function formatProblems(named: string, format: unknown): string[] {
  return (CUSTOM_UI_FORMATS as readonly unknown[]).includes(format)
    ? []
    : [
        `${named} shows a value as ${JSON.stringify(format)}: as ${CUSTOM_UI_FORMATS.join(', ')}.`,
      ];
}

/** What is wrong with a turn a click sends; `filled` when it may say `{{path}}`. */
function sendProblems(named: string, send: unknown, filled: boolean): string[] {
  if (typeof send !== 'string' || send.trim().length === 0) {
    return [`${named} sends no turn.`];
  }
  if (send.length > CUSTOM_UI_LIMITS.send) {
    return [
      `${named}'s turn is ${send.length} characters long: at most ${CUSTOM_UI_LIMITS.send}.`,
    ];
  }
  const problems: string[] = [];
  const unsafe = unsafeWords(send);
  if (unsafe) {
    problems.push(`${named}'s turn holds ${unsafe}: plain words only.`);
  }
  const templates = [...send.matchAll(TEMPLATE)];
  if (!filled) {
    if (send.includes('{{') || send.includes('}}')) {
      problems.push(
        `${named} is a button: its turn is filled from nothing, and says no {{path}}.`,
      );
    }
    return problems;
  }
  for (const [, path] of templates) {
    if (!isCustomUiPath(path)) {
      problems.push(
        `${named}'s turn fills {{${path}}}, which is not a dotted path into the result.`,
      );
    }
  }
  const rest = send.replace(TEMPLATE, '');
  if (rest.includes('{{') || rest.includes('}}')) {
    problems.push(
      `${named}'s turn has a {{ or a }} that opens or closes no {{path}}.`,
    );
  }
  return problems;
}

function messageProblems(
  named: string,
  entry: Record<string, unknown>,
): string[] {
  const problems: string[] = [];
  const fields = entry.fields ?? [];
  if (!Array.isArray(fields)) {
    problems.push(`${named}'s fields are not a list.`);
  } else {
    if (fields.length > CUSTOM_UI_LIMITS.fields) {
      problems.push(
        `${named} shows ${fields.length} fields: at most ${CUSTOM_UI_LIMITS.fields}.`,
      );
    }
    fields.forEach((field, index) => {
      const at = `${named}'s field #${index + 1}`;
      if (!isData(field)) {
        problems.push(`${at} is not a field: a label and a path.`);
        return;
      }
      for (const key of Object.keys(field)) {
        if (!FIELD_KEYS.includes(key)) {
          problems.push(
            `${at} says \`${key}\`, which a field does not take: ${FIELD_KEYS.join(', ')}.`,
          );
        }
      }
      problems.push(
        ...wordsProblems(at, 'label', field.label, CUSTOM_UI_LIMITS.label),
      );
      if (!isCustomUiPath(field.path)) {
        problems.push(
          `${at} names no valid path: a dotted path into the result, such as total, invoice.amount or items.0.name.`,
        );
      }
      if (field.format !== undefined && field.format !== null) {
        problems.push(...formatProblems(at, field.format));
      }
    });
  }
  const actions = entry.actions ?? [];
  if (!Array.isArray(actions)) {
    problems.push(`${named}'s actions are not a list.`);
  } else {
    if (actions.length > CUSTOM_UI_LIMITS.actions) {
      problems.push(
        `${named} offers ${actions.length} actions: at most ${CUSTOM_UI_LIMITS.actions}.`,
      );
    }
    actions.forEach((action, index) => {
      const at = `${named}'s action #${index + 1}`;
      if (!isData(action)) {
        problems.push(`${at} is not an action: a label and the turn it sends.`);
        return;
      }
      for (const key of Object.keys(action)) {
        if (!ACTION_KEYS.includes(key)) {
          problems.push(
            `${at} says \`${key}\`, which an action does not take: ${ACTION_KEYS.join(', ')}.`,
          );
        }
      }
      problems.push(
        ...wordsProblems(at, 'label', action.label, CUSTOM_UI_LIMITS.label),
        ...sendProblems(at, action.send, true),
      );
    });
  }
  return problems;
}

/**
 * The definitions, checked: the list itself when every one may be drawn;
 * else an error whose message says each problem. Nothing is drawn of a
 * list with one problem.
 */
export function checkedCustomUi(list: unknown): CustomUi[] {
  const problems = validateCustomUi(list);
  if (problems.length > 0) {
    throw new Error(problems.join(' '));
  }
  return (list ?? []) as CustomUi[];
}

/** Where a button or an indicator goes: its own placement, else its kind's. */
export function customUiPlacementOf(definition: CustomUi): CustomUiPlacement {
  return (
    definition.placement ??
    (definition.kind === 'button' ? 'toolbar' : 'header')
  );
}

// ---- Reading a result -----------------------------------------------------

/** An object or a list, from itself or the JSON of one; the value otherwise. */
function parsed(value: unknown): unknown {
  if (typeof value === 'string') {
    const trimmed = value.trim();
    if (trimmed.startsWith('{') || trimmed.startsWith('[')) {
      try {
        return JSON.parse(trimmed);
      } catch {
        return value;
      }
    }
  }
  return value;
}

/**
 * The value at a dotted path of a tool's result (`total`, `invoice.amount`,
 * `items.0.name`): a key of an object, an index of a list, each step read
 * from what the step before gave; a result said as JSON is read as its
 * object. Undefined where nothing is, and for a path that is not one.
 */
export function readCustomUiPath(result: unknown, path: string): unknown {
  if (!isCustomUiPath(path)) {
    return undefined;
  }
  let at: unknown = parsed(result);
  for (const step of path.split('.')) {
    if (Array.isArray(at)) {
      if (!/^\d+$/.test(step)) {
        return undefined;
      }
      at = at[Number(step)];
    } else if (isData(at)) {
      if (!Object.prototype.hasOwnProperty.call(at, step)) {
        return undefined;
      }
      at = at[step];
    } else {
      return undefined;
    }
    at = parsed(at);
  }
  return at;
}

// ---- Showing a value ------------------------------------------------------

/** A finite number, from a number or its words. */
function numberOf(value: unknown): number | undefined {
  if (typeof value === 'number' && Number.isFinite(value)) {
    return value;
  }
  if (typeof value === 'string' && value.trim() !== '') {
    const read = Number(value.trim().replace(/,/g, ''));
    return Number.isFinite(read) ? read : undefined;
  }
  return undefined;
}

/** A value as words: a string, a number or a yes/no; empty for anything else. */
function plain(value: unknown): string {
  if (typeof value === 'string') {
    return value.trim();
  }
  if (typeof value === 'number') {
    return Number.isFinite(value) ? String(value) : '';
  }
  if (typeof value === 'boolean') {
    return value ? 'yes' : 'no';
  }
  return '';
}

/** `2026-12-21` or an ISO time: the day, in UTC (`Dec 21, 2026`). */
function dateOf(value: unknown): string {
  const said = plain(value);
  if (!said) {
    return '';
  }
  const time =
    typeof value === 'number'
      ? value
      : /^\d{4}-\d{2}-\d{2}(?:[T ][\d:.]+(?:Z|[+-]\d{2}:?\d{2})?)?$/.test(said)
        ? Date.parse(said.length === 10 ? `${said}T00:00:00Z` : said)
        : Number.NaN;
  if (!Number.isFinite(time)) {
    return said;
  }
  return new Date(time).toLocaleDateString('en-US', {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    timeZone: 'UTC',
  });
}

/**
 * A value as a custom UI shows it, always text: `text` its words, `number`
 * grouped (`1,234.5`), `money` with two decimals (`1,234.50`), `percent` a
 * number of percent points (`12.5` → `12.5%`), `date` the day in UTC
 * (`Dec 21, 2026`). A value that is not one of the format's (words for a
 * number) shows as its words; an object, a list or nothing, as empty.
 */
export function formatCustomUiValue(
  value: unknown,
  format: CustomUiFormat = 'text',
): string {
  if (format === 'text') {
    return plain(value);
  }
  if (format === 'date') {
    return dateOf(value);
  }
  const number = numberOf(value);
  if (number === undefined) {
    return plain(value);
  }
  if (format === 'money') {
    return number.toLocaleString('en-US', {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    });
  }
  const shown = number.toLocaleString('en-US', { maximumFractionDigits: 2 });
  return format === 'percent' ? `${shown}%` : shown;
}

// ---- Filling a turn -------------------------------------------------------

/**
 * A value as plain text in a turn: on one line, at most 200 characters, and
 * nothing a Markdown reader would make a tag, a link or code of — `\`,
 * `` ` ``, `[`, `]`, `<`, `>` escaped, and an address's `://` and `www.`
 * broken — so that the turn shown in the person's name says the value as
 * words.
 */
export function plainTurnText(value: string): string {
  const line = value.replace(/\s+/g, ' ').trim();
  const short =
    line.length > CUSTOM_UI_LIMITS.filled
      ? `${line.slice(0, CUSTOM_UI_LIMITS.filled - 1)}…`
      : line;
  return short
    .replace(/[\\`[\]<>]/g, character => `\\${character}`)
    .replace(/:\/\//g, '\\://')
    .replace(/\bwww\./gi, matched => `${matched.slice(0, 3)}\\.`);
}

/**
 * A turn with each `{{path}}` filled from the tool's result as plain text
 * (`plainTurnText`); a path with nothing there is filled with nothing.
 */
export function fillCustomUiTurn(send: string, result: unknown): string {
  return send.replace(TEMPLATE, (_, path: string) =>
    plainTurnText(plain(readCustomUiPath(result, path))),
  );
}
