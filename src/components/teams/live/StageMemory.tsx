/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The main actor's memory on a live stage: the documents, spreadsheets,
 * notebooks and decks it writes as it works, read-only. The drawer lists
 * them as they are made; one opened is fetched then, by its id, and kept
 * until it changes (its `updated_seq`). A document is read as markdown
 * (`ChatMarkdown`), a notebook in the read-only notebook (`NotebookPreview`),
 * both loaded when one is first opened; a spreadsheet is a table and a deck
 * its slides, one at a time. The memory is the stage's, in memory: nothing
 * of it is kept in a space.
 *
 * @module components/teams/live/StageMemory
 */

import type { JSX } from 'react';
import { Suspense, lazy, useEffect, useRef, useState } from 'react';
import { Box } from '@datalayer/primer-addons';
import type { StageLiveSource } from './stageLiveSource';
import type {
  StageDeckContent,
  StageMemoryContent,
  StageMemoryEntry,
  StageMemoryKind,
  StageSpreadsheetContent,
} from './stageLiveTypes';
import type { StageLiveState } from './stageLiveReducer';
import { StageIcon } from './stageIcons';

const ChatMarkdown = lazy(() => import('../../../chat/messages/ChatMarkdown'));
const NotebookPreview = lazy(() => import('../NotebookPreview'));

/** Each kind's icon and word. */
export const MEMORY_KINDS: Readonly<
  Record<StageMemoryKind, { icon: string; word: string }>
> = {
  document: { icon: 'ScrollIcon', word: 'Document' },
  spreadsheet: { icon: 'DatasetIcon', word: 'Spreadsheet' },
  notebook: { icon: 'BooksIcon', word: 'Notebook' },
  deck: { icon: 'ChartIncreasingIcon', word: 'Deck' },
};

export interface StageMemoryProps {
  state: StageLiveState;
  source: StageLiveSource;
  /** Whose memory it is, in its title: `Sentinel's memory`. */
  owner: string;
  /** The open item's height, in pixels. */
  height?: number;
}

type Opened =
  | { status: 'loading'; key: string }
  | { status: 'ready'; key: string; content: StageMemoryContent }
  | { status: 'failed'; key: string; reason: string };

