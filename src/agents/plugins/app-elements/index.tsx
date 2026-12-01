/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * `app-elements` — what an agent's code opens beside the
 * conversation: `session.show(..., where="panel")` a side panel,
 * `where="page"` a page of its own over the workspace, each closed by the
 * code (`session.close`) or by the person. Inline, an element is a message,
 * which the chat draws; this plugin draws the other two.
 *
 * The chat keeps what is open (`chat/base/agentElement`), from the session's
 * ui socket (RU-W); this plugin draws it from the
 * workspace's root slot, positioned against the workspace, so that nothing
 * is laid out while nothing is open. It also contributes the renderer of
 * what the code asks (`QuestionView`), drawn under the message that
 * asks it.
 *
 * @module agents/plugins/app-elements
 */

import {
  contribution,
  definePlugin,
  type ReactorPlugin,
} from '@datalayer/reactor';
import { Renderers } from '@datalayer/reactor/ui';
import { defineRenderer } from '@datalayer/reactor/ui/react';
import { clearAgentElements } from '../../../chat/base/agentElement';
import { AgentSlots } from '../../core';
import { AgentElements } from './AgentElements';
import { QUESTION_DISPLAY_TYPE, QuestionView } from './QuestionView';
import { uiManifestOf } from '../../uiManifest';

export const AGENT_ELEMENTS_PLUGIN_NAME =
  '@datalayer/agent-plugin-app-elements';

/** The plugin that draws an agent's side panel and pages. */
export const AgentElementsPlugin = definePlugin({
  name: AGENT_ELEMENTS_PLUGIN_NAME,
  ...uiManifestOf('app-elements'),
  contributes: [
    contribution(
      Renderers,
      defineRenderer({ type: QUESTION_DISPLAY_TYPE, component: QuestionView }),
      { id: 'app-elements:question' },
    ),
  ],
  build: () => ({
    components: [
      {
        id: 'app-elements',
        slot: AgentSlots.root,
        Component: AgentElements as never,
      },
    ],
  }),
  // A workspace that goes takes what it had open with it.
  register: () => clearAgentElements,
}) as unknown as ReactorPlugin<Record<string, never>, unknown, unknown>;

export {
  AgentElements,
  AGENT_PANEL_WIDTH,
  elementsByPlace,
} from './AgentElements';
export {
  QUESTION_DISPLAY_TYPE,
  QuestionView,
  questionOf,
} from './QuestionView';
export default AgentElementsPlugin;
