/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * What a builder reads beside an agent's page: its rules
 * and the approvals waiting for the person (`app-rules`), and what it
 * did (`app-activity`), as plugins of the workspace's sidebar — mounted
 * by the preset when the host asks (`sidebar`), and drawn in the sidebar
 * slot.
 *
 * The tool-approvals hooks (the ai-agents `/ws` path) are stood in for; the
 * record is read through a stubbed `fetch`.
 */

import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { buildReactorFromPlugins } from '@datalayer/reactor';
import { useReactor } from '@datalayer/reactor/react';
import { iamStore } from '@datalayer/core/lib/state/substates/IAMState';
import { coreStore } from '@datalayer/core/lib/state/substates/CoreState';
import { agentPreset } from '../agents/AgentRenderer';
import { coverOf, BEHAVIOUR_WORDS } from '../agents/rules';
import { entryOf, entrySaid, sessionSentence } from '../agents/records';
import { RUN_END_WORDS } from '../../portable/records';
import { SAVE_TOOL, SAVE_WORDS, draftOfApproval } from '../agents/saved';
import { AgentSlots } from '../core';
import { AGENT_CATALOGUE } from '../../specs/agentCatalogue';
import type { AgentSpec } from '../../types/agentspecs';

(
  globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }
).IS_REACT_ACT_ENVIRONMENT = true;

const seen = vi.hoisted(() => ({
  filters: [] as unknown[],
  approved: [] as string[],
  rejected: [] as string[],
  waiting: [] as Array<Record<string, unknown>>,
}));

vi.mock('../../hooks/useToolApprovals', () => ({
  useToolApprovalsQuery: (filters: unknown) => {
    seen.filters.push(filters);
    return { data: { approvals: seen.waiting, total: seen.waiting.length } };
  },
  useApproveToolRequest: () => ({
    isPending: false,
    connectionState: 'connected',
    mutate: ({ id }: { id: string }) => seen.approved.push(id),
  }),
  useRejectToolRequest: () => ({
    isPending: false,
    connectionState: 'connected',
    mutate: ({ id }: { id: string }) => seen.rejected.push(id),
  }),
}));

import { AgentRulesCard, AGENT_RULES_WORDS } from '../plugins/app-rules';
import { AgentActivity, AGENT_ACTIVITY_WORDS } from '../plugins/app-activity';

const names = (plugins: unknown[]) =>
  plugins.map(ref => (ref as { name: string }).name);

const app = (): AgentSpec => ({
  ...AGENT_CATALOGUE['web-investigator'],
  rules: [
    {
      action: 'Email a customer',
      appliesTo: ['send', 'gmail.send_message'],
      behaviour: 'ask_first',
    },
  ],
});

afterEach(() => {
  iamStore.setState({ token: undefined } as never);
  seen.filters.length = 0;
  seen.approved.length = 0;
  seen.rejected.length = 0;
  seen.waiting.length = 0;
  vi.unstubAllGlobals();
  document.body.replaceChildren();
});

/** Drawn in a workspace with no chat: a turn that never starts. */
function InReactor({ children }: { children: React.ReactNode }) {
  const reactor = React.useMemo(() => buildReactorFromPlugins([]), []);
  useReactor(reactor);
  return <>{children}</>;
}

async function render(element: React.ReactElement) {
  const container = document.createElement('div');
  document.body.appendChild(container);
  const root = createRoot(container);
  await act(async () => root.render(<InReactor>{element}</InReactor>));
  for (let i = 0; i < 5; i += 1) {
    await act(async () => new Promise(resolve => setTimeout(resolve, 0)));
  }
  return { container, root };
}

describe('the preset, asked for the sidebar', () => {
  it('mounts the rules and approvals card and the activity feed, in the sidebar slot', async () => {
    const preset = agentPreset(app(), { sidebar: true, agentspecUid: 'app-1' });
    expect(names(preset.plugins)).toEqual(
      expect.arrayContaining([
        '@datalayer/agent-plugin-app-rules-web-investigator',
        '@datalayer/agent-plugin-app-activity-web-investigator',
      ]),
    );
    const reactor = buildReactorFromPlugins(preset.plugins);
    await reactor.start();
    const slots = [
      '@datalayer/agent-plugin-app-rules-web-investigator',
      '@datalayer/agent-plugin-app-activity-web-investigator',
    ]
      .flatMap(
        name =>
          reactor.getOutput<{
            components?: Array<{ id: string; slot: string }>;
          }>(name)?.components ?? [],
      )
      .filter(component => component.slot === AgentSlots.sidebar)
      .map(component => component.id);
    expect(slots).toEqual(['app-rules', 'app-activity']);
  });

  it('mounts its computer alone when asked for it alone (its owner and editors at its address)', () => {
    const mounted = names(agentPreset(app(), { computer: true }).plugins);
    expect(mounted).toContain(
      '@datalayer/agent-plugin-app-computer-web-investigator',
    );
    expect(mounted.some(name => /app-rules|app-activity/.test(name))).toBe(
      false,
    );
  });

  it('mounts neither unless asked', () => {
    expect(
      names(agentPreset(app()).plugins).some(name =>
        /app-rules|app-activity/.test(name),
      ),
    ).toBe(false);
  });
});

