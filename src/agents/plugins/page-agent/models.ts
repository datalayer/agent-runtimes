/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The models the page agent's footer offers.
 *
 * An agent whose loop runs in the page reaches its model through Datalayer
 * AI inference, as the person signed in, billed in credits
 * (`runtimes/browser/model`): the menu offers what that service routes —
 * the catalogue's available chat models of Bedrock and Alibaba — and the
 * choice is sent with each message, so the next turn runs on it.
 *
 * Pure: no React.
 *
 * @module agents/plugins/page-agent/models
 */

import { AI_MODEL_CATALOGUE, isChatModel } from '../../../specs/models';
import type { AIModel } from '../../../types/models';
import type { ModelConfig } from '../../../types/chat';

/** The providers AI inference routes a page agent's turns to. */
export const PAGE_AGENT_MODEL_PROVIDERS: ReadonlyArray<string> = [
  'bedrock',
  'alibaba',
];

/** The footer's models: the catalogue's available chat models AI inference routes. */
export function pageAgentModels(
  catalogue: Record<string, AIModel> = AI_MODEL_CATALOGUE,
): ModelConfig[] {
  return Object.values(catalogue)
    .filter(
      model =>
        model.available &&
        isChatModel(model) &&
        PAGE_AGENT_MODEL_PROVIDERS.includes(model.provider),
    )
    .map(model => ({ id: model.id, name: model.name }));
}
