/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The Composer's own content, where its host contributes none
 * (`AgentSlots.composerView`): the agent read three ways under one
 * switch, as a Composer has them — its **Canvas** (`AgentCanvasEditor` as a
 * picture: the agent and its parts on their graph, a part selected shows its
 * properties, nothing dropped is kept), its **YAML** (the Agentspec written out,
 * `writeAgentspecYaml`, in `AgentYamlEditor`) and its **Python** (its own
 * `app.py` when it was built in Python, otherwise the file `agent agentspecs eject`
 * writes from its spec, as the catalogue generates it: `AGENT_PYTHON`, in
 * `AgentPythonEditor`). Read only. Each editor loads when its view is first
 * chosen.
 *
 * @module agents/plugins/composer-portal/ComposerSource
 */

import type { JSX } from 'react';
import { lazy, Suspense, useMemo, useState } from 'react';
import { SegmentedControl, Text } from '@primer/react';
import { Box } from '@datalayer/primer-addons';
import { AGENT_BUILT, AGENT_CATALOGUE } from '../../../specs/agentCatalogue';
import { AGENT_PYTHON, AGENT_SOURCES } from '../../../specs/agentSources';
import type { AgentSpec } from '../../../types/agentspecs';
import { dumpAgentspec } from '../../agents/agentspec';
import { writeAgentspecYaml } from '../../agents/yaml';
import { draftOfAgentspec } from '../../composer/draft';
import { COMPOSER_PORTAL_WORDS as WORDS } from './words';

const AgentCanvasEditor = lazy(
  () => import('../../composer/AgentCanvasEditor'),
);
const AgentYamlEditor = lazy(() => import('../../composer/AgentYamlEditor'));
const AgentPythonEditor = lazy(
  () => import('../../composer/AgentPythonEditor'),
);

/** The three ways to read it, in the switch's order. */
export const COMPOSER_VIEWS = ['canvas', 'spec', 'python'] as const;

export type ComposerView = (typeof COMPOSER_VIEWS)[number];

/** Its Python, and what that file is: its own, ejected from its spec, or none known here. */
export function composerPython(
  app: Pick<AgentSpec, 'id'>,
): { code: string; how: 'built' | 'ejected' } | { code: null; how: 'none' } {
  const code = AGENT_CATALOGUE[app.id] ? AGENT_PYTHON[app.id] : undefined;
  if (code === undefined) {
    return { code: null, how: 'none' };
  }
  return { code, how: AGENT_BUILT[app.id] === 'python' ? 'built' : 'ejected' };
}

/** Where an editor stands while its code loads. */
const LOADING = <Box minHeight={420} aria-busy="true" />;

/** Its parts on the Canvas, read only: a catalogue example as it ships, any other read from its Agentspec. */
export function ComposerCanvas({ app }: { app: AgentSpec }): JSX.Element {
  const draft = useMemo(
    () =>
      AGENT_SOURCES[app.id] ? undefined : draftOfAgentspec(dumpAgentspec(app)),
    [app],
  );
  return (
    <Box data-composer-canvas={app.id}>
      <Suspense fallback={LOADING}>
        {draft ? (
          <AgentCanvasEditor mock definition={draft} />
        ) : (
          <AgentCanvasEditor mock example={app.id} />
        )}
      </Suspense>
    </Box>
  );
}

/** The agent read three ways, under one switch. */
export function ComposerSource({ app }: { app: AgentSpec }): JSX.Element {
  const [view, setView] = useState<ComposerView>('canvas');
  const yaml = useMemo(() => writeAgentspecYaml(app), [app]);
  const python = useMemo(() => composerPython(app), [app]);
  const says =
    view === 'canvas'
      ? WORDS.canvasSays
      : view === 'spec'
        ? WORDS.specSays
        : python.how === 'built'
          ? WORDS.pythonBuilt
          : python.how === 'ejected'
            ? WORDS.pythonEjected
            : WORDS.pythonNone;
  return (
    <Box display="flex" flexDirection="column" sx={{ gap: 3 }}>
      <Box>
        <SegmentedControl
          aria-label={WORDS.views}
          aria-describedby="composer-portal-says"
          onChange={index => setView(COMPOSER_VIEWS[index])}
        >
          {COMPOSER_VIEWS.map(name => (
            <SegmentedControl.Button key={name} selected={view === name}>
              {WORDS[name]}
            </SegmentedControl.Button>
          ))}
        </SegmentedControl>
        <Text
          as="p"
          id="composer-portal-says"
          sx={{ color: 'fg.muted', fontSize: 0, mt: 1, mb: 0 }}
        >
          {says}
        </Text>
      </Box>
      {view === 'canvas' ? <ComposerCanvas app={app} /> : null}
      {view === 'spec' ? (
        <Box data-composer-code="yaml">
          <Suspense fallback={LOADING}>
            <AgentYamlEditor
              value={yaml}
              checks={false}
              height="70vh"
              ariaLabel={`${app.name}: its YAML`}
            />
          </Suspense>
        </Box>
      ) : null}
      {view === 'python' && python.code !== null ? (
        <Box data-composer-code="python">
          <Suspense fallback={LOADING}>
            <AgentPythonEditor
              code={{ file: 'app.py', text: python.code }}
              height="70vh"
            />
          </Suspense>
        </Box>
      ) : null}
    </Box>
  );
}

export default ComposerSource;
