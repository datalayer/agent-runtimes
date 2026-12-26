/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The page agent's MCP server and its footer's models: the host's `/config`
 * read, the server's tools as the agent's (called on a server of the SDK, in
 * memory), and the models AI inference routes.
 */

import { InMemoryTransport } from '@modelcontextprotocol/sdk/inMemory.js';
import { Server } from '@modelcontextprotocol/sdk/server/index.js';
import {
  CallToolRequestSchema,
  ListToolsRequestSchema,
  type CallToolResult,
  type Tool,
} from '@modelcontextprotocol/sdk/types.js';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { McpClient } from '../../../../protocols/mcp/client';
import { AI_MODEL_CATALOGUE } from '../../../../specs/models';
import {
  APPROVAL_META,
  connectPageAgentMcp,
  PageAgentApprovals,
  pageAgentMcpTool,
  pageAgentMcpUrl,
} from '../mcp';
import { pageAgentModels } from '../models';
import { readPageAgentMcpServer } from '../spec';

const DESCRIBED = {
  url: '/mcp',
  name: 'datalayer-docs',
  toolsets: ['files'],
  tools: ['list_files', 'read_file', 'write_file'],
};

const WRITE_SCHEMA = {
  type: 'object',
  properties: { path: { type: 'string' }, content: { type: 'string' } },
  required: ['path', 'content'],
};

/** A server of the SDK listing the file tools: what the host's reactor MCP server lists. */
function filesServer(written: Record<string, string>): Server {
  const server = new Server(
    { name: 'datalayer-docs', version: '1.0.0' },
    {
      capabilities: { tools: {} },
      instructions: 'The file tools work in /home/me/notes.',
    },
  );
  server.setRequestHandler(ListToolsRequestSchema, () => ({
    tools: [
      {
        name: 'list_files',
        description: 'List a folder.',
        inputSchema: { type: 'object', properties: {} },
      },
      {
        name: 'read_file',
        description: 'Read a text file.',
        inputSchema: {
          type: 'object',
          properties: { path: { type: 'string' } },
        },
      },
      {
        name: 'write_file',
        description: 'Write a text file.',
        inputSchema: WRITE_SCHEMA,
      },
    ],
  }));
  server.setRequestHandler(CallToolRequestSchema, request => {
    const args = (request.params.arguments ?? {}) as Record<string, string>;
    if (String(args.path).startsWith('..')) {
      return {
        content: [
          { type: 'text', text: `'${args.path}' is outside the folder.` },
        ],
        isError: true,
      };
    }
    if (request.params.name === 'write_file') {
      written[args.path] = args.content;
      return {
        content: [{ type: 'text', text: '{}' }],
        structuredContent: { path: args.path, size: args.content.length },
      };
    }
    return {
      content: [{ type: 'text', text: '{}' }],
      structuredContent: { path: args.path, content: written[args.path] },
    };
  });
  return server;
}

const closing: Array<() => Promise<void>> = [];
afterEach(async () => {
  for (const close of closing.splice(0)) {
    await close();
  }
});

/** Connect as the chat does, through an in-memory pair rather than HTTP. */
async function connected(server: Server, described = DESCRIBED) {
  const [clientSide, serverSide] = InMemoryTransport.createLinkedPair();
  await server.connect(serverSide);
  closing.push(() => server.close());
  const addresses: string[] = [];
  const connection = await connectPageAgentMcp(
    described,
    async address => {
      addresses.push('url' in address ? address.url : '');
      return McpClient.connect({ transport: clientSide }, 'page-agent');
    },
    'http://127.0.0.1:8796',
  );
  closing.push(connection.close);
  return { connection, addresses };
}

