/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A team in one session: agents taking part in each other's sessions, as the runtime says
 * them (the twin of `agent_teams.mentions.contract`). Portable: no module
 * outside this folder.
 *
 * @module portable/teamMentions
 */

import { modeOf, type SessionMode } from './sessionInfo';

/** The kind of an author that is an agent in another's session. */
export const AGENT_AUTHOR_KIND = 'agent';

/** The A2A extension an agent speaks to post into a session elsewhere. */
export const TEAM_EXTENSION_URI =
  'https://datalayer.ai/extensions/agent-teams/v1';

/** The agents one message names at most. */
export const MAX_MENTIONS = 3;

/** The agents the mentionable route answers at most. */
export const MENTIONABLE_ROWS = 50;

/** The key of the ui socket's `meta` op telling an agent at work. */
export const WORKING_OP = 'agent_working';

/** The route of the agents a poster may mention, under the API prefix. */
export function mentionablePath(agentUid: string, sessionUid: string): string {
  return `/agents/${encodeURIComponent(agentUid)}/sessions/${encodeURIComponent(sessionUid)}/mentionable`;
}

/**
 * The kind of a caller that is an attached agent: a person's own native
 * agent (Claude Code, Codex, VS Code Copilot), an Agent of theirs run on
 * their machine, invited into a session as a collaborator is.
 */
export const ATTACHED = 'attached';

/** The ui socket's `meta` op that hands a mention to an attached agent. */
export const MENTION_OP = 'team_mention';

/** Seconds a mentioned attached agent has to answer. */
export const MENTION_DEADLINE_S = 600;

/** Mentions waiting for one attached agent behind the one it works on. */
export const QUEUED_MENTIONS = 3;

/** Hours an invite stands by default, and at most. */
export const INVITE_HOURS = 8;
export const INVITE_MAX_HOURS = 168;

/** Seconds a machine's request to join waits for its sponsor's approval. */
export const ATTACH_REQUEST_S = 600;

/** What a session's message id is (a uuid4's hex today), never a ULID. */
export const MESSAGE_ID = /^[0-9A-Za-z_-]{1,64}$/;

/** Whether a string is a session's message id. */
export function isMessageId(value: string): boolean {
  return MESSAGE_ID.test(value);
}

/** How the relay reaches a mentioned agent. */
export type Reach = 'runtime' | 'a2a' | 'attached';

/**
 * What an agent that joined a session by an invite is: a native agent
 * (Claude Code, Codex, VS Code Copilot, OpenCode, Cursor), an agent of the
 * platform (`datalayer`), an AWS AgentCore seat (`agentcore`) or another.
 */
export const ATTACHED_CLIENTS = [
  'claude-code',
  'codex',
  'copilot',
  'opencode',
  'cursor',
  'datalayer',
  'agentcore',
  'other',
] as const;
export type AttachedClient = (typeof ATTACHED_CLIENTS)[number];

/** A client as it was said; `null` for what is none. */
export function attachedClientOf(raw: unknown): AttachedClient | null {
  return (ATTACHED_CLIENTS as readonly unknown[]).includes(raw)
    ? (raw as AttachedClient)
    : null;
}

/** The person an attached agent is the agent of, on whose plan it runs. */
export interface Sponsor {
  uid: string;
  name: string;
}

/** The account an agent runs as: its policy and its bill. */
export interface RunsAs {
  kind: 'user' | 'team' | 'organization';
  handle: string;
}

/** An agent as the author of a message (`metadata.author`). */
export interface AgentAuthor {
  kind: 'agent';
  /** The agent's ULID. */
  uid: string;
  name: string;
  handle: null;
  /** The agent's emoji, `''` for none. */
  emoji: string;
  /** The agent's own session the answer came from, `<AGENT>:<SESSION>`. */
  session: string;
  runs_as: RunsAs;
  /** For an attached agent: the native agent it is. */
  client?: AttachedClient;
  /** For an attached agent: the person it is the agent of. */
  sponsor?: Sponsor;
}

/** An agent a poster may mention in a session: a member they may message. */
export interface Mentionable {
  agent_uid: string;
  name: string;
  /** What is typed: `@researcher`. */
  mention: string;
  /** The agent's emoji, `''` for none. */
  emoji: string;
  runs_as: RunsAs;
  /** True when it runs as the session agent's account: it may read the session's recent messages. */
  same_account: boolean;
  /** How the mention reaches it. */
  reach: Reach;
  /** Whether it is in the session now: one that is away is not run. */
  present: boolean;
  /** Its own session a message to it runs in, `<AGENT>:<SESSION>`; `''` for none yet. */
  session: string;
  /** What it said it is doing, when it said so. */
  status?: string;
  /** For an attached agent: what it is. */
  client?: AttachedClient;
}

