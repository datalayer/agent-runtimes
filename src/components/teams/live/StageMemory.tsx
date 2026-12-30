/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * What the main actor of a live stage writes as it works, one kind per tab
 * of the stage's panel: its documents, spreadsheets, decks and notebooks. A
 * tab opens the newest of its kind; when there are several, a row above lets
 * the reader pick another. An item opened is fetched then, by its id, and
 * kept in a cache the tabs share until it changes (its `updated_seq`); a tab
 * never shown fetches nothing, and a tab hidden again keeps what it shows.
 *
 * A document, a spreadsheet and a deck open in the Datalayer editors (the
 * docs editor, Cells, Decks), each loaded when its kind is first opened: the
 * reader edits a copy in this browser, never written anywhere. A newer
 * version from the agent replaces that copy, and the tab says so. A notebook
 * is read in the read-only notebook (`NotebookPreview`).
 *
 * @module components/teams/live/StageMemory
 */

import type { JSX } from 'react';
import {
  Suspense,
  lazy,
  memo,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import { Link } from '@primer/react';
import { Box } from '@datalayer/primer-addons';
import type { StageLiveSource } from './stageLiveSource';
import type {
  StageMemoryContent,
  StageMemoryEntry,
  StageMemoryKind,
} from './stageLiveTypes';
import { StageIcon } from './stageIcons';

const StageDocumentEditor = lazy(() => import('./StageDocumentEditor'));
const StageSheetEditor = lazy(() => import('./StageSheetEditor'));
const StageDeckEditor = lazy(() => import('./StageDeckEditor'));
const NotebookPreview = lazy(() => import('../NotebookPreview'));

/** What the tabs say under an item. */
export const STAGE_MEMORY_WORDS = {
  opening: 'Opening…',
  updated: 'The agent updated it: this is its new version.',
  signIn: 'Sign in to keep your own in a Space',
} as const;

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

/** The content of an item, in its editor; keyed by its version, so a newer one is a fresh copy. */
function Content({
  opened,
  height,
}: {
  opened: Extract<Opened, { status: 'ready' }>;
  /** The height it has, in pixels. */
  height: number;
}): JSX.Element {
  const { content, key } = opened;
  switch (content.kind) {
    case 'document':
      return (
        <StageDocumentEditor
          key={key}
          markdown={content.content}
          height={height}
        />
      );
    case 'spreadsheet':
      return <StageSheetEditor key={key} item={content} height={height} />;
    case 'deck':
      return <StageDeckEditor key={key} item={content} />;
    case 'notebook':
      return (
        <NotebookPreview
          notebook={content.content}
          title={content.title}
          maxHeight={height}
        />
      );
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
  /** Who writes them: `the Cloud Ops Lead`. */
  owner: string;
  cache: StageMemoryCache;
  /** Whether the tab is shown: a hidden one fetches nothing, and keeps what it showed. */
  active: boolean;
  /** Its height, in pixels: the item scrolls within. */
  height: number;
  /**
   * Take the reader to sign in, for a reader who has none: under the item, a
   * link to keep their own work in a Space. Absent, no link.
   */
  onSignIn?: () => void;
}

/**
 * The item a tab opens: the one shown while the tab is; the last one it
 * opened while it is hidden, so a hidden tab fetches nothing and keeps its
 * editor, and the reader's copy with it.
 */
function useTarget(
  shown: StageMemoryEntry | undefined,
  active: boolean,
): StageMemoryEntry | undefined {
  const last = useRef<StageMemoryEntry | undefined>(undefined);
  if (active) {
    last.current = shown;
  }
  return active ? shown : last.current;
}

/** Whether the item opened is a newer version of the one opened before it: the reader's copy was replaced. */
function useReplaced(opened: Opened | null): boolean {
  const readyKey = opened?.status === 'ready' ? opened.key : null;
  const before = useRef<string | null>(null);
  const [replaced, setReplaced] = useState(false);
  useEffect(() => {
    if (!readyKey) {
      return;
    }
    const previous = before.current;
    before.current = readyKey;
    const idOf = (key: string) => key.slice(0, key.lastIndexOf('@'));
    setReplaced(
      previous !== null &&
        previous !== readyKey &&
        idOf(previous) === idOf(readyKey),
    );
  }, [readyKey]);
  return replaced;
}

/** Under the item: that the agent replaced the reader's copy, and where to keep one's own. */
const FOOTER_HEIGHT = 32;

/** One kind of the main actor's work: the newest open, the others a click away. */
export const StageMemoryTab = memo(function StageMemoryTab({
  kind,
  items,
  source,
  owner,
  cache,
  active,
  height,
  onSignIn,
}: StageMemoryTabProps): JSX.Element {
  const [chosen, setChosen] = useState<string | null>(null);
  // The reader's pick while it exists; otherwise the newest, as it changes.
  const shown = items.find(item => item.id === chosen) ?? newestOf(items);
  const opened = useMemoryContent(useTarget(shown, active), source, cache);
  const replaced = useReplaced(opened);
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
  const footer = replaced || onSignIn !== undefined;
  // The item's own height: the panel's, less the picker, the footer and the padding.
  const contentHeight =
    height - pickerHeight - (footer ? FOOTER_HEIGHT : 0) - 2 * 16;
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
        {!opened || opened.status === 'loading' ? (
          active ? (
            <Muted>{STAGE_MEMORY_WORDS.opening}</Muted>
          ) : null
        ) : opened.status === 'failed' ? (
          <Box sx={{ color: 'danger.fg', fontSize: 0 }}>{opened.reason}</Box>
        ) : (
          <Suspense fallback={<Muted>{STAGE_MEMORY_WORDS.opening}</Muted>}>
            <Content opened={opened} height={contentHeight} />
          </Suspense>
        )}
      </Box>
      {footer ? (
        <Box
          data-stage-memory-footer=""
          display="flex"
          alignItems="center"
          px={3}
          height={FOOTER_HEIGHT}
          sx={{
            gap: 3,
            flexShrink: 0,
            fontSize: 0,
            color: 'fg.muted',
            borderTop: '1px solid',
            borderColor: 'border.muted',
            bg: 'canvas.subtle',
          }}
        >
          {replaced ? (
            <Box as="span" data-stage-memory-replaced="" sx={{ flex: 1 }}>
              {STAGE_MEMORY_WORDS.updated}
            </Box>
          ) : (
            <Box as="span" sx={{ flex: 1 }} />
          )}
          {onSignIn ? (
            <Link
              as="button"
              type="button"
              data-stage-memory-sign-in=""
              onClick={onSignIn}
              sx={{ fontSize: 0, whiteSpace: 'nowrap' }}
            >
              {STAGE_MEMORY_WORDS.signIn}
            </Link>
          ) : null}
        </Box>
      ) : null}
    </Box>
  );
});

export default StageMemoryTab;
