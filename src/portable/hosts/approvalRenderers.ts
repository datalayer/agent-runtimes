/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

import type { ApprovalPresentation } from './contracts';

/**
 * Typed approval renderers.
 * A host offers Approve and Reject only when a renderer that knows the
 * tool proves that every material argument is shown: each argument the server
 * presented is named by the renderer, or the card fails closed. An unknown
 * tool, an argument the renderer does not know and an attachment are
 * reviewed in Datalayer. Two actions have a renderer here: mail, and a
 * company's `pap_confirm`, decided with the operation's exact revision. What
 * else a host may decide depends on its kind, and is the server's to say
 * (`host_may_decide`, contracts.json `host_decidable_by_kind`: Slack also
 * decides a read, a write, a send and an unclassed action, on a card of its
 * own). They render ai-agents' presentation v1, a different input from
 * `../approvals.ts` and `../approvalCard.ts`.
 *
 * @module portable/hosts/approvalRenderers
 */

export type RenderedField = Readonly<{ label: string; value: string }>;

export type RenderedAction = Readonly<{
  /** The renderer that knew the tool. */
  renderer: string;
  /** The fields shown, in order, each whole. */
  fields: readonly RenderedField[];
  /** Whether every argument is shown and nothing needs Datalayer. */
  complete: boolean;
  /** Why not, in words, when it is not. */
  reasons: readonly string[];
}>;

type Renderer = Readonly<{
  name: string;
  matches(presentation: ApprovalPresentation): boolean;
  /** `self` is how the host names the app that shows the approval. */
  render(presentation: ApprovalPresentation, self: string): RenderedAction;
}>;

/**
 * The action classes no typed renderer here shows: every class but `send`. A
 * host whose kind decides more (`host_may_decide`) shows those on its own card.
 */
export const DATALAYER_ONLY = new Set<ApprovalPresentation['action_class']>([
  'read',
  'write',
  'delete',
  'publish',
  'financial',
  'execute',
  'unknown',
]);

const text = (value: unknown): string =>
  typeof value === 'string' ? value : JSON.stringify(value, null, 2);

const list = (value: unknown): string =>
  Array.isArray(value) ? value.map(text).join(', ') : text(value);

/** The arguments a renderer did not account for: each fails the card closed. */
function unknownKeys(
  presentation: ApprovalPresentation,
  known: readonly string[],
): string[] {
  return Object.keys(presentation.arguments).filter(
    key => !known.includes(key),
  );
}

function rendered(
  name: string,
  presentation: ApprovalPresentation,
  fields: RenderedField[],
  known: readonly string[],
  self: string,
  extra: string[] = [],
): RenderedAction {
  const unknown = unknownKeys(presentation, known);
  const reasons = [
    ...extra,
    ...(unknown.length
      ? [
          `${self} does not know how to show ${unknown.join(', ')} of this action: review it in Datalayer.`,
        ]
      : []),
  ];
  return { complete: reasons.length === 0, fields, reasons, renderer: name };
}

/** The words of a tool's name that make a send mail: contracts.json `mail_words`. */
export const MAIL_WORDS: ReadonlySet<string> = new Set([
  'email',
  'gmail',
  'mail',
]);

/** A tool name's words, as ai-agents reads them (camelCase and separators split). */
const wordsOf = (name: string): string[] =>
  name
    .replace(/([a-z0-9])([A-Z])/g, '$1 $2')
    .toLowerCase()
    .split(/[^a-z0-9]+/)
    .filter(Boolean);

const isMail = (toolName: string): boolean =>
  wordsOf(toolName).some(word => MAIL_WORDS.has(word));
const MAIL_KEYS = [
  'to',
  'cc',
  'bcc',
  'subject',
  'body',
  'html',
  'attachments',
  'reply_to',
] as const;

/** Mail: every recipient, the subject, the whole body; an attachment goes to Datalayer. */
const mail: Renderer = {
  name: 'mail',
  matches: presentation =>
    presentation.action_class === 'send' && isMail(presentation.tool_name),
  render(presentation, self) {
    const args = presentation.arguments;
    const fields: RenderedField[] = [];
    const missing: string[] = [];
    const extra: string[] = [];
    for (const [key, label] of [
      ['to', 'To'],
      ['cc', 'Cc'],
      ['bcc', 'Bcc'],
      ['reply_to', 'Reply to'],
      ['subject', 'Subject'],
    ] as const)
      if (args[key] !== undefined && args[key] !== null && args[key] !== '')
        fields.push({ label, value: list(args[key]) });
    if (args.to === undefined || args.to === '' || args.to === null)
      missing.push('its recipients');
    if (args.subject === undefined) missing.push('its subject');
    if (args.html !== undefined && args.html !== null && args.html !== '')
      extra.push(
        'It sends formatted mail, which a chat cannot show as it will be read: review it in Datalayer.',
      );
    if (args.body === undefined && args.html === undefined)
      missing.push('its body');
    else if (args.body !== undefined)
      fields.push({ label: 'Body', value: text(args.body) });
    const attachments = Array.isArray(args.attachments)
      ? args.attachments
      : args.attachments
        ? [args.attachments]
        : [];
    if (attachments.length > 0) {
      fields.push({ label: 'Attachments', value: list(attachments) });
      extra.push(
        'It sends attachments, which are reviewed in Datalayer, where you can open them.',
      );
    }
    if (missing.length)
      extra.push(
        `The request does not say ${missing.join(', ')}: review it in Datalayer.`,
      );
    return rendered('mail', presentation, fields, MAIL_KEYS, self, extra);
  },
};

