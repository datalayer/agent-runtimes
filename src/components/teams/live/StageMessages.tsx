/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * What a live stage says, line by line, the newest on top: each message and
 * each action from one avatar to another, with how it travelled (A2A, UCP,
 * MCP, HTTP) and, for an action, its outcome. A line clicked is shown on the
 * graph (`onSelect`); a second click lets it go. A filter keeps the lines of
 * one actor. The list is virtualized: only the rows in view are drawn,
 * whatever the feed holds (at most 200).
 *
 * @module components/teams/live/StageMessages
 */

import type { ChangeEvent, JSX, UIEvent } from 'react';
import { memo, useMemo, useState } from 'react';
import { Box } from '@datalayer/primer-addons';
import {
  STAGE_AUDIENCE,
  type StageCastMember,
  type StageFeedEntry,
} from './stageLiveTypes';
import { useCastTones } from './useCastTones';
import type { StageLiveState } from './stageLiveReducer';
import { StageIcon } from './stageIcons';
import { OUTCOME_COLORS, PROTOCOL_WORDS } from './stageColors';

/** A row's height, in pixels: every row the same, so the list draws only what is in view. */
export const STAGE_MESSAGE_ROW = 64;
/** Rows drawn above and below the view. */
const OVERSCAN = 4;

export interface StageMessagesProps {
  state: StageLiveState;
  /** The line shown on the graph, by its id. */
  selected: string | null;
  onSelect: (entry: StageFeedEntry | null) => void;
  /** Its height, in pixels: the list scrolls within. */
  height: number;
}

/** The rows in view: the first and the last, with a few around them. */
export function rowsInView(
  scrollTop: number,
  height: number,
  count: number,
): { first: number; last: number } {
  const first = Math.max(
    0,
    Math.floor(scrollTop / STAGE_MESSAGE_ROW) - OVERSCAN,
  );
  const last = Math.min(
    count,
    Math.ceil((scrollTop + height) / STAGE_MESSAGE_ROW) + OVERSCAN,
  );
  return { first, last };
}

/** What a line says: the message's words, or the action's call and outcome. */
export const entryText = (entry: StageFeedEntry): string =>
  entry.type === 'message' ? entry.text : `${entry.method} ${entry.target}`;

/** Who and what a line names: the cast, their colours and the props, which change seldom. */
type StageNames = Pick<StageLiveState, 'castById' | 'props'> & {
  tones: Readonly<Record<string, string>>;
};

/** What a line calls one of its ends: the audience, a member, a prop. */
export function endName(
  id: string,
  names: Pick<StageNames, 'castById' | 'props'>,
): string {
  if (id === STAGE_AUDIENCE) {
    return 'Audience';
  }
  return names.castById[id]?.name ?? names.props[id]?.label ?? id;
}

function Avatar({ id, state }: { id: string; state: StageNames }): JSX.Element {
  if (id === STAGE_AUDIENCE) {
    // The audience says the cues: a small chip, no face.
    return (
      <Box
        as="span"
        data-stage-audience=""
        flexShrink={0}
        px={1}
        sx={{
          borderRadius: 2,
          border: '1px solid',
          borderColor: 'border.default',
          bg: 'canvas.subtle',
          color: 'fg.muted',
          fontSize: '10px',
          lineHeight: '18px',
        }}
      >
        Audience
      </Box>
    );
  }
  const member: StageCastMember | undefined = state.castById[id];
  const prop = member ? undefined : state.props[id];
  const icon = member?.icon ?? prop?.icon;
  return (
    <Box
      as="span"
      title={endName(id, state)}
      display="inline-flex"
      alignItems="center"
      justifyContent="center"
      flexShrink={0}
      width={22}
      height={22}
      borderRadius={member ? '50%' : 1}
      style={{
        border: `1.5px solid ${member ? state.tones[member.id] : 'var(--borderColor-default)'}`,
        background: 'var(--bgColor-default)',
      }}
    >
      {icon ? <StageIcon name={icon} size={14} /> : null}
    </Box>
  );
}