describe('the rules and approvals card', () => {
  it('says each rule in words, and what it does with no rule', async () => {
    const { container } = await render(<AgentRulesCard app={app()} />);
    expect(container.textContent).toContain('Email a customer');
    expect(container.textContent).toContain(BEHAVIOUR_WORDS.ask_first.says);
    expect(container.textContent).toContain('Send, send_message (gmail)');
    expect(container.textContent).toContain(AGENT_RULES_WORDS.byDefault);
    // Signed out: the approvals are not read, and it says where they go.
    expect(container.textContent).toContain(AGENT_RULES_WORDS.signedOut);
    expect(seen.filters).toHaveLength(0);
  });

  it('lists the approvals its agent waits on, and answers them over the approvals path', async () => {
    iamStore.setState({ token: 'jwt' } as never);
    seen.waiting.push(
      {
        uid: 'appr-1',
        agent_id: 'web-investigator',
        tool_name: 'send_message',
        tool_args: { _rule: 'Email a customer: ask me first.' },
        status: 'pending',
      },
      // A Gate of its deployment's agent, marked as its own.
      {
        uid: 'appr-2',
        agent_id: 'web-investigator-dep-1',
        tool_name: 'publish_page',
        tool_args: { _check: 'A review is asked.', _app: 'web-investigator' },
        status: 'pending',
      },
      // Another agent's: not here.
      {
        id: 'appr-3',
        agent_id: 'desk',
        tool_name: 'delete_file',
        tool_args: { _rule: 'Delete: ask me first.', _app: 'desk' },
        status: 'pending',
      },
    );
    const { container } = await render(<AgentRulesCard app={app()} />);
    expect(seen.filters.at(-1)).toEqual({ status: 'pending' });
    expect(container.textContent).toContain('send_message');
    expect(container.textContent).toContain('Email a customer: ask me first.');
    expect(container.textContent).toContain('A review is asked.');
    expect(container.textContent).not.toContain('delete_file');
    const button = (label: string) =>
      [...container.querySelectorAll('button')].find(
        each => each.textContent === label,
      )!;
    await act(async () => button(AGENT_RULES_WORDS.approve).click());
    await act(async () => button(AGENT_RULES_WORDS.reject).click());
    expect(seen.approved).toEqual(['appr-1']);
    expect(seen.rejected).toEqual(['appr-1']);
  });

  it('shows a result it wants to keep whole, with Approve and save and Decline', async () => {
    iamStore.setState({ token: 'jwt' } as never);
    seen.waiting.push({
      uid: 'appr-9',
      agent_id: 'web-investigator',
      tool_name: SAVE_TOOL,
      tool_args: {
        title: 'Weekly digest',
        content: '## This week\n\n- Three releases',
        space: 'sp-notes',
        _rule: 'It wants to keep this as a page of your Space.',
      },
      status: 'pending',
    });
    const { container } = await render(<AgentRulesCard app={app()} />);
    const draft = container.querySelector('[data-testid="app-draft"]')!;
    expect(draft.textContent).toContain(SAVE_WORDS.where('sp-notes'));
    expect(draft.textContent).toContain('Weekly digest');
    expect(draft.querySelector('pre')!.textContent).toBe(
      '## This week\n\n- Three releases',
    );
    const labels = [...container.querySelectorAll('button')].map(
      each => each.textContent,
    );
    expect(labels).toEqual([SAVE_WORDS.approve, SAVE_WORDS.decline]);
    expect(
      draftOfApproval({ tool_name: 'send_message', tool_args: {} }),
    ).toBeNull();
  });

  it('says when nothing waits', async () => {
    iamStore.setState({ token: 'jwt' } as never);
    const { container } = await render(<AgentRulesCard app={app()} />);
    expect(container.textContent).toContain(AGENT_RULES_WORDS.nothingWaiting);
  });
});

