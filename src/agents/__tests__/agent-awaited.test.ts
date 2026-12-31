/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The chat waits for its agent on a server of the host's own.
 *
 * Making an agent takes seconds: its MCP servers start. A run posted before
 * then reached a server with no such agent and was answered 404, which the
 * page printed as "Not Found". The workspace says the agent is being made,
 * the chat's gate is closed on that sentence until it is there, an agent
 * that could not be made says why and is tried again, and a server that came
 * back is given its agent again.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { buildReactorFromPlugins, configurePlugin } from '@datalayer/reactor';
import { AgentGate, createPromptChannel } from '../core';
import type { AgentWorkspaceContext, SandboxSnapshot } from '../core';
import { AgentsPlugin } from '../plugins/agents';
import {
  agentBeingMade,
  createSwitchableSandboxService,
  ensureServerAgent,
  remakeDelayMs,
} from '../plugins/agents/switchable';

const SERVER = 'http://127.0.0.1:8765';
const AGENT = 'mcp-apps-budget-example-agent-ab12cd';

type Call = { method: string; url: string };

/** A server that has no agent until one is made, and takes its time making it. */
function serverThat(options: { refuses?: () => boolean } = {}) {
  const calls: Call[] = [];
  let there = false;
  let finish: (() => void) | undefined;
  const fetchOf = vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET';
    calls.push({ method, url });
    if (options.refuses?.()) {
      throw new TypeError('Failed to fetch');
    }
    if (method === 'GET' && url.endsWith(`/runtime-agents/${AGENT}`)) {
      return new Response(there ? '{}' : '{"detail":"Agent not found"}', {
        status: there ? 200 : 404,
      });
    }
    if (method === 'POST' && url.endsWith('/runtime-agents')) {
      await new Promise<void>(resolve => {
        finish = resolve;
      });
      there = true;
      return new Response('{}', { status: 200 });
    }
    return new Response('{}', { status: 200 });
  });
  return {
    calls,
    fetchOf,
    made: () => finish?.(),
    forget: () => {
      there = false;
    },
    posts: () => calls.filter(call => call.method === 'POST').length,
  };
}

