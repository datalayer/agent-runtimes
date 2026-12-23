/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The thread's `⋯` menu, drawn from the `agent.session.action` registry:
 * the entries that apply to the session as it stands, read when
 * the menu opens; an entry's `when` hides what does not apply.
 *
 * A session that cannot be read is said, never waited on: the runtime's
 * sentence under *The session could not be read*; and a thread the runtime
 * holds no session of yet — a visit before its first message — is not
 * asked for at all, and says so.
 *
 * @module agents/plugins/chat/SessionActionsMenu
 */

import type { JSX } from 'react';
import { useCallback, useEffect, useRef, useState } from 'react';
import {
  ActionList,
  ActionMenu,
  Button,
  IconButton,
  Label,
  Text,
} from '@primer/react';
import { KebabHorizontalIcon } from '@primer/octicons-react';
import { Dialog } from '@primer/react/experimental';
import { Box } from '@datalayer/primer-addons';
import { useContributions } from '@datalayer/reactor/react';
import {
  AgentSessionAction,
  sessionActionsFor,
  type SessionActionContext,
  type SessionPanel,
  type SessionFacts,
} from '../../core';
import {
  sessionLineageSaid,
  sessionStateSaid,
} from '../../../portable/activity';

/**
 * What the thread's header says of its session: its state
 * with the turn phase — *Open · answering*, *Paused*, *Ended* — and where it
 * comes from — *Cloned from e67a52b2 at turn 2*, *Imported from a file…* —
 * as the record says them. Nothing while the session is not read.
 */
export function SessionStateLine({
  facts,
}: {
  facts: SessionFacts | undefined;
}): JSX.Element | null {
  if (!facts) {
    return null;
  }
  const lineage = sessionLineageSaid(facts);
  return (
    <Box
      display="inline-flex"
      alignItems="center"
      gap={2}
      data-session-state={facts.state}
    >
      <Label
        size="small"
        variant={
          facts.state === 'open'
            ? 'accent'
            : facts.state === 'paused'
              ? 'attention'
              : 'secondary'
        }
      >
        {sessionStateSaid(facts)}
      </Label>
      {lineage ? (
        <Text sx={{ fontSize: 0, color: 'fg.muted' }} data-session-lineage="">
          {lineage}
        </Text>
      ) : null}
    </Box>
  );
}

/**
 * The entries offered on a turn's row: *Clone from here*, naming
 * the turn. Drawn under the person's message of that turn; nothing while
 * the session is not read or nothing applies.
 */
export function TurnActions({
  facts,
  turn,
  context,
}: {
  facts: SessionFacts | undefined;
  /** The person's turn the row belongs to. */
  turn: number;
  context: SessionActionContext;
}): JSX.Element | null {
  const entries = useContributions(AgentSessionAction);
  const applicable = sessionActionsFor(entries, facts, 'turn');
  if (!facts || applicable.length === 0 || turn < 1) {
    return null;
  }
  return (
    <Box display="inline-flex" gap={1} data-turn-actions={turn}>
      {applicable.map(entry => (
        <Button
          key={entry.id}
          size="small"
          variant="invisible"
          data-turn-action={entry.id}
          onClick={() => {
            Promise.resolve(
              entry.run(facts, { ...context, atTurn: turn }),
            ).catch(error =>
              context.say(String((error as Error).message ?? error)),
            );
          }}
        >
          {entry.label}
        </Button>
      ))}
    </Box>
  );
}

export type SessionActionsMenuProps = {
  /** The session the thread is, when it is one. */
  uid: string | undefined;
  /** How the menu reads the session's facts when it opens. */
  describe: (uid: string) => Promise<SessionFacts>;
  /** What an entry may do. */
  context: SessionActionContext;
  /**
   * Whether the runtime holds a session of the thread: `false` for a
   * thread nothing was sent on yet, which is not asked for (the runtime
   * would answer that it keeps none). Unsaid, it is asked.
   */
  held?: boolean;
};