describe('the activity feed', () => {
  it('reads the sessions of its record, newest first, each opened on what it did', async () => {
    iamStore.setState({ token: 'jwt' } as never);
    coreStore.setState({
      configuration: {
        ...coreStore.getState().configuration,
        aiAgentsUrl: 'https://ai.example',
      },
    } as never);
    const calls: Array<[string, RequestInit | undefined]> = [];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init?: RequestInit) => {
        calls.push([url, init]);
        const body = url.includes('/sessions?')
          ? {
              // A session as the record lists it: its uid, state, agent,
              // title, lineage and turns — not an entry of it.
              sessions: [
                {
                  uid: 's1',
                  agentspec_uid: 'app-1',
                  version: 3,
                  state: 'paused',
                  mode: 'team',
                  agent: 'web-investigator',
                  harness: '',
                  title: 'Three sources',
                  runs_on: null,
                  lineage: { forked_from: null, imported_from: null },
                  turns: 1,
                  started_at: '2026-10-05T08:00:00Z',
                },
              ],
              has_more: false,
            }
          : {
              entries: [
                {
                  uid: 'e2',
                  session_uid: 's1',
                  kind: 'tool_call',
                  summary: 'Searched the web',
                },
                {
                  uid: 'e3',
                  session_uid: 's1',
                  kind: 'output',
                  summary: 'Three sources',
                  payload: { status: 'answered' },
                },
                // A run's start is a mark, not a step.
                {
                  uid: 'e4',
                  session_uid: 's1',
                  kind: 'run',
                  summary: 'Web Research is working',
                },
              ],
            };
        return new Response(JSON.stringify(body), { status: 200 });
      }),
    );
    const { container } = await render(<AgentActivity agentspecUid="app-1" />);
    expect(calls[0][0]).toBe(
      // Real use: the sessions its tests ran are read apart.
      'https://ai.example/api/ai-agents/v1/agents/sessions?agentspec_uid=app-1&limit=20&tests=false',
    );
    expect((calls[0][1]?.headers as Record<string, string>).Authorization).toBe(
      'Bearer jwt',
    );
    expect(container.textContent).toContain('version 3');
    // Its state and its agent, as the record lists them.
    expect(container.textContent).toContain('Paused');
    expect(container.textContent).toContain('web-investigator');
    const details = container.querySelector('details')!;
    await act(async () => {
      details.open = true;
      details.dispatchEvent(new Event('toggle'));
    });
    for (let i = 0; i < 5; i += 1) {
      await act(async () => new Promise(resolve => setTimeout(resolve, 0)));
    }
    expect(calls[1][0]).toBe(
      'https://ai.example/api/ai-agents/v1/agents/records?session_uid=s1&limit=500',
    );
    expect(container.textContent).toContain('Searched the web');
    expect(container.textContent).toContain('1 tool call, 1 answer.');
    expect(container.textContent).not.toContain('is working');
  });

  it('says it is recorded once saved, and is its owner’s to read', async () => {
    const one = await render(<AgentActivity />);
    expect(one.container.textContent).toContain(AGENT_ACTIVITY_WORDS.unsaved);
    const two = await render(<AgentActivity agentspecUid="app-1" />);
    expect(two.container.textContent).toContain(AGENT_ACTIVITY_WORDS.signedOut);
  });
});

describe('in words', () => {
  it('says what a rule covers, a class or a tool by its name', () => {
    expect(coverOf('publish')).toBe('Share or publish');
    expect(coverOf('tavily.tavily_search')).toBe('tavily_search (tavily)');
  });

  it('says a session in a sentence', () => {
    const entries = [
      { uid: '1', kind: 'tool_call' },
      { uid: '2', kind: 'check' },
      {
        uid: '3',
        kind: 'output',
        summary: 'Stopped: by you',
        payload: { status: 'stopped' },
      },
    ].map(entryOf);
    expect(sessionSentence(entries)).toBe(
      '1 tool call, 1 step a check did not let pass, stopped.',
    );
  });

  it('says how each run ended when its words are not kept', () => {
    const ends = [
      { uid: '1', kind: 'output', payload: { status: 'answered' } },
      { uid: '2', kind: 'output', payload: { status: 'answered' } },
    ].map(entryOf);
    expect(sessionSentence(ends)).toBe('No tool called, 2 answers.');
    expect(entrySaid(ends[0])).toBe(RUN_END_WORDS.answered);
    const stopped = entryOf({
      uid: '3',
      kind: 'output',
      payload: { status: 'stopped' },
    });
    expect(sessionSentence([...ends, stopped])).toBe(
      'No tool called, stopped.',
    );
    // What its code kept is no run's end, nor an answer.
    const kept = entryOf({ uid: '4', kind: 'output', summary: 'An insight' });
    expect(sessionSentence([kept])).toBe('No tool called.');
    expect(entrySaid(kept)).toBe('An insight');
  });
});
