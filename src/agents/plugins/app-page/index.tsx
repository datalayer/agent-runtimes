/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * `@datalayer/agent-plugin-app-page` — an agent's page, as a plugin.
 *
 * A chat, a widget or a worker runs as its conversation; its page — its
 * A2UI surface, or the default page of its kind when none is composed — is
 * contributed as the editor beside the chat (`AgentEditorView`), the place a
 * notebook or a document takes in other workspaces. `AgentRenderer` mounts it
 * for an agent that has one (`hasAgentPage`) and opens the chat on it.
 *
 * What the page shows and takes, by kind, is `AGENT_KIND_PATHS`.
 *
 * A page the workspace does not draw itself — a decision's, whose page is
 * its host's (the Studio's run page, its hosted address, its embed) — is
 * contributed by the host through `defineAgentHostPagePlugin`, as the
 * workspace's one view (`AgentViewType`), in a workspace without a
 * conversation.
 *
 * @module agents/plugins/app-page
 */

import type { ComponentType, JSX } from 'react';
import { lazy, Suspense } from 'react';
import { BrowserIcon } from '@primer/octicons-react';
import {
  contribution,
  definePlugin,
  type ReactorPlugin,
} from '@datalayer/reactor';
import type { AgentSpec } from '../../../types/agentspecs';
import {
  AgentEditorView,
  AgentViewType,
  type ChatSurfaceProps,
  type AgentWorkspaceContext,
} from '../../core';
import type { AgentInterfacePageProps } from './AgentInterfacePage';
import { AGENT_PAGE_SURFACE } from './agentPageModel';
import { uiManifestOf } from '../../uiManifest';

export const AGENT_PAGE_PLUGIN_NAME = '@datalayer/agent-plugin-app-page';

/**
 * The page and A2UI's renderer it draws with, loaded when the page is first
 * shown: an agent's conversation does not carry them in its first load.
 */
const InterfacePage = lazy(() => import('./AgentInterfacePage'));

/** The plugin that draws an agent's page beside its conversation. */
export function defineAgentPagePlugin(
  app: AgentSpec,
): ReactorPlugin<Record<string, never>, unknown, unknown> {
  // One component per plugin: the editor keeps it, and the agent with it.
  function Page({ workspace }: ChatSurfaceProps): JSX.Element {
    const props: AgentInterfacePageProps = { app, workspace };
    return (
      <Suspense fallback={null}>
        <InterfacePage {...props} />
      </Suspense>
    );
  }
  const plugin = definePlugin({
    name: `${AGENT_PAGE_PLUGIN_NAME}-${app.id}`,
    ...uiManifestOf('app-page'),
    displayName: `${app.name}: its page`,
    description: `The page of ${app.name}, drawn beside its conversation.`,
    octicon: 'browser',
    emoji: app.emoji || undefined,
    contributes: [
      contribution(
        AgentEditorView,
        {
          surfaceId: AGENT_PAGE_SURFACE,
          title: app.name,
          icon: BrowserIcon,
          order: -10,
          load: async () => ({ default: Page }),
        },
        { id: AGENT_PAGE_SURFACE, order: -10 },
      ),
    ],
  });
  return plugin as unknown as ReactorPlugin<
    Record<string, never>,
    unknown,
    unknown
  >;
}

/** The view an agent's page is, when its host draws it. */
export const AGENT_HOST_PAGE_VIEW = 'app-page';

/** What a host's page is given: the agent, and the workspace it is the view of. */
export type AgentHostPageProps = {
  app: AgentSpec;
  workspace: AgentWorkspaceContext;
};

/**
 * The plugin that makes a host's page the workspace's view: the
 * page a host draws for an agent whose kind the workspace has no page
 * for — a decision's. The workspace opens on it; it is ordered before every
 * other view.
 */
export function defineAgentHostPagePlugin(
  app: AgentSpec,
  Page: ComponentType<AgentHostPageProps>,
): ReactorPlugin<Record<string, never>, unknown, unknown> {
  // One component per plugin: the view host keeps it, and the agent with it.
  function View({
    workspace,
  }: {
    viewType: string;
    workspace: AgentWorkspaceContext;
  }): JSX.Element {
    return <Page app={app} workspace={workspace} />;
  }
  const plugin = definePlugin({
    name: `${AGENT_PAGE_PLUGIN_NAME}-${app.id}`,
    ...uiManifestOf('app-page'),
    displayName: `${app.name}: its page`,
    description: `The page of ${app.name}, drawn by its host.`,
    octicon: 'browser',
    emoji: app.emoji || undefined,
    contributes: [
      contribution(
        AgentViewType,
        {
          viewType: AGENT_HOST_PAGE_VIEW,
          title: app.name,
          icon: BrowserIcon,
          order: -10,
          load: async () => ({ default: View }),
        },
        { id: AGENT_HOST_PAGE_VIEW, order: -10 },
      ),
    ],
  });
  return plugin as unknown as ReactorPlugin<
    Record<string, never>,
    unknown,
    unknown
  >;
}

export {
  AgentInterfacePage,
  type AgentInterfacePageProps,
} from './AgentInterfacePage';
export * from './agentPageModel';
export * from './pageRun';
export default defineAgentPagePlugin;
