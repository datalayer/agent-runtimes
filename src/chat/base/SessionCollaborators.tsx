/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Who a session is for, in the chat's title bar: its person and whoever it
 * is shared with, as primer-addons' `Collaborators` stack — each ringed in
 * their colour, dimmed unless they are in the session now (its presence,
 * which the chat reads on its ui socket), and on hover what they are to it
 * and where they are connected from. Somebody in it now through a team or an
 * organization it is shared with is drawn too, present.
 *
 * The host says who: it reads the session's sharing (one call, for the one
 * session shown) and hands it to every chat under it with
 * `ChatSessionHeaderProvider`, with what it offers on the session beside the
 * stack (its *Share*). A chat draws them only on the session they were said
 * for (`sessionUid`): a nested assistant, or a new conversation started from
 * the header, draws nothing. A session is shared with nobody until its
 * person or the agent's owner shares it: then the stack is its person alone.
 *
 * Agents take part too: one a person mentioned is in the stack once it is at
 * work on the mention (bright, "working") or has answered in the session
 * (dimmed), each known as "Researcher (agent)". The host may say how to open
 * an agent's own session (`openAgentSession`): each agent's message then
 * links to the session its answer came from.
 *
 * @module chat/base/SessionCollaborators
 */

import {
  createContext,
  lazy,
  Suspense,
  useContext,
  useMemo,
  type JSX,
  type ReactNode,
} from 'react';
import {
  Collaborators,
  collaboratorColor,
  type Collaborator,
} from '@datalayer/primer-addons';
import { agentSaidBy, runsAsSaid } from '../../portable/authors';
import {
  AGENT_AUTHOR_KIND,
  attachedClientAvatarUrl,
  attachedClientSaid,
} from '../../portable/teamMentions';
import { isWorkingAgent } from '../presence/agentWorking';
import type { MessageAuthor } from '../../types/messages';
import type { SessionInfo, SessionMode } from '../../portable/sessionInfo';
import { SessionModeLabel } from './SessionModeLabel';
import { SessionNameEditor } from './SessionNameEditor';
import {
  channelSaid,
  presentNameOf,
  type PresentPerson,
} from '../../portable/sessionPresence';

/**
 * The (i) of the title bar and its panel, loaded when the bar first draws it:
 * apart from what the conversation draws at once (the embed's initial load).
 */
const SessionInfoButton = lazy(() =>
  import('./SessionInfo').then(module => ({
    default: module.SessionInfoButton,
  })),
);

/** Who a session is for: its person, or a principal it is shared with. */
export type SessionMember = {
  kind: 'user' | 'team' | 'organization';
  uid: string;
  /** Their name, as the host read it; a short handle of the uid when it read none. */
  name: string;
  avatarUrl?: string;
  /** What they are to the session, in a word: `Opened it`, `Read`, `Read and write`. */
  role: string;
};

/** What a host says of the session a chat shows, for its title bar. */
export type ChatSessionHeader = {
  /** The session it is said for (its ULID); a chat on another thread draws none of it. */
  sessionUid: string;
  /** Its person, then whoever it is shared with. */
  members: SessionMember[];
  /** The members are being read: placeholders in their place. */
  loading?: boolean;
  /** What the host offers on the session, after the stack: its *Share*. */
  actions?: ReactNode;
  /**
   * Opens an agent's own session (`<AGENT>:<SESSION>`), the one an answer
   * posted here came from; unsaid, an agent's message names no link.
   */
  openAgentSession?: (address: string) => void;
  /** Its address (`<AGENT>:<SESSION>`): with `loadInfo`, the (i) of its information. */
  address?: string;
  /** Its name, drawn first on the bar; unsaid, no name is drawn. */
  name?: string;
  /**
   * Its mode, as the host already read it of the session (a runtime's
   * `AgentSessionInfo.mode`, the platform's `SessionInfo.mode`): drawn after
   * its name; unsaid, no mode is drawn.
   */
  mode?: SessionMode;
  /**
   * Renames it, said only to its person (`you.may_rename`): its name is
   * then edited in place. Throws the refusal's sentence.
   */
  rename?: (name: string) => Promise<void>;
  /** Reads its information in one call (ai-agents' `…/sessions/{address}/info`). */
  loadInfo?: () => Promise<SessionInfo>;
};

/**
 * An agent taking part in the session: at work on a mention now, or an
 * author of a message in it.
 */
export type SessionAgent = {
  /** As it signs its messages: an `agent` author. */
  author: MessageAuthor;
  /** At work on a mention now. */
  working: boolean;
};

const ChatSessionHeaderContext = createContext<ChatSessionHeader | null>(null);

/** Says, to every chat under it, who the session it shows is for and what is offered on it. */
export function ChatSessionHeaderProvider({
  value,
  children,
}: {
  value: ChatSessionHeader | null;
  children: ReactNode;
}): JSX.Element {
  return (
    <ChatSessionHeaderContext.Provider value={value}>
      {children}
    </ChatSessionHeaderContext.Provider>
  );
}

/** What the host said of the session `threadUid` is; `null` for another thread, or none said. */
export function useChatSessionHeader(
  threadUid: string | undefined,
): ChatSessionHeader | null {
  const said = useContext(ChatSessionHeaderContext);
  if (!said || !threadUid || !said.sessionUid) return null;
  return said.sessionUid.toUpperCase() === threadUid.toUpperCase()
    ? said
    : null;
}

