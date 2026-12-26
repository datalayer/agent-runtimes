/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * An agent's own UI, as the Studio builds it: its cards, buttons and
 * indicators (`customUi` on its spec), each made from a form and drawn by the
 * components that draw it in a chat.
 *
 * What the editor (`CustomUiEditor`) does to the list, said here so it can be
 * checked without a page: a new entry of a kind, its id unique among the
 * agent's; an entry removed; the form an entry is edited in, and the
 * definition the form stands for (the kind's own keys only, nothing left
 * empty that is optional); the tools of the agent a card or an indicator
 * may read; and a sample result to draw the preview with, written from the
 * paths the entry reads and read back from the JSON the builder edits.
 *
 * Pure: no React, no network.
 *
 * @module agents/composer/customUiEditing
 */

import type {
  AgentSpec,
  CustomUi,
  CustomUiAction,
  CustomUiField,
  CustomUiFormat,
} from '../../types/agentspecs';
import {
  CUSTOM_UI_LIMITS,
  type CustomUiPlacement,
} from '../plugins/custom-ui/customUi';

/** What an entry is: a card under a tool's result, a button, an indicator. */
export type CustomUiKind = CustomUi['kind'];

/** How the editor names each kind, and what it says of it. */
export const CUSTOM_UI_KIND_WORDS: Record<
  CustomUiKind,
  { one: string; add: string; base: string; says: string }
> = {
  message: {
    one: 'card',
    add: 'New card',
    base: 'card',
    says: 'Drawn under a tool’s result in the conversation: the values it names, and up to three actions.',
  },
  button: {
    one: 'button',
    add: 'New button',
    base: 'button',
    says: 'A click sends a turn in the person’s name, shown in the conversation as theirs.',
  },
  indicator: {
    one: 'indicator',
    add: 'New indicator',
    base: 'indicator',
    says: 'One value from a tool’s last result, shown in the chat’s header, toolbar or footer.',
  },
};

/** The words of the editor. */
export const CUSTOM_UI_EDITOR_WORDS = {
  title: 'Its own',
  note: 'Cards, buttons and indicators of its own, made from a form: text only, no code. A click sends a turn the person sees.',
  open: 'Build its own UI',
  none: 'None yet.',
  dialog: 'Its own UI',
  full: (limit: number) => `It has ${limit} already, the most an agent has.`,
  remove: 'Remove',
  sample: 'Example result',
  sampleSays:
    'The tool’s answer the Preview is drawn from, as JSON. It is never saved with the agent.',
  sampleFill: 'Write one from its values',
  preview: 'Preview',
  wouldSend: (turn: string) => `A click sends: ${turn}`,
  anotherTool: 'Another tool, by name',
  blocked: (count: number) =>
    count === 1
      ? 'One thing to fix before it is saved:'
      : `${count} things to fix before it is saved:`,
} as const;

/** The form an entry is edited in: every value it may hold, none left undefined. */
export type CustomUiForm = {
  id: string;
  kind: CustomUiKind;
  name: string;
  tool: string;
  fields: CustomUiField[];
  actions: CustomUiAction[];
  icon: string;
  send: string;
  path: string;
  format: CustomUiFormat | '';
  placement: CustomUiPlacement | '';
};

/** The entries on an agent's spec; none when it has none. */
export const customUiOf = (spec: AgentSpec | null | undefined): CustomUi[] =>
  spec?.customUi ?? [];

/** The spec with these entries: the key gone when there are none. */
export function withCustomUi(spec: AgentSpec, list: CustomUi[]): AgentSpec {
  const next: AgentSpec = { ...spec };
  if (list.length) {
    next.customUi = list;
  } else {
    delete next.customUi;
  }
  return next;
}

/** An id for a new entry of a kind, unique among those there: `card-1`, `card-2`… */
export function newCustomUiId(
  kind: CustomUiKind,
  list: readonly CustomUi[],
): string {
  const taken = new Set(list.map(entry => entry.id));
  const base = CUSTOM_UI_KIND_WORDS[kind].base;
  let n = 1;
  while (taken.has(`${base}-${n}`)) {
    n += 1;
  }
  return `${base}-${n}`;
}

/** The icon a new button or indicator starts with: its usual one when offered, else the first offered, else none. */
const iconOf = (usual: string, icons: readonly string[]): string =>
  icons.includes(usual) ? usual : (icons[0] ?? '');

