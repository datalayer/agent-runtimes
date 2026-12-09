/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The status a runtime record shows: an Operator's record by its phase, a
 * remote runtimes service's row (which carries none) as running.
 */

import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

const source = readFileSync(
  join(__dirname, '..', 'useAgentRuntimes.ts'),
  'utf8',
);

describe('statusOfRuntimeRecord', () => {
  it('reads a remote row, which carries no phase, as running', () => {
    expect(source).toContain(
      "if (!phase && raw.location === 'remote') {\n    return 'running';",
    );
  });

  it('reads an Operator record by its phase, and one without a phase as idle', () => {
    expect(source).toContain("return RUNTIME_PHASE_MAP[phase] ?? 'idle';");
    expect(source).toContain("paused: 'paused',");
  });

  it('is the one reading of a record, in the list and on reconnection', () => {
    expect(source.match(/statusOfRuntimeRecord\(/g)).toHaveLength(3);
    // A remote row read as running is live: a deleted one's stale echo is still filtered.
    expect(source).toContain(
      '.filter(runtime => !isStaleDeletedRuntime(runtime));',
    );
  });
});

describe('the specs barrel', () => {
  it('exports the flows beside the agents and the teams', () => {
    const barrel = readFileSync(
      join(__dirname, '..', '..', 'specs', 'index.ts'),
      'utf8',
    );
    expect(barrel).toContain(
      "export * from './teams';\nexport * from './flows';",
    );
    const generator = readFileSync(
      join(
        __dirname,
        '..',
        '..',
        '..',
        'scripts',
        'codegen',
        'generate_agents.py',
      ),
      'utf8',
    );
    expect(generator).toContain(
      "export * from './teams';\nexport * from './flows';",
    );
  });
});
