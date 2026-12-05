/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The Agent Inspector over the page: a dialog of nearly the whole window,
 * the inspector loaded only when it opens, drawing the spans the agent's
 * chat or team records into its tracer. Esc closes it.
 *
 * Given the agents of a scene, it has three views behind one switch
 * (the user, 5 December 2026): *Activity*, the spans; *Scene*, the agents
 * drawn as the page draws them (`scene`), else as a card each; *Specs*,
 * each agent's spec as the YAML it is written in (`specToYaml`, the spec
 * preview's), one agent at a time, with Copy.
 *
 * @module components/inspector/AgentInspectorDialog
 */

import type { JSX, ReactNode } from 'react';
import { Suspense, lazy, useState } from 'react';
import { Button, Dialog, SegmentedControl, Text } from '@primer/react';
import { CopyIcon } from '@primer/octicons-react';
import { Box, Card } from '@datalayer/primer-addons';
import type { OtelLiveTracer } from '@datalayer/core/lib/otel/live';
import { specToYaml } from '../specs/SpecPayloadPreview';

const AgentInspector = lazy(() => import('./AgentInspector'));

/**
 * Nearly the whole window, as the browser session's dialog: up to 1400px
 * wide and 90% of the window's height, past Primer's xlarge (960px) (the
 * user, 5 December 2026). `&&&` outweighs Primer's own width and height.
 */
export const AGENT_INSPECTOR_DIALOG_SX = {
  '&&&': {
    width: 'min(1400px, calc(100vw - 32px))',
    maxWidth: 'calc(100vw - 32px)',
    height: 'calc(90vh)',
    maxHeight: 'calc(100vh - 32px)',
  },
} as const;

/** An agent of the scene: its name, its face, its spec. */
export type AgentInspectorMember = {
  id: string;
  name: string;
  /** Its face, an emoji. */
  emoji?: string;
  /** Its spec, as the catalogue or its owner wrote it. */
  spec?: unknown;
  /** One line under its name: where it runs, its role. */
  line?: string;
};

/** The dialog's views: the spans, the scene, the specs. */
export type AgentInspectorView = 'activity' | 'scene' | 'specs';

export type AgentInspectorDialogProps = {
  tracer: OtelLiveTracer | null;
  /** The agents of the scene: the Scene view draws them, the Specs view shows their specs. */
  members?: readonly AgentInspectorMember[];
  /** The scene as the page draws it (its graph): the Scene view, in place of a card per agent. */
  scene?: ReactNode;
  /** The view shown first: Activity unless said. */
  defaultView?: AgentInspectorView;
  /** The dialog's title. */
  title?: string;
  /** One agent's own spans (`AgentInspector`'s `agent`); all of them without. */
  agent?: string;
  onClose: () => void;
};

const field = (spec: unknown, key: string): unknown =>
  spec && typeof spec === 'object'
    ? (spec as Record<string, unknown>)[key]
    : undefined;

/** A spec's model, as it names it. */
export const modelOfSpec = (spec: unknown): string | undefined => {
  const model = field(spec, 'model');
  return typeof model === 'string' && model ? model : undefined;
};

/** How many tools a spec gives its agent: its MCP servers, skills and tools. */
export const toolCountOfSpec = (spec: unknown): number =>
  [
    'mcp_servers',
    'mcpServers',
    'skills',
    'tools',
    'frontend_tools',
    'frontendTools',
  ]
    .map(key => field(spec, key))
    .reduce<number>(
      (n, value) => n + (Array.isArray(value) ? value.length : 0),
      0,
    );

/** The agents of the scene, a card each: face, name, line, model, tools. */
function SceneMembers({
  members,
}: {
  members: readonly AgentInspectorMember[];
}): JSX.Element {
  return (
    <Box
      display="grid"
      gap={3}
      gridTemplateColumns="repeat(auto-fill, minmax(220px, 1fr))"
      data-agent-inspector-scene-members=""
    >
      {members.map(member => {
        const model = modelOfSpec(member.spec);
        const tools = toolCountOfSpec(member.spec);
        return (
          <Card
            key={member.id}
            border
            shadow="none"
            p={3}
            display="grid"
            gap={1}
            data-agent-inspector-member={member.id}
          >
            <Text sx={{ fontSize: 4, lineHeight: 1 }} aria-hidden="true">
              {member.emoji || '\u{1F916}'}
            </Text>
            <Text sx={{ fontWeight: 'bold' }}>{member.name}</Text>
            {member.line ? (
              <Text sx={{ fontSize: 0, color: 'fg.muted' }}>{member.line}</Text>
            ) : null}
            {model ? (
              <Text sx={{ fontSize: 0, fontFamily: 'mono' }}>{model}</Text>
            ) : null}
            <Text sx={{ fontSize: 0, color: 'fg.muted' }}>
              {tools === 1 ? '1 tool' : `${tools} tools`}
            </Text>
          </Card>
        );
      })}
    </Box>
  );
}