describe('the host’s MCP server, as /config says it', () => {
  it('reads what the host says, and nothing when it serves none', () => {
    expect(readPageAgentMcpServer(DESCRIBED)).toEqual(DESCRIBED);
    expect(readPageAgentMcpServer(null)).toBeUndefined();
    expect(readPageAgentMcpServer(undefined)).toBeUndefined();
  });

  it('refuses a description it does not read, rather than going without', () => {
    expect(() => readPageAgentMcpServer({ url: '/mcp' })).toThrow(
      'The host described its MCP server in a shape this page does not read.',
    );
    expect(() => readPageAgentMcpServer('/mcp')).toThrow(/does not read/);
  });

  it('is reached on the host’s own origin', () => {
    expect(pageAgentMcpUrl(DESCRIBED, 'http://127.0.0.1:8796')).toBe(
      'http://127.0.0.1:8796/mcp',
    );
  });
});

describe('the server’s tools, as the agent’s', () => {
  it('names the server’s tools, with their schemas, and its instructions', async () => {
    const { connection, addresses } = await connected(filesServer({}));
    expect(addresses).toEqual(['http://127.0.0.1:8796/mcp']);
    expect(connection.tools.map(tool => tool.name)).toEqual([
      'list_files',
      'read_file',
      'write_file',
    ]);
    expect(connection.asks).toEqual([]);
    expect(connection.tools[2].parameters).toEqual(WRITE_SCHEMA);
    expect(connection.tools[2].description).toBe('Write a text file.');
    expect(connection.instructions).toBe(
      'The file tools work in /home/me/notes.',
    );
  });

  it('writes then reads a file through the server', async () => {
    const written: Record<string, string> = {};
    const { connection } = await connected(filesServer(written));
    const [, read, write] = connection.tools;
    expect(
      await write.handler!({ path: 'plan.md', content: 'Step one' }),
    ).toEqual({ path: 'plan.md', size: 8 });
    expect(written).toEqual({ 'plan.md': 'Step one' });
    expect(await read.handler!({ path: 'plan.md' })).toEqual({
      path: 'plan.md',
      content: 'Step one',
    });
  });

  it('hands the model the server’s refusal of a path outside', async () => {
    const { connection } = await connected(filesServer({}));
    expect(await connection.tools[1].handler!({ path: '../secret' })).toEqual({
      success: false,
      error: "'../secret' is outside the folder.",
    });
  });

  it('refuses a server whose tools are not the ones its host said', async () => {
    await expect(
      connected(filesServer({}), { ...DESCRIBED, tools: ['read_file'] }),
    ).rejects.toThrow(
      'The MCP server datalayer-docs lists list_files, read_file, write_file, and its host said read_file.',
    );
  });
});

/**
 * A server that asks before replacing, as the reactor MCP server's
 * `write_file` does: a new file at once, an existing one refused with a
 * one-time approval in the result's `_meta`, the call repeated with it.
 */
function askingServer(files: Record<string, string>) {
  const calls: Array<Record<string, unknown>> = [];
  const issued = new Set<string>();
  const server = new Server(
    { name: 'datalayer-docs', version: '1.0.0' },
    { capabilities: { tools: {} } },
  );
  server.setRequestHandler(ListToolsRequestSchema, () => ({
    tools: [
      {
        name: 'write_file',
        description: 'Write a text file.',
        inputSchema: {
          type: 'object',
          properties: {
            path: { type: 'string' },
            content: { type: 'string' },
            approval: { type: 'string' },
          },
          required: ['path', 'content'],
        },
        _meta: { [APPROVAL_META]: { argument: 'approval' } },
      },
    ],
  }));
  server.setRequestHandler(CallToolRequestSchema, request => {
    const args = (request.params.arguments ?? {}) as Record<string, string>;
    calls.push({ ...args });
    const exists = args.path in files;
    if (args.approval !== undefined && !issued.delete(args.approval)) {
      return {
        content: [{ type: 'text', text: 'This approval is unknown.' }],
        isError: true,
      };
    }
    if (exists && args.approval === undefined) {
      const token = `token-${issued.size + 1}`;
      issued.add(token);
      return {
        content: [
          {
            type: 'text',
            text: `'${args.path}' already exists: nothing was written.`,
          },
        ],
        isError: true,
        _meta: {
          [APPROVAL_META]: {
            token,
            path: args.path,
            size: files[args.path].length,
            modified: '2026-12-23T10:00:00+00:00',
            replacement_size: args.content.length,
            expires_in: 300,
          },
        },
      };
    }
    files[args.path] = args.content;
    return {
      content: [{ type: 'text', text: '{}' }],
      structuredContent: {
        path: args.path,
        size: args.content.length,
        created: !exists,
      },
    };
  });
  return { server, calls };
}

