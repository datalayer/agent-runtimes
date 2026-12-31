/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Two chats on one page, each with its own surfaces plugin and its own
 * sign-in plugin: a form submitted, a button pressed or *check again* in
 * one is said in that one's conversation, never the other's. The preset
 * makes each plugin anew for a workspace.
 */

import React, { type ComponentType } from 'react';
import { act, cleanup, render } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { agentPlugins } from '../presets';
import {
  A2UI_SURFACE_PLUGIN_NAME,
  A2uiSurfacePlugin,
  createA2uiSurfacePlugin,
} from '../plugins/a2ui-surface';
import {
  createPapSignInPlugin,
  PAP_SIGN_IN_PLUGIN_NAME,
  PapSignInPlugin,
} from '../plugins/poppy-sign-in';

type Send = (
  message: string,
  forwardedProps?: Record<string, unknown>,
) => boolean;

const drawn = vi.hoisted(
  () =>
    ({ answers: [], surfaces: [], cards: [] }) as {
      answers: { send: unknown }[];
      surfaces: { send: unknown }[];
      cards: { send?: unknown }[];
    },
);

vi.mock('../plugins/a2ui-surface/lazy', () => ({
  AnswerShowsView: (props: { send: unknown }) => {
    drawn.answers.push(props);
    return null;
  },
  SurfaceToolResult: (props: { send: unknown }) => {
    drawn.surfaces.push(props);
    return null;
  },
}));

vi.mock('../plugins/poppy-sign-in/PoppySignInCard', () => ({
  PoppySignInCard: (props: { send?: unknown }) => {
    drawn.cards.push(props);
    return null;
  },
}));

type Plugin = {
  name: string;
  contributes: { value: { component?: ComponentType<any>; type?: string } }[];
  build: () => { components: { Component: ComponentType<any> }[] };
};

/** A chat's workspace, as a plugin's silent component reads it. */
function workspaceOf() {
  const sent: { text: string; props?: Record<string, unknown> }[] = [];
  return {
    sent,
    workspace: {
      viewControls: {
        send: (text: string, props?: Record<string, unknown>) => {
          sent.push(props ? { text, props } : { text });
        },
      },
    },
  };
}

const named = (plugins: unknown[], name: string) =>
  plugins.filter(one => (one as { name?: string }).name === name);

afterEach(() => {
  cleanup();
  drawn.answers.length = 0;
  drawn.surfaces.length = 0;
  drawn.cards.length = 0;
});

describe('one surfaces plugin for each workspace', () => {
  it('is made anew by the preset, under the plugin’s own name', () => {
    const [first] = named(agentPlugins(), A2UI_SURFACE_PLUGIN_NAME);
    const [second] = named(agentPlugins(), A2UI_SURFACE_PLUGIN_NAME);
    expect(first).toBeDefined();
    expect(second).toBeDefined();
    expect(first).not.toBe(second);
    expect(first).not.toBe(A2uiSurfacePlugin);
  });

  it('keeps its own name without callbacks, and takes another with a host’s', () => {
    expect((createA2uiSurfacePlugin() as unknown as Plugin).name).toBe(
      A2UI_SURFACE_PLUGIN_NAME,
    );
    expect((createA2uiSurfacePlugin() as unknown as Plugin).name).toBe(
      A2UI_SURFACE_PLUGIN_NAME,
    );
    const hosted = createA2uiSurfacePlugin({
      onSubmitted: () => undefined,
    }) as unknown as Plugin;
    expect(hosted.name).not.toBe(A2UI_SURFACE_PLUGIN_NAME);
    expect(hosted.name.startsWith(A2UI_SURFACE_PLUGIN_NAME)).toBe(true);
  });

  it('says a submission and a press in its own chat, never the other on the page', async () => {
    const a = workspaceOf();
    const b = workspaceOf();
    const pluginA = createA2uiSurfacePlugin() as unknown as Plugin;
    const pluginB = createA2uiSurfacePlugin() as unknown as Plugin;
    const CaptureA = pluginA.build().components[0].Component;
    const CaptureB = pluginB.build().components[0].Component;
    const [SurfaceA, AnswerA] = pluginA.contributes.map(
      one => one.value.component!,
    );
    const [SurfaceB, AnswerB] = pluginB.contributes.map(
      one => one.value.component!,
    );
    const context = (toolCallId: string) => ({
      toolCallId,
      toolName: 'render_a2ui_surface',
      name: 'render_a2ui_surface',
      args: {},
      status: 'complete',
      result: {},
    });
    const display = { id: 'd', type: 'x', text: '', data: {} };
    // B's chat is mounted last: what it says of itself must not become A's.
    render(
      <>
        <CaptureA workspace={a.workspace} />
        <CaptureB workspace={b.workspace} />
        <SurfaceA display={display} context={context('in-a')} />
        <SurfaceB display={display} context={context('in-b')} />
        <AnswerA display={display} />
        <AnswerB display={display} />
      </>,
    );
    await act(async () => undefined);
    const [surfaceA, surfaceB] = drawn.surfaces.slice(-2);
    const [answerA, answerB] = drawn.answers.slice(-2);
    expect((surfaceA.send as Send)('the form of A', { form: 'a' })).toBe(true);
    expect((answerA.send as Send)('pressed in A')).toBe(true);
    expect(a.sent).toEqual([
      { text: 'the form of A', props: { form: 'a' } },
      { text: 'pressed in A' },
    ]);
    expect(b.sent).toEqual([]);
    expect((surfaceB.send as Send)('the form of B')).toBe(true);
    expect((answerB.send as Send)('pressed in B')).toBe(true);
    expect(b.sent).toEqual([
      { text: 'the form of B' },
      { text: 'pressed in B' },
    ]);
    expect(a.sent).toHaveLength(2);
  });

  it('sends nothing once its chat is gone, the other’s still there', async () => {
    const a = workspaceOf();
    const b = workspaceOf();
    const pluginA = createA2uiSurfacePlugin() as unknown as Plugin;
    const pluginB = createA2uiSurfacePlugin() as unknown as Plugin;
    const CaptureA = pluginA.build().components[0].Component;
    const CaptureB = pluginB.build().components[0].Component;
    const AnswerA = pluginA.contributes[1].value.component!;
    const display = { id: 'd', type: 'x', text: '', data: {} };
    const view = render(
      <>
        <CaptureA workspace={a.workspace} />
        <CaptureB workspace={b.workspace} />
        <AnswerA display={display} />
      </>,
    );
    await act(async () => undefined);
    const send = drawn.answers.at(-1)!.send as Send;
    view.rerender(
      <>
        <CaptureB workspace={b.workspace} />
      </>,
    );
    await act(async () => undefined);
    expect(send('after A left')).toBe(false);
    expect(a.sent).toEqual([]);
    expect(b.sent).toEqual([]);
  });
});

