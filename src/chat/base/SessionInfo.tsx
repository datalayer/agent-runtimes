/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A session's information, from the (i) in the chat's title bar: its name,
 * mode and address, its agent and the account it runs as, its state and timing,
 * its turns and tokens (and credits when known), the runtime it runs on, and
 * its collaborators — its person, whoever it is shared with and at what
 * level, the agent's collaborators for whoever may share it, and the agents
 * taking part — those in it now lit. A person, a team or an organization is
 * drawn by core's `Principal`: its picture, its name, its details on a click.
 *
 * One read for everything (`GET …/agents/sessions/{address}/info`, the
 * host's `load`), made each time the panel opens; what was read last for the
 * address by the same reader is shown at once meanwhile, for as long as the
 * page lives. What a reader is told is theirs (what they may do, the
 * collaborators only a sharer sees): another account reads again, and a
 * read refused (401, 403, 404) forgets what was shown.
 *
 * @module chat/base/SessionInfo
 */

import {
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type JSX,
  type ReactNode,
} from 'react';
import {
  AnchoredOverlay,
  Avatar,
  IconButton,
  Label,
  RelativeTime,
  Spinner,
  Text,
} from '@primer/react';
import {
  CheckIcon,
  CopyIcon,
  CpuIcon,
  InfoIcon,
  OrganizationIcon,
  PeopleIcon,
} from '@primer/octicons-react';
import { AiAgentIcon } from '@datalayer/icons-react';
import { QueryClientContext } from '@tanstack/react-query';
import { Box, Card, collaboratorColor } from '@datalayer/primer-addons';
import { Principal } from '@datalayer/core/lib/components/principal';
import { useIAMStore } from '@datalayer/core/lib/state';
import { authKey } from '../../hooks/runtimeAuth';
import {
  UNNAMED_SESSION,
  creditsSaid,
  durationSaid,
  faceSaid,
  modeDescribed,
  sessionPeopleOf,
  standingSaid,
  tokensSaid,
  type SessionInfo,
  type SessionPerson,
  type SessionUsage,
} from '../../portable/sessionInfo';
import { agentSaidBy } from '../../portable/authors';
import type { PresentPerson } from '../../portable/sessionPresence';
import type { SessionAgent } from './SessionCollaborators';
import { SessionModeLabel } from './SessionModeLabel';

/** The words the panel says. */
export const SESSION_INFO_WORDS = {
  open: 'Session information',
  address: 'Address',
  copy: 'Copy the address',
  copied: 'Copied',
  agent: 'Agent',
  runsAs: 'Run as',
  openedBy: 'Opened by',
  opened: 'Opened',
  lastActive: 'Last active',
  ended: 'Ended',
  paused: 'Paused',
  duration: 'Duration',
  turns: 'Turns',
  tokens: 'Tokens',
  input: 'Input',
  output: 'Output',
  reasoning: 'Reasoning',
  credits: 'Credits',
  noUsage: 'No tokens counted yet.',
  runtime: 'Runtime',
  environment: 'Environment',
  image: 'Image',
  noRuntime: 'No runtime holds it.',
  collaborators: 'Collaborators',
  private: 'Shared with nobody: its person and the agent’s owner only.',
  sharedBy: (name: string): string => `Shared by ${name}`,
  hereNow: 'here now',
  alwaysOn: 'always on',
  unnamed: UNNAMED_SESSION,
  unread: 'The session’s information could not be read.',
} as const;

/**
 * What was read last of each session, by its reader and address, for as
 * long as the page lives: the reader is the signed-in user and their
 * token's fingerprint (`authKey`, never the token).
 */
const lastRead = new Map<string, SessionInfo>();

/** The key of what a reader read last of a session. */
export function sessionInfoKeyOf(
  address: string,
  readerUid: string | null | undefined,
  token: string | null | undefined,
): string {
  return `${authKey(token)} ${readerUid || '-'} ${address}`;
}

/** Forgets what was read: for tests, and a sign-out. */
export function forgetSessionInfo(): void {
  lastRead.clear();
}

/** A read refused for this reader: what was shown of it goes. */
const REFUSED_STATUSES = new Set([401, 403, 404]);

const STATE_VARIANT = {
  open: 'success',
  paused: 'attention',
  ended: 'secondary',
} as const;

/** A label and its value, one line of the panel. */
function Fact({
  label,
  children,
}: {
  label: string;
  children: ReactNode;
}): JSX.Element {
  return (
    <>
      <Text
        as="dt"
        sx={{
          fontSize: 0,
          color: 'fg.muted',
          textTransform: 'uppercase',
          letterSpacing: '0.04em',
          lineHeight: '20px',
          whiteSpace: 'nowrap',
        }}
      >
        {label}
      </Text>
      <Text
        as="dd"
        sx={{
          m: 0,
          fontSize: 1,
          lineHeight: '20px',
          minWidth: 0,
          overflow: 'hidden',
          textOverflow: 'ellipsis',
          whiteSpace: 'nowrap',
        }}
      >
        {children}
      </Text>
    </>
  );
}

const Mono = ({ children, title }: { children: ReactNode; title?: string }) => (
  <Text
    title={title}
    sx={{ fontFamily: 'mono', fontSize: 0, color: 'fg.muted' }}
  >
    {children}
  </Text>
);

/** A section's heading, small and quiet. */
const Heading = ({ children }: { children: ReactNode }) => (
  <Text
    as="h3"
    sx={{
      m: 0,
      fontSize: 0,
      fontWeight: 'semibold',
      color: 'fg.muted',
      textTransform: 'uppercase',
      letterSpacing: '0.06em',
    }}
  >
    {children}
  </Text>
);

/** When, relative, with the exact time on hover; `—` when unknown. */
const When = ({ at }: { at: string }) =>
  at ? <RelativeTime datetime={at} /> : <>—</>;

/** The tokens as one bar: input, output and reasoning, side by side, in proportion. */
export function TokenMeter({ usage }: { usage: SessionUsage }): JSX.Element {
  const parts = [
    {
      key: 'input',
      label: SESSION_INFO_WORDS.input,
      n: usage.inputTokens,
      color: 'accent.emphasis',
    },
    {
      key: 'output',
      label: SESSION_INFO_WORDS.output,
      n: usage.outputTokens,
      color: 'success.emphasis',
    },
    {
      key: 'reasoning',
      label: SESSION_INFO_WORDS.reasoning,
      n: usage.reasoningTokens,
      color: 'done.emphasis',
    },
  ];
  // Reasoning is counted within output by most models: the bar draws output without it.
  const drawn = [parts[0].n, Math.max(0, parts[1].n - parts[2].n), parts[2].n];
  const whole = drawn.reduce((a, b) => a + b, 0) || 1;
  return (
    <Box
      display="flex"
      flexDirection="column"
      gap={2}
      data-session-info-tokens={usage.totalTokens}
    >
      <Box display="flex" alignItems="baseline" justifyContent="space-between">
        <Text
          sx={{
            fontSize: 3,
            fontWeight: 'semibold',
            fontVariantNumeric: 'tabular-nums',
            lineHeight: 1,
          }}
        >
          {tokensSaid(usage.totalTokens)}
        </Text>
        <Mono>
          {usage.requests} req · {usage.toolCalls} tools
        </Mono>
      </Box>
      <Box
        display="flex"
        height={6}
        borderRadius="full"
        overflow="hidden"
        bg="neutral.muted"
        aria-hidden="true"
      >
        {parts.map((part, at) =>
          drawn[at] > 0 ? (
            <Box
              key={part.key}
              bg={part.color}
              style={{ width: `${(drawn[at] / whole) * 100}%` }}
            />
          ) : null,
        )}
      </Box>
      <Box display="flex" gap={3} flexWrap="wrap">
        {parts.map(part => (
          <Box key={part.key} display="inline-flex" alignItems="center" gap={1}>
            <Box width={8} height={8} borderRadius="full" bg={part.color} />
            <Text sx={{ fontSize: 0, color: 'fg.muted' }}>{part.label}</Text>
            <Text sx={{ fontSize: 0, fontVariantNumeric: 'tabular-nums' }}>
              {tokensSaid(part.n)}
            </Text>
          </Box>
        ))}
      </Box>
    </Box>
  );
}

/** What core's `Principal` calls each kind of collaborator. */
const PRINCIPAL_KIND = {
  user: 'personal',
  team: 'team',
  organization: 'organization',
} as const;

/** The side of a collaborator's picture, in pixels. */
const FACE = 28;

/** In the session now: a green dot at the foot of the picture. */
const Here = (): JSX.Element => (
  <Box
    position="absolute"
    right={-2}
    bottom={-2}
    width={10}
    height={10}
    borderRadius="full"
    bg="success.emphasis"
    sx={{ border: '2px solid', borderColor: 'canvas.overlay' }}
  />
);

/**
 * One of the session's collaborators, lit when in it now. A person, a team
 * or an organization is core's `Principal` (its picture and its name, read
 * once by uid and kept in core's cache, its details on a click) where the
 * page has core's queries and a signed-in reader; an agent, and anybody
 * where it has not, is a ringed mark and the name as it was read.
 */
function Person({ person }: { person: SessionPerson }): JSX.Element {
  const queries = useContext(QueryClientContext);
  const signedIn = useIAMStore((state: { user?: unknown }) =>
    Boolean(state.user),
  );
  const uid = person.id.slice(person.id.indexOf(':') + 1);
  const hydrates = person.kind !== 'agent' && Boolean(queries) && signedIn;
  const Icon =
    person.kind === 'agent'
      ? AiAgentIcon
      : person.kind === 'team'
        ? PeopleIcon
        : person.kind === 'organization'
          ? OrganizationIcon
          : null;
  return (
    <Box
      as="li"
      display="flex"
      alignItems="center"
      gap={2}
      py="6px"
      data-session-info-person={person.id}
      data-present={person.present || undefined}
      sx={{ opacity: person.present ? 1 : 0.78 }}
    >
      {hydrates && person.kind !== 'agent' ? (
        <Box
          position="relative"
          display="flex"
          flex={1}
          minWidth={0}
          data-session-info-principal={uid}
          sx={{
            overflow: 'hidden',
            '& > :first-child': { minWidth: 0, maxWidth: '100%' },
            fontWeight: person.present ? 'semibold' : 'normal',
          }}
        >
          <Principal
            principal={{
              kind: PRINCIPAL_KIND[person.kind],
              uid,
              displayName: person.name,
              ...(person.handle ? { handle: person.handle } : {}),
              ...(person.avatarUrl ? { avatarUrl: person.avatarUrl } : {}),
            }}
            avatarSize={FACE}
          />
          {person.present ? (
            <Box position="absolute" left={FACE - 8} top={FACE - 8}>
              <Here />
            </Box>
          ) : null}
        </Box>
      ) : (
        <>
          <Box
            position="relative"
            flexShrink={0}
            width={FACE}
            height={FACE}
            borderRadius="full"
            display="flex"
            alignItems="center"
            justifyContent="center"
            bg={person.kind === 'agent' ? 'accent.subtle' : 'canvas.subtle'}
            color={person.kind === 'agent' ? 'accent.fg' : 'fg.default'}
            style={{ boxShadow: `0 0 0 2px ${collaboratorColor(uid)}` }}
          >
            {person.avatarUrl ? (
              <Avatar src={person.avatarUrl} size={FACE - 2} alt="" />
            ) : Icon ? (
              <Icon size={16} />
            ) : (
              <Text sx={{ fontSize: 0, fontWeight: 'semibold' }}>
                {person.name.replace(/^@/, '').slice(0, 1).toUpperCase()}
              </Text>
            )}
            {person.present ? <Here /> : null}
          </Box>
          <Text
            sx={{
              flex: 1,
              minWidth: 0,
              fontSize: 1,
              fontWeight: person.present ? 'semibold' : 'normal',
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              whiteSpace: 'nowrap',
            }}
          >
            {person.name}
          </Text>
        </>
      )}
      <Text
        sx={{
          fontSize: 0,
          color: person.present ? 'success.fg' : 'fg.muted',
          whiteSpace: 'nowrap',
        }}
      >
        {person.present && person.kind !== 'agent'
          ? `${person.role === 'Here now' ? '' : `${person.role} · `}${SESSION_INFO_WORDS.hereNow}`
          : person.role}
      </Text>
    </Box>
  );
}

/** The address, monospace, with a copy button. */
function Address({ address }: { address: string }): JSX.Element {
  const [copied, setCopied] = useState(false);
  const copy = useCallback(() => {
    void navigator.clipboard?.writeText(address).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    });
  }, [address]);
  return (
    <Box display="flex" alignItems="center" gap={1} minWidth={0}>
      <Mono title={address}>
        <Box
          as="span"
          sx={{
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            whiteSpace: 'nowrap',
            display: 'block',
            maxWidth: 400,
          }}
        >
          {address}
        </Box>
      </Mono>
      <IconButton
        size="small"
        variant="invisible"
        icon={copied ? CheckIcon : CopyIcon}
        aria-label={
          copied ? SESSION_INFO_WORDS.copied : SESSION_INFO_WORDS.copy
        }
        onClick={copy}
        sx={{ color: copied ? 'success.fg' : 'fg.muted' }}
      />
    </Box>
  );
}

