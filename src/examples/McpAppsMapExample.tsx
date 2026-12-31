/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * McpAppsMapExample
 *
 * A chat with an agent whose MCP server shows a place on a map: an app whose
 * page loads a library and tiles from the origins it declares.
 */

import React from 'react';
import { McpAppsChatExample } from './mcp-apps/McpAppsChatExample';

const McpAppsMapExample: React.FC = () => <McpAppsChatExample server="map" />;

export default McpAppsMapExample;
