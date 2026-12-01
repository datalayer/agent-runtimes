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
import { getCog } from '../../specs/cogs';
import { getAgentspecs } from '../../specs/agents';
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
  it('resolves a Cog through the Cogs catalogue, which the agentspecs do not hold', () => {
    expect(getAgentspecs('cog-crawler')).toBeUndefined();
    expect(resolveAgentspec('cog-crawler:0.0.1')).toBe(
      getCog('cog-crawler')?.spec,
    );
  });

  it('gives a Cog-agent agent the Cog’s instructions, Frames and model', () => {
    const research = AGENT_CATALOGUE['web-research'];
    expect(research.agent.startsWith('cog-crawler')).toBe(true);
    const cog = getCog('cog-crawler')!.spec;
    const { instructions, model, refusal } = inPage(research);
    expect(refusal).toBeUndefined();
    expect(instructions).toContain(cog.systemPrompt!.trim());
    expect(instructions).toContain('You work under these Frames.');
    expect(model).toBe(cog.model);
  });

  it('tells the agent the agent’s own instructions after its agent’s, as a runtime does', () => {
    const interview = AGENT_CATALOGUE['customer-interview'];
    expect(interview.instructions.trim()).not.toBe('');
    const cog = getCog('cog-customer-interviewer')!.spec;
    const { instructions } = inPage(interview);
    expect(instructions).toBe(
      `${cog.systemPrompt!.trim()}\n\n${interview.instructions.trim()}${sandboxNote(interview)}`,
    );
  });

  it('runs on the agent’s model when it names one', () => {
    const research = AGENT_CATALOGUE['web-research'];
    const app = {
      ...research,
      model: 'openai:gpt-4.1',
      instructions: 'Answer in French.',
    };
    const { model, instructions } = inPage(app);
    expect(model).toBe('openai:gpt-4.1');
    expect(instructions?.endsWith(`Answer in French.${sandboxNote(app)}`)).toBe(
      true,
    );
  });

  it('refuses an agent that resolves to nothing, in a sentence', () => {
    const research = AGENT_CATALOGUE['web-research'];
    const { spec, instructions, refusal } = inPage({
      ...research,
      agent: 'no-such-agent:0.0.1',
    });
    expect(spec).toBeUndefined();
    expect(instructions).toBeUndefined();
    expect(refusal).toBe(
      'There is no agent or Cog named “no-such-agent” in this page, so it cannot answer here.',
    );
  });
});
