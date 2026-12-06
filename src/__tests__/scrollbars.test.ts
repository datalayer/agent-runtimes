/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';

/**
 * The pages the CLI opens (/browser, /notebook, /document) and the agent's
 * pages: each wears primer-addons' discreet scrollbar, for every element,
 * rendered once at its root.
 */
const ENTRIES = [
  'agent-workspace-main.tsx',
  'agent-notebook-main.tsx',
  'agent-document-main.tsx',
  'agent-main.tsx',
  'agent-web-main.tsx',
  'agent-node-main.tsx',
];

describe('scrollbars', () => {
  it.each(ENTRIES)('%s renders <ScrollbarStyles global /> once', entry => {
    const source = readFileSync(resolve(__dirname, '..', entry), 'utf8');
    expect(source.match(/<ScrollbarStyles global \/>/g)).toHaveLength(1);
    expect(source).toMatch(
      /import \{[^}]*\bScrollbarStyles\b[^}]*\} from '@datalayer\/primer-addons'/,
    );
  });
});
