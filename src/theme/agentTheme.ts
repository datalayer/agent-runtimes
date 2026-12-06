/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The theme the agent's pages open in: metal, dark.
 *
 * The chat (`/browser`, `agent.html`), the notebook (`agent-notebook.html`),
 * the document (`agent-document.html`) and the workspace open in it until the
 * person picks another theme, which is kept and wins from then on.
 */

import { useThemeStore } from '@datalayer/primer-addons';

/** The theme and mode an agent's page opens in. */
export const AGENT_THEME = { colorMode: 'dark', theme: 'metal' } as const;

/** Where the shared theme store keeps a theme the person picked. */
const SHARED_THEME_KEY = 'datalayer-theme';

/**
 * Open in the agent's theme, unless the person picked one: the shared store
 * (the chat's messages, the workspace) defaults to another theme, so it is
 * set once when nothing is kept for it.
 */
export function wearAgentTheme(): void {
  let kept: string | null;
  try {
    kept = window.localStorage.getItem(SHARED_THEME_KEY);
  } catch {
    // No storage (a private window that refuses it): nothing was picked.
    kept = null;
  }
  if (kept === null) {
    useThemeStore.setState(AGENT_THEME);
  }
}
