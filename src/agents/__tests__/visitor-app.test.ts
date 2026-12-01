/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A public agent in the element, for a visitor without an account:
 * an example kept warm or an address open to visitors
 * run on the Anonymous Shared Runtime with a visitor's token for it; a decision
 * framed; a private address, one that reaches its owner's connections, or
 * an example not kept, said in one sentence naming the embed token.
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
  ANONYMOUS_SHARED_PATH,
  ANONYMOUS_SHARED_EXAMPLES,
  isAgentUid,
  notBundledSentence,
  readVisitorAgent,
  visitorsAt,
} from '../embed/visitorAgent';

const ULID = '01M4DF584YAF36ACJRTYG341E5';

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
      app_uid: ULID,
      app_name: 'Research desk',
      slug: 'research',
    },
    spec,
    session: { opens: true, reason: '' },
    runs_code: false,
    ...extra,
  };
}

describe('a visitor’s agent', () => {
  it('asks the AI plane for ai-agents and for the visitor’s token, as core’s plane table says it, unless api names where', async () => {
    // core's table, never a literal of this bundle's own: the one it carried
    // said prod1, where no ai-inference answers, and a bare element could
    // not mint a visitor's token (28 October 2026).
    expect(DEFAULT_API).toBe(RUNTIMES_PLANE_URL);
    expect(DEFAULT_INFERENCE).toBe(RUNTIMES_PLANE_URL);
    expect(DEFAULT_API).not.toBe(CONTROL_PLANE_URL);
    expect(visitorsAt(DEFAULT_API, 'web-research')).toEqual({
      url: `${RUNTIMES_PLANE_URL}${ANONYMOUS_SHARED_PATH}`,
      app: 'web-research',
      inferenceUrl: RUNTIMES_PLANE_URL,
    });
    // `api` names both; `inference` names the minting alone.
    const own = await readVisitorAgent({
      app: 'web-research',
      api: 'https://own.example/',
    });
    expect(own.kind === 'visitors' && own.visitors).toEqual({
      url: 'https://own.example/api/anonymous-shared/v1/runtime',
      app: 'web-research',
      inferenceUrl: 'https://own.example',
    });
    const minted = await readVisitorAgent({
      app: 'web-research',
      inference: 'https://mint.example/',
    });
    expect(minted.kind === 'visitors' && minted.visitors).toEqual({
      url: `${DEFAULT_API}${ANONYMOUS_SHARED_PATH}`,
      app: 'web-research',
      inferenceUrl: 'https://mint.example',
    });
  });

  it('runs an example the Anonymous Shared Runtime keeps warm, with a token for its id', async () => {
    const read = await readVisitorAgent({ app: 'web-research' });
    expect(read.kind).toBe('visitors');
    if (read.kind !== 'visitors') return;
    expect(read.app.id).toBe('web-research');
    expect(read.app.agent).toBeTruthy();
    expect(read.visitors).toEqual({
      url: `${DEFAULT_API}${ANONYMOUS_SHARED_PATH}`,
      app: 'web-research',
      inferenceUrl: DEFAULT_API,
    });
  });

  it('runs an example the Anonymous Shared Runtime does not keep at the address of its name, drawn from the bundle’s Agentspec, never the deployment’s copy (the landing’s marketer-anonymous-shared)', async () => {
    // The deployment's copy: an older version, without the title bar's items.
    const deployed = {
      schema: 'agent.app/v1',
      id: 'marketer-anonymous-shared',
      version: '0.0.3',
      name: 'Marketer (deployed copy)',
      kind: 'chat',
      agent: 'marketer',
      ui: [{ plugin: 'chat' }],
      presentation: 'The deployed words.',
    };
    const bundled = emptyAgentspec('chat');
    bundled.id = 'marketer-anonymous-shared';
    bundled.name = 'Marketer';
    bundled.version = '0.0.5';
    bundled.agent = 'marketer:0.0.1';
    bundled.ui = [{ plugin: 'chat' }, { plugin: 'social-header' }];
    bundled.presentation = 'The bundled words.';
    const fetcher = answer(200, opened(deployed));
    const read = await readVisitorAgent({
      app: 'marketer-anonymous-shared',
      fetcher,
      catalogue: id =>
        id === 'marketer-anonymous-shared' ? bundled : undefined,
    });
    // Asked only where it runs and whether a visitor may talk to it.
    expect(calledWith(fetcher)).toBe(
      `${DEFAULT_API}/api/ai-agents/v1/agentspecs/deployments/at/marketer-anonymous-shared`,
    );
    expect(read.kind).toBe('visitors');
    if (read.kind !== 'visitors') return;
    expect(read.visitors.app).toBe('at:marketer-anonymous-shared');
    expect(read.app.version).toBe('0.0.5');
    expect(read.app.name).toBe('Marketer');
    expect(read.app.presentation).toBe('The bundled words.');
    expect(read.app.ui.map(choice => choice.plugin)).toContain('social-header');
  });

  it('draws each anonymous shared agent of the landing from this bundle’s catalogue, whatever its deployment says', async () => {
    const demos = [
      'marketer-anonymous-shared',
      'shopper-anonymous-shared',
      'accountant-anonymous-shared',
      'traveller-anonymous-shared',
      'terra-anonymous-shared',
      'aws-steward-anonymous-shared',
      'data-analyst-anonymous-shared',
      'functional-analyst-anonymous-shared',
    ];
    for (const id of demos) {
      const bundled = getCatalogueAgent(id);
      expect(bundled, `${id} is not in the bundle`).toBeDefined();
      const read = await readVisitorAgent({
        app: id,
        fetcher: answer(
          200,
          opened({
            schema: 'agent.app/v1',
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

  it('still refuses a bundled example its deployment does not open to visitors, or runs elsewhere', async () => {
    const closed = await readVisitorAgent({
      app: 'marketer-anonymous-shared',
      fetcher: answer(200, {
        success: true,
        runs_code: false,
        session: {
          opens: false,
          reason: 'It acts through its owner’s connections.',
        },
        spec: {},
      }),
    });
    expect(closed.kind).toBe('said');
    const kept = await readVisitorAgent({
      app: 'marketer-anonymous-shared',
      fetcher: answer(200, {
        success: true,
        runs_code: true,
        always_on_runtime: { url: 'https://run1.example/kept/demo' },
        session: { opens: true },
        spec: {},
      }),
    });
    expect(kept.kind).toBe('visitors');
    if (kept.kind !== 'visitors') return;
    expect(kept.visitors.url).toBe('https://run1.example/kept/demo');
    expect(kept.app.id).toBe('marketer-anonymous-shared');
  });

  it('finds nothing for an example the Anonymous Shared Runtime does not keep when no address of its name is deployed, naming the ones it keeps to the developer', async () => {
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
    expect(read.detail).toContain(
      '"accounting" is an example Datalayer does not keep ready for visitors',
    );
    for (const kept of ANONYMOUS_SHARED_EXAMPLES) {
      expect(read.detail).toContain(kept);
    }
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

  it('reads an address from ai-agents without a token, and runs it on the Anonymous Shared Runtime as at:<slug>', async () => {
    const spec = {
      schema: 'agent.app/v1',
      id: 'research',
      name: 'Research',
      kind: 'chat',
      agent: 'research-agent',
    };
    const fetcher = answer(200, opened(spec));
    const read = await readVisitorAgent({
      api: 'https://run1.datalayer.run/',
      app: 'research',
      fetcher,
      catalogue: () => undefined,
    });
    expect(calledWith(fetcher)).toBe(
      'https://run1.datalayer.run/api/ai-agents/v1/agentspecs/deployments/at/research',
    );
    // No credentials: a visitor nobody knows.
    const init = (fetcher as unknown as { mock: { calls: unknown[][] } }).mock
      .calls[0][1];
    expect(init).toBeUndefined();
    expect(read.kind).toBe('visitors');
    if (read.kind !== 'visitors') return;
    // The deployment's name, as the hosted page shows it.
    expect(read.app.name).toBe('Research desk');
    expect(read.app.agent).toBe('research-agent');
    expect(read.visitors).toEqual(
      visitorsAt('https://run1.datalayer.run', `${AT_PREFIX}research`),
    );
    expect(read.visitors.app).toBe('at:research');
  });

  it('runs an address with code of its own on its always-on runtime, never the visitors’', async () => {
    const spec = {
      schema: 'agent.app/v1',
      id: 'research',
      name: 'Research',
      kind: 'chat',
      agent: 'research-agent',
    };
    const read = await readVisitorAgent({
      api: 'https://run1.datalayer.run/',
      app: 'research',
      fetcher: answer(
        200,
        opened(spec, {
          runs_code: true,
          always_on_runtime: {
            url: 'https://run1.datalayer.run/jupyter/server/pool/kept-1/',
          },
        }),
      ),
      catalogue: () => undefined,
    });
    expect(read.kind).toBe('visitors');
    if (read.kind !== 'visitors') return;
    expect(read.visitors).toEqual({
      url: 'https://run1.datalayer.run/jupyter/server/pool/kept-1',
      app: 'at:research',
      inferenceUrl: 'https://run1.datalayer.run',
    });
    expect(read.visitors.url).not.toContain(ANONYMOUS_SHARED_PATH);
  });

  it('does not run an address with code and no runtime, or one that does not say (fail fast)', async () => {
    const spec = { schema: 'agent.app/v1', id: 'r', kind: 'chat', agent: 'a' };
    const none = await readVisitorAgent({
      app: 'research',
      fetcher: answer(200, opened(spec, { runs_code: true })),
      catalogue: () => undefined,
    });
    expect(none.kind).toBe('said');
    if (none.kind !== 'said') return;
    expect(none.text).toContain('none is running now');
    const unsaid = opened(spec) as Record<string, unknown>;
    delete unsaid.runs_code;
    const silent = await readVisitorAgent({
      app: 'research',
      fetcher: answer(200, unsaid),
      catalogue: () => undefined,
    });
    expect(silent.kind).toBe('said');
    if (silent.kind !== 'said') return;
    expect(silent.text).toContain('code of its own');
  });

  it('says, in ai-agents’ words, an address a visitor may not talk to, and the token it takes', async () => {
    const read = await readVisitorAgent({
      app: 'accounting-stage',
      fetcher: answer(
        200,
        opened(
          {
            schema: 'agent.app/v1',
            id: 'accounting',
            kind: 'chat',
            agent: 'a',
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
        opened({ schema: 'agent.app/v1', id: 'laptops', kind: 'decision' }),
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
