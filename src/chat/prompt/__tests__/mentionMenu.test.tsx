/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The composer's `@` menu of the agents a person may mention in a session:
 * the route read once per session on the first `@` (never per keystroke,
 * shared by every chat on it), its rows, and the menu driven by the
 * keyboard — arrows move, Enter inserts `@researcher`, Escape closes.
 */

// @vitest-environment jsdom

import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { BaseStyles, ThemeProvider } from '@primer/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { LexicalComposer } from '@lexical/react/LexicalComposer';
import { ContentEditable } from '@lexical/react/LexicalContentEditable';
import { LexicalErrorBoundary } from '@lexical/react/LexicalErrorBoundary';
import { PlainTextPlugin } from '@lexical/react/LexicalPlainTextPlugin';
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext';
import {
  $createParagraphNode,
  $createTextNode,
  $getRoot,
  KEY_ARROW_DOWN_COMMAND,
  KEY_ENTER_COMMAND,
  KEY_ESCAPE_COMMAND,
  type LexicalEditor,
} from 'lexical';
import {
  mentionablePath,
  type Mentionable,
} from '../../../portable/teamMentions';
import { AgentMentionPlugin } from '../plugins/AgentMentionPlugin';
import { MentionNode } from '../plugins/MentionNode';
import {
  forgetMentionables,
  mentionableAgentsOf,
  mentionablesUrlFor,
  mentionablesOf,
  mentionablesUrlOf,
  useMentionables,
} from '../useMentionables';

(
  globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }
).IS_REACT_ACT_ENVIRONMENT = true;

const AGENT = '01JAGENT000000000000000000';
const SESSION = '01JSESSION0000000000000000';
const SESSIONS = `https://runtime.example/api/v1/agents/${AGENT}/sessions`;

const researcher: Mentionable = {
  agent_uid: '01JRESEARCHER0000000000000',
  name: 'Researcher',
  mention: '@researcher',
  emoji: '🔎',
  runs_as: { kind: 'organization', handle: 'pharmacie-bayart' },
  same_account: true,
  reach: 'runtime',
  present: true,
  session: '01JRESEARCHER0000000000000:01JITSOWNSESSION00000000000',
  status: 'reading the ledger',
};
const reviewer: Mentionable = {
  agent_uid: '01JREVIEWER000000000000000',
  name: 'Reviewer',
  mention: '@reviewer',
  emoji: '',
  runs_as: { kind: 'user', handle: 'ann' },
  same_account: false,
  reach: 'runtime',
  present: false,
  session: '',
};
const claude: Mentionable = {
  agent_uid: '01JCLAUDE00000000000000000',
  name: 'Claude Code',
  mention: '@claude-code',
  emoji: '',
  runs_as: { kind: 'user', handle: 'ann' },
  same_account: false,
  reach: 'attached',
  present: true,
  session: '',
  client: 'claude-code',
};

describe('the mentionable route', () => {
  it('is read under the agent’s sessions, at the contract’s path', () => {
    const url = mentionablesUrlOf(`${SESSIONS}/`, SESSION);
    expect(url.endsWith(mentionablePath(AGENT, SESSION))).toBe(true);
    expect(url).toBe(`${SESSIONS}/${SESSION}/mentionable`);
  });

  it('is read only once the runtime holds the session: a new thread’s after its first run answers', () => {
    // A new thread: no session yet, its route would answer 404.
    expect(mentionablesUrlFor(SESSIONS, SESSION, null)).toBeNull();
    // Another session answered (the chat started a new thread since).
    expect(mentionablesUrlFor(SESSIONS, SESSION, 'OTHER')).toBeNull();
    // Its first run answered, or a thread reopened.
    expect(mentionablesUrlFor(SESSIONS, SESSION, SESSION)).toBe(
      mentionablesUrlOf(SESSIONS, SESSION),
    );
    // A runtime with no sessions reads nothing.
    expect(mentionablesUrlFor(undefined, SESSION, SESSION)).toBeNull();
  });

  it('answers its agents, and throws for anything else', () => {
    expect(mentionablesOf({ agents: [researcher, claude] })).toEqual([
      researcher,
      claude,
    ]);
    expect(() => mentionablesOf({})).toThrow();
    expect(() =>
      mentionablesOf({ agents: [{ ...researcher, mention: 'researcher' }] }),
    ).toThrow();
    expect(() =>
      mentionablesOf({ agents: [{ ...researcher, reach: 'carrier-pigeon' }] }),
    ).toThrow();
    // Every row says how it is reached, whether it is there and its session.
    for (const gone of ['reach', 'present', 'session', 'emoji'] as const) {
      const row: Record<string, unknown> = { ...researcher };
      delete row[gone];
      expect(() => mentionablesOf({ agents: [row] })).toThrow(
        'Not a mentionable agent',
      );
    }
    expect(() =>
      mentionablesOf({ agents: [{ ...claude, client: 'emacs' }] }),
    ).toThrow();
    expect(() =>
      mentionablesOf({ agents: [{ ...researcher, status: 3 }] }),
    ).toThrow();
  });

  it('makes the menu’s rows: typed without the @, called by name, a member away said away, one at work by what it said', () => {
    expect(mentionableAgentsOf([researcher, reviewer, claude])).toEqual([
      {
        name: 'researcher',
        label: 'Researcher',
        emoji: '🔎',
        description:
          'reading the ledger · runs as @pharmacie-bayart · reads the recent messages',
      },
      {
        name: 'reviewer',
        label: 'Reviewer',
        emoji: '',
        description: 'away · runs as @ann · reads the mention only',
      },
      {
        name: 'claude-code',
        label: 'Claude Code',
        emoji: '',
        description:
          'runs as @ann · an agent attached to this session · reads the whole session',
      },
    ]);
  });
});

