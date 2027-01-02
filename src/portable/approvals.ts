/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Normalised approval record. Both snake_case (server-native) and
 * camelCase (TypeScript-idiomatic) keys are present so existing UI
 * consumers keep working regardless of which naming they read.
 */
export type ApprovalRecord = {
  uid: string;
  agent_id: string;
  agentId: string;
  runtime_name: string;
  runtimeName: string;
  tool_name: string;
  toolName: string;
  tool_call_id?: string;
  toolCallId?: string;
  tool_args: Record<string, unknown>;
  toolArgs: Record<string, unknown>;
  status: string;
  note?: string | null;
  requester_uid?: string;
  requesterUid?: string;
  requested_by?: string;
  requestedBy?: string;
  resolved_by?: string;
  resolvedBy?: string;
  resolved_at?: string;
  resolvedAt?: string;
  created_at: string;
  createdAt: string;
  updated_at?: string;
  updatedAt?: string;
  read?: boolean;
  /** The execution waiting on it, when a run the control plane dispatched asked. */
  execution_id?: string;
  executionId?: string;
  /** The session it was asked in, by its uid, or `''`: a call asked in none. */
  session_uid: string;
  sessionUid: string;
  /** The agent that asked, by its uid, or `''`; `agent_id` is its runtime's own name for it. */
  agent_uid: string;
  agentUid: string;
  /** The team and the seat that asked, when a team seat did. */
  team?: string;
  seat?: string;
  /** What waits: an agent's question, or a call held until somebody its policy names settles it. */
  kind: ApprovalKind;
  /** Where a held call waits: at a connection, or on the agent's own runtime; `''` for a question. */
  source: string;
  /** The held call in words, or `''`: the tool names it then. */
  title: string;
  /** Why it was held, or `''`. */
  reason: string;
  /** The agent that asked, by name, or `''`. */
  agentName: string;
  /** Whom the policy names to settle it: `user:<uid>`, or a role. */
  resolvers: string[];
  /** When it stops waiting, or `''`. */
  expiresAt: string;
  orgUid: string;
  teamUid: string;
  /** The member whose call an organization holds: who asked, never who answers; `''` otherwise. */
  askerUid?: string;
  /** Their name, as their token carried it, or `''`. */
  askerHandle?: string;
  /** The layer whose rule made a held call ask (`organization`, `team`, `personal`, `agent`), or `''`. */
  layer?: string;
  /** That rule (`approvalPolicy`, `definitionChanged`), or `''`. */
  rule?: string;
  /** What the Shield said of a held call, in a sentence, or `''`. */
  sentence?: string;
  /** Who may answer a held call, in a sentence, or `''`. */
  settledBy?: string;
  /** The connection a held call goes to, or `''`. */
  server?: string;
  /** Evidence of the credential that answered: `ownership: 'iam'` when the answerer's ownership of the organization was checked. */
  resolvedWith?: Record<string, string>;
};

/** An agent's question; a question the gateway holds a call for; a call deferred to whom its policy names. */
export type ApprovalKind = 'tool' | 'step_up' | 'deferral';

const KINDS: readonly string[] = ['tool', 'step_up', 'deferral'];

function str(value: unknown): string {
  return typeof value === 'string' ? value : value == null ? '' : String(value);
}

/** The evidence kept with an answer: its words, by name. */
function evidenceOf(value: unknown): Record<string, string> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return {};
  return Object.fromEntries(
    Object.entries(value as Record<string, unknown>)
      .filter(([, said]) => typeof said === 'string' && said)
      .map(([name, said]) => [name, said as string]),
  );
}

