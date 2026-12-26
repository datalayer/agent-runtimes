/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * `@datalayer/agent-plugin-scrollbar` — the discreet scrollbar on everything
 * that scrolls in the page.
 *
 * primer-addons' scrollbar (thin, a rounded thumb in the theme's colors, no
 * track) is a reactor plugin there, `ScrollbarPlugin`; this is that plugin as
 * a UI of the catalogue (`ui/scrollbar`), so an agent's interface asks for it
 * by name as it does any other. It draws nothing: it depends on
 * `ScrollbarPlugin`, which styles the page while it is on.
 *
 * @module agents/plugins/scrollbar
 */

import { definePlugin } from '@datalayer/reactor';
import { ScrollbarPlugin } from '@datalayer/primer-addons/lib/reactor';
import { uiManifestOf } from '../../uiManifest';

export {
  ScrollbarPlugin,
  SCROLLBAR_PLUGIN_NAME as PRIMER_SCROLLBAR_PLUGIN_NAME,
  type ScrollbarPluginConfig,
} from '@datalayer/primer-addons/lib/reactor';

export const SCROLLBAR_PLUGIN_NAME = '@datalayer/agent-plugin-scrollbar';

export const AgentScrollbarPlugin = definePlugin({
  name: SCROLLBAR_PLUGIN_NAME,
  ...uiManifestOf('scrollbar'),
  dependencies: [ScrollbarPlugin],
});

export default AgentScrollbarPlugin;
