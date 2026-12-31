/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The sessions of one agent, beside its chat: *New* at the top (in team
 * mode; the mode is chosen from the menu beside it), the live sessions
 * (name, mode, turns, last activity, the address small), the current
 * one marked, each row with a menu — Rename, Fork (as it is, or in the other
 * mode), Export, Delete, and Share when the host shares sessions — and, under their own heading, the
 * **ended** ones, which open as a read-only transcript with *Fork*. A
 * session another person shared with the reader says who shared it, and
 * offers Export alone.
 *
 * Presentational: what it shows and the verbs it offers are given
 * (`useAgentSessions` feeds it). Rename is typed in the row; Delete asks in
 * the row before it is done. Every refusal is shown as the runtime said it.
 *
 * @module components/agents/SessionsPane
 */

import { useEffect, useState, type JSX } from 'react';
import {
  ActionList,
  ActionMenu,
  Button,
  ButtonGroup,
  Heading,
  IconButton,
  RelativeTime,
  Spinner,
  Text,
  TextInput,
} from '@primer/react';
import {
  CheckIcon,
  GitBranchIcon,
  KebabHorizontalIcon,
  PeopleIcon,
  PlusIcon,
  TriangleDownIcon,
} from '@primer/octicons-react';
import { Box } from '@datalayer/primer-addons';
import type { AgentSessionInfo, EndedSession } from '../../portable/sessions';
import {
  DEFAULT_SESSION_MODE,
  modeDescribed,
  modeSaid,
  SESSION_MODES,
  UNNAMED_SESSION,
  type SessionMode,
} from '../../portable/sessionInfo';
import {
  SESSION_MODE_ICONS,
  SessionModeLabel,
} from '../../chat/base/SessionModeLabel';

/** What the pane says. */
export const SESSIONS_PANE_WORDS = {
  heading: 'Sessions',
  new: 'New',
  newHint:
    'Start a new conversation with this agent, in team mode; the others stay',
  newMode: 'Choose the mode of a new conversation',
  newModeHint: 'A conversation keeps the mode it starts in.',
  none: 'No conversation yet: the first message starts one, or New does.',
  unnamed: UNNAMED_SESSION,
  current: 'Current',
  turns: (count: number): string => `${count} turn${count === 1 ? '' : 's'}`,
  paused: 'Paused',
  waiting: 'Waiting for you',
  running: 'Answering',
  menu: (name: string): string => `Actions on ${name}`,
  rename: 'Rename',
  fork: 'Fork',
  forkHint:
    'A new conversation that starts from this one; this one goes on as it was',
  /** A fork into the other mode, named for it: `Fork in session mode`. */
  forkIn: (mode: string): string => `Fork in ${mode.toLowerCase()}`,
  export: 'Export',
  exportHint: 'The whole conversation as a JSON file',
  share: 'Share',
  shareHint:
    'Choose who among the agent’s collaborators reads it, and who writes in it',
  channels: 'Channels',
  channelsHint:
    'Make a Slack channel part of it: what is asked of the agent there is a turn of this session',
  sharedBy: (who: string): string =>
    who ? `Shared by ${who}` : 'Shared with you',
  /** What a session shared with the reader lets them do, after who shared it. */
  sharedTo: (level: string | undefined): string =>
    level === 'execute' ? 'to read and write' : 'to read',
  delete: 'Delete',
  deleteAsk:
    'Delete this conversation for good? Its export is handed to you first.',
  deleteConfirm: 'Delete',
  keep: 'Keep',
  renamePlaceholder: 'A name',
  ended: 'Ended',
  endedNone: 'No ended conversation kept.',
  endedHint: 'Over for good: read it, or fork it into a new conversation',
  endedAt: 'Ended',
  readOnly: 'Read only',
} as const;

export type SessionsPaneWords = typeof SESSIONS_PANE_WORDS;