/** An approval as the server or the `/ws` stream sends it; null without a uid. */
export function normalizeApproval(raw: unknown): ApprovalRecord | null {
  if (!raw || typeof raw !== 'object') return null;
  const rec = raw as Record<string, unknown>;
  const uid = typeof rec.uid === 'string' ? rec.uid : undefined;
  if (!uid) return null;

  const agent = str(rec.agent_id ?? rec.agentId);
  const pod = str(rec.runtime_name ?? rec.runtimeName);
  const tool = str(rec.tool_name ?? rec.toolName ?? 'unknown');
  const toolCall = rec.tool_call_id ?? rec.toolCallId;
  const args =
    (rec.tool_args as Record<string, unknown> | undefined) ??
    (rec.toolArgs as Record<string, unknown> | undefined) ??
    {};
  const created = str(rec.created_at ?? rec.createdAt);
  const updated = str(rec.updated_at ?? rec.updatedAt);
  const resolvedBy = str(rec.resolved_by ?? rec.resolvedBy);
  const requesterUid = str(rec.requester_uid ?? rec.requesterUid);
  const requestedBy = str(rec.requested_by ?? rec.requestedBy);
  const resolvedAtRaw = str(rec.resolved_at ?? rec.resolvedAt);
  const status = str(rec.status ?? 'pending');
  const executionId = str(rec.execution_id ?? rec.executionId);
  const sessionUid = str(rec.session_uid ?? rec.sessionUid);
  const agentUid = str(rec.agent_uid ?? rec.agentUid);
  const asker = seatOfApproval({
    agent_id: agent,
    team: str(rec.team),
    seat: str(rec.seat),
  });
  // Keep reviewer metadata from WS payloads. If this is dropped during
  // normalization, downstream pages receive status=approved/rejected but no
  // reviewer/timestamp context and can incorrectly render "review pending".
  // Some producers only set updated_at on decision; for non-pending statuses,
  // fall back to updated_at so UI can still show a decision time.
  const resolvedAt =
    resolvedAtRaw || (status !== 'pending' ? updated || undefined : undefined);

  return {
    uid,
    agent_id: agent,
    agentId: agent,
    runtime_name: pod,
    runtimeName: pod,
    tool_name: tool,
    toolName: tool,
    tool_call_id: typeof toolCall === 'string' ? toolCall : undefined,
    toolCallId: typeof toolCall === 'string' ? toolCall : undefined,
    tool_args: args,
    toolArgs: args,
    status,
    note:
      typeof rec.note === 'string'
        ? rec.note
        : rec.note === null
          ? null
          : undefined,
    requester_uid: requesterUid || undefined,
    requesterUid: requesterUid || undefined,
    requested_by: requestedBy || undefined,
    requestedBy: requestedBy || undefined,
    resolved_by: resolvedBy || undefined,
    resolvedBy: resolvedBy || undefined,
    resolved_at: resolvedAt,
    resolvedAt: resolvedAt,
    created_at: created,
    createdAt: created,
    updated_at: updated || undefined,
    updatedAt: updated || undefined,
    read: typeof rec.read === 'boolean' ? rec.read : undefined,
    execution_id: executionId || undefined,
    executionId: executionId || undefined,
    session_uid: sessionUid,
    sessionUid,
    agent_uid: agentUid,
    agentUid,
    team: asker?.team,
    seat: asker?.seat,
    kind: (KINDS.includes(str(rec.kind)) ? rec.kind : 'tool') as ApprovalKind,
    source: str(rec.source),
    title: str(rec.title),
    reason: str(rec.reason),
    agentName: str(rec.agent_name ?? rec.agentName),
    resolvers: Array.isArray(rec.resolvers) ? rec.resolvers.map(str) : [],
    expiresAt: str(rec.expires_at ?? rec.expiresAt),
    orgUid: str(rec.org_uid ?? rec.orgUid),
    teamUid: str(rec.team_uid ?? rec.teamUid),
    askerUid: str(rec.asker_uid ?? rec.askerUid),
    askerHandle: str(rec.asker_handle ?? rec.askerHandle),
    layer: str(rec.layer),
    rule: str(rec.rule),
    sentence: str(rec.sentence),
    settledBy: str(rec.settled_by ?? rec.settledBy),
    server: str(rec.server),
    resolvedWith: evidenceOf(rec.resolved_with ?? rec.resolvedWith),
  };
}

/** The team and the seat an approval was asked by. */
export type SeatAsked = { team: string; seat: string };

/** Where an approval says who asked: its own fields, or its agent's id. */
export type SeatSource = {
  agent_id?: string;
  agentId?: string;
  team?: string;
  seat?: string;
};

/**
 * The team seat that asked: the approval's `team` and `seat`, else
 * its agent id when it is a seat's (`team:<team>/<seat>`); `null` for an
 * approval no team seat asked.
 */
