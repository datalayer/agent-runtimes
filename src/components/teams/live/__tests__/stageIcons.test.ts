/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Every icon a stage may name is a module of icons-react, and every icon
 * the recorded stages name has its loader; a name with none is refused.
 */

import { describe, expect, it } from 'vitest';
import { STAGE_ICON_LOADERS, loadStageIcon } from '../stageIcons';
import { STAGE_FIXTURES } from '../stageLiveFixtures';
import { MEMORY_KINDS } from '../StageMemory';

describe('stage icons', () => {
  it('loads each icon from its own module', async () => {
    for (const [name, load] of Object.entries(STAGE_ICON_LOADERS)) {
      const module = await load();
      expect(module.default, name).toBeTruthy();
    }
  });

  it('has a loader for every icon of the recorded stages and the memory', () => {
    const named = [
      ...Object.values(STAGE_FIXTURES).flatMap(fixture => [
        ...fixture.snapshot.cast.map(one => one.icon),
        ...fixture.snapshot.props.map(one => one.icon),
      ]),
      ...Object.values(MEMORY_KINDS).map(kind => kind.icon),
    ];
    expect(named.filter(name => !STAGE_ICON_LOADERS[name])).toEqual([]);
  });

  it('refuses a name it has no loader for', () => {
    expect(() => loadStageIcon('NoSuchIcon')).toThrow(/NoSuchIcon/);
  });
});