const keyOf = (entry: StageMemoryEntry): string =>
  `${entry.id}@${entry.updated_seq}`;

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
                p: 1,
                borderBottom: '1px solid',
                borderColor: 'border.default',
                bg: 'canvas.subtle',
                position: 'sticky',
                top: 0,
              }}
            >
              {column}
            </Box>
          ))}
        </tr>
      </thead>
      <tbody>
        {content.rows.map((row, at) => (
          <tr key={at}>
            {row.map((cell, column) => (
              <Box
                as="td"
                key={column}
                sx={{
                  p: 1,
                  borderBottom: '1px solid',
                  borderColor: 'border.muted',
                }}
              >
                {cell === null ? '' : String(cell)}
              </Box>
            ))}
          </tr>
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
  const slide = content.slides[Math.min(at, content.slides.length - 1)];
  if (!slide) {
    return <Box sx={{ color: 'fg.muted', fontSize: 1 }}>No slide yet.</Box>;
  }
  return (
    <Box display="grid" sx={{ gap: 2 }}>
      <Box
        data-stage-memory-slide={at}
        p={4}
        sx={{
          borderRadius: 2,
          border: '1px solid',
          borderColor: 'border.default',
          bg: 'canvas.subtle',
          aspectRatio: '16 / 7',
          display: 'grid',
          alignContent: 'center',
          gap: 2,
        }}
      >
        <Box as="h4" sx={{ m: 0, fontSize: 3, fontWeight: 'semibold' }}>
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
        sx={{ gap: 2, fontSize: 0, color: 'fg.muted' }}
      >
        <button
          type="button"
          onClick={() => setAt(Math.max(0, at - 1))}
          disabled={at === 0}
        >
          Previous
        </button>
        <span>
          {at + 1} of {content.slides.length}
        </span>
        <button
          type="button"
          onClick={() => setAt(Math.min(content.slides.length - 1, at + 1))}
          disabled={at >= content.slides.length - 1}
        >
          Next
        </button>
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
          maxHeight={height - 16}
        />
      );
    case 'deck':
      return <Deck content={content.content} />;
  }
}

/** The main actor's memory, read-only. */
export function StageMemory({
  state,
  source,
  owner,
  height = 320,
}: StageMemoryProps): JSX.Element {
  const [openId, setOpenId] = useState<string | null>(null);
  const [opened, setOpened] = useState<Opened | null>(null);
  // What was fetched, by id and change: an item read again is not fetched again.
  const cache = useRef(new Map<string, StageMemoryContent>());
  const entry = openId
    ? state.memory.find(one => one.id === openId)
    : undefined;
  const key = entry ? keyOf(entry) : null;

  useEffect(() => {
    if (!entry || !key) {
      setOpened(null);
      return undefined;
    }
    const known = cache.current.get(key);
    if (known) {
      setOpened({ status: 'ready', key, content: known });
      return undefined;
    }
    const aborts = new AbortController();
    setOpened({ status: 'loading', key });
    source.memory(entry.id, aborts.signal).then(
      content => {
        cache.current.set(key, content);
        setOpened({ status: 'ready', key, content });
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
  }, [key, source]);

  return (
    <Box
      as="section"
      aria-label={`${owner}'s memory`}
      data-stage-memory=""
      sx={{
        border: '1px solid',
        borderColor: 'border.default',
        borderRadius: 2,
        bg: 'canvas.default',
        overflow: 'hidden',
      }}
    >
      <Box
        display="flex"
        alignItems="center"
        px={2}
        py={2}
        sx={{
          gap: 2,
          flexWrap: 'wrap',
          borderBottom: openId ? '1px solid' : 0,
          borderColor: 'border.default',
        }}
      >
        <Box as="h3" sx={{ m: 0, fontSize: 1, fontWeight: 'semibold', mr: 2 }}>
          {owner}&apos;s memory
          <Box
            as="span"
            sx={{ ml: 1, color: 'fg.muted', fontWeight: 'normal', fontSize: 0 }}
          >
            read-only, in memory only
          </Box>
        </Box>
        {state.memory.length === 0 ? (
          <Box as="span" sx={{ color: 'fg.muted', fontSize: 0 }}>
            Nothing written yet.
          </Box>
        ) : (
          state.memory.map(item => (
            <Box
              key={item.id}
              as="button"
              type="button"
              data-stage-memory-item={item.id}
              data-stage-memory-kind={item.kind}
              aria-pressed={item.id === openId}
              onClick={() => setOpenId(item.id === openId ? null : item.id)}
              display="inline-flex"
              alignItems="center"
              sx={{
                gap: 1,
                px: 2,
                py: 1,
                font: 'inherit',
                fontSize: 0,
                borderRadius: 2,
                border: '1px solid',
                borderColor:
                  item.id === openId ? 'accent.emphasis' : 'border.default',
                bg: item.id === openId ? 'accent.subtle' : 'canvas.subtle',
                color: 'fg.default',
                cursor: 'pointer',
              }}
              title={`${MEMORY_KINDS[item.kind].word}: ${item.title}`}
            >
              <StageIcon name={MEMORY_KINDS[item.kind].icon} size={14} />
              {item.title}
            </Box>
          ))
        )}
      </Box>
      {openId ? (
        <Box
          p={2}
          data-stage-memory-open={openId}
          sx={{ maxHeight: height, overflow: 'auto' }}
        >
          {!opened || opened.status === 'loading' ? (
            <Box sx={{ color: 'fg.muted', fontSize: 0 }}>Opening…</Box>
          ) : opened.status === 'failed' ? (
            <Box sx={{ color: 'danger.fg', fontSize: 0 }}>{opened.reason}</Box>
          ) : (
            <Suspense
              fallback={
                <Box sx={{ color: 'fg.muted', fontSize: 0 }}>Opening…</Box>
              }
            >
              <Content content={opened.content} height={height} />
            </Suspense>
          )}
        </Box>
      ) : null}
    </Box>
  );
}

export default StageMemory;
