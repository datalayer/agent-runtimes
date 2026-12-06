/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The standalone Agent workspace page.
 *
 * This is the entry point, and it owns the providers — theme, query client —
 * because the workspace itself mounts none. The same component runs unchanged
 * inside the Datalayer platform and, later, inside a JupyterLab panel, each bringing
 * providers of its own.
 *
 * @module agents-main
 */

// `@jupyter-widgets` assigns to a bare `__webpack_public_path__` at module
// scope — a webpack-ism that survives into the bundle, because Vite's `define`
// rewrites reads of an identifier and not assignments to one. In an ES module
// that assignment is a ReferenceError unless the binding exists as a global.
//
// The other entry points get away with it by accident of chunking: the module
// that declares the name happens to land in the same chunk. This entry loads
// its views lazily, so it does not, and the chat view failed to load with
// `__webpack_public_path__ is not defined`. Declaring it here, before anything
// else runs, does not depend on that luck. Written through `globalThis` with a
// string key so `define` leaves it alone.
const globals = globalThis as Record<string, unknown>;
if (globals['__webpack_public_path__'] === undefined) {
  globals['__webpack_public_path__'] = '';
}

import type { JSX } from 'react';
import { StrictMode, useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { QueryClientProvider } from '@tanstack/react-query';
import {
  AppearanceControls,
  Box,
  DatalayerThemeProvider,
  ScrollbarStyles,
  setupPrimerPortals,
  themeConfigs,
  useSystemColorMode,
  useThemeStore,
} from '@datalayer/primer-addons';
import { configurePlugin } from '@datalayer/reactor';
import { AgentWorkspace } from './agents/shell/AgentWorkspace';
import { wearAgentTheme } from './theme/agentTheme';
import { ChatPlugin } from './agents/plugins/chat';
import { InputPromptPlugin } from './agents/plugins/input-prompt';
import { A2uiPlugin } from './agents/plugins/a2ui';
import { AgentspecsPlugin } from './agents/plugins/agentspecs';
import { AgentsPlugin } from './agents/plugins/agents';
import {
  agentsConfigOf,
  sessionRuntimeOf,
  type SessionRuntime,
} from './agents/plugins/agents/handoffRuntime';
import { ModelsPlugin } from './agents/plugins/models';
import { DocumentPlugin } from './agents/plugins/document';
import { NotebookPlugin } from './agents/plugins/notebook';
import { internalQueryClient } from './utils';
import type { SandboxSnapshot } from './agents/core';

// `src/index.css` is the Vite starter template's stylesheet: it sets
// `body { display: flex; place-items: center }`, which shrink-wraps #root to
// its content — the workspace filled 407px of a 1280px window. The agent page
// uses the primitives stylesheet instead; so does this one.
import '../style/primer-primitives.css';

type Session = {
  serverUrl: string;
  agentId: string;
  conversationId?: string;
  model?: string;
  view?: string;
  sandbox: SandboxSnapshot;
  /** Absent for a page opened without a handoff: nothing said where. */
  runtime?: SessionRuntime;
};

/**
 * Redeem a handoff code for the session the terminal was holding.
 *
 * The code is single-use and short-lived, so it is exchanged once on load and
 * then removed from the address bar — a URL that still carries it would be
 * pasted, bookmarked, and screenshotted.
 */
async function resolveSession(serverUrl: string): Promise<Session> {
  const params = new URLSearchParams(window.location.search);
  const handoff = params.get('handoff');
  const view = params.get('view') ?? undefined;
  const fallback: Session = {
    serverUrl,
    agentId: params.get('agentId') ?? '',
    view,
    sandbox: { state: 'idle' },
  };

  if (!handoff) {
    return fallback;
  }

  let session: Awaited<ReturnType<Response['json']>>;
  try {
    const response = await fetch(
      `${serverUrl}/api/v1/agent/handoff/exchange?code=${encodeURIComponent(handoff)}`,
      { method: 'POST' },
    );
    if (!response.ok) {
      return fallback;
    }
    session = await response.json();
  } catch {
    // A handoff that cannot be redeemed is not a reason to show nothing: the
    // page still opens, just without the terminal's conversation.
    return fallback;
  }

  params.delete('handoff');
  const query = params.toString();
  window.history.replaceState(
    {},
    '',
    `${window.location.pathname}${query ? `?${query}` : ''}`,
  );

  return {
    serverUrl,
    agentId: session.agent_id ?? fallback.agentId,
    conversationId: session.conversation_id ?? undefined,
    model: session.model ?? undefined,
    view: session.view ?? view,
    sandbox: {
      state: session.sandbox?.sandbox_running ? 'running' : 'idle',
      variant: session.sandbox?.variant,
      kernelId: session.sandbox?.kernel_id,
      jupyterUrl: session.sandbox?.jupyter_url,
    },
    // Redeemed but not saying where it runs is a server out of step with
    // this page: said on the page, rather than guessed at (`sessionRuntimeOf`).
    runtime: sessionRuntimeOf(session.runtime),
  };
}

// Metal, dark, until the person picks another theme.
wearAgentTheme();

function AgentWorkspacePage(): JSX.Element {
  const [session, setSession] = useState<Session | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const { colorMode, theme } = useThemeStore();
  const systemColorMode = useSystemColorMode();
  const resolvedMode = colorMode === 'auto' ? systemColorMode : colorMode;
  const themeConfig = themeConfigs[theme];

  useEffect(() => {
    // Overlays — the view switcher's tooltips, dialogs, the mention typeahead —
    // render outside this subtree, so the portal root has to exist and be
    // themed before anything opens one.
    setupPrimerPortals();
  }, []);

  useEffect(() => {
    const serverUrl = window.location.origin;
    resolveSession(serverUrl).then(setSession, (error: unknown) =>
      setFailure(error instanceof Error ? error.message : String(error)),
    );
  }, []);

  return (
    <DatalayerThemeProvider
      colorMode={resolvedMode}
      theme={themeConfig.primerTheme}
      themeStyles={themeConfig.themeStyles}
    >
      <QueryClientProvider client={internalQueryClient}>
        <Box height="100vh" overflow="hidden">
          {session ? (
            <AgentWorkspace
              serverUrl={session.serverUrl}
              agentId={session.agentId}
              conversationId={session.conversationId}
              model={session.model}
              sandbox={session.sandbox}
              initialViewType={session.view}
              // The theme and mode, chosen as on /notebook and /document; the
              // shared store, which the chat's messages read too.
              headerActions={<AppearanceControls layout="inline" />}
              // The notebook and document plugins depend on the sandbox, so
              // the reactor pulls it in; it is named here only to be told which
              // server it talks to.
              extensions={[
                ChatPlugin,
                // The chat's composer is a plugin of its own: without it the
                // chat draws no prompt.
                InputPromptPlugin,
                // Where the terminal's session runs, and only there.
                configurePlugin(
                  AgentsPlugin,
                  agentsConfigOf(session.serverUrl, session.runtime),
                ),
                NotebookPlugin,
                DocumentPlugin,
                A2uiPlugin,
                AgentspecsPlugin,
                ModelsPlugin,
              ]}
            />
          ) : failure ? (
            <Box p={4} color="danger.fg">
              {failure}
            </Box>
          ) : null}
        </Box>
      </QueryClientProvider>
    </DatalayerThemeProvider>
  );
}

const container = document.getElementById('root');
if (container) {
  createRoot(container).render(
    <StrictMode>
      <ScrollbarStyles global />
      <AgentWorkspacePage />
    </StrictMode>,
  );
}
