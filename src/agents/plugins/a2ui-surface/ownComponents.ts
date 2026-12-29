/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The components the agent of this workspace adds to the catalog it
 * is drawn with (`agent.a2ui.component`): what its answers, its
 * elements and its page draw beside Datalayer's catalog. None outside an
 * agent's workspace, or in one whose developer wrote none.
 *
 * @module agents/plugins/a2ui-surface/ownComponents
 */

import { useMemo } from 'react';
import type { ReactComponentImplementation } from '@a2ui/react/v0_9';
import type { Catalog } from '@a2ui/web_core/v0_9';
import { useOptionalReactorPlatform } from '@datalayer/reactor/react';
import { catalogWithOwn } from '../../../components/a2ui';
import { customImplementation } from '../../../components/a2ui/custom';
import { AgentA2uiComponent } from '../../core/a2uiComponents';

/** The renderers the workspace's agent contributes, in contribution order. */
export function useOwnComponents(): ReactComponentImplementation[] {
  const reactor = useOptionalReactorPlatform();
  return useMemo(
    () =>
      reactor
        ? reactor
            .getContributions(AgentA2uiComponent)
            .map(({ value }) =>
              customImplementation(
                value.component,
                value.version,
                value.fetcher,
                value.app,
              ),
            )
        : [],
    [reactor],
  );
}

/** Datalayer's catalog with the workspace's agent's own components. */
export function useOwnCatalog(): Catalog<ReactComponentImplementation> {
  const own = useOwnComponents();
  return useMemo(() => catalogWithOwn(own), [own]);
}
