/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * MCP Apps in the chat: the host's bridge and its relay.
 *
 * A real app (the MCP Apps SDK's `App`) talks to the host's bridge over a
 * linked transport; the runtime is a recorded `fetch`. What the app asks of
 * its server goes to the runtime with the server the app came from and no
 * other, whatever the app says; what the host does not offer reaches nothing.
 */

import { afterEach, describe, expect, it, vi } from 'vitest';
import { InMemoryTransport } from '@modelcontextprotocol/client';
import { App } from '@modelcontextprotocol/ext-apps';
import {
  appBridgeOf,
  HOST_CAPABILITIES,
  hostContextOf,
  toolResultOf,
} from '../plugins/mcp-apps/bridge';
import {
  APP_MIME_TYPE,
  forgetAppPages,
  opensAsLink,
  pageOf,
  relayOf,
  relayUrlOf,
  type McpAppsRuntime,
} from '../plugins/mcp-apps/relay';
import {
  configureMcpAppsSandbox,
  mcpAppsSandboxUrl,
  NO_SANDBOX,
} from '../plugins/mcp-apps/sandbox';
import { sandboxSrcOf } from '../plugins/mcp-apps/McpAppFrame';
import { appOf, MCP_APP_TYPE, runtimeSourceOf } from '../plugins/mcp-apps';

const PAGE = 'ui://clock/app.html';
const HTML = '<html><body>clock</body></html>';

type Asked = { url: string; body: Record<string, unknown>; token?: string };

/** A runtime that records what it is asked and answers as the relay routes do. */
function runtime(
  overrides: Partial<McpAppsRuntime> = {},
  answer?: (asked: Asked) => Response | undefined,
): { runtime: McpAppsRuntime; asked: Asked[] } {
  const asked: Asked[] = [];
  const fetcher = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const headers = (init?.headers ?? {}) as Record<string, string>;
    const one: Asked = {
      url: String(input),
      body: JSON.parse(String(init?.body ?? '{}')),
      token: headers.Authorization,
    };
    asked.push(one);
    const said = answer?.(one);
    if (said) {
      return said;
    }
    if (one.url.endsWith('/resources/read')) {
      return Response.json({
        contents: [
          {
            uri: one.body.uri,
            mimeType: APP_MIME_TYPE,
            text: HTML,
            _meta: {
              ui: {
                csp: { connectDomains: ['https://api.example'] },
                permissions: { clipboardWrite: {} },
                prefersBorder: true,
              },
            },
          },
        ],
      });
    }
    return Response.json({
      content: [{ type: 'text', text: `called ${String(one.body.name)}` }],
      isError: false,
    });
  }) as typeof fetch;
  return {
    runtime: {
      serverUrl: 'https://runtime.example/',
      agentId: 'desk',
      token: 'person-token',
      fetcher,
      ...overrides,
    },
    asked,
  };
}

/** An app connected to the bridge of `serverId`'s relay. */
async function appOver(
  source: McpAppsRuntime,
  serverId: string,
  actions: {
    say?: (text: string) => boolean;
    openLink?: (url: string) => boolean;
  } = {},
) {
  const said: string[] = [];
  const opened: string[] = [];
  const bridge = appBridgeOf(
    relayOf(source, serverId),
    {
      say:
        actions.say ??
        (text => {
          said.push(text);
          return true;
        }),
      openLink:
        actions.openLink ??
        (url => {
          if (!opensAsLink(url)) {
            return false;
          }
          opened.push(url);
          return true;
        }),
    },
    hostContextOf({ theme: 'dark' }),
  );
  const [hostSide, appSide] = InMemoryTransport.createLinkedPair();
  const app = new App(
    { name: 'clock', version: '1.0.0' },
    {},
    { autoResize: false },
  );
  await bridge.connect(hostSide);
  await app.connect(appSide);
  return { app, bridge, said, opened };
}

afterEach(() => {
  forgetAppPages();
});

