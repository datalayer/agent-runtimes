/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Who wrote a person's message, drawn beside it: the emoji they chose for
 * their profile leads it, else their avatar; and their name, the way core's
 * `Principal` draws a person anywhere else. When the agent's owner joins
 * another person's session, both write in it, and each message reads with
 * its own author.
 *
 * A signed-in viewer in an app with core's query context gets the person
 * hydrated from their uid (their chosen avatar or picture, a name that
 * opens their details); anywhere else (an embedded chat, a visitor, a
 * runtime with no accounts) the runtime's `name` and its initials, with no
 * network asked. A message that came through a session's channel reads
 * "<name> in Slack channel #<channel>": its author is no Datalayer person.
 * An agent a person mentioned reads "Researcher (agent)" — a person's
 * attached agent "Claude Code (agent), with Ann" — with the account
 * it runs as and, where the host can open it, a link to its own session.
 *
 * @module chat/messages/MessageAuthorFace
 */

import { useContext, type JSX } from 'react';
import { Label, Link, Text } from '@primer/react';
import { AiAgentIcon } from '@datalayer/icons-react';
import { QueryClientContext } from '@tanstack/react-query';
import { Box } from '@datalayer/primer-addons';
import {
  Principal,
  PrincipalAvatar,
} from '@datalayer/core/lib/components/principal';
import {
  principalCacheKey,
  usePrincipalCacheStore,
} from '@datalayer/core/lib/hooks/usePrincipalCacheStore';
import { useIAMStore } from '@datalayer/core/lib/state';
import { agentSaidBy, channelSaidBy, runsAsSaid } from '../../portable/authors';
import { AGENT_AUTHOR_KIND } from '../../portable/teamMentions';
import { useAgentSessionOpener } from '../base/SessionCollaborators';
import type { MessageAuthor } from '../../types/messages';

/** Up to two letters of a name: the first of its first and last words. */
export function initialsOfName(name: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean);
  if (words.length === 0) {
    return '?';
  }
  const first = Array.from(words[0])[0] ?? '';
  const last =
    words.length > 1 ? (Array.from(words[words.length - 1])[0] ?? '') : '';
  return `${first}${last}`.toUpperCase() || '?';
}

/** Whether the author can be hydrated: a person, a signed-in viewer, core's query context. */
function useHydrates(author: MessageAuthor): boolean {
  const queryClient = useContext(QueryClientContext);
  const signedIn = useIAMStore(state => Boolean(state.user));
  return author.kind === 'person' && Boolean(queryClient) && signedIn;
}

/**
 * The author's face: the emoji they chose for their profile, else the avatar
 * core resolved for them (by `Principal`, kept in its principal cache), else
 * their initials on a neutral disc.
 */
export function MessageAuthorAvatar({
  author,
  size,
}: {
  author: MessageAuthor;
  size: number;
}): JSX.Element {
  const cached = usePrincipalCacheStore(state =>
    author.kind === 'person'
      ? state.principals[principalCacheKey('personal', author.uid)]
      : undefined,
  );
  if (author.emoji) {
    return (
      <Box
        data-message-author-avatar={author.uid}
        data-message-author-emoji={author.emoji}
        aria-label={author.name}
        role="img"
        width={size}
        height={size}
        display="flex"
        alignItems="center"
        justifyContent="center"
        flexShrink={0}
        sx={{ fontSize: Math.round(size * 0.75), lineHeight: 1 }}
      >
        {author.emoji}
      </Box>
    );
  }
  if (author.kind === AGENT_AUTHOR_KIND) {
    // An agent that chose no emoji: the agent mark, never a person's initials.
    return (
      <Box
        data-message-author-avatar={author.uid}
        data-message-author-agent=""
        aria-label={agentSaidBy(author)}
        role="img"
        width={size}
        height={size}
        borderRadius="50%"
        bg="accent.subtle"
        color="accent.fg"
        display="flex"
        alignItems="center"
        justifyContent="center"
        flexShrink={0}
      >
        <AiAgentIcon size={Math.round(size * 0.65)} />
      </Box>
    );
  }
  if (cached?.avatarUrl || cached?.avatarIcon) {
    return (
      <Box data-message-author-avatar={author.uid} flexShrink={0}>
        <PrincipalAvatar
          kind="personal"
          avatarUrl={cached.avatarUrl}
          avatar={cached.avatarIcon}
          alt={author.name}
          size={size}
        />
      </Box>
    );
  }
  return (
    <Box
      data-message-author-avatar={author.uid}
      aria-label={author.name}
      role="img"
      width={size}
      height={size}
      borderRadius="50%"
      bg="neutral.muted"
      color="fg.default"
      display="flex"
      alignItems="center"
      justifyContent="center"
      flexShrink={0}
      fontSize={0}
      fontWeight="bold"
    >
      {initialsOfName(author.name)}
    </Box>
  );
}

