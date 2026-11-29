/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The PAP trace examples, drawn: each view
 * replays its redacted trace, every step reachable with *Next step*, each
 * step's title, summary and channel shown in turn, and the parties named.
 */

// @vitest-environment jsdom
import * as React from 'react';
import { act, cleanup, fireEvent, render } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { parsePoppyTrace, type PoppyTrace } from '../poppy/PoppyTraceView';
import PoppyAccountTokensView from '../poppy/PoppyAccountTokensView';
import PoppyConversationControlView from '../poppy/PoppyConversationControlView';
import PoppyConversationStreamingView from '../poppy/PoppyConversationStreamingView';
import PoppyMediatedSignInView from '../poppy/PoppyMediatedSignInView';
import PoppyOperationsView from '../poppy/PoppyOperationsView';
import PoppyTwoCompaniesView from '../poppy/PoppyTwoCompaniesView';
import PoppyUserWithACompanyView from '../poppy/PoppyUserWithACompanyView';
import accountTokens from '../poppy/traces/account-tokens.json';
import conversationControl from '../poppy/traces/conversation-control.json';
import conversationStreaming from '../poppy/traces/conversation-streaming.json';
import mediatedSignIn from '../poppy/traces/mediated-sign-in.json';
import operations from '../poppy/traces/operations.json';
import twoCompanies from '../poppy/traces/two-companies.json';
import userWithACompany from '../poppy/traces/user-with-a-company.json';

const VIEWS: Array<[string, React.FC, unknown]> = [
  ['Refresh tokens', PoppyAccountTokensView, accountTokens],
  ['Mediated Sign-In', PoppyMediatedSignInView, mediatedSignIn],
  [
    'Conversation streaming',
    PoppyConversationStreamingView,
    conversationStreaming,
  ],
  ['Conversation control', PoppyConversationControlView, conversationControl],
  ['Operations', PoppyOperationsView, operations],
  ['A user with a company', PoppyUserWithACompanyView, userWithACompany],
  ['Two companies', PoppyTwoCompaniesView, twoCompanies],
];

afterEach(() => cleanup());

describe('the PAP trace examples', () => {
  it('refuses a trace that does not name the SDK release that recorded it', () => {
    const { sdk: _sdk, ...unnamed } = operations as Record<string, unknown>;
    expect(() => parsePoppyTrace(unnamed)).toThrow('Not a PAP trace');
    expect(() =>
      parsePoppyTrace({ ...operations, sdk: 'personal-agent-protocol main' }),
    ).toThrow('Not a PAP trace');
  });

  it.each(VIEWS)('%s replays every step of its trace', (_, View, raw) => {
    const trace: PoppyTrace = parsePoppyTrace(raw);
    expect(trace.steps.length).toBeGreaterThan(0);

    const view = render(<View />);
    const page = view.container;
    expect(page.textContent).toContain(trace.title);
    // Said as recorded, with the released SDK that recorded it.
    expect(page.textContent).toContain(
      `Recorded data, not live: replayed from a trace the PAP Python SDK's demo world generated with ${trace.sdk}`,
    );
    for (const party of trace.parties) {
      expect(page.textContent).toContain(party.name);
    }

    trace.steps.forEach((step, index) => {
      expect(page.textContent).toContain(
        `Step ${index + 1} of ${trace.steps.length}`,
      );
      expect(page.querySelector('h2')?.textContent).toBe(step.title);
      expect(page.textContent).toContain(step.summary);
      // The arrow beside the steps, and the button under them.
      const next = view.getAllByRole('button', { name: 'Next step' }).at(-1)!;
      if (index < trace.steps.length - 1) {
        act(() => {
          fireEvent.click(next);
        });
      } else {
        expect((next as HTMLButtonElement).disabled).toBe(true);
      }
    });
  });
});
