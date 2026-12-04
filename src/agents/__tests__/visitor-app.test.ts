/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A public agent in the element, for a visitor without an account:
 * a public address reached on its own runtime while it runs, with a visitor's
 * token for it; a decision framed; a private address, one that reaches its
 * owner's connections, one that is not running or an example at no address,
 * said in one sentence naming the embed token. Nothing is ever started.
 */

import { describe, expect, it, vi } from 'vitest';
import {
  CONTROL_PLANE_URL,
  RUNTIMES_PLANE_URL,
} from '@datalayer/core/lib/config/planes';
import { getCatalogueAgent } from '../../specs/agentCatalogue';
import { emptyAgentspec } from '../agents/agentspec';
import {
  AT_PREFIX,
  DEFAULT_API,
  DEFAULT_INFERENCE,
  MISSING_SENTENCE,
  TOKEN_HINT,
  NOT_RUNNING_SENTENCE,
  isAgentUid,
  notBundledSentence,
  readVisitorAgent,
  visitorsAt,
} from '../embed/visitorAgent';

const ULID = '01M4DF584YAF36ACJRTYG341E5';

/** The agent's own runtime, as ai-agents names it while it runs. */
const KEPT = 'https://run1.datalayer.run/jupyter/server/pool/kept-1';

function answer(status: number, body: unknown): typeof fetch {
  return vi.fn(
    async () =>
      new Response(JSON.stringify(body), {
        status,
        headers: { 'Content-Type': 'application/json' },
      }),
  ) as unknown as typeof fetch;
}

const calledWith = (fetcher: typeof fetch): string =>
  String(
    (fetcher as unknown as { mock: { calls: unknown[][] } }).mock.calls[0][0],
  );

/** ai-agents' answer for an address a visitor may talk to. */
function opened(
  spec: Record<string, unknown>,
  extra: Record<string, unknown> = {},
) {
  return {
    success: true,
    visitor: true,
    deployment: {
      uid: 'dep-1',
      agentspec_uid: ULID,
      agentspec_name: 'Research desk',
      slug: 'research',
    },
    spec,
    session: { opens: true, reason: '' },
    running: true,
    always_on_runtime: { url: `${KEPT}/`, agent_id: 'research' },
    ...extra,
  };
}