export type SessionsPaneProps = {
  /** The live sessions, most recently active first. */
  sessions: ReadonlyArray<AgentSessionInfo>;
  /** The ended ones the platform keeps; the heading is drawn only when some are given. */
  ended?: ReadonlyArray<EndedSession>;
  /** The current live session's uid; `''` when none. */
  currentUid: string;
  /** The ended session open as a transcript, by its address; `''` when none. */
  viewingEnded?: string;
  /** A new session in `mode`: `team` from *New*, either from the menu beside it. */
  onNew: (mode: SessionMode) => void;
  onSwitch: (uid: string) => void;
  onRename: (uid: string, name: string) => void;
  /** Fork a session: in its own mode when none is said, else in `mode`. */
  onFork: (uid: string, mode?: SessionMode) => void;
  onDelete: (uid: string) => void;
  onExport: (uid: string) => void;
  /**
   * Share a session: *Share* is offered on every session but the ones
   * shared with the reader. Left out, nothing is shared from here.
   */
  onShare?: (uid: string) => void;
  /**
   * A session's channels (a Slack channel that is part of it): *Channels*
   * is offered on every session the reader writes in. Left out, no channel
   * is declared from here.
   */
  onChannels?: (uid: string) => void;
  onOpenEnded?: (address: string) => void;
  onForkEnded?: (address: string) => void;
  /** Something is being asked of the runtime. */
  busy?: boolean;
  /** The runtime's or the platform's sentence for the last refusal. */
  error?: string;
  words?: Partial<SessionsPaneWords>;
  /** Hidden when the host draws its own heading. */
  heading?: boolean;
};

/** A live session's state in a person's words: paused, waiting, answering; `''` for an idle open one. */
export function sessionStateWords(
  session: Pick<AgentSessionInfo, 'state' | 'turn'>,
  words: SessionsPaneWords = SESSIONS_PANE_WORDS,
): string {
  if (session.state === 'paused') {
    return words.paused;
  }
  if (session.turn === 'waiting') {
    return words.waiting;
  }
  if (session.turn === 'running') {
    return words.running;
  }
  return '';
}

/** The name a row shows: the session's, else *A conversation*. */
export const sessionNameOf = (
  session: Pick<AgentSessionInfo | EndedSession, 'name'>,
  words: SessionsPaneWords = SESSIONS_PANE_WORDS,
): string => session.name.trim() || words.unnamed;

function Address({ address }: { address: string }): JSX.Element {
  return (
    <Text
      as="span"
      title={address}
      data-session-address={address}
      sx={{
        display: 'block',
        fontFamily: 'mono',
        fontSize: '10px',
        color: 'fg.subtle',
        overflow: 'hidden',
        textOverflow: 'ellipsis',
        whiteSpace: 'nowrap',
      }}
    >
      {address}
    </Text>
  );
}

