/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Which models a chat offers, and which one it opens on.
 *
 * The case behind it: a server listed thirty models with two usable, its
 * default was one of the unusable ones, and the chat opened on Alibaba — the
 * first row — and answered the first message with "Set the ALIBABA_API_KEY
 * environment variable".
 */

import { describe, expect, it } from 'vitest';
import type { ModelConfig } from '../../types/chat';
import {
  agentDecisionsGroup,
  initialModelId,
  isOffered,
  offeredModels,
  readServerCatalogue,
  readServerDecisions,
  usableModels,
  visitorsModels,
} from './modelChoice';

const model = (id: string, isAvailable?: boolean): ModelConfig => ({
  id,
  name: id,
  ...(isAvailable === undefined ? {} : { isAvailable }),
});

const alibaba = model('alibaba:qwen-max', false);
const sonnet45 = model('bedrock:us.anthropic.claude-sonnet-4-5', false);
const sonnet46 = model('bedrock:us.anthropic.claude-sonnet-4-6', true);
const unflagged = model('openai:gpt-4.1');

describe('the models on offer', () => {
  it('are the usable ones, in the order they came', () => {
    expect(usableModels([alibaba, sonnet45, sonnet46, unflagged])).toEqual([
      sonnet46,
      unflagged,
    ]);
  });

  it('are all of them when none is usable, so the reasons stay readable', () => {
    expect(usableModels([alibaba, sonnet45])).toEqual([alibaba, sonnet45]);
  });
});

describe('the model a chat opens on', () => {
  it('is the preferred one when it is offered and usable', () => {
    expect(initialModelId([alibaba, sonnet46], sonnet46.id)).toBe(sonnet46.id);
  });

  it('is never a preferred model that cannot be called', () => {
    // The default named Sonnet 4.5, marked unavailable, and the chat used to
    // open on it regardless.
    expect(initialModelId([alibaba, sonnet45, sonnet46], sonnet45.id)).toBe(
      sonnet46.id,
    );
  });

  it('is the first usable one without a preference', () => {
    expect(initialModelId([alibaba, sonnet46, unflagged])).toBe(sonnet46.id);
  });

  it('is the first there is when none is usable, and none when there is none', () => {
    expect(initialModelId([alibaba, sonnet45])).toBe(alibaba.id);
    expect(initialModelId([])).toBeUndefined();
  });
});

describe('whether a selection may stand', () => {
  it('may when the model is offered and usable, and not otherwise', () => {
    // The chat picked from the browser's catalogue before the server had
    // answered; the server then offered one model, and the guess was not it.
    expect(isOffered([sonnet46], sonnet46.id)).toBe(true);
    expect(isOffered([sonnet46], alibaba.id)).toBe(false);
    expect(isOffered([alibaba, sonnet46], alibaba.id)).toBe(false);
    expect(isOffered([sonnet46], '')).toBe(false);
  });
});

describe("the server's catalogue, read", () => {
  it('turns `available` into the flag the chat reads', () => {
    const offered = readServerCatalogue({
      models: [
        {
          id: 'alibaba:qwen-max',
          name: 'Alibaba Qwen-Max',
          available: false,
          missing_env_vars: ['ALIBABA_API_KEY'],
        },
        {
          id: 'bedrock:us.anthropic.claude-sonnet-4-6',
          name: 'Bedrock Claude Sonnet 4.6',
          available: true,
          missing_env_vars: [],
        },
        {
          id: 'ollama:qwen3',
          available: false,
          reason: 'ollama is not running',
        },
      ],
    });
    expect(offered.map(m => [m.id, m.isAvailable])).toEqual([
      ['alibaba:qwen-max', false],
      ['bedrock:us.anthropic.claude-sonnet-4-6', true],
      ['ollama:qwen3', false],
    ]);
    expect(offered[0].unavailableReason).toBe('Set ALIBABA_API_KEY');
    expect(offered[1].unavailableReason).toBeUndefined();
    expect(offered[2].unavailableReason).toBe('ollama is not running');
    // And the opening pick is the one usable row, whatever came first.
    expect(initialModelId(offered)).toBe(
      'bedrock:us.anthropic.claude-sonnet-4-6',
    );
    expect(usableModels(offered)).toHaveLength(1);
  });

  it('reads nothing from no catalogue', () => {
    expect(readServerCatalogue(null)).toEqual([]);
    expect(readServerCatalogue({})).toEqual([]);
  });
});

