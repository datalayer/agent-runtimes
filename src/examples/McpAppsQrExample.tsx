/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * McpAppsQrExample
 *
 * A chat with an agent whose MCP server turns a text into a QR code, drawn in
 * an app in the conversation.
 */

import React from 'react';
import { McpAppsChatExample } from './mcp-apps/McpAppsChatExample';

const McpAppsQrExample: React.FC = () => <McpAppsChatExample server="qr" />;

export default McpAppsQrExample;
