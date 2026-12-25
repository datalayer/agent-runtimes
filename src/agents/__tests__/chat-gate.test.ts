/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The sandbox tells the chat whether there is anything to talk to.
 *
 * The one fact that has to cross between two plugins that must not import each
 * other. It travels as a reactor gate: the chat asks, the sandbox answers, and
 * a workspace with no sandbox plugin has a working chat because nothing
 * answering means allowed.
 */

import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { buildReactorFromPlugins, configurePlugin } from '@datalayer/reactor';
import { AgentGate, createPromptChannel } from '../core';
import type { AgentWorkspaceContext, SandboxSnapshot } from '../core';
import { AgentsPlugin } from '../plugins/agents';
import {
  SANDBOX_TARGETS,
  TARGET_SPECS,
  targetRunsAgentInPage,
} from '../plugins/agents';
import {
  createSwitchableSandboxService,
  heldTargetReason,
  isEnabledTarget,
  JUPYTER_DISABLED_REASON,
} from '../plugins/agents/switchable';

function workspaceOn(target: string): AgentWorkspaceContext {
  const sandbox: SandboxSnapshot = { state: 'running', target };
  return {
    serverUrl: '',
    agentId: 'a',
    sandbox,
    setSandbox: () => {},
    activeViewType: 'chat',
    setActiveViewType: () => {},
    prompts: createPromptChannel(),
    submit: async () => ({ handled: true }),
    viewControls: {},
    setViewControls: () => {},
  };
}

function sandboxReactor() {
  const reactor = buildReactorFromPlugins([
    configurePlugin(AgentsPlugin, { serverUrl: '', target: 'browser' }),
  ]);
  reactor.start();
  return reactor;
}

describe('with no sandbox plugin', () => {
  it('leaves the chat usable', () => {
    // Nothing answering must never be a wall.
    const reactor = buildReactorFromPlugins([]);
    reactor.start();

    expect(reactor.checkGate(AgentGate, workspaceOn('browser')).allowed).toBe(
      true,
    );
  });
});

describe('with the sandbox plugin', () => {
  it('refuses on every target that has no agent', () => {
    const reactor = sandboxReactor();

    for (const target of SANDBOX_TARGETS) {
      const verdict = reactor.checkGate(AgentGate, workspaceOn(target));
      expect(verdict.allowed, target).toBe(TARGET_SPECS[target].hasAgent);
    }
  });

  it('says which targets those are', () => {
    // Only the disabled Jupyter server has none. The browser turns its loop
    // in the page: it has no server, and it has an agent.
    const withAgent = SANDBOX_TARGETS.filter(t => TARGET_SPECS[t].hasAgent);
    expect(withAgent).toEqual(['browser', 'local', 'datalayer']);
  });

  it('gives the chat a reason it can show', () => {
    const reactor = sandboxReactor();
    const verdict = reactor.checkGate(AgentGate, workspaceOn('jupyter'));

    expect(verdict.reason).toMatch(/disabled/i);
    // And names who refused, for a host that shows provenance.
    expect(verdict.blockedBy).toBe(AgentsPlugin.name);
  });

  it('follows the target the workspace is on, not the one it started on', () => {
    // The service started on `browser`; the ask carries another.
    const reactor = sandboxReactor();

    expect(reactor.checkGate(AgentGate, workspaceOn('datalayer')).allowed).toBe(
      true,
    );
    expect(reactor.checkGate(AgentGate, workspaceOn('jupyter')).allowed).toBe(
      false,
    );
  });

  it('says where the loop turns, not only whether there is one', () => {
    // Two kinds of yes, and a chat has to tell them apart: an in-page agent is
    // reached by calling it, a remote one by addressing it.
    expect(targetRunsAgentInPage('browser')).toBe(true);
    for (const target of ['local', 'jupyter', 'datalayer'] as const) {
      expect(targetRunsAgentInPage(target), target).toBe(false);
    }
  });

  it('stops refusing when the sandbox plugin is switched off', () => {
    const reactor = sandboxReactor();
    expect(reactor.checkGate(AgentGate, workspaceOn('jupyter')).allowed).toBe(
      false,
    );

    reactor.disable(AgentsPlugin.name);

    // Its answer went with it: a chat should not stay disabled by a plugin
    // that is no longer there.
    expect(reactor.checkGate(AgentGate, workspaceOn('jupyter')).allowed).toBe(
      true,
    );
  });
});

describe('the target order', () => {
  it('puts Jupyter between Local and Datalayer', () => {
    expect([...SANDBOX_TARGETS]).toEqual([
      'browser',
      'local',
      'jupyter',
      'datalayer',
    ]);
  });
});

describe('the Jupyter server on core1', () => {
  it('is disabled: held everywhere, with its word in its name', () => {
    expect(TARGET_SPECS.jupyter.label).toBe('Jupyter (disabled)');
    expect(isEnabledTarget('jupyter')).toBe(false);
    expect(SANDBOX_TARGETS.filter(isEnabledTarget)).toEqual([
      'browser',
      'local',
      'datalayer',
    ]);
    for (const serverUrl of ['', 'http://server']) {
      expect(heldTargetReason('jupyter', serverUrl)).toBe(
        JUPYTER_DISABLED_REASON,
      );
    }
    expect(heldTargetReason('jupyter', '', 'jupyter')).toBe(
      JUPYTER_DISABLED_REASON,
    );
    expect(JUPYTER_DISABLED_REASON).toMatch(/^Disabled/);
  });

  it('is asked of no server: nothing to configure, no address, no token', () => {
    expect(TARGET_SPECS.jupyter.configure).toBeUndefined();
    const source = readFileSync(
      join(__dirname, '..', 'plugins', 'agents', 'switchable.ts'),
      'utf8',
    );
    expect(source).not.toMatch(/https?:\/\/[\w.-]+\/api\/jupyter-server/);
    expect(source).not.toMatch(/[0-9a-f]{40,}/);
  });

  it('is refused whoever asks, and no request leaves', async () => {
    const original = globalThis.fetch;
    const asked: string[] = [];
    globalThis.fetch = (async (url: string) => {
      asked.push(String(url));
      return { ok: true, json: async () => ({}) };
    }) as never;
    try {
      const sandbox = createSwitchableSandboxService({
        serverUrl: 'http://server',
        initialTarget: 'browser',
      });
      await expect(sandbox.setTarget('jupyter')).rejects.toThrow(/^Disabled/);
      expect(sandbox.target.peek()).toBe('browser');
      expect(asked).toEqual([]);
    } finally {
      globalThis.fetch = original;
    }
  });

  it('is where no sandbox starts: a host names an enabled target', () => {
    expect(() =>
      createSwitchableSandboxService({
        serverUrl: 'http://server',
        initialTarget: 'jupyter',
      }),
    ).toThrow(/^Disabled/);
    expect(() =>
      buildReactorFromPlugins([
        configurePlugin(AgentsPlugin, { serverUrl: '', target: 'jupyter' }),
      ]).start(),
    ).toThrow(/Disabled/);
  });
});
