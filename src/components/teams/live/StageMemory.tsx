/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * What the main actor of a live stage writes as it works, one kind per tab
 * of the stage's panel: its documents, spreadsheets, decks and notebooks,
 * read-only. A tab opens the newest of its kind; when there are several, a
 * row above lets the reader pick another. An item opened is fetched then,
 * by its id, and kept in a cache the tabs share until it changes (its
 * `updated_seq`); a tab not shown fetches nothing. A document is read as
 * markdown (`ChatMarkdown`), a notebook in the read-only notebook
 * (`NotebookPreview`), both loaded when one is first opened; a spreadsheet
 * is a table and a deck its slides, one at a time.
 *
 * @module components/teams/live/StageMemory
 */

import type { JSX } from 'react';
import { Suspense, lazy, memo, useEffect, useMemo, useState } from 'react';
import { IconButton } from '@primer/react';
import { ChevronLeftIcon, ChevronRightIcon } from '@primer/octicons-react';
import { Box } from '@datalayer/primer-addons';
import type { StageLiveSource } from './stageLiveSource';
import type {
  StageDeckContent,
  StageMemoryContent,
  StageMemoryEntry,
  StageMemoryKind,
  StageSpreadsheetContent,
} from './stageLiveTypes';
import { StageIcon } from './stageIcons';

const ChatMarkdown = lazy(() => import('../../../chat/messages/ChatMarkdown'));
const NotebookPreview = lazy(() => import('../NotebookPreview'));

/** Each kind's icon, its word, and what the main actor does to make one. */
export const MEMORY_KINDS: Readonly<
  Record<StageMemoryKind, { icon: string; word: string; makes: string }>
> = {
  document: { icon: 'ScrollIcon', word: 'Document', makes: 'writes' },
  spreadsheet: { icon: 'DatasetIcon', word: 'Spreadsheet', makes: 'fills' },
  deck: { icon: 'ChartIncreasingIcon', word: 'Deck', makes: 'builds' },
  notebook: { icon: 'BooksIcon', word: 'Notebook', makes: 'runs' },
};

/** The kinds, in the order of the panel's tabs. */
export const MEMORY_KIND_ORDER: readonly StageMemoryKind[] = [
  'document',
  'spreadsheet',
  'deck',
  'notebook',
];

/** What the tabs fetched, by `<id>@<updated_seq>`: an item read again is not fetched again. */
export type StageMemoryCache = Map<string, StageMemoryContent>;

/**
 * The cache the tabs share, for one episode of one stage: a new episode or
 * another stage starts an empty one, so the revisions the runtime cleared
 * are not kept for as long as the panel is open.
 */
export function useStageMemoryCache(
  episode: number,
  source: StageLiveSource,
): StageMemoryCache {
  // eslint-disable-next-line react-hooks/exhaustive-deps
  return useMemo<StageMemoryCache>(() => new Map(), [episode, source]);
}

const keyOf = (entry: StageMemoryEntry): string =>
  `${entry.id}@${entry.updated_seq}`;

/** The newest item: the one changed last. */
export const newestOf = (
  items: readonly StageMemoryEntry[],
): StageMemoryEntry | undefined =>
  items.reduce<StageMemoryEntry | undefined>(
    (newest, item) =>
      !newest || item.updated_seq > newest.updated_seq ? item : newest,
    undefined,
  );

type Opened =
  | { status: 'loading'; key: string }
  | { status: 'ready'; key: string; content: StageMemoryContent }
  | { status: 'failed'; key: string; reason: string };

