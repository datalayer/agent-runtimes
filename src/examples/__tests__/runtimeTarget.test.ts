/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The four targets, and the one question that follows from them.
 *
 * "Where does this run?" and "is there an agent?" are two questions, and
 * these hold the pairing in place: whether a target has an agent decides whether the chat
 * is usable, and every target without one has to say why.
 */

import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

import { unavailableReason } from '../components/ExampleRuntimeSelector';
import { EXAMPLE_ENTRIES } from '../example-selector';

import {
  RUNTIME_TARGETS,
  runtimeTargetCapabilities,
  runtimeTargetStore,
  targetHasAgent,
  type ExampleRuntimeTarget,
} from '../utils/runtimeTargetStore';

describe('the runtime targets', () => {
  it('shows four, nearest the person first, the core1 Jupyter server in its place', () => {
    expect([...RUNTIME_TARGETS]).toEqual([
      'browser',
      'local',
      'jupyter',
      'datalayer',
    ]);
  });

  it('offers exactly three: Pyodide, a local Jupyter server, a cloud runtime', () => {
    const offered = RUNTIME_TARGETS.filter(
      target => !runtimeTargetCapabilities(target).disabledReason,
    );
    expect(offered).toEqual(['browser', 'local', 'datalayer']);
  });

  it('draws the core1 Jupyter server disabled, its word in its name', () => {
    const jupyter = runtimeTargetCapabilities('jupyter');
    expect(jupyter.label).toBe('Jupyter (disabled)');
    expect(jupyter.disabledReason).toMatch(/^Disabled/);
    expect(jupyter.hasAgent).toBe(false);
    // Whoever is signed in, whatever the example says.
    for (const signedIn of [true, false]) {
      expect(unavailableReason('jupyter', { signedIn })).toBe(
        jupyter.disabledReason,
      );
    }
    const selector = readFileSync(
      join(__dirname, '..', 'components', 'ExampleRuntimeSelector.tsx'),
      'utf8',
    );
    expect(selector).toContain('const off = disabled || Boolean(reason);');
    expect(selector).toContain('disabled={off}');
  });

  it('cannot be selected, and is never what a page starts on', () => {
    const before = runtimeTargetStore.getState().target;
    expect(() => runtimeTargetStore.getState().setTarget('jupyter')).toThrow(
      /Disabled/,
    );
    expect(runtimeTargetStore.getState().target).toBe(before);
    expect(before).not.toBe('jupyter');
  });

  it('connects to it from nowhere: no address, no token, a refusal where it was built', () => {
    const examples = join(__dirname, '..');
    const main = readFileSync(join(examples, 'main.tsx'), 'utf8');
    const store = readFileSync(
      join(examples, 'utils', 'runtimeTargetStore.ts'),
      'utf8',
    );
    for (const source of [main, store]) {
      expect(source).not.toMatch(/https:\/\/[\w.-]+\/api\/jupyter-server/);
    }
    expect(main).not.toContain('createAnonymousJupyterServiceManager');
    const branch = main.slice(main.indexOf("case 'jupyter':"));
    expect(branch.slice(0, branch.indexOf("case 'datalayer':"))).toContain(
      'throw new Error(',
    );
  });

  it('holds no example back from a target that is not shown', () => {
    for (const entry of EXAMPLE_ENTRIES) {
      for (const target of Object.keys(entry.unavailableTargets ?? {})) {
        expect(RUNTIME_TARGETS, `${entry.id}: ${target}`).toContain(target);
      }
    }
  });

  it('describes every one of them', () => {
    for (const target of RUNTIME_TARGETS) {
      const capabilities = runtimeTargetCapabilities(target);
      expect(capabilities.label, target).toBeTruthy();
      expect(capabilities.hint, target).toBeTruthy();
    }
  });

  it('runs an agent everywhere but the disabled Jupyter server', () => {
    // The browser joined this list when the loop learned to turn in the page:
    // the Vercel AI SDK needs no runtime behind it, so "no server" stopped
    // meaning "no agent".
    expect(RUNTIME_TARGETS.filter(targetHasAgent)).toEqual([
      'browser',
      'local',
      'datalayer',
    ]);
  });

  it('asks for a sign-in only where one is needed', () => {
    // The browser agent needs no account for itself, but the model it asks is
    // reached through the inference service, which admits members only.
    const needsAuth = RUNTIME_TARGETS.filter(
      target => runtimeTargetCapabilities(target).requiresAuth,
    );
    expect(needsAuth).toEqual(['browser', 'datalayer']);
  });
});

describe('the reason the chat is off', () => {
  it('is given wherever there is no agent', () => {
    for (const target of RUNTIME_TARGETS) {
      const { hasAgent, noAgentReason } = runtimeTargetCapabilities(target);
      if (!hasAgent) {
        // A dead input box with no explanation is the thing this avoids.
        expect(noAgentReason, target).toBeTruthy();
      }
    }
  });

  it('is empty where there is one, so nothing is shown', () => {
    for (const target of RUNTIME_TARGETS.filter(targetHasAgent)) {
      expect(runtimeTargetCapabilities(target).noAgentReason, target).toBe('');
    }
  });

  it('says what is missing, not what went wrong', () => {
    // "No agent in the browser" is a fact about where you are; "failed to
    // connect" would be a lie, since nothing was attempted.
    for (const target of RUNTIME_TARGETS.filter(t => !targetHasAgent(t))) {
      const reason = runtimeTargetCapabilities(target).noAgentReason;
      expect(reason.toLowerCase(), target).toContain('no agent');
    }
  });
});

describe('an unknown target', () => {
  it('falls back to local rather than throwing', () => {
    // Not a compatibility path — a name that is not one of the four is a bug,
    // and the shell should still come up so the bug is visible.
    const capabilities = runtimeTargetCapabilities(
      'nonsense' as ExampleRuntimeTarget,
    );
    expect(capabilities.label).toBe('Local');
  });
});
