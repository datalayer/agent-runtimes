/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Where the files of an agent's folder are served, as a
 * contribution point, re-exported by `agents/core`.
 *
 * A component its developer wrote may be a file of its folder (`source:
 * gauge.js`). `agent agentspecs package` puts the folder's files in the
 * agent's wheel, beside a generated page-side plugin
 * (`agent-app-<id>/page`, `agent_runtimes/agents/packaging.py`) whose one
 * contribution is to this point: the address its own directory is served at
 * by the server the wheel is installed beside. The page installs that plugin
 * through Reactor's `bootstrapExtensions` (`AgentRuntimePlugins`), and a file
 * of the folder is fetched from there and drawn in its sandboxed frame.
 *
 * The plugin is a plain object of no import, so the point is named by its
 * id: `agent.app.files` is what the generated module says too.
 *
 * @module agents/core/agentFiles
 */

import { defineContributionPoint } from '@datalayer/reactor';

export type AgentFilesContribution = {
  /** The agent whose folder it is, by id. */
  app: string;
  /** The absolute address its folder's files are served under, ending in `/`. */
  base: string;
};

export const AgentAgentFiles =
  defineContributionPoint<AgentFilesContribution>('agent.app.files');
