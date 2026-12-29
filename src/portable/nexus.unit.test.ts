/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The NEXUS contract's TypeScript twin: a message id is the session's own.
 */

import { describe, expect, it } from 'vitest';
import { isMessageId, mentionablePath } from './nexus';

describe('nexus contract', () => {
  it('takes the session’s message ids, not ULIDs only', () => {
    expect(isMessageId('0123456789abcdef0123456789abcdef')).toBe(true);
    expect(isMessageId('01JMESSAGE0000000000000000')).toBe(true);
    for (const bad of ['', 'x'.repeat(65), 'a b', 'a/b', 'a:b']) {
      expect(isMessageId(bad)).toBe(false);
    }
  });

  it('builds the mentionable path', () => {
    expect(mentionablePath('A', 'S')).toBe('/agents/A/sessions/S/mentionable');
  });
});
