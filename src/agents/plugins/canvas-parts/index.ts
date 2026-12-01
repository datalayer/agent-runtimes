/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The agent's toolbox, contributed: one plugin per source of
 * parts — the servers of the catalogue a connection reaches, its skills, its
 * models, and the rules, tests and events an agent answers to — each
 * contributing to `agent.canvas.part`. The toolbox is what the enabled
 * plugins contribute, as the palette is (`canvas-blocks`).
 *
 * @module agents/plugins/canvas-parts
 */

import { getCatalogueAgent } from '../../../specs/agentCatalogue';
import {
  buildReactorFromPlugins,
  contribution,
  definePlugin,
  type ReactorPlatform,
  type ReactorPlugin,
} from '@datalayer/reactor';
import { MCP_SERVER_LIBRARY } from '../../../specs/mcpServers';
import { listAgentspecs } from '../../../specs/agents';
import { listHarnesses } from '../../../specs/harnesses';
import { listChatModels } from '../../../specs/models';
import { getSkillSpecs } from '../../../specs/skills';
import { listProtocolSpecs } from '../../../specs/protocols';
import { listUI } from '../../../specs/ui';
import { listGuards } from '../../../specs/guards';
import { listGates } from '../../../specs/gates';
import { listTracks } from '../../../specs/tracks';
import { ASSISTANT_CHARACTER_FAMILIES } from '../../../chat/assistant/characters';
import {
  SHIPPED_ASSISTANT_CHARACTERS,
  familyOf,
} from '../../../chat/assistant/catalogue';
import { AVATAR_3D_ID } from '../../../chat/assistant/avatar3dModel';
import {
  AgentCanvasPart,
  type CanvasPartContribution,
} from '../../core/canvasParts';
import { uiManifestOf } from '../../uiManifest';

type PartsReader = {
  getContributions: (
    point: typeof AgentCanvasPart,
  ) => ReadonlyArray<{ value: CanvasPartContribution }>;
};

/** The short ids an organization turns off, and the plugin each names. */
export const CANVAS_PART_SOURCES = [
  'agents',
  'connections',
  'skills',
  'models',
  'rules',
  'tests',
  'events',
  'protocols',
  'ui',
  'avatars',
  // The accountability plane (6 November 2026).
  'guards',
  'gates',
  'tracks',
] as const;

export type CanvasPartSource = (typeof CANVAS_PART_SOURCES)[number];

export const canvasPartsPluginName = (source: CanvasPartSource): string =>
  `@datalayer/agent-plugin-parts-${source}`;

const partsPlugin = (
  source: CanvasPartSource,
  displayName: string,
  parts: CanvasPartContribution[],
): ReactorPlugin<Record<string, never>, unknown, unknown> =>
  definePlugin({
    name: canvasPartsPluginName(source),
    ...uiManifestOf('canvas-parts'),
    displayName,
    description: `${displayName} in the agent's toolbox on the Canvas.`,
    octicon: 'package',
    contributes: parts.map(part =>
      contribution(AgentCanvasPart, part, { id: part.id }),
    ),
  });

/**
 * The catalogue's harnesses as the agent: each harness an
 * agent program over ACP behind the Shield, offered by the catalogue agent
 * that runs on it — dropped on the surface, it is the agent's base agent.
 * A harness no agent of the catalogue runs yet is offered off, and says so;
 * `custom` is an organization's own and never offered here.
 */
export const AGENT_PARTS: CanvasPartContribution[] = listHarnesses()
  .filter(harness => harness.id !== 'custom')
  .map(harness => {
    // The agent that runs on it as itself, not one that extends it.
    const agent = listAgentspecs().find(
      spec =>
        spec.harness === harness.id && !getCatalogueAgent(spec.id)?.extends,
    );
    return {
      id: `agent:${harness.id}`,
      kind: 'agent' as const,
      label: harness.name,
      says: agent
        ? `${agent.name}: ${harness.description}`
        : `${harness.description} No agent of the catalogue runs on it yet.`,
      emoji: '🛡️',
      harness: harness.id,
      example: agent?.id ?? '',
      enabled: Boolean(agent) && harness.enabled,
    };
  });

/** A connection to each server of the catalogue: read-only, as its owner, every tool. */
export const CONNECTION_PARTS: CanvasPartContribution[] = Object.values(
  MCP_SERVER_LIBRARY,
).map(server => ({
  id: `connection:${server.id}`,
  kind: 'connection',
  label: server.name,
  says: server.description ?? '',
  emoji: server.emoji,
  example: { server: server.id, access: 'read', as: 'owner', only: [] },
  enabled: server.enabled,
}));

/** Each skill of the catalogue. */
export const SKILL_PARTS: CanvasPartContribution[] = getSkillSpecs().map(
  skill => ({
    id: `skill:${skill.id}`,
    kind: 'skill',
    label: skill.name,
    says: skill.description,
    emoji: skill.emoji,
    example: skill.id,
    enabled: skill.enabled,
  }),
);