function LiveRow({
  session,
  current,
  busy,
  words,
  onSwitch,
  onRename,
  onFork,
  onDelete,
  onExport,
  onShare,
  onChannels,
}: {
  session: AgentSessionInfo;
  current: boolean;
  busy: boolean;
  words: SessionsPaneWords;
  onSwitch: (uid: string) => void;
  onRename: (uid: string, name: string) => void;
  onFork: (uid: string, mode?: SessionMode) => void;
  onDelete: (uid: string) => void;
  onExport: (uid: string) => void;
  onShare?: (uid: string) => void;
  onChannels?: (uid: string) => void;
}): JSX.Element {
  // Another person's, shared with the reader: read and written in, nothing else.
  const shared = session.shared === true;
  const otherMode: SessionMode = session.mode === 'team' ? 'session' : 'team';
  const [renaming, setRenaming] = useState(false);
  const [name, setName] = useState(session.name);
  const [deleting, setDeleting] = useState(false);
  useEffect(() => setName(session.name), [session.name]);
  const shown = sessionNameOf(session, words);
  const state = sessionStateWords(session, words);
  return (
    <Box
      as="li"
      data-session-row={session.sessionUid}
      data-session-current={current ? '' : undefined}
      data-session-shared={shared ? '' : undefined}
      aria-current={current ? 'true' : undefined}
      display="flex"
      flexDirection="column"
      px={2}
      py={2}
      borderRadius={2}
      bg={current ? 'accent.subtle' : 'transparent'}
      sx={{
        listStyle: 'none',
        ':hover': { bg: current ? 'accent.subtle' : 'canvas.subtle' },
      }}
    >
      <Box display="flex" alignItems="flex-start" gap={1}>
        <Box
          as="button"
          type="button"
          flex={1}
          minWidth={0}
          textAlign="left"
          border="none"
          bg="transparent"
          p={0}
          sx={{ cursor: 'pointer', color: 'fg.default', font: 'inherit' }}
          onClick={() => !renaming && onSwitch(session.sessionUid)}
          aria-label={current ? `${shown} (${words.current})` : shown}
          data-session-switch={session.sessionUid}
        >
          {renaming ? (
            <TextInput
              size="small"
              block
              autoFocus
              value={name}
              placeholder={words.renamePlaceholder}
              aria-label={words.rename}
              maxLength={200}
              data-session-rename-input=""
              onChange={event => setName(event.target.value)}
              onKeyDown={event => {
                if (event.key === 'Enter') {
                  event.preventDefault();
                  setRenaming(false);
                  if (name.trim() !== session.name) {
                    onRename(session.sessionUid, name.trim());
                  }
                } else if (event.key === 'Escape') {
                  setRenaming(false);
                  setName(session.name);
                }
              }}
              onBlur={() => {
                setRenaming(false);
                if (name.trim() !== session.name) {
                  onRename(session.sessionUid, name.trim());
                }
              }}
            />
          ) : (
            <Box display="flex" alignItems="center" gap={1} minWidth={0}>
              {current ? (
                <CheckIcon size={12} aria-label={words.current} />
              ) : null}
              <Text
                sx={{
                  fontSize: 1,
                  fontWeight: current ? 'semibold' : 'normal',
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                  whiteSpace: 'nowrap',
                }}
              >
                {shown}
              </Text>
              <SessionModeLabel mode={session.mode} compact />
            </Box>
          )}
          <Text
            as="span"
            sx={{ display: 'block', fontSize: 0, color: 'fg.muted' }}
            data-session-line=""
          >
            {[words.turns(session.turns), state].filter(Boolean).join(' · ')}
            {session.lastActivityAt ? (
              <>
                {' · '}
                <RelativeTime datetime={session.lastActivityAt} />
              </>
            ) : null}
          </Text>
          {shared ? (
            <Text
              as="span"
              sx={{
                display: 'flex',
                alignItems: 'center',
                gap: 1,
                fontSize: 0,
                color: 'fg.muted',
              }}
              data-session-shared-by={session.sharedByUid ?? ''}
            >
              <PeopleIcon size={12} />
              {words.sharedBy(
                session.sharedByName || session.sharedByUid || '',
              )}{' '}
              <span data-session-shared-level={session.sharedLevel ?? 'view'}>
                {words.sharedTo(session.sharedLevel)}
              </span>
            </Text>
          ) : null}
          <Address address={session.address} />
        </Box>
        <ActionMenu>
          <ActionMenu.Anchor>
            <IconButton
              size="small"
              variant="invisible"
              icon={KebabHorizontalIcon}
              aria-label={words.menu(shown)}
              data-session-menu={session.sessionUid}
            />
          </ActionMenu.Anchor>
          <ActionMenu.Overlay width="small">
            <ActionList>
              {shared ? null : (
                <ActionList.Item
                  // After the menu has closed and given the focus back: the
                  // input takes it then, and keeps it.
                  onSelect={() => {
                    window.setTimeout(() => setRenaming(true), 0);
                  }}
                  data-session-action="rename"
                >
                  {words.rename}
                </ActionList.Item>
              )}
              {shared ? null : (
                <ActionList.Item
                  onSelect={() => onFork(session.sessionUid)}
                  data-session-action="fork"
                >
                  {words.fork}
                  <ActionList.Description variant="block">
                    {words.forkHint}
                  </ActionList.Description>
                </ActionList.Item>
              )}
              {shared ? null : (
                <ActionList.Item
                  onSelect={() => onFork(session.sessionUid, otherMode)}
                  data-session-action="fork-mode"
                  data-session-fork-mode={otherMode}
                >
                  {words.forkIn(modeSaid(otherMode))}
                  <ActionList.Description variant="block">
                    {modeDescribed(otherMode)}
                  </ActionList.Description>
                </ActionList.Item>
              )}
              {onShare && !shared ? (
                <ActionList.Item
                  onSelect={() => onShare(session.sessionUid)}
                  data-session-action="share"
                >
                  {words.share}
                  <ActionList.Description variant="block">
                    {words.shareHint}
                  </ActionList.Description>
                </ActionList.Item>
              ) : null}
              {onChannels && (!shared || session.sharedLevel === 'execute') ? (
                <ActionList.Item
                  onSelect={() => onChannels(session.sessionUid)}
                  data-session-action="channels"
                >
                  {words.channels}
                  <ActionList.Description variant="block">
                    {words.channelsHint}
                  </ActionList.Description>
                </ActionList.Item>
              ) : null}
              <ActionList.Item
                onSelect={() => onExport(session.sessionUid)}
                data-session-action="export"
              >
                {words.export}
                <ActionList.Description variant="block">
                  {words.exportHint}
                </ActionList.Description>
              </ActionList.Item>
              {shared ? null : <ActionList.Divider />}
              {shared ? null : (
                <ActionList.Item
                  variant="danger"
                  onSelect={() => setDeleting(true)}
                  data-session-action="delete"
                >
                  {words.delete}
                </ActionList.Item>
              )}
            </ActionList>
          </ActionMenu.Overlay>
        </ActionMenu>
      </Box>
      {deleting ? (
        <Box
          display="flex"
          alignItems="center"
          gap={2}
          mt={1}
          flexWrap="wrap"
          data-session-delete-ask=""
        >
          <Text sx={{ fontSize: 0, color: 'danger.fg' }}>
            {words.deleteAsk}
          </Text>
          <Button
            size="small"
            variant="danger"
            disabled={busy}
            onClick={() => {
              setDeleting(false);
              onDelete(session.sessionUid);
            }}
            data-session-delete-confirm=""
          >
            {words.deleteConfirm}
          </Button>
          <Button
            size="small"
            variant="invisible"
            onClick={() => setDeleting(false)}
          >
            {words.keep}
          </Button>
        </Box>
      ) : null}
    </Box>
  );
}

