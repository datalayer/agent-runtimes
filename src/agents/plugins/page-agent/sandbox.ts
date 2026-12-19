/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The page agent's code sandbox: a kernel its host runs, beside the page.
 *
 * An agent says in its agentspec that it computes in code
 * (`sandboxVariant`, as a runtime's agent does); a host that serves one
 * says which, in its configuration ({@link PageAgentSandbox}) — `docs serve`,
 * `cells serve` and `decks serve` run a Jupyter kernel in the folder they
 * were started in. The agent then has the tool an agent runtime gives a
 * sandbox without Codemode, `execute_code`, answered by the host at
 * `POST {url}/execute`.
 *
 * Pure: no React. The chat adds the tool (`PageAgent`).
 *
 * @module agents/plugins/page-agent/sandbox
 */

import type { FrontendToolDefinition } from '../../../types/tools';
import type { SandboxExecution } from '../agents/service';
import {
  BROWSER_CODE_TOOL,
  BROWSER_CODE_TOOL_NAME,
  executionForModel,
} from '../../agents/browserSandbox';
import type { PageAgentSandbox, PageAgentSpec } from './spec';

/**
 * The sandbox variants a page's host serves: a Jupyter kernel on the
 * person's machine. An agentspec's other variants — a runtime's sandbox,
 * the browser's Pyodide — are not the host's to give, and a page agent
 * on such a spec runs as it did, on the page's commands alone.
 */
export const HOST_SANDBOX_VARIANTS: ReadonlyArray<string> = ['jupyter-server'];

/** Whether the agent computes in a sandbox its page's host has to serve. */
export function usesHostSandbox(
  agent: Pick<PageAgentSpec, 'sandboxVariant'>,
): boolean {
  return Boolean(
    agent.sandboxVariant &&
    HOST_SANDBOX_VARIANTS.includes(agent.sandboxVariant),
  );
}

/**
 * Why this agent cannot run on this host, if it cannot: its spec asks for a
 * sandbox the host does not serve. Said, never worked around — an agent
 * told it computes in code and given nothing to run it with would invent
 * its figures.
 */
export function pageAgentSandboxProblem(
  agent: PageAgentSpec,
  sandbox: PageAgentSandbox | undefined,
): string | undefined {
  if (!usesHostSandbox(agent)) {
    return undefined;
  }
  const wanted = agent.sandboxVariant;
  if (!sandbox) {
    return `The ${agent.name} computes in a code sandbox (${wanted}), and this page’s host serves none.`;
  }
  if (sandbox.variant !== wanted) {
    return `The ${agent.name} needs a ${wanted} code sandbox; this page’s host serves a ${sandbox.variant} one.`;
  }
  return undefined;
}

/** What the agent is told of its sandbox, after its own prompt. */
export function pageAgentSandboxNote(sandbox: PageAgentSandbox): string {
  return [
    `Your code runs in Python in a Jupyter kernel on this person's machine, through \`${BROWSER_CODE_TOOL_NAME}\`. ` +
      'Variables and imports persist between calls.',
    `Its working directory is \`${sandbox.root}\`: the person's own files are there. ` +
      'Read them in code (list the folder first) when asked about them, compute every figure there, ' +
      'print it, and answer from what it printed. Never delete or overwrite a file unless asked to.',
  ].join('\n\n');
}

/** The tool: Python run in the host's kernel, what it printed, returned and raised. */
export function pageAgentSandboxTool(
  sandbox: PageAgentSandbox,
  request: typeof fetch = (input, init) => fetch(input, init),
): FrontendToolDefinition {
  const endpoint = `${sandbox.url.replace(/\/+$/, '')}/execute`;
  return {
    name: BROWSER_CODE_TOOL,
    description:
      `Run Python in a Jupyter kernel on this machine, working in ${sandbox.root}. ` +
      'Variables and imports persist between calls. Returns what it printed, what it returned and any error.',
    parameters: {
      type: 'object',
      properties: {
        code: { type: 'string', description: 'The Python to run.' },
      },
      required: ['code'],
    },
    handler: async (args: Record<string, unknown>) => {
      const code = typeof args?.code === 'string' ? args.code : '';
      if (!code.trim()) {
        return { success: false, error: 'No code was given to run.' };
      }
      const response = await request(endpoint, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Accept: 'application/json',
        },
        body: JSON.stringify({ code }),
      });
      if (!response.ok) {
        const detail = await response
          .json()
          .then((body: { detail?: unknown }) => body?.detail)
          .catch(() => undefined);
        return {
          success: false,
          error: `The sandbox refused the code (${response.status})${typeof detail === 'string' ? `: ${detail}` : '.'}`,
        };
      }
      return executionForModel((await response.json()) as SandboxExecution);
    },
  };
}
