/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Who is in a session now, and from where: its presence.
 *
 * Sharing says who *may* read or write in a session; its presence says who
 * *is* there — each person once, the agent's owner first, with their role
 * and the channels they are connected from (the web page, the `agent`
 * prompt, a Slack channel…). The runtime says it
 * (`GET …/sessions/{uid}/presence`, `GET …/agents/{agent_uid}/presence` for
 * every session of an agent at once) and tells it on the session's ui
 * socket as it changes: a `meta` op of id `presence`, its body
 * `{presence: [...]}`, the whole list each time.
 *
 * Identity, role and channel only: never an address, a user agent nor a
 * token. Who a person is comes from their token on the runtime; a client
 * says one thing, its channel (`?channel=web` on the ui socket).
 *
 * @module portable/sessionPresence
 */

import type { AttachedClient, Sponsor } from './teamMentions';

/** The key of a `meta` op's body that carries a session's presence, and the op's id. */
export const PRESENCE_KEY = 'presence';

/** The key of the same op's body that lists the session's attached agents that are away. */
export const AWAY_KEY = 'away';

/** What the web page says it is, on the ui socket's URL. */
export const WEB_CHANNEL = 'web';

/** A role in a session: the agent's owner, or anybody else in it. */
export type PresenceRole = 'owner' | 'collaborator';

/** One person in a session now. */
export type PresentPerson = {
  uid: string;
  name: string;
  handle: string | null;
  emoji: string;
  role: PresenceRole;
  /** Where they are connected from, sorted: `web`, `cli`, `slack`… */
  channels: string[];
  /** A channel's places they write from: `Slack channel #general`. */
  places: string[];
  /** Since when they are there (ISO 8601). */
  since: string;
  /** When they were last heard (ISO 8601). */
  lastSeen: string;
  /** How many connections they hold. */
  connections: number;
  /** For an attached agent (a person's own coding agent): `agent`. */
  kind?: 'agent';
  /** For an attached agent: the coding agent it is. */
  client?: AttachedClient;
  /** For an attached agent: the person it is the agent of. */
  sponsor?: Sponsor;
};

/** A session's presence, as its runtime answers it. */
export type SessionPresence = {
  address: string;
  /** Whether a runtime holds it: a session no runtime runs has nobody in it. */
  held: boolean;
  connected: number;
  people: PresentPerson[];
  /**
   * The session's attached agents that are away: no wait held for a minute.
   * Never among `people`; a mention of one is refused at once.
   */
  away: PresentPerson[];
};

const text = (value: unknown): string =>
  typeof value === 'string' ? value : '';

/** One person as the runtime says them; `null` for what is none. */
export function presentPersonOf(raw: unknown): PresentPerson | null {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null;
  const said = raw as Record<string, unknown>;
  const uid = text(said.uid);
  if (!uid) return null;
  const list = (value: unknown): string[] =>
    Array.isArray(value)
      ? value.filter((one): one is string => typeof one === 'string')
      : [];
  return {
    uid,
    name: text(said.name),
    handle: text(said.handle) || null,
    emoji: text(said.emoji),
    role: said.role === 'owner' ? 'owner' : 'collaborator',
    channels: list(said.channels),
    places: list(said.places),
    since: text(said.since),
    lastSeen: text(said.last_seen),
    connections: typeof said.connections === 'number' ? said.connections : 1,
    ...attachedOf(said),
  };
}

const ATTACHED_CLIENTS: readonly AttachedClient[] = [
  'claude-code',
  'codex',
  'copilot',
  'other',
];

/** What a presence says more of an attached agent: its kind, client and sponsor; nothing for anybody else. */
function attachedOf(
  said: Record<string, unknown>,
): Pick<PresentPerson, 'kind' | 'client' | 'sponsor'> {
  const client = said.client as AttachedClient;
  if (said.kind !== 'agent' || !ATTACHED_CLIENTS.includes(client)) {
    return {};
  }
  const sponsor =
    said.sponsor && typeof said.sponsor === 'object'
      ? (said.sponsor as Record<string, unknown>)
      : {};
  return {
    kind: 'agent',
    client,
    ...(text(sponsor.uid) && text(sponsor.name)
      ? { sponsor: { uid: text(sponsor.uid), name: text(sponsor.name) } }
      : {}),
  };
}

/** The people a presence lists, each once, the owner first as the runtime ordered them. */
export function presentPeopleOf(raw: unknown): PresentPerson[] {
  return Array.isArray(raw)
    ? raw.map(presentPersonOf).filter((one): one is PresentPerson => !!one)
    : [];
}

