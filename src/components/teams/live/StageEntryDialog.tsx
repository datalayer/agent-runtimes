/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A line of a live stage's messages, opened whole in Primer's `Dialog`: for
 * a message, who wrote to whom, over what, when, in which episode and beat,
 * and its full text (the stage cuts it at 600 characters); for an action,
 * its caller, its target, the call, its status and outcome, how long it
 * took and the skill that made it. A message over A2A shows its payload
 * too — the request sent, or the task that answered it — folded until it
 * is opened, then printed once and copied whole. Escape and the close
 * button close it, and the focus goes back where it was.
 *
 * @module components/teams/live/StageEntryDialog
 */

import type { JSX, ReactNode, SyntheticEvent } from 'react';
import { memo, useMemo, useState } from 'react';
import { Dialog, IconButton } from '@primer/react';
import { CheckIcon, CopyIcon } from '@primer/octicons-react';
import { Box } from '@datalayer/primer-addons';
import type { StageA2APayload, StageFeedEntry } from './stageLiveTypes';
import { OUTCOME_COLORS, PROTOCOL_WORDS } from './stageColors';
import {
  StageAvatar,
  endName,
  stageTime,
  type StageNames,
} from './StageMessages';

/** What the stage cuts a message's text at, with `…`. */
const TEXT_LIMIT = 600;

export interface StageEntryDialogProps {
  entry: StageFeedEntry;
  /** The cue of the beat it was said in, when the feed still holds it. */
  beat: string | null;
  names: StageNames;
  onClose: () => void;
}

const DATE_TIME = new Intl.DateTimeFormat(undefined, {
  dateStyle: 'medium',
  timeStyle: 'medium',
});

function Chip({
  children,
  tone,
  mono = true,
}: {
  children: ReactNode;
  tone?: string;
  mono?: boolean;
}): JSX.Element {
  return (
    <Box
      as="span"
      display="inline-flex"
      alignItems="center"
      px={2}
      sx={{
        borderRadius: 'control',
        fontFamily: mono ? 'mono' : 'normal',
        fontSize: 0,
        lineHeight: '20px',
        bg: tone ? undefined : 'neutral.muted',
        color: 'fg.default',
      }}
      style={
        tone
          ? { background: `color-mix(in srgb, ${tone} 30%, transparent)` }
          : undefined
      }
    >
      {children}
    </Box>
  );
}

/** One fact of the line: its name, then what it is. */
function Fact({
  name,
  children,
}: {
  name: string;
  children: ReactNode;
}): JSX.Element {
  return (
    <>
      <Box as="dt" sx={{ color: 'fg.muted', fontSize: 0, pt: '2px' }}>
        {name}
      </Box>
      <Box as="dd" sx={{ m: 0, fontSize: 1, minWidth: 0 }}>
        {children}
      </Box>
    </>
  );
}

/** An end of the line: its avatar and its name. */
function End({ id, names }: { id: string; names: StageNames }): JSX.Element {
  return (
    <Box display="inline-flex" alignItems="center" sx={{ gap: 2, minWidth: 0 }}>
      <StageAvatar id={id} state={names} size={28} />
      <Box
        as="span"
        sx={{
          fontWeight: 'semibold',
          fontSize: 1,
          whiteSpace: 'nowrap',
          overflow: 'hidden',
          textOverflow: 'ellipsis',
        }}
      >
        {endName(id, names)}
      </Box>
    </Box>
  );
}

/** How long *Copied* stays, in milliseconds. */
const COPIED_MS = 1500;

/** What an A2A payload is, in a few words: the request, the task's state, a message, a refusal. */
export function a2aPayloadLabel(payload: StageA2APayload): string {
  if ('method' in payload) {
    return `${payload.method} request`;
  }
  if ('task' in payload) {
    return `Task · ${payload.task.status?.state ?? 'no status'}`;
  }
  if ('message' in payload) {
    return 'Message';
  }
  return 'Error';
}

/** The ids an A2A payload names: its context, its task, its message. */
function a2aIds(payload: StageA2APayload): [string, string][] {
  const message =
    'method' in payload
      ? payload.params.message
      : 'message' in payload
        ? payload.message
        : null;
  const ids: [string, string | undefined][] =
    'task' in payload
      ? [
          ['Context', payload.task.contextId],
          ['Task', payload.task.id],
        ]
      : message
        ? [
            ['Context', message.contextId],
            ['Task', message.taskId],
            ['Message', message.messageId],
          ]
        : [];
  return ids.filter((one): one is [string, string] => Boolean(one[1]));
}

/** The JSON, printed once it is opened, and copied whole. */
function A2AJson({ payload }: { payload: StageA2APayload }): JSX.Element {
  const json = useMemo(() => JSON.stringify(payload, null, 2), [payload]);
  const [copied, setCopied] = useState(false);
  const onCopy = async () => {
    try {
      await globalThis.navigator?.clipboard?.writeText(json);
      setCopied(true);
      setTimeout(() => setCopied(false), COPIED_MS);
    } catch {
      // The clipboard refused: the JSON is still on screen.
    }
  };
  return (
    <Box position="relative">
      <Box position="absolute" sx={{ top: 1, right: 1 }}>
        <IconButton
          aria-label={copied ? 'Copied' : 'Copy the A2A payload'}
          icon={copied ? CheckIcon : CopyIcon}
          size="small"
          variant="invisible"
          onClick={onCopy}
        />
      </Box>
      <Box
        as="pre"
        data-stage-entry-a2a-json=""
        m={0}
        p={3}
        sx={{
          borderRadius: 'medium',
          border: '1px solid',
          borderColor: 'border.default',
          bg: 'canvas.subtle',
          fontFamily: 'mono',
          fontSize: 0,
          lineHeight: 1.5,
          maxHeight: 320,
          overflow: 'auto',
        }}
      >
        {json}
      </Box>
    </Box>
  );
}

