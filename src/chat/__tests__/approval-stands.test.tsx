/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * An approval that stands for its tool in the conversation says so where
 * it is answered: the chat's inline card, the review dialog, the banner's
 * row and the approvals card. One that covers its call alone says *Approve*.
 */
import { describe, expect, it } from 'vitest';
import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { ToolCallDisplay } from '../tools/ToolCallDisplay';
import { ToolApprovalDialog } from '../tools/ToolApprovalDialog';
import { ToolApprovalBanner } from '../tools/ToolApprovalBanner';
import { ToolApprovalCard } from '../../components/cards/ToolApprovalCard';

(
  globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }
).IS_REACT_ACT_ENVIRONMENT = true;

// The dialog measures itself: jsdom has nothing to measure with.
(globalThis as { ResizeObserver?: unknown }).ResizeObserver ??= class {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
};

const STANDS = 'github__create_issue';
const LABEL = 'Approve for this conversation';
const HINT = `${STANDS} runs without asking again in this conversation.`;

function draw(element: React.ReactElement): HTMLElement {
  const host = document.createElement('div');
  document.body.appendChild(host);
  act(() => {
    createRoot(host).render(element);
  });
  return host;
}

const buttons = (host: ParentNode): string[] =>
  Array.from(host.querySelectorAll('button')).map(
    button => button.textContent ?? '',
  );

describe('where an approval is answered', () => {
  it('the inline card says what approving stands for, on its button and under it', () => {
    const asked = {
      toolCallId: 'call-1',
      toolName: 'create_issue',
      args: {},
      status: 'executing' as const,
      approvalRequired: true,
      approvalState: 'pending' as const,
      onApprove: () => undefined,
      onDeny: () => undefined,
    };
    const standing = draw(
      <ToolCallDisplay {...(asked as any)} approvalStands={STANDS} />,
    );
    expect(buttons(standing)).toContain(LABEL);
    expect(buttons(standing)).not.toContain('Approve');
    expect(standing.textContent).toContain(HINT);

    const once = draw(<ToolCallDisplay {...(asked as any)} />);
    expect(buttons(once)).toContain('Approve');
    expect(buttons(once)).not.toContain(LABEL);
    expect(once.textContent).not.toContain('without asking again');
  });

  it('the review dialog says it, and keeps the mark out of the arguments', () => {
    draw(
      <ToolApprovalDialog
        isOpen
        toolName="create_issue"
        args={{
          title: 'Bug',
          body: 'The start',
          _stands: STANDS,
          _draft: 'shown',
          _cut: ['body'],
        }}
        onApprove={() => undefined}
        onDeny={() => undefined}
        onClose={() => undefined}
      />,
    );
    expect(buttons(document.body)).toContain(LABEL);
    expect(document.body.textContent).toContain(HINT);
    expect(document.body.textContent).not.toContain('_stands');
    // An argument that only starts with an underscore is the tool's own.
    expect(document.body.textContent).toContain('_draft');
    expect(document.body.textContent).toContain(
      'Only the beginning is shown: body.',
    );
    expect(document.body.textContent).not.toContain('_cut');
    // No choice offered that nothing remembers.
    expect(document.body.querySelector('input[type="checkbox"]')).toBeNull();
  });

  it('the banner’s row says it of each approval that stands', () => {
    const host = draw(
      <ToolApprovalBanner
        pendingApprovals={[
          {
            id: 'a-1',
            toolName: 'create_issue',
            args: { _stands: STANDS },
            agentId: 'agent',
            requestedAt: '',
          },
          {
            id: 'a-2',
            toolName: 'delete_file',
            args: { path: '/a' },
            agentId: 'agent',
            requestedAt: '',
          },
        ]}
        onReview={() => undefined}
      />,
    );
    expect(host.textContent?.split(HINT).length).toBe(2);
  });

  it('the approvals card says it on its button', () => {
    const approval = {
      id: 'a-1',
      toolName: 'create_issue',
      toolDescription: '',
      sourceType: 'agent' as const,
      sourceName: 'agent',
      requestedBy: 'ada',
      requestedAt: new Date().toISOString(),
      status: 'pending' as const,
      reason: '',
      riskLevel: 'low' as const,
    };
    const standing = draw(
      <ToolApprovalCard
        approval={{
          ...approval,
          parameters: {
            title: 'Bug',
            _stands: STANDS,
            _draft: 'shown',
            body: 'The start',
            _cut: ['body'] as unknown as string,
          },
        }}
      />,
    );
    expect(buttons(standing)).toContain(LABEL);
    expect(standing.querySelector(`button[title="${HINT}"]`)).not.toBeNull();
    expect(standing.textContent).not.toContain('_stands');
    expect(standing.textContent).toContain('_draft: shown');
    expect(standing.textContent).toContain(
      'body: The start (Only the beginning is shown)',
    );
    expect(standing.textContent).not.toContain('_cut');

    const once = draw(
      <ToolApprovalCard
        approval={{ ...approval, parameters: { title: 'Bug' } }}
      />,
    );
    expect(buttons(once)).toContain('Approve');
  });
});