const ASKING = { ...DESCRIBED, tools: ['write_file'] };

/** `write_file` as the reactor MCP server lists it: it may ask. */
const WRITE_FILE: Tool = {
  name: 'write_file',
  description: 'Write a text file.',
  inputSchema: {
    type: 'object',
    properties: {
      path: { type: 'string' },
      content: { type: 'string' },
      approval: { type: 'string' },
    },
    required: ['path', 'content'],
  },
  _meta: { [APPROVAL_META]: { argument: 'approval' } },
};

/** Its refusal over a file that exists. */
const REFUSED: CallToolResult = {
  content: [{ type: 'text', text: "'tea.md' already exists." }],
  isError: true,
  _meta: {
    [APPROVAL_META]: {
      token: 'the-secret',
      path: 'tea.md',
      size: 5,
      modified: '2026-12-23T10:00:00+00:00',
      replacement_size: 9,
      expires_in: 300,
    },
  },
};

/** Until the person is asked. */
const asked = (approvals: { pending: () => unknown[] }) =>
  vi.waitFor(() => expect(approvals.pending()).toHaveLength(1));

describe('replacing a file asks the person', () => {
  it('offers the model the tool without the approval argument', async () => {
    const { server } = askingServer({});
    const { connection } = await connected(server, ASKING);
    const parameters = connection.tools[0].parameters as {
      properties: Record<string, unknown>;
      required: string[];
    };
    expect(Object.keys(parameters.properties)).toEqual(['path', 'content']);
    expect(parameters.required).toEqual(['path', 'content']);
    // And says which of its tools may ask, for the chat's MCP menu.
    expect(connection.asks).toEqual([connection.tools[0].name]);
  });

  it('writes a new file at once, with no approval shown', async () => {
    const files: Record<string, string> = {};
    const { server, calls } = askingServer(files);
    const { connection } = await connected(server, ASKING);
    expect(
      await connection.tools[0].handler!({ path: 'new.md', content: 'Hi' }),
    ).toEqual({ path: 'new.md', size: 2, created: true });
    expect(connection.approvals.pending()).toEqual([]);
    expect(calls).toEqual([{ path: 'new.md', content: 'Hi' }]);
  });

  it('shows the approval and waits; a yes repeats the call with it', async () => {
    const files = { 'tea.md': '# Tea' };
    const { server, calls } = askingServer(files);
    const { connection } = await connected(server, ASKING);
    let answered = false;
    const writing = connection.tools[0].handler!({
      path: 'tea.md',
      content: '# Coffee!',
    }).then(answer => {
      answered = true;
      return answer;
    });
    await asked(connection.approvals);
    const [pending] = connection.approvals.pending();
    expect(pending).toMatchObject({
      toolName: 'write_file',
      toolDescription:
        'Replace tea.md, a file that already exists (5 bytes now, 9 bytes after).',
      args: {
        path: 'tea.md',
        replaces: 'an existing file',
        currentSize: 5,
        newSize: 9,
        lastModified: '2026-12-23T10:00:00+00:00',
      },
    });
    expect(answered).toBe(false);
    expect(files['tea.md']).toBe('# Tea');

    expect(connection.approvals.decide(pending.id, true)).toBe(true);
    expect(await writing).toEqual({ path: 'tea.md', size: 9, created: false });
    expect(connection.approvals.pending()).toEqual([]);
    expect(files['tea.md']).toBe('# Coffee!');
    expect(calls).toEqual([
      { path: 'tea.md', content: '# Coffee!' },
      { path: 'tea.md', content: '# Coffee!', approval: 'token-1' },
    ]);
  });

  it('tells the model the person declined, and writes nothing', async () => {
    const files = { 'tea.md': '# Tea' };
    const { server, calls } = askingServer(files);
    const { connection } = await connected(server, ASKING);
    const writing = connection.tools[0].handler!({
      path: 'tea.md',
      content: '# Coffee!',
    });
    await asked(connection.approvals);
    const [pending] = connection.approvals.pending();
    connection.approvals.decide(pending.id, false);
    expect(await writing).toEqual({
      success: false,
      error:
        'The person declined replacing tea.md: it is unchanged. Do not write it again unless they ask.',
    });
    expect(files['tea.md']).toBe('# Tea');
    expect(calls).toHaveLength(1);
  });

  it('never sends an approval the model made up', async () => {
    const files = { 'tea.md': '# Tea' };
    const { server, calls } = askingServer(files);
    const { connection } = await connected(server, ASKING);
    const writing = connection.tools[0].handler!({
      path: 'tea.md',
      content: '# Coffee!',
      approval: 'token-1',
    });
    await asked(connection.approvals);
    expect(calls).toEqual([{ path: 'tea.md', content: '# Coffee!' }]);
    expect(connection.approvals.pending()).toHaveLength(1);
    connection.approvals.declineAll();
    await writing;
    expect(files['tea.md']).toBe('# Tea');
  });

  it('declines what still waits when the chat closes', async () => {
    const { server } = askingServer({ 'tea.md': '# Tea' });
    const { connection } = await connected(server, ASKING);
    const writing = connection.tools[0].handler!({
      path: 'tea.md',
      content: '# Coffee!',
    });
    await asked(connection.approvals);
    await connection.close();
    expect(await writing).toMatchObject({ success: false });
    expect(connection.approvals.pending()).toEqual([]);
  });

  it('declines at once what is asked after the chat closed', async () => {
    // The write was on its way to the server when the chat closed: its
    // refusal arrives with nobody left to answer.
    const approvals = new PageAgentApprovals();
    const calls: Array<Record<string, unknown>> = [];
    let answer!: (result: CallToolResult) => void;
    const tool = pageAgentMcpTool(
      {
        callToolResult: (_name, args) => {
          calls.push(args);
          return new Promise<CallToolResult>(resolve => {
            answer = resolve;
          });
        },
      },
      WRITE_FILE,
      approvals,
    );
    const writing = tool.handler!({ path: 'tea.md', content: '# Coffee!' });
    approvals.close();
    answer(REFUSED);
    expect(await writing).toMatchObject({ success: false });
    expect(approvals.pending()).toEqual([]);
    expect(calls).toHaveLength(1);
  });

  it('queues several asks, and each answer goes to its own call', async () => {
    const files = { 'tea.md': '# Tea', 'milk.md': '# Milk' };
    const { server, calls } = askingServer(files);
    const { connection } = await connected(server, ASKING);
    const tea = connection.tools[0].handler!({ path: 'tea.md', content: 'T' });
    const milk = connection.tools[0].handler!({
      path: 'milk.md',
      content: 'M',
    });
    await vi.waitFor(() =>
      expect(connection.approvals.pending()).toHaveLength(2),
    );
    const before = connection.approvals.pending();
    // The same array until something changes: React reads it as a snapshot.
    expect(connection.approvals.pending()).toBe(before);
    const forMilk = before.find(one => one.args.path === 'milk.md')!;
    const forTea = before.find(one => one.args.path === 'tea.md')!;
    connection.approvals.decide(forMilk.id, false);
    expect(connection.approvals.pending()).not.toBe(before);
    expect(connection.approvals.pending()).toEqual([forTea]);
    connection.approvals.decide(forTea.id, true);
    // Answered already: a second click decides nothing.
    expect(connection.approvals.decide(forTea.id, true)).toBe(false);
    expect(await milk).toMatchObject({ success: false });
    expect(await tea).toEqual({ path: 'tea.md', size: 1, created: false });
    expect(files).toEqual({ 'tea.md': 'T', 'milk.md': '# Milk' });
    expect(calls.filter(call => 'approval' in call)).toEqual([
      { path: 'tea.md', content: 'T', approval: expect.any(String) },
    ]);
  });

  it('keeps the approval from the model: not in the schema, the refusal or the answer', async () => {
    const approvals = new PageAgentApprovals();
    const results = [
      REFUSED,
      {
        content: [{ type: 'text', text: 'This approval has expired.' }],
        isError: true,
      } as CallToolResult,
    ];
    const tool = pageAgentMcpTool(
      { callToolResult: async () => results.shift()! },
      WRITE_FILE,
      approvals,
    );
    expect(JSON.stringify(tool.parameters)).not.toContain('approval');
    const writing = tool.handler!({ path: 'tea.md', content: '# Coffee!' });
    await asked(approvals);
    const [pending] = approvals.pending();
    // The person is shown the file and the sizes, not the approval itself.
    expect(JSON.stringify(pending)).not.toContain('the-secret');
    approvals.decide(pending.id, true);
    const told = await writing;
    // The server refused the approval after all: said to the model as it is.
    expect(told).toEqual({
      success: false,
      error: 'This approval has expired.',
    });
    expect(JSON.stringify(told)).not.toContain('the-secret');
  });

  it('refuses an ask it cannot read, and shows nothing', async () => {
    const approvals = new PageAgentApprovals();
    const tool = pageAgentMcpTool(
      {
        callToolResult: async () => ({
          content: [{ type: 'text', text: 'exists' }],
          isError: true,
          _meta: { [APPROVAL_META]: { token: 'the-secret', path: 'tea.md' } },
        }),
      },
      WRITE_FILE,
      approvals,
    );
    await expect(
      tool.handler!({ path: 'tea.md', content: 'x' }),
    ).rejects.toThrow(/does not read/);
    expect(approvals.pending()).toEqual([]);
  });

  it('leaves a tool that does not ask as the server lists it', async () => {
    const approvals = new PageAgentApprovals();
    const calls: Array<Record<string, unknown>> = [];
    const plain: Tool = { ...WRITE_FILE, _meta: undefined };
    const tool = pageAgentMcpTool(
      {
        callToolResult: async (_name, args) => {
          calls.push(args);
          return REFUSED;
        },
      },
      plain,
      approvals,
    );
    expect(tool.parameters).toEqual(plain.inputSchema);
    // Its refusal is an error like another: nothing is asked, nothing repeated.
    expect(
      await tool.handler!({ path: 'tea.md', content: 'x', approval: 'mine' }),
    ).toEqual({ success: false, error: "'tea.md' already exists." });
    expect(approvals.pending()).toEqual([]);
    expect(calls).toEqual([{ path: 'tea.md', content: 'x', approval: 'mine' }]);
  });
});

describe('the footer’s models', () => {
  it('are the available chat models AI inference routes: Bedrock and Alibaba', () => {
    const models = pageAgentModels();
    const ids = models.map(model => model.id);
    expect(ids).toContain('bedrock:us.anthropic.claude-sonnet-5-5');
    expect(ids).toContain('alibaba:qwen-max');
    for (const id of ids) {
      const spec = AI_MODEL_CATALOGUE[id];
      expect(['bedrock', 'alibaba']).toContain(spec.provider);
      expect(spec.available).toBe(true);
      expect(spec.capabilities ?? []).not.toContain('embeddings');
    }
    expect(ids.some(id => id.startsWith('openrouter:'))).toBe(false);
  });
});