describe('the relay', () => {
  it('asks the session when the app is drawn in one, the runtime by its agent otherwise', () => {
    const own = runtime().runtime;
    expect(relayUrlOf(own, 'clock', 'tools/call')).toBe(
      'https://runtime.example/api/v1/mcp/apps/desk/clock/tools/call',
    );
    const inSession = runtime({
      session: {
        agentUid: '01JZ8M3Q4R5S6T7V8W9X0Y1Z2A',
        sessionUid: '01JZ8M3Q4R5S6T7V8W9X0Y1Z2B',
      },
    }).runtime;
    expect(relayUrlOf(inSession, 'clock', 'resources/read')).toBe(
      'https://runtime.example/api/v1/agents/01JZ8M3Q4R5S6T7V8W9X0Y1Z2A/sessions/01JZ8M3Q4R5S6T7V8W9X0Y1Z2B/mcp-apps/clock/resources/read',
    );
    // A server's id is one segment of the address, whatever it holds.
    expect(relayUrlOf(own, '../vault', 'tools/call')).toBe(
      'https://runtime.example/api/v1/mcp/apps/desk/..%2Fvault/tools/call',
    );
  });

  it('reads an app page once for a server and an address', async () => {
    const { runtime: source, asked } = runtime();
    const relay = relayOf(source, 'clock');
    const [first, second] = await Promise.all([
      relay.readPage(PAGE),
      relay.readPage(PAGE),
    ]);
    expect(first).toBe(second);
    expect(first).toEqual({
      html: HTML,
      csp: { connectDomains: ['https://api.example'] },
      permissions: { clipboardWrite: {} },
      prefersBorder: true,
    });
    // Another relay of the same server: the page is the one already read.
    await relayOf(source, 'clock').readPage(PAGE);
    expect(asked).toHaveLength(1);
    // The same address on another server is another page.
    await relayOf(source, 'vault').readPage(PAGE);
    expect(asked.map(one => one.url)).toEqual([
      'https://runtime.example/api/v1/mcp/apps/desk/clock/resources/read',
      'https://runtime.example/api/v1/mcp/apps/desk/vault/resources/read',
    ]);
  });

  it('reads a page for each person and each session: none is given what another read', async () => {
    const answered = (asked: { token?: string; url: string }) =>
      Response.json({
        contents: [
          {
            uri: PAGE,
            mimeType: APP_MIME_TYPE,
            text: `<html>${asked.token} ${asked.url}</html>`,
          },
        ],
      });
    const session = (sessionUid: string) => ({
      agentUid: '01JZ8M3Q4R5S6T7V8W9X0Y1Z2A',
      sessionUid,
    });
    const first = '01JZ8M3Q4R5S6T7V8W9X0Y1Z2B';
    const second = '01JZ8M3Q4R5S6T7V8W9X0Y1Z2C';
    const ada = runtime({ token: 'ada', session: session(first) }, answered);
    const bob = runtime({ token: 'bob', session: session(first) }, answered);
    const adaElsewhere = runtime(
      { token: 'ada', session: session(second) },
      answered,
    );
    const hers = await relayOf(ada.runtime, 'clock').readPage(PAGE);
    const his = await relayOf(bob.runtime, 'clock').readPage(PAGE);
    const elsewhere = await relayOf(adaElsewhere.runtime, 'clock').readPage(
      PAGE,
    );
    // Each asked its own runtime, with its own token, in its own session.
    expect(hers.html).toContain('Bearer ada');
    expect(his.html).toContain('Bearer bob');
    expect(elsewhere.html).toContain(`/sessions/${second}/`);
    expect(ada.asked).toHaveLength(1);
    expect(bob.asked).toHaveLength(1);
    expect(adaElsewhere.asked).toHaveLength(1);
    // Read again by the same person in the same session: the page already read.
    expect(await relayOf(ada.runtime, 'clock').readPage(PAGE)).toBe(hers);
    expect(ada.asked).toHaveLength(1);
    // Forgotten at a sign-out: asked again.
    forgetAppPages();
    await relayOf(ada.runtime, 'clock').readPage(PAGE);
    expect(ada.asked).toHaveLength(2);
  });

  it('asks again for a page that could not be read, and says the refusal', async () => {
    let refuse = true;
    const { runtime: source, asked } = runtime({}, () =>
      refuse
        ? Response.json(
            { detail: 'The agent `desk` has no MCP server `clock`.' },
            { status: 404 },
          )
        : undefined,
    );
    const relay = relayOf(source, 'clock');
    await expect(relay.readPage(PAGE)).rejects.toThrow(
      'The agent `desk` has no MCP server `clock`.',
    );
    refuse = false;
    expect((await relay.readPage(PAGE)).html).toBe(HTML);
    expect(asked).toHaveLength(2);
  });

  it('draws only a page: a ui:// address of the MCP App type', async () => {
    const { runtime: source, asked } = runtime();
    await expect(
      relayOf(source, 'clock').readPage('https://elsewhere.example/app.html'),
    ).rejects.toThrow('no ui:// address');
    expect(asked).toHaveLength(0);
    expect(() =>
      pageOf(PAGE, {
        contents: [{ uri: PAGE, mimeType: 'text/html', text: HTML }],
      }),
    ).toThrow('not an MCP App');
    expect(() => pageOf(PAGE, { contents: [] })).toThrow('not one page');
  });
});