class FakeSocket {
  static all: FakeSocket[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((event: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;
  constructor(public url: string) {
    FakeSocket.all.push(this);
  }
  close() {}
}

const settle = async () => {
  for (let turn = 0; turn < 10; turn += 1) {
    await Promise.resolve();
  }
};

function serviceOf() {
  return createSwitchableSandboxService({
    serverUrl: SERVER,
    target: 'local',
    blueprint: () => ({ description: 'budget' }),
  });
}

function workspaceWith(sandbox: SandboxSnapshot): AgentWorkspaceContext {
  return {
    serverUrl: SERVER,
    agentId: AGENT,
    sandbox,
    setSandbox: () => {},
    activeViewType: 'chat',
    setActiveViewType: () => {},
    prompts: createPromptChannel(),
    submit: async () => ({ handled: true }),
    viewControls: {},
    setViewControls: () => {},
  };
}

describe('an agent being made on the host’s own server', () => {
  const originalFetch = globalThis.fetch;
  const originalSocket = globalThis.WebSocket;

  beforeEach(() => {
    vi.useFakeTimers();
    FakeSocket.all = [];
    globalThis.WebSocket = FakeSocket as unknown as typeof WebSocket;
  });

  afterEach(() => {
    vi.useRealTimers();
    globalThis.fetch = originalFetch;
    globalThis.WebSocket = originalSocket;
  });

  it('is said in the snapshot until it is there', async () => {
    const server = serverThat();
    globalThis.fetch = server.fetchOf as unknown as typeof fetch;
    const service = serviceOf();

    const disconnect = service.connect(AGENT);
    expect(service.snapshot.value.agentAwaited).toBe(agentBeingMade(SERVER));
    await settle();
    // Still being made: the create request has not answered.
    expect(server.posts()).toBe(1);
    expect(service.snapshot.value.agentAwaited).toBe(agentBeingMade(SERVER));

    server.made();
    await settle();
    expect(service.snapshot.value.agentAwaited).toBeUndefined();
    disconnect();
  });

  it('closes the chat’s gate with that sentence, and opens it after', () => {
    const reactor = buildReactorFromPlugins([
      configurePlugin(AgentsPlugin, { serverUrl: SERVER, target: 'local' }),
    ]);
    reactor.start();

    const waiting = reactor.checkGate(
      AgentGate,
      workspaceWith({
        state: 'starting',
        target: 'local',
        agentAwaited: agentBeingMade(SERVER),
      }),
    );
    expect(waiting.allowed).toBe(false);
    expect(waiting.reason).toBe(agentBeingMade(SERVER));
    expect(waiting.reason).toContain(SERVER);

    const there = reactor.checkGate(
      AgentGate,
      workspaceWith({ state: 'running', target: 'local' }),
    );
    expect(there.allowed).toBe(true);
  });

  it('is made once when asked twice while it is being made', async () => {
    const server = serverThat();
    globalThis.fetch = server.fetchOf as unknown as typeof fetch;

    const first = ensureServerAgent(SERVER, AGENT, {});
    const second = ensureServerAgent(SERVER, AGENT, {});
    await settle();
    expect(server.posts()).toBe(1);
    server.made();
    await Promise.all([first, second]);
    expect(server.posts()).toBe(1);
  });

  it('says why it could not be made, and is tried again', async () => {
    let down = true;
    const server = serverThat({ refuses: () => down });
    globalThis.fetch = server.fetchOf as unknown as typeof fetch;
    const error = vi.spyOn(console, 'error').mockImplementation(() => {});
    const service = serviceOf();

    const disconnect = service.connect(AGENT);
    await settle();
    const said = service.snapshot.value.agentAwaited ?? '';
    expect(said).toContain(`nothing answered there`);
    expect(said).toContain(SERVER);
    expect(service.snapshot.value.state).toBe('error');
    expect(service.snapshot.value.errorReason).toBe(said);

    // The server is started after the page: found without a reload.
    down = false;
    await vi.advanceTimersByTimeAsync(remakeDelayMs(1));
    await settle();
    expect(server.posts()).toBe(1);
    expect(service.snapshot.value.agentAwaited).toBe(agentBeingMade(SERVER));
    server.made();
    await settle();
    expect(service.snapshot.value.agentAwaited).toBeUndefined();
    disconnect();
    error.mockRestore();
  });

  it('is made again when its server came back without it', async () => {
    const server = serverThat();
    globalThis.fetch = server.fetchOf as unknown as typeof fetch;
    const service = serviceOf();

    const disconnect = service.connect(AGENT);
    await settle();
    server.made();
    await settle();
    const socket = FakeSocket.all[FakeSocket.all.length - 1];
    socket.onopen?.();
    expect(server.posts()).toBe(1);

    // The server is restarted: the socket closes, and it holds no agent.
    server.forget();
    socket.onclose?.();
    await vi.advanceTimersByTimeAsync(60000);
    const reopened = FakeSocket.all[FakeSocket.all.length - 1];
    expect(reopened).not.toBe(socket);
    reopened.onopen?.();
    // Closed again while it is made again, with the reason.
    expect(service.snapshot.value.agentAwaited).toBe(agentBeingMade(SERVER));
    await settle();
    expect(server.posts()).toBe(2);
    server.made();
    await settle();
    expect(service.snapshot.value.agentAwaited).toBeUndefined();
    disconnect();
  });

  it('waits longer after each failure, up to half a minute', () => {
    expect(remakeDelayMs(1)).toBe(2000);
    expect(remakeDelayMs(2)).toBe(4000);
    expect(remakeDelayMs(9)).toBe(30000);
  });
});
