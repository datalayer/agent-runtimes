/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The MCP Apps frame, loaded when an app is first drawn: a conversation
 * that draws none never fetches the MCP Apps SDK's bridge.
 *
 * @module agents/plugins/mcp-apps/lazy
 */

import { lazy, Suspense, type JSX } from 'react';
import type { McpAppFrameProps } from './McpAppFrame';

const Loaded = lazy(() => import('./McpAppFrame'));

/** The frame, drawn once its module is: nothing until then. */
export function McpAppFrame(props: McpAppFrameProps): JSX.Element {
  return (
    <Suspense fallback={null}>
      <Loaded {...props} />
    </Suspense>
  );
}
