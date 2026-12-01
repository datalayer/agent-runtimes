/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * An agent as an appearance on stage plays it (the user, 7 November
 * 2026): its spec with what a Battle's contestant or a scene's cast member
 * overrides — the model, the instructions, the skills, the context — each
 * whole when said, the rest the agent's own. The instructions are told
 * after its system prompt. Pure.
 *
 * @module specs/agentOverrides
 */

import type { AgentOverridesSpec, AgentSpec } from '../types/agentspecs';

/** Whether anything is overridden. */
export const hasOverrides = (
  overrides: AgentOverridesSpec | undefined,
): overrides is AgentOverridesSpec =>
  Boolean(
    overrides &&
    (overrides.model ||
      overrides.instructions ||
      overrides.skills?.length ||
      overrides.context?.length),
  );

/** The agent with its overrides applied; the same object when nothing is overridden. */
export function withAgentOverrides(
  agent: AgentSpec,
  overrides: AgentOverridesSpec | undefined,
): AgentSpec {
  if (!hasOverrides(overrides)) {
    return agent;
  }
  return {
    ...agent,
    ...(overrides.model ? { model: overrides.model } : {}),
    ...(overrides.instructions
      ? {
          systemPrompt: [agent.systemPrompt, overrides.instructions]
            .filter(Boolean)
            .join('\n\n'),
        }
      : {}),
    ...(overrides.skills?.length ? { skills: [...overrides.skills] } : {}),
    ...(overrides.context?.length ? { context: [...overrides.context] } : {}),
  };
}

/** What is overridden, said: `model alibaba:qwen-max · instructions`; empty for nothing. */
export function overridesWords(
  overrides: AgentOverridesSpec | undefined,
): string {
  if (!hasOverrides(overrides)) {
    return '';
  }
  return [
    overrides.model ? `model ${overrides.model}` : '',
    overrides.instructions ? 'instructions' : '',
    overrides.skills?.length ? `skills ${overrides.skills.join(', ')}` : '',
    overrides.context?.length ? `context ${overrides.context.join(', ')}` : '',
  ]
    .filter(Boolean)
    .join(' · ');
}