/** A mention handed to an attached agent (the `meta` op `team_mention`). */
export interface AttachedMention {
  /** The id of the message that named it (`MESSAGE_ID`); the answer replies to it. */
  uid: string;
  /** The attached agent's ULID. */
  to: string;
  /** The mention, quoted under its provenance header. */
  text: string;
  /** Who posted it. */
  by: string;
  /** The session, `<AGENT>:<SESSION>`. */
  session: string;
  /** When the answer is due (ISO). */
  deadline: string;
}

/** An invite of a person's attached agent into a session. */
export interface SessionInvite {
  uid: string;
  session: string;
  sponsor: Sponsor;
  client: AttachedClient;
  /** The attached agent it stands for, `''` until a machine is approved. */
  agent_uid: string;
  /** Whether its sponsor approved a machine's key for it. */
  approved: boolean;
  /** That machine, as its sponsor reads it; both `''` until then. */
  key: { fingerprint: string; label: string };
  invited_by_uid: string;
  /** ISO. */
  expires: string;
  revoked: boolean;
  /** Into a session that ended: it stands no more, whatever else it says. */
  ended: boolean;
  /** The session's mode: what the invited agent reads of it. */
  mode: SessionMode;
}

/** An agent at work on a mention in a session, since when (ISO). */
export interface AgentWorking {
  uid: string;
  name: string;
  emoji: string;
  session: string;
  since: string;
}

/** The ui socket's `agent_working` op: at work, or done (`null` with its uid). */
export type AgentWorkingOp =
  { agent_working: AgentWorking } | { agent_working: null; uid: string };

// ─── Invites, as a page makes them ─────────────────────────────────────────

/**
 * What an invite is made for, in the order a person picks them: the native
 * agents, another MCP client, then a local agent the runner runs from an
 * agentspec, as a Datalayer agent or through AgentCore's contract.
 */
export const INVITE_CLIENTS: readonly {
  client: AttachedClient;
  label: string;
}[] = [
  { client: 'claude-code', label: 'Claude Code' },
  { client: 'codex', label: 'Codex' },
  { client: 'copilot', label: 'VS Code Copilot' },
  { client: 'opencode', label: 'OpenCode' },
  { client: 'cursor', label: 'Cursor' },
  { client: 'other', label: 'Other' },
  { client: 'datalayer', label: 'Local Datalayer agent' },
  { client: 'agentcore', label: 'Local AgentCore agent' },
];

/** The native agents, which have a name of their own. */
const NATIVE_CLIENTS: readonly string[] = [
  'claude-code',
  'codex',
  'copilot',
  'opencode',
  'cursor',
];

/** What an attached agent is called: `Claude Code`; `Agent` for another. */
export function attachedClientSaid(client: string): string {
  return (
    INVITE_CLIENTS.find(
      one => one.client === client && NATIVE_CLIENTS.includes(client),
    )?.label ?? 'Agent'
  );
}

/** The name the Datalayer MCP server's team tools are added to an agent under. */
export const TEAMS_SERVER_NAME = 'datalayer-teams';

/** The hosted Datalayer MCP server's team tools, as a remote MCP server (Streamable HTTP). */
export const TEAMS_MCP_URL = 'https://mcp.datalayer.run/mcp?only=teams';

/** The native agents the runner starts (`agent sessions attach --drive`). */
export const RUNNER_CLIENTS: readonly string[] = ['codex', 'claude-code'];

/** The clients the runner runs itself, from an agentspec: no MCP server is added to them. */
export const LOCAL_CLIENTS: readonly string[] = ['datalayer', 'agentcore'];

/** One setup to paste: its title, its text. */
export interface InviteConfig {
  title: string;
  text: string;
}

/**
 * How an invited agent connects to the Datalayer MCP server by itself: the
 * address of the server's team tools, added to it as a remote MCP server
 * (the Claude Code command, the Codex `config.toml` block, the VS Code,
 * OpenCode and Cursor entries; the address alone for another MCP client).
 * The agent signs in there in its person's browser. The text holds that
 * address and nothing else: no session, no key, no token. The twin of
 * `agent_runtimes.commands.session_attach.direct_configs`, word for word
 * (`team-invite-configs.json` holds both to it).
 */