type Probe = {
  mentionables: Mentionable[];
  request: () => void;
};

function Reader({
  url,
  token = 'token',
  onRender,
}: {
  url: string | null;
  token?: string;
  onRender: (probe: Probe) => void;
}) {
  onRender(useMentionables(url, token));
  return null;
}

describe('useMentionables', () => {
  let fetchMock: ReturnType<typeof vi.fn>;
  beforeEach(() => {
    forgetMentionables();
    fetchMock = vi.fn(
      async () =>
        new Response(JSON.stringify({ agents: [researcher, reviewer] }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }),
    );
    vi.stubGlobal('fetch', fetchMock);
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  async function mount(url: string | null, count = 1) {
    const probes: Probe[] = Array.from({ length: count }, () => ({
      mentionables: [],
      request: () => {},
    }));
    const container = document.createElement('div');
    const root = createRoot(container);
    await act(async () => {
      root.render(
        <>
          {probes.map((_, index) => (
            <Reader
              key={index}
              url={url}
              onRender={probe => {
                probes[index] = probe;
              }}
            />
          ))}
        </>,
      );
    });
    return { probes, root };
  }

  it('reads nothing until the first @, then once for every chat on the session', async () => {
    const url = mentionablesUrlOf(SESSIONS, SESSION);
    const { probes, root } = await mount(url, 2);
    expect(fetchMock).not.toHaveBeenCalled();
    await act(async () => {
      // Every keystroke after the first `@` asks again: one read in all.
      for (let typed = 0; typed < 5; typed++) {
        probes[0].request();
        probes[1].request();
      }
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls[0][0]).toBe(url);
    expect(
      (fetchMock.mock.calls[0][1] as RequestInit).headers as Record<
        string,
        string
      >,
    ).toMatchObject({ Authorization: 'Bearer token' });
    expect(probes[0].mentionables.map(one => one.mention)).toEqual([
      '@researcher',
      '@reviewer',
    ]);
    expect(probes[1].mentionables).toHaveLength(2);
    await act(async () => root.unmount());
  });

  it('offers nobody to one who may only read, and does not ask again', async () => {
    fetchMock.mockImplementation(
      async () => new Response('{"detail":"read only"}', { status: 403 }),
    );
    const { probes, root } = await mount(mentionablesUrlOf(SESSIONS, SESSION));
    await act(async () => {
      probes[0].request();
    });
    await act(async () => {
      probes[0].request();
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(probes[0].mentionables).toEqual([]);
    await act(async () => root.unmount());
  });

  it('is the caller’s: another token reads again, and is never shown what the last one was offered', async () => {
    const url = mentionablesUrlOf(SESSIONS, SESSION);
    fetchMock.mockImplementation(async (_url: string, init: RequestInit) => {
      const auth = (init.headers as Record<string, string>).Authorization;
      const agents = auth === 'Bearer ann' ? [researcher, reviewer] : [claude];
      return new Response(JSON.stringify({ agents }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    });
    let probe: Probe = { mentionables: [], request: () => {} };
    const container = document.createElement('div');
    const root = createRoot(container);
    const draw = (token: string) =>
      root.render(
        <Reader
          url={url}
          token={token}
          onRender={one => {
            probe = one;
          }}
        />,
      );
    await act(async () => draw('ann'));
    await act(async () => probe.request());
    expect(probe.mentionables).toHaveLength(2);
    // Another account on the same page: nothing of Ann's is left.
    await act(async () => draw('bob'));
    expect(probe.mentionables).toEqual([]);
    await act(async () => probe.request());
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(probe.mentionables.map(one => one.mention)).toEqual([
      '@claude-code',
    ]);
    // Back to Ann: her read is kept, nothing asked again.
    await act(async () => draw('ann'));
    await act(async () => probe.request());
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(probe.mentionables).toHaveLength(2);
    await act(async () => root.unmount());
  });

  it('asks again after a failed read (a session not there yet)', async () => {
    fetchMock.mockImplementationOnce(
      async () => new Response('{"detail":"no session"}', { status: 404 }),
    );
    const error = vi.spyOn(console, 'error').mockImplementation(() => {});
    const { probes, root } = await mount(mentionablesUrlOf(SESSIONS, SESSION));
    await act(async () => {
      probes[0].request();
    });
    expect(probes[0].mentionables).toEqual([]);
    await act(async () => {
      probes[0].request();
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(probes[0].mentionables).toHaveLength(2);
    error.mockRestore();
    await act(async () => root.unmount());
  });

  it('reads nothing on no session', async () => {
    const { probes, root } = await mount(null);
    await act(async () => probes[0].request());
    expect(fetchMock).not.toHaveBeenCalled();
    await act(async () => root.unmount());
  });
});

describe('the @ menu', () => {
  let editor: LexicalEditor | null = null;
  function Grab() {
    [editor] = useLexicalComposerContext();
    return null;
  }

  beforeEach(() => {
    // jsdom lays nothing out: the caret has a place, anywhere on screen.
    Range.prototype.getBoundingClientRect = () =>
      ({
        left: 20,
        top: 400,
        height: 16,
        width: 0,
        right: 20,
        bottom: 416,
        x: 20,
        y: 400,
        toJSON: () => ({}),
      }) as DOMRect;
    window.scrollBy = () => {};
    Range.prototype.getClientRects = () => [] as unknown as DOMRectList;
  });

  async function mountEditor() {
    const container = document.createElement('div');
    document.body.appendChild(container);
    const root = createRoot(container);
    await act(async () => {
      root.render(
        <ThemeProvider>
          <BaseStyles>
            <LexicalComposer
              initialConfig={{
                namespace: 'MentionMenuTest',
                nodes: [MentionNode],
                onError: (error: Error) => {
                  throw error;
                },
              }}
            >
              <PlainTextPlugin
                contentEditable={<ContentEditable aria-label="prompt" />}
                ErrorBoundary={LexicalErrorBoundary}
              />
              <AgentMentionPlugin
                agents={mentionableAgentsOf([researcher, reviewer, claude])}
              />
              <Grab />
            </LexicalComposer>
          </BaseStyles>
        </ThemeProvider>,
      );
    });
    return { container, root };
  }

  async function type(text: string) {
    // The caret in the editor first: the menu sits where the browser says it is.
    await act(async () => {
      editor!.focus();
    });
    await act(async () => {
      editor!.update(
        () => {
          const paragraph = $createParagraphNode();
          const node = $createTextNode(text);
          paragraph.append(node);
          $getRoot().clear().append(paragraph);
          node.select(text.length, text.length);
        },
        { discrete: true },
      );
      editor!.focus();
    });
    // Once more, now the browser's selection is in the text it typed.
    await act(async () => {
      editor!.update(() => $getRoot().selectEnd(), { discrete: true });
    });
  }

  const rows = () =>
    Array.from(document.querySelectorAll('[role="option"], li')).map(
      row => row.textContent ?? '',
    );

  async function press(command: typeof KEY_ENTER_COMMAND) {
    await act(async () => {
      editor!.dispatchCommand(
        command as never,
        new KeyboardEvent('keydown') as never,
      );
    });
  }

  it('filters the agents by what is typed, by mention or by name', async () => {
    const { root } = await mountEditor();
    await type('ask @re');
    expect(rows().filter(row => row.includes('@re'))).toHaveLength(2);
    await type('ask @cla');
    const offered = rows().filter(row => row.includes('@claude-code'));
    expect(offered).toHaveLength(1);
    expect(offered[0]).toContain('Claude Code');
    await type('ask @Claude');
    expect(rows().some(row => row.includes('@claude-code'))).toBe(true);
    await act(async () => root.unmount());
  });

  it('moves with the arrows, inserts the mention on Enter', async () => {
    const { root } = await mountEditor();
    await type('ask @re');
    await press(KEY_ARROW_DOWN_COMMAND as never);
    await press(KEY_ENTER_COMMAND as never);
    let text = '';
    editor!.getEditorState().read(() => {
      text = $getRoot().getTextContent();
    });
    expect(text).toBe('ask @reviewer ');
    await act(async () => root.unmount());
  });

  it('closes on Escape, leaving what was typed', async () => {
    const { root } = await mountEditor();
    await type('ask @re');
    expect(rows().length).toBeGreaterThan(0);
    await press(KEY_ESCAPE_COMMAND as never);
    expect(rows().filter(row => row.includes('@re'))).toHaveLength(0);
    let text = '';
    editor!.getEditorState().read(() => {
      text = $getRoot().getTextContent();
    });
    expect(text).toBe('ask @re');
    await act(async () => root.unmount());
  });
});
