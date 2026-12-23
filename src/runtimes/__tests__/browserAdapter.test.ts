/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The browser harness, seen through the protocol interface.
 *
 * A chat component subscribes to an adapter and renders what it emits. That is
 * the whole contract, and it is what lets `<ChatFloating>` show an agent whose
 * loop runs in the page without knowing that it does — so the events have to
 * be the ones the other adapters emit, in the same shapes.
 *
 * The model is a stub here. What is under test is the translation from the
 * SDK's stream to protocol events, not the SDK.
 */

import { describe, expect, it, vi } from 'vitest';
import { simulateReadableStream } from 'ai';
import { MockLanguageModelV4 } from 'ai/test';

import {
  BrowserAgentAdapter,
  OUTPUT_LIMIT_REACHED,
} from '../../protocols/BrowserAgentAdapter';
import { conversationEventsOf } from '../../portable/adapterEvents';
import { emptyConversation } from '../../portable/conversation';
import { DEFAULT_BROWSER_MODEL } from '../browser/model';
import { getModel } from '../../specs/models';
import type { ChatMessage } from '../../types/messages';
import type { FrontendToolDefinition } from '../../types/tools';

/** A user message, as the chat would hand one over. */
function userMessage(content: string): ChatMessage {
  return {
    id: 'user-1',
    role: 'user',
    content,
    createdAt: new Date(0),
  };
}

/**
 * A model that replays a fixed stream, a different one per step.
 *
 * Per step, because the loop calls the model again after a tool runs: a stub
 * that replayed one tool call every time would be asked for it twenty-four
 * times and stop only at the step ceiling.
 */
function modelStreaming(...steps: unknown[][]) {
  let step = 0;
  return new MockLanguageModelV4({
    doStream: async () => {
      const chunks = steps[Math.min(step, steps.length - 1)];
      step += 1;
      return { stream: simulateReadableStream({ chunks: chunks as never[] }) };
    },
  });
}

/**
 * The provider-level finish: its usage nested rather than flat, and its
 * reason unified and raw. A plain string reason reads as no reason at all,
 * which the SDK treats as unsafe and so executes no tool after it.
 */
const FINISH = {
  type: 'finish',
  finishReason: { unified: 'stop', raw: 'stop' },
  usage: {
    inputTokens: { total: 7, noCache: 7, cacheRead: 0, cacheWrite: 0 },
    outputTokens: { total: 3 },
    totalTokens: 10,
  },
};

/** Run one turn and collect everything the adapter emitted. */
async function turn(
  model: ReturnType<typeof modelStreaming>,
  frontendTools: FrontendToolDefinition[] = [],
  message = 'compact it',
) {
  const adapter = new BrowserAgentAdapter({
    protocol: 'browser-vercel-ai',
    baseUrl: '',
    languageModel: model,
    instructions: 'You shorten notebooks.',
    frontendTools,
  });
  const events: any[] = [];
  adapter.subscribe(event => events.push(event));
  await adapter.connect();
  await adapter.sendMessage(userMessage(message), {
    messages: [userMessage(message)],
  });
  return events;
}