/** Each agent's spec as YAML, one at a time, chosen from the list beside it. */
function MemberSpecs({
  members,
}: {
  members: readonly AgentInspectorMember[];
}): JSX.Element {
  const withSpecs = members.filter(member => member.spec !== undefined);
  const [chosen, setChosen] = useState(withSpecs[0]?.id);
  const member = withSpecs.find(item => item.id === chosen) ?? withSpecs[0];
  const yaml = member ? specToYaml(member.spec) : '';
  return (
    <Box
      display="grid"
      gap={3}
      gridTemplateColumns={['1fr', '220px 1fr']}
      minHeight={0}
      data-agent-inspector-specs=""
    >
      <Box
        as="ul"
        role="list"
        m={0}
        p={0}
        display="grid"
        gap={1}
        alignContent="start"
      >
        {withSpecs.map(item => (
          <Box as="li" key={item.id} sx={{ listStyle: 'none' }}>
            <Button
              block
              variant={item.id === member?.id ? 'default' : 'invisible'}
              aria-pressed={item.id === member?.id}
              alignContent="start"
              onClick={() => setChosen(item.id)}
              data-agent-inspector-spec-choice={item.id}
            >
              {item.emoji ? `${item.emoji} ` : ''}
              {item.name}
            </Button>
          </Box>
        ))}
      </Box>
      {member ? (
        <Box display="grid" gap={2} minWidth={0} gridTemplateRows="auto 1fr">
          <Box
            display="flex"
            alignItems="center"
            justifyContent="space-between"
            gap={2}
          >
            <Text sx={{ fontWeight: 'bold' }}>{member.name}</Text>
            <Button
              size="small"
              leadingVisual={CopyIcon}
              onClick={() => void navigator.clipboard?.writeText(yaml)}
            >
              Copy
            </Button>
          </Box>
          <Box
            as="pre"
            m={0}
            p={3}
            overflow="auto"
            maxHeight="calc(90vh - 200px)"
            bg="canvas.subtle"
            border="1px solid"
            borderColor="border.default"
            borderRadius={2}
            fontFamily="mono"
            fontSize={0}
            data-agent-inspector-spec={member.id}
          >
            {yaml}
          </Box>
        </Box>
      ) : (
        <Text sx={{ color: 'fg.muted' }}>
          No spec is known for these agents.
        </Text>
      )}
    </Box>
  );
}

export function AgentInspectorDialog({
  tracer,
  members,
  scene,
  defaultView = 'activity',
  title = 'Agent Inspector',
  agent,
  onClose,
}: AgentInspectorDialogProps): JSX.Element {
  const [view, setView] = useState<AgentInspectorView>(defaultView);
  const hasScene = Boolean(scene) || Boolean(members?.length);
  const hasSpecs = Boolean(members?.some(member => member.spec !== undefined));
  const views: readonly [AgentInspectorView, string][] = [
    ['activity', 'Activity'],
    ...(hasScene ? ([['scene', 'Scene']] as const) : []),
    ...(hasSpecs ? ([['specs', 'Specs']] as const) : []),
  ];
  const shown = views.some(([id]) => id === view) ? view : 'activity';
  return (
    <Dialog
      title={title}
      onClose={onClose}
      width="xlarge"
      height="large"
      sx={AGENT_INSPECTOR_DIALOG_SX}
      data-agent-inspector-dialog=""
    >
      {views.length > 1 ? (
        <Box mb={3}>
          <SegmentedControl aria-label="Inspector view" size="small">
            {views.map(([id, label]) => (
              <SegmentedControl.Button
                key={id}
                selected={shown === id}
                onClick={() => setView(id)}
                data-agent-inspector-view={id}
              >
                {label}
              </SegmentedControl.Button>
            ))}
          </SegmentedControl>
        </Box>
      ) : null}
      {shown === 'activity' && (
        <Suspense
          fallback={
            <Text sx={{ color: 'fg.muted' }}>Loading the Agent Inspector…</Text>
          }
        >
          <AgentInspector
            tracer={tracer}
            agent={agent}
            maxHeight={
              views.length > 1 ? 'calc(90vh - 190px)' : 'calc(90vh - 140px)'
            }
            emptyText="Nothing recorded yet: what the agent does shows here as it does it."
          />
        </Suspense>
      )}
      {shown === 'scene' && (
        <Box data-agent-inspector-scene="">
          {scene ?? <SceneMembers members={members ?? []} />}
        </Box>
      )}
      {shown === 'specs' && members && <MemberSpecs members={members} />}
    </Dialog>
  );
}

export default AgentInspectorDialog;
