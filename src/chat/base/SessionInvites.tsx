/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * *Add an agent*, in a session's Share: a person's own native agent (Claude
 * Code, Codex, VS Code Copilot, OpenCode, Cursor) or another is invited into
 * the session and posts in it as "Ann's Claude Code". What it reads is the
 * session's mode: in team mode the messages addressed to it, in session
 * mode the whole session, which it sends to its person's model provider;
 * the form says so. The page twin of `agent sessions invite`.
 *
 * Whoever may share the session picks the agent, for whom (themselves or one
 * of the session's writers) and for how long, and is shown the setup to copy
 * into that agent first (`inviteConfigs`, the CLI's own texts, which hold the
 * session's address and nothing secret), then the command its person runs
 * once on the agent's machine, signed in, to approve that machine's key: no
 * code is handed over. Below, the session's open invites, each said
 * *In the session* while its agent is there (`present`, the presence the
 * chat already holds: nothing is asked for it), and revoked at once:
 * ai-agents signs its key no token from then on, and the runtime holding
 * the session closes its agent's connection, as the CLI does.
 *
 * Fast: the invites are read in one request, when Share opens (the host may
 * start it before this draws, `listed`); nothing is polled. An invite made or
 * revoked here changes the list in place, read again by nobody.
 *
 * @module chat/base/SessionInvites
 */

import { useEffect, useMemo, useRef, useState, type JSX } from 'react';
import {
  Button,
  FormControl,
  Heading,
  Label,
  RelativeTime,
  SegmentedControl,
  Select,
  Text,
  TextInput,
} from '@primer/react';
import {
  CopilotIcon,
  CursorIcon,
  KeyIcon,
  PlugIcon,
  StopIcon,
} from '@primer/octicons-react';
import {
  ClaudeCodeIcon,
  CodexIcon,
  OpencodeIcon,
} from '@datalayer/icons-react';
import {
  Box,
  Card,
  CopyToClipboardButton,
  Notice,
} from '@datalayer/primer-addons';
import type { PresentPerson } from '../../portable/sessionPresence';
import type { SessionMode } from '../../portable/sessionInfo';
import { SessionModeLabel } from './SessionModeLabel';
import {
  INVITE_CLIENTS,
  INVITE_HOURS,
  INVITE_MAX_HOURS,
  VSCODE_ATTACH_COMMAND,
  attachedClientSaid,
  inviteConfigs,
  inviteStateOf,
  type InviteConfig,
  type InviteState,
  type SessionInvite,
} from '../../portable/teamMentions';

/** How a host makes, lists and revokes a session's invites. */
export type SessionInviteWays = {
  /** The session's invites (`GET …/invites`), one request. */
  list: () => Promise<SessionInvite[]>;
  /** Invite a sponsor's own agent (`POST …/invites`): the invite, which carries no code. */
  invite: (made: {
    client: string;
    sponsorUid: string;
    hours: number;
  }) => Promise<{ invite: SessionInvite }>;
  /** Revoke one (`DELETE …/invites/{uid}`). */
  revoke: (uid: string) => Promise<SessionInvite>;
  /**
   * Close a revoked invite's agent's connection now, on the runtime holding
   * the session (`DELETE …/sessions/{uid}/attached/{agent}`); unsaid, it
   * closes at its next call.
   */
  detach?: (agentUid: string) => Promise<void>;
};

/** Somebody who writes in the session, whose own agent may be invited. */
export type SessionWriter = { uid: string; name: string };

/** What the section says. */
export const SESSION_INVITE_WORDS = {
  title: 'Add an agent',
  lead: 'Your own native agent (Claude Code, Codex, VS Code Copilot, OpenCode, Cursor), on your machine or a writer’s, joins this session. It posts in it under its own name, with its person’s; it never mentions agents, approves, shares or renames.',
  /** What the invited agent reads, by the session's mode. */
  reads: {
    team: 'In team mode, the invited agent reads the messages addressed to it and its own.',
    session:
      'In session mode, the invited agent reads the whole session and sends it to its person’s model provider.',
  } satisfies Record<SessionMode, string>,
  client: 'Agent',
  forWhom: 'For',
  me: 'Me',
  hours: 'Stands for',
  hoursHint: `Hours, ${INVITE_MAX_HOURS} at most.`,
  make: 'Create the invite',
  making: 'Creating…',
  made: 'Invite made',
  approve: 'Approve the machine',
  approveHint:
    'Its person runs this once on the machine the agent runs on, signed in (`datalayer sign in`): it shows what will read the session, asks, and approves the key made on that machine. The setup holds the session’s address and nothing secret.',
  setup: 'Copy this setup',
  setupWhere: {
    'Claude Code': 'Paste it in a terminal.',
    'Codex (config.toml)':
      'Paste it at the end of ~/.codex/config.toml, in place of an earlier datalayer_session block.',
    'VS Code (.vscode/mcp.json)':
      'Paste it in .vscode/mcp.json of your folder, then start the server from that file.',
    'OpenCode (opencode.json)':
      'Merge it into opencode.json of your folder, or ~/.config/opencode/opencode.json.',
    'Cursor (~/.cursor/mcp.json)':
      'Merge it into ~/.cursor/mcp.json, or .cursor/mcp.json of your folder.',
    Command:
      'No setup is known for this agent: add it as an MCP server over stdio that runs this command.',
  } as Record<string, string>,
  setupHint:
    'It starts `agent sessions attach` on a machine where `agent` is installed: the agent joins with a key made on that machine, once its person approved it.',
  vscode: `Or, in VS Code with the Datalayer extension: run “${VSCODE_ATTACH_COMMAND}”.`,
  here: (who: string): string =>
    `${who} is in the session. Mention it with @ in the prompt.`,
  hereLabel: 'In the session',
  done: 'Done',
  open: 'Open invites',
  none: 'No open invite into this session.',
  reading: 'Reading the invites…',
  revoke: 'Revoke',
  revoking: 'Revoking…',
  late: (why: string): string =>
    `Revoked. Its agent’s connection closes at its next call: ${why}`,
  states: {
    waiting: 'Waiting for its machine’s approval',
    // Approved, and its agent is not in the session now (else `hereLabel`).
    attached: 'Away',
    expired: 'Expired',
    ended: 'Session ended',
    revoked: 'Revoked',
  } satisfies Record<InviteState, string>,
} as const;

/** A person's own agent's mark. */
function ClientMark({
  client,
  size = 20,
}: {
  client: string;
  size?: number;
}): JSX.Element {
  if (client === 'claude-code') return <ClaudeCodeIcon size={size} colored />;
  if (client === 'codex') return <CodexIcon size={size} />;
  if (client === 'copilot') return <CopilotIcon size={size} />;
  if (client === 'opencode') return <OpencodeIcon size={size} />;
  if (client === 'cursor') return <CursorIcon size={size} />;
  return <PlugIcon size={size} />;
}

/** Where each agent takes the bridge, in a word. */
const CLIENT_WHERE: Record<string, string> = {
  'claude-code': 'claude mcp add',
  codex: '~/.codex/config.toml',
  copilot: 'VS Code mcp.json',
  opencode: 'opencode.json',
  cursor: '.cursor/mcp.json',
  other: 'Any MCP client',
};

const LABEL_VARIANT: Record<
  InviteState,
  'accent' | 'success' | 'secondary' | 'danger'
> = {
  waiting: 'accent',
  attached: 'success',
  expired: 'secondary',
  ended: 'secondary',
  revoked: 'danger',
};

const MONO =
  'ui-monospace, SFMono-Regular, "SF Mono", Menlo, Consolas, "Liberation Mono", monospace';

const said = (error: unknown): string =>
  error instanceof Error ? error.message : String(error);

/**
 * Whether an invite's agent is in the session now: an attached agent of the
 * presence that is the invite's own, or its sponsor's of the same client.
 */
export function inviteIsHere(
  invite: SessionInvite,
  present: readonly PresentPerson[],
): boolean {
  return present.some(
    one =>
      one.kind === 'agent' &&
      ((invite.agent_uid !== '' && one.uid === invite.agent_uid) ||
        (one.client === invite.client &&
          one.sponsor?.uid === invite.sponsor.uid)),
  );
}

/**
 * What an invite's person runs once on the machine its agent runs on, signed
 * in, to approve that machine's key for the session (`agent sessions setup`).
 */
export function approveCommand(
  invite: Pick<SessionInvite, 'session' | 'client'>,
  program = 'agent',
): string {
  return `${program} sessions setup ${invite.session.toUpperCase()} --client ${invite.client}`;
}

/**
 * The setups shown for an invite: its client's config first, then the
 * others'. For another agent no config is made up: the command its MCP
 * server runs, with the client the invite names.
 */
export function setupsOf(
  invite: Pick<SessionInvite, 'session' | 'client'>,
  program = 'agent',
): InviteConfig[] {
  if (invite.client === 'other') {
    return [
      {
        title: 'Command',
        text: `${program} sessions attach ${invite.session.toUpperCase()} --client other`,
      },
    ];
  }
  return inviteConfigs(invite.session, invite.client, program);
}

/**
 * The session's *Add an agent*: the form, the invite made with
 * its setup, and the open invites with Revoke. Drawn for whoever may share
 * the session.
 */
export function SessionInvites({
  ways,
  writers = [],
  listed,
  present = [],
  program = 'agent',
  mode,
}: {
  ways: SessionInviteWays;
  /**
   * The session's mode, as the host already read it of the session: it says
   * what the invited agent reads.
   */
  mode: SessionMode;
  /** The session's other writers, whose own agent may be invited too. */
  writers?: readonly SessionWriter[];
  /** The invites' read, when the host started it already (as Share opened). */
  listed?: Promise<SessionInvite[]>;
  /**
   * Who is in the session now, as the chat holds it from its socket: an
   * invite whose agent is there is said *In the session*. Nothing is read
   * for it.
   */
  present?: readonly PresentPerson[];
  /** The `agent` program, as the setup names it. */
  program?: string;
}): JSX.Element {
  const [invites, setInvites] = useState<SessionInvite[]>();
  const [refusal, setRefusal] = useState('');
  const [client, setClient] = useState<string>(INVITE_CLIENTS[0].client);
  const [sponsor, setSponsor] = useState('');
  const [hours, setHours] = useState(String(INVITE_HOURS));
  const [busy, setBusy] = useState('');
  const [made, setMade] = useState<{ invite: SessionInvite } | null>(null);
  const [shownConfig, setShownConfig] = useState(0);
  const [note, setNote] = useState('');
  // Read once: the host's read when it started one, else ours.
  const read = useRef(listed);
  useEffect(() => {
    let gone = false;
    (read.current ?? ways.list())
      .then(found => {
        if (!gone) setInvites(found);
      })
      .catch(error => {
        if (!gone) {
          setInvites([]);
          setRefusal(said(error));
        }
      });
    return () => {
      gone = true;
    };
    // One read per section drawn: Share opened.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const asked = Number(hours);
  const hoursWrong =
    !Number.isFinite(asked) || asked <= 0 || asked > INVITE_MAX_HOURS;
  const nameOf = useMemo(() => {
    const names = new Map(writers.map(one => [one.uid, one.name]));
    return (invite: SessionInvite): string =>
      invite.sponsor.name ||
      names.get(invite.sponsor.uid) ||
      `@${invite.sponsor.uid.slice(0, 8).toLowerCase()}`;
  }, [writers]);
  const now = Date.now();
  const open = (invites ?? []).filter(one => {
    const state = inviteStateOf(one, now);
    return state === 'waiting' || state === 'attached';
  });
  const configs = made ? setupsOf(made.invite, program) : [];
  const approval = made ? approveCommand(made.invite, program) : '';
  const shown = configs[Math.min(shownConfig, configs.length - 1)];

  const make = async (): Promise<void> => {
    setBusy('make');
    setRefusal('');
    setNote('');
    try {
      const answer = await ways.invite({
        client,
        sponsorUid: sponsor,
        hours: asked,
      });
      setMade(answer);
      setShownConfig(0);
      setInvites(were => [answer.invite, ...(were ?? [])]);
    } catch (error) {
      setRefusal(said(error));
    } finally {
      setBusy('');
    }
  };

  const revoke = async (invite: SessionInvite): Promise<void> => {
    setBusy(invite.uid);
    setRefusal('');
    setNote('');
    try {
      const revoked = await ways.revoke(invite.uid);
      setInvites(were =>
        (were ?? []).map(one => (one.uid === revoked.uid ? revoked : one)),
      );
      if (made?.invite.uid === revoked.uid) setMade(null);
      const agentUid = revoked.agent_uid || invite.agent_uid;
      if (agentUid) {
        if (!ways.detach) {
          setNote(
            SESSION_INVITE_WORDS.late('this page does not reach its runtime.'),
          );
        } else {
          try {
            await ways.detach(agentUid);
          } catch (error) {
            setNote(SESSION_INVITE_WORDS.late(said(error)));
          }
        }
      }
    } catch (error) {
      setRefusal(said(error));
    } finally {
      setBusy('');
    }
  };

  return (
    <Box
      as="section"
      display="flex"
      flexDirection="column"
      gap={3}
      pt={3}
      borderTop="1px solid"
      borderColor="border.muted"
      data-session-invites=""
    >
      <Box display="flex" flexDirection="column" gap={1}>
        <Heading as="h3" sx={{ fontSize: 2, m: 0 }}>
          {SESSION_INVITE_WORDS.title}
        </Heading>
        <Text as="p" sx={{ m: 0, fontSize: 1, color: 'fg.muted' }}>
          {SESSION_INVITE_WORDS.lead}
        </Text>
      </Box>
      <Notice
        tone={mode === 'session' ? 'attention' : 'neutral'}
        data-session-invites-reads={mode}
      >
        <Box display="flex" alignItems="center" gap={2} flexWrap="wrap">
          <SessionModeLabel mode={mode} />
          <Text sx={{ fontSize: 1 }}>{SESSION_INVITE_WORDS.reads[mode]}</Text>
        </Box>
      </Notice>
      {refusal ? (
        <Notice tone="danger" icon={StopIcon} data-session-invites-refused="">
          {refusal}
        </Notice>
      ) : null}
      {note ? (
        <Notice tone="attention" data-session-invites-note="">
          {note}
        </Notice>
      ) : null}

      {made ? (
        <Card
          variant="accent"
          dashed
          p={3}
          data-session-invite-made=""
          sx={{ display: 'flex', flexDirection: 'column', gap: 3 }}
        >
          <Box display="flex" alignItems="center" gap={2}>
            <Box sx={{ color: 'accent.fg', display: 'flex' }}>
              <KeyIcon size={16} />
            </Box>
            <Text
              sx={{
                fontSize: 0,
                fontWeight: 'bold',
                letterSpacing: '0.08em',
                textTransform: 'uppercase',
                color: 'accent.fg',
              }}
            >
              {SESSION_INVITE_WORDS.made}
            </Text>
            <Box flex={1} />
            <Box
              display="flex"
              alignItems="center"
              gap={1}
              sx={{ color: 'fg.muted', fontSize: 0 }}
            >
              <ClientMark client={made.invite.client} size={14} />
              {attachedClientSaid(made.invite.client)} · {nameOf(made.invite)}
            </Box>
          </Box>
          {inviteIsHere(made.invite, present) ? (
            <Notice tone="success" data-session-invite-here="">
              {SESSION_INVITE_WORDS.here(
                attachedClientSaid(made.invite.client),
              )}
            </Notice>
          ) : null}
          <Box display="flex" flexDirection="column" gap={2}>
            <Box display="flex" alignItems="center" gap={2} flexWrap="wrap">
              <Text sx={{ fontSize: 1, fontWeight: 'bold' }}>
                {SESSION_INVITE_WORDS.setup}
              </Text>
              <Box flex={1} />
              <SegmentedControl
                size="small"
                aria-label={SESSION_INVITE_WORDS.setup}
                onChange={setShownConfig}
              >
                {configs.map((one, index) => (
                  <SegmentedControl.Button
                    key={one.title}
                    selected={index === shownConfig}
                  >
                    {one.title}
                  </SegmentedControl.Button>
                ))}
              </SegmentedControl>
            </Box>
            {shown ? (
              <Box sx={{ position: 'relative' }}>
                <Box
                  as="pre"
                  data-session-invite-config={shown.title}
                  sx={{
                    m: 0,
                    p: 3,
                    pr: 6,
                    fontFamily: MONO,
                    fontSize: 0,
                    lineHeight: 1.6,
                    bg: 'canvas.inset',
                    color: 'fg.default',
                    border: '1px solid',
                    borderColor: 'border.default',
                    borderRadius: 2,
                    whiteSpace: 'pre-wrap',
                    overflowWrap: 'anywhere',
                  }}
                >
                  {shown.text}
                </Box>
                <Box sx={{ position: 'absolute', top: 2, right: 2 }}>
                  <CopyToClipboardButton
                    value={shown.text}
                    size="small"
                    variant="invisible"
                    ariaLabel={`Copy the ${shown.title} setup`}
                  />
                </Box>
              </Box>
            ) : null}
            <Text sx={{ fontSize: 0, color: 'fg.muted' }}>
              {shown ? `${SESSION_INVITE_WORDS.setupWhere[shown.title]} ` : ''}
              {SESSION_INVITE_WORDS.setupHint}
              {made.invite.client === 'copilot'
                ? ` ${SESSION_INVITE_WORDS.vscode}`
                : ''}
            </Text>
          </Box>
          <Box display="flex" alignItems="center" gap={2}>
            <Text
              as="code"
              data-session-invite-approve-value=""
              sx={{
                flex: 1,
                minWidth: 0,
                fontFamily: MONO,
                fontSize: 0,
                color: 'fg.default',
                bg: 'canvas.default',
                border: '1px solid',
                borderColor: 'border.default',
                borderRadius: 2,
                px: 3,
                py: 2,
                overflowWrap: 'anywhere',
                userSelect: 'all',
              }}
            >
              {approval}
            </Text>
            <CopyToClipboardButton
              value={approval}
              ariaLabel="Copy the approval command"
            />
          </Box>
          <Box display="flex" flexDirection="column" gap={1}>
            <Text sx={{ fontSize: 1, fontWeight: 'bold' }}>
              {SESSION_INVITE_WORDS.approve}
            </Text>
            <Text sx={{ fontSize: 1, color: 'fg.muted' }}>
              {SESSION_INVITE_WORDS.approveHint}
            </Text>
            <Text sx={{ fontSize: 1, color: 'fg.muted' }}>
              {SESSION_INVITE_WORDS.reads[mode]}
            </Text>
          </Box>
          <Box display="flex" justifyContent="flex-end">
            <Button size="small" onClick={() => setMade(null)}>
              {SESSION_INVITE_WORDS.done}
            </Button>
          </Box>
        </Card>
      ) : (
        <Box
          display="flex"
          flexDirection="column"
          gap={3}
          data-session-invite-form=""
        >
          <Box
            role="radiogroup"
            aria-label={SESSION_INVITE_WORDS.client}
            sx={{
              display: 'grid',
              gridTemplateColumns: 'repeat(auto-fit, minmax(140px, 1fr))',
              gap: 2,
            }}
          >
            {INVITE_CLIENTS.map(one => {
              const chosen = one.client === client;
              return (
                <Card
                  key={one.client}
                  as="button"
                  role="radio"
                  aria-checked={chosen}
                  interactive
                  selected={chosen}
                  p={2}
                  onClick={() => setClient(one.client)}
                  data-session-invite-client={one.client}
                  sx={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: 2,
                    textAlign: 'left',
                  }}
                >
                  <Box
                    sx={{
                      width: 32,
                      height: 32,
                      flexShrink: 0,
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      borderRadius: 2,
                      bg: chosen ? 'canvas.default' : 'canvas.subtle',
                      color: 'fg.default',
                    }}
                  >
                    <ClientMark client={one.client} />
                  </Box>
                  <Box display="flex" flexDirection="column" minWidth={0}>
                    <Text sx={{ fontSize: 1, fontWeight: 'bold' }}>
                      {one.label}
                    </Text>
                    <Text
                      sx={{
                        fontSize: 0,
                        color: 'fg.muted',
                        fontFamily: MONO,
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                        whiteSpace: 'nowrap',
                      }}
                    >
                      {CLIENT_WHERE[one.client]}
                    </Text>
                  </Box>
                </Card>
              );
            })}
          </Box>
          <Box display="flex" gap={3} alignItems="flex-end" flexWrap="wrap">
            <FormControl>
              <FormControl.Label>
                {SESSION_INVITE_WORDS.forWhom}
              </FormControl.Label>
              <Select
                size="small"
                value={sponsor}
                onChange={event => setSponsor(event.target.value)}
                data-session-invite-sponsor=""
              >
                <Select.Option value="">
                  {SESSION_INVITE_WORDS.me}
                </Select.Option>
                {writers.map(one => (
                  <Select.Option key={one.uid} value={one.uid}>
                    {one.name}
                  </Select.Option>
                ))}
              </Select>
            </FormControl>
            <FormControl>
              <FormControl.Label>
                {SESSION_INVITE_WORDS.hours}
              </FormControl.Label>
              <TextInput
                size="small"
                type="number"
                min={1}
                max={INVITE_MAX_HOURS}
                value={hours}
                onChange={event => setHours(event.target.value)}
                trailingVisual="h"
                validationStatus={hoursWrong ? 'error' : undefined}
                sx={{ width: 96 }}
                data-session-invite-hours=""
              />
              <FormControl.Caption>
                {SESSION_INVITE_WORDS.hoursHint}
              </FormControl.Caption>
            </FormControl>
            <Box flex={1} />
            <Button
              variant="primary"
              size="small"
              leadingVisual={KeyIcon}
              disabled={hoursWrong || Boolean(busy)}
              onClick={() => void make()}
              data-session-invite-make=""
              sx={{ mb: 4 }}
            >
              {busy === 'make'
                ? SESSION_INVITE_WORDS.making
                : SESSION_INVITE_WORDS.make}
            </Button>
          </Box>
        </Box>
      )}

      <Box
        display="flex"
        flexDirection="column"
        gap={2}
        data-session-invites-open={open.length}
      >
        <Text
          sx={{
            fontSize: 0,
            fontWeight: 'bold',
            letterSpacing: '0.08em',
            textTransform: 'uppercase',
            color: 'fg.muted',
          }}
        >
          {SESSION_INVITE_WORDS.open}
        </Text>
        {invites === undefined ? (
          <Text sx={{ fontSize: 1, color: 'fg.muted' }}>
            {SESSION_INVITE_WORDS.reading}
          </Text>
        ) : open.length === 0 ? (
          <Text sx={{ fontSize: 1, color: 'fg.muted' }}>
            {SESSION_INVITE_WORDS.none}
          </Text>
        ) : (
          <Box
            as="ul"
            sx={{
              listStyle: 'none',
              m: 0,
              p: 0,
              border: '1px solid',
              borderColor: 'border.default',
              borderRadius: 2,
            }}
          >
            {open.map((invite, index) => {
              const state = inviteStateOf(invite, now);
              const here = inviteIsHere(invite, present);
              return (
                <Box
                  as="li"
                  key={invite.uid}
                  display="flex"
                  alignItems="center"
                  gap={2}
                  px={3}
                  py={2}
                  borderTop={index ? '1px solid' : undefined}
                  borderColor="border.muted"
                  data-session-invite={invite.uid}
                  data-session-invite-state={state}
                  data-session-invite-here={here ? '' : undefined}
                >
                  <Box sx={{ display: 'flex', color: 'fg.default' }}>
                    <ClientMark client={invite.client} size={16} />
                  </Box>
                  <Box
                    flex={1}
                    minWidth={0}
                    display="flex"
                    flexDirection="column"
                  >
                    <Text
                      sx={{
                        fontSize: 1,
                        fontWeight: 'bold',
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                        whiteSpace: 'nowrap',
                      }}
                    >
                      {attachedClientSaid(invite.client)} · {nameOf(invite)}
                    </Text>
                    <Text sx={{ fontSize: 0, color: 'fg.muted' }}>
                      Until <RelativeTime date={new Date(invite.expires)} />
                    </Text>
                  </Box>
                  <Label variant={here ? 'success' : LABEL_VARIANT[state]}>
                    {here
                      ? SESSION_INVITE_WORDS.hereLabel
                      : SESSION_INVITE_WORDS.states[state]}
                  </Label>
                  <Button
                    size="small"
                    variant="danger"
                    disabled={Boolean(busy)}
                    onClick={() => void revoke(invite)}
                    data-session-invite-revoke={invite.uid}
                  >
                    {busy === invite.uid
                      ? SESSION_INVITE_WORDS.revoking
                      : SESSION_INVITE_WORDS.revoke}
                  </Button>
                </Box>
              );
            })}
          </Box>
        )}
      </Box>
    </Box>
  );
}