describe('one sign-in plugin for each workspace', () => {
  it('is made anew by the preset, under the plugin’s own name', () => {
    const [first] = named(agentPlugins(), PAP_SIGN_IN_PLUGIN_NAME);
    const [second] = named(agentPlugins(), PAP_SIGN_IN_PLUGIN_NAME);
    expect(first).toBeDefined();
    expect(second).toBeDefined();
    expect(first).not.toBe(second);
    expect(first).not.toBe(PapSignInPlugin);
  });

  it('says “check again” in its own chat, never the other on the page', async () => {
    const a = workspaceOf();
    const b = workspaceOf();
    const pluginA = createPapSignInPlugin() as unknown as Plugin;
    const pluginB = createPapSignInPlugin() as unknown as Plugin;
    const CaptureA = pluginA.build().components[0].Component;
    const CaptureB = pluginB.build().components[0].Component;
    const SignInA = pluginA.contributes[0].value.component!;
    const SignInB = pluginB.contributes[0].value.component!;
    const display = (id: string) => ({
      id,
      type: 'x',
      text: '',
      data: { mode: 'device', open: 'https://shop.example/device' },
    });
    const view = render(
      <>
        <CaptureA workspace={a.workspace} />
        <CaptureB workspace={b.workspace} />
      </>,
    );
    await act(async () => undefined);
    // The cards are drawn once each chat said its `send`.
    view.rerender(
      <>
        <CaptureA workspace={a.workspace} />
        <CaptureB workspace={b.workspace} />
        <SignInA display={display('in-a')} />
        <SignInB display={display('in-b')} />
      </>,
    );
    await act(async () => undefined);
    const [cardA, cardB] = drawn.cards.slice(-2);
    expect((cardA.send as Send)('I have signed in at A')).toBe(true);
    expect(a.sent).toEqual([{ text: 'I have signed in at A' }]);
    expect(b.sent).toEqual([]);
    expect((cardB.send as Send)('I have signed in at B')).toBe(true);
    expect(b.sent).toEqual([{ text: 'I have signed in at B' }]);
    expect(a.sent).toHaveLength(1);
  });

  it('offers no “check again” in a chat that cannot send, beside one that can', async () => {
    const b = workspaceOf();
    const pluginA = createPapSignInPlugin() as unknown as Plugin;
    const pluginB = createPapSignInPlugin() as unknown as Plugin;
    const CaptureB = pluginB.build().components[0].Component;
    const SignInA = pluginA.contributes[0].value.component!;
    const view = render(<CaptureB workspace={b.workspace} />);
    await act(async () => undefined);
    view.rerender(
      <>
        <CaptureB workspace={b.workspace} />
        <SignInA display={{ id: 'in-a', type: 'x', text: '', data: {} }} />
      </>,
    );
    await act(async () => undefined);
    expect(drawn.cards.at(-1)!.send).toBeUndefined();
    expect(b.sent).toEqual([]);
  });
});
