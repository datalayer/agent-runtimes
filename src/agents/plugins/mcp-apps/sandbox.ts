/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Where the host's sandbox proxy page is served: the one thing a host
 * configures to draw MCP Apps.
 *
 * An app's page is untrusted markup of an MCP server. The MCP Apps
 * specification has a web host draw it in two frames: an outer one, the
 * sandbox proxy, served from an origin that is not the host's, and inside it
 * the page itself. The proxy's origin is what keeps the page away from the
 * host's cookies, storage and DOM, so there is no default: a host that has
 * not said where its proxy is draws no app, and says so.
 *
 * @module agents/plugins/mcp-apps/sandbox
 */

let configured: string | undefined;

/** Said where an app would be drawn and the host named no sandbox. */
export const NO_SANDBOX =
  'This page draws no MCP App: it was not told where its sandbox is served.';

/**
 * Tell the host where its sandbox proxy page is served, once, at start-up:
 * `configureMcpAppsSandbox('https://apps.datalayer.run/sandbox.html')`.
 *
 * Refused at once when the address is no absolute `http(s)` URL, or when it
 * is on the page's own origin, where the proxy would protect nothing.
 *
 * @returns What undoes it.
 */
export function configureMcpAppsSandbox(sandboxUrl: string): () => void {
  let parsed: URL;
  try {
    parsed = new URL(sandboxUrl);
  } catch {
    throw new Error(`The MCP Apps sandbox address is not a URL: ${sandboxUrl}`);
  }
  if (parsed.protocol !== 'https:' && parsed.protocol !== 'http:') {
    throw new Error(
      `The MCP Apps sandbox address is not http(s): ${sandboxUrl}`,
    );
  }
  if (
    typeof window !== 'undefined' &&
    window.location?.origin === parsed.origin
  ) {
    throw new Error(
      `The MCP Apps sandbox is served from the page's own origin (${parsed.origin}): it must be another.`,
    );
  }
  const previous = configured;
  configured = parsed.href;
  return () => {
    configured = previous;
  };
}

/** The sandbox proxy's address, or an error that says none was configured. */
export function mcpAppsSandboxUrl(): string {
  if (!configured) {
    throw new Error(NO_SANDBOX);
  }
  return configured;
}

/** Whether the host said where its sandbox is. */
export function mcpAppsSandboxConfigured(): boolean {
  return Boolean(configured);
}

/** How long a frame waits for its sandbox proxy, then for its app, before the tool's result is drawn instead. */
export const SANDBOX_READY_TIMEOUT_MS = 10_000;
export const APP_INITIALIZED_TIMEOUT_MS = 10_000;

/** What is said under the tool's result when the sandbox did not answer in time. */
export const SANDBOX_NOT_READY =
  'The app could not be shown: the sandbox it is drawn in did not answer.';

/** What is said under the tool's result when the app did not start in time. */
export const APP_NOT_STARTED =
  'The app could not be shown: it did not start in its frame.';

/**
 * `waited`, or a refusal that says `why` when it has not come in `ms`: a
 * sandbox that is not served, or an app whose script never starts, leaves the
 * tool's result drawn instead of an empty frame.
 */
export function within<T>(
  waited: Promise<T>,
  ms: number,
  why: string,
): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error(why)), ms);
    waited.then(
      value => {
        clearTimeout(timer);
        resolve(value);
      },
      error => {
        clearTimeout(timer);
        reject(error);
      },
    );
  });
}
