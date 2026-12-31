/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * McpAppsBudgetExample
 *
 * A chat with an agent whose TypeScript MCP server shows a budget allocator:
 * an app drawn from the tool's structured result.
 */

import React from 'react';
import { McpAppsChatExample } from './mcp-apps/McpAppsChatExample';

const McpAppsBudgetExample: React.FC = () => (
  <McpAppsChatExample server="budget" />
);

export default McpAppsBudgetExample;
