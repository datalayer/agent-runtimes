/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Two chats on one page, each with its MCP Apps plugin: an app drawn in one
 * asks that one's runtime and says in that one's conversation, never the
 * other's. And a frame whose sandbox or whose app never answers draws the
 * tool's result instead, with the reason.
 */

import React, { type ComponentType } from 'react';
import { act, cleanup, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { agentPlugins } from '../presets';
import {
  createMcpAppsPlugin,
  MCP_APP_TYPE,
  MCP_APPS_PLUGIN_NAME,
  McpAppsPlugin,
} from '../plugins/mcp-apps';
import type { McpAppFrameProps } from '../plugins/mcp-apps/McpAppFrame';
import { McpAppFrame as RealFrame } from '../plugins/mcp-apps/McpAppFrame';
import { forgetAppPages } from '../plugins/mcp-apps/relay';
import {
  APP_INITIALIZED_TIMEOUT_MS,
  APP_NOT_STARTED,
  configureMcpAppsSandbox,
  SANDBOX_NOT_READY,
  SANDBOX_READY_TIMEOUT_MS,
  within,
} from '../plugins/mcp-apps/sandbox';
import { SANDBOX_PROXY_READY } from '../plugins/mcp-apps/McpAppFrame';

const frames = vi.hoisted(() => [] as unknown[]);

vi.mock('../plugins/mcp-apps/lazy', () => ({
  McpAppFrame: (props: unknown) => {
    frames.push(props);
    return null;
  },
}));

type Plugin = {
  name: string;
  contributes: { value: { component: ComponentType<any> } }[];
  build: () => { components: { Component: ComponentType<any> }[] };
};

const display = (id: string) => ({
  id,
  type: MCP_APP_TYPE,
  text: 'It is noon.',
  data: {
    serverId: 'clock',
    resourceUri: 'ui://clock/app.html',
    toolName: 'show_time',
    toolInput: {},
    result: { content: [{ type: 'text', text: 'It is noon.' }] },
  },
});

/** A chat's workspace, as its plugin's silent component reads it. */
function workspaceOf(serverUrl: string, agentId: string) {
  const sent: string[] = [];
  return {
    sent,
    workspace: {
      sandbox: { target: 'local', agentBaseUrl: '' },
      serverUrl,
      agentId,
      viewControls: {
        send: (text: string) => {
          sent.push(text);
        },
      },
    },
  };
}

afterEach(() => {
  cleanup();
  frames.length = 0;
  forgetAppPages();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe('one MCP Apps plugin for each workspace', () => {
  it('is made anew by the preset, under the plugin’s own name', () => {
    const named = (plugins: unknown[]) =>
      plugins.filter(
        one => (one as { name?: string }).name === MCP_APPS_PLUGIN_NAME,
      );
    const [first] = named(agentPlugins());
    const [second] = named(agentPlugins());
    expect(first).toBeDefined();
    expect(second).toBeDefined();
    expect(first).not.toBe(second);
    expect(first).not.toBe(McpAppsPlugin);
  });

  it('relays an app’s calls and words to its own chat, never the other on the page', async () => {
    const asked: string[] = [];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        asked.push(String(input));
        return Response.json({ content: [], isError: false });
      }),
    );
    const a = workspaceOf('https://a.example', 'desk-a');
    const b = workspaceOf('https://b.example', 'desk-b');
    const pluginA = createMcpAppsPlugin() as unknown as Plugin;
    const pluginB = createMcpAppsPlugin() as unknown as Plugin;
    const CaptureA = pluginA.build().components[0].Component;
    const CaptureB = pluginB.build().components[0].Component;
    const AppA = pluginA.contributes[0].value.component;
    const AppB = pluginB.contributes[0].value.component;
    // B's chat is mounted last: what it says of itself must not become A's.
    render(
      <>
        <CaptureA workspace={a.workspace} />
        <CaptureB workspace={b.workspace} />
        <AppA display={display('in-a')} />
        <AppB display={display('in-b')} />
      </>,
    );
    await act(async () => undefined);
    const drawn = frames as McpAppFrameProps[];
    const inA = drawn.filter(one => one.fallback && one.relay).at(-2);
    const inB = drawn.at(-1);
    expect(inA).toBeDefined();
    expect(inB).toBeDefined();
    await inA!.relay.callTool('show_time');
    await inB!.relay.callTool('show_time');
    expect(asked).toEqual([
      'https://a.example/api/v1/mcp/apps/desk-a/clock/tools/call',
      'https://b.example/api/v1/mcp/apps/desk-b/clock/tools/call',
    ]);
    expect(inA!.actions.say('from the app in A')).toBe(true);
    expect(a.sent).toEqual(['from the app in A']);
    expect(b.sent).toEqual([]);
    expect(inB!.actions.say('from the app in B')).toBe(true);
    expect(b.sent).toEqual(['from the app in B']);
    expect(a.sent).toEqual(['from the app in A']);
  });
});

