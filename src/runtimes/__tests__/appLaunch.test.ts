/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * An agent's runtime, launched from the browser, carries its Agentspec.
 *
 * The Studio's Preview and the hosted page signed in allocate the runtime an
 * agent runs on through the agent hook. The launch sends the Agentspec,
 * the saved agent and the deployment as `RuntimesClient.create` does in
 * Python, so the Operator hands the Agentspec to the runtime's companion and the
 * runtime is given the secrets its connections declare before its agent is
 * made. An agent named without its Agentspec is refused before anything
 * is asked of the platform, as the Operator would refuse it.
 */

import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { requestDatalayerAPI } from '@datalayer/core/lib/api';

import { createRuntime } from '../actions';
import { agentLaunchOf } from '../../agents/plugins/agents/agentLaunch';

vi.mock('@datalayer/core/lib/api', () => ({
  requestDatalayerAPI: vi.fn(),
}));

vi.mock('../../state/substates', () => ({
  iamStore: { getState: () => ({ token: 'a-token', externalToken: '' }) },
  runtimesStore: {
    getState: () => ({ runtimesUrl: 'https://run1.example' }),
  },
}));

const APP = {
  id: 'earthdata-explorer',
  name: 'Earthdata explorer',
  connections: [{ id: 'earthdata' }],
};

function sentBody(): Record<string, unknown> {
  const call = vi.mocked(requestDatalayerAPI).mock.calls.at(-1)?.[0] as any;
  return call?.body ?? {};
}

describe('an agent’s launch from the browser', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(requestDatalayerAPI).mockResolvedValue({
      success: true,
      message: '',
      runtime: { runtime_name: 'runtime-01', ingress: 'https://run1/x' },
    } as any);
  });

  it('sends the Agentspec, the agent and the deployment', async () => {
    await createRuntime({
      environmentName: 'ai-agents-env',
      creditsLimit: 10,
      agentspec: APP,
      agentspecUid: '01APP',
      deploymentUid: '01DEPLOYMENT',
    });
    const body = sentBody();
    expect(body.agentspec).toEqual(APP);
    expect(body.agentspec_uid).toBe('01APP');
    expect(body.deployment_uid).toBe('01DEPLOYMENT');
  });

  it('sends a kagent deployment’s engine, and none when unsaid', async () => {
    await createRuntime({
      environmentName: 'ai-agents-env',
      creditsLimit: 10,
      agentspec: APP,
      agentspecUid: '01APP',
      deploymentUid: '01DEPLOYMENT',
      runtimeEngine: 'kagent',
    });
    expect(sentBody().runtime_engine).toBe('kagent');
    await createRuntime({ environmentName: 'ai-agents-env', creditsLimit: 10 });
    expect(sentBody()).not.toHaveProperty('runtime_engine');
  });

  it('sends the Agentspec of an agent not saved yet, alone', async () => {
    await createRuntime({
      environmentName: 'ai-agents-env',
      creditsLimit: 10,
      agentspec: APP,
    });
    const body = sentBody();
    expect(body.agentspec).toEqual(APP);
    expect(body).not.toHaveProperty('agentspec_uid');
    expect(body).not.toHaveProperty('deployment_uid');
  });

  it('sends nothing of an agent for a runtime of none', async () => {
    await createRuntime({ environmentName: 'ai-agents-env', creditsLimit: 10 });
    const body = sentBody();
    expect(body).not.toHaveProperty('agentspec');
    expect(body).not.toHaveProperty('agentspec_uid');
  });

  it('refuses an agent launched without its Agentspec', async () => {
    await expect(
      createRuntime({
        environmentName: 'ai-agents-env',
        creditsLimit: 10,
        agentspecUid: '01APP',
      }),
    ).rejects.toThrow(/01APP is launched without its Agentspec/);
    expect(requestDatalayerAPI).not.toHaveBeenCalled();
  });

  it('refuses a deployment named without its agent', async () => {
    await expect(
      createRuntime({
        environmentName: 'ai-agents-env',
        creditsLimit: 10,
        agentspec: APP,
        deploymentUid: '01DEPLOYMENT',
      }),
    ).rejects.toThrow(/named without its agent/);
    expect(requestDatalayerAPI).not.toHaveBeenCalled();
  });
});