/** How the host opens an agent's session, whatever thread a chat shows; `null` when it says none. */
export function useAgentSessionOpener(): ((address: string) => void) | null {
  return useContext(ChatSessionHeaderContext)?.openAgentSession ?? null;
}

/** Where somebody present is connected from, in words. */
const whereSaid = (person: PresentPerson): string =>
  person.channels.map(channelSaid).join(', ');

/**
 * The stack's collaborators: the members, each present or not, then whoever
 * is present and no member by name, then the agents taking part (bright
 * while one works).
 */
export function sessionCollaboratorsOf(
  members: readonly SessionMember[],
  present: readonly PresentPerson[],
  agents: readonly SessionAgent[] = [],
): Collaborator[] {
  const here = new Map(present.map(person => [person.uid, person]));
  const named = new Set<string>();
  const listed = members.map(member => {
    const person = member.kind === 'user' ? here.get(member.uid) : undefined;
    named.add(`${member.kind}:${member.uid}`);
    return {
      id: `${member.kind}:${member.uid}`,
      name: member.name,
      color: collaboratorColor(member.uid),
      ...(member.avatarUrl ? { avatarUrl: member.avatarUrl } : {}),
      focused: Boolean(person),
      detail: [member.role, person ? `here · ${whereSaid(person)}` : '']
        .filter(Boolean)
        .join(' · '),
    };
  });
  const others = present
    // An agent at work, or an attached one, is drawn as an agent, below.
    .filter(
      person =>
        !named.has(`user:${person.uid}`) &&
        !isWorkingAgent(person) &&
        person.kind !== 'agent',
    )
    .map(person => ({
      id: `user:${person.uid}`,
      name: person.name || presentNameOf(person),
      color: collaboratorColor(person.uid),
      focused: true,
      detail: ['here', whereSaid(person)].filter(Boolean).join(' · '),
    }));
  // Attached agents (a person's own agent) in the session now, by uid.
  const attachedHere = new Map(
    present
      .filter(person => person.kind === 'agent' && person.client)
      .map(person => [person.uid, person]),
  );
  const taking = agents.map(({ author, working }) => {
    const here = attachedHere.get(author.uid);
    attachedHere.delete(author.uid);
    const avatarUrl = attachedClientAvatarUrl(author.client ?? '');
    return {
      id: `agent:${author.uid}`,
      name: agentSaidBy(author),
      color: collaboratorColor(author.uid),
      ...(avatarUrl ? { avatarUrl } : {}),
      focused: working || Boolean(here),
      detail: [
        working ? 'working' : here ? 'here' : 'answered here',
        runsAsSaid(author.runs_as),
      ]
        .filter(Boolean)
        .join(' · '),
    };
  });
  // Attached and here, with no message yet: drawn from the presence alone.
  const attached = [...attachedHere.values()].map(person => {
    const avatarUrl = attachedClientAvatarUrl(person.client ?? '');
    return {
      id: `agent:${person.uid}`,
      name: agentSaidBy({
        kind: AGENT_AUTHOR_KIND,
        uid: person.uid,
        name: person.name || attachedClientSaid(person.client ?? ''),
        handle: null,
        emoji: person.emoji,
        ...(person.sponsor ? { sponsor: person.sponsor } : {}),
      }),
      color: collaboratorColor(person.uid),
      ...(avatarUrl ? { avatarUrl } : {}),
      focused: true,
      detail: 'here · attached',
    };
  });
  return [...listed, ...others, ...taking, ...attached];
}

/** Who a session is for, as an avatar stack: present ones bright, the others dimmed. */
export function SessionCollaborators({
  members,
  present,
  agents,
  loading = false,
}: {
  members: readonly SessionMember[];
  present: readonly PresentPerson[];
  /** The agents taking part: working, or authors of a message in it. */
  agents?: readonly SessionAgent[];
  loading?: boolean;
}): JSX.Element | null {
  const collaborators = useMemo(
    () => sessionCollaboratorsOf(members, present, agents),
    [members, present, agents],
  );
  return (
    <span data-session-collaborators={collaborators.length}>
      <Collaborators
        collaborators={collaborators}
        loading={loading}
        max={4}
        size={20}
        aria-label="Who this session is for"
      />
    </span>
  );
}

/**
 * The session's part of the chat's title bar: its name (renamed in place by
 * its person), its mode, who it is for, and the (i) of its information — each drawn
 * only when the host says it.
 */
export function SessionHeaderBar({
  header,
  present,
  agents,
  away,
}: {
  header: ChatSessionHeader;
  present: readonly PresentPerson[];
  agents?: readonly SessionAgent[];
  /** The session's attached agents that are away, as its presence lists them. */
  away?: readonly PresentPerson[];
}): JSX.Element {
  return (
    <span
      style={{
        display: 'inline-flex',
        alignItems: 'center',
        gap: 8,
        minWidth: 0,
      }}
      data-session-header-bar=""
    >
      {header.name !== undefined ? (
        <SessionNameEditor name={header.name} rename={header.rename} />
      ) : null}
      {header.mode ? <SessionModeLabel mode={header.mode} /> : null}
      <SessionCollaborators
        members={header.members}
        present={present}
        agents={agents}
        loading={header.loading}
      />
      {header.address && header.loadInfo ? (
        <Suspense fallback={null}>
          <SessionInfoButton
            address={header.address}
            load={header.loadInfo}
            present={present}
            agents={agents}
            away={away}
          />
        </Suspense>
      ) : null}
    </span>
  );
}