export function seatOfApproval(approval: SeatSource): SeatAsked | null {
  if (approval.team && approval.seat) {
    return { team: approval.team, seat: approval.seat };
  }
  const agent = approval.agent_id ?? approval.agentId ?? '';
  const named = /^team:([^/]+)\/(.+)$/.exec(agent);
  return named ? { team: named[1], seat: named[2] } : null;
}

/** A team seat, said: *The coder seat of the coding-agents team*. */
export const seatSaid = ({ team, seat }: SeatAsked): string =>
  `The ${seat} seat of the ${team} team`;

/** An approval's arguments, under either key: the web reads `tool_args`, mobile `toolArgs`. */
export type ApprovalArgs = {
  tool_args?: Record<string, unknown>;
  toolArgs?: Record<string, unknown>;
};

/** A message it asks to send, as the approval carries it, whole. */
export type MessageAsked = {
  to: string;
  cc: string;
  bcc: string;
  subject: string;
  body: string;
  /** It forwards a message received, named by its id. */
  forwards: boolean;
  /** A reply, in the conversation it names. */
  replies: boolean;
};

const argsOf = (approval: ApprovalArgs): Record<string, unknown> =>
  approval.tool_args ?? approval.toolArgs ?? {};

const said = (approval: ApprovalArgs, key: string): string => {
  const value = argsOf(approval)[key];
  return typeof value === 'string' ? value : '';
};

const addressed = (value: unknown): string =>
  Array.isArray(value)
    ? value.filter(item => typeof item === 'string').join(', ')
    : typeof value === 'string'
      ? value
      : '';

/**
 * The message a send asks for, to show whole before *Approve*:
 * an approval whose arguments say to whom and what. `null` for anything else.
 */
export function messageOfApproval(approval: ApprovalArgs): MessageAsked | null {
  const args = argsOf(approval);
  const to = addressed(args.to);
  if (!to || typeof args.body !== 'string') {
    return null;
  }
  return {
    to,
    cc: addressed(args.cc),
    bcc: addressed(args.bcc),
    subject: said(approval, 'subject'),
    body: args.body,
    forwards: Boolean(said(approval, 'forward_message_id')),
    replies: Boolean(
      said(approval, 'thread_id') || said(approval, 'in_reply_to'),
    ),
  };
}

/** The Rules' classes of an action, as the Shield names them. */
export type ActionClass =
  'read' | 'write' | 'send' | 'buy' | 'delete' | 'execute' | 'publish';

/** Every class, for a strict read of what an approval says. */
export const ACTION_CLASSES: readonly ActionClass[] = [
  'read',
  'write',
  'send',
  'buy',
  'delete',
  'execute',
  'publish',
];

/** An agent's id, as the runtime notes it: one word, never a text to read. */
const AGENT_ID = /^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}$/;

/** An agentspec's uid: a ULID. */
const AGENTSPEC_UID = /^[0-9A-HJKMNP-TV-Z]{26}$/;

/** What a standing approval covers: `skill:<id>`, or a tool after its server. */
const STANDS = /^(?:skill:\S+|[^\s_]\S*?__\S+)$/;

/** What a tool's server may declare of it, as the runtime notes it. */
const HINTS = ['readOnlyHint', 'destructiveHint'];

const isWord = (value: unknown, shape: RegExp): boolean =>
  typeof value === 'string' && shape.test(value);

const isHints = (value: unknown): boolean => {
  if (!value || typeof value !== 'object' || Array.isArray(value)) {
    return false;
  }
  const hints = Object.entries(value);
  return (
    hints.length > 0 &&
    hints.every(
      ([name, set]) => HINTS.includes(name) && typeof set === 'boolean',
    )
  );
};

/**
 * The notes that say what a call is (`notesOf` says every note): the
 * arguments cut, `_cut`, and beside it `_action_class` and `_annotations`.
 */
function callNotesOf(args: Record<string, unknown>): string[] {
  const cut = args._cut;
  if (
    !Array.isArray(cut) ||
    !cut.every(name => typeof name === 'string' && name in args)
  ) {
    return [];
  }
  const classed = (ACTION_CLASSES as readonly unknown[]).includes(
    args._action_class,
  );
  return [
    '_cut',
    ...(classed ? ['_action_class'] : []),
    ...(isHints(args._annotations) ? ['_annotations'] : []),
  ];
}

