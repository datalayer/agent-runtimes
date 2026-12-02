/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The chat's entries on a thread's menu (`agent.session.action`): *Switch
 * agent…*, *Fork*, *Export*, *Import…*, *Resume* — each saying with `when`
 * whether it applies to the session as it stands, each doing its work
 * through the runtime's session API (the agent's sessions under its ULID)
 * and the page's ways (a picker, a file, a download, opening a thread). A
 * host adds its own entries by contributing to the same point; nothing here
 * is copied.
 *
 * Every refusal of the runtime is said as it is — a turn still running, a
 * file this runtime does not read, an agent it lacks — and nothing falls
 * back to a default.
 *
 * @module agents/plugins/chat/sessionActions
 */

import type {
  SessionActionContext,
  SessionActionContribution,
  SessionFacts,
} from '../../core';
import { listAgentspecs } from '../../../specs/agents';
import { listHarnesses } from '../../../specs/harnesses';
import { SESSION_RULES } from '../app-rules/sessionRulesAction';
import {
  conversationExportOf,
  type ConversationExport,
} from '../../../portable/sessions';
import { generateSessionUid } from '../../../types/messages';

/** The file a session's conversation is exported as: its address, as JSON. */
export const sessionFileName = (
  session: Pick<SessionFacts, 'uid' | 'address'>,
): string => `${session.address || session.uid}.conversation.json`;

/** The turns an export holds: its requests with a user prompt. */
export function turnsOfExport(
  exported: Pick<ConversationExport, 'messages'>,
): number {
  return exported.messages.filter(
    message =>
      Boolean(message) &&
      typeof message === 'object' &&
      (message as { kind?: unknown }).kind === 'request' &&
      Array.isArray((message as { parts?: unknown }).parts) &&
      (message as { parts: Array<{ part_kind?: unknown }> }).parts.some(
        part => part?.part_kind === 'user-prompt',
      ),
  ).length;
}

/** What the entries say, in a person's words. */
export const SESSION_ACTION_WORDS = {
  switchAgent: 'Switch agent…',
  switchTitle: (agent: string): string => `Switch ${agent} to`,
  noPicker:
    'Switching the agent needs a picker this page has not: use `agent sessions swap`.',
  noAgents: 'No other agent of the catalogue runs on a harness.',
  fork: 'Fork',
  forked: (address: string): string =>
    `Forked as ${address}: opened here, the source going on as it was.`,
  export: 'Export',
  exported: (turns: number, name: string): string =>
    `Exported ${turns} turn${turns === 1 ? '' : 's'} → ${name}.`,
  import: 'Import…',
  noFilePicker:
    'Importing a conversation needs a file picker this page has not: use `agent sessions import`.',
  notAnExport: (detail: string): string =>
    `The file is not a conversation export: ${detail}`,
  imported: (address: string, turns: number): string =>
    `Imported as ${address} (${turns} turn${turns === 1 ? '' : 's'}): opened here.`,
  resume: 'Resume',
  resumed: (uid: string): string => `Resumed ${uid}.`,
} as const;

/** One agent a session may be switched to. */
export type AgentChoice = { id: string; label: string; description?: string };

/**
 * The agents a session may be switched to: the catalogue's harness agents
 * — each harness offered by the catalogue agent that runs on it, as the
 * Studio's toolbox offers them — the session's own agent left out. A swap
 * may cross kinds (a model agent to a harness and back): what the person
 * chooses among is what the catalogue has.
 */
export function agentChoices(
  session: Pick<SessionFacts, 'agent'>,
): AgentChoice[] {
  const specs = listAgentspecs();
  return listHarnesses()
    .filter(harness => harness.id !== 'custom' && harness.enabled)
    .flatMap(harness => {
      const agent = specs.find(spec => spec.harness === harness.id);
      if (!agent || agent.id === session.agent) {
        return [];
      }
      return [
        {
          id: agent.id,
          label: `${agent.name} (${harness.name})`,
          description: harness.description,
        },
      ];
    });
}

/** A harness's name, or the agent's id when it runs on none. */
const spokenAs = (agent: string, harness: string): string => {
  const known = harness
    ? listHarnesses().find(h => h.id === harness)
    : undefined;
  return known?.name ?? (harness || agent);
};

/**
 * What the new agent is told, shown before the swap is sent: the sentence
 * the runtime says on the swap, in its first two clauses; the runtime's own
 * `said` — whose last clause follows what the old harness can load again —
 * is shown once the swap is done.
 */
