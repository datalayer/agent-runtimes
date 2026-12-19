/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Frontend tools offered through WebMCP: one definition, the chat's agent
 * and the browser's agent calling the same handler; registered on mount
 * and taken back on unmount; nothing in a browser without WebMCP; a tool a
 * person must approve never offered, a consequential one only when it says
 * so itself.
 */

// @vitest-environment jsdom
import React from 'react';
import { cleanup, render } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { registerReactor } from '@datalayer/reactor/react';
import type { ReactorPlatform } from '@datalayer/reactor';
import type { ToolDefinition, ToolOperation } from '@datalayer/reactor/tools';
import type { FrontendToolDefinition } from '../../types/tools';
import { useWebMcpDefault, useWebMcpTools } from '../../hooks/useWebMcp';
import { useFrontendTool } from '../../hooks/useTools';
import { createAgentRuntimesTool } from '../adapters/agent-runtimes/AgentRuntimesToolAdapter';
import { agentBundleTools } from '../adapters/commands/frontendCommandTools';
import {
  isConsequentialTool,
  registerWebMcpTools,
  webMcpExposure,
  webMcpRegistry,
  webMcpToolOf,
  type WebMcpTool,
} from '../webmcp';

/** A browser's registry: what is registered now, taken back when the signal aborts. */
function fakeRegistry() {
  const live = new Map<string, WebMcpTool>();
  const registerTool = vi.fn(
    (tool: WebMcpTool, options?: { signal?: AbortSignal }) => {
      if (live.has(tool.name)) {
        return Promise.reject(new DOMException('twice', 'InvalidStateError'));
      }
      live.set(tool.name, tool);
      options?.signal?.addEventListener('abort', () => {
        live.delete(tool.name);
      });
      return Promise.resolve(undefined);
    },
  );
  return { live, registerTool };
}

type Scope = {
  toolManager?: unknown;
  document: { modelContext?: unknown };
};
const scope = globalThis as unknown as Scope;

/** The draft's entry point, `window.toolManager`. */
function installToolManager() {
  const registry = fakeRegistry();
  scope.toolManager = { registerTool: registry.registerTool };
  return registry;
}

/** The shipped entry point, `document.modelContext`. */
function installModelContext() {
  const registry = fakeRegistry();
  scope.document.modelContext = { registerTool: registry.registerTool };
  return registry;
}

afterEach(() => {
  cleanup();
  delete scope.toolManager;
  delete scope.document.modelContext;
  registerReactor(null);
  vi.restoreAllMocks();
});

const tool = (
  over: Partial<FrontendToolDefinition> & { name: string },
): FrontendToolDefinition => ({
  description: `What ${over.name} does, in a sentence.`,
  parameters: {
    type: 'object',
    properties: { index: { type: 'integer', description: 'Which cell.' } },
    required: ['index'],
  },
  handler: async () => 'done',
  ...over,
});

function Tools(props: {
  tools: FrontendToolDefinition[];
  webmcp?: boolean;
}): null {
  useWebMcpTools(props.tools, useWebMcpDefault(props.webmcp));
  return null;
}

describe('webMcpExposure', () => {
  it('offers a tool that says so, whatever the default', () => {
    expect(
      webMcpExposure(tool({ name: 'selectCell', webmcp: true }), false),
    ).toBe('exposed');
  });

  it('follows the default for a tool that says nothing', () => {
    expect(webMcpExposure(tool({ name: 'selectCell' }), false)).toBe('off');
    expect(webMcpExposure(tool({ name: 'selectCell' }), true)).toBe('exposed');
  });

  it('never offers a tool that says no', () => {
    expect(
      webMcpExposure(tool({ name: 'selectCell', webmcp: false }), true),
    ).toBe('off');
  });

  it('never offers a tool a person must approve, even one that asks to be', () => {
    expect(
      webMcpExposure(
        tool({ name: 'insertCell', requiresApproval: true, webmcp: true }),
        true,
      ),
    ).toBe('approval');
    expect(
      webMcpExposure(
        tool({
          name: 'askPerson',
          renderAndWaitForResponse: () => null,
          webmcp: true,
        }),
        true,
      ),
    ).toBe('approval');
  });

  it('leaves a consequential tool out of the default, until it opts in', () => {
    const said = tool({
      name: 'archiveDeck',
      annotations: { consequentialHint: true },
    });
    expect(webMcpExposure(said, true)).toBe('consequential');
    expect(webMcpExposure({ ...said, webmcp: true }, true)).toBe('exposed');
  });

  it('reads a consequential tool from its name when it does not say', () => {
    for (const name of [
      'deckDeleteSlide',
      'deck_delete_slide',
      'excalidrawClearScene',
      'publicLibraryPublishItem',
    ]) {
      expect(isConsequentialTool({ name })).toBe(true);
      expect(webMcpExposure(tool({ name }), true)).toBe('consequential');
    }
    expect(isConsequentialTool({ name: 'notebookReadCell' })).toBe(false);
    // What the tool says wins over what its name says.
    expect(
      isConsequentialTool({
        name: 'clearSelection',
        annotations: { consequentialHint: false },
      }),
    ).toBe(false);
  });

  it('never offers a tool with nothing to run here, or one that streams', () => {
    expect(
      webMcpExposure(
        tool({ name: 'a', handler: undefined, webmcp: true }),
        true,
      ),
    ).toBe('no-handler');
    expect(
      webMcpExposure(
        tool({ name: 'a', location: 'backend', webmcp: true }),
        true,
      ),
    ).toBe('no-handler');
    expect(
      webMcpExposure(
        tool({ name: 'arenaWatch', streams: true, webmcp: true }),
        true,
      ),
    ).toBe('streams');
  });

  it('never offers a tool WebMCP would refuse: a bad name, no description', () => {
    expect(
      webMcpExposure(tool({ name: 'read cell', webmcp: true }), true),
    ).toBe('unnamed');
    expect(
      webMcpExposure(
        tool({ name: 'readCell', description: ' ', webmcp: true }),
        true,
      ),
    ).toBe('unnamed');
  });
});

