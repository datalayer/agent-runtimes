/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * An item's content is read through Spacer with the caller's token, never
 * from its `cdn_url_s`: the buckets behind those addresses are not public.
 */

import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

const source = (path: string) =>
  readFileSync(join(__dirname, '..', '..', path), 'utf8');

describe('content is not read from the CDN', () => {
  it.each(['client/mixins/SpacerMixin.ts', 'models/ItemDTO.ts'])(
    '%s fetches no cdn_url_s',
    path => {
      const text = source(path);
      expect(text).not.toMatch(/fetch\(\s*cdnUrl/);
      expect(text).not.toMatch(/fetch\([^)]*cdn_url_s/);
    },
  );

  it('the client reads a notebook and a document through their Spacer routes', () => {
    const text = source('client/mixins/SpacerMixin.ts');
    expect(text).toMatch(/notebooks\.getNotebook\(token, itemId, spacerUrl\)/);
    expect(text).toMatch(/lexicals\.getLexical\(token, itemId, spacerUrl\)/);
  });
});