describe('the browser adapter as a protocol adapter', () => {
  it('reports connected without dialling anything', async () => {
    const adapter = new BrowserAgentAdapter({
      protocol: 'browser-vercel-ai',
      baseUrl: '',
      languageModel: modelStreaming([FINISH]),
    });
    const events: any[] = [];
    adapter.subscribe(event => events.push(event));
    await adapter.connect();

    expect(adapter.connectionState).toBe('connected');
    expect(events.map(event => event.type)).toEqual(['connected']);
  });

  it('streams text as a growing assistant message under one id', async () => {
    // The accumulate-and-re-emit shape the other adapters use: the chat
    // replaces the message rather than appending deltas to it.
    const events = await turn(
      modelStreaming([
        { type: 'text-start', id: 't' },
        { type: 'text-delta', id: 't', delta: 'Down ' },
        { type: 'text-delta', id: 't', delta: 'to 18 cells.' },
        { type: 'text-end', id: 't' },
        FINISH,
      ]),
    );

    const messages = events.filter(event => event.type === 'message');
    expect(messages.map(event => event.message.content)).toEqual([
      'Down ',
      'Down to 18 cells.',
    ]);
    expect(new Set(messages.map(event => event.message.id)).size).toBe(1);
  });

  it('does not offer the model the tools a run is sent without', async () => {
    const offered: string[][] = [];
    const model = new MockLanguageModelV4({
      doStream: async options => {
        offered.push((options.tools ?? []).map(each => each.name));
        return {
          stream: simulateReadableStream({ chunks: [FINISH] as never[] }),
        };
      },
    });
    const adapter = new BrowserAgentAdapter({
      protocol: 'browser-vercel-ai',
      baseUrl: '',
      languageModel: model,
      frontendTools: ['read_file', 'write_file'].map(name => ({
        name,
        description: name,
        parameters: { type: 'object', properties: {} },
        handler: async () => 'done',
      })),
    });
    await adapter.connect();
    await adapter.sendMessage(userMessage('one'), {
      messages: [userMessage('one')],
      withoutTools: ['write_file'],
    });
    // For that run only: the set is the agent's, whole, for the next.
    await adapter.sendMessage(userMessage('two'), {
      messages: [userMessage('two')],
    });
    expect(offered).toEqual([['read_file'], ['read_file', 'write_file']]);
  });

  it('finishes with a done event carrying the usage', async () => {
    const events = await turn(modelStreaming([FINISH]));
    const done = events.find(event => event.type === 'done');
    expect(done).toBeDefined();
    expect(done.usage).toEqual({
      promptTokens: 7,
      completionTokens: 3,
      totalTokens: 10,
    });
  });

  it('runs a frontend tool in the page and reports the call and its result', async () => {
    // The claim the whole harness rests on: the notebook tools work here, and
    // the chat sees the same tool-call / tool-result pair it would from a
    // runtime.
    const handler = vi.fn(async () => ({ cells: 31 }));
    const tools: FrontendToolDefinition[] = [
      {
        name: 'readAllCells',
        description: 'Read the notebook.',
        parameters: { type: 'object', properties: {} },
        handler,
      },
    ];

    const events = await turn(
      modelStreaming(
        [
          {
            type: 'tool-call',
            toolCallId: 'call-1',
            toolName: 'readAllCells',
            input: '{}',
          },
          {
            ...FINISH,
            finishReason: { unified: 'tool-calls', raw: 'tool_calls' },
          },
        ],
        // The step after the tool ran: the model says what it found and stops.
        [
          { type: 'text-start', id: 't' },
          { type: 'text-delta', id: 't', delta: '31 cells.' },
          { type: 'text-end', id: 't' },
          FINISH,
        ],
      ),
      tools,
    );

    expect(handler).toHaveBeenCalledOnce();

    const call = events.find(event => event.type === 'tool-call');
    expect(call.toolCall).toMatchObject({
      toolCallId: 'call-1',
      toolName: 'readAllCells',
      // Terminal, unlike AG-UI's streamed arguments — the chat must not wait
      // for more before rendering it.
      argsComplete: true,
    });

    const result = events.find(event => event.type === 'tool-result');
    expect(result.toolResult).toMatchObject({
      toolCallId: 'call-1',
      success: true,
      result: { cells: 31 },
    });
  });

  it('shows a tool call cut at the output limit as failed, and says the limit was reached', async () => {
    // What a whole deck in one call did under a 4096-token cap: the arguments
    // stop mid-JSON, the SDK hands them over as raw text, and the chat's
    // protocol refused the event ("arguments are not an object").
    const handler = vi.fn(async () => ({ ok: true }));
    const tools: FrontendToolDefinition[] = [
      {
        name: 'writeDeck',
        description: 'Write the deck.',
        parameters: {
          type: 'object',
          properties: { yaml: { type: 'string' } },
          required: ['yaml'],
        },
        handler,
      },
    ];

    const events = await turn(
      modelStreaming([
        {
          type: 'tool-call',
          toolCallId: 'call-cut',
          toolName: 'writeDeck',
          input: '{"yaml": "slides:\\n  - title: Functional an',
        },
        { ...FINISH, finishReason: { unified: 'length', raw: 'max_tokens' } },
      ]),
      tools,
    );

    expect(handler).not.toHaveBeenCalled();

    const call = events.find(event => event.type === 'tool-call');
    expect(call.toolCall).toMatchObject({
      toolCallId: 'call-cut',
      toolName: 'writeDeck',
      args: {},
      argsComplete: true,
    });
    // Every event the chat is handed reads under the conversation protocol.
    const state = emptyConversation();
    for (const event of events) {
      expect(() => conversationEventsOf(event, state)).not.toThrow();
    }

    const result = events.find(event => event.type === 'tool-result');
    expect(result.toolResult).toMatchObject({
      toolCallId: 'call-cut',
      success: false,
    });
    expect(result.toolResult.error).toBeTruthy();

    const errors = events.filter(event => event.type === 'error');
    expect(errors.map(event => event.error.message)).toContain(
      OUTPUT_LIMIT_REACHED,
    );
  });

  it('keeps what the model says after a tool call in its own message', async () => {
    /*
     * A tool-using turn is several text blocks: what the model is about to do,
     * the tool, then what it found. The chat keys on the message id — the same
     * id replaces in place, a new one appends — so carrying one id across the
     * whole turn folded the second half back into the first sentence and
     * pushed the tool cards to the end of the conversation.
     */
    const events = await turn(
      modelStreaming(
        [
          { type: 'text-start', id: 'a' },
          { type: 'text-delta', id: 'a', delta: 'Let me look.' },
          { type: 'text-end', id: 'a' },
          {
            type: 'tool-call',
            toolCallId: 'call-1',
            toolName: 'readAllCells',
            input: '{}',
          },
          {
            ...FINISH,
            finishReason: { unified: 'tool-calls', raw: 'tool_calls' },
          },
        ],
        [
          { type: 'text-start', id: 'b' },
          { type: 'text-delta', id: 'b', delta: 'There are 31 cells.' },
          { type: 'text-end', id: 'b' },
          FINISH,
        ],
      ),
      [
        {
          name: 'readAllCells',
          description: 'Read the notebook.',
          parameters: { type: 'object', properties: {} },
          handler: async () => ({ cells: 31 }),
        },
      ],
    );

    const messages = events.filter(event => event.type === 'message');
    const ids = [...new Set(messages.map(event => event.message.id))];
    expect(ids).toHaveLength(2);

    // Each block holds only its own text — the second does not carry the first.
    const byId = new Map<string, string>();
    for (const event of messages) {
      byId.set(event.message.id, event.message.content);
    }
    expect([...byId.values()]).toEqual(['Let me look.', 'There are 31 cells.']);

    // And the tool call sits between them, which is what puts its card there.
    const order = events
      .filter(event =>
        ['message', 'tool-call', 'tool-result'].includes(event.type),
      )
      .map(event =>
        event.type === 'message' ? `message:${event.message.id}` : event.type,
      );
    expect(order.indexOf('tool-call')).toBeGreaterThan(
      order.indexOf(`message:${ids[0]}`),
    );
    expect(order.indexOf(`message:${ids[1]}`)).toBeGreaterThan(
      order.indexOf('tool-call'),
    );
  });

  it('gives each turn its own message ids, whatever the provider reuses', async () => {
    /*
     * `text-start` carries a block id unique only *within* a response —
     * commonly "0". Passing it through as the chat's message id meant the
     * second turn replaced the first turn's message instead of appending, so
     * the answer appeared above the question that prompted it.
     */
    const adapter = new BrowserAgentAdapter({
      protocol: 'browser-vercel-ai',
      baseUrl: '',
      languageModel: modelStreaming([
        // The same block id every time, as a provider is entitled to send.
        { type: 'text-start', id: '0' },
        { type: 'text-delta', id: '0', delta: 'An answer.' },
        { type: 'text-end', id: '0' },
        FINISH,
      ]),
    });
    const events: any[] = [];
    adapter.subscribe(event => events.push(event));

    await adapter.sendMessage(userMessage('first'), {
      messages: [userMessage('first')],
    });
    await adapter.sendMessage(userMessage('second'), {
      messages: [userMessage('second')],
    });

    const ids = new Set(
      events
        .filter(event => event.type === 'message')
        .map(event => event.message.id),
    );
    expect(ids.size).toBe(2);
    expect(ids.has('0')).toBe(false);
  });

  it('does not ask to be sent a tool result — the tool already ran', async () => {
    // `sendToolResult` exists because the interface has it. A host that calls
    // it must not break, and must not cause a second execution.
    const adapter = new BrowserAgentAdapter({
      protocol: 'browser-vercel-ai',
      baseUrl: '',
      languageModel: modelStreaming([FINISH]),
    });
    await expect(adapter.sendToolResult()).resolves.toBeUndefined();
  });

  it('names the host when the inference service cannot be reached', async () => {
    /*
     * The failure a browser agent is most likely to hit, and the one the SDK
     * describes worst: a wrong host fails CORS preflight and surfaces as
     * `TypeError: Failed to fetch` from several libraries deep, naming
     * nothing. The service runs with the control plane; pointed at the
     * runtimes plane it 404s the route before CORS is even considered.
     */
    const adapter = new BrowserAgentAdapter({
      protocol: 'browser-vercel-ai',
      baseUrl: '',
      inference: {
        inferenceUrl: 'https://wrong-host.example',
        token: 'tok',
        fetch: async () => {
          throw new TypeError('Failed to fetch');
        },
      },
      model: 'bedrock:us.anthropic.claude-sonnet-4-6',
    });
    const events: any[] = [];
    adapter.subscribe(event => events.push(event));
    await adapter.sendMessage(userMessage('hello'), { messages: [] });

    const error = events.find(event => event.type === 'error');
    expect(error.error.message).toContain(
      'https://wrong-host.example/api/ai-inference/v1',
    );
    expect(error.error.message).toMatch(/control plane/);
  });

  it('asks for the model’s own output limit, so a long tool call is not cut at the default', async () => {
    const asked: Array<Record<string, unknown>> = [];
    const adapter = new BrowserAgentAdapter({
      protocol: 'browser-vercel-ai',
      baseUrl: '',
      inference: {
        inferenceUrl: 'https://inference.example',
        token: 'tok',
        fetch: async (_input, init) => {
          asked.push(JSON.parse(String(init?.body)));
          throw new TypeError('Failed to fetch');
        },
      },
    });
    adapter.subscribe(() => undefined);
    // The catalogue's model, then one it does not hold.
    await adapter.sendMessage(userMessage('hello'), { messages: [] });
    await adapter.sendMessage(userMessage('hello'), {
      messages: [],
      model: 'bedrock:not-in-the-catalogue',
    });

    const limit = getModel(DEFAULT_BROWSER_MODEL)?.tokensLimit;
    expect(limit).toBeGreaterThan(4096);
    const limitOf = (body: Record<string, unknown>) =>
      body.max_completion_tokens ?? body.max_tokens;
    expect(limitOf(asked[0])).toBe(limit);
    expect(limitOf(asked[1])).toBeUndefined();
  });

  it('asks the inference service for the model the chat picked', async () => {
    /*
     * The chat's model menu sends its choice with every message, as it does
     * to a server-side harness. In the page that choice has to reach the
     * request to the inference service, over the model the agent was built
     * with — and fall back to that one when the chat names none.
     */
    const asked: string[] = [];
    const adapter = new BrowserAgentAdapter({
      protocol: 'browser-vercel-ai',
      baseUrl: '',
      inference: {
        inferenceUrl: 'https://inference.example',
        token: 'tok',
        fetch: async (_input, init) => {
          asked.push(JSON.parse(String(init?.body)).model);
          throw new TypeError('Failed to fetch');
        },
      },
      model: 'bedrock:built-with',
    });
    adapter.subscribe(() => undefined);
    await adapter.sendMessage(userMessage('hello'), {
      messages: [],
      model: 'bedrock:picked-in-the-chat',
    });
    await adapter.sendMessage(userMessage('hello'), { messages: [] });

    expect(asked).toEqual(['bedrock:picked-in-the-chat', 'bedrock:built-with']);
  });

  it('says what went wrong instead of throwing at the chat', async () => {
    const adapter = new BrowserAgentAdapter({
      protocol: 'browser-vercel-ai',
      baseUrl: '',
      // Neither a model nor an inference endpoint: a misconfiguration a host
      // should see in the chat, not as an unhandled rejection.
    });
    const events: any[] = [];
    adapter.subscribe(event => events.push(event));
    await adapter.sendMessage(userMessage('hello'), { messages: [] });

    const error = events.find(event => event.type === 'error');
    expect(error.error.message).toMatch(/inference/i);
    // And the chat is told the turn is over, so it stops showing a spinner.
    expect(events.some(event => event.type === 'done')).toBe(true);
  });
});

