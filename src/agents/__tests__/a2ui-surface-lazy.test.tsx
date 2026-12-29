/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A2UI's renderer loads when a surface is first drawn (`a2ui-surface/lazy`):
 * the catalogue a surface is rewritten to is the renderer's own.
 */

import { describe, expect, it } from 'vitest';
import { SURFACE_CATALOG_ID } from '../plugins/a2ui-surface/lazy';
import { SURFACE_CATALOG_ID as RENDERERS } from '../plugins/a2ui-surface/InlineSurface';

describe('the surface drawn when it is first shown', () => {
  it('is rewritten to the catalogue its renderer draws from', () => {
    expect(SURFACE_CATALOG_ID).toBe(RENDERERS);
  });
});