describe('an app and its server', () => {
  it('reaches the server it came from, through the runtime, as the person', async () => {
    const { runtime: source, asked } = runtime({
      session: {
        agentUid: '01JZ8M3Q4R5S6T7V8W9X0Y1Z2A',
        sessionUid: '01JZ8M3Q4R5S6T7V8W9X0Y1Z2B',
      },
    });
    const { app } = await appOver(source, 'clock');
    expect(app.getHostCapabilities()).toEqual(HOST_CAPABILITIES);
    expect(app.getHostContext()?.theme).toBe('dark');
    expect(app.getHostContext()?.displayMode).toBe('inline');

    const called = await app.callServerTool({
      name: 'get_time',
      arguments: { zone: 'Paris' },
    });
    expect(called.content).toEqual([{ type: 'text', text: 'called get_time' }]);
    const read = await app.readServerResource({ uri: 'notes://today' });
    expect(read.contents).toHaveLength(1);

    const base =
      'https://runtime.example/api/v1/agents/01JZ8M3Q4R5S6T7V8W9X0Y1Z2A/sessions/01JZ8M3Q4R5S6T7V8W9X0Y1Z2B/mcp-apps/clock';
    expect(asked).toEqual([
      {
        url: `${base}/tools/call`,
        body: { name: 'get_time', arguments: { zone: 'Paris' } },
        token: 'Bearer person-token',
      },
      {
        url: `${base}/resources/read`,
        body: { uri: 'notes://today' },
        token: 'Bearer person-token',
      },
    ]);
  });

  it('cannot reach another server, whatever it names', async () => {
    const { runtime: source, asked } = runtime();
    const { app } = await appOver(source, 'clock');
    // Naming another server in the tool, the arguments or the request's
    // metadata changes nothing: the relay is the clock's.
    await app.callServerTool({
      name: 'vault__read_secret',
      arguments: { server: 'vault', serverId: 'vault' },
      _meta: { serverId: 'vault', 'io.modelcontextprotocol/server': 'vault' },
    } as never);
    await app.readServerResource({ uri: 'ui://vault/app.html' });
    expect(asked.map(one => one.url)).toEqual([
      'https://runtime.example/api/v1/mcp/apps/desk/clock/tools/call',
      'https://runtime.example/api/v1/mcp/apps/desk/clock/resources/read',
    ]);
    // And nothing of the request but the tool and its arguments is passed on.
    expect(Object.keys(asked[0].body).sort()).toEqual(['arguments', 'name']);
  });

  it('is answered nothing the host does not offer', async () => {
    const { runtime: source, asked } = runtime();
    const { app } = await appOver(source, 'clock');
    await expect(app.listServerResources()).rejects.toThrow();
    await expect(
      app.createSamplingMessage({
        messages: [{ role: 'user', content: { type: 'text', text: 'hi' } }],
        maxTokens: 10,
      }),
    ).rejects.toThrow();
    await expect(
      app.downloadFile({
        contents: [
          { type: 'resource', resource: { uri: 'file:///a.txt', text: 'a' } },
        ],
      }),
    ).rejects.toThrow();
    expect(asked).toHaveLength(0);
  });

  it('is told a refusal of the runtime as a failed request', async () => {
    const { runtime: source } = runtime({}, () =>
      Response.json(
        { detail: 'The tool `wind` of `clock` is not available to apps.' },
        { status: 403 },
      ),
    );
    const { app } = await appOver(source, 'clock');
    await expect(app.callServerTool({ name: 'wind' })).rejects.toThrow(
      'not available to apps',
    );
  });

  it('says a message in the conversation as the person, in words', async () => {
    const { runtime: source, asked } = runtime();
    const { app, said } = await appOver(source, 'clock');
    const sent = await app.sendMessage({
      role: 'user',
      content: [
        { type: 'text', text: 'Set an alarm' },
        { type: 'text', text: 'for noon.' },
      ],
    });
    expect(sent.isError).toBeFalsy();
    expect(said).toEqual(['Set an alarm\n\nfor noon.']);
    // The chat's own send, not a request of the runtime by the app.
    expect(asked).toHaveLength(0);

    const refused = await appOver(source, 'clock', { say: () => false });
    expect(
      (
        await refused.app.sendMessage({
          role: 'user',
          content: [{ type: 'text', text: 'again' }],
        })
      ).isError,
    ).toBe(true);
  });

  it('opens an http(s) address and no other', async () => {
    const { runtime: source } = runtime();
    const { app, opened } = await appOver(source, 'clock');
    expect(
      (await app.openLink({ url: 'https://example.com/docs' })).isError,
    ).toBeFalsy();
    expect((await app.openLink({ url: 'javascript:alert(1)' })).isError).toBe(
      true,
    );
    expect((await app.openLink({ url: 'file:///etc/passwd' })).isError).toBe(
      true,
    );
    expect(opened).toEqual(['https://example.com/docs']);
  });

  it('is sent the input and the result of the call that drew it', async () => {
    const { runtime: source } = runtime();
    const { app, bridge } = await appOver(source, 'clock');
    const input = vi.fn();
    const result = vi.fn();
    app.ontoolinput = input;
    app.ontoolresult = result;
    await bridge.sendToolInput({ arguments: { zone: 'UTC' } });
    await bridge.sendToolResult(
      toolResultOf({
        content: [{ type: 'text', text: 'noon' }],
        structuredContent: { hour: 12 },
      }),
    );
    await vi.waitFor(() => expect(result).toHaveBeenCalled());
    expect(input.mock.calls[0][0]).toEqual({ arguments: { zone: 'UTC' } });
    expect(result.mock.calls[0][0].structuredContent).toEqual({ hour: 12 });
    // A result that is no MCP result is sent as an empty one, never as it is.
    expect(toolResultOf('words')).toEqual({ content: [] });
  });
});