function EndedRow({
  session,
  viewing,
  words,
  onOpen,
  onFork,
}: {
  session: EndedSession;
  viewing: boolean;
  words: SessionsPaneWords;
  onOpen?: (address: string) => void;
  onFork?: (address: string) => void;
}): JSX.Element {
  const shown = sessionNameOf(session, words);
  return (
    <Box
      as="li"
      data-ended-session-row={session.address}
      data-session-current={viewing ? '' : undefined}
      aria-current={viewing ? 'true' : undefined}
      display="flex"
      alignItems="flex-start"
      gap={1}
      px={2}
      py={2}
      borderRadius={2}
      bg={viewing ? 'accent.subtle' : 'transparent'}
      sx={{
        listStyle: 'none',
        ':hover': { bg: viewing ? 'accent.subtle' : 'canvas.subtle' },
      }}
    >
      <Box
        as="button"
        type="button"
        flex={1}
        minWidth={0}
        textAlign="left"
        border="none"
        bg="transparent"
        p={0}
        sx={{
          cursor: onOpen ? 'pointer' : 'default',
          color: 'fg.default',
          font: 'inherit',
        }}
        onClick={() => onOpen?.(session.address)}
        title={words.endedHint}
        aria-label={`${shown} (${words.readOnly})`}
        data-ended-session-open={session.address}
      >
        <Text
          sx={{
            display: 'block',
            fontSize: 1,
            color: 'fg.muted',
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            whiteSpace: 'nowrap',
          }}
        >
          {shown}
        </Text>
        <Text
          as="span"
          sx={{
            display: 'flex',
            alignItems: 'center',
            gap: 1,
            fontSize: 0,
            color: 'fg.muted',
          }}
        >
          <SessionModeLabel mode={session.mode} compact />
          {words.turns(session.turns)}
          {session.endedAt ? (
            <>
              {' · '}
              {words.endedAt} <RelativeTime datetime={session.endedAt} />
            </>
          ) : null}
        </Text>
        <Address address={session.address} />
      </Box>
      {onFork ? (
        <IconButton
          size="small"
          variant="invisible"
          icon={GitBranchIcon}
          aria-label={`${words.fork} ${shown}`}
          title={words.forkHint}
          onClick={() => onFork(session.address)}
          data-ended-session-fork={session.address}
        />
      ) : null}
    </Box>
  );
}

/**
 * The sessions of one agent beside its chat: New, the live ones with the
 * current marked, each with Rename, Fork, Export and Delete (and Share when
 * `onShare` is given); the ended ones under their heading, read only, with
 * Fork.
 */
