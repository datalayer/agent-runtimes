/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * What the chat shows approved for a conversation.
 *
 * An approval given inline stands in the conversation it was given in, and
 * nowhere else: the runtime keeps it there, and asks again in a new chat
 * with the same agent. So what the chat notes of it is kept with its
 * conversation, and shown only there. What the menu's Approved toggle says
 * is the agent's, in every conversation.
 */

import type { Standing } from '../../portable/approvals';

/** The approvals noted as standing, and the conversation they stand in. */
export interface StandingNotes {
  conversation: string;
  skills: ReadonlySet<string>;
  tools: ReadonlyMap<string, ReadonlySet<string>>;
}

const NOTHING: StandingNotes = {
  conversation: '',
  skills: new Set(),
  tools: new Map(),
};

/** Nothing stands. */
export const noStanding = (): StandingNotes => NOTHING;

/** What stands in `conversation`: nothing when the notes are another's. */
export function standingIn(
  notes: StandingNotes,
  conversation: string,
): StandingNotes {
  return conversation && notes.conversation === conversation ? notes : NOTHING;
}

/** The notes once `standing` stands in `conversation`: another's are dropped. */
export function noteStanding(
  notes: StandingNotes,
  conversation: string,
  standing: Standing,
): StandingNotes {
  const here = standingIn(notes, conversation);
  if (standing.kind === 'skill') {
    return {
      conversation,
      skills: new Set(here.skills).add(standing.skill),
      tools: here.tools,
    };
  }
  const tools = new Map(here.tools);
  tools.set(
    standing.server,
    new Set(tools.get(standing.server) ?? []).add(standing.tool),
  );
  return { conversation, skills: here.skills, tools };
}

/**
 * The skills shown approved in `conversation`: the agent's (`approved`),
 * those standing there, then the menu's own word (`toggled`) over both.
 */
export function approvedSkillsShown(
  approved: ReadonlySet<string>,
  toggled: ReadonlyMap<string, boolean>,
  notes: StandingNotes,
  conversation: string,
): Set<string> {
  const shown = new Set(approved);
  standingIn(notes, conversation).skills.forEach(skill => shown.add(skill));
  toggled.forEach((on, skill) => {
    if (on) {
      shown.add(skill);
    } else {
      shown.delete(skill);
    }
  });
  return shown;
}

/**
 * The tools shown approved in `conversation`, by server: the agent's
 * (`approved`, returned as it is when nothing stands there) and those
 * standing there.
 */
export function approvedToolsShown(
  approved: Map<string, Set<string>>,
  notes: StandingNotes,
  conversation: string,
): Map<string, Set<string>> {
  const standing = standingIn(notes, conversation).tools;
  if (standing.size === 0) {
    return approved;
  }
  const shown = new Map(approved);
  standing.forEach((tools, server) => {
    shown.set(server, new Set([...(shown.get(server) ?? []), ...tools]));
  });
  return shown;
}