/** What the menu says in place of its entries. */
export const SESSION_MENU_WORDS = {
  reading: 'Reading the session…',
  nothing: 'Nothing applies to this session now.',
  notStarted:
    'This conversation has no session yet: it starts with your first message.',
  notRead: (reason: string): string =>
    `The session could not be read: ${reason}`,
} as const;

/** What the menu knows of its session: being read, read, or why it was not. */
type SessionRead =
  | { kind: 'reading' }
  | { kind: 'read'; facts: SessionFacts }
  | { kind: 'failed'; reason: string };

const READING: SessionRead = { kind: 'reading' };

/** The entries that apply, as a menu; nothing when the thread is no session. */
export function SessionActionsMenu({
  uid,
  describe,
  context,
  held = true,
}: SessionActionsMenuProps): JSX.Element | null {
  const entries = useContributions(AgentSessionAction);
  const [read, setRead] = useState<SessionRead>(READING);
  // The session asked for last: an answer for another one is not taken.
  const asked = useRef('');
  useEffect(() => {
    asked.current = '';
    setRead(READING);
  }, [uid]);
  const facts = read.kind === 'read' ? read.facts : undefined;
  const [open, setOpen] = useState(false);
  const [said, setSaid] = useState('');
  // A panel an entry shows (the session's Rules), in a dialog of the
  // menu's own when the host gives no other way.
  const [panel, setPanel] = useState<SessionPanel | undefined>(undefined);
  const saying: SessionActionContext = {
    ...context,
    show: context.show ?? setPanel,
    say: sentence => {
      setSaid(sentence);
      context.say(sentence);
    },
  };
  const onOpenChange = useCallback(
    (opened: boolean) => {
      setOpen(opened);
      if (!opened || !uid || !held) {
        return;
      }
      asked.current = uid;
      setRead(READING);
      describe(uid).then(
        row => {
          if (asked.current === uid) {
            setRead({ kind: 'read', facts: row });
          }
        },
        (error: unknown) => {
          if (asked.current === uid) {
            setRead({
              kind: 'failed',
              reason: error instanceof Error ? error.message : String(error),
            });
          }
        },
      );
    },
    [describe, uid, held],
  );
  if (!uid || entries.length === 0) {
    return null;
  }
  const applicable = sessionActionsFor(entries, facts);
  return (
    <>
      <ActionMenu open={open} onOpenChange={onOpenChange}>
        <ActionMenu.Anchor>
          <IconButton
            icon={KebabHorizontalIcon}
            aria-label="Session actions"
            variant="invisible"
            size="small"
            data-testid="session-actions"
          />
        </ActionMenu.Anchor>
        <ActionMenu.Overlay width="small">
          <ActionList>
            {applicable.length === 0 ? (
              <ActionList.Item
                disabled
                data-session-read={held ? read.kind : 'not-started'}
              >
                {!held
                  ? SESSION_MENU_WORDS.notStarted
                  : read.kind === 'failed'
                    ? SESSION_MENU_WORDS.notRead(read.reason)
                    : read.kind === 'read'
                      ? SESSION_MENU_WORDS.nothing
                      : SESSION_MENU_WORDS.reading}
              </ActionList.Item>
            ) : (
              applicable.map(entry => (
                <ActionList.Item
                  key={entry.id}
                  data-session-action={entry.id}
                  onSelect={() => {
                    if (!facts) {
                      return;
                    }
                    Promise.resolve(entry.run(facts, saying)).catch(error =>
                      saying.say(String((error as Error).message ?? error)),
                    );
                  }}
                >
                  {entry.label}
                </ActionList.Item>
              ))
            )}
            {said ? (
              <>
                <ActionList.Divider />
                <ActionList.Item disabled data-testid="session-actions-said">
                  {said}
                </ActionList.Item>
              </>
            ) : null}
          </ActionList>
        </ActionMenu.Overlay>
      </ActionMenu>
      {panel ? (
        <Dialog
          title={panel.title}
          onClose={() => setPanel(undefined)}
          width="large"
        >
          <Box data-session-panel="">{panel.render()}</Box>
        </Dialog>
      ) : null}
    </>
  );
}

export default SessionActionsMenu;
