/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

import { describe, expect, it } from 'vitest';
import { oneRowPerCall } from '../base/pendingApprovals';
import type { AgentStreamToolApprovalPayload } from '../../types/stream';

const approval = (
  id: string,
  rest: Partial<AgentStreamToolApprovalPayload> = {},
): AgentStreamToolApprovalPayload => ({
  uid: id,
  tool_name: 'tavily_search',
  tool_args: { query: 'x' },
  status: 'pending',
  ...rest,
});
const signature = (a: AgentStreamToolApprovalPayload) =>
  `${a.tool_name}:${JSON.stringify(a.tool_args)}`;
const ids = (approvals: AgentStreamToolApprovalPayload[]) =>
  oneRowPerCall(approvals, signature).map(a => a.uid);

describe('the approvals a conversation says wait', () => {
  it('counts once a call the runtime and the platform both say, under the platform’s id', () => {
    const local = approval('local', { tool_call_id: 'call-1' });
    const platform = approval('platform', {
      tool_call_id: 'call-1',
      platform: true,
    });
    expect(ids([local, platform])).toEqual(['platform']);
    expect(ids([platform, local])).toEqual(['platform']);
  });

  it('counts once a call one side does not name', () => {
    expect(
      ids([
        approval('platform', { platform: true }),
        approval('local', { tool_call_id: 'call-1' }),
      ]),
    ).toEqual(['platform']);
  });

  it('keeps two calls of the same tool asked the same', () => {
    expect(
      ids([
        approval('a', { tool_call_id: 'call-1', platform: true }),
        approval('b', { tool_call_id: 'call-2', platform: true }),
      ]),
    ).toEqual(['a', 'b']);
    expect(
      ids([
        approval('a', { platform: true }),
        approval('b', { platform: true }),
      ]),
    ).toEqual(['a', 'b']);
  });
});
