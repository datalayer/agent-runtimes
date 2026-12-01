/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * `@datalayer/agent-plugin-models` — which model is answering.
 *
 * @module agents/plugins/models
 */

import { contribution, definePlugin } from '@datalayer/reactor';
import { AgentCommand } from '../../core';
import { uiManifestOf } from '../../uiManifest';

export const MODELS_PLUGIN_NAME = '@datalayer/agent-plugin-models';

/*
 * No header chip: the model is chosen in the prompt's footer alone. It
 * sits with the tools and skills that decide what the next message does, and
 * it is on screen in every placement of the prompt, floating included.
 */
export const ModelsPlugin = definePlugin({
  name: MODELS_PLUGIN_NAME,
  ...uiManifestOf('models'),
  contributes: [
    contribution(
      AgentCommand,
      {
        name: 'models',
        aliases: ['model'],
        description: 'Show the models available to this session',
        group: 'Agents',
        keybinding: 'Mod+Alt+M',
        run: async ({ workspace }) => {
          const response = await fetch(
            `${workspace.serverUrl}/api/v1/configure/models`,
          );
          if (!response.ok) {
            return { content: 'The model catalogue is unavailable.' };
          }
          const payload = await response.json();
          const reachable = (payload.models ?? []).filter(
            (model: { available?: boolean }) => model.available !== false,
          ).length;
          return {
            content: `${reachable} of ${(payload.models ?? []).length} models are ready. Pick one under the prompt.`,
          };
        },
      },
      { id: 'models' },
    ),
  ],
});

export default ModelsPlugin;
