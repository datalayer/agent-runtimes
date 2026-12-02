/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The agent an agent runs as, as the page turns it.
 *
 * On a runtime, an agent runs as the agent it extends — an agent of the
 * catalogue, its context already in its system prompt — with what it says
 * after that prompt on top (`system_prompt_append`), or as itself when it
 * extends none. The page turns the same agent in the browser, so it
 * resolves it the same way.
 *
 * @module agents/agents/agent
 */

import { getAgentspecs } from '../../specs/agents';
import type { AgentSpec, Agentspec } from '../../types/agentspecs';

/**
 * Whether it runs as the agent it extends, told what it says over it: one
 * not in the catalogue, or one that says something over it here. An agent
 * of the catalogue runs as itself, its prompt already resolved there.
 */
export const runsAsExtended = (
  app: Pick<AgentSpec, 'id' | 'extends' | 'systemPromptAppend'>,
): boolean =>
  Boolean(app.extends) &&
  (Boolean((app.systemPromptAppend ?? '').trim()) || !getAgentspecs(app.id));

/**
 * What the agent is told over the agent it runs as: what it says after the
 * prompt of the agent it extends; nothing for an agent of the catalogue,
 * which runs as itself; its own system prompt otherwise.
 */
export const ownPromptOf = (
  app: Pick<
    AgentSpec,
    'id' | 'extends' | 'systemPrompt' | 'systemPromptAppend'
  >,
): string =>
  runsAsExtended(app)
    ? app.systemPromptAppend
    : getAgentspecs(app.id)
      ? ''
      : app.systemPrompt;

/** An agent of the catalogue, by `id` or `id:version`. */
export function resolveAgentspec(reference: string): Agentspec | undefined {
  return getAgentspecs(reference);
}

/**
 * What the agent is told: its spec's system prompt, then what the
 * agent tells it on top — as the runtime joins them.
 */
export function agentInstructions(
  spec: Pick<Agentspec, 'systemPrompt'> | undefined,
  extra?: string,
): string | undefined {
  const parts = [spec?.systemPrompt?.trim(), extra?.trim()].filter(
    (part): part is string => Boolean(part),
  );
  return parts.length > 0 ? parts.join('\n\n') : undefined;
}

/**
 * Why an agent turned in the page cannot run, or undefined when it can.
 *
 * An agent named by a reference that resolves to nothing would answer with
 * no instructions — bare — which is not the agent that was asked for.
 */
export function inPageAgentRefusal(
  reference: string | undefined,
  spec: Agentspec | undefined,
): string | undefined {
  return reference && !spec
    ? `There is no agent named “${reference}” in this page, so it cannot answer here.`
    : undefined;
}