/** A message's A2A payload: folded, printed only once opened. */
function A2APayload({ payload }: { payload: StageA2APayload }): JSX.Element {
  const [open, setOpen] = useState(false);
  return (
    <Box
      as="details"
      data-stage-entry-a2a=""
      onToggle={(event: SyntheticEvent<HTMLElement>) =>
        setOpen(event.currentTarget.hasAttribute('open'))
      }
    >
      <Box
        as="summary"
        sx={{
          cursor: 'pointer',
          fontSize: 1,
          fontWeight: 'semibold',
          mb: open ? 2 : 0,
        }}
      >
        A2A payload{' '}
        <Box as="span" sx={{ color: 'fg.muted', fontWeight: 'normal' }}>
          · {a2aPayloadLabel(payload)}
        </Box>
      </Box>
      {open ? <A2AJson payload={payload} /> : null}
    </Box>
  );
}

/** A line of the stage, opened whole. */
export const StageEntryDialog = memo(function StageEntryDialog({
  entry,
  beat,
  names,
  onClose,
}: StageEntryDialogProps): JSX.Element {
  const isMessage = entry.type === 'message';
  return (
    <Dialog
      title={isMessage ? 'Message' : 'Action'}
      subtitle={
        <Box as="span" sx={{ fontVariantNumeric: 'tabular-nums' }}>
          {stageTime(entry.at)} · {PROTOCOL_WORDS[entry.over]} · Episode{' '}
          {entry.episode}
        </Box>
      }
      width="large"
      onClose={onClose}
    >
      <Box data-stage-entry={entry.id} display="grid" sx={{ gap: 3 }}>
        <Box display="flex" alignItems="center" flexWrap="wrap" sx={{ gap: 2 }}>
          <End id={entry.from} names={names} />
          {entry.to ? (
            <>
              <Box as="span" aria-label="to" sx={{ color: 'fg.muted' }}>
                →
              </Box>
              <End id={entry.to} names={names} />
            </>
          ) : null}
        </Box>
        {entry.type === 'message' ? (
          <Box
            data-stage-entry-text=""
            p={3}
            sx={{
              borderRadius: 'medium',
              border: '1px solid',
              borderColor: 'border.default',
              bg: 'canvas.subtle',
              fontSize: 1,
              lineHeight: 1.6,
              whiteSpace: 'pre-wrap',
              overflowWrap: 'anywhere',
            }}
          >
            {entry.text}
          </Box>
        ) : (
          <Box
            data-stage-entry-call=""
            px={3}
            py={2}
            sx={{
              borderRadius: 'medium',
              border: '1px solid',
              borderColor: 'border.default',
              bg: 'canvas.subtle',
              fontFamily: 'mono',
              fontSize: 1,
              overflowWrap: 'anywhere',
            }}
          >
            <Box as="span" sx={{ fontWeight: 'semibold' }}>
              {entry.method}
            </Box>{' '}
            {entry.target}
          </Box>
        )}
        <Box
          as="dl"
          display="grid"
          sx={{
            m: 0,
            gridTemplateColumns: 'max-content 1fr',
            columnGap: 3,
            rowGap: 2,
            alignItems: 'baseline',
          }}
        >
          <Fact name="Protocol">
            <Chip>{PROTOCOL_WORDS[entry.over]}</Chip>
          </Fact>
          <Fact name="Time">
            <Box
              as="time"
              dateTime={new Date(entry.at).toISOString()}
              sx={{ fontVariantNumeric: 'tabular-nums' }}
            >
              {DATE_TIME.format(entry.at)}
            </Box>
          </Fact>
          <Fact name="Episode">{entry.episode}</Fact>
          {beat ? <Fact name="Beat">{beat}</Fact> : null}
          {entry.type === 'action' ? (
            <>
              <Fact name="Caller">{endName(entry.from, names)}</Fact>
              <Fact name="Target">
                {entry.to ? endName(entry.to, names) : 'No prop'}
              </Fact>
              <Fact name="Status">
                <Chip>{String(entry.status)}</Chip>
              </Fact>
              <Fact name="Outcome">
                <Box as="span" data-stage-outcome={entry.outcome}>
                  <Chip tone={OUTCOME_COLORS[entry.outcome]}>
                    {entry.outcome}
                  </Chip>
                </Box>
              </Fact>
              <Fact name="Duration">
                <Box as="span" sx={{ fontVariantNumeric: 'tabular-nums' }}>
                  {entry.duration_ms.toLocaleString()} ms
                </Box>
              </Fact>
              {entry.skill ? (
                <Fact name="Skill">
                  <Chip>{entry.skill}</Chip>
                </Fact>
              ) : null}
            </>
          ) : (
            <>
              {entry.a2a
                ? a2aIds(entry.a2a).map(([name, id]) => (
                    <Fact key={name} name={name}>
                      <Box
                        as="span"
                        sx={{
                          fontFamily: 'mono',
                          fontSize: 0,
                          overflowWrap: 'anywhere',
                        }}
                      >
                        {id}
                      </Box>
                    </Fact>
                  ))
                : null}
              {entry.text.length >= TEXT_LIMIT && entry.text.endsWith('…') ? (
                <Fact name="Length">
                  <Box as="span" sx={{ color: 'fg.muted', fontSize: 0 }}>
                    Cut at {TEXT_LIMIT} characters by the stage.
                  </Box>
                </Fact>
              ) : null}
            </>
          )}
        </Box>
        {entry.type === 'message' && entry.a2a ? (
          <A2APayload payload={entry.a2a} />
        ) : null}
      </Box>
    </Dialog>
  );
});

export default StageEntryDialog;
