/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * McpAppsSystemMonitorExample
 *
 * A chat with an agent whose MCP server shows a live system monitor: an app
 * that polls a tool the server offers to its app alone.
 */

import React from 'react';
import { McpAppsChatExample } from './mcp-apps/McpAppsChatExample';

const McpAppsSystemMonitorExample: React.FC = () => (
  <McpAppsChatExample server="systemMonitor" />
);

export default McpAppsSystemMonitorExample;
