/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A public agent in the element, for a visitor without an account.
 *
 * `<datalayer-agent agent="…">` with no token names a public agent. The
 * element reads what it is without anybody's credentials, as the landing's
 * hosted page does for whoever is signed out:
 *
 * - **an agent at its address** (`accounting-stage`): ai-agents'
 *   `GET /agents/deployments/at/<slug>` without a token says what its page is
 *   drawn from — the Agentspec of the version it runs — whether somebody
 *   signed out may talk to it (`session.opens`), and where it runs now
 *   (`running`, `always_on_runtime.url`): its own runtime, which its owner
 *   keeps running. One that is not running is not reached, and nothing here
 *   starts it: ai-agents' sentence is said (*… is not running: only its
 *   owner starts it.*);
 * - **an example of this bundle deployed at the address of its name** (the
 *   landing's demos, `marketer-demo`, public agents of Datalayer's demo
 *   account, always on): drawn from the Agentspec this
 *   bundle carries — its UI, its title bar's items, its presentation, its
 *   starters, its frontend tools — never from the deployment's copy. The deployment says
 *   only what the platform decides: whether a visitor may talk to it, and
 *   where it runs. The runtime there
 *   runs the version it was deployed with, its own instructions with it, so
 *   the page may draw what that version does not set yet (a header's items
 *   stay empty, a drop-down's option is not read) until its next roll;
 * - **a decision**, named by its id (`01M…`): framed from Datalayer's run
 *   page, as before.
 *
 * The conversation then runs as the landing's signed-out one does: the chat
 * mints the visitor's token itself from ai-inference (`useVisitorToken`,
 * `POST /anonymous/token {agent}`), minted again before it runs out, and talks
 * to the agent's runtime with it — in every mode, inline or floating.
 *
 * What a visitor may not have is said in one sentence, before anything is
 * drawn (fail fast): a private address (ai-agents answers *No agent is
 * at this address*), one that acts through its owner's connections or
 * documents (ai-agents' own reason), one that is not running, an example
 * of the catalogue that is at no address. Each says the embed token is what
 * an embed of it takes.
 *
 * Pure but for the one request, given or `fetch`.
 *
 * @module agents/embed/visitorAgent
 */

import { DEFAULT_PLANE_URLS } from '@datalayer/core/lib/config/planes';
import type { AgentSpec } from '../../types/agentspecs';
import { getCatalogueAgent } from '../../specs/agentCatalogue';
import { parseAgentspec } from '../agents/agentspec';
import type { DatalayerVisitors } from '../agents/visitorToken';
import { runnable } from './embedConfig';

/** The key of an agent at its address, as a visitor's token names it. */
export const AT_PREFIX = 'at:';

/**
 * Datalayer's services for a visitor, where the element names none (`api`)
 * and the platform's configuration says none: ai-agents, where an address is
 * read, which says where its agent runs — the AI plane, as core's plane
 * table says it, never a literal of this bundle's own. Not Spacer's address,
 * which reads an agent with its embed token: the two live on different
 * planes (ai-agents and ai-inference on run1, Spacer on core1).
 */
export const DEFAULT_API: string = DEFAULT_PLANE_URLS.aiAgentsUrl;

/**
 * ai-inference, which mints a visitor's token, where the element names none
 * (`api`) and the platform's configuration says none: the AI plane, as core's
 * plane table says it.
 */
export const DEFAULT_INFERENCE: string = DEFAULT_PLANE_URLS.aiInferenceUrl;

/** An agent's id on Datalayer: a ULID. */
export const isAgentUid = (value: string): boolean =>
  /^[0-9A-HJKMNP-TV-Z]{26}$/.test(value);

/** An address, as ai-agents spells one. */
const SLUG = /^[a-z0-9][a-z0-9-]{0,62}$/;

/** What `app` with no token resolves to. */
export type VisitorAgent =
  /** A chat or a widget a visitor talks to on its own runtime, while it runs. */
  | { kind: 'visitors'; app: AgentSpec; visitors: DatalayerVisitors }
  /** A decision, framed from Datalayer's run page. */
  | { kind: 'decision'; app: string }
  /** Not run, and why, in a sentence. */
  | { kind: 'said'; text: string }
  /**
   * Nothing at the address: the person reads {@link MISSING_SENTENCE}, the
   * developer the detail, in the console.
   */
  | { kind: 'missing'; detail: string };

/** Said of a demo this bundle does not carry: it is not drawn from anybody else's copy. */
export const notBundledSentence = (app: string): string =>
  `“${app}” is not in this page's build, so it is not shown: its spec ships with the page, never from elsewhere.`;

/** What a person reads where no agent is at the address: no internal name, no prefix. */
export const MISSING_SENTENCE = 'No agent is at this address.';

/**
 * Where a visitor's conversation with `app` runs: `runtime`, the agent's own
 * runtime as ai-agents says it — its token from ai-inference, at `inference`
 * when it is named, else beside ai-agents (`api`).
 */
export function visitorsAt(
  api: string,
  app: string,
  runtime: string,
  inference?: string,
): DatalayerVisitors {
  const base = api.replace(/\/+$/, '');
  return {
    url: runtime.replace(/\/+$/, ''),
    app,
    inferenceUrl: (inference || base).replace(/\/+$/, ''),
  };
}

/** What an embed without a token is told it takes. */
export const TOKEN_HINT =
  'Embedded for a visitor it refuses, it takes its embed token (the "token" attribute).';

/** The sentence for an example of the catalogue that is at no address: signed out, only an agent that runs is talked to. */
export const notAtAddressSentence = (app: string): string =>
  `datalayer-agent: "${app}" is an example, at no address: without an account an agent is talked to at its address, while it runs. ${TOKEN_HINT}`;

/** The sentence for an agent a visitor may not talk to, in ai-agents' words. */
export const refusedSentence = (reason: string): string =>
  `datalayer-agent: ${reason.trim().replace(/\.?\s*Sign in to use it\.?$/, '.')} ${TOKEN_HINT}`;

/**
 * Read what `app` is for a visitor without an account: a decision to frame,
 * an address reached on its own runtime while it runs, or a sentence.
 *
 * @param api - Datalayer's services (ai-agents, and ai-inference unless
 *   `inference` names it): the `api` attribute; the AI plane unless given.
 * @param inference - ai-inference, which mints the visitor's token: `api`
 *   when that is given, else the AI plane.
 * @param agent - The `app` attribute: a decision's id, an example's id or an address.
 * @param fetcher - What asks ai-agents; `fetch` unless given.
 * @param catalogue - The examples; the bundle's catalogue unless given.
 */
export async function readVisitorAgent({
  api,
  inference,
  app,
  fetcher = fetch,
  catalogue = getCatalogueAgent,
  bundled = false,
}: {
  api?: string;
  inference?: string;
  app: string;
  fetcher?: typeof fetch;
  catalogue?: (ref: string) => AgentSpec | undefined;
  /**
   * It must be one of this bundle's (one of the landing's demos): one the
   * bundle does not carry is refused in a sentence, and nothing is asked.
   */
  bundled?: boolean;
}): Promise<VisitorAgent> {
  const agents = api || DEFAULT_API;
  const mints = inference || api || DEFAULT_INFERENCE;
  const named = app.trim();
  if (bundled && !catalogue(named)) {
    return { kind: 'said', text: notBundledSentence(named) };
  }
  if (isAgentUid(named)) {
    return { kind: 'decision', app: named };
  }
  const example = catalogue(named);
  if (example) {
    if (example.kind === 'decision') {
      return { kind: 'decision', app: named };
    }
    // An example is talked to signed out only where it is deployed: at an
    // address of the same name (the landing's marketer-demo and the like,
    // whose specs the catalogue carries): read it there.
    if (!SLUG.test(named)) {
      return { kind: 'said', text: notAtAddressSentence(named) };
    }
  }
  if (!SLUG.test(named)) {
    return {
      kind: 'said',
      text: `datalayer-agent: "${named}" is neither an agent's id, an example's, nor an address.`,
    };
  }
  let response: Response;
  try {
    response = await fetcher(
      `${agents.replace(/\/+$/, '')}/api/ai-agents/v1/agents/deployments/at/${encodeURIComponent(named)}`,
    );
  } catch (error) {
    return {
      kind: 'said',
      text: `datalayer-agent: Datalayer could not be reached to read "${named}" (${
        error instanceof Error ? error.message : String(error)
      }).`,
    };
  }
  const body = (await response.json().catch(() => ({}))) as Record<
    string,
    unknown
  >;
  if (!response.ok || body.success === false) {
    const reason = String(
      body.detail ?? body.message ?? `No agent is at "${named}".`,
    );
    // Nothing there: one sentence for the person, the detail for the developer.
    if (response.status === 404) {
      return {
        kind: 'missing',
        detail: example ? notAtAddressSentence(named) : refusedSentence(reason),
      };
    }
    return { kind: 'said', text: refusedSentence(reason) };
  }
  const session = (body.session ?? {}) as { opens?: unknown; reason?: unknown };
  if (!session.opens) {
    return {
      kind: 'said',
      text: refusedSentence(
        String(session.reason || `"${named}" is not run without an account.`),
      ),
    };
  }
  const runtime = runningRuntime(body);
  if ('said' in runtime) {
    return { kind: 'said', text: refusedSentence(runtime.said) };
  }
  const visitors = visitorsAt(
    agents,
    `${AT_PREFIX}${named}`,
    runtime.url,
    mints,
  );
  // An example of this bundle: its Agentspec is the bundle's, never the
  // deployment's copy. The deployment said where it runs, and nothing more.
  if (example) {
    return {
      kind: 'visitors',
      app: runnable({ app: example, problems: [] }),
      visitors,
    };
  }
  const deployment = (body.deployment ?? {}) as { agentspec_name?: unknown };
  const parsed = parseAgentspec(body.spec);
  if (parsed.app.kind === 'decision') {
    return { kind: 'decision', app: named };
  }
  const name =
    typeof deployment.agentspec_name === 'string' && deployment.agentspec_name
      ? deployment.agentspec_name
      : parsed.app.name;
  return {
    kind: 'visitors',
    app: runnable({ app: { ...parsed.app, name }, problems: parsed.problems }),
    visitors,
  };
}

/** Said where ai-agents lets a visitor talk and names no running runtime: nothing is started from here. */
export const NOT_RUNNING_SENTENCE =
  'It is not running: only its owner starts it.';

/**
 * Where somebody who is not its owner talks to an address, as ai-agents says
 * it: on its own runtime, while it runs (`running`,
 * `always_on_runtime.url`). An answer that does not say it runs, or names
 * no runtime, is not run — and nothing is launched in its place.
 */
export function runningRuntime(
  body: Record<string, unknown>,
): { url: string } | { said: string } {
  const alwaysOn = (body.always_on_runtime ?? {}) as { url?: unknown };
  const url = typeof alwaysOn.url === 'string' ? alwaysOn.url.trim() : '';
  if (body.running !== true || !url) {
    const session = (body.session ?? {}) as { reason?: unknown };
    return {
      said:
        typeof session.reason === 'string' && session.reason.trim()
          ? session.reason.trim()
          : NOT_RUNNING_SENTENCE,
    };
  }
  return { url };
}
