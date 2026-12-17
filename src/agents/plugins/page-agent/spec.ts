/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * What a host says of the agent it puts on its page.
 *
 * @module agents/plugins/page-agent/spec
 */

import type { Agentspec } from '../../../types/agentspecs';

/**
 * An agentspec a host holds in memory: the part of one an agent whose loop
 * runs in the page reads. A spec of the catalogue is one too.
 */
export type PageAgentSpec = Pick<Agentspec, 'id' | 'name' | 'description'> &
  Partial<
    Pick<Agentspec, 'systemPrompt' | 'model' | 'suggestions' | 'welcomeMessage'>
  >;

/**
 * What somebody who is not signed in gets: the sign-in form (`sign-in`), or
 * the temporary key the inference service grants a visitor (`trial`).
 */
export type PageAgentVisitors = 'sign-in' | 'trial';