describe('webMcpToolOf', () => {
  it('says the tool once, in the shape of the draft and of the shipped API', () => {
    const definition = tool({
      name: 'notebookReadCell',
      annotations: { readOnlyHint: true },
    });
    const registered = webMcpToolOf(definition);
    expect(registered.name).toBe('notebookReadCell');
    expect(registered.description).toBe(definition.description);
    expect(registered.inputSchema).toEqual(definition.parameters);
    expect(registered.annotations).toEqual({ readOnlyHint: true });
    expect(registered.naturalLanguageProperties).toEqual({
      description: definition.description,
      inputSchema: definition.parameters,
      outputSchema: {},
      annotations: { readOnlyHint: true },
    });
  });

  it('turns shorthand parameters into the JSON Schema the chat sends', () => {
    const registered = webMcpToolOf(
      tool({
        name: 'insertHeading',
        parameters: [
          {
            name: 'text',
            type: 'string',
            description: 'Its words.',
            required: true,
          },
        ],
      }),
    );
    expect(registered.inputSchema).toEqual({
      type: 'object',
      properties: { text: { type: 'string', description: 'Its words.' } },
      required: ['text'],
    });
  });

  it('says a consequential tool is one, and its output schema when it has one', () => {
    const registered = webMcpToolOf(
      tool({
        name: 'deckDeleteSlide',
        webmcp: true,
        outputSchema: { type: 'object' },
      }),
    );
    expect(registered.annotations).toEqual({ consequentialHint: true });
    expect(registered.outputSchema).toEqual({ type: 'object' });
    expect(registered.naturalLanguageProperties.outputSchema).toEqual({
      type: 'object',
    });
  });

  it('runs the handler the chat runs, and answers what it answered', async () => {
    const handler = vi.fn(async (args: Record<string, unknown>) => ({
      selected: args.index,
    }));
    const registered = webMcpToolOf(
      tool({ name: 'selectNotebookCell', handler }),
    );
    await expect(registered.execute({ index: 2 })).resolves.toEqual({
      selected: 2,
    });
    expect(handler).toHaveBeenCalledWith({ index: 2 });
  });

  it('answers null for a handler that answers nothing, and throws what it threw', async () => {
    const silent = webMcpToolOf(
      tool({ name: 'a', handler: async () => undefined }),
    );
    await expect(silent.execute(undefined)).resolves.toBeNull();
    const failing = webMcpToolOf(
      tool({
        name: 'b',
        handler: async () => {
          throw new Error('no such cell');
        },
      }),
    );
    await expect(failing.execute({})).rejects.toThrow('no such cell');
  });

  it('does not run a call that was cancelled before it started', async () => {
    const handler = vi.fn(async () => 'done');
    const registered = webMcpToolOf(tool({ name: 'a', handler }));
    const controller = new AbortController();
    controller.abort();
    await expect(
      registered.execute({}, { signal: controller.signal }),
    ).rejects.toThrow();
    expect(handler).not.toHaveBeenCalled();
  });
});