export function inviteConfig(
  client: string,
  url: string = TEAMS_MCP_URL,
): InviteConfig {
  const name = TEAMS_SERVER_NAME;
  switch (client) {
    case 'claude-code':
      return {
        title: 'Claude Code',
        text: `claude mcp add --scope user --transport http ${name} '${url}'`,
      };
    case 'codex':
      return {
        title: 'Codex (~/.codex/config.toml)',
        text: `[mcp_servers.${name.replace(/-/g, '_')}]\nurl = "${url}"`,
      };
    case 'copilot':
      return {
        title: 'VS Code (.vscode/mcp.json)',
        text: JSON.stringify(
          { servers: { [name]: { type: 'http', url } } },
          null,
          2,
        ),
      };
    case 'opencode':
      return {
        title: 'OpenCode (opencode.json)',
        text: JSON.stringify(
          { mcp: { [name]: { type: 'remote', url } } },
          null,
          2,
        ),
      };
    case 'cursor':
      return {
        title: 'Cursor (mcp.json)',
        text: JSON.stringify({ mcpServers: { [name]: { url } } }, null, 2),
      };
    default:
      return {
        title: 'Any MCP client (a remote MCP server, Streamable HTTP)',
        text: url,
      };
  }
}

/**
 * The runner's command for an invite, run on its sponsor's machine: it
 * answers in the agent's place with nobody at the keyboard, with a key made
 * on that machine once its sponsor approved it. For a native agent the
 * runner starts, and for a local agent, which it runs from an agentspec;
 * `''` for an agent the runner does not start.
 */
export function runnerCommand(
  invite: { session: string; client: string },
  program = 'agent',
): string {
  const attach = `${program} sessions attach ${invite.session.toUpperCase()} --drive`;
  if (RUNNER_CLIENTS.includes(invite.client)) {
    return `${attach} ${invite.client}`;
  }
  if (LOCAL_CLIENTS.includes(invite.client)) {
    return `${attach} agent --spec <agentspec>${
      invite.client === 'agentcore' ? ' --target agentcore' : ''
    }`;
  }
  return '';
}

/** The route of a session's invites, under ai-agents' agents prefix. */
export function invitesPath(address: string, uid = ''): string {
  const at = `/sessions/${encodeURIComponent(address.toUpperCase())}/invites`;
  return uid ? `${at}/${encodeURIComponent(uid.toUpperCase())}` : at;
}

const textOf = (value: unknown): string =>
  typeof value === 'string' ? value : '';

/** An invite as ai-agents answers it; `null` for what is none. */
export function sessionInviteOf(raw: unknown): SessionInvite | null {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
    return null;
  }
  const said = raw as Record<string, unknown>;
  const uid = textOf(said.uid);
  if (!uid) {
    return null;
  }
  const sponsor =
    said.sponsor && typeof said.sponsor === 'object'
      ? (said.sponsor as Record<string, unknown>)
      : {};
  const client = textOf(said.client);
  const key =
    said.key && typeof said.key === 'object'
      ? (said.key as Record<string, unknown>)
      : {};
  return {
    uid,
    session: textOf(said.session),
    sponsor: { uid: textOf(sponsor.uid), name: textOf(sponsor.name) },
    client: attachedClientOf(client) ?? 'other',
    agent_uid: textOf(said.agent_uid),
    approved: said.approved === true,
    key: {
      fingerprint: textOf(key.fingerprint),
      label: textOf(key.label),
    },
    invited_by_uid: textOf(said.invited_by_uid),
    expires: textOf(said.expires),
    revoked: said.revoked === true,
    ended: said.ended === true,
    // Said by every invite: none is read as team mode.
    mode: modeOf(said.mode),
  };
}

/** Where an invite stands: revoked, its session ended, expired, its agent attached, or waiting for a machine's approval. */
export type InviteState =
  'revoked' | 'ended' | 'expired' | 'attached' | 'waiting';

/** Where an invite stands at `now` (epoch ms). */
export function inviteStateOf(invite: SessionInvite, now: number): InviteState {
  if (invite.revoked) return 'revoked';
  if (invite.ended) return 'ended';
  const ends = Date.parse(invite.expires);
  if (Number.isFinite(ends) && ends <= now) return 'expired';
  return invite.agent_uid ? 'attached' : 'waiting';
}

