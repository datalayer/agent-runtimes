/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A turn that went without the servers its agent reaches in each person's
 * name (`acting.grant_required`), drawn as a notice to the person whose turn
 * it was: what it goes without, why, and *Let it act in my name*, which gives
 * their yes at IAM for 90 days and says so.
 */

// @vitest-environment jsdom
import * as React from 'react';
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  ACTING_GRANT_REQUIRED,
  ActingNoticePanel,
  actingNoticeOf,
  letActInMyName,
} from '../ActingNotice';
import { AGUIAdapter } from '../../../protocols/AGUIAdapter';

const EVENT_VALUE = {
  deployment_uid: 'dep-1',
  principal_uid: 'prin-1',
  person_uid: 'carol',
  servers: ['odoo', 'odoo-accounting'],
};

const NOTICE = {
  deploymentUid: 'dep-1',
  principalUid: 'prin-1',
  servers: ['odoo', 'odoo-accounting'],
};

afterEach(cleanup);

describe('actingNoticeOf', () => {
  it('names the event the runtime emits', () => {
    expect(ACTING_GRANT_REQUIRED).toBe('acting.grant_required');
  });

  it('reads the event for the person whose turn it was', () => {
    expect(actingNoticeOf(EVENT_VALUE, 'carol')).toEqual(NOTICE);
  });

  it('shows a collaborator’s event to nobody else, the owner included', () => {
    expect(actingNoticeOf(EVENT_VALUE, 'bob')).toBeNull();
    // Nor to somebody signed out, nor an event that names nobody.
    expect(actingNoticeOf(EVENT_VALUE, '')).toBeNull();
    expect(actingNoticeOf({ ...EVENT_VALUE, person_uid: '' }, '')).toBeNull();
  });

  it('shows nothing for an agent that is not deployed', () => {
    expect(
      actingNoticeOf({ ...EVENT_VALUE, deployment_uid: '' }, 'carol'),
    ).toBeNull();
    expect(
      actingNoticeOf({ ...EVENT_VALUE, principal_uid: '' }, 'carol'),
    ).toBeNull();
    expect(actingNoticeOf({ ...EVENT_VALUE, servers: [] }, 'carol')).toBeNull();
    expect(actingNoticeOf(null, 'carol')).toBeNull();
  });

  it('shows nothing again once given or dismissed in the conversation', () => {
    expect(actingNoticeOf(EVENT_VALUE, 'carol', new Set(['dep-1']))).toBeNull();
    expect(actingNoticeOf(EVENT_VALUE, 'carol', new Set(['dep-2']))).toEqual(
      NOTICE,
    );
  });
});

