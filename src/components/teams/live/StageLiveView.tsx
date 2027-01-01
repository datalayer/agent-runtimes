/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A live stage whole: the stage on the left (about 60%), and on the right
 * one panel of tabs: its messages, then the main actor's document,
 * spreadsheet, deck and notebook. A line of the messages clicked is shown on
 * the stage and opened whole over the page; closing it lets the line go.
 * Above the stage, the episode and its beat, and
 * whether the stage is live, or a replay. Starting (it was idle, or warms up for its next
 * episode), it says so in that line, the last episode shown. Waiting (its
 * day's budget used, or out of reach), it says so below the stage, the last
 * episode still shown underneath.
 *
 * @module components/teams/live/StageLiveView
 */

import type { JSX } from 'react';
import { useCallback, useMemo, useRef, useState } from 'react';
import { Box } from '@datalayer/primer-addons';
import type { StageFeedEntry } from './stageLiveTypes';
import { STAGE_WAITING_WORDS, type StageLive } from './useStageLive';
import {
  beatOf,
  type StageLiveStatus,
  type StageLiveWait,
} from './stageLiveReducer';
import { mix } from './useCastTones';
import { StageLiveGraph, type StageHighlight } from './StageLiveGraph';
import { useStageNames } from './StageMessages';
import { StagePanel } from './StagePanel';
import { StageEntryDialog } from './StageEntryDialog';
import { STAGE_GROUND } from './stageColors';

export interface StageLiveViewProps {
  live: StageLive;
  /** The market's colour. */
  accent: string;
  /** What the stage is called, for a screen reader: `AI Cloud Operations, live`. */
  label: string;
  /** The stage's height, in pixels; the panel beside it takes the same. */
  height?: number;
  /**
   * Take a reader with no account to sign in. The main actor's work opens in
   * editors the reader may change, in this browser only; with this, a link
   * under it offers to keep their own in a Space. Absent, no link.
   */
  onSignIn?: () => void;
}

/** Why the stage does not play now, in words. */
function WaitingWords({ wait }: { wait: StageLiveWait }): JSX.Element {
  return (
    <span data-stage-waiting-reason={wait.reason}>
      {STAGE_WAITING_WORDS[wait.reason]}
    </span>
  );
}

const STATUS_WORDS: Record<StageLiveStatus, string> = {
  connecting: 'Connecting',
  live: 'Live',
  starting: 'Starting',
  waiting: 'Waiting',
};

/** Said in place of "Live" when no agent runs: the episodes were written in advance. */
const REPLAY_WORD = 'Replay';

/** What the stage says of itself, above it. */
function StatusLine({
  live,
  accent,
}: {
  live: StageLive;
  accent: string;
}): JSX.Element {
  const { state, source } = live;
  const playing = state.status === 'live';
  return (
    <Box
      data-stage-status={state.status}
      display="flex"
      alignItems="center"
      px={3}
      sx={{
        gap: 2,
        height: 36,
        fontFamily: 'mono',
        fontSize: '11px',
        color: STAGE_GROUND.muted,
        borderBottom: `1px solid ${STAGE_GROUND.line}`,
      }}
    >
      <Box
        as="span"
        aria-hidden="true"
        sx={{ width: 8, height: 8, borderRadius: '50%', flexShrink: 0 }}
        style={{
          background: playing ? accent : STAGE_GROUND.muted,
          boxShadow: playing ? `0 0 8px ${accent}` : 'none',
        }}
      />
      <Box
        as="span"
        sx={{
          color: STAGE_GROUND.fg,
          textTransform: 'uppercase',
          letterSpacing: '0.12em',
        }}
      >
        {playing && source.replay ? REPLAY_WORD : STATUS_WORDS[state.status]}
      </Box>
      {state.episode ? <Box as="span">Episode {state.episode}</Box> : null}
      {state.status === 'starting' && state.waiting ? (
        <Box as="span" role="status" sx={{ color: STAGE_GROUND.fg }}>
          <WaitingWords wait={state.waiting} />
        </Box>
      ) : state.title ? (
        <Box
          as="span"
          sx={{
            color: STAGE_GROUND.fg,
            whiteSpace: 'nowrap',
            overflow: 'hidden',
            textOverflow: 'ellipsis',
          }}
        >
          {state.title}
        </Box>
      ) : null}
      {state.beat ? (
        <Box
          as="span"
          data-stage-beat={state.beat.id}
          sx={{
            ml: 'auto',
            whiteSpace: 'nowrap',
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            maxWidth: '45%',
          }}
        >
          {state.beat.cue}
        </Box>
      ) : null}
    </Box>
  );
}

/** The stage, and its panel of messages and documents. */
export function StageLiveView({
  live,
  accent,
  label,
  height = 460,
  onSignIn,
}: StageLiveViewProps): JSX.Element {
  const { state, source } = live;
  const [selected, setSelected] = useState<{
    entry: StageFeedEntry;
    beat: string | null;
  } | null>(null);
  // Read when a line is chosen, not on every event.
  const feed = useRef(state.feed);
  feed.current = state.feed;
  const onSelect = useCallback(
    (entry: StageFeedEntry) =>
      setSelected({ entry, beat: beatOf(feed.current, entry) }),
    [],
  );
  const onClose = useCallback(() => setSelected(null), []);
  const highlight = useMemo<StageHighlight>(
    () =>
      selected ? { from: selected.entry.from, to: selected.entry.to } : null,
    [selected],
  );
  const names = useStageNames(state);
  const main = state.cast.find(member => member.main);
  const stageHeight = height - 36;
  return (
    <Box
      data-stage-live=""
      data-stage-live-source={source.key}
      display="grid"
      sx={{ gap: 3 }}
    >
      <Box
        display="grid"
        sx={{ gap: 3, gridTemplateColumns: ['1fr', '1fr', '3fr 2fr'] }}
      >
        <Box
          position="relative"
          sx={{
            borderRadius: 'card',
            overflow: 'hidden',
            bg: STAGE_GROUND.bg,
            boxShadow: `0 24px 60px -28px ${mix(accent, 55)}, 0 0 0 1px ${STAGE_GROUND.line}`,
          }}
        >
          <StatusLine live={live} accent={accent} />
          <StageLiveGraph
            state={state}
            accent={accent}
            height={stageHeight}
            highlight={highlight}
            label={label}
          />
          {state.status === 'connecting' ? (
            <Box
              data-stage-waiting=""
              role="status"
              position="absolute"
              display="flex"
              alignItems="center"
              justifyContent="center"
              sx={{
                inset: 0,
                top: 36,
                bg: 'rgba(5, 7, 13, 0.72)',
                color: STAGE_GROUND.fg,
                fontFamily: 'mono',
                fontSize: 1,
                textAlign: 'center',
                px: 4,
              }}
            >
              Joining the stage…
            </Box>
          ) : null}
          {state.status === 'waiting' && state.waiting ? (
            // The last episode stays shown above the words.
            <Box
              data-stage-waiting=""
              role="status"
              position="absolute"
              sx={{
                left: 3,
                right: 3,
                bottom: 3,
                py: 2,
                px: 3,
                borderRadius: 'medium',
                bg: 'rgba(5, 7, 13, 0.82)',
                border: `1px solid ${STAGE_GROUND.line}`,
                color: STAGE_GROUND.fg,
                fontFamily: 'mono',
                fontSize: 0,
                textAlign: 'center',
              }}
            >
              <WaitingWords wait={state.waiting} />
            </Box>
          ) : null}
        </Box>
        <StagePanel
          state={state}
          source={source}
          owner={main ? `the ${main.name}` : 'the main actor'}
          selected={selected?.entry.id ?? null}
          onSelect={onSelect}
          height={height}
          onSignIn={onSignIn}
        />
      </Box>
      {selected ? (
        <StageEntryDialog
          entry={selected.entry}
          beat={selected.beat}
          names={names}
          onClose={onClose}
        />
      ) : null}
    </Box>
  );
}

export default StageLiveView;