/**
 * The author's name: core's `Principal` (hydrated from the uid, its
 * details on a click) where it can be, else the runtime's `name` as text.
 * `Principal`'s own avatar is hidden: the message draws the face beside
 * the bubble, from the cache `Principal` fills.
 */
export function MessageAuthorName({
  author,
}: {
  author: MessageAuthor;
}): JSX.Element {
  const hydrates = useHydrates(author);
  if (author.kind === AGENT_AUTHOR_KIND) {
    return <AgentAuthorName author={author} />;
  }
  if (hydrates) {
    return (
      <Box data-message-author={author.uid} display="inline-flex" minWidth={0}>
        <Principal
          principal={{
            kind: 'personal',
            uid: author.uid,
            displayName: author.name,
            ...(author.handle ? { handle: author.handle } : {}),
          }}
          gap={0}
          sx={{ '& > :first-child': { display: 'none' } }}
        />
        <AuthorThrough author={author} />
      </Box>
    );
  }
  return (
    <Text
      data-message-author={author.uid}
      data-message-author-channel={author.channel?.kind}
      sx={{ fontWeight: 'semibold', fontSize: 1, color: 'fg.default' }}
    >
      {/* A channel's author is known by where they wrote, never hydrated. */}
      {channelSaidBy(author) || author.name}
      <AuthorThrough author={author} />
    </Text>
  );
}

/** The client a person's question came through, after their name: ", through Claude Code". */
function AuthorThrough({
  author,
}: {
  author: MessageAuthor;
}): JSX.Element | null {
  return author.through ? (
    <Text
      data-message-author-through={author.through}
      sx={{ fontWeight: 'normal', fontSize: 1, color: 'fg.default' }}
    >
      , through {author.through}
    </Text>
  ) : null;
}

/**
 * An agent's name: "Researcher", an *agent* badge, "with Ann" for a person's
 * attached agent, the account it runs as, and a link to the session
 * its answer came from when the host can open one. Never hydrated: an agent
 * is no person.
 */
function AgentAuthorName({ author }: { author: MessageAuthor }): JSX.Element {
  const openSession = useAgentSessionOpener();
  const runsAs = runsAsSaid(author.runs_as);
  const session = author.session;
  return (
    <Box
      data-message-author={author.uid}
      data-message-author-kind="agent"
      aria-label={[agentSaidBy(author), runsAs].filter(Boolean).join(', ')}
      display="inline-flex"
      alignItems="baseline"
      flexWrap="wrap"
      sx={{ gap: 1, minWidth: 0 }}
    >
      <Text sx={{ fontWeight: 'semibold', fontSize: 1, color: 'fg.default' }}>
        {author.name}
      </Text>
      <Label variant="accent" size="small" aria-hidden>
        agent
      </Label>
      {author.sponsor ? (
        <Text
          data-message-author-sponsor={author.sponsor.uid}
          sx={{ fontSize: 1, color: 'fg.default' }}
        >
          with {author.sponsor.name}
        </Text>
      ) : null}
      {runsAs ? (
        <Text sx={{ fontSize: 0, color: 'fg.muted' }}>{runsAs}</Text>
      ) : null}
      {openSession && session ? (
        <Link
          as="button"
          type="button"
          data-message-author-session={session}
          onClick={() => openSession(session)}
          sx={{ fontSize: 0 }}
        >
          its session
        </Link>
      ) : null}
    </Box>
  );
}