describe('ActingNoticePanel', () => {
  it('says what the agent goes without, why, and offers the button', () => {
    render(
      <ActingNoticePanel
        notice={NOTICE}
        agentName="Books"
        give={async () => ({ until: '' })}
        onSettled={() => undefined}
        onClose={() => undefined}
      />,
    );
    expect(
      screen.getByText(
        'Books may not act in your name yet: this turn went without odoo, odoo-accounting.',
      ),
    ).toBeTruthy();
    expect(
      screen.getByText(
        'These services are reached in your own name, so each sees who is asking and applies your rights. Books does so only once you let it, for 90 days; you end it in Settings → In your name.',
      ),
    ).toBeTruthy();
    expect(screen.getByText('Let it act in my name')).toBeTruthy();
  });

  it('gives the yes on the button, then says so and the notice goes', async () => {
    const give = vi.fn(async () => ({ until: '2027-03-30T10:00:00Z' }));
    const onSettled = vi.fn();
    render(
      <ActingNoticePanel
        notice={NOTICE}
        agentName="Books"
        give={give}
        onSettled={onSettled}
        onClose={() => undefined}
      />,
    );
    fireEvent.click(screen.getByText('Let it act in my name'));
    await waitFor(() =>
      expect(screen.queryByText('Let it act in my name')).toBeNull(),
    );
    expect(give).toHaveBeenCalledTimes(1);
    expect(give).toHaveBeenCalledWith(NOTICE);
    expect(onSettled).toHaveBeenCalledWith(NOTICE);
    expect(
      screen.getByText(
        /^Books may act in your name until .*2027.*Ask again\.$/,
      ),
    ).toBeTruthy();
  });

  it('says IAM’s refusal and keeps the button', async () => {
    const onSettled = vi.fn();
    render(
      <ActingNoticePanel
        notice={NOTICE}
        agentName="Books"
        give={async () => {
          throw new Error('It was not let act in your name: paused');
        }}
        onSettled={onSettled}
        onClose={() => undefined}
      />,
    );
    fireEvent.click(screen.getByText('Let it act in my name'));
    await waitFor(() =>
      expect(
        screen.getByText('It was not let act in your name: paused'),
      ).toBeTruthy(),
    );
    expect(screen.getByText('Let it act in my name')).toBeTruthy();
    expect(onSettled).not.toHaveBeenCalled();
  });

  it('is settled and closed by Dismiss, and draws nothing without a notice', () => {
    const onSettled = vi.fn();
    const onClose = vi.fn();
    const { container, rerender } = render(
      <ActingNoticePanel
        notice={NOTICE}
        agentName="Books"
        give={async () => ({ until: '' })}
        onSettled={onSettled}
        onClose={onClose}
      />,
    );
    fireEvent.click(screen.getByText('Dismiss'));
    expect(onSettled).toHaveBeenCalledWith(NOTICE);
    expect(onClose).toHaveBeenCalledTimes(1);
    rerender(
      <ActingNoticePanel
        notice={null}
        agentName="Books"
        give={async () => ({ until: '' })}
        onSettled={onSettled}
        onClose={onClose}
      />,
    );
    expect(container.textContent).toBe('');
  });
});

describe('letActInMyName', () => {
  it('posts the person’s yes to IAM with their own token, as the agent’s page does', async () => {
    const fetcher = vi.fn(
      async () =>
        new Response(
          JSON.stringify({
            success: true,
            acting: { uid: 'A1', until: '2027-03-30T10:00:00Z' },
          }),
          { status: 200 },
        ),
    );
    const given = await letActInMyName(
      'https://iam.example/',
      'persons-token',
      NOTICE,
      fetcher as unknown as typeof fetch,
    );
    expect(given).toEqual({ until: '2027-03-30T10:00:00Z' });
    expect(fetcher).toHaveBeenCalledTimes(1);
    const [url, init] = fetcher.mock.calls[0] as unknown as [
      string,
      RequestInit,
    ];
    expect(url).toBe('https://iam.example/api/iam/v1/oauth/task-grants/acting');
    expect(init.method).toBe('POST');
    expect((init.headers as Record<string, string>).Authorization).toBe(
      'Bearer persons-token',
    );
    expect(JSON.parse(String(init.body))).toEqual({
      principal_uid: 'prin-1',
      deployment_uid: 'dep-1',
    });
  });

  it('refuses in IAM’s sentence', async () => {
    const fetcher = async () =>
      new Response(JSON.stringify({ detail: 'paused' }), { status: 409 });
    await expect(
      letActInMyName(
        'https://iam.example',
        't',
        NOTICE,
        fetcher as typeof fetch,
      ),
    ).rejects.toThrow('It was not let act in your name: paused');
  });
});

describe('the channel a chat says with each turn', () => {
  const headersOf = (channel?: string): Record<string, string> => {
    const adapter = new AGUIAdapter({
      protocol: 'ag-ui',
      baseUrl: 'http://runtime/agui',
      authToken: 't',
      ...(channel ? { channel } : {}),
    });
    return (
      adapter as unknown as { buildHeaders: () => Record<string, string> }
    ).buildHeaders();
  };

  it('is said in X-Datalayer-Channel, so the agent’s hint fits the chat', () => {
    expect(headersOf('web')['X-Datalayer-Channel']).toBe('web');
    expect(headersOf('desktop')['X-Datalayer-Channel']).toBe('desktop');
  });

  it('is not said by a chat that names none', () => {
    expect('X-Datalayer-Channel' in headersOf()).toBe(false);
  });
});
