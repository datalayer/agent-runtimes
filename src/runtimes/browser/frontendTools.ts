/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/*
 * Copyright (c) 2023-2026 Datalayer, Inc.
 *
 * MIT License
 */

/**
 * Frontend tools, as the Vercel AI SDK wants them.
 *
 * This is the piece that makes an in-browser agent worth having. A
 * {@link FrontendToolDefinition} is a tool that runs in the page — it reaches
 * into the notebook the reader is looking at, or the document they are
 * editing — and the AG-UI path has always been able to call them: the client
 * advertises `{name, description, parameters}` to the runtime, the model asks
 * for one, and the client runs its `handler`.
 *
 * The browser harness needs exactly the same tools to work, and they do,
 * because nothing about a frontend tool was ever server-shaped. What changes
 * is only the round trip: AG-UI advertises the tool over the wire and posts
 * the result back, while here the model call and the handler are in the same
 * page, so the SDK calls the handler itself.
 *
 * So this module is a translation and not a second implementation:
 *
 * - the same array of definitions a host already passes to `<Chat>`
 * - the same {@link ToolExecutor} underneath, so location routing,
 *   human-in-the-loop and status reporting behave identically
 * - the same JSON Schema the AG-UI path sends over the wire
 *
 * A host that has tools working in one harness gets them working in the other
 * by passing the same array.
 *
 * @module runtimes/browser/frontendTools
 */

// From `ai` rather than `@ai-sdk/provider-utils` directly. `ai` re-exports
// these from the copy of provider-utils it resolves itself, and a schema built
// against a different copy is not the same type to TypeScript — the identity
// is carried by a private symbol.
import { jsonSchema, tool, type ToolSet } from 'ai';
import { createToolExecutor } from '../../tools/ToolExecutor';
import { toolInputSchema } from '../../tools/toolInputSchema';
import type {
  FrontendToolDefinition,
  ToolCallRequest,
  ToolDefinition,
  ToolRenderStatus,
  ToolStreamEvent,
} from '../../types/tools';

export { toolInputSchema };

export type FrontendToolsToVercelAIOptions = {
  /**
   * Asks a person to approve a call before it runs.
   *
   * Only consulted for tools that declare `renderAndWaitForResponse`, and it
   * is the same callback the AG-UI path uses. Returning `null` rejects the
   * call — the model is told so and can carry on.
   */
  onHitlRequired?: (
    toolCall: ToolCallRequest,
    definition: FrontendToolDefinition,
  ) => Promise<unknown | null>;
  /** Reports a call moving through executing → complete/failed. */
  onStatusChange?: (
    toolCallId: string,
    status: ToolRenderStatus,
    result?: unknown,
    error?: string,
  ) => void;
  /**
   * Where a streaming tool's events go: the chat, which
   * tells the model each as a turn it did not ask for. Without it a
   * streaming tool is refused.
   */
  onToolEvent?: (toolCall: ToolCallRequest, event: ToolStreamEvent) => void;
};

/**
 * Turn frontend tools into a Vercel AI SDK tool set.
 *
 * Errors come back as tool output rather than thrown. A throw would abort the
 * whole generation over one bad call; an error the model can read is a step it
 * can recover from — it can try a different cell, or tell the person what went
 * wrong. This is what the AG-UI path does with a failed tool result too.
 */
export function frontendToolsToVercelAI(
  frontendTools: FrontendToolDefinition[],
  options: FrontendToolsToVercelAIOptions = {},
): ToolSet {
  const byName = new Map(frontendTools.map(entry => [entry.name, entry]));

  // The same executor the rest of the package uses. It owns the parts that
  // must not drift between harnesses: frontend/backend routing, the HITL
  // pause, and the status callbacks a host renders progress from.
  const executor = createToolExecutor({
    getToolDefinition: (name: string) =>
      byName.get(name) as ToolDefinition | undefined,
    onHitlRequired: options.onHitlRequired,
    onStatusChange: options.onStatusChange,
    onToolEvent: options.onToolEvent,
  });

  const toolSet: ToolSet = {};
  for (const definition of frontendTools) {
    toolSet[definition.name] = tool({
      description: definition.description,
      inputSchema: jsonSchema(toolInputSchema(definition) as never),
      execute: async (input: unknown, executionOptions) => {
        const result = await executor.execute({
          toolCallId: executionOptions?.toolCallId ?? definition.name,
          toolName: definition.name,
          args: (input ?? {}) as Record<string, unknown>,
          // The SDK hands over a complete argument set: unlike AG-UI, which
          // streams arguments and emits a first call with none, a tool call
          // here arrives once and whole.
          argsComplete: true,
        });
        if (!result.success) {
          return { error: result.error ?? 'The tool call failed.' };
        }
        return result.result ?? null;
      },
    });
  }
  return toolSet;
}
