/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The panel beside a live stage, one tab at a time: its Messages, then the
 * main actor's Document, Spreadsheet, Deck and Notebook. The tab bar is
 * Primer's `UnderlineNav`, drawn again only when a count or the open tab
 * changes, never on each event. Every panel stays mounted, the others
 * hidden: the list keeps its scroll and filter, a document its slide, and a
 * hidden document tab fetches nothing.
 *
 * @module components/teams/live/StagePanel
 */

import type { JSX, KeyboardEvent, MouseEvent } from 'react';
import { memo, useMemo, useState } from 'react';
import { UnderlineNav } from '@primer/react';
import {
  BookIcon,
  CommentDiscussionIcon,
  FileIcon,
  GraphIcon,
  TableIcon,
} from '@primer/octicons-react';
import { Box } from '@datalayer/primer-addons';
import type {
  StageFeedEntry,
  StageMemoryEntry,
  StageMemoryKind,
} from './stageLiveTypes';
import type { StageLiveState } from './stageLiveReducer';
import type { StageLiveSource } from './stageLiveSource';
import { StageMessages } from './StageMessages';
import {
  MEMORY_KINDS,
  MEMORY_KIND_ORDER,
  StageMemoryTab,
  useStageMemoryCache,
} from './StageMemory';

/** A tab of the panel. */
export type StagePanelTab = 'messages' | StageMemoryKind;

/** The tab bar's height, in pixels. */
const TAB_BAR = 48;

const TAB_ICONS: Readonly<Record<StagePanelTab, typeof FileIcon>> = {
  messages: CommentDiscussionIcon,
  document: FileIcon,
  spreadsheet: TableIcon,
  deck: GraphIcon,
  notebook: BookIcon,
};

type Counts = Readonly<Record<StageMemoryKind, number>>;

/** The tabs, drawn again only when the open one or a count changes. */
const StageTabs = memo(function StageTabs({
  current,
  counts,
  onChange,
}: {
  current: StagePanelTab;
  counts: Counts;
  onChange: (tab: StagePanelTab) => void;
}): JSX.Element {
  const select =
    (tab: StagePanelTab) =>
    (
      event: MouseEvent<HTMLAnchorElement> | KeyboardEvent<HTMLAnchorElement>,
    ) => {
      // The tabs are no links: the page's address stays.
      event.preventDefault();
      onChange(tab);
    };
  return (
    <UnderlineNav aria-label="Stage panel" sx={{ flexShrink: 0, px: 1 }}>
      <UnderlineNav.Item
        data-stage-tab="messages"
        icon={TAB_ICONS.messages}
        aria-current={current === 'messages' ? 'page' : undefined}
        onSelect={select('messages')}
      >
        Messages
      </UnderlineNav.Item>
      {MEMORY_KIND_ORDER.map(kind => (
        <UnderlineNav.Item
          key={kind}
          data-stage-tab={kind}
          icon={TAB_ICONS[kind]}
          counter={counts[kind] || undefined}
          aria-current={current === kind ? 'page' : undefined}
          onSelect={select(kind)}
        >
          {MEMORY_KINDS[kind].word}
        </UnderlineNav.Item>
      ))}
    </UnderlineNav>
  );
});

export interface StagePanelProps {
  state: StageLiveState;
  source: StageLiveSource;
  /** Who writes the documents, for their empty tabs: `the Cloud Ops Lead`. */
  owner: string;
  /** The line chosen, by its id. */
  selected: string | null;
  onSelect: (entry: StageFeedEntry) => void;
  /** Its height, in pixels: the stage's. */
  height: number;
  /** Take a reader with no account to sign in: offered under the main actor's work. Absent, not offered. */
  onSignIn?: () => void;
}

const NO_ITEMS: readonly StageMemoryEntry[] = [];

/** The messages and the main actor's work, a tab each. */
export function StagePanel({
  state,
  source,
  owner,
  selected,
  onSelect,
  height,
  onSignIn,
}: StagePanelProps): JSX.Element {
  const [tab, setTab] = useState<StagePanelTab>('messages');
  // Shared by the document tabs, for this episode of this stage.
  const cache = useStageMemoryCache(state.episode, source);
  // Each kind's items, again only when the memory changes.
  const byKind = useMemo(() => {
    const kinds: Record<StageMemoryKind, StageMemoryEntry[]> = {
      document: [],
      spreadsheet: [],
      deck: [],
      notebook: [],
    };
    for (const item of state.memory) {
      kinds[item.kind].push(item);
    }
    return kinds;
  }, [state.memory]);
  // What the episode wrote: an item that was there when it started is not
  // counted. The same counts, the same object: an item updated again draws no
  // tab again.
  const countsKey = MEMORY_KIND_ORDER.map(
    kind => byKind[kind].filter(item => !item.initial).length,
  ).join(',');
  const counts = useMemo<Counts>(() => {
    const [document, spreadsheet, deck, notebook] = countsKey
      .split(',')
      .map(Number);
    return { document, spreadsheet, deck, notebook };
  }, [countsKey]);
  const bodyHeight = height - TAB_BAR;
  return (
    <Box
      as="section"
      aria-label="Stage panel"
      data-stage-panel={tab}
      display="flex"
      flexDirection="column"
      height={height}
      minWidth={0}
      sx={{
        border: '1px solid',
        borderColor: 'border.default',
        borderRadius: 'card',
        bg: 'canvas.default',
        overflow: 'hidden',
        '& nav': { minHeight: TAB_BAR },
      }}
    >
      <StageTabs current={tab} counts={counts} onChange={setTab} />
      <Box
        data-stage-panel-body=""
        flex={1}
        minHeight={0}
        sx={{ display: tab === 'messages' ? 'block' : 'none' }}
        hidden={tab !== 'messages'}
      >
        <StageMessages
          state={state}
          selected={selected}
          onSelect={onSelect}
          height={bodyHeight}
        />
      </Box>
      {MEMORY_KIND_ORDER.map(kind => (
        <Box
          key={kind}
          as="section"
          aria-label={MEMORY_KINDS[kind].word}
          data-stage-memory={kind}
          flex={1}
          minHeight={0}
          sx={{ display: tab === kind ? 'block' : 'none' }}
          hidden={tab !== kind}
        >
          <StageMemoryTab
            kind={kind}
            items={byKind[kind].length ? byKind[kind] : NO_ITEMS}
            source={source}
            owner={owner}
            cache={cache}
            active={tab === kind}
            height={bodyHeight}
            onSignIn={onSignIn}
          />
        </Box>
      ))}
    </Box>
  );
}

export default StagePanel;
