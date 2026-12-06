/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Codemode's execute_code answers what the code printed once, as stdout (with
 * stderr beside it), not also as an output twin: the tool cards read stdout
 * and stderr, and nothing else.
 */

import { describe, expect, it } from 'vitest';
import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { printedOf } from '../../types/execution';
import { ToolCallDisplay } from '../tools/ToolCallDisplay';

describe('printedOf', () => {
  it('reads stdout, then stderr, joined', () => {
    expect(printedOf({ stdout: '1\n4\n', stderr: '' })).toBe('1\n4\n');
    expect(printedOf({ stdout: 'rows\n', stderr: 'warning' })).toBe(
      'rows\n\nwarning',
    );
    expect(printedOf({ stdout: '', stderr: 'Traceback …' })).toBe(
      'Traceback …',
    );
  });

  it('reads a text result as it came', () => {
    expect(printedOf('Written: a.txt')).toBe('Written: a.txt');
  });

  it('reads no output twin, and nothing when nothing was printed', () => {
    expect(printedOf({ output: 'twin' })).toBeUndefined();
    expect(printedOf({ stdout: '', stderr: '' })).toBeUndefined();
    expect(printedOf(undefined)).toBeUndefined();
    expect(printedOf(3)).toBeUndefined();
  });
});

describe('a Codemode run that exited non-zero', () => {
  it('shows what it printed, from stdout and stderr', async () => {
    const container = document.createElement('div');
    document.body.appendChild(container);
    const root = createRoot(container);
    await act(async () => {
      root.render(
        <ToolCallDisplay
          toolCallId="call-1"
          toolName="execute_code"
          args={{ code: 'import sys; print("rows"); sys.exit(2)' }}
          status="complete"
          result={{
            success: false,
            execution_ok: true,
            exit_code: 2,
            stdout: 'rows',
            stderr: 'stopped',
          }}
          exitCode={2}
        />,
      );
    });
    // The card opens on its header.
    await act(async () => {
      container.querySelector('button')?.click();
    });
    const shown = [...container.querySelectorAll('pre')].map(
      pre => pre.textContent,
    );
    expect(shown).toContain('rows\nstopped');
  });
});