describe('registerWebMcpTools', () => {
  it('is a silent no-op in a browser without WebMCP, and installs nothing', () => {
    const warned = vi.spyOn(console, 'warn').mockImplementation(() => {});
    expect(webMcpRegistry()).toBeUndefined();
    const dispose = registerWebMcpTools([tool({ name: 'a', webmcp: true })], {
      byDefault: true,
    });
    expect(() => dispose()).not.toThrow();
    expect(scope.toolManager).toBeUndefined();
    expect(scope.document.modelContext).toBeUndefined();
    expect(warned).not.toHaveBeenCalled();
  });

  it('registers with document.modelContext, and takes the tools back', () => {
    const registry = installModelContext();
    const dispose = registerWebMcpTools([
      tool({ name: 'selectNotebookCell', webmcp: true }),
      tool({ name: 'private' }),
    ]);
    expect([...registry.live.keys()]).toEqual(['selectNotebookCell']);
    expect(registry.registerTool.mock.calls[0][1]?.signal).toBeInstanceOf(
      AbortSignal,
    );
    dispose();
    expect(registry.live.size).toBe(0);
  });

  it('prefers the draft’s window.toolManager when the browser has both', () => {
    const context = installModelContext();
    const manager = installToolManager();
    registerWebMcpTools([tool({ name: 'a', webmcp: true })]);
    expect([...manager.live.keys()]).toEqual(['a']);
    expect(context.registerTool).not.toHaveBeenCalled();
  });

  it('registers nothing when nothing is offered', () => {
    const registry = installModelContext();
    registerWebMcpTools([
      tool({ name: 'a' }),
      tool({ name: 'b', webmcp: false }),
    ]);
    expect(registry.registerTool).not.toHaveBeenCalled();
  });

  it('says a refused registration on the console, and keeps the others', async () => {
    const warned = vi.spyOn(console, 'warn').mockImplementation(() => {});
    const registry = installModelContext();
    registerWebMcpTools([tool({ name: 'a', webmcp: true })]);
    registerWebMcpTools([
      tool({ name: 'a', webmcp: true }),
      tool({ name: 'b', webmcp: true }),
    ]);
    await Promise.resolve();
    await Promise.resolve();
    expect([...registry.live.keys()]).toEqual(['a', 'b']);
    expect(warned).toHaveBeenCalledTimes(1);
  });
});

describe('useWebMcpTools', () => {
  it('registers on mount and takes the tools back on unmount', () => {
    const registry = installModelContext();
    const tools = [tool({ name: 'selectNotebookCell', webmcp: true })];
    const { unmount } = render(<Tools tools={tools} />);
    expect([...registry.live.keys()]).toEqual(['selectNotebookCell']);
    unmount();
    expect(registry.live.size).toBe(0);
  });

  it('registers nothing when off: no opt-in, no default', () => {
    const registry = installModelContext();
    render(<Tools tools={[tool({ name: 'selectNotebookCell' })]} />);
    expect(registry.registerTool).not.toHaveBeenCalled();
  });

  it('follows the chat’s default, leaving out what needs approval or is consequential', () => {
    const registry = installModelContext();
    render(
      <Tools
        webmcp
        tools={[
          tool({ name: 'notebookReadCell' }),
          tool({ name: 'notebookInsertCell', requiresApproval: true }),
          tool({ name: 'notebookDeleteCells' }),
          tool({ name: 'notebookRunCell', webmcp: false }),
        ]}
      />,
    );
    expect([...registry.live.keys()]).toEqual(['notebookReadCell']);
  });

  it('follows the reactor platform’s webmcp option when the chat says nothing', () => {
    const registry = installModelContext();
    registerReactor({ webmcp: true } as unknown as ReactorPlatform);
    render(<Tools tools={[tool({ name: 'notebookReadCell' })]} />);
    expect([...registry.live.keys()]).toEqual(['notebookReadCell']);
  });

  it('lets the chat say no to a platform that says yes', () => {
    const registry = installModelContext();
    registerReactor({ webmcp: true } as unknown as ReactorPlatform);
    render(
      <Tools webmcp={false} tools={[tool({ name: 'notebookReadCell' })]} />,
    );
    expect(registry.registerTool).not.toHaveBeenCalled();
  });

  it('keeps one registration across renders, and calls the handler of now', async () => {
    const registry = installModelContext();
    const first = vi.fn(async () => 'first');
    const second = vi.fn(async () => 'second');
    const { rerender } = render(
      <Tools
        tools={[
          tool({ name: 'selectNotebookCell', webmcp: true, handler: first }),
        ]}
      />,
    );
    rerender(
      <Tools
        tools={[
          tool({ name: 'selectNotebookCell', webmcp: true, handler: second }),
        ]}
      />,
    );
    expect(registry.registerTool).toHaveBeenCalledTimes(1);
    await expect(
      registry.live.get('selectNotebookCell')?.execute({ index: 1 }),
    ).resolves.toBe('second');
    expect(first).not.toHaveBeenCalled();
    expect(second).toHaveBeenCalledWith({ index: 1 });
  });

  it('registers again when what the browser was told changes', () => {
    const registry = installModelContext();
    const { rerender } = render(
      <Tools tools={[tool({ name: 'a', webmcp: true })]} />,
    );
    rerender(
      <Tools
        tools={[
          tool({ name: 'a', webmcp: true }),
          tool({ name: 'b', webmcp: true }),
        ]}
      />,
    );
    expect(registry.registerTool).toHaveBeenCalledTimes(3);
    expect([...registry.live.keys()]).toEqual(['a', 'b']);
  });

  it('takes back a tool that came to need approval, and refuses a call kept from before', async () => {
    const registry = installModelContext();
    const handler = vi.fn(async () => 'done');
    const said = { name: 'updateCell', webmcp: true, handler };
    const { rerender } = render(<Tools tools={[tool(said)]} />);
    const registered = registry.live.get('updateCell');
    expect(registered).toBeDefined();
    rerender(<Tools tools={[tool({ ...said, requiresApproval: true })]} />);
    expect(registry.live.size).toBe(0);
    await expect(registered?.execute({})).rejects.toThrow(/not available/);
    expect(handler).not.toHaveBeenCalled();
  });
});

