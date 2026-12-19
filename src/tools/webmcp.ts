/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Frontend tools, offered to a browser's agent through WebMCP.
 *
 * A {@link FrontendToolDefinition} is defined once and has two callers: the
 * agent of the chat on the page (AG-UI advertises it, the chat runs its
 * `handler`), and, when the tool is offered here, the agent of the browser
 * the page is open in, which calls the same `handler` through WebMCP
 * without going through a runtime. This module is a translation, as
 * `runtimes/browser/frontendTools` is one for the AI SDK: the same name,
 * the same description, the same JSON Schema, the same handler.
 *
 * WebMCP is a draft (https://webmachinelearning.github.io/webmcp/) and its
 * registration moved while browsers shipped it, so the tool is described
 * for both shapes in one object, and registered with whichever the browser
 * has:
 *
 * - `window.toolManager.registerTool(tool, { signal })`, the draft of 14
 *   December 2026: what the model reads is under
 *   `naturalLanguageProperties`;
 * - `document.modelContext.registerTool(tool, { signal })`, what Chrome
 *   documents (https://developer.chrome.com/docs/ai/webmcp/imperative-api):
 *   `description`, `inputSchema` and `annotations` beside `name`.
 *
 * Both take the registration back when the signal aborts. A browser with
 * neither is left alone: nothing is registered, nothing is installed in
 * its place, and nothing is said.
 *
 * Which tools are offered ({@link webMcpExposure}):
 *
 * - one that says `webmcp: true`; one that says `webmcp: false` never is;
 * - one that says nothing follows the default of its chat (`webmcp` on the
 *   chat, else on the reactor platform), and a consequential one (it says
 *   `annotations.consequentialHint`, or its name says it deletes, clears,
 *   publishes, pays or sends) is then left out: it is offered only when it
 *   says `webmcp: true` itself;
 * - one a person must approve (`requiresApproval`,
 *   `renderAndWaitForResponse`) never is, whatever it says: a browser's
 *   agent has nobody to ask, and the approval is not ours to skip;
 * - one with no handler, a backend one or one that streams never is.
 *
 * @module tools/webmcp
 */

import type { FrontendToolDefinition, ToolAnnotations } from '../types/tools';
import { toolInputSchema } from './toolInputSchema';

/** What `execute` is handed beside the input. */
export type WebMcpExecuteOptions = { signal?: AbortSignal };

/**
 * One tool, as it is registered: the draft's shape
 * (`naturalLanguageProperties`) and the shipped one (the same members
 * beside `name`) in one object; each browser reads the members it knows.
 */
export type WebMcpTool = {
  name: string;
  description: string;
  inputSchema: Record<string, unknown>;
  outputSchema?: Record<string, unknown>;
  annotations?: ToolAnnotations;
  naturalLanguageProperties: {
    description: string;
    inputSchema: Record<string, unknown>;
    outputSchema: Record<string, unknown>;
    annotations?: ToolAnnotations;
  };
  execute: (input: unknown, options?: WebMcpExecuteOptions) => Promise<unknown>;
};

/** What a browser registers tools with: `window.toolManager`, or `document.modelContext`. */
export type WebMcpRegistry = {
  registerTool: (
    tool: WebMcpTool,
    options?: { signal?: AbortSignal },
  ) => unknown;
};

/** Whether a tool is offered through WebMCP, and why not. */
export type WebMcpExposure =
  | 'exposed'
  /** It says `webmcp: false`, or says nothing while the default is off. */
  | 'off'
  /** Nothing to run in the page: no handler, or a backend tool. */
  | 'no-handler'
  /** A person must approve its calls. */
  | 'approval'
  /** It streams: its events go to the chat's agent, not to a caller. */
  | 'streams'
  /** Consequential, and it did not say `webmcp: true` itself. */
  | 'consequential'
  /** WebMCP refuses its name or its empty description. */
  | 'unnamed';

/** A name WebMCP takes: 1 to 128 of ASCII letters, digits, `_`, `-` and `.`. */
const WEBMCP_NAME = /^[A-Za-z0-9_.-]{1,128}$/;

/** The words of a name that say its tool is consequential. */
const CONSEQUENTIAL_WORDS = new Set([
  'delete',
  'remove',
  'clear',
  'destroy',
  'drop',
  'reset',
  'publish',
  'pay',
  'purchase',
  'buy',
  'checkout',
  'send',
]);

/** The words of a tool's name: `deckDeleteSlide` and `deck_delete_slide` alike. */
function nameWords(name: string): string[] {
  return name
    .replace(/([a-z0-9])([A-Z])/g, '$1 $2')
    .split(/[^A-Za-z0-9]+/)
    .map(word => word.toLowerCase())
    .filter(Boolean);
}

/**
 * Whether a tool is consequential: what it says
 * (`annotations.consequentialHint`, `false` included), else what its name
 * says. The name is read because most tools were written before they could
 * say, and one that deletes must not be offered for want of an annotation.
 */
export function isConsequentialTool(
  tool: Pick<FrontendToolDefinition, 'name' | 'annotations'>,
): boolean {
  const said = tool.annotations?.consequentialHint;
  if (typeof said === 'boolean') {
    return said;
  }
  return nameWords(tool.name).some(word => CONSEQUENTIAL_WORDS.has(word));
}

/** Whether a person must approve the tool's calls in the chat. */
export function needsApproval(
  tool: Pick<
    FrontendToolDefinition,
    'requiresApproval' | 'renderAndWaitForResponse'
  >,
): boolean {
  return (
    tool.requiresApproval === true ||
    tool.renderAndWaitForResponse !== undefined
  );
}

/**
 * Whether a tool is offered through WebMCP, given the default of its chat.
 * See the module's words for the rules, in this order.
 */
export function webMcpExposure(
  tool: FrontendToolDefinition,
  byDefault: boolean,
): WebMcpExposure {
  if (!tool.handler || (tool.location ?? 'frontend') !== 'frontend') {
    return 'no-handler';
  }
  if (needsApproval(tool)) {
    return 'approval';
  }
  if (tool.streams) {
    return 'streams';
  }
  if (!WEBMCP_NAME.test(tool.name) || !tool.description?.trim()) {
    return 'unnamed';
  }
  if (tool.webmcp === false) {
    return 'off';
  }
  if (tool.webmcp === true) {
    return 'exposed';
  }
  if (!byDefault) {
    return 'off';
  }
  return isConsequentialTool(tool) ? 'consequential' : 'exposed';
}

/** The tools of a list that are offered, the first of a name alone. */
export function webMcpExposedTools(
  tools: readonly FrontendToolDefinition[],
  byDefault: boolean,
): FrontendToolDefinition[] {
  const names = new Set<string>();
  return tools.filter(tool => {
    if (names.has(tool.name) || webMcpExposure(tool, byDefault) !== 'exposed') {
      return false;
    }
    names.add(tool.name);
    return true;
  });
}

/** What the tool says of itself to a browser: its hints, a consequential name said too. */
function webMcpAnnotations(
  tool: FrontendToolDefinition,
): ToolAnnotations | undefined {
  const annotations: ToolAnnotations = {};
  if (tool.annotations?.readOnlyHint) {
    annotations.readOnlyHint = true;
  }
  if (tool.annotations?.untrustedContentHint) {
    annotations.untrustedContentHint = true;
  }
  if (isConsequentialTool(tool)) {
    annotations.consequentialHint = true;
  }
  return Object.keys(annotations).length > 0 ? annotations : undefined;
}

/**
 * One tool as WebMCP registers it. `handlerOf` gives the handler to run at
 * the time of a call (the tool's own by default), so a registration kept
 * across renders runs the definition the chat runs now.
 */
export function webMcpToolOf(
  tool: FrontendToolDefinition,
  handlerOf: () => FrontendToolDefinition['handler'] = () => tool.handler,
): WebMcpTool {
  const description = tool.description.trim();
  const inputSchema = toolInputSchema(tool);
  const annotations = webMcpAnnotations(tool);
  return {
    name: tool.name,
    description,
    inputSchema,
    ...(tool.outputSchema ? { outputSchema: tool.outputSchema } : {}),
    ...(annotations ? { annotations } : {}),
    naturalLanguageProperties: {
      description,
      inputSchema,
      // Required by the draft. With none said, the schema every value meets.
      outputSchema: tool.outputSchema ?? {},
      ...(annotations ? { annotations } : {}),
    },
    execute: async (input, options) => {
      options?.signal?.throwIfAborted();
      const handler = handlerOf();
      if (!handler) {
        throw new Error(`${tool.name} is not available on this page any more.`);
      }
      const args =
        input && typeof input === 'object' && !Array.isArray(input)
          ? (input as Record<string, unknown>)
          : {};
      const result = await handler(args);
      // The browser serializes the answer as JSON, which `undefined` is not.
      return result === undefined ? null : result;
    },
  };
}

/**
 * What this browser registers tools with, or `undefined` in a browser
 * without WebMCP: the draft's `window.toolManager` first, then
 * `document.modelContext`. Only looked for, never installed.
 */
export function webMcpRegistry(): WebMcpRegistry | undefined {
  const scope = globalThis as {
    toolManager?: Partial<WebMcpRegistry> | null;
    document?: { modelContext?: Partial<WebMcpRegistry> | null };
  };
  const manager = scope.toolManager;
  if (manager && typeof manager.registerTool === 'function') {
    return manager as WebMcpRegistry;
  }
  const context = scope.document?.modelContext;
  if (context && typeof context.registerTool === 'function') {
    return context as WebMcpRegistry;
  }
  return undefined;
}

export type RegisterWebMcpToolsOptions = {
  /** Whether a tool that says nothing is offered. False unless said. */
  byDefault?: boolean;
  /**
   * The definition of a name at the time of a call, for a registration that
   * outlives the list it was made from. A call for a tool that is gone, or
   * no longer offered, is refused.
   */
  current?: (name: string) => FrontendToolDefinition | undefined;
};

/**
 * Register the tools of a list that are offered ({@link webMcpExposure})
 * with the browser, and return what takes them back. Nothing happens, and
 * the function returned does nothing, in a browser without WebMCP.
 *
 * A registration the browser refuses (a name another part of the page
 * registered, a page without the `tools` permission) is said on the
 * console and leaves the others registered.
 */
export function registerWebMcpTools(
  tools: readonly FrontendToolDefinition[],
  options: RegisterWebMcpToolsOptions = {},
): () => void {
  const registry = webMcpRegistry();
  if (!registry) {
    return () => {};
  }
  const byDefault = options.byDefault === true;
  const exposed = webMcpExposedTools(tools, byDefault);
  if (exposed.length === 0) {
    return () => {};
  }
  const controller = new AbortController();
  const refused = (name: string, error: unknown) => {
    if (!controller.signal.aborted) {
      console.warn(`[webmcp] ${name} was not registered:`, error);
    }
  };
  for (const tool of exposed) {
    const handlerOf = options.current
      ? () => {
          const now = options.current?.(tool.name);
          return now && webMcpExposure(now, byDefault) === 'exposed'
            ? now.handler
            : undefined;
        }
      : undefined;
    try {
      const registered = registry.registerTool(webMcpToolOf(tool, handlerOf), {
        signal: controller.signal,
      });
      if (registered instanceof Promise) {
        registered.catch(error => refused(tool.name, error));
      }
    } catch (error) {
      refused(tool.name, error);
    }
  }
  return () => controller.abort();
}

/**
 * What of a list WebMCP is told, as one string: the same string, the same
 * registration. Empty when nothing is offered.
 */
export function webMcpSignature(
  tools: readonly FrontendToolDefinition[],
  byDefault: boolean,
): string {
  const exposed = webMcpExposedTools(tools, byDefault);
  if (exposed.length === 0) {
    return '';
  }
  return JSON.stringify(
    exposed.map(tool => {
      const { execute: _execute, ...said } = webMcpToolOf(tool);
      return said;
    }),
  );
}
