/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * An approval decided while its run still streams starts no second run: the
 * runtime goes on with the same one, whatever the tool is named.
 *
 * @module chat/base/__tests__/approvalContinuation
 */

import { describe, expect, it } from 'vitest';
import { approvalStartsARun } from '../approvalContinuation';

describe('a tool approval decided', () => {
  it('starts no run while the run that asked still streams', () => {
    expect(approvalStartsARun({ leftPending: false, runUnderWay: true })).toBe(
      false,
    );
  });

  it('continues a call a run left pending', () => {
    expect(approvalStartsARun({ leftPending: true, runUnderWay: false })).toBe(
      true,
    );
    expect(approvalStartsARun({ leftPending: true, runUnderWay: true })).toBe(
      true,
    );
  });

  it('continues once the run that asked has ended', () => {
    expect(approvalStartsARun({ leftPending: false, runUnderWay: false })).toBe(
      true,
    );
  });
});