describe('the launch read from the payload the agent is created with', () => {
  it('is the Agentspec and where it runs', () => {
    expect(
      agentLaunchOf({
        name: APP.id,
        agentspec: APP,
        agentspec_instance: {
          agentspec_uid: '01APP',
          deployment_uid: '01DEPLOYMENT',
          version: 3,
        },
      }),
    ).toEqual({
      agentspec: APP,
      agentspecUid: '01APP',
      deploymentUid: '01DEPLOYMENT',
    });
  });

  it('carries the deployment’s engine, and refuses another or AgentCore', () => {
    expect(
      agentLaunchOf({
        agentspec: APP,
        agentspec_instance: {
          agentspec_uid: '01APP',
          deployment_uid: '01DEPLOYMENT',
          version: 3,
          runtime_engine: 'kagent',
        },
      }),
    ).toEqual({
      agentspec: APP,
      agentspecUid: '01APP',
      deploymentUid: '01DEPLOYMENT',
      runtimeEngine: 'kagent',
    });
    expect(() =>
      agentLaunchOf({
        agentspec: APP,
        agentspec_instance: { runtime_engine: 'lambda' },
      }),
    ).toThrow(/one of datalayer, kagent, agentcore/);
    expect(() =>
      agentLaunchOf({
        agentspec: APP,
        agentspec_instance: { runtime_engine: 'agentcore' },
      }),
    ).toThrow(/AgentCore starts its agent runtime itself/);
  });

  it('leaves out an agent or a deployment not named', () => {
    expect(
      agentLaunchOf({
        agentspec: APP,
        agentspec_instance: {
          agentspec_uid: '',
          deployment_uid: '',
          version: 0,
        },
      }),
    ).toEqual({ agentspec: APP });
    expect(agentLaunchOf({ agentspec: APP })).toEqual({ agentspec: APP });
  });

  it('is none for a bare agentspec', () => {
    expect(agentLaunchOf(undefined)).toBeUndefined();
    expect(agentLaunchOf({ name: 'jupyter-tutor' })).toBeUndefined();
  });
});

describe('the hook and the bridge', () => {
  const src = join(__dirname, '..', '..');
  const read = (file: string) => readFileSync(join(src, file), 'utf8');

  it('launches an agent’s runtime with it, and reuses only its deployment’s', () => {
    const hook = read('hooks/useAgentRuntimes.ts');
    expect(hook).toContain('...agentLaunch,');
    // Without a deployment (a Preview), a running runtime was not launched
    // for the agent: none is looked for.
    const lookup = hook.slice(
      hook.indexOf('if (agentLaunch && !deploymentUid) {'),
    );
    expect(lookup).toContain('setLookedForExisting(true);');
    expect(lookup.indexOf('return;')).toBeLessThan(
      lookup.indexOf('listRuntimes'),
    );
  });

  it('passes the store’s launch on to the request', () => {
    const store = read('stores/agentRuntimeStore.ts');
    expect(store).toContain('agentspec: runtimeOptions.agentspec');
    expect(store).toContain('agentspecUid: runtimeOptions.agentspecUid');
    expect(store).toContain('deploymentUid: runtimeOptions.deploymentUid');
  });

  it('gives the hook the agent of the payload', () => {
    const bridge = read('agents/plugins/agents/DatalayerAgentBridge.tsx');
    expect(bridge).toContain('agentLaunchOf(createPayload)');
    expect(bridge).toContain('...(agentLaunch ? { agentLaunch } : {})');
  });
});

describe('one runtime per visit to a deployment (13 November 2026)', () => {
  it('goes on with the runtime launched for the same deployment, never another’s, never an expired one', async () => {
    const { reusesAgentRuntime } = await import('../../hooks/useAgentRuntimes');
    const now = 1_794_588_000;
    const mine = {
      ingress: 'https://run1/jupyter/server/pool/01',
      deployment_uid: 'deployment-1',
      expired_at: String(now + 3600),
    };
    expect(reusesAgentRuntime(mine, 'deployment-1', now)).toBe(true);
    // Launched for another deployment: not given this one's secrets.
    expect(reusesAgentRuntime(mine, 'deployment-2', now)).toBe(false);
    // A bare runtime, launched for no agent.
    expect(
      reusesAgentRuntime(
        { ...mine, deployment_uid: null },
        'deployment-1',
        now,
      ),
    ).toBe(false);
    // About to expire, or without an address yet.
    expect(
      reusesAgentRuntime(
        { ...mine, expired_at: String(now + 30) },
        'deployment-1',
        now,
      ),
    ).toBe(false);
    expect(
      reusesAgentRuntime({ ...mine, ingress: '' }, 'deployment-1', now),
    ).toBe(false);
  });

  it('looks for it before launching, and never launches while another mount’s launch is in flight', () => {
    const hook = readFileSync(
      join(__dirname, '..', '..', 'hooks', 'useAgentRuntimes.ts'),
      'utf8',
    );
    expect(hook).toContain('if (agentLaunch && !deploymentUid) {');
    expect(hook).toContain(
      'return reusesAgentRuntime(rt, deploymentUid, nowSeconds);',
    );
    expect(hook).toMatch(
      /!runtime &&[\s\S]{0,400}!isLaunching &&[\s\S]{0,80}!hasAutoStarted\.current/,
    );
  });
});
