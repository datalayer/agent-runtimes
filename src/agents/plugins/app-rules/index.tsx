/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * `@datalayer/agent-plugin-app-rules` — an agent's rules and the
 * approvals it waits on, as a plugin: a card in the
 * workspace's sidebar (`AgentSlots.sidebar`), beside its page.
 *
 * @module agents/plugins/app-rules
 */

import type { JSX } from 'react';
import { definePlugin, type ReactorPlugin } from '@datalayer/reactor';
import { ShieldCheckIcon } from '@primer/octicons-react';
import type { AgentSpec } from '../../../types/agentspecs';
import { AgentSlots, type AgentWorkspaceContext } from '../../core';
import { AgentRulesCard } from './AgentRulesCard';
import { uiManifestOf } from '../../uiManifest';

export const AGENT_RULES_PLUGIN_NAME = '@datalayer/agent-plugin-app-rules';

/** The plugin that lists an agent's rules and the approvals waiting for the person. */
export function defineAgentRulesPlugin(
  app: AgentSpec,
): ReactorPlugin<Record<string, never>, unknown, unknown> {
  // One component per plugin: the slot keeps it, and the agent with it.
  function Card(props: { workspace?: AgentWorkspaceContext }): JSX.Element {
    return <AgentRulesCard app={app} workspace={props.workspace} />;
  }
  const plugin = definePlugin({
    name: `${AGENT_RULES_PLUGIN_NAME}-${app.id}`,
    ...uiManifestOf('app-rules'),
    displayName: `${app.name}: rules and approvals`,
    description: `When ${app.name} acts alone, when it asks, and what waits for your yes.`,
    octicon: 'shield-check',
    build: () => ({
      components: [
        {
          id: 'app-rules',
          slot: AgentSlots.sidebar,
          order: 10,
          Component: Card,
          // Its line icon on the workspace's rail.
          rail: { label: 'Rules', icon: ShieldCheckIcon },
        },
      ],
    }),
  });
  return plugin as unknown as ReactorPlugin<
    Record<string, never>,
    unknown,
    unknown
  >;
}

export {
  AgentRulesCard,
  SessionRules,
  AGENT_RULES_WORDS,
  ruleInWords,
  ruleOfApproval,
  approvalsOfAgent,
} from './AgentRulesCard';
export {
  SESSION_RULES_WORDS,
  sessionRuleInWords,
  sessionRuleOf,
} from '../../agents/sessionRules';
export default defineAgentRulesPlugin;
