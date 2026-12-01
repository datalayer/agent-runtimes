/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * `@datalayer/agent-plugin-agent-notifications` — the capacity, as a plugin.
 *
 * Mounts the `notifier` agent and offers what it is worth asking. Cast
 * from the shared capacity mould; see `agents/plugins/agent-capacity`.
 *
 * The openers are the spec's own.
 *
 * @module agents/plugins/agent-notifications
 */

import { defineAgentCapacityPlugin } from '../agent-capacity';

export const AGENT_NOTIFICATIONS_PLUGIN_NAME =
  '@datalayer/agent-plugin-agent-notifications';

export const AgentNotificationsPlugin = defineAgentCapacityPlugin({
  key: 'notifications',
  displayName: 'Agent Notifications',
  description: '${unreadCount} unread notification${unreadCount !== 1 ? ',
  specId: 'notifier',
  octicon: 'bell',
  emoji: '🔔',
});

export default AgentNotificationsPlugin;
