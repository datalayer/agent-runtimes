/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * `@datalayer/agent-plugin-spaces` — the person's Datalayer Spaces, browsed
 * and opened on the page.
 *
 * - **A browser** of the spaces: a tree (space, then its artifacts by type,
 *   then each artifact) or a list (one space's artifacts, sorted), a filter,
 *   a wide view (the spaces beside a table of the chosen one's artifacts),
 *   and a sign-in card for somebody signed out. `SpacesPlugin` puts it in
 *   the shell's sidebar (`slot`, `order`) with its dialogs at the root
 *   (`dialogSlot`); `spacesSidePlugin` in the Spaces side panel beside the
 *   conversation (`right` or `left`).
 * - **Opening** an artifact through the reactor's `ArtifactOpeners`: a deck
 *   in Decks, a document in Docs, a spreadsheet in Cells, a notebook in
 *   Notebooks, whichever the page has. In the side panel, a document or a
 *   notebook no plugin opens opens in a tab of its own (`SpacesPanel`), and
 *   is saved back from there. One nothing opens is shown, with the reason.
 * - **Five frontend tools** (`tools`) that do the same for the agent: list
 *   the spaces and their artifacts, open one, save one open in a tab. Each
 *   call is a line in the conversation.
 * - **Commands**: `spaces.browse` (the wide view) and `spaces.signIn`.
 *
 * The spaces come from a `SpacesSource`: Datalayer's (`datalayerSpaces`),
 * on `@datalayer/core`'s sign-in — the session the page's agent uses — and
 * Spacer address, unless the host configured another
 * (`configureSpacesSource`) before the plugin starts.
 *
 * @module agents/plugins/spaces
 */

import { lazy, Suspense, type JSX } from 'react';
import { RepoIcon } from '@primer/octicons-react';
import { Box } from '@datalayer/primer-addons';
import type { PhaseContext } from '@datalayer/reactor';
import type { ReactorReactOutput } from '@datalayer/reactor/react';
import type { ToolCallRenderContext } from '../../../types/chat';
import type { AgentWorkspaceContext } from '../../core';
import type { AgentSidePanelProps } from '../../shell/SidePanel';
import { conversationKeyOf } from '../../pageTools/conversationScope';
import { CallLine, cardRole, toolOf } from '../../pageTools/cards';
import {
  defineToolCardPlugin,
  record,
  words,
  type ToolCardPluginOptions,
} from '../../toolCards/kit';
import type { SidePlacement } from '../../toolCards/chrome';
import { datalayerSpaces } from './datalayer';
import { attachSpacesPlatform } from './opening';
import {
  beginBrowsing,
  beginSignIn,
  configureSpacesSource,
  configuredSpacesSource,
  getSpacesState,
} from './store';
import {
  SPACES_LIST,
  SPACES_OPEN_ITEM,
  SPACES_SAVE_ITEM,
  SPACES_TOOL_NAMES,
  SPACES_WORDS,
  spacesTools,
} from './tools';
import { SpacesSection } from './SpacesSection';
import { SpacesDialogs } from './SpacesDialogs';

export { SPACES_TOOL_NAMES, SPACES_WORDS, spacesTools } from './tools';
export { SPACES_PLUGIN_NAME } from './opening';
export {
  datalayerSpaces,
  DatalayerSignIn,
  datalayerContent,
} from './datalayer';
export { toArtifact, toSpace } from './records';
export * from './source';
export { configureSpacesSource, resetSpaces, useSpacesState } from './store';
export { SpacesSection } from './SpacesSection';
export { SpacesDialogs } from './SpacesDialogs';

export const SPACES_ID = 'spaces';

/** The commands, by id. */
export const SPACES_COMMANDS = {
  browse: 'spaces.browse',
  signIn: 'spaces.signIn',
} as const;

/** How the plugin is configured: where its browser goes, and where the spaces come from. */
export type SpacesPluginConfig = {
  /** The shell slot the browser renders in (`SpacesPlugin`). */
  slot: string;
  /**
   * Its place among that slot's components; 0 by default, where equal orders
   * keep plugin order: list the plugin after the application's own to have
   * the section under its list.
   */
  order: number;
  /** Its heading. */
  title: string;
  /** Where the dialogs mount: a slot the host renders once, at the root. */
  dialogSlot: string;
};

const DEFAULT_CONFIG: SpacesPluginConfig = {
  slot: 'sidebar',
  order: 0,
  title: 'Spaces',
  dialogSlot: 'root',
};

/**
 * Read the spaces from the source the host configured
 * (`configureSpacesSource`, before the plugin starts), else from Datalayer.
 */
const readDatalayerUnlessConfigured = (): void => {
  if (!configuredSpacesSource()) {
    configureSpacesSource(datalayerSpaces);
  }
};

const Panel = lazy(() => import('./SpacesPanel'));

function SpacesSidePanel(props: AgentSidePanelProps): JSX.Element {
  // The conversation's open artifacts: the same while the tab is hidden and
  // shown again, others on a new thread or in another workspace on the page.
  const conversation = conversationKeyOf(
    props.workspace as AgentWorkspaceContext | undefined,
  );
  return (
    <Suspense fallback={<Box minHeight={240} aria-busy="true" />}>
      <Panel key={conversation} conversation={conversation} />
    </Suspense>
  );
}

/** What a finished call says, in a line. */
export function spacesCallLine(tool: string, result: unknown): string {
  const answered = record(result) ?? {};
  const total = Number(answered.total ?? 0) || 0;
  if (tool === SPACES_LIST) {
    return SPACES_WORDS.listed(total);
  }
  if (tool === SPACES_OPEN_ITEM) {
    return SPACES_WORDS.opened(words(answered.name));
  }
  if (tool === SPACES_SAVE_ITEM) {
    return SPACES_WORDS.saved(words(answered.name));
  }
  return SPACES_WORDS.listedItems(total, words(answered.type) || undefined);
}

/** A call, as a line in the conversation. */
export function SpacesCallCard({
  context,
}: {
  context: ToolCallRenderContext;
}): JSX.Element {
  const role = cardRole(context, undefined);
  if (role === 'default') {
    return <>{context.defaultUI}</>;
  }
  const tool = toolOf(context, SPACES_TOOL_NAMES);
  const pending =
    tool === SPACES_OPEN_ITEM
      ? SPACES_WORDS.opening
      : tool === SPACES_SAVE_ITEM
        ? SPACES_WORDS.saving
        : SPACES_WORDS.reading;
  return (
    <CallLine icon={RepoIcon} busy={role === 'pending'} data={tool}>
      {role === 'pending' ? pending : spacesCallLine(tool, context.result)}
    </CallLine>
  );
}

/**
 * What every placement does as it starts: open artifacts through the
 * platform's openers, and offer the wide view and the sign-in as commands.
 */
function registerSpaces({
  reactor,
  registerCommand,
}: PhaseContext<SpacesPluginConfig, unknown, ReactorReactOutput>) {
  const undo = [
    attachSpacesPlatform(reactor),
    registerCommand({
      id: SPACES_COMMANDS.browse,
      name: 'Browse the spaces',
      description: 'Your spaces and their artifacts, in a wide view',
      category: 'Spaces',
      execute: () =>
        getSpacesState().session.signedIn ? beginBrowsing() : beginSignIn(),
    }),
    registerCommand({
      id: SPACES_COMMANDS.signIn,
      name: 'Sign in to browse the spaces',
      category: 'Spaces',
      execute: beginSignIn,
    }),
  ];
  return () => undo.forEach(dispose => dispose());
}

const SPACES: ToolCardPluginOptions = {
  id: SPACES_ID,
  displayName: 'Datalayer Spaces',
  description:
    "The person's Datalayer Spaces: browsed as a tree or a list, their artifacts opened in the application of the page that opens each, or in tabs of a side panel, and saved back, by the agent with frontend tools or by the person.",
  octicon: 'repo',
  emoji: '\u{1F5C3}\u{FE0F}',
  tools: SPACES_TOOL_NAMES,
  Card: SpacesCallCard,
  Panel: SpacesSidePanel,
  panelLabel: 'Spaces',
  panelWidth: 760,
};

/**
 * The browser in the shell's sidebar, its dialogs at the root: an artifact
 * opens in the plugin of the page that opens its type.
 */
export const SpacesPlugin = defineToolCardPlugin<
  SpacesPluginConfig,
  ReactorReactOutput
>({
  ...SPACES,
  frontendTools: spacesTools({ tabs: false }),
  config: DEFAULT_CONFIG,
  build: config => {
    readDatalayerUnlessConfigured();
    const Section = (): JSX.Element => <SpacesSection title={config.title} />;
    return {
      components: [
        {
          id: 'spaces-section',
          slot: config.slot,
          order: config.order,
          Component: Section,
        },
        {
          id: 'spaces-dialogs',
          slot: config.dialogSlot,
          Component: SpacesDialogs as () => JSX.Element,
        },
      ],
    };
  },
  register: registerSpaces,
});

/**
 * The Spaces side panel beside the conversation (`right`, `left`): the
 * browser, and a tab for each document or notebook opened there.
 */
export const spacesSidePlugin = (side: SidePlacement, tab?: string) =>
  defineToolCardPlugin<SpacesPluginConfig, ReactorReactOutput>(
    {
      ...SPACES,
      ...(tab ? { panelLabel: tab } : {}),
      frontendTools: spacesTools({ tabs: true }),
      config: DEFAULT_CONFIG,
      build: () => {
        readDatalayerUnlessConfigured();
        return {};
      },
      register: registerSpaces,
    },
    side,
  );

export default SpacesPlugin;
