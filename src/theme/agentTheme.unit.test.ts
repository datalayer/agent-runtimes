/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

import { beforeEach, describe, expect, it } from 'vitest';
import { useThemeStore } from '@datalayer/primer-addons';
import { AGENT_THEME, wearAgentTheme } from './agentTheme';

describe('the agent pages’ theme', () => {
  beforeEach(() => {
    window.localStorage.clear();
    useThemeStore.setState({ colorMode: 'light', theme: 'datalayer' });
    window.localStorage.clear();
  });

  it('is metal, dark', () => {
    expect(AGENT_THEME).toEqual({ colorMode: 'dark', theme: 'metal' });
  });

  it('is worn when the person picked none', () => {
    wearAgentTheme();
    const { colorMode, theme } = useThemeStore.getState();
    expect({ colorMode, theme }).toEqual(AGENT_THEME);
  });

  it('gives way to a theme the person picked', () => {
    useThemeStore.setState({ colorMode: 'light', theme: 'earth' });
    expect(window.localStorage.getItem('datalayer-theme')).not.toBeNull();
    wearAgentTheme();
    const { colorMode, theme } = useThemeStore.getState();
    expect({ colorMode, theme }).toEqual({
      colorMode: 'light',
      theme: 'earth',
    });
  });
});
