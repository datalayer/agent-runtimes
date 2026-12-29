/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A component an agent adds to the A2UI catalog it is drawn with, as a contribution point, re-exported by `agents/core`: the components
 * its developer wrote, contributed by the agent's own plugin, so that
 * its page, the elements its code shows and its answers draw them — in that
 * agent's workspace, and in no other.
 *
 * @module agents/core/a2uiComponents
 */

import { defineContributionPoint } from '@datalayer/reactor';
import type { AgentCustomComponentSpec } from '../../types/agentspecs';

/**
 * A component as its developer declared it: its renderer is built
 * (`customImplementation`) when a surface is first drawn, with A2UI's
 * renderer, which a conversation that draws none never loads.
 */
export type A2uiComponentContribution = {
  /** The name a surface gives it (e.g. 'Gauge'). */
  id: string;
  /** The agent whose developer wrote it, by id. */
  app: string;
  /** What its developer declared. */
  component: AgentCustomComponentSpec;
  /** The agent's version, which its module's address carries. */
  version: string;
  /** How its module is fetched; the page's `fetch` unless given (tests). */
  fetcher?: typeof fetch;
};

export const AgentA2uiComponent =
  defineContributionPoint<A2uiComponentContribution>('agent.a2ui.component');
