/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * What the suite can reach, probed once before any browser opens: the landing, the embed bundle it serves, the anonymous shared runtime and
 * each address. The answers go to the workers through the environment, so
 * that a mount nothing serves skips at collection, with a sentence, and
 * opens no browser.
 *
 * @module e2e/global-setup
 */

import { HOST_PAGE_PORT } from './playwright.config';

/** What the workers read: `E2E_PROBE_<name>` is a sentence when not reachable, `''` when it is. */
export const PROBES = {
  landing: 'E2E_PROBE_LANDING',
  bundle: 'E2E_PROBE_BUNDLE',
  hostPage: 'E2E_PROBE_HOST_PAGE',
  visitors: 'E2E_PROBE_VISITORS',
  address: 'E2E_PROBE_ADDRESS',
  refused: 'E2E_PROBE_REFUSED',
} as const;

export const landingUrl = (): string =>
  (process.env.E2E_LANDING_URL || 'http://localhost:3063').replace(/\/+$/, '');
/**
 * Where the element's bundle is served: the landing's `/embed/` unless
 * `E2E_EMBED_URL` names another — a released `dist-embed` served on an
 * origin of its own, with `Access-Control-Allow-Origin`, as a CDN serves it.
 */
export const embedUrl = (): string =>
  (process.env.E2E_EMBED_URL || `${landingUrl()}/embed`).replace(/\/+$/, '');
export const apiUrl = (): string =>
  (process.env.E2E_DATALAYER_API || 'https://run1.datalayer.run').replace(
    /\/+$/,
    '',
  );
export const exampleId = (): string =>
  process.env.E2E_EXAMPLE || 'web-research';
export const address = (): string => process.env.E2E_ADDRESS || '';
export const refusedAddress = (): string =>
  process.env.E2E_REFUSED_ADDRESS || 'demo-accounting';
export const hostPageUrl = (): string =>
  process.env.E2E_HOST_PAGE || `http://127.0.0.1:${HOST_PAGE_PORT}/index.html`;

async function reach(
  url: string,
  init: RequestInit = {},
): Promise<
  { status: number; body: Record<string, unknown> } | { error: string }
> {
  try {
    const response = await fetch(url, {
      ...init,
      signal: AbortSignal.timeout(10_000),
    });
    let body: Record<string, unknown> = {};
    try {
      const read = (await response.json()) as unknown;
      body =
        read && typeof read === 'object'
          ? (read as Record<string, unknown>)
          : {};
    } catch {
      // Not JSON: the status says it.
    }
    return { status: response.status, body };
  } catch (error) {
    return { error: error instanceof Error ? error.message : String(error) };
  }
}

/** Whether somebody signed out may talk to the agent at `slug`, or why not. */
async function opens(
  slug: string,
): Promise<{ opens: boolean; reason: string }> {
  const read = await reach(
    `${apiUrl()}/api/ai-agents/v1/agentspecs/deployments/at/${encodeURIComponent(slug)}`,
  );
  if ('error' in read) {
    return {
      opens: false,
      reason: `ai-agents at ${apiUrl()} is not reachable (${read.error}).`,
    };
  }
  if (read.status !== 200) {
    return {
      opens: false,
      reason: String(
        read.body.detail ?? `ai-agents answered ${read.status} for ${slug}.`,
      ),
    };
  }
  const session = (read.body.session ?? {}) as {
    opens?: boolean;
    reason?: string;
  };
  return {
    opens: Boolean(session.opens),
    reason: String(session.reason ?? ''),
  };
}

export default async function globalSetup(): Promise<void> {
  const set = (name: string, sentence: string) => {
    process.env[name] = sentence;
  };

  const landing = await reach(`${landingUrl()}/`);
  set(
    PROBES.landing,
    'error' in landing
      ? `The landing's dev server at ${landingUrl()} is not running (${landing.error}).`
      : landing.status >= 500
        ? `The landing at ${landingUrl()} answered ${landing.status}.`
        : '',
  );

  // The element needs the rebuilt bundle: the loader and the module beside
  // it, each answered with `Access-Control-Allow-Origin` — the host page is
  // another origin, and the loader `import()`s the module with CORS. The
  // landing's dev server falls back to public/embed, the loader alone.
  const cors = { headers: { Origin: 'http://127.0.0.1:' + HOST_PAGE_PORT } };
  const loaderUrl = `${embedUrl()}/datalayer-agent.js`;
  const moduleUrl = `${embedUrl()}/datalayer-agent-main.js`;
  const loader = await reach(loaderUrl);
  let module: Response | { error: string };
  try {
    module = await fetch(moduleUrl, {
      method: 'HEAD',
      ...cors,
      signal: AbortSignal.timeout(10_000),
    });
  } catch (error) {
    module = { error: error instanceof Error ? error.message : String(error) };
  }
  set(
    PROBES.bundle,
    'error' in loader || loader.status !== 200
      ? `${loaderUrl} is not served.`
      : 'error' in module || module.status !== 200
        ? `${embedUrl()}/ serves no datalayer-agent-main.js: it needs the dist-embed of an agent-runtimes release (the landing's dev server falls back to public/embed, the loader alone).`
        : !module.headers.get('access-control-allow-origin')
          ? `${moduleUrl} is served without Access-Control-Allow-Origin, so a host page on another origin cannot import it.`
          : '',
  );

  const host = await reach(hostPageUrl());
  set(
    PROBES.hostPage,
    'error' in host || host.status !== 200
      ? `The host page at ${hostPageUrl()} is not served.`
      : '',
  );

  // The anonymous shared runtime answers a visitor's token only: anything it says
  // but a network error, or nothing at this path, means it is there.
  const runtime = await reach(
    `${apiUrl()}/api/anonymous-shared/v1/runtime/api/v1/agentspecs/agents/${encodeURIComponent(exampleId())}/ag-ui/`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: '{}',
    },
  );
  set(
    PROBES.visitors,
    'error' in runtime
      ? `The anonymous shared runtime at ${apiUrl()} is not reachable (${runtime.error}).`
      : runtime.status === 404
        ? `The anonymous shared runtime at ${apiUrl()}/api/anonymous-shared/v1/runtime is not deployed, or keeps no ${exampleId()}.`
        : '',
  );

  if (address()) {
    const open = await opens(address());
    set(
      PROBES.address,
      open.opens ? '' : `${address()} is not open to a visitor: ${open.reason}`,
    );
  } else {
    set(
      PROBES.address,
      'No address open to visitors is named (E2E_ADDRESS): the hosted mount answers nobody signed out.',
    );
  }

  const refused = await opens(refusedAddress());
  set(
    PROBES.refused,
    refused.opens
      ? `${refusedAddress()} opens to visitors, so no refusal is shown there: name one that refuses (E2E_REFUSED_ADDRESS).`
      : refused.reason.startsWith('ai-agents')
        ? refused.reason
        : '',
  );
}