describe('the sandbox', () => {
  it('has no default: a host that named none draws no app', () => {
    expect(() => mcpAppsSandboxUrl()).toThrow(NO_SANDBOX);
  });

  it('is one address, on another origin than the page', () => {
    expect(() => configureMcpAppsSandbox('/sandbox.html')).toThrow('not a URL');
    expect(() => configureMcpAppsSandbox('ftp://apps.example/s.html')).toThrow(
      'not http(s)',
    );
    expect(() =>
      configureMcpAppsSandbox(`${window.location.origin}/sandbox.html`),
    ).toThrow("page's own origin");
    const undo = configureMcpAppsSandbox(
      'https://apps.datalayer.run/sandbox.html',
    );
    expect(mcpAppsSandboxUrl()).toBe('https://apps.datalayer.run/sandbox.html');
    undo();
    expect(() => mcpAppsSandboxUrl()).toThrow(NO_SANDBOX);
  });

  it("is loaded with the page's content security policy in its address", () => {
    const src = new URL(
      sandboxSrcOf('https://apps.datalayer.run/sandbox.html', {
        html: HTML,
        csp: { resourceDomains: ['https://unpkg.com'] },
      }),
    );
    expect(src.origin + src.pathname).toBe(
      'https://apps.datalayer.run/sandbox.html',
    );
    expect(JSON.parse(src.searchParams.get('csp') ?? '')).toEqual({
      resourceDomains: ['https://unpkg.com'],
    });
    expect(
      sandboxSrcOf('https://apps.datalayer.run/sandbox.html', { html: HTML }),
    ).toBe('https://apps.datalayer.run/sandbox.html');
  });
});