describe('useFrontendTool', () => {
  function Selecting(props: {
    webmcp?: boolean;
    handler: (args: { index: number }) => Promise<string>;
  }): null {
    useFrontendTool<{ index: number }, string>(
      {
        name: 'selectNotebookCell',
        description: 'Select a cell of the notebook on the page, by its index.',
        parameters: [
          {
            name: 'index',
            type: 'number',
            description: 'Which cell.',
            required: true,
          },
        ],
        handler: props.handler,
        annotations: { readOnlyHint: false },
        webmcp: props.webmcp,
      },
      [props.webmcp],
    );
    return null;
  }

  it('offers the tool with webmcp: true, and takes it back on unmount', async () => {
    const registry = installModelContext();
    const handler = vi.fn(
      async ({ index }: { index: number }) => `cell ${index}`,
    );
    const { unmount } = render(<Selecting webmcp handler={handler} />);
    const registered = registry.live.get('selectNotebookCell');
    expect(registered?.inputSchema).toEqual({
      type: 'object',
      properties: { index: { type: 'number', description: 'Which cell.' } },
      required: ['index'],
    });
    await expect(registered?.execute({ index: 3 })).resolves.toBe('cell 3');
    expect(handler).toHaveBeenCalledWith({ index: 3 });
    unmount();
    expect(registry.live.size).toBe(0);
  });

  it('keeps the tool to the chat without it', () => {
    const registry = installModelContext();
    render(<Selecting handler={async () => 'done'} />);
    expect(registry.registerTool).not.toHaveBeenCalled();
  });
});

describe('the adapters', () => {
  const operation = {
    name: 'op',
    execute: async () => 'ran',
  } as unknown as ToolOperation<unknown, unknown>;
  const definition = (over: Partial<ToolDefinition>): ToolDefinition => ({
    name: 'datalayer_readCell',
    displayName: 'Read Notebook Cell',
    toolReferenceName: 'readCell',
    description: 'Reads a cell of the notebook, by its index.',
    parameters: { type: 'object', properties: {} },
    operation: 'op',
    ...over,
  });

  it('carry a document tool’s annotations and its own webmcp', () => {
    const made = createAgentRuntimesTool(
      definition({ annotations: { readOnlyHint: true }, webmcp: true }),
      operation,
      {} as never,
      'notebook',
    );
    expect(made.name).toBe('notebookReadCell');
    expect(made.annotations).toEqual({ readOnlyHint: true });
    expect(made.webmcp).toBe(true);
    expect(made.requiresApproval).toBeUndefined();
    expect(webMcpExposure(made, false)).toBe('exposed');
  });

  it('read a tool that requires confirmation as one a person must approve', () => {
    const made = createAgentRuntimesTool(
      definition({
        toolReferenceName: 'insertCell',
        config: { requiresConfirmation: true },
        webmcp: true,
      }),
      operation,
      {} as never,
      'notebook',
    );
    expect(made.requiresApproval).toBe(true);
    expect(webMcpExposure(made, true)).toBe('approval');
  });

  it('carry a plugin command’s annotations and its own webmcp', () => {
    const [read, remove] = agentBundleTools(
      {
        id: 'decks',
        name: 'Decks',
        toolset: ['decksGetDeck', 'decksDeleteDeck'],
        commands: [
          {
            name: 'decksGetDeck',
            command: 'decks.get',
            description: 'Read a deck, by its id.',
            annotations: { readOnlyHint: true },
            webmcp: true,
          },
          {
            name: 'decksDeleteDeck',
            command: 'decks.delete',
            description: 'Delete a deck, by its id.',
          },
        ],
      },
      null,
    );
    expect(read.annotations).toEqual({ readOnlyHint: true });
    expect(webMcpExposure(read, false)).toBe('exposed');
    expect(webMcpExposure(remove, true)).toBe('consequential');
  });
});
