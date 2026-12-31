/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * What the ui socket tells of a session's agent team (`team_event`) and of
 * the tasks its MCP tool calls became (`mcp_task`): where each op goes, what
 * it changes of the session, and the line of a task that waits for somebody.
 */

import * as React from 'react';
import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { ThemeProvider } from '@primer/react';
import { emptyUiModel, type UiOp } from '@datalayer/reactor/ui';
import { sessionChangesOfRoute } from '../base/sessionChanges';
import { routeUiOp } from '../base/uiOps';
import { AgentsWorking } from './AgentsWorking';
import {
  isOfSession,
  mcpTaskOf,
  taskWaitingLine,
  teamEventOf,
  withTaskWaiting,
  type McpTaskTold,
} from './teamOps';

const meta = (id: string, body: Record<string, unknown>): UiOp =>
  ({ op: 'meta', id, body }) as UiOp;

const SESSION = '01JAGENT0000000000000000AA:01JSESSION00000000000000BB';

const event = (changes: unknown, session = SESSION): UiOp =>
  meta('team_event:team.member_status', {
    team_event: {
      name: 'team.member_status',
      session,
      event_id: 'e1',
      changes,
      gap: false,
      data: {},
    },
  });

const task = (said: Record<string, unknown>): UiOp =>
  meta(`mcp_task:${said.task_id}`, { mcp_task: said });

const routed = (op: UiOp) => routeUiOp(op, emptyUiModel(), new Set()).routed;

describe('the team_event op', () => {
  it('says what a page reads again, for the session it is of', () => {
    expect(teamEventOf(event(['members']))).toEqual({
      name: 'team.member_status',
      session: SESSION,
      changes: ['members'],
      gap: false,
    });
    const to = routed(event(['board']));
    expect(to).toEqual({ to: 'team', session: SESSION, changes: ['board'] });
    expect(sessionChangesOfRoute(to)).toEqual(['board']);
    expect(sessionChangesOfRoute(routed(event(['members'])))).toEqual([
      'members',
    ]);
  });

  it('is of a chat by the session it names, whatever its case', () => {
    expect(isOfSession(SESSION, '01JSESSION00000000000000BB')).toBe(true);
    expect(isOfSession(SESSION, '01jsession00000000000000bb')).toBe(true);
    expect(isOfSession(SESSION, '01JAGENT0000000000000000AA')).toBe(false);
    expect(isOfSession(SESSION, '')).toBe(false);
    expect(isOfSession('', '01JSESSION00000000000000BB')).toBe(false);
  });

  it('throws for one that names no session or no change', () => {
    expect(() => teamEventOf(event(['members'], ''))).toThrow();
    expect(() => teamEventOf(event(['weather']))).toThrow();
    expect(() => teamEventOf(event(undefined))).toThrow();
    expect(teamEventOf(meta('m1', { author: 'Ann' }))).toBeNull();
  });
});

describe('the mcp_task op', () => {
  const waits = {
    task_id: 'tsk_team_1',
    server: 'datalayer-teams',
    status: 'input_required',
    message: 'waits for Ann',
    waits_for: 'Ann',
    to: '01jresearcher',
  };

  it('says the task, and changes the requests of the session', () => {
    const told = mcpTaskOf(task(waits));
    expect(told).toEqual({
      taskId: 'tsk_team_1',
      server: 'datalayer-teams',
      status: 'input_required',
      message: 'waits for Ann',
      waitsFor: 'Ann',
      to: '01JRESEARCHER',
    });
    const to = routed(task(waits));
    expect(to).toEqual({ to: 'task', task: told });
    expect(sessionChangesOfRoute(to)).toEqual(['requests']);
  });

  it('reads a task that names nobody waited for, and no member', () => {
    expect(
      mcpTaskOf(task({ task_id: 't2', server: 's', status: 'working' })),
    ).toEqual({
      taskId: 't2',
      server: 's',
      status: 'working',
      message: '',
      waitsFor: '',
      to: '',
    });
    expect(() => mcpTaskOf(task({ server: 's', status: 'working' }))).toThrow();
    expect(() => mcpTaskOf(task({ task_id: 't3' }))).toThrow();
    expect(mcpTaskOf(meta('m1', { author: 'Ann' }))).toBeNull();
  });

  it('keeps a task while it waits, and lets it go once it goes on or ends', () => {
    const one = mcpTaskOf(task(waits)) as McpTaskTold;
    let waiting = withTaskWaiting([], one);
    expect(waiting).toEqual([one]);
    // Said again, it is the same task: its latest word.
    const again = { ...one, waitsFor: 'Bob' };
    waiting = withTaskWaiting(waiting, again);
    expect(waiting).toEqual([again]);
    // It goes on: nobody is waited for.
    const working = { ...one, status: 'working', waitsFor: '' };
    expect(withTaskWaiting(waiting, working)).toEqual([]);
    // It ended while it waited.
    expect(withTaskWaiting(waiting, { ...one, status: 'failed' })).toEqual([]);
    // A task that never waited changes nothing.
    const none: McpTaskTold[] = [];
    expect(withTaskWaiting(none, working)).toBe(none);
  });

  it('says who waits, and for whom', () => {
    const one = mcpTaskOf(task(waits)) as McpTaskTold;
    expect(taskWaitingLine(one, () => 'Researcher')).toBe(
      'Researcher (agent) waits for Ann',
    );
    expect(taskWaitingLine(one, () => undefined)).toBe('A task waits for Ann');
    expect(taskWaitingLine({ ...one, to: '' }, () => 'Researcher')).toBe(
      'A task waits for Ann',
    );
  });
});

describe('the lines under the messages', () => {
  it('shows a member that waits for somebody in place of its working line', () => {
    const one = mcpTaskOf(
      task({
        task_id: 'tsk_team_1',
        server: 'datalayer-teams',
        status: 'input_required',
        message: '',
        waits_for: 'Ann',
        to: '01JRESEARCHER',
      }),
    ) as McpTaskTold;
    render(
      <ThemeProvider>
        <AgentsWorking
          working={[
            {
              uid: '01JRESEARCHER',
              name: 'Researcher',
              emoji: '🔎',
              session: 'R:S1',
              since: '2026-12-29T10:00:00Z',
            },
            {
              uid: '01JWRITER',
              name: 'Writer',
              emoji: '',
              session: 'W:S1',
              since: '2026-12-29T10:00:00Z',
            },
          ]}
          waiting={[one]}
        />
      </ThemeProvider>,
    );
    expect(screen.getByText('Researcher (agent) waits for Ann')).toBeTruthy();
    expect(screen.getByText('Writer (agent) is working…')).toBeTruthy();
    expect(screen.queryByText('Researcher (agent) is working…')).toBeNull();
  });

  it('shows nothing while nobody works nor waits', () => {
    const { container } = render(
      <ThemeProvider>
        <AgentsWorking working={[]} waiting={[]} />
      </ThemeProvider>,
    );
    expect(container.querySelector('[data-agents-working]')).toBeNull();
  });
});
