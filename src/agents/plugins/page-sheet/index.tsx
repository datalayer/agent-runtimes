/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * `@datalayer/agent-plugin-page-sheet` — a spreadsheet the agent fills in
 * the conversation, with frontend tools run in the page.
 *
 * The plugin hands the chat's agent the sheet tools (`pageTools/sheet`:
 * a sheet with named columns, ranges written and read, formats, frozen
 * panes, tabs, a chart), bound to the conversation's workbook, and draws
 * their calls: the last one that changed the workbook draws it, live, as
 * Datalayer Cells draws one — editable, its formulas computed by Cells'
 * engine, exported as CSV — and each call before is a line. Nothing leaves
 * the page: these tools reach no books and no file.
 *
 * @module agents/plugins/page-sheet
 */

import { Suspense, lazy, type JSX } from 'react';
import { TableIcon } from '@primer/octicons-react';
import { Box } from '@datalayer/primer-addons';
import { signal } from '@datalayer/reactor';
import {
  useOptionalReactorPlatform,
  type ReactorReactOutput,
} from '@datalayer/reactor/react';
import { AgentChatExtras, type AgentChatExtrasValue } from '../../core';
import type { ToolCallRenderContext } from '../../../types/chat';
import {
  CallLine,
  cardRole,
  toolOf,
  useConversationBound,
  PanelEmpty,
} from '../../pageTools/cards';
import { SHEET_TOOL_NAMES } from '../../pageTools/sheetSchemas';
import {
  defineToolCardPlugin,
  useCardSide,
  type ToolCardPluginOptions,
} from '../../toolCards/kit';
import type { SidePlacement } from '../../toolCards/chrome';
import {
  PAGE_SHEET,
  createPageSheet,
  pageSheetTools,
  type PageSheetInitialContent,
} from './store';

export const PAGE_SHEET_PLUGIN_NAME = '@datalayer/agent-plugin-page-sheet';

export type PageSheetConfig = {
  initialContent?: PageSheetInitialContent;
  /** Initial grid zoom, from 0.5 to 4. */
  zoom?: number;
};
type PageSheetState = { workbook: typeof PAGE_SHEET; zoom?: number };

function usePageSheet() {
  const reactor = useOptionalReactorPlatform();
  return (
    reactor?.getOutput<ReactorReactOutput & PageSheetState>(
      PAGE_SHEET_PLUGIN_NAME,
    ) ?? { workbook: PAGE_SHEET }
  );
}

const SheetStage = lazy(() => import('./SheetStage'));

export const PAGE_SHEET_LINES = {
  writing: 'Writing the sheet…',
  panelTitle: 'The sheet',
  panelEmpty:
    'The sheet the agent fills in this conversation shows here, to read and edit.',
} as const;

const said = (value: unknown): string =>
  typeof value === 'string' && value.trim() ? value.trim() : '';

/** What one call did, in a line. */
export function sheetCallSays(
  tool: string,
  args: Record<string, unknown>,
): string {
  const tab = said(args.tab) ? ` on “${said(args.tab)}”` : '';
  switch (tool) {
    case 'sheet_create': {
      const columns = Array.isArray(args.columns) ? args.columns.length : 0;
      return `Started the sheet${said(args.name) ? ` “${said(args.name)}”` : ''}, ${columns} columns`;
    }
    case 'sheet_write_range': {
      const rows = Array.isArray(args.values) ? args.values.length : 0;
      return `Wrote ${rows === 1 ? '1 row' : `${rows} rows`} from ${said(args.range) || '?'}${tab}`;
    }
    case 'sheet_format_range':
      return `Formatted ${said(args.range) || '?'}${tab}: ${[
        said(args.format),
        said(args.currency).toUpperCase(),
        args.bold === true ? 'bold' : '',
        said(args.align),
      ]
        .filter(Boolean)
        .join(', ')}`;
    case 'sheet_freeze':
      return `Froze ${Number(args.rows ?? 0)} rows and ${Number(args.columns ?? 0)} columns${tab}`;
    case 'sheet_add_tab':
      return `Added the tab “${said(args.name)}”`;
    case 'sheet_show_tab':
      return `Showed the tab “${said(args.name)}”`;
    case 'sheet_insert_chart':
      return `Drew a ${said(args.type) || 'column'} chart of ${said(args.range) || '?'}`;
    default:
      return `Read ${said(args.range) || 'the sheet'}${tab}`;
  }
}

export function PageSheetCard({
  context,
}: {
  context: ToolCallRenderContext;
}): JSX.Element {
  const { workbook, zoom } = usePageSheet();
  const { state, latest } = useConversationBound(workbook, SHEET_TOOL_NAMES);
  const tool = toolOf(context, SHEET_TOOL_NAMES);
  // Placed in a side panel, the sheet is drawn there: every call is a line here.
  const role = cardRole(context, latest, useCardSide());
  if (role === 'default') {
    return <>{context.defaultUI}</>;
  }
  const line = (
    <CallLine icon={TableIcon} busy={role === 'pending'} data={tool}>
      {role === 'pending'
        ? PAGE_SHEET_LINES.writing
        : sheetCallSays(tool, context.args ?? {})}
    </CallLine>
  );
  if (role !== 'live' || !state) {
    return line;
  }
  return (
    <>
      {line}
      <Suspense fallback={<Box minHeight={420} aria-busy="true" />}>
        <SheetStage model={state.model} zoom={zoom} />
      </Suspense>
    </>
  );
}

/** The sheet in a side panel, live and editable, when the UI is placed there. */
export function PageSheetPanel(): JSX.Element {
  const { workbook, zoom } = usePageSheet();
  const { state } = useConversationBound(workbook, SHEET_TOOL_NAMES);
  return state ? (
    <Suspense fallback={<Box minHeight={420} aria-busy="true" />}>
      <SheetStage model={state.model} zoom={zoom} />
    </Suspense>
  ) : (
    <PanelEmpty
      icon={TableIcon}
      title={PAGE_SHEET_LINES.panelTitle}
      data="page-sheet"
    >
      {PAGE_SHEET_LINES.panelEmpty}
    </PanelEmpty>
  );
}

const PAGE_SHEET_CARD: ToolCardPluginOptions = {
  id: 'page-sheet',
  displayName: 'Sheet in the page',
  description:
    'A spreadsheet the agent fills in the conversation, with tools run in the page.',
  octicon: 'table',
  emoji: '\u{1F4D1}',
  tools: SHEET_TOOL_NAMES,
  Card: PageSheetCard,
  Panel: PageSheetPanel,
  panelWidth: 600,
};

function definePageSheetPlugin(side?: SidePlacement) {
  return defineToolCardPlugin<PageSheetConfig, PageSheetState>(
    {
      ...PAGE_SHEET_CARD,
      config: {},
      build: config => ({
        workbook: createPageSheet(config.initialContent),
        zoom: config.zoom,
      }),
      register: ({ contribute, state }) => {
        const tools = pageSheetTools(state.getOutput()?.workbook);
        contribute(
          AgentChatExtras,
          {
            id: 'page-sheet-tools',
            extras: signal<AgentChatExtrasValue>({ frontendTools: tools }),
          },
          { id: 'page-sheet-tools' },
        );
      },
    },
    side,
  );
}

export const PageSheetPlugin = definePageSheetPlugin();

/** Placed in a side panel (`right`, `left`): the sheet there, a line per call here. */
export const pageSheetSidePlugin = (side: SidePlacement) =>
  definePageSheetPlugin(side);

export default PageSheetPlugin;
