/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A session's address, `<AGENT_ULID>:<SESSION_ULID>`, and the ULIDs it is made of — the one module every
 * portable entry may reach for an address: it imports nothing, so the hosts entry reads it without
 * reaching the sessions client or ChatMessage's type chain.
 *
 * @module portable/addresses
 */

/** A ULID: 26 characters of Crockford's base32. */
const ULID = /^[0-9A-HJKMNP-TV-Z]{26}$/;

/** Whether `value` is a ULID, in either case. */
export const isUlid = (value: string): boolean =>
  ULID.test(String(value || '').toUpperCase());

/** `value` as a ULID, uppercased; a sentence naming `what` it was meant to be when it is none. */
export function ulidOf(value: string, what: string): string {
  const candidate = String(value || '')
    .trim()
    .toUpperCase();
  if (!ULID.test(candidate)) {
    throw new Error(
      `${what} is a ULID, 26 characters of Crockford's base32, not ${JSON.stringify(value)}.`,
    );
  }
  return candidate;
}

/** A session's address: its agent's ULID and its own. */
export type SessionAddress = { agentUid: string; sessionUid: string };

/** The address of a session, `<AGENT_ULID>:<SESSION_ULID>`. */
export const addressOf = (agentUid: string, sessionUid: string): string =>
  `${ulidOf(agentUid, "An agent's uid")}:${ulidOf(sessionUid, "A session's uid")}`;

/** An address from its text; a sentence when it is not `<AGENT_ULID>:<SESSION_ULID>`. */
export function parseAddress(text: string): SessionAddress {
  const given = String(text || '').trim();
  const colon = given.indexOf(':');
  if (colon <= 0 || colon === given.length - 1) {
    throw new Error(
      `A session address is <AGENT_ULID>:<SESSION_ULID>, not ${JSON.stringify(given)}.`,
    );
  }
  return {
    agentUid: ulidOf(given.slice(0, colon), "The agent's uid of an address"),
    sessionUid: ulidOf(
      given.slice(colon + 1),
      "The session's uid of an address",
    ),
  };
}

/** Whether `text` is a session address. */
export function isAddress(text: string): boolean {
  try {
    parseAddress(text);
    return true;
  } catch {
    return false;
  }
}

/** The session routes of one agent on a runtime: `/api/v1/agents/{agent_uid}/sessions`. */
export const sessionsPathOf = (agentUid: string): string =>
  `/api/v1/agents/${ulidOf(agentUid, "The agent's uid")}/sessions`;
