/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * What the Composer's editors read and write of an agent: its Agentspec,
 * the page its Canvas lays out, the components it may draw, the YAML its
 * builder wrote and, for an agent written in Python, its `app.py`.
 *
 * A host keeps more beside it (its versions, its validation, who it was
 * cloned from): it hands its own object, which has these fields, and an
 * editor hands back the same object with the fields it changed — so
 * `{ ...draft, ...next }` is what a host keeps.
 *
 * @module agents/composer/draft
 */

import { parseAgentspec } from '../agents/agentspec';
import type { AgentSpec } from '../../types/agentspecs';
import type { AgentCodeFile } from './agentCode';
import { parseInterface, type AgentInterface } from './agentInterface';

export type AgentDraft = {
  /** Its Agentspec; `null` for an agent saved before it had one. */
  spec: AgentSpec | null;
  /** The page its Canvas lays out (A2UI), or none. */
  interface: AgentInterface | null;
  /** The interface components it may draw, by name. */
  components: string[];
  /** The spec as its builder wrote it, comments and order included. */
  source?: string;
  /** The `app.py` it is built from, when it is written in Python. */
  code?: AgentCodeFile;
};

/**
 * An Agentspec, as its file holds it or as a renderer draws it, as the
 * editors read it: what is missing takes its default.
 */
export function draftOfAgentspec(document: unknown): AgentDraft {
  const { app } = parseAgentspec(document);
  return {
    spec: app,
    interface: parseInterface(app.interface.surface ?? null),
    components: [...app.interface.components],
    source: '',
  };
}