describe('a frame that is not answered', () => {
  const page = {
    html: '<html><body>clock</body></html>',
  };
  const relay = {
    serverId: 'clock',
    callTool: vi.fn(),
    readResource: vi.fn(),
    readPage: vi.fn(async () => page),
  };
  const app = {
    serverId: 'clock',
    resourceUri: 'ui://clock/app.html',
    toolName: 'show_time',
    toolInput: {},
    result: { content: [{ type: 'text', text: 'It is noon.' }] },
  };

  let undo: () => void;

  beforeEach(() => {
    undo = configureMcpAppsSandbox('https://sandbox.example/sandbox.html');
    vi.spyOn(console, 'error').mockImplementation(() => undefined);
  });

  afterEach(() => {
    undo();
    vi.restoreAllMocks();
  });

  it('gives up a wait with its sentence, and not one that came', async () => {
    vi.useFakeTimers();
    const never = within(new Promise(() => undefined), 50, 'Too late.');
    const refused = expect(never).rejects.toThrow('Too late.');
    await vi.advanceTimersByTimeAsync(50);
    await refused;
    await expect(
      within(Promise.resolve('here'), 50, 'Too late.'),
    ).resolves.toBe('here');
    expect(vi.getTimerCount()).toBe(0);
  });

  it('draws the tool’s result when the sandbox does not answer', async () => {
    vi.useFakeTimers();
    const removed = vi.spyOn(window, 'removeEventListener');
    render(
      <RealFrame
        app={app}
        relay={relay}
        actions={{ say: () => true, openLink: () => true }}
        fallback={<span>It is noon.</span>}
      />,
    );
    await act(async () => {
      await vi.advanceTimersByTimeAsync(SANDBOX_READY_TIMEOUT_MS - 1);
    });
    expect(screen.queryByTestId('mcp-app-fallback')).toBeNull();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1);
    });
    const fallback = screen.getByTestId('mcp-app-fallback');
    expect(fallback.textContent).toContain('It is noon.');
    expect(fallback.textContent).toContain(SANDBOX_NOT_READY);
    // The proxy's listener is gone with the frame.
    expect(removed.mock.calls.some(([type]) => type === 'message')).toBe(true);
  });

  it('draws the tool’s result when the app does not start in its frame', async () => {
    vi.useFakeTimers();
    render(
      <RealFrame
        app={app}
        relay={relay}
        actions={{ say: () => true, openLink: () => true }}
        fallback={<span>It is noon.</span>}
      />,
    );
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    const iframe = screen
      .getByTestId('mcp-app')
      .querySelector('iframe') as HTMLIFrameElement;
    // The sandbox proxy says it is there; the app in it never starts.
    await act(async () => {
      window.dispatchEvent(
        new MessageEvent('message', {
          source: iframe.contentWindow,
          data: { jsonrpc: '2.0', method: SANDBOX_PROXY_READY, params: {} },
        }),
      );
      await vi.advanceTimersByTimeAsync(APP_INITIALIZED_TIMEOUT_MS - 1);
    });
    expect(screen.queryByTestId('mcp-app-fallback')).toBeNull();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1);
    });
    const fallback = screen.getByTestId('mcp-app-fallback');
    expect(fallback.textContent).toContain('It is noon.');
    expect(fallback.textContent).toContain(APP_NOT_STARTED);
  });
});