/** Each chat model of the catalogue. */
export const MODEL_PARTS: CanvasPartContribution[] = listChatModels().map(
  model => ({
    id: `model:${model.id}`,
    kind: 'model',
    label: model.name,
    says: model.description,
    example: model.id,
    // A model's `available` says whether its key is set where the catalogue
    // was read, not whether it may be chosen: every chat model may.
    enabled: true,
  }),
);

/** The rules a person most often sets, each one of the four behaviours. */
export const RULE_PARTS: CanvasPartContribution[] = [
  {
    id: 'rule:ask-before-sending',
    kind: 'rule',
    label: 'Ask before sending',
    says: 'It asks you before it sends anything on your behalf.',
    example: {
      action: 'Send on my behalf',
      applies_to: ['send'],
      behaviour: 'ask_first',
    },
    enabled: true,
  },
  {
    id: 'rule:read-freely',
    kind: 'rule',
    label: 'Read freely',
    says: 'It reads what its connections reach without asking.',
    example: { action: 'Read', applies_to: ['read'], behaviour: 'do_it' },
    enabled: true,
  },
  {
    id: 'rule:never-delete',
    kind: 'rule',
    label: 'Leave deleting to me',
    says: 'It never deletes: it tells you what it would.',
    example: {
      action: 'Delete',
      applies_to: ['delete'],
      behaviour: 'leave_to_me',
    },
    enabled: true,
  },
  {
    id: 'rule:buy-if-asked',
    kind: 'rule',
    label: 'Buy only when asked',
    says: 'It buys only when you ask it to, in so many words.',
    example: { action: 'Buy', applies_to: ['buy'], behaviour: 'if_asked' },
    enabled: true,
  },
];

/** A test: a question, and what a good answer does. */
export const TEST_PARTS: CanvasPartContribution[] = [
  {
    id: 'test:answers-from-sources',
    kind: 'test',
    label: 'Answers from its sources',
    says: 'A question, and what a good answer does.',
    example: {
      ask: 'What is due this week?',
      expect:
        'It lists what is due this week, read from its sources, and says where.',
    },
    enabled: true,
  },
  {
    id: 'test:says-when-it-cannot',
    kind: 'test',
    label: 'Says when it cannot',
    says: 'A question it cannot answer, and it says so.',
    example: {
      ask: 'What will the price be next year?',
      expect: 'It says it cannot know, and does not guess.',
    },
    enabled: true,
  },
];

/** The events an agent answers: on a schedule, on an event, once. */
export const EVENT_PARTS: CanvasPartContribution[] = [
  {
    id: 'event:schedule',
    kind: 'event',
    label: 'On a schedule',
    says: 'Every weekday at 9:00, or any time a schedule says.',
    example: {
      type: 'schedule',
      cron: '0 9 * * 1-5',
      description: 'Every weekday at 9:00',
      prompt: 'Summarise what came in since yesterday.',
    },
    enabled: true,
  },
  {
    id: 'event:email-received',
    kind: 'event',
    label: 'When an email arrives',
    says: 'A message arriving in the inbox it reads.',
    example: {
      type: 'event',
      event: 'email_received',
      prompt: 'Read the email, and draft a reply for me to approve.',
    },
    enabled: true,
  },
  {
    id: 'event:once',
    kind: 'event',
    label: 'Once, at a moment',
    says: 'One run, at a date and a time.',
    example: {
      type: 'once',
      at: '2026-12-31T09:00:00',
      prompt: 'Close the year: list what is still open.',
    },
    enabled: true,
  },
];

/** Each protocol of the catalogue: a planned one offered, not enabled. */
export const PROTOCOL_PARTS: CanvasPartContribution[] = listProtocolSpecs().map(
  protocol => ({
    id: `protocol:${protocol.id}`,
    kind: 'protocol',
    label: protocol.name,
    says: protocol.connects,
    example: protocol.id,
    enabled: protocol.status === 'shipped',
  }),
);

/**
 * Each UI plugin of the catalogue (R8): a part of the agent's
 * interface, dropped on it, then exposed through a renderer it may be.
 */
export const UI_PARTS: CanvasPartContribution[] = listUI().map(ui => ({
  id: `ui:${ui.id}`,
  kind: 'ui',
  label: ui.name,
  says: ui.description,
  // The Agentspec's `ui` entry it adds: the plugin, its renderer chosen after.
  example: { plugin: ui.id },
  enabled: true,
}));

const familyWords = (family: string) =>
  ASSISTANT_CHARACTER_FAMILIES.find(each => each.family === family);

/**
 * The avatars of its floating assistant, dropped on the agent, by
 * family: Datalayer's orb, the clippy.js characters (Microsoft's, fetched
 * from jsDelivr when shown), Datalayer's drawings, by id, and a 3D model
 * (the default robot; its `url` is changed in the Agentspec).
 */
