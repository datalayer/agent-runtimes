/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

const read = (file: string): string =>
  readFileSync(join(__dirname, '..', 'embed', file), 'utf8');

/**
 * An embedded agent shows a skeleton at once, never "Loading…": the loader draws one in each element before the
 * module is fetched, and the element draws its own while it reads the
 * agent.
 */
describe('<datalayer-agent> while it loads', () => {
  it("is loaded by Reactor's embed loader, which draws a placeholder the element removes", () => {
    // The loader is Reactor's (`@datalayer/reactor/embed`, tested there):
    // the build writes it for this element, and no loader is kept here.
    const build = readFileSync(
      join(__dirname, '..', '..', '..', 'vite.embed.config.ts'),
      'utf8',
    );
    expect(build).toContain(
      "import { embedLoaderSource } from '@datalayer/reactor/embed';",
    );
    expect(build).toContain("tag: 'datalayer-agent',");
    expect(build).toContain("noun: 'the agent',");
    expect(existsSync(join(__dirname, '..', 'embed', 'loader.ts'))).toBe(false);
    // The element is a Reactor embed element, which removes the placeholder.
    expect(read('element.tsx')).toContain(
      'class DatalayerAgentElement extends ReactorEmbedElement {',
    );
  });

  it('draws its own skeleton while it reads the agent, inline only', () => {
    const element = read('element.tsx');
    const connected = element.slice(
      element.indexOf('protected override embedConnected(): void {'),
      element.indexOf('protected override embedDisconnected(): void {'),
    );
    expect(connected.indexOf('this.waiting();')).toBeGreaterThan(0);
    expect(connected.indexOf('this.waiting();')).toBeLessThan(
      connected.indexOf('void this.load();'),
    );
    expect(element).toContain("box.className = 'datalayer-agent-waiting';");
    expect(element).toMatch(/if \(\s*\(mode && mode !== 'inline'\)/);
    expect(read('embedTheme.ts')).toContain('.datalayer-agent-waiting {');
  });
});