/** A new entry of a kind, as the form starts it; a button's or an indicator's icon among those offered. */
export function newCustomUi(
  kind: CustomUiKind,
  list: readonly CustomUi[],
  icons: readonly string[] = [],
): CustomUi {
  const id = newCustomUiId(kind, list);
  const n = id.slice(id.lastIndexOf('-') + 1);
  switch (kind) {
    case 'message':
      return {
        id,
        kind,
        name: `Card ${n}`,
        tool: '',
        fields: [{ label: '', path: '', format: 'text' }],
      };
    case 'button':
      return {
        id,
        kind,
        name: `Button ${n}`,
        ...(iconOf('zap', icons) ? { icon: iconOf('zap', icons) } : {}),
        send: '',
        placement: 'toolbar',
      };
    case 'indicator':
      return {
        id,
        kind,
        name: `Indicator ${n}`,
        tool: '',
        path: '',
        format: 'text',
        ...(iconOf('graph', icons) ? { icon: iconOf('graph', icons) } : {}),
        placement: 'header',
      };
  }
}

/**
 * A new entry added at the end, and its id; the list as it was when it holds
 * the most an agent has.
 */
export function withCustomUiAdded(
  list: readonly CustomUi[],
  kind: CustomUiKind,
  icons: readonly string[] = [],
): { list: CustomUi[]; id: string | null } {
  if (list.length >= CUSTOM_UI_LIMITS.perAgent) {
    return { list: [...list], id: null };
  }
  const entry = newCustomUi(kind, list, icons);
  return { list: [...list, entry], id: entry.id };
}

/** The list without the entry of this id. */
export const withCustomUiRemoved = (
  list: readonly CustomUi[],
  id: string,
): CustomUi[] => list.filter(entry => entry.id !== id);

/** The list with the entry of this id replaced, in its place. */
export const withCustomUiReplaced = (
  list: readonly CustomUi[],
  id: string,
  next: CustomUi,
): CustomUi[] => list.map(entry => (entry.id === id ? next : entry));

/** The form an entry is edited in. */
export function formOf(entry: CustomUi): CustomUiForm {
  return {
    id: entry.id,
    kind: entry.kind,
    name: entry.name ?? '',
    tool: entry.tool ?? '',
    fields: (entry.fields ?? []).map(field => ({ ...field })),
    actions: (entry.actions ?? []).map(action => ({ ...action })),
    icon: entry.icon ?? '',
    send: entry.send ?? '',
    path: entry.path ?? '',
    format: entry.format ?? '',
    placement: entry.placement ?? '',
  };
}

/**
 * The definition a form stands for: the keys of its kind only, an optional
 * value left empty not said. Nothing is trimmed and no row is dropped: what
 * is not right yet is said by `validateCustomUi`, and the save waits for it.
 */
export function definitionOf(form: CustomUiForm): CustomUi {
  const entry: CustomUi = { id: form.id, kind: form.kind, name: form.name };
  const say = <K extends keyof CustomUi>(key: K, value: CustomUi[K] | '') => {
    if (value !== '' && value !== undefined) {
      entry[key] = value as CustomUi[K];
    }
  };
  switch (form.kind) {
    case 'message':
      say('tool', form.tool);
      entry.fields = form.fields.map(field =>
        field.format
          ? { label: field.label, path: field.path, format: field.format }
          : { label: field.label, path: field.path },
      );
      if (form.actions.length) {
        entry.actions = form.actions.map(action => ({
          label: action.label,
          send: action.send,
        }));
      }
      break;
    case 'button':
      say('icon', form.icon);
      say('send', form.send);
      say('placement', form.placement);
      break;
    case 'indicator':
      say('tool', form.tool);
      say('path', form.path);
      say('format', form.format);
      say('icon', form.icon);
      say('placement', form.placement);
      break;
  }
  return entry;
}

/** A card with one more field (an empty row), up to the most a card has. */
export function withFieldAdded(form: CustomUiForm): CustomUiForm {
  return form.fields.length >= CUSTOM_UI_LIMITS.fields
    ? form
    : {
        ...form,
        fields: [...form.fields, { label: '', path: '', format: 'text' }],
      };
}

/** A card with one field changed. */
export const withFieldSet = (
  form: CustomUiForm,
  index: number,
  change: Partial<CustomUiField>,
): CustomUiForm => ({
  ...form,
  fields: form.fields.map((field, at) =>
    at === index ? { ...field, ...change } : field,
  ),
});

/** A card without one of its fields. */
export const withFieldRemoved = (
  form: CustomUiForm,
  index: number,
): CustomUiForm => ({
  ...form,
  fields: form.fields.filter((_, at) => at !== index),
});

/** A card with one more action (an empty row), up to the most a card has. */
export function withActionAdded(form: CustomUiForm): CustomUiForm {
  return form.actions.length >= CUSTOM_UI_LIMITS.actions
    ? form
    : { ...form, actions: [...form.actions, { label: '', send: '' }] };
}