/** A session's presence route's answer. */
export function sessionPresenceOf(raw: unknown): SessionPresence {
  const said =
    raw && typeof raw === 'object' ? (raw as Record<string, unknown>) : {};
  const people = presentPeopleOf(said.people);
  return {
    address: text(said.address),
    held: said.held === true,
    connected: people.length,
    people,
    away: presentPeopleOf(said.away),
  };
}

/**
 * Who is in each session of an agent, by session uid
 * (`GET …/agents/{agent_uid}/presence`): a session nobody is in is absent.
 */
export function agentPresenceOf(raw: unknown): Record<string, PresentPerson[]> {
  const sessions =
    raw && typeof raw === 'object'
      ? (raw as Record<string, unknown>).sessions
      : undefined;
  if (!sessions || typeof sessions !== 'object') return {};
  const out: Record<string, PresentPerson[]> = {};
  for (const [uid, one] of Object.entries(
    sessions as Record<string, unknown>,
  )) {
    const people = presentPeopleOf(
      one && typeof one === 'object'
        ? (one as Record<string, unknown>).people
        : undefined,
    );
    if (people.length > 0) out[uid] = people;
  }
  return out;
}

/** A principal's kind: a person, a team or an organization. */
export type PrincipalKind = 'user' | 'team' | 'organization';

/**
 * The emoji a principal is shown with when their profile names none: one
 * per kind. The same constant as the CLI's (`sessions/presence.py`).
 */
export const DEFAULT_EMOJI: Record<PrincipalKind, string> = {
  user: '👤',
  team: '👥',
  organization: '🏢',
};

/** A principal's emoji: the one their profile names, else their kind's. */
export function emojiOf(kind: string, chosen?: string | null): string {
  const picked = (chosen ?? '').trim();
  if (picked) {
    return picked;
  }
  const said = (kind || '').toLowerCase();
  if (said.startsWith('team')) {
    return DEFAULT_EMOJI.team;
  }
  if (said.startsWith('org')) {
    return DEFAULT_EMOJI.organization;
  }
  return DEFAULT_EMOJI.user;
}

/** A role as it is said. */
export const PRESENCE_ROLE_WORDS: Record<PresenceRole, string> = {
  owner: 'Owner',
  collaborator: 'Collaborator',
};

/** What each channel is called. */
export const PRESENCE_CHANNEL_WORDS: Record<string, string> = {
  web: 'Web',
  cli: 'Terminal',
  vscode: 'VS Code',
  desktop: 'Desktop',
  mobile: 'Mobile',
  slack: 'Slack',
  discord: 'Discord',
  whatsapp: 'WhatsApp',
  api: 'API',
};

/** A channel as it is said: its word, else the channel itself. */
export const channelSaid = (channel: string): string =>
  PRESENCE_CHANNEL_WORDS[channel] ?? channel;

/** Who a person is, in a word: `@handle`, else their name, else their uid. */
export function presentNameOf(person: PresentPerson): string {
  return person.handle ? `@${person.handle}` : person.name || person.uid;
}

/** How long ago an ISO time was, in one short word: `now`, `12m`, `3h`, `2d`. */
export function presentSinceSaid(
  iso: string,
  now: number = Date.now(),
): string {
  const then = Date.parse(iso);
  if (Number.isNaN(then)) return '';
  const seconds = Math.max(0, (now - then) / 1000);
  if (seconds < 60) return 'now';
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h`;
  return `${Math.floor(seconds / 86400)}d`;
}

/**
 * A present person in a sentence, for a tooltip:
 * `@eric · Owner · Terminal, Web · since 12m`; a channel's writer with their place.
 */
export function presentPersonSaid(
  person: PresentPerson,
  now: number = Date.now(),
): string {
  const since = presentSinceSaid(person.since, now);
  return [
    person.places.length
      ? `${presentNameOf(person)} (${person.places.join(', ')})`
      : presentNameOf(person),
    PRESENCE_ROLE_WORDS[person.role],
    person.channels.map(channelSaid).join(', ') || 'API',
    since === 'now' ? 'just now' : since ? `since ${since}` : '',
  ]
    .filter(Boolean)
    .join(' · ');
}

/** What a sessions table says of a session somebody is in. */
export function connectedSaid(count: number): string {
  return count === 1 ? '1 connected' : `${count} connected`;
}

/** The ui socket's URL, saying the channel the page is: what the others see it connected from. */
export function uiSocketWithChannel(
  url: string,
  channel: string = WEB_CHANNEL,
): string {
  if (!url || /[?&]channel=/.test(url)) return url;
  return `${url}${url.includes('?') ? '&' : '?'}channel=${encodeURIComponent(channel)}`;
}
