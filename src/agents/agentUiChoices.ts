/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The UI an agent brings to its chat, and where each goes, read from its spec
 * and its components' specs alone — no plugin loaded. What
 * `agents/agentUiPlugins` mounts, and what a page lists without mounting
 * anything (the Canvas offers an agent's base agent's own UI first: the
 * user).
 *
 * @module agents/agentUiChoices
 */

import { getAgentspecs } from '../specs/agents';
import { getSkillSpec } from '../specs/skills';
import { UI_CATALOGUE } from '../specs/ui';
import type { AgentSpec, UiChoice } from '../types/agentspecs';
import { mergeAgentOntoExtended } from './agents/agentspec';
import type { UiPlacement } from './toolCards/chrome';

/** A UI the chat injects, where it goes. */
export type AgentUiChoice = {
  plugin: string;
  placement: UiPlacement;
  renderer?: string;
  tab?: string;
  /** Its settings, over the plugin's defaults (its UI spec's `settings`). */
  settings?: Record<string, unknown>;
};

/** The settings a choice gives its plugin, when it gives any. */
export function settingsOf(
  choice: UiChoice | AgentUiChoice,
): Record<string, unknown> | undefined {
  const { settings } = choice as { settings?: unknown };
  return settings && typeof settings === 'object' && !Array.isArray(settings)
    ? (settings as Record<string, unknown>)
    : undefined;
}

/** Where a UI goes: its declaration's placement, else its spec's first, else a message. */
export function placementOf(choice: UiChoice): UiPlacement {
  return (
    choice.placement ??
    UI_CATALOGUE[choice.plugin]?.placements?.[0] ??
    'message'
  );
}

/** What the chat knows of the agent's components while it runs. */
export type AgentUiComponents = {
  /** The MCP servers running, by id; unsaid, the spec's, but those left out. */
  running?: readonly string[];
  /** The skills enabled, by id; unsaid, the spec's, but those left out. */
  skills?: readonly string[];
  /** The optional servers and skills left out (their secret missing), by id. */
  leftOut?: readonly string[];
};

const bare = (id: string): string => id.split(':')[0];

/**
 * The chat's UI, each where it goes: the agent's own
 * `ui`, then the `ui` of each MCP server running, of each skill enabled, of
 * each backend tool it carries — each plugin once, at the first placement
 * named. An optional server or skill left out brings none.
 */
export function agentUiChoicesOf(
  specId: string | undefined,
  components: AgentUiComponents = {},
): AgentUiChoice[] {
  // By its id, with or without its version (`marketer:0.0.1`); a former id
  // (renamed_from_apps.json) is the agent it is now.
  const spec = specId ? getAgentspecs(specId) : undefined;
  if (!spec) {
    return [];
  }
  const leftOut = new Set((components.leftOut ?? []).map(bare));
  const running = components.running
    ? new Set(components.running.map(bare))
    : undefined;
  const enabledSkills = components.skills
    ? new Set(components.skills.map(bare))
    : undefined;
  const servers = (spec.mcpServers ?? []).filter(
    server =>
      server &&
      !leftOut.has(server.id) &&
      (running === undefined || running.has(server.id)),
  );
  const skills = (spec.skills ?? []).filter(
    skill =>
      skill &&
      !leftOut.has(skill.id) &&
      (enabledSkills === undefined || enabledSkills.has(skill.id)),
  );
  const named: UiChoice[] = [
    ...(spec.ui ?? []),
    ...servers.flatMap(server => server.ui ?? []),
    ...skills.flatMap(skill => getSkillSpec(skill.id)?.ui ?? []),
    ...(spec.backendTools ?? []).filter(Boolean).flatMap(tool => tool.ui ?? []),
  ];
  const seen = new Set<string>();
  const choices: AgentUiChoice[] = [];
  for (const choice of named) {
    if (seen.has(choice.plugin)) {
      continue;
    }
    seen.add(choice.plugin);
    const settings = settingsOf(choice);
    choices.push({
      plugin: choice.plugin,
      placement: placementOf(choice),
      ...(choice.renderer ? { renderer: choice.renderer } : {}),
      ...(choice.tab ? { tab: choice.tab } : {}),
      ...(settings ? { settings } : {}),
    });
  }
  return choices;
}

/** The chat's UI, by id, in order (`agentUiChoicesOf` without the placements). */
export function agentUiIdsOf(
  specId: string | undefined,
  components: AgentUiComponents = {},
): string[] {
  return agentUiChoicesOf(specId, components).map(choice => choice.plugin);
}

/** The UI plugin ids of an agent spec: its own and its components'. */
export function uiPluginIdsOfSpec(specId: string | undefined): string[] {
  return agentUiIdsOf(specId);
}

/**
 * The attributes an agent and its agent both have, in the same shape,
 * that the page reads of an agent: said over its agent's here. Its
 * skills and backend tools are the runtime's to say over its agent's, from
 * its Agentspec (agentspecs' `effective_app`): the page has its agent's as
 * resolved specs.
 */
export const SAID_OVER_AGENT = [
  'ui',
  'tags',
  'protocols',
  'description',
  'presentation',
  'goal',
  'memory',
  'model',
] as const;

/** The agent it extends, as the page knows it. */
function agentOfSpec(ref: string): Record<string, unknown> | undefined {
  // A former id (renamed_from_apps.json) is the agent it is now.
  const agent = ref ? getAgentspecs(ref) : undefined;
  return agent as unknown as Record<string, unknown> | undefined;
}

/**
 * An agent said over its agent, for what the page reads (`SAID_OVER_AGENT`): its agent's `ui`
 * first — the agent it extends, resolved — then its own, each
 * plugin once, its own entry replacing its agent's for the same plugin; its
 * agent's tags and protocols then its own; its agent's description,
 * presentation, goal, memory and model where it says nothing; what it says
 * `null` (`resets`) not inherited, a list it opens with `!replace` its own
 * alone (`mergeAgentOntoExtended`, agentspecs' `merge_spec`). As it is for an agent that extends none, or one this page does not know.
 */
export function resolveAgentOf<
  T extends Pick<AgentSpec, 'extends'> & Partial<AgentSpec>,
>(app: T): T {
  const agent = agentOfSpec(app.extends ?? '');
  if (!agent) {
    return app;
  }
  const own = app as unknown as Record<string, unknown>;
  const base: Record<string, unknown> = {};
  const over: Record<string, unknown> = {};
  for (const key of SAID_OVER_AGENT) {
    if (agent[key] === undefined || agent[key] === null) {
      continue;
    }
    base[key] = agent[key];
    // What its list says of its agent's (`!replace`, `!remove <ref>`) is
    // said first in it, as it was written.
    const said = app.directives?.[key];
    over[key] = (app.resets ?? []).includes(key)
      ? null
      : said && Array.isArray(own[key])
        ? [...said, ...(own[key] as unknown[])]
        : own[key];
  }
  const merged = mergeAgentOntoExtended(base, over);
  const result: Record<string, unknown> = { ...own };
  for (const key of Object.keys(base)) {
    // Reset: its own default stays.
    if (key in merged) {
      result[key] = merged[key];
    }
  }
  return result as T;
}

/** The UI plugins an agent is drawn with: its agent's, then its own (`resolveAgentOf`). */
export function effectiveUiOf(
  app: Pick<AgentSpec, 'extends' | 'ui'> & Partial<AgentSpec>,
): UiChoice[] {
  return [...(resolveAgentOf(app).ui ?? [])];
}