/** `pap_confirm`, as the gateway names it with or without a prefix. */
const PAP_CONFIRM = /(^|[_.:\-/])pap_confirm$/;
export const isPapConfirm = (toolName: string): boolean =>
  PAP_CONFIRM.test(toolName);

/** What a `pap_confirm` approval carries: contracts.json `presentation.pap_confirm_keys`. */
export const PAP_CONFIRM_KEYS = [
  'key',
  'company',
  'company_name',
  'summary',
  'terms',
  'operation_ref',
  'revision',
  'expires_at',
  'digest',
  'differences',
  'class',
  'session',
  'retry',
  'was',
] as const;

/**
 * A company's operation the person approves: the company by its name and domain, its own summary, every term and
 * what the terms check found, the operation and its **exact revision**, opaque
 * — a decision is on that revision and no other; a changed revision is another
 * approval. A missing company, summary, operation, revision, expiry or digest
 * fails the card closed. `retry` holds the request the company answered, its
 * body included: known, and never shown.
 */
const papConfirm: Renderer = {
  name: 'pap-confirm',
  matches: presentation => isPapConfirm(presentation.tool_name),
  render(presentation, self) {
    const args = presentation.arguments;
    const fields: RenderedField[] = [];
    const missing: string[] = [];
    const extra: string[] = [];
    const company = typeof args.company === 'string' ? args.company : '';
    const companyName =
      typeof args.company_name === 'string' ? args.company_name : '';
    const summary = typeof args.summary === 'string' ? args.summary : '';
    const operation =
      typeof args.operation_ref === 'string' ? args.operation_ref : '';
    const revision = typeof args.revision === 'string' ? args.revision : '';
    if (!company || !companyName) missing.push('the company');
    else
      fields.push(
        { label: 'Company', value: companyName },
        { label: 'Domain', value: company },
      );
    if (!summary) missing.push('what it does, in its words');
    else fields.push({ label: 'Summary', value: summary });
    const termsAreFields =
      args.terms === undefined ||
      args.terms === null ||
      (typeof args.terms === 'object' && !Array.isArray(args.terms));
    if (!termsAreFields)
      extra.push('Its terms are not named one by one: review it in Datalayer.');
    else
      for (const [name, value] of Object.entries(
        (args.terms ?? {}) as Record<string, unknown>,
      ))
        fields.push({ label: name, value: text(value) });
    if (Array.isArray(args.differences))
      for (const difference of args.differences)
        fields.push({ label: 'Not in its words', value: text(difference) });
    else missing.push('what the terms check found');
    if (!operation) missing.push('the operation');
    else fields.push({ label: 'Operation', value: operation });
    if (!revision) missing.push('its exact revision');
    else fields.push({ label: 'Revision', value: revision });
    if (typeof args.expires_at !== 'string' || !args.expires_at)
      missing.push('until when it holds');
    else fields.push({ label: 'Holds until', value: args.expires_at });
    if (typeof args.digest !== 'string' || !args.digest)
      missing.push('the digest of its terms');
    if (typeof args.class === 'string' && args.class)
      fields.push({ label: 'What it does', value: args.class });
    const was =
      args.was && typeof args.was === 'object'
        ? (args.was as { revision?: unknown })
        : undefined;
    if (was && was.revision !== undefined)
      fields.push({ label: 'Replaces revision', value: text(was.revision) });
    if (missing.length)
      extra.push(
        `The request does not say ${missing.join(', ')}: review it in Datalayer.`,
      );
    return rendered(
      'pap-confirm',
      presentation,
      fields,
      PAP_CONFIRM_KEYS,
      self,
      extra,
    );
  },
};

/** An action no typed renderer here shows whole: why it is decided in Datalayer, as the server says it, else by its class. */
const datalayerOnly: Renderer = {
  name: 'datalayer-only',
  matches: presentation => DATALAYER_ONLY.has(presentation.action_class),
  render(presentation, self) {
    const words: Record<string, string> = {
      read: 'Reading is decided in Datalayer.',
      write: 'Writing is decided in Datalayer.',
      delete: 'It can delete or overwrite: it is decided in Datalayer.',
      execute: 'Running code is decided in Datalayer.',
      financial: 'Moving money is decided in Datalayer.',
      publish: 'Publishing is decided in Datalayer.',
      unknown: `${self} does not know this action: it is decided in Datalayer.`,
    };
    return {
      complete: false,
      fields: presentation.fields.map(({ label, value }) => ({ label, value })),
      reasons: presentation.reasons.length
        ? presentation.reasons
        : [words[presentation.action_class] ?? 'It is decided in Datalayer.'],
      renderer: 'datalayer-only',
    };
  },
};

/**
 * The renderers, the first that matches wins: a company's `pap_confirm`
 * (whose name says no class), then Datalayer-only before any other.
 */
export const RENDERERS: readonly Renderer[] = [papConfirm, datalayerOnly, mail];

/**
 * How a host shows an approval, by the renderer that knows its tool; with
 * none, nothing is decided in the host. `self` is how the host names the app
 * that shows it: every app is one a person brought, under its own name.
 */
export function renderApproval(
  presentation: ApprovalPresentation,
  self: string,
): RenderedAction {
  const renderer = RENDERERS.find(one => one.matches(presentation));
  if (!renderer)
    return {
      complete: false,
      fields: presentation.fields.map(({ label, value }) => ({ label, value })),
      reasons: [
        `${self} has no way yet to show ${presentation.tool_name} whole: review it in Datalayer.`,
      ],
      renderer: 'none',
    };
  return renderer.render(presentation, self);
}
