/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Frontend tools registered with WebMCP while a component is mounted.
 *
 * @module hooks/useWebMcp
 */

import { useEffect, useMemo, useRef } from 'react';
import { useOptionalReactorPlatform } from '@datalayer/reactor/react';
import type { FrontendToolDefinition } from '../types/tools';
import { registerWebMcpTools, webMcpSignature } from '../tools/webmcp';

/**
 * Whether a tool that says nothing is offered through WebMCP here: what the
 * host said (`explicit`), else what the reactor platform this tree is
 * mounted in was built with (`buildReactorFromPlugins(plugins, { webmcp:
 * true })`), else no.
 */
export function useWebMcpDefault(explicit?: boolean): boolean {
  const reactor = useOptionalReactorPlatform();
  return explicit ?? reactor?.webmcp ?? false;
}

/**
 * Register the tools of a list that are offered with the browser
 * (`tools/webmcp`), on mount, and take them back on unmount.
 *
 * The registration is kept while what the browser was told of the tools
 * stays the same (names, descriptions, schemas, annotations): a list
 * rebuilt on a render with the same tools registers nothing again, and a
 * call runs the handler of the list as it is now. Nothing happens in a
 * browser without WebMCP.
 */
export function useWebMcpTools(
  tools: readonly FrontendToolDefinition[] | undefined,
  byDefault: boolean,
): void {
  const toolsRef = useRef<readonly FrontendToolDefinition[]>([]);
  toolsRef.current = tools ?? [];
  const signature = useMemo(
    () => webMcpSignature(tools ?? [], byDefault),
    [tools, byDefault],
  );
  useEffect(() => {
    if (!signature) {
      return;
    }
    return registerWebMcpTools(toolsRef.current, {
      byDefault,
      current: name => toolsRef.current.find(tool => tool.name === name),
    });
  }, [signature, byDefault]);
}