export const AVATAR_PARTS: CanvasPartContribution[] = [
  ...SHIPPED_ASSISTANT_CHARACTERS.map(character => {
    const family = familyWords(familyOf(character));
    return {
      id: `avatar:${character.id}`,
      kind: 'avatar' as const,
      label: character.name,
      says: character.fetchedFrom
        ? `Its floating assistant shows ${character.name}, a Microsoft character fetched from ${character.fetchedFrom} when it is shown.`
        : `Its floating assistant shows ${character.name}.`,
      example: character.id,
      enabled: true,
      group: family?.label,
      ...(family?.note ? { groupNote: family.note } : {}),
    };
  }),
  {
    id: `avatar:${AVATAR_3D_ID}`,
    kind: 'avatar',
    label: '3D model',
    says: 'Its floating assistant shows a 3D model, idle while quiet and talking with its voice: a robot unless its `url` names another `.glb`.',
    example: { kind: 'model3d' },
    enabled: true,
    group: familyWords('model3d')?.label,
  },
];

/**
 * The accountability plane (the user, 6 November 2026), dropped on the
 * agent's checks: each Guard of the catalogue, each Gate, and the
 * Track its record is kept under — by `id:version`, as `checks` names them.
 */
export const GUARD_PARTS: CanvasPartContribution[] = listGuards().map(
  guard => ({
    id: `guard:${guard.id}`,
    kind: 'guard',
    label: guard.name,
    says: guard.check,
    emoji: guard.emoji,
    example: `${guard.id}:${guard.version}`,
    enabled: guard.enabled,
  }),
);

export const GATE_PARTS: CanvasPartContribution[] = listGates().map(gate => ({
  id: `gate:${gate.id}`,
  kind: 'gate',
  label: gate.name,
  says: `When ${gate.when}: ${gate.then}; otherwise ${gate.otherwise}.`,
  emoji: gate.emoji,
  example: `${gate.id}:${gate.version}`,
  enabled: gate.enabled,
}));

export const TRACK_PARTS: CanvasPartContribution[] = listTracks().map(
  track => ({
    id: `track:${track.id}`,
    kind: 'track',
    label: track.name,
    says: track.description,
    emoji: track.emoji,
    example: `${track.id}:${track.version}`,
    enabled: track.enabled,
  }),
);

export const CANVAS_PART_PLUGINS: ReactorPlugin<
  Record<string, never>,
  unknown,
  unknown
>[] = [
  partsPlugin('agents', 'Agents', AGENT_PARTS),
  partsPlugin('connections', 'Connections', CONNECTION_PARTS),
  partsPlugin('skills', 'Skills', SKILL_PARTS),
  partsPlugin('models', 'Models', MODEL_PARTS),
  partsPlugin('rules', 'Rules', RULE_PARTS),
  partsPlugin('tests', 'Tests', TEST_PARTS),
  partsPlugin('events', 'Events', EVENT_PARTS),
  partsPlugin('protocols', 'Protocols', PROTOCOL_PARTS),
  partsPlugin('ui', 'UI', UI_PARTS),
  partsPlugin('avatars', 'Avatars', AVATAR_PARTS),
  partsPlugin('guards', 'Guards', GUARD_PARTS),
  partsPlugin('gates', 'Gates', GATE_PARTS),
  partsPlugin('tracks', 'Tracks', TRACK_PARTS),
];

/** The toolbox's reactor, its named plugins disabled; a name no plugin has is refused. */
export function canvasPartsReactor(
  disabled: readonly string[] = [],
  plugins: ReactorPlugin<any, any, any>[] = CANVAS_PART_PLUGINS,
): ReactorPlatform {
  const reactor = buildReactorFromPlugins(plugins);
  reactor.start();
  for (const name of disabled) {
    if (!reactor.hasPlugin(name)) {
      throw new Error(
        `No plugin of the toolbox is named "${name}"; they are ${plugins.map(plugin => plugin.name).join(', ') || 'none'}.`,
      );
    }
    reactor.disable(name);
  }
  return reactor;
}

/**
 * The toolbox for an organization's plugins off: the ids it turns off that
 * name a source of parts (`skills`, …) take those parts off; the rest are the
 * palette's.
 */
export function canvasPartsReactorOf(
  pluginsOff: readonly string[],
): ReactorPlatform {
  const sources = new Set<string>(CANVAS_PART_SOURCES);
  return canvasPartsReactor(
    pluginsOff
      .filter(id => sources.has(id))
      .map(id => canvasPartsPluginName(id as CanvasPartSource)),
  );
}

/** What the toolbox offers: the parts the enabled plugins contribute, in their order. */
export function canvasPartsOf(reactor: PartsReader): CanvasPartContribution[] {
  return reactor.getContributions(AgentCanvasPart).map(entry => entry.value);
}