/** A card with one action changed. */
export const withActionSet = (
  form: CustomUiForm,
  index: number,
  change: Partial<CustomUiAction>,
): CustomUiForm => ({
  ...form,
  actions: form.actions.map((action, at) =>
    at === index ? { ...action, ...change } : action,
  ),
});

/** A card without one of its actions. */
export const withActionRemoved = (
  form: CustomUiForm,
  index: number,
): CustomUiForm => ({
  ...form,
  actions: form.actions.filter((_, at) => at !== index),
});

/**
 * The tools the editor knows the agent calls, by name, sorted, each once: its
 * backend tools, its page's tools, its own code's, and the MCP tools its
 * connections name one by one (a pattern names none).
 */
export function toolsKnownOf(spec: AgentSpec | null | undefined): string[] {
  if (!spec) {
    return [];
  }
  const names = [
    ...(spec.backendTools ?? []),
    ...(spec.frontendTools ?? []),
    ...(spec.codeTools ?? []).map(tool => tool.name),
    ...(spec.mcpServers ?? []).flatMap(connection => connection.only ?? []),
  ].filter(name => name && !/[*?[\]]/.test(name));
  return [...new Set(names)].sort((a, b) => a.localeCompare(b));
}

/** A value of a format, as an example: what the preview shows until the builder writes their own. */
export const SAMPLE_VALUES: Record<CustomUiFormat, unknown> = {
  text: 'Sample',
  number: 42,
  money: 1250.5,
  percent: 0.12,
  date: '2026-12-21',
};

/** The parts of a dotted path: `order.total` → `order`, `total`; `lines.0.name` keeps the index a key. */
const partsOf = (path: string): string[] =>
  path
    .split('.')
    .map(part => part.trim())
    .filter(Boolean);

/**
 * A sample result for an entry: an object holding, at each path it reads, a
 * value of its format. A card's fields and its actions' `{{path}}`, an
 * indicator's path; a button reads none.
 */
export function sampleResultOf(entry: CustomUi): Record<string, unknown> {
  const result: Record<string, unknown> = {};
  const put = (path: string, value: unknown) => {
    const parts = partsOf(path);
    if (!parts.length) {
      return;
    }
    let at: Record<string, unknown> = result;
    parts.slice(0, -1).forEach(part => {
      const next = at[part];
      if (!next || typeof next !== 'object' || Array.isArray(next)) {
        at[part] = {};
      }
      at = at[part] as Record<string, unknown>;
    });
    const last = parts[parts.length - 1];
    if (!(last in at)) {
      at[last] = value;
    }
  };
  if (entry.kind === 'message') {
    (entry.fields ?? []).forEach(field =>
      put(field.path, SAMPLE_VALUES[field.format ?? 'text']),
    );
    (entry.actions ?? []).forEach(action =>
      [...action.send.matchAll(/\{\{\s*([^}]+?)\s*\}\}/g)].forEach(match =>
        put(match[1], SAMPLE_VALUES.text),
      ),
    );
  } else if (entry.kind === 'indicator' && entry.path) {
    put(entry.path, SAMPLE_VALUES[entry.format ?? 'text']);
  }
  return result;
}

/** A sample result as the editor shows it: JSON, two spaces. */
export const sampleTextOf = (entry: CustomUi): string =>
  JSON.stringify(sampleResultOf(entry), null, 2);

/** What the builder wrote as a sample result, read: its value, or why it is not JSON. */
export function readSample(
  text: string,
): { ok: true; value: unknown } | { ok: false; problem: string } {
  if (!text.trim()) {
    return { ok: true, value: undefined };
  }
  try {
    return { ok: true, value: JSON.parse(text) };
  } catch (error) {
    const why = error instanceof Error ? error.message : String(error);
    return { ok: false, problem: `The example result is not JSON: ${why}` };
  }
}

/** What an entry is, in a line of the list: its kind, and what it reads or sends. */
export function customUiDetailOf(entry: CustomUi): string {
  const kind = CUSTOM_UI_KIND_WORDS[entry.kind].one;
  switch (entry.kind) {
    case 'message':
      return entry.tool
        ? `A ${kind} under ${entry.tool}, ${(entry.fields ?? []).length} values`
        : `A ${kind}: choose the tool it reads`;
    case 'button':
      return entry.send
        ? `A ${kind}: sends “${entry.send}”`
        : `A ${kind}: say the turn it sends`;
    case 'indicator':
      return entry.tool && entry.path
        ? `An ${kind}: ${entry.path} from ${entry.tool}`
        : `An ${kind}: choose the tool and the value`;
  }
}