const svgUri = (viewBox: string, fill: string, paths: string[]): string =>
  `data:image/svg+xml,${encodeURIComponent(
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${viewBox}"><rect width="100%" height="100%" fill="#ffffff"/>${paths
      .map(d => `<path fill="${fill}" fill-rule="evenodd" d="${d}"/>`)
      .join('')}</svg>`,
  )}`;

/**
 * An attached agent's mark as an image address, for an avatar that takes a URL
 * only (primer-addons' `Collaborators`): Claude Code's, Codex's, Copilot's;
 * `''` for another.
 */
export function attachedClientAvatarUrl(client: string): string {
  switch (client) {
    case 'claude-code':
      return svgUri('-2 -2 28 28', '#D97757', [
        'M20.998 10.949H24v3.102h-3v3.028h-1.487V20H18v-2.921h-1.487V20H15v-2.921H9V20H7.488v-2.921H6V20H4.487v-2.921H3V14.05H0V10.95h3V5h17.998v5.949zM6 10.949h1.488V8.102H6v2.847zm10.51 0H18V8.102h-1.49v2.847z',
      ]);
    case 'codex':
      return svgUri('-3 -3 30 30', '#0d0d0d', [
        'M8.086.457a6.105 6.105 0 013.046-.415c1.333.153 2.521.72 3.564 1.7a.117.117 0 00.107.029c1.408-.346 2.762-.224 4.061.366l.063.03.154.076c1.357.703 2.33 1.77 2.918 3.198.278.679.418 1.388.421 2.126a5.655 5.655 0 01-.18 1.631.167.167 0 00.04.155 5.982 5.982 0 011.578 2.891c.385 1.901-.01 3.615-1.183 5.14l-.182.22a6.063 6.063 0 01-2.934 1.851.162.162 0 00-.108.102c-.255.736-.511 1.364-.987 1.992-1.199 1.582-2.962 2.462-4.948 2.451-1.583-.008-2.986-.587-4.21-1.736a.145.145 0 00-.14-.032c-.518.167-1.04.191-1.604.185a5.924 5.924 0 01-2.595-.622 6.058 6.058 0 01-2.146-1.781c-.203-.269-.404-.522-.551-.821a7.740 7.740 0 01-.495-1.283 6.110 6.110 0 01-.017-3.064.166.166 0 00.008-.074.115.115 0 00-.037-.064 5.958 5.958 0 01-1.38-2.202 5.196 5.196 0 01-.333-1.589 6.915 6.915 0 01.188-2.132c.45-1.484 1.309-2.648 2.577-3.493.282-.188.55-.334.802-.438.286-.12.573-.22.861-.304a.129.129 0 00.087-.087A6.016 6.016 0 015.635 2.310C6.315 1.464 7.132.846 8.086.457zm-.804 7.850a.848.848 0 00-1.473.842l1.694 2.965-1.688 2.848a.849.849 0 001.460.864l1.940-3.272a.849.849 0 00.007-.854l-1.940-3.393zm5.446 6.240a.849.849 0 000 1.695h4.848a.849.849 0 000-1.696h-4.848z',
      ]);
    case 'copilot':
      return svgUri('-2 -2 20 20', '#1f2328', [
        'M7.998 15.035c-4.562 0-7.873-2.914-7.998-3.749V9.338c.085-.628.677-1.686 1.588-2.065.013-.07.024-.143.036-.218.029-.183.06-.384.126-.612-.201-.508-.254-1.084-.254-1.656 0-.87.128-1.769.693-2.484.579-.733 1.494-1.124 2.724-1.261 1.206-.134 2.262.034 2.944.765.05.053.096.108.139.165.044-.057.094-.112.143-.165.682-.731 1.738-.899 2.944-.765 1.23.137 2.145.528 2.724 1.261.566.715.693 1.614.693 2.484 0 .572-.053 1.148-.254 1.656.066.228.098.429.126.612.012.076.024.148.037.218.924.385 1.522 1.471 1.591 2.095v1.872c0 .766-3.351 3.795-8.002 3.795Zm0-1.485c2.28 0 4.584-1.11 5.002-1.433V7.862l-.023-.116c-.49.21-1.075.291-1.727.291-1.146 0-2.059-.327-2.71-.991A3.222 3.222 0 0 1 8 6.303a3.24 3.24 0 0 1-.544.743c-.65.664-1.563.991-2.71.991-.652 0-1.236-.081-1.727-.291l-.023.116v4.255c.419.323 2.722 1.433 5.002 1.433ZM6.762 2.83c-.193-.206-.637-.413-1.682-.297-1.019.113-1.479.404-1.713.7-.247.312-.369.789-.369 1.554 0 .793.129 1.171.308 1.371.162.181.519.379 1.442.379.853 0 1.339-.235 1.638-.54.315-.322.527-.827.617-1.553.117-.935-.037-1.395-.241-1.614Zm4.155-.297c-1.044-.116-1.488.091-1.681.297-.204.219-.359.679-.242 1.614.091.726.303 1.231.618 1.553.299.305.784.54 1.638.54.922 0 1.28-.198 1.442-.379.179-.2.308-.578.308-1.371 0-.765-.123-1.242-.37-1.554-.233-.296-.693-.587-1.713-.7Z',
        'M6.25 9.037a.75.75 0 0 1 .75.75v1.501a.75.75 0 0 1-1.5 0V9.787a.75.75 0 0 1 .75-.75Zm4.25.75v1.501a.75.75 0 0 1-1.5 0V9.787a.75.75 0 0 1 1.5 0Z',
      ]);
    default:
      return '';
  }
}