const Row = memo(function Row({
  entry,
  state,
  top,
  selected,
  onSelect,
}: {
  entry: StageFeedEntry;
  state: StageNames;
  top: number;
  selected: boolean;
  onSelect: (entry: StageFeedEntry | null) => void;
}): JSX.Element {
  const from = endName(entry.from, state);
  // An action that hit no prop names its caller alone.
  const to = entry.to ? endName(entry.to, state) : '';
  return (
    <Box
      as="button"
      type="button"
      data-stage-message={entry.id}
      data-stage-message-type={entry.type}
      aria-pressed={selected}
      onClick={() => onSelect(selected ? null : entry)}
      position="absolute"
      left={0}
      right={0}
      height={STAGE_MESSAGE_ROW}
      display="grid"
      px={2}
      py={1}
      textAlign="left"
      sx={{
        top,
        gridTemplateColumns: 'auto 1fr',
        columnGap: 2,
        alignContent: 'center',
        border: 0,
        borderBottom: '1px solid',
        borderColor: 'border.muted',
        bg: selected ? 'accent.subtle' : 'transparent',
        cursor: 'pointer',
        font: 'inherit',
        color: 'fg.default',
        '&:hover': { bg: selected ? 'accent.subtle' : 'canvas.subtle' },
        '&:focus-visible': {
          outline: '2px solid',
          outlineColor: 'accent.fg',
          outlineOffset: -2,
        },
      }}
    >
      <Box
        display="flex"
        alignItems="center"
        sx={{ gap: '2px' }}
        aria-hidden="true"
      >
        <Avatar id={entry.from} state={state} />
        {entry.to ? (
          <>
            <Box as="span" sx={{ color: 'fg.muted', fontSize: 0 }}>
              →
            </Box>
            <Avatar id={entry.to} state={state} />
          </>
        ) : null}
      </Box>
      <Box minWidth={0}>
        <Box
          display="flex"
          alignItems="center"
          sx={{ gap: 1, fontSize: 0, lineHeight: '18px' }}
        >
          <Box
            as="span"
            sx={{
              fontWeight: 'semibold',
              whiteSpace: 'nowrap',
              overflow: 'hidden',
              textOverflow: 'ellipsis',
            }}
          >
            {to ? `${from} → ${to}` : from}
          </Box>
          <Box
            as="span"
            data-stage-protocol={entry.over}
            sx={{
              px: 1,
              borderRadius: 1,
              fontFamily: 'mono',
              fontSize: '10px',
              bg: 'neutral.muted',
              color: 'fg.muted',
              flexShrink: 0,
            }}
          >
            {PROTOCOL_WORDS[entry.over]}
          </Box>
          {entry.type === 'action' ? (
            <Box
              as="span"
              data-stage-outcome={entry.outcome}
              sx={{
                px: 1,
                borderRadius: 1,
                fontFamily: 'mono',
                fontSize: '10px',
                flexShrink: 0,
                color: 'fg.default',
              }}
              style={{
                background: `color-mix(in srgb, ${OUTCOME_COLORS[entry.outcome]} 30%, transparent)`,
              }}
            >
              {entry.outcome}
            </Box>
          ) : null}
        </Box>
        <Box
          style={{
            display: '-webkit-box',
            WebkitLineClamp: 2,
            WebkitBoxOrient: 'vertical',
            overflow: 'hidden',
          }}
          sx={{
            fontSize: 0,
            lineHeight: '16px',
            color: 'fg.muted',
            fontFamily: entry.type === 'action' ? 'mono' : 'normal',
          }}
          title={entryText(entry)}
        >
          {entryText(entry)}
        </Box>
      </Box>
    </Box>
  );
});

/** The feed of a live stage. */
export function StageMessages({
  state,
  selected,
  onSelect,
  height,
}: StageMessagesProps): JSX.Element {
  const [actor, setActor] = useState('');
  const [scrollTop, setScrollTop] = useState(0);
  const entries = useMemo(() => {
    const kept = actor
      ? state.feed.filter(entry => entry.from === actor || entry.to === actor)
      : state.feed;
    return [...kept].reverse();
  }, [state.feed, actor]);
  // The rows are drawn again when a name or a prop changes, not on every event.
  const tones = useCastTones(state.cast);
  const names = useMemo<StageNames>(
    () => ({ castById: state.castById, props: state.props, tones }),
    [state.castById, state.props, tones],
  );
  const listHeight = height - 44;
  const { first, last } = rowsInView(scrollTop, listHeight, entries.length);
  return (
    <Box
      as="section"
      aria-label="Messages"
      data-stage-messages=""
      display="flex"
      flexDirection="column"
      height={height}
      minWidth={0}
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
        justifyContent="space-between"
        px={2}
        height={44}
        sx={{
          gap: 2,
          borderBottom: '1px solid',
          borderColor: 'border.default',
          flexShrink: 0,
        }}
      >
        <Box as="h3" sx={{ m: 0, fontSize: 1, fontWeight: 'semibold' }}>
          Messages
          <Box
            as="span"
            sx={{ ml: 1, color: 'fg.muted', fontWeight: 'normal', fontSize: 0 }}
          >
            {entries.length}
          </Box>
        </Box>
        <Box
          as="label"
          display="flex"
          alignItems="center"
          sx={{ gap: 1, fontSize: 0, color: 'fg.muted' }}
        >
          Actor
          <Box
            as="select"
            value={actor}
            data-stage-messages-filter=""
            onChange={(event: ChangeEvent<HTMLElement>) => {
              setActor((event.target as HTMLSelectElement).value);
              setScrollTop(0);
            }}
            sx={{
              font: 'inherit',
              fontSize: 0,
              color: 'fg.default',
              bg: 'canvas.default',
              border: '1px solid',
              borderColor: 'border.default',
              borderRadius: 1,
              px: 1,
              py: '2px',
            }}
          >
            <option value="">Everyone</option>
            {state.cast.map(member => (
              <option key={member.id} value={member.id}>
                {member.name}
              </option>
            ))}
          </Box>
        </Box>
      </Box>
      <Box
        role="list"
        data-stage-messages-list=""
        position="relative"
        flex={1}
        overflowY="auto"
        onScroll={(event: UIEvent<HTMLDivElement>) =>
          setScrollTop(event.currentTarget.scrollTop)
        }
      >
        {entries.length === 0 ? (
          <Box p={3} sx={{ color: 'fg.muted', fontSize: 1 }}>
            No message yet.
          </Box>
        ) : (
          <Box position="relative" height={entries.length * STAGE_MESSAGE_ROW}>
            {entries.slice(first, last).map((entry, index) => (
              <Box key={entry.id} role="listitem">
                <Row
                  entry={entry}
                  state={names}
                  top={(first + index) * STAGE_MESSAGE_ROW}
                  selected={entry.id === selected}
                  onSelect={onSelect}
                />
              </Box>
            ))}
          </Box>
        )}
      </Box>
    </Box>
  );
}

export default StageMessages;