describe("the runtime's answer", () => {
  const catalogue = () => [sonnet46, unflagged];

  it('is the list: the agent offers what its inference serves', () => {
    // An agent on Sonnet 4.6 with Qwen as its additional model, which
    // ai-inference does not serve: the menu has Sonnet alone.
    const qwen = {
      ...model('alibaba:qwen-max', false),
      unavailableReason: 'Not served by ai-inference',
    };
    expect(offeredModels([sonnet46, qwen], catalogue)).toEqual([sonnet46]);
  });

  it('adds nothing from the catalogue, even when it is empty', () => {
    expect(offeredModels([], catalogue)).toEqual([]);
  });

  it('is only replaced while there is no answer', () => {
    expect(offeredModels(undefined, catalogue)).toEqual([sonnet46, unflagged]);
  });

  it('reads the agent rows of /configure/models with who decided', () => {
    const offered = readServerCatalogue({
      source: 'ai-inference',
      note: 'ai-inference at https://run1/api/ai-inference/v1 serves bedrock:us.anthropic.claude-sonnet-4-6.',
      models: [
        { id: 'bedrock:us.anthropic.claude-sonnet-4-6', available: true },
        {
          id: 'alibaba:qwen-max',
          available: false,
          reason: 'Not served by ai-inference',
        },
      ],
    });
    expect(offeredModels(offered, catalogue).map(m => m.id)).toEqual([
      'bedrock:us.anthropic.claude-sonnet-4-6',
    ]);
    expect(offered[1].unavailableReason).toBe('Not served by ai-inference');
  });
});

describe('the typed-decision models, read apart', () => {
  // `/configure/models` on a runtime through ai-inference on r1, 2026-10-04.
  const payload = {
    source: 'ai-inference',
    note: 'ai-inference serves Sonnet and Qwen.',
    models: [
      { id: 'bedrock:us.anthropic.claude-sonnet-4-6', available: true },
      { id: 'alibaba:qwen-max', available: true },
    ],
    decision_models: [
      {
        id: 'cloudflare:wrk/typesafe/jev',
        name: 'Jev (Cloudflare Workers AI)',
        available: true,
        reason: null,
      },
    ],
    decisions_note:
      "Answers a decision's typed questions (yes or no, a choice, a score); agents do not chat with it.",
  };

  it('are never among the models a chat picks from', () => {
    const offered = readServerCatalogue(payload);
    expect(offered.map(m => m.id)).not.toContain('cloudflare:wrk/typesafe/jev');
    expect(isOffered(offered, 'cloudflare:wrk/typesafe/jev')).toBe(false);
    expect(initialModelId(offered, 'cloudflare:wrk/typesafe/jev')).toBe(
      'bedrock:us.anthropic.claude-sonnet-4-6',
    );
  });

  it('come with their sentence, and their reason when not usable', () => {
    expect(readServerDecisions(payload)).toEqual({
      models: [
        {
          id: 'cloudflare:wrk/typesafe/jev',
          name: 'Jev (Cloudflare Workers AI)',
          isAvailable: true,
        },
      ],
      note: payload.decisions_note,
    });
    const waiting = readServerDecisions({
      ...payload,
      decision_models: [
        {
          id: 'cloudflare:wrk/typesafe/jev',
          name: 'Jev (Cloudflare Workers AI)',
          available: false,
          reason: 'No ai-inference token',
        },
      ],
    });
    expect(waiting.models[0].isAvailable).toBe(false);
    expect(waiting.models[0].unavailableReason).toBe('No ai-inference token');
  });
});

describe('the Decisions group of an agent’s model menu', () => {
  const jev: ModelConfig = {
    id: 'cloudflare:wrk/typesafe/jev',
    name: 'Jev (Cloudflare Workers AI)',
    isAvailable: true,
  };
  const other: ModelConfig = { id: 'other:decider', name: 'Other' };
  const config = {
    decisionModels: [other, jev],
    decisionsNote: 'Answers a decision’s typed questions.',
  };
  const decides = {
    spec: 'jev:0.0.1',
    name: 'Jev',
    model: 'cloudflare:wrk/typesafe/jev',
    modelName: 'Jev (Cloudflare Workers AI)',
    questions: ['noul' as const],
    maxQuestions: 10,
    maxTextLength: 20000,
  };

  it('is not there for an agent whose spec names no decisions', () => {
    expect(agentDecisionsGroup(config)).toBeUndefined();
    expect(
      agentDecisionsGroup({ ...config, agentDecisions: null }),
    ).toBeUndefined();
  });

  it('lists the model the agent decides with, and names its decisions spec', () => {
    expect(agentDecisionsGroup({ ...config, agentDecisions: decides })).toEqual(
      {
        models: [jev],
        note: 'This agent decides with Jev (jev:0.0.1). Answers a decision’s typed questions.',
      },
    );
  });

  it('names the model all the same when ai-inference did not list it', () => {
    expect(
      agentDecisionsGroup({
        ...config,
        decisionModels: [other],
        agentDecisions: decides,
      })?.models,
    ).toEqual([
      {
        id: 'cloudflare:wrk/typesafe/jev',
        name: 'Jev (Cloudflare Workers AI)',
        builtinTools: [],
        isAvailable: false,
      },
    ]);
  });
});

describe('the models a visitor without an account is offered', () => {
  const offered = [
    model('bedrock:us.anthropic.claude-sonnet-4-6'),
    model('alibaba:qwen-max'),
    model('openrouter:anthropic/claude-opus-5.5'),
  ];

  it('leaves OpenRouter Opus out for somebody signed out', () => {
    expect(visitorsModels(offered, false).map(m => m.id)).toEqual([
      'bedrock:us.anthropic.claude-sonnet-4-6',
      'alibaba:qwen-max',
    ]);
  });

  it('keeps every model for somebody signed in', () => {
    expect(visitorsModels(offered, true)).toEqual(offered);
  });
});
