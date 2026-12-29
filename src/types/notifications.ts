/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Dynamic field definition for a notification channel.
 */
export interface NotificationField {
  /** Field key */
  name: string;
  /** Human-readable label */
  label: string;
  /** Field type */
  type: 'string' | 'boolean' | 'number';
  /** Whether the field is required */
  required: boolean;
  /** Placeholder text */
  placeholder?: string;
  /** Default value */
  default?: string | boolean | number;
}

/**
 * Notification channel specification.
 */
export interface NotificationChannelSpec {
  /** Unique channel identifier */
  id: string;
  /** Version */
  version?: string;
  /** Display name */
  name: string;
  /** Description of the channel */
  description: string;
  /** Icon identifier */
  icon: string;
  /** Whether this channel is currently available */
  available: boolean;
  /** Whether this channel is marked as coming soon */
  coming_soon?: boolean;
  /** Dynamic configuration fields for this channel */
  fields: NotificationField[];
}

/**
 * Notification configuration for an agent spec.
 */
/**
 * One channel in an agentspec's `notifications` section: a target string,
 * an on/off flag, or the two spelled out.
 */
export type AgentNotificationChannelConfig =
  string | boolean | { enabled?: boolean; target?: string | null };

export interface AgentNotificationConfig {
  'in-app'?: AgentNotificationChannelConfig;
  email?: AgentNotificationChannelConfig;
  slack?: AgentNotificationChannelConfig;
  teams?: AgentNotificationChannelConfig;
  webhook?: AgentNotificationChannelConfig;
  [key: string]: AgentNotificationChannelConfig | number | undefined;
}

// ---- Agent Notifications ----

export interface AgentNotification {
  /** Unique notification ID */
  uid: string;
  /** Agent that generated the notification */
  agentId: string;
  /** Pod running the agent */
  runtimeName: string;
  /** Notification severity */
  level: NotificationLevel;
  /** Notification title */
  title: string;
  /** Notification body (markdown) */
  body: string;
  /** Whether the user has read this notification */
  read: boolean;
  /** When the notification was created */
  createdAt: string;
  /** Category for grouping */
  category: string;
  /** Additional metadata */
  metadata?: Record<string, unknown>;
}

export type NotificationLevel = 'info' | 'warning' | 'error' | 'success';

export interface NotificationFilters {
  /** Filter by agent ID */
  agentId?: string;
  /** Filter by level */
  level?: NotificationLevel;
  /** Only unread notifications */
  unreadOnly?: boolean;
  /** Filter by category */
  category?: string;
  /** Maximum results */
  limit?: number;
  /** Offset for pagination */
  offset?: number;
}
