/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * What an agent does when it calls a tool, shown before it is done.
 *
 * The engine is the Shield's (`@datalayer/agent-shield`): four behaviours, the
 * classes of what a call does, the connections, the rules that name a tool or
 * a class. It owns no catalogue. This module is what the page gives it, and
 * what it adds, as `agent_runtimes.agents.rules` does for the runtime, which
 * enforces:
 *
 * - the catalogue, as the engine reads it (`TABLES`);
 * - a tool of the catalogue marked to ask first (`approval: 'manual'`) that no
 *   rule names is asked about first where its classes say *do it*;
 * - of two rules on the same class, or on the same tool, the strictest is the
 *   one read, wherever it is written.
 *
 * Pure: nothing here calls a tool or renders.
 *
 * @module agents/agents/rules
 */

import {
  ASK_FIRST,
  BEHAVIOURS,
  DO_IT,
  RULE_ON_TOOL,
  decisionFor,
  splitRef,
  type ActionTables,
  type DecisionOptions,
  type RulesSpec,
} from '@datalayer/agent-shield';
import { SERVER_ACTIONS, BACKEND_TOOL_ACTIONS } from '../../specs/actions';
import { BACKEND_TOOL_CATALOG } from '../../specs/backendTools';
import type { ActionClass, AgentBehaviour } from '../../types/agentspecs';

/** The catalogue, as the Shield's engine reads it: what every tool it knows does, and the tools that forward a message. */
export const TABLES: ActionTables = {
  servers: SERVER_ACTIONS,
  backend: BACKEND_TOOL_ACTIONS,
  // As `agentspecs.actions.FORWARDING`.
  forwarding: {
    'google-workspace.send_gmail_message': {
      message: 'forward_message_id',
      mailbox: 'user_google_email',
      recipients: ['to', 'cc', 'bcc'],
    },
  },
};

let markedTools: Set<string> | undefined;

/** Whether the catalogue marks one of its tools to ask first (`approval: 'manual'`). */
export function isMarked(tool: string): boolean {
  const [server, name] = splitRef(tool);
  markedTools ??= new Set(
    Object.values(BACKEND_TOOL_CATALOG)
      .filter(spec => spec.approval === 'manual')
      .map(spec => splitRef(spec.id)[1]),
  );
  return server === null && markedTools.has(name);
}

/** The agent as its rules are read: the strictest first, as the engine reads the first of several. */
export function asRead<T extends RulesSpec>(app: T): T {
  const rank = (behaviour: string): number =>
    BEHAVIOURS.indexOf(behaviour as AgentBehaviour);
  if (app.rules.some(rule => rank(rule.behaviour) < 0)) {
    // A rule that cannot be read: the engine refuses it, in its sentence.
    return app;
  }
  return {
    ...app,
    rules: [...app.rules].sort((a, b) => rank(b.behaviour) - rank(a.behaviour)),
  };
}

/**
 * What an agent does when it calls a tool.
 *
 * `tool` is `server.tool` for a tool of an MCP server, or the id of a tool
 * of the catalogue. Its classes are the catalogue's, unless given.
 *
 * @throws RuleError for a rule that cannot be read: nothing is decided from it.
 */
export function behaviourFor(
  app: RulesSpec,
  tool: string,
  options: DecisionOptions = {},
): AgentBehaviour {
  const { behaviour, because } = decisionFor(
    asRead(app),
    tool,
    TABLES,
    options,
  );
  return behaviour === DO_IT &&
    because !== RULE_ON_TOOL &&
    !options.classes &&
    isMarked(tool)
    ? ASK_FIRST
    : behaviour;
}

// --- in words ----------------------------------------------------------------------

/**
 * The four behaviours, as a person reads them: what the Studio's rules card
 * and an agent's own rules and approvals card say. The same
 * words as the Studio's vocabulary.
 */
export const BEHAVIOUR_WORDS: Record<
  AgentBehaviour,
  { says: string; means: string }
> = {
  do_it: { says: 'Do it', means: 'It does it without asking.' },
  if_asked: {
    says: 'Do it if I asked',
    means: 'Only what you approved in advance.',
  },
  ask_first: { says: 'Ask me first', means: 'It waits for your yes.' },
  leave_to_me: {
    says: 'Leave it to me',
    means: 'It never does it, and hands it to you.',
  },
};

/** What a class of action is, as a person reads it. */
export const ACTION_WORDS: Record<ActionClass, string> = {
  read: 'Read',
  write: 'Create or change',
  send: 'Send',
  buy: 'Buy',
  delete: 'Delete',
  publish: 'Share or publish',
};

/** What a rule's target is, in words: a class of action, or a tool by its name. */
export function coverOf(target: string): string {
  if (Object.hasOwn(ACTION_WORDS, target)) {
    return ACTION_WORDS[target as ActionClass];
  }
  const [server, name] = splitRef(target);
  return server ? `${name} (${server})` : name;
}