describe('a visitor’s agent', () => {
  it('asks the AI plane for ai-agents and for the visitor’s token, as core’s plane table says it, unless api names where', async () => {
    // core's table, never a literal of this bundle's own: the one it carried
    // said prod1, where no ai-inference answers, and a bare element could
    // not mint a visitor's token.
    expect(DEFAULT_API).toBe(RUNTIMES_PLANE_URL);
    expect(DEFAULT_INFERENCE).toBe(RUNTIMES_PLANE_URL);
    expect(DEFAULT_API).not.toBe(CONTROL_PLANE_URL);
    expect(visitorsAt(DEFAULT_API, 'at:research', `${KEPT}/`)).toEqual({
      url: KEPT,
      app: 'at:research',
      inferenceUrl: RUNTIMES_PLANE_URL,
    });
    const spec = { schema: 'agent/v1', id: 'research', kind: 'chat' };
    // `api` names both; `inference` names the minting alone.
    const ownFetcher = answer(200, opened(spec));
    const own = await readVisitorAgent({
      app: 'research',
      api: 'https://own.example/',
      fetcher: ownFetcher,
      catalogue: () => undefined,
    });
    expect(calledWith(ownFetcher)).toBe(
      'https://own.example/api/ai-agents/v1/agents/deployments/at/research',
    );
    expect(own.kind === 'visitors' && own.visitors).toEqual({
      url: KEPT,
      app: 'at:research',
      inferenceUrl: 'https://own.example',
    });
    const minted = await readVisitorAgent({
      app: 'research',
      inference: 'https://mint.example/',
      fetcher: answer(200, opened(spec)),
      catalogue: () => undefined,
    });
    expect(minted.kind === 'visitors' && minted.visitors).toEqual({
      url: KEPT,
      app: 'at:research',
      inferenceUrl: 'https://mint.example',
    });
  });

  it('never talks to an example of the catalogue that is at no address: nothing is kept warm for visitors', async () => {
    // web-research was kept warm on a runtime visitors shared: it is an
    // example like any other now, talked to signed out only where it is deployed.
    const fetcher = answer(404, { detail: 'No agent is at this address.' });
    const read = await readVisitorAgent({ app: 'web-research', fetcher });
    expect(calledWith(fetcher)).toBe(
      `${DEFAULT_API}/api/ai-agents/v1/agents/deployments/at/web-research`,
    );
    expect(read.kind).toBe('missing');
  });

  it('runs an example at the address of its name, on that address’s own runtime, drawn from the bundle’s Agentspec, never the deployment’s copy (the landing’s marketer-demo)', async () => {
    // The deployment's copy: an older version, without the title bar's items.
    const deployed = {
      schema: 'agent/v1',
      id: 'marketer-demo',
      version: '0.0.3',
      name: 'Marketer (deployed copy)',
      kind: 'chat',
      extends: 'marketer',
      ui: [{ plugin: 'chat' }],
      presentation: 'The deployed words.',
    };
    const bundled = emptyAgentspec('chat');
    bundled.id = 'marketer-demo';
    bundled.name = 'Marketer';
    bundled.version = '0.0.5';
    bundled.agent = 'marketer:0.0.1';
    bundled.ui = [{ plugin: 'chat' }, { plugin: 'social-header' }];
    bundled.presentation = 'The bundled words.';
    const fetcher = answer(200, opened(deployed));
    const read = await readVisitorAgent({
      app: 'marketer-demo',
      fetcher,
      catalogue: id => (id === 'marketer-demo' ? bundled : undefined),
    });
    // Asked only where it runs and whether a visitor may talk to it.
    expect(calledWith(fetcher)).toBe(
      `${DEFAULT_API}/api/ai-agents/v1/agents/deployments/at/marketer-demo`,
    );
    expect(read.kind).toBe('visitors');
    if (read.kind !== 'visitors') return;
    expect(read.visitors.app).toBe('at:marketer-demo');
    expect(read.visitors.url).toBe(KEPT);
    expect(read.app.version).toBe('0.0.5');
    expect(read.app.name).toBe('Marketer');
    expect(read.app.presentation).toBe('The bundled words.');
    expect(read.app.ui.map(choice => choice.plugin)).toContain('social-header');
  });

  it('draws each demo of the landing from this bundle’s catalogue, whatever its deployment says', async () => {
    const demos = [
      'marketer-demo',
      'shopper-demo',
      'accountant-demo',
      'traveller-demo',
      'terra-demo',
      'clouder-demo',
      'data-analyst-demo',
      'functional-analyst-demo',
    ];
    for (const id of demos) {
      const bundled = getCatalogueAgent(id);
      expect(bundled, `${id} is not in the bundle`).toBeDefined();
      const read = await readVisitorAgent({
        app: id,
        fetcher: answer(
          200,
          opened({
            schema: 'agent/v1',
            id,
            name: 'Old',
            kind: 'chat',
            ui: [],
          }),
        ),
      });
      expect(read.kind, id).toBe('visitors');
      if (read.kind !== 'visitors') continue;
      expect(read.app.version, id).toBe(bundled!.version);
      expect(read.app.ui, id).toEqual(bundled!.ui);
    }
  });

  it('refuses a demo this bundle does not carry, asking nothing (fail fast)', async () => {
    const fetcher = vi.fn();
    const read = await readVisitorAgent({
      app: 'demo-gone',
      bundled: true,
      fetcher: fetcher as unknown as typeof fetch,
    });
    expect(read).toEqual({
      kind: 'said',
      text: notBundledSentence('demo-gone'),
    });
    expect(fetcher).not.toHaveBeenCalled();
  });

  it('still refuses a bundled example its deployment does not open to visitors', async () => {
    const closed = await readVisitorAgent({
      app: 'marketer-demo',
      fetcher: answer(200, {
        success: true,
        running: true,
        always_on_runtime: { url: KEPT },
        session: {
          opens: false,
          reason: 'It acts through its owner’s connections.',
        },
        spec: {},
      }),
    });
    expect(closed.kind).toBe('said');
  });

  it('finds nothing for an example when no address of its name is deployed, saying so to the developer', async () => {
    const read = await readVisitorAgent({
      app: 'accounting',
      fetcher: answer(404, {
        success: false,
        detail: 'No agent is at "accounting".',
      }),
      catalogue: id =>
        id === 'accounting' ? emptyAgentspec('chat') : undefined,
    });
    expect(read.kind).toBe('missing');
    if (read.kind !== 'missing') return;
    // The detail is the developer's, in the console; the person reads MISSING_SENTENCE.
    expect(read.detail).toContain('"accounting" is an example, at no address');
    expect(read.detail).toContain(TOKEN_HINT);
    expect(MISSING_SENTENCE).toBe('No agent is at this address.');
  });

  it('frames a decision, named by its id or as an example', async () => {
    expect(isAgentUid(ULID)).toBe(true);
    expect(isAgentUid('01M')).toBe(false);
    expect(await readVisitorAgent({ app: ULID })).toEqual({
      kind: 'decision',
      app: ULID,
    });
    const decision = emptyAgentspec('decision');
    decision.id = 'pick-a-laptop';
    expect(
      await readVisitorAgent({
        app: 'pick-a-laptop',
        catalogue: id => (id === 'pick-a-laptop' ? decision : undefined),
      }),
    ).toEqual({ kind: 'decision', app: 'pick-a-laptop' });
  });

  it('reads an address from ai-agents without a token, and talks to it on its own runtime as at:<slug>', async () => {
    const spec = {
      schema: 'agent/v1',
      id: 'research',
      name: 'Research',
      kind: 'chat',
      extends: 'research-agent',
    };
    const fetcher = answer(200, opened(spec));
    const read = await readVisitorAgent({
      api: 'https://run1.datalayer.run/',
      app: 'research',
      fetcher,
      catalogue: () => undefined,
    });
    expect(calledWith(fetcher)).toBe(
      'https://run1.datalayer.run/api/ai-agents/v1/agents/deployments/at/research',
    );
    // No credentials: a visitor nobody knows. One read, and nothing else asked.
    const calls = (fetcher as unknown as { mock: { calls: unknown[][] } }).mock
      .calls;
    expect(calls).toHaveLength(1);
    expect(calls[0][1]).toBeUndefined();
    expect(read.kind).toBe('visitors');
    if (read.kind !== 'visitors') return;
    // The deployment's name, as the hosted page shows it.
    expect(read.app.name).toBe('Research desk');
    expect(read.app.extends).toBe('research-agent');
    expect(read.visitors).toEqual({
      url: KEPT,
      app: `${AT_PREFIX}research`,
      inferenceUrl: 'https://run1.datalayer.run',
    });
    // Never a host of its own making: only where ai-agents says it runs.
    expect(read.visitors.url).not.toContain('anonymous-shared');
  });

  it('does not reach, and never starts, a public address that is not running: ai-agents’ sentence is said', async () => {
    const spec = { schema: 'agent/v1', id: 'r', kind: 'chat', agent: 'a' };
    const fetcher = answer(
      200,
      opened(spec, {
        running: false,
        always_on_runtime: undefined,
        session: {
          opens: false,
          reason: 'Research desk is not running: only its owner starts it.',
        },
      }),
    );
    const stopped = await readVisitorAgent({
      app: 'research',
      fetcher,
      catalogue: () => undefined,
    });
    expect(stopped).toEqual({
      kind: 'said',
      text: `datalayer-agent: Research desk is not running: only its owner starts it. ${TOKEN_HINT}`,
    });
    // The one read of its address: no launch, no other host asked.
    expect(
      (fetcher as unknown as { mock: { calls: unknown[][] } }).mock.calls,
    ).toHaveLength(1);
  });

  it('does not run an address whose answer names no running runtime, whatever else it says (fail closed)', async () => {
    const spec = { schema: 'agent/v1', id: 'r', kind: 'chat', agent: 'a' };
    // Said to open, and no runtime named.
    const none = await readVisitorAgent({
      app: 'research',
      fetcher: answer(200, opened(spec, { always_on_runtime: undefined })),
      catalogue: () => undefined,
    });
    expect(none).toEqual({
      kind: 'said',
      text: `datalayer-agent: ${NOT_RUNNING_SENTENCE} ${TOKEN_HINT}`,
    });
    // A runtime named, and not said to run (an answer from before this rule).
    const unsaid = opened(spec) as Record<string, unknown>;
    delete unsaid.running;
    const silent = await readVisitorAgent({
      app: 'research',
      fetcher: answer(200, unsaid),
      catalogue: () => undefined,
    });
    expect(silent.kind).toBe('said');
  });

  it('says, in ai-agents’ words, an address a visitor may not talk to, and the token it takes', async () => {
    const read = await readVisitorAgent({
      app: 'accounting-stage',
      fetcher: answer(
        200,
        opened(
          {
            schema: 'agent/v1',
            id: 'accounting',
            kind: 'chat',
            extends: 'a',
          },
          {
            session: {
              opens: false,
              reason:
                "Without an account it is not run: it acts through its owner's connections, which only somebody signed in may use through it. Sign in to use it.",
            },
          },
        ),
      ),
      catalogue: () => undefined,
    });
    expect(read).toEqual({
      kind: 'said',
      text: `datalayer-agent: Without an account it is not run: it acts through its owner's connections, which only somebody signed in may use through it. ${TOKEN_HINT}`,
    });
  });

  it('finds nothing at a private address as ai-agents refuses it, the token named to the developer (fail fast)', async () => {
    const read = await readVisitorAgent({
      app: 'private-desk',
      fetcher: answer(404, { detail: 'No agent is at this address.' }),
      catalogue: () => undefined,
    });
    expect(read).toEqual({
      kind: 'missing',
      detail: `datalayer-agent: No agent is at this address. ${TOKEN_HINT}`,
    });
  });

  it('frames a decision at its address, and refuses what is no id, example or address', async () => {
    const framed = await readVisitorAgent({
      app: 'laptops',
      fetcher: answer(
        200,
        opened({ schema: 'agent/v1', id: 'laptops', kind: 'decision' }),
      ),
      catalogue: () => undefined,
    });
    expect(framed).toEqual({ kind: 'decision', app: 'laptops' });
    const nothing = await readVisitorAgent({
      app: 'Not An Address!',
      fetcher: answer(200, {}),
      catalogue: () => undefined,
    });
    expect(nothing.kind).toBe('said');
    if (nothing.kind !== 'said') return;
    expect(nothing.text).toContain('is neither an agent');
  });

  it('says when Datalayer cannot be reached', async () => {
    const read = await readVisitorAgent({
      app: 'research',
      fetcher: vi.fn(async () => {
        throw new Error('Failed to fetch');
      }) as unknown as typeof fetch,
      catalogue: () => undefined,
    });
    expect(read).toEqual({
      kind: 'said',
      text: 'datalayer-agent: Datalayer could not be reached to read "research" (Failed to fetch).',
    });
  });
});