/** The panel itself, from one read. */
export function SessionInfoPanel({
  info,
  present = [],
  agents = [],
  away = [],
}: {
  info: SessionInfo;
  present?: readonly PresentPerson[];
  agents?: readonly SessionAgent[];
  /** The session's attached agents that are away: listed last, as *Away*. */
  away?: readonly PresentPerson[];
}): JSX.Element {
  const people = useMemo(
    () =>
      sessionPeopleOf(
        info,
        present,
        agents.map(({ author, working }) => ({
          uid: String(author.uid),
          name: agentSaidBy(author),
          working,
        })),
        away,
      ),
    [info, present, agents, away],
  );
  const runtime = info.runtime;
  return (
    <Box
      display="flex"
      flexDirection="column"
      gap={4}
      p={4}
      data-session-info={info.address}
      sx={{ maxHeight: '80vh', overflowY: 'auto' }}
    >
      {/* Name, state, mode and address: what the session is. */}
      <Box display="flex" flexDirection="column" gap={1}>
        <Box display="flex" alignItems="center" gap={2}>
          <Text
            sx={{
              flex: 1,
              minWidth: 0,
              fontSize: 2,
              fontWeight: 'semibold',
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              whiteSpace: 'nowrap',
              color: info.name ? 'fg.default' : 'fg.muted',
            }}
          >
            {info.name || SESSION_INFO_WORDS.unnamed}
          </Text>
          <Label variant={STATE_VARIANT[info.state]}>{info.state}</Label>
        </Box>
        <Box display="flex" alignItems="center" gap={2}>
          <SessionModeLabel mode={info.mode} />
          <Text
            sx={{ fontSize: 0, color: 'fg.muted', minWidth: 0 }}
            data-session-info-mode={info.mode}
          >
            {modeDescribed(info.mode)}
          </Text>
        </Box>
        <Address address={info.address} />
        <Text sx={{ fontSize: 0, color: 'fg.muted' }}>
          {standingSaid(info.you)}
        </Text>
      </Box>

      <Box
        as="dl"
        m={0}
        display="grid"
        sx={{ gridTemplateColumns: 'max-content minmax(0, 1fr)', columnGap: 3 }}
      >
        <Fact label={SESSION_INFO_WORDS.agent}>
          {info.agent.name || info.agent.specId || '—'}
          {info.agent.alwaysOn ? (
            <Text sx={{ color: 'fg.muted' }}>
              {' '}
              · {SESSION_INFO_WORDS.alwaysOn}
            </Text>
          ) : null}
        </Fact>
        <Fact label={SESSION_INFO_WORDS.runsAs}>{faceSaid(info.runsAs)}</Fact>
        <Fact label={SESSION_INFO_WORDS.openedBy}>{faceSaid(info.person)}</Fact>
        <Fact label={SESSION_INFO_WORDS.opened}>
          <When at={info.openedAt} />
        </Fact>
        {info.state === 'ended' ? (
          <Fact label={SESSION_INFO_WORDS.ended}>
            <When at={info.endedAt} />
          </Fact>
        ) : (
          <Fact label={SESSION_INFO_WORDS.lastActive}>
            <When at={info.lastActivityAt} />
          </Fact>
        )}
        {info.state === 'paused' && info.pausedAt ? (
          <Fact label={SESSION_INFO_WORDS.paused}>
            <When at={info.pausedAt} />
          </Fact>
        ) : null}
        <Fact label={SESSION_INFO_WORDS.duration}>
          <Text sx={{ fontVariantNumeric: 'tabular-nums' }}>
            {durationSaid(info.durationSeconds)}
          </Text>
        </Fact>
        <Fact label={SESSION_INFO_WORDS.turns}>
          <Text sx={{ fontVariantNumeric: 'tabular-nums' }}>{info.turns}</Text>
        </Fact>
        {info.credits !== null ? (
          <Fact label={SESSION_INFO_WORDS.credits}>
            <Text sx={{ fontVariantNumeric: 'tabular-nums' }}>
              {creditsSaid(info.credits)}
            </Text>
          </Fact>
        ) : null}
      </Box>

      {/* Tokens: the one figure people look for, drawn larger. */}
      <Card border shadow="none" variant="inset" p={2}>
        <Box display="flex" flexDirection="column" gap={2}>
          <Heading>{SESSION_INFO_WORDS.tokens}</Heading>
          {info.usage ? (
            <TokenMeter usage={info.usage} />
          ) : (
            <Text sx={{ fontSize: 0, color: 'fg.muted' }}>
              {SESSION_INFO_WORDS.noUsage}
            </Text>
          )}
        </Box>
      </Card>

      <Box display="flex" flexDirection="column" gap={1}>
        <Box display="flex" alignItems="center" gap={1}>
          <CpuIcon size={12} />
          <Heading>{SESSION_INFO_WORDS.runtime}</Heading>
        </Box>
        {runtime && runtime.engine !== 'none' ? (
          <Box
            as="dl"
            m={0}
            display="grid"
            sx={{
              gridTemplateColumns: 'max-content minmax(0, 1fr)',
              columnGap: 3,
            }}
          >
            <Fact label={runtime.engine}>
              <Mono title={runtime.uid}>{runtime.uid || '—'}</Mono>
            </Fact>
            {runtime.environment ? (
              <Fact label={SESSION_INFO_WORDS.environment}>
                {runtime.environment}
              </Fact>
            ) : null}
            {runtime.image ? (
              <Fact label={SESSION_INFO_WORDS.image}>
                <Mono title={runtime.image}>{runtime.image}</Mono>
              </Fact>
            ) : null}
          </Box>
        ) : (
          <Text sx={{ fontSize: 0, color: 'fg.muted' }}>
            {SESSION_INFO_WORDS.noRuntime}
          </Text>
        )}
      </Box>

      <Box display="flex" flexDirection="column" gap={1}>
        <Box display="flex" alignItems="center" gap={1}>
          <PeopleIcon size={12} />
          <Heading>{SESSION_INFO_WORDS.collaborators}</Heading>
        </Box>
        <Box as="ul" m={0} p={0} sx={{ listStyle: 'none' }}>
          {people.map(person => (
            <Person key={person.id} person={person} />
          ))}
        </Box>
        <Text sx={{ fontSize: 0, color: 'fg.muted' }}>
          {info.sharing.audience === 'private'
            ? SESSION_INFO_WORDS.private
            : info.sharing.sharedBy
              ? SESSION_INFO_WORDS.sharedBy(faceSaid(info.sharing.sharedBy))
              : ''}
        </Text>
      </Box>
    </Box>
  );
}