describe('stopping a run in flight', () => {
  it('cuts the model call when the chat says stop, and stays connected', async () => {
    // A model that streams nothing and never finishes — until the run is
    // aborted, when it fails the way a cancelled fetch does.
    const model = new MockLanguageModelV4({
      doStream: async ({ abortSignal }) => ({
        stream: new ReadableStream({
          start(controller) {
            abortSignal?.addEventListener('abort', () =>
              controller.error(new DOMException('aborted', 'AbortError')),
            );
          },
        }),
      }),
    });
    const adapter = new BrowserAgentAdapter({
      protocol: 'browser-vercel-ai',
      baseUrl: '',
      languageModel: model,
    });
    const events: any[] = [];
    adapter.subscribe(event => events.push(event));
    await adapter.connect();
    const run = adapter.sendMessage(userMessage('go'), {
      messages: [userMessage('go')],
    });
    // Let the run reach the model before stopping it.
    await new Promise(resolve => setTimeout(resolve, 20));
    expect(typeof adapter.stopGeneration).toBe('function');
    adapter.stopGeneration();
    await run;
    // Stopped is not failed: no error is reported, and the adapter is still
    // connected for the next message.
    expect(events.some(event => event.type === 'error')).toBe(false);
    expect(adapter.connectionState).toBe('connected');
  });
});

