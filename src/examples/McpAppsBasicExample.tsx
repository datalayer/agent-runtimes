/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * McpAppsBasicExample
 *
 * A chat with an agent whose MCP server tells the time in an app that calls
 * its tool again, says something in the conversation and opens a link.
 */

import React from 'react';
import { McpAppsChatExample } from './mcp-apps/McpAppsChatExample';

const McpAppsBasicExample: React.FC = () => (
  <McpAppsChatExample server="basic" />
);

export default McpAppsBasicExample;
