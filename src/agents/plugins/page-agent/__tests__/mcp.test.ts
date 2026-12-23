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
} from '@modelcontextprotocol/sdk/types.js';
import { afterEach, describe, expect, it } from 'vitest';
import { McpClient } from '../../../../protocols/mcp/client';
import { AI_MODEL_CATALOGUE } from '../../../../specs/models';
import { connectPageAgentMcp, pageAgentMcpUrl } from '../mcp';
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