/** The (i) of the title bar and the panel it opens; read again at each opening. */
export function SessionInfoButton({
  address,
  load,
  present,
  agents,
  away,
}: {
  /** The session's address: what this reader read last of it is shown while it is read again. */
  address: string;
  /** Reads the session's information (ai-agents' `…/info`). */
  load: () => Promise<SessionInfo>;
  present?: readonly PresentPerson[];
  agents?: readonly SessionAgent[];
  away?: readonly PresentPerson[];
}): JSX.Element {
  const readerUid = useIAMStore(
    (state: { user?: { uid?: string } | null }) => state.user?.uid,
  );
  const token = useIAMStore((state: { token?: string | null }) => state.token);
  const key = sessionInfoKeyOf(address, readerUid, token);
  const [open, setOpen] = useState(false);
  const [info, setInfo] = useState<SessionInfo | null>(
    () => lastRead.get(key) ?? null,
  );
  const [reading, setReading] = useState(false);
  const [refused, setRefused] = useState('');
  // Another session or reader: only what this reader read of it is shown.
  useEffect(() => {
    setInfo(lastRead.get(key) ?? null);
  }, [key]);
  useEffect(() => {
    if (!open) return undefined;
    let gone = false;
    setReading(true);
    setRefused('');
    load()
      .then(read => {
        lastRead.set(key, read);
        if (!gone) setInfo(read);
      })
      .catch(error => {
        const status = (error as { status?: unknown })?.status;
        // Refused to this reader: what they were shown of it goes too.
        if (typeof status === 'number' && REFUSED_STATUSES.has(status)) {
          lastRead.delete(key);
          if (!gone) setInfo(null);
        }
        if (!gone)
          setRefused((error as Error)?.message || SESSION_INFO_WORDS.unread);
      })
      .finally(() => {
        if (!gone) setReading(false);
      });
    return () => {
      gone = true;
    };
    // Read once per opening and reader: `load` changing while open reads
    // nothing again.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, key]);
  return (
    <AnchoredOverlay
      open={open}
      onOpen={() => setOpen(true)}
      onClose={() => setOpen(false)}
      width="large"
      align="end"
      renderAnchor={anchorProps => (
        <IconButton
          {...(anchorProps as Record<string, unknown>)}
          size="small"
          variant="invisible"
          icon={InfoIcon}
          aria-label={SESSION_INFO_WORDS.open}
          data-session-info-open=""
        />
      )}
    >
      {info ? (
        <Box position="relative">
          {reading ? (
            <Box position="absolute" top={2} right={2}>
              <Spinner size="small" />
            </Box>
          ) : null}
          {refused ? (
            <Text
              role="alert"
              sx={{
                display: 'block',
                px: 3,
                pt: 3,
                fontSize: 0,
                color: 'danger.fg',
              }}
            >
              {refused}
            </Text>
          ) : null}
          <SessionInfoPanel
            info={info}
            present={present}
            agents={agents}
            away={away}
          />
        </Box>
      ) : (
        <Box
          p={4}
          display="flex"
          justifyContent="center"
          data-session-info-reading={reading || undefined}
        >
          {refused ? (
            <Text role="alert" sx={{ fontSize: 1, color: 'danger.fg' }}>
              {refused}
            </Text>
          ) : (
            <Spinner size="small" />
          )}
        </Box>
      )}
    </AnchoredOverlay>
  );
}