/** An item's content: from the cache, or fetched by its id; none for no item. */
function useMemoryContent(
  entry: StageMemoryEntry | undefined,
  source: StageLiveSource,
  cache: StageMemoryCache,
): Opened | null {
  const key = entry ? keyOf(entry) : null;
  const [opened, setOpened] = useState<Opened | null>(null);
  useEffect(() => {
    if (!entry || !key) {
      setOpened(null);
      return undefined;
    }
    const known = cache.get(key);
    if (known) {
      setOpened({ status: 'ready', key, content: known });
      return undefined;
    }
    const aborts = new AbortController();
    setOpened({ status: 'loading', key });
    source.memory(entry.id, aborts.signal).then(
      content => {
        cache.set(key, content);
        if (!aborts.signal.aborted) {
          setOpened({ status: 'ready', key, content });
        }
      },
      error => {
        if (!aborts.signal.aborted) {
          setOpened({
            status: 'failed',
            key,
            reason: (error as Error).message,
          });
        }
      },
    );
    return () => aborts.abort();
    // `entry` is read through its key: the same key, the same item.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, source, cache]);
  // A content of another item, still shown while the next one loads, is not shown.
  return opened && opened.key === key ? opened : null;
}

function Spreadsheet({
  content,
}: {
  content: StageSpreadsheetContent['content'];
}): JSX.Element {
  return (
    <Box
      as="table"
      sx={{
        borderCollapse: 'collapse',
        fontSize: 0,
        width: '100%',
        fontFamily: 'mono',
        fontVariantNumeric: 'tabular-nums',
      }}
    >
      <thead>
        <tr>
          {content.columns.map(column => (
            <Box
              as="th"
              key={column}
              sx={{
                textAlign: 'left',
                px: 2,
                py: 1,
                fontWeight: 'semibold',
                color: 'fg.muted',
                borderBottom: '1px solid',
                borderColor: 'border.default',
                bg: 'canvas.subtle',
                position: 'sticky',
                top: 0,
                whiteSpace: 'nowrap',
              }}
            >
              {column}
            </Box>
          ))}
        </tr>
      </thead>
      <tbody>
        {content.rows.map((row, at) => (
          <Box as="tr" key={at} sx={{ '&:hover': { bg: 'canvas.subtle' } }}>
            {row.map((cell, column) => (
              <Box
                as="td"
                key={column}
                sx={{
                  px: 2,
                  py: 1,
                  borderBottom: '1px solid',
                  borderColor: 'border.muted',
                  textAlign: typeof cell === 'number' ? 'right' : 'left',
                }}
              >
                {cell === null ? '' : String(cell)}
              </Box>
            ))}
          </Box>
        ))}
      </tbody>
    </Box>
  );
}

function Deck({
  content,
}: {
  content: StageDeckContent['content'];
}): JSX.Element {
  const [at, setAt] = useState(0);
  const shown = Math.min(at, content.slides.length - 1);
  const slide = content.slides[shown];
  if (!slide) {
    return <Box sx={{ color: 'fg.muted', fontSize: 1 }}>No slide yet.</Box>;
  }
  return (
    <Box display="grid" sx={{ gap: 2 }}>
      <Box
        data-stage-memory-slide={shown}
        p={4}
        sx={{
          borderRadius: 'medium',
          border: '1px solid',
          borderColor: 'border.default',
          bg: 'canvas.subtle',
          aspectRatio: '16 / 9',
          display: 'grid',
          alignContent: 'center',
          gap: 2,
          overflow: 'hidden',
        }}
      >
        <Box
          as="h4"
          sx={{ m: 0, fontSize: 3, fontWeight: 'semibold', lineHeight: 1.25 }}
        >
          {slide.title}
        </Box>
        <Box
          as="p"
          sx={{ m: 0, fontSize: 1, color: 'fg.muted', whiteSpace: 'pre-wrap' }}
        >
          {slide.body}
        </Box>
      </Box>
      <Box
        display="flex"
        alignItems="center"
        justifyContent="center"
        sx={{ gap: 2, fontSize: 0, color: 'fg.muted' }}
      >
        <IconButton
          icon={ChevronLeftIcon}
          aria-label="Previous slide"
          size="small"
          variant="invisible"
          onClick={() => setAt(Math.max(0, shown - 1))}
          disabled={shown === 0}
        />
        <Box as="span" sx={{ fontVariantNumeric: 'tabular-nums' }}>
          {shown + 1} / {content.slides.length}
        </Box>
        <IconButton
          icon={ChevronRightIcon}
          aria-label="Next slide"
          size="small"
          variant="invisible"
          onClick={() => setAt(Math.min(content.slides.length - 1, shown + 1))}
          disabled={shown >= content.slides.length - 1}
        />
      </Box>
    </Box>
  );
}

function Content({
  content,
  height,
}: {
  content: StageMemoryContent;
  height: number;
}): JSX.Element {
  switch (content.kind) {
    case 'document':
      return <ChatMarkdown text={content.content} density="compact" />;
    case 'spreadsheet':
      return <Spreadsheet content={content.content} />;
    case 'notebook':
      return (
        <NotebookPreview
          notebook={content.content}
          title={content.title}
          maxHeight={height - 24}
        />
      );
    case 'deck':
      return <Deck content={content.content} />;
  }
}

const Muted = ({ children }: { children: string }): JSX.Element => (
  <Box sx={{ color: 'fg.muted', fontSize: 0 }}>{children}</Box>
);

export interface StageMemoryTabProps {
  kind: StageMemoryKind;
  /** The main actor's items of this kind, in the order they were made. */
  items: readonly StageMemoryEntry[];
  source: StageLiveSource;
  /** Who writes them: `the SOC Lead`. */
  owner: string;
  cache: StageMemoryCache;
  /** Whether the tab is shown: a hidden one fetches nothing. */
  active: boolean;
  /** Its height, in pixels: the item scrolls within. */
  height: number;
}

/** One kind of the main actor's work: the newest open, the others a click away. */
export const StageMemoryTab = memo(function StageMemoryTab({
  kind,
  items,
  source,
  owner,
  cache,
  active,
  height,
}: StageMemoryTabProps): JSX.Element {
  const [chosen, setChosen] = useState<string | null>(null);
  // The reader's pick while it exists; otherwise the newest, as it changes.
  const shown = items.find(item => item.id === chosen) ?? newestOf(items);
  const opened = useMemoryContent(active ? shown : undefined, source, cache);
  const { icon, word, makes } = MEMORY_KINDS[kind];
  if (!shown) {
    return (
      <Box
        data-stage-memory-empty={kind}
        display="flex"
        flexDirection="column"
        alignItems="center"
        justifyContent="center"
        height={height}
        px={4}
        sx={{ gap: 2, textAlign: 'center' }}
      >
        <Box
          display="inline-flex"
          alignItems="center"
          justifyContent="center"
          width={44}
          height={44}
          sx={{
            borderRadius: 'medium',
            border: '1px dashed',
            borderColor: 'border.default',
            bg: 'canvas.subtle',
            opacity: 0.85,
          }}
        >
          <StageIcon name={icon} size={22} />
        </Box>
        <Box sx={{ fontSize: 1, fontWeight: 'semibold', color: 'fg.default' }}>
          No {word.toLowerCase()} yet
        </Box>
        <Box sx={{ fontSize: 0, color: 'fg.muted', maxWidth: 280 }}>
          {owner.charAt(0).toUpperCase() + owner.slice(1)} {makes} one as the
          episode goes.
        </Box>
      </Box>
    );
  }
  const pickerHeight = 44;
  return (
    <Box display="flex" flexDirection="column" height={height}>
      <Box
        role="group"
        aria-label={`${word}s`}
        display="flex"
        alignItems="center"
        px={2}
        height={pickerHeight}
        sx={{
          gap: 1,
          flexShrink: 0,
          overflowX: 'auto',
          borderBottom: '1px solid',
          borderColor: 'border.muted',
          scrollbarWidth: 'none',
        }}
      >
        {items.map(item => {
          const open = item.id === shown.id;
          return (
            <Box
              key={item.id}
              as="button"
              type="button"
              data-stage-memory-item={item.id}
              data-stage-memory-kind={item.kind}
              aria-pressed={open}
              onClick={() => setChosen(item.id)}
              display="inline-flex"
              alignItems="center"
              sx={{
                gap: 1,
                px: 2,
                height: 28,
                flexShrink: 0,
                font: 'inherit',
                fontSize: 0,
                fontWeight: open ? 'semibold' : 'normal',
                borderRadius: 'control',
                border: '1px solid',
                borderColor: open ? 'accent.muted' : 'transparent',
                bg: open ? 'accent.subtle' : 'transparent',
                color: open ? 'fg.default' : 'fg.muted',
                cursor: 'pointer',
                whiteSpace: 'nowrap',
                '&:hover': { bg: open ? 'accent.subtle' : 'canvas.subtle' },
                '&:focus-visible': {
                  outline: '2px solid',
                  outlineColor: 'accent.fg',
                  outlineOffset: -2,
                },
              }}
              title={`${word}: ${item.title}`}
            >
              <StageIcon name={icon} size={14} />
              {item.title}
            </Box>
          );
        })}
      </Box>
      <Box
        p={3}
        data-stage-memory-open={shown.id}
        flex={1}
        minHeight={0}
        sx={{ overflow: 'auto' }}
      >
        {!active ? null : !opened || opened.status === 'loading' ? (
          <Muted>Opening…</Muted>
        ) : opened.status === 'failed' ? (
          <Box sx={{ color: 'danger.fg', fontSize: 0 }}>{opened.reason}</Box>
        ) : (
          <Suspense fallback={<Muted>Opening…</Muted>}>
            <Content content={opened.content} height={height - pickerHeight} />
          </Suspense>
        )}
      </Box>
    </Box>
  );
});

export default StageMemoryTab;
