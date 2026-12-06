/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';

/** The page `/browser` opens (`/agent`, `agent-workspace.html`). */
const page = readFileSync(
  resolve(__dirname, '..', 'agent-workspace-main.tsx'),
  'utf8',
);

describe('the workspace page /browser opens', () => {
  it('loads the composer, without which the chat draws no prompt', () => {
    expect(page).toMatch(/^\s+InputPromptPlugin,$/m);
  });

  it('offers the appearance chooser, as /notebook and /document do', () => {
    expect(page).toContain(
      'headerActions={<AppearanceControls layout="inline" />}',
    );
  });

  it('opens in metal, dark until another theme is picked', () => {
    expect(page).toContain('wearAgentTheme();');
  });
});