describe('the display', () => {
  it('reads as an app when it names a server and a ui:// page', () => {
    const display = {
      type: MCP_APP_TYPE,
      id: 'call-1',
      text: 'noon',
      data: {
        serverId: 'clock',
        resourceUri: PAGE,
        toolName: 'get_time',
        toolInput: { zone: 'UTC' },
        result: { content: [] },
      },
    };
    expect(appOf(display)).toEqual(display.data);
    expect(
      appOf({ ...display, data: { ...display.data, serverId: '' } }),
    ).toBeUndefined();
    expect(
      appOf({
        ...display,
        data: { ...display.data, resourceUri: 'https://x.example/a.html' },
      }),
    ).toBeUndefined();
  });

  it("finds the agent's session when an app is first drawn, once", async () => {
    const calls: string[] = [];
    const fetcher = (async (input: RequestInfo | URL) => {
      calls.push(String(input));
      return Response.json({
        agents: [{ id: 'desk', agent_uid: '01JZ8M3Q4R5S6T7V8W9X0Y1Z2A' }],
      });
    }) as typeof fetch;
    const source = runtimeSourceOf(
      {
        serverUrl: 'https://runtime.example',
        agentId: 'desk',
        sessionUid: '01JZ8M3Q4R5S6T7V8W9X0Y1Z2B',
        token: 't',
      },
      fetcher,
    );
    expect(calls).toHaveLength(0);
    const [first, second] = await Promise.all([
      (source as () => Promise<McpAppsRuntime>)(),
      (source as () => Promise<McpAppsRuntime>)(),
    ]);
    expect(first).toBe(second);
    expect(calls).toHaveLength(1);
    // Without a session, nothing is asked: the runtime's own routes.
    const own = runtimeSourceOf(
      { serverUrl: 'https://runtime.example', agentId: 'desk' },
      fetcher,
    );
    expect((await (own as () => Promise<McpAppsRuntime>)()).session).toBe(
      undefined,
    );
    expect(calls).toHaveLength(1);
  });

  it('asks the runtime again after it could not be asked, and never gives up the session for that', async () => {
    const answers: (() => Response)[] = [
      () => new Response('', { status: 503 }),
      () => {
        throw new TypeError('Failed to fetch');
      },
      () => Response.json({ agents: [] }),
      () =>
        Response.json({
          agents: [{ id: 'desk', agent_uid: '01JZ8M3Q4R5S6T7V8W9X0Y1Z2A' }],
        }),
    ];
    let calls = 0;
    const fetcher = (async () => answers[calls++]()) as typeof fetch;
    const source = runtimeSourceOf(
      {
        serverUrl: 'https://runtime.example',
        agentId: 'desk',
        sessionUid: '01JZ8M3Q4R5S6T7V8W9X0Y1Z2B',
        token: 't',
      },
      fetcher,
    ) as () => Promise<McpAppsRuntime>;
    // An answer that is none, a network that is away, an agent not listed
    // yet: each is said, and none is read as an agent without sessions.
    await expect(source()).rejects.toThrow('did not list its agents (503)');
    await expect(source()).rejects.toThrow('Failed to fetch');
    await expect(source()).rejects.toThrow('lists no agent desk');
    const found = await source();
    expect(found.session).toEqual({
      agentUid: '01JZ8M3Q4R5S6T7V8W9X0Y1Z2A',
      sessionUid: '01JZ8M3Q4R5S6T7V8W9X0Y1Z2B',
    });
    // Found: kept, and the runtime is asked no more.
    expect(await source()).toBe(found);
    expect(calls).toBe(4);
  });

  it('asks the runtime’s own routes for an agent listed without a ULID: it keeps no sessions', async () => {
    let calls = 0;
    const fetcher = (async () => {
      calls += 1;
      return Response.json({ agents: [{ id: 'desk' }] });
    }) as typeof fetch;
    const source = runtimeSourceOf(
      {
        serverUrl: 'https://runtime.example',
        agentId: 'desk',
        sessionUid: 'thread-1',
        token: 't',
      },
      fetcher,
    ) as () => Promise<McpAppsRuntime>;
    expect((await source()).session).toBeUndefined();
    expect((await source()).session).toBeUndefined();
    expect(calls).toBe(1);
  });
});
