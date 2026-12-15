/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Platform-agnostic tools for notebook and lexical integration with AI frameworks
 *
 * @module tools
 */

// Export adapters
export * from './adapters/copilotkit';
export * from './adapters/commands';

// Tool executor
export {
  ToolExecutor,
  createToolExecutor,
  type ToolExecutionContext,
} from './ToolExecutor';

// Frontend tools offered to a browser's agent (WebMCP)
export * from './webmcp';
export { toolInputSchema } from './toolInputSchema';