export function swapSentence(
  session: Pick<SessionFacts, 'agent' | 'harness' | 'turns'>,
  to: AgentChoice,
): string {
  const from = spokenAs(session.agent, session.harness);
  const target = to.label.replace(/\s*\(.*\)$/, '');
  return `This conversation was with ${from} until turn ${session.turns}; from here it is with ${target}. What was said stays.`;
}

/** An open session whose turn is idle: the only one whose agent is swapped. */
const idle = (session: SessionFacts): boolean =>
  session.state === 'open' && session.turn === 'idle';

export const SWITCH_AGENT: SessionActionContribution = {
  id: 'switch-agent',
  label: SESSION_ACTION_WORDS.switchAgent,
  order: 10,
  when: idle,
  run: async (session, context) => {
    if (!context.choose) {
      context.say(SESSION_ACTION_WORDS.noPicker);
      return;
    }
    const options = agentChoices(session);
    if (options.length === 0) {
      context.say(SESSION_ACTION_WORDS.noAgents);
      return;
    }
    const chosen = await context.choose({
      title: SESSION_ACTION_WORDS.switchTitle(session.agent),
      options,
      says: async id => {
        const choice = options.find(option => option.id === id);
        return choice ? swapSentence(session, choice) : '';
      },
    });
    if (!chosen) {
      return;
    }
    const answer = await context.client.swap(session.uid, chosen);
    context.say(String(answer.said ?? `Swapped to ${chosen}.`));
  },
};

export const FORK: SessionActionContribution = {
  id: 'fork',
  label: SESSION_ACTION_WORDS.fork,
  order: 20,
  when: session => session.turns > 0,
  run: async (session, context) => {
    const forked = await context.client.fork(session.uid);
    context.say(SESSION_ACTION_WORDS.forked(forked.address));
    context.openThread?.(forked.sessionUid);
  },
};

export const EXPORT: SessionActionContribution = {
  id: 'export',
  label: SESSION_ACTION_WORDS.export,
  order: 30,
  when: session => session.turns > 0,
  run: async (session, context) => {
    const exported = await context.client.exportConversation(session.uid);
    const name = sessionFileName({
      uid: session.uid,
      address: exported.address,
    });
    context.download?.(
      name,
      JSON.stringify(exported, null, 2),
      'application/json',
    );
    context.say(SESSION_ACTION_WORDS.exported(turnsOfExport(exported), name));
  },
};

export const IMPORT: SessionActionContribution = {
  id: 'import',
  label: SESSION_ACTION_WORDS.import,
  order: 35,
  when: () => true,
  run: async (_session, context) => {
    if (!context.pickFile) {
      context.say(SESSION_ACTION_WORDS.noFilePicker);
      return;
    }
    const text = await context.pickFile('.json,application/json');
    if (!text) {
      return;
    }
    let exported: ConversationExport;
    try {
      exported = conversationExportOf(JSON.parse(text));
    } catch (error) {
      context.say(
        SESSION_ACTION_WORDS.notAnExport(
          error instanceof Error ? error.message : String(error),
        ),
      );
      return;
    }
    // A new session of this agent, under a new uid: the file's history, the importer's.
    const imported = await context.client.importConversation(
      generateSessionUid(),
      exported,
    );
    context.say(
      SESSION_ACTION_WORDS.imported(imported.address, turnsOfExport(exported)),
    );
    context.openThread?.(imported.sessionUid);
  },
};

export const RESUME: SessionActionContribution = {
  id: 'resume',
  label: SESSION_ACTION_WORDS.resume,
  order: 40,
  divider: true,
  when: session => session.state === 'paused',
  run: async (session, context) => {
    await context.client.resume(session.uid, { onEvent: () => undefined });
    context.say(SESSION_ACTION_WORDS.resumed(session.uid));
    // Drawn again from the runtime, which holds it now.
    context.openThread?.(session.uid);
  },
};

/** The chat's entries, in the order they are drawn. */
export const CHAT_SESSION_ACTIONS: readonly SessionActionContribution[] = [
  SWITCH_AGENT,
  FORK,
  // The session's Rules over the thread: every chat offers them,
  // a chat-layout agent too.
  SESSION_RULES,
  EXPORT,
  IMPORT,
  RESUME,
];

export type { SessionActionContext };