export function SessionsPane({
  sessions,
  ended = [],
  currentUid,
  viewingEnded = '',
  onNew,
  onSwitch,
  onRename,
  onFork,
  onDelete,
  onExport,
  onShare,
  onChannels,
  onOpenEnded,
  onForkEnded,
  busy = false,
  error,
  words: given,
  heading = true,
}: SessionsPaneProps): JSX.Element {
  const words: SessionsPaneWords = { ...SESSIONS_PANE_WORDS, ...given };
  return (
    <Box
      as="nav"
      aria-label={words.heading}
      data-sessions-pane=""
      display="flex"
      flexDirection="column"
      gap={2}
      minWidth={0}
      height="100%"
      overflowY="auto"
    >
      <Box
        display="flex"
        alignItems="center"
        justifyContent="space-between"
        gap={2}
        px={2}
      >
        {heading ? (
          <Heading as="h2" sx={{ fontSize: 1, m: 0 }}>
            {words.heading}
          </Heading>
        ) : (
          <span />
        )}
        <Box display="flex" alignItems="center" gap={1}>
          {busy ? <Spinner size="small" /> : null}
          <ButtonGroup>
            <Button
              size="small"
              leadingVisual={PlusIcon}
              onClick={() => onNew(DEFAULT_SESSION_MODE)}
              disabled={busy}
              title={words.newHint}
              data-sessions-new=""
            >
              {words.new}
            </Button>
            <ActionMenu>
              <ActionMenu.Anchor>
                <IconButton
                  size="small"
                  icon={TriangleDownIcon}
                  aria-label={words.newMode}
                  disabled={busy}
                  data-sessions-new-mode=""
                />
              </ActionMenu.Anchor>
              <ActionMenu.Overlay width="medium" align="end">
                <ActionList>
                  <ActionList.Group>
                    <ActionList.GroupHeading>
                      {words.newModeHint}
                    </ActionList.GroupHeading>
                    {SESSION_MODES.map(mode => {
                      const Icon = SESSION_MODE_ICONS[mode];
                      return (
                        <ActionList.Item
                          key={mode}
                          onSelect={() => onNew(mode)}
                          data-sessions-new-in={mode}
                        >
                          <ActionList.LeadingVisual>
                            <Icon />
                          </ActionList.LeadingVisual>
                          {modeSaid(mode)}
                          <ActionList.Description variant="block">
                            {modeDescribed(mode)}
                          </ActionList.Description>
                        </ActionList.Item>
                      );
                    })}
                  </ActionList.Group>
                </ActionList>
              </ActionMenu.Overlay>
            </ActionMenu>
          </ButtonGroup>
        </Box>
      </Box>
      {error ? (
        <Text
          as="p"
          role="alert"
          sx={{ m: 0, px: 2, fontSize: 0, color: 'danger.fg' }}
          data-sessions-error=""
        >
          {error}
        </Text>
      ) : null}
      {sessions.length === 0 ? (
        <Text
          as="p"
          sx={{ m: 0, px: 2, fontSize: 0, color: 'fg.muted' }}
          data-sessions-none=""
        >
          {words.none}
        </Text>
      ) : (
        <Box as="ul" m={0} p={0} display="flex" flexDirection="column" gap={0}>
          {sessions.map(session => (
            <LiveRow
              key={session.sessionUid}
              session={session}
              current={!viewingEnded && session.sessionUid === currentUid}
              busy={busy}
              words={words}
              onSwitch={onSwitch}
              onRename={onRename}
              onFork={onFork}
              onDelete={onDelete}
              onExport={onExport}
              onShare={onShare}
              onChannels={onChannels}
            />
          ))}
        </Box>
      )}
      {ended.length > 0 ? (
        <Box
          as="section"
          aria-label={words.ended}
          data-sessions-ended=""
          mt={2}
        >
          <Heading
            as="h3"
            sx={{ fontSize: 0, color: 'fg.muted', m: 0, px: 2, mb: 1 }}
          >
            {words.ended}
          </Heading>
          <Box as="ul" m={0} p={0} display="flex" flexDirection="column">
            {ended.map(session => (
              <EndedRow
                key={session.address}
                session={session}
                viewing={session.address === viewingEnded}
                words={words}
                onOpen={onOpenEnded}
                onFork={onForkEnded}
              />
            ))}
          </Box>
        </Box>
      ) : null}
    </Box>
  );
}

export default SessionsPane;
