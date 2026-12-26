/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The agent an agent runs, turned in the page: its
 * agent's spec — a Cog's through the Cogs catalogue — and the agent's
 * own instructions on top, as a runtime builds it; an agent that resolves to
 * nothing is refused rather than run bare.
 */

import { describe, expect, it } from 'vitest';
import { AgentBlueprint } from '../core';
import { AGENT_CATALOGUE } from '../../specs/agentCatalogue';
import { defineAgentPlugin } from '../agents/AgentRenderer';
import {
  agentInstructions,
  inPageAgentRefusal,
  resolveAgentspec,
} from '../agents/agent';
import {
  browserSandboxNote,
  runsCodeInSandbox,
} from '../agents/browserSandbox';

const blueprintOf = (plugin: ReturnType<typeof defineAgentPlugin>) =>
  (plugin.contributes ?? []).find(
    (item: { point?: unknown }) => item.point === AgentBlueprint,
  ) as unknown as {
    value: { specId: string; instructions?: string; model?: string };
  };

/**
 * What follows the agent's instructions when its agent computes in
 * the page's sandbox: where its code runs and its documents are.
 */
const sandboxNote = (app: (typeof AGENT_CATALOGUE)[string]) =>
  runsCodeInSandbox(app) ? `\n\n${browserSandboxNote(app)}` : '';

/** What the page tells an agent's base agent, as ChatView builds it. */
const inPage = (app: (typeof AGENT_CATALOGUE)[string]) => {
  const blueprint = blueprintOf(defineAgentPlugin(app)).value;
  const spec = resolveAgentspec(blueprint.specId);
  return {
    spec,
    instructions: agentInstructions(spec, blueprint.instructions),
    model: blueprint.model ?? spec?.model,
    refusal: inPageAgentRefusal(blueprint.specId, spec),
  };
};

describe('an agent’s base agent in the page', () => {
  it('runs on the agent’s model when it names one', () => {
    const research = AGENT_CATALOGUE['web-investigator'];
    const app = {
      ...research,
      model: 'openai:gpt-4.1',
      systemPromptAppend: 'Answer in French.',
    };
    const { model, instructions } = inPage(app);
    expect(model).toBe('openai:gpt-4.1');
    expect(instructions?.endsWith(`Answer in French.${sandboxNote(app)}`)).toBe(
      true,
    );
  });

  it('refuses an agent that resolves to nothing, in a sentence', () => {
    const research = AGENT_CATALOGUE['web-investigator'];
    const { spec, instructions, refusal } = inPage({
      ...research,
      id: 'my-desk',
      extends: 'no-such-agent:0.0.1',
    });
    expect(spec).toBeUndefined();
    expect(instructions).toBeUndefined();
    expect(refusal).toBe(
      'There is no agent named “no-such-agent” in this page, so it cannot answer here.',
    );
  });
});