describe('an agent’s modes, in the page', () => {
  /** The system prompt and model each request to the inference service asked for. */
  function recording(
    modeEffect?: (chosen: Record<string, string>, profile?: string) => any,
  ) {
    const asked: Array<{ model: string; system?: string }> = [];
    const adapter = new BrowserAgentAdapter({
      protocol: 'browser-vercel-ai',
      baseUrl: '',
      instructions: 'You keep the desk.',
      inference: {
        inferenceUrl: 'https://inference.example',
        token: 'tok',
        fetch: async (_input, init) => {
          const body = JSON.parse(String(init?.body));
          asked.push({
            model: body.model,
            system: body.messages.find((m: any) => m.role === 'system')
              ?.content,
          });
          throw new TypeError('Failed to fetch');
        },
      },
      model: 'bedrock:built-with',
      ...(modeEffect ? { modeEffect } : {}),
    });
    const events: any[] = [];
    adapter.subscribe(event => events.push(event));
    return { adapter, asked, events };
  }

  const DEPTH = (chosen: Record<string, string>) =>
    chosen.depth === 'quick'
      ? { instructions: 'Two sentences.', model: 'bedrock:quick-one' }
      : { instructions: 'Cite what you read.' };

  it('tells a run its options’ instructions and runs the model one names, for that run only', async () => {
    const { adapter, asked } = recording(DEPTH);
    await adapter.sendMessage(userMessage('hello'), {
      messages: [],
      model: 'bedrock:picked-in-the-chat',
      forwardedProps: { agent: { modes: { depth: 'quick' } } },
    });
    await adapter.sendMessage(userMessage('hello'), {
      messages: [],
      forwardedProps: { agent: { modes: { depth: 'thorough' } } },
    });
    await adapter.sendMessage(userMessage('hello'), { messages: [] });

    expect(asked).toEqual([
      {
        model: 'bedrock:quick-one',
        system: 'You keep the desk.\n\nTwo sentences.',
      },
      {
        model: 'bedrock:built-with',
        system: 'You keep the desk.\n\nCite what you read.',
      },
      { model: 'bedrock:built-with', system: 'You keep the desk.' },
    ]);
  });

  it('tells a run the profile its conversation is with', async () => {
    const { adapter, asked } = recording((chosen, profile) =>
      profile === 'sales'
        ? { instructions: 'Talk plans.', model: 'bedrock:sales-one' }
        : { instructions: `In ${profile ?? 'none'}.` },
    );
    await adapter.sendMessage(userMessage('hello'), {
      messages: [],
      forwardedProps: { agent: { profile: 'sales' } },
    });
    await adapter.sendMessage(userMessage('hello'), {
      messages: [],
      forwardedProps: { agent: { profile: 'support', modes: {} } },
    });
    expect(asked).toEqual([
      {
        model: 'bedrock:sales-one',
        system: 'You keep the desk.\n\nTalk plans.',
      },
      {
        model: 'bedrock:built-with',
        system: 'You keep the desk.\n\nIn support.',
      },
    ]);
  });

  it('refuses modes it does not have, rather than running without them', async () => {
    const { adapter, asked, events } = recording();
    await adapter.sendMessage(userMessage('hello'), {
      messages: [],
      forwardedProps: { agent: { modes: { depth: 'quick' } } },
    });
    expect(asked).toEqual([]);
    expect(events.find(event => event.type === 'error').error.message).toBe(
      'This agent has no modes or profiles: what was chosen in the composer cannot be applied to it.',
    );
    expect(events.some(event => event.type === 'done')).toBe(true);
  });

  it('says why an option the agent does not have is refused', async () => {
    const { adapter, asked, events } = recording(() => {
      throw new Error('The mode Depth has no option “deep”.');
    });
    await adapter.sendMessage(userMessage('hello'), {
      messages: [],
      forwardedProps: { agent: { modes: { depth: 'deep' } } },
    });
    expect(asked).toEqual([]);
    expect(events.find(event => event.type === 'error').error.message).toBe(
      'The mode Depth has no option “deep”.',
    );
  });

  it('refuses a mode’s model when the host chose the model itself', async () => {
    const adapter = new BrowserAgentAdapter({
      protocol: 'browser-vercel-ai',
      baseUrl: '',
      languageModel: modelStreaming([FINISH]),
      modeEffect: DEPTH,
    });
    const events: any[] = [];
    adapter.subscribe(event => events.push(event));
    await adapter.sendMessage(userMessage('hello'), {
      messages: [],
      forwardedProps: { agent: { modes: { depth: 'quick' } } },
    });
    expect(events.find(event => event.type === 'error').error.message).toBe(
      "The mode or profile chosen runs on bedrock:quick-one, and this agent's model is its host's own: it cannot run on another.",
    );
    // Its instructions alone are told, on the host's model.
    const told: any[] = [];
    adapter.subscribe(event => told.push(event));
    await adapter.sendMessage(userMessage('hello'), {
      messages: [],
      forwardedProps: { agent: { modes: { depth: 'thorough' } } },
    });
    expect(told.some(event => event.type === 'error')).toBe(false);
  });
});