/**
 * The names of the runtime's own notes among what an approval was filed
 * with: no argument of the tool. Known by their names **and** the shape the
 * runtime gives them, together, as ai-agents knows them
 * (`approval_presentation`): why it was asked (`_rule` or `_check`) beside
 * the agent (`_app`, `_agentspec_uid`); what approving covers (`_stands`);
 * the arguments cut (`_cut`), beside what the call does (`_action_class`)
 * and what the tool's server declares (`_annotations`). An argument that
 * only shares a name, or only starts with an underscore, is none of them.
 */
export function notesOf(args: Record<string, unknown>): ReadonlySet<string> {
  const notes = new Set<string>();
  const asked = ['_rule', '_check'].find(name =>
    String(args[name] ?? '').trim(),
  );
  if (asked && typeof args[asked] === 'string' && isWord(args._app, AGENT_ID)) {
    notes.add(asked).add('_app');
    if (isWord(args._agentspec_uid, AGENTSPEC_UID)) {
      notes.add('_agentspec_uid');
    }
  }
  if (isWord(args._stands, STANDS)) {
    notes.add('_stands');
  }
  for (const name of callNotesOf(args)) {
    notes.add(name);
  }
  return notes;
}

const without = <V>(
  args: Record<string, V>,
  names: { has: (name: string) => boolean },
): Record<string, V> =>
  Object.fromEntries(Object.entries(args).filter(([name]) => !names.has(name)));

/** Every argument of the call, none of the runtime's notes (`notesOf`): what each card shows. */
export const withoutNotes = <V>(args: Record<string, V>): Record<string, V> =>
  without(args, notesOf(args));

/**
 * What an approval was filed with, without what is noted of the call: two
 * approvals of one call are filed by parts of the runtime that do not know
 * the same of it.
 */
export const withoutCallNotes = <V>(
  args: Record<string, V>,
): Record<string, V> => without(args, new Set(callNotesOf(args)));

/** The arguments the runtime cut before it filed them (`_cut`), by name: only their beginning is there to show. */
export const cutOf = (args: Record<string, unknown>): string[] =>
  callNotesOf(args).length ? [...(args._cut as string[])] : [];

/**
 * What an approval stands for in its conversation, as the call asked says
 * it (`_stands`): the tool's full name, its server first
 * (`github__create_issue`), or `skill:<id>`. `''` for an approval that
 * covers that call alone.
 */
export const standsOf = (approval: ApprovalArgs): string => {
  const stands = said(approval, '_stands');
  return STANDS.test(stands) ? stands : '';
};

/** What a standing approval is kept by, in its conversation: a skill, or a tool of a server. */
export type Standing =
  | { kind: 'skill'; skill: string }
  | { kind: 'tool'; server: string; tool: string };

/**
 * What a standing approval names (`standsOf`): `skill:<id>` a skill,
 * `<server>__<tool>` that tool of that server. `null` for nothing, and for
 * a name that says no server: a bare tool name stands for nothing.
 */
export function standingOf(stands: string): Standing | null {
  if (stands.startsWith('skill:')) {
    const skill = stands.slice('skill:'.length);
    return skill ? { kind: 'skill', skill } : null;
  }
  const at = stands.indexOf('__');
  if (at <= 0 || at + 2 >= stands.length) {
    return null;
  }
  return {
    kind: 'tool',
    server: stands.slice(0, at),
    tool: stands.slice(at + 2),
  };
}

/** What the answer that approves says, and what it does beyond the call. */
export const APPROVE_WORDS = {
  approve: 'Approve',
  forConversation: 'Approve for this conversation',
  hint: (tool: string) =>
    `${tool} runs without asking again in this conversation.`,
} as const;

/** The label of *Approve*: it says so when the approval stands. */
export const approveLabel = (stands: string): string =>
  stands ? APPROVE_WORDS.forConversation : APPROVE_WORDS.approve;

/** What approving does beyond the call, in a sentence naming the tool; `''` when nothing. */
export const approveHint = (stands: string): string =>
  stands ? APPROVE_WORDS.hint(stands) : '';

/** Why it was asked: the rule (`_rule`) or the check (`_check`). */
export const whyAsked = (approval: ApprovalArgs): string =>
  said(approval, '_rule') || said(approval, '_check');
