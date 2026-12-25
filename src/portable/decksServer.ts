/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A decks server on a person's machine, started and stopped by a host as a
 * managed process beside its local runtime: the pure part the VS Code
 * extension host and Datalayer Desktop's main process share, imported as
 * `@datalayer/agent-runtimes/lib/portable/decksServer`.
 *
 * `datalayer decks server` (the `decks` script of `datalayer_decks`) serves
 * the decks API and its interface from one loopback origin, and at `/mcp` of
 * that origin a reactor MCP server whose file tools (`list_files`,
 * `read_file`, `write_file`) work in the folder the command runs in. It
 * names that server in `GET /config` (`mcp_server`), where the page's agent
 * reads it; the deck's own editing tools reach the agent as the page's
 * frontend tools. The MCP server answers a request whose `Host` is a
 * loopback name and whose `Origin`, when sent, is that same host: so a host
 * shows the decks page **from the server's own origin** (an iframe, a
 * window, a webview pointing at `http://127.0.0.1:<port>`), never through a
 * proxy of another origin.
 *
 * - **Finding `decks`.** Never bundled: found where the person installed it
 *   (a path the host's settings name, else `PATH`, then `uv tool`'s and
 *   `pipx`'s bins — `candidateCommandPaths`, the search `agent` is found
 *   by), its version read from `decks about`, at least
 *   {@link DECKS_MIN_VERSION}, refused in a sentence naming the install
 *   line otherwise.
 * - **Running it.** Without a shell ({@link decksInvocation}): a deck's
 *   title is an argument, never a command line.
 * - **Starting it.** `decks server --host 127.0.0.1 --port <port> --no-open`
 *   in the folder, on a port the host picked free (the command prints the
 *   port it was given, so it is not asked to pick one), the trimmed
 *   environment of the person's shell plus where decks are kept and where
 *   the page's model is reached, nothing else (no token: the page signs in
 *   itself). Ready once `GET /config` answers and names its MCP server.
 *
 * Pure: no host API, no child process, no file system, no network.
 *
 * @module portable/decksServer
 */

import {
  type AgentFound,
  candidateCommandPaths,
  compareVersions,
  type DetectHost,
  loopbackSourcesOf,
  TRIMMED_VARIABLES,
  versionOf,
} from './localRuntime';

/** The first `datalayer_decks` whose `server` carries the MCP server at `/mcp` and names it in `/config`. */
export const DECKS_MIN_VERSION = '1.0.30';

/** The executable `datalayer_decks` installs. */
export const DECKS_COMMAND = 'decks';

/** The names `uv tool` and `pipx` keep `datalayer_decks` under. */
export const DECKS_PACKAGES: readonly string[] = [
  'datalayer-decks',
  'datalayer_decks',
];

/** The one line that installs `decks`. */
export const DECKS_INSTALL_LINE = 'uv tool install datalayer_decks';

/** What prints the version: `decks about` (`☰ 🃏 Datalayer Decks 1.0.30`). */
export const DECKS_VERSION_ARGUMENTS: readonly string[] = ['about'];

/** How long a decks server has to answer `/config`: it starts Jupyter for its agent's sandbox first. */
export const DECKS_START_TIMEOUT_MS = 120_000;

/** The variables a decks server is given beyond the trimmed shell: where decks are kept, where the page's model is reached. */
export const DECKS_VARIABLES: readonly string[] = [
  'DATALAYER_DECKS_DIR',
  'DATALAYER_AI_INFERENCE_URL',
];

/** How a host is named in the decks sentences. */
export interface DecksHostWords {
  /** *this extension*, *Datalayer Desktop*. */
  name: string;
  /** How the path to `decks` is set by hand. */
  decksPathHint: string;
  /** Where the server's output is read. */
  logPlace: string;
}

/** The VS Code extension's words. */
export const VSCODE_DECKS_HOST: DecksHostWords = {
  name: 'this extension',
  decksPathHint: 'set datalayer.decks.path to where it is',
  logPlace: 'the Datalayer: Decks channel',
};

/** Datalayer Desktop's words. */
export const DESKTOP_DECKS_HOST: DecksHostWords = {
  name: 'Datalayer Desktop',
  decksPathHint:
    "set `decksPath` in the app's settings.json (Settings shows where it is)",
  logPlace: "the app's log",
};

/**
 * Where `decks` may be, in the order it is looked for.
 *
 * @param host - The host's platform, home, `PATH` and configured path.
 *
 * @returns Candidate paths, the first that exists being `decks`.
 */
export function candidateDecksPaths(host: DetectHost): string[] {
  return candidateCommandPaths(host, DECKS_COMMAND, DECKS_PACKAGES);
}

/** Why `decks` is not started. */
export type DecksRefusalReason = 'absent' | 'too-old' | 'unanswered';

/** `decks` found and good, or the sentence that refuses it. */
export type DecksDetection =
  | { ok: true; path: string; version: string }
  | { ok: false; reason: DecksRefusalReason; sentence: string };

/**
 * Judges what was found: present, answering `decks about` and at least the minimum.
 *
 * @param found - The first candidate that exists, with what `decks about` printed; null when none does.
 * @param words - The host's words.
 * @param minimum - The oldest version accepted.
 *
 * @returns The path and version, or the refusal naming the install line.
 */
export function decksDetection(
  found: AgentFound | null,
  words: DecksHostWords,
  minimum: string = DECKS_MIN_VERSION,
): DecksDetection {
  if (!found) {
    return {
      ok: false,
      reason: 'absent',
      sentence:
        "`decks` was not found on this machine (not on PATH, nor under uv tool's or pipx's bins): " +
        `install it with \`${DECKS_INSTALL_LINE}\`, or ${words.decksPathHint}.`,
    };
  }
  const version = found.versionOutput ? versionOf(found.versionOutput) : null;
  if (!version) {
    const why = (found.failure ?? found.versionOutput ?? '')
      .split('\n')
      .map(line => line.trim())
      .find(line => line.length > 0);
    return {
      ok: false,
      reason: 'unanswered',
      sentence:
        `\`decks\` at ${found.path} did not answer \`decks about\`` +
        (why ? ` (${why})` : '') +
        `: reinstall it with \`${DECKS_INSTALL_LINE}\`.`,
    };
  }
  if (compareVersions(version, minimum) < 0) {
    return {
      ok: false,
      reason: 'too-old',
      sentence:
        `\`decks\` at ${found.path} is datalayer_decks ${version}, and ${words.name} needs ${minimum} or later ` +
        `(the first whose server gives the deck's agent its MCP server): update it with \`${DECKS_INSTALL_LINE} --upgrade\`.`,
    };
  }
  return { ok: true, path: found.path, version };
}

/**
 * The arguments of a decks server on a port the host picked, loopback only,
 * no browser opened.
 *
 * @param port - The free port.
 *
 * @returns `server --host 127.0.0.1 --port <port> --no-open`.
 */
export function decksServerArguments(port: number): string[] {
  loopbackSourcesOf(port);
  return ['server', '--host', '127.0.0.1', '--port', String(port), '--no-open'];
}

/**
 * The arguments that create the starter deck New deck creates in the interface.
 *
 * @param id - The deck's id in the store (`slug`, or `collection/slug`).
 * @param title - Its title.
 *
 * @returns `new <id> --title=<title>`: one argument, so a title that begins with a dash is never read as an option.
 *
 * @throws Error when the id is no deck id, or names a file (`.deck`, or the earlier `.yaml`, `.yml` and `.json`).
 */
export function decksNewArguments(id: string, title: string): string[] {
  deckIdChecked(id);
  if (/\.(deck|ya?ml|json)$/.test(id)) {
    // `decks new talk.deck` writes a file where it runs, not a deck in the
    // store; a name ending in .yaml, .yml or .json it refuses as a file too.
    throw new Error(
      `${JSON.stringify(id)} names a deck file to \`decks new\`, not a deck of the store: an id does not end in .deck, .yaml, .yml or .json.`,
    );
  }
  return ['new', id, `--title=${title.trim() || id}`];
}

/** How `decks` is run with arguments: the command, its arguments, and whether a shell runs them. */
export interface DecksInvocation {
  command: string;
  args: string[];
  shell: boolean;
}

/** What `cmd.exe` reads inside a quoted argument, or what ends it: refused in one. */
const CMD_UNSAFE = /["%\r\n]|\\$/;

/**
 * How `decks` at a path is run with arguments: directly, no shell, so an
 * argument (a deck's title, typed by the person) is never read as a
 * command. A `.cmd` or `.bat` shim on Windows runs only through `cmd.exe`:
 * then the path and each argument are quoted, and one `cmd.exe` would read
 * inside its quotes (`"`, `%`, a line break, a last `\`) is refused.
 *
 * @param platform - `process.platform`.
 * @param path - Where `decks` is.
 * @param args - Its arguments.
 *
 * @returns The command, the arguments and whether a shell runs them.
 *
 * @throws Error when a shim's argument cannot be quoted for `cmd.exe`.
 */
export function decksInvocation(
  platform: string,
  path: string,
  args: readonly string[],
): DecksInvocation {
  if (platform !== 'win32' || !/\.(cmd|bat)$/i.test(path)) {
    return { command: path, args: [...args], shell: false };
  }
  const quoted = (value: string): string => {
    if (CMD_UNSAFE.test(value)) {
      throw new Error(
        `${JSON.stringify(value)} cannot be given to ${path}, a command file cmd.exe runs: leave out '"', '%', line breaks and a last '\\'.`,
      );
    }
    return `"${value}"`;
  };
  return { command: quoted(path), args: args.map(quoted), shell: true };
}

/** A segment of a deck id, as the store checks it. */
const SEGMENT = /^[a-z0-9][a-z0-9._-]{0,63}$/;

/**
 * A deck id the store takes, refused otherwise.
 *
 * @param id - `slug` or `collection/slug`.
 *
 * @returns The id.
 *
 * @throws Error when a segment is not lower-case letters, digits, `.`, `_` or `-`.
 */
export function deckIdChecked(id: string): string {
  const parts = id.split('/');
  if (parts.length > 2 || !parts.every(part => SEGMENT.test(part))) {
    throw new Error(
      `${JSON.stringify(id)} is not a deck id: \`slug\` or \`collection/slug\`, each up to 64 lower-case letters, digits, '.', '_' or '-'.`,
    );
  }
  return id;
}

/**
 * The id a new deck is created under, from its title: lower-case, every run
 * of other characters a dash, a number added while it is taken.
 *
 * @param title - The title the person gave.
 * @param taken - The ids of the decks there are.
 *
 * @returns A free id.
 *
 * @throws Error when the title has no letter or digit.
 */
export function deckIdOf(title: string, taken: readonly string[] = []): string {
  const base = title
    .normalize('NFKD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    // No dot: `decks new` reads a name ending in .deck as a file to write.
    .replace(/[^a-z0-9_-]+/g, '-')
    .replace(/^[^a-z0-9]+/, '')
    .slice(0, 56)
    .replace(/[^a-z0-9]+$/, '');
  if (!base) {
    throw new Error(
      `A deck's title needs a letter or a digit to name it: ${JSON.stringify(title)} has none.`,
    );
  }
  const used = new Set(taken);
  let id = base;
  for (let count = 2; used.has(id); count += 1) {
    id = `${base}-${count}`;
  }
  return id;
}

/** The ids a decks server lists (`GET /decks`: `[{id, …}]`). */
export function deckIdsOf(body: unknown): string[] {
  if (!Array.isArray(body)) {
    throw new Error('The decks server answered no list for /decks.');
  }
  return body
    .map(record =>
      record && typeof record === 'object'
        ? (record as Record<string, unknown>).id
        : undefined,
    )
    .filter((id): id is string => typeof id === 'string' && id.length > 0);
}

/** The MCP server a decks server names in `/config`. */
export interface DecksMcpServer {
  /** Its path on the server's origin: `/mcp`. */
  url: string;
  name: string;
  tools: string[];
  toolsets: string[];
}

/** What a decks server says of itself at `GET /config`. */
export interface DecksConfig {
  mcpServer: DecksMcpServer;
  /** Whether its agent has a code sandbox (a Jupyter kernel in the folder). */
  sandbox: boolean;
  /** Where the page's model is reached; null for Datalayer's own. */
  aiInferenceUrl: string | null;
}

const strings = (value: unknown): string[] =>
  Array.isArray(value)
    ? value.filter((item): item is string => typeof item === 'string')
    : [];

/**
 * A decks server's `/config`, refused when it names no MCP server: a server
 * older than {@link DECKS_MIN_VERSION}, or one started without its folder.
 *
 * @param body - The route's answer.
 *
 * @returns The configuration.
 *
 * @throws Error when it is not an object or names no MCP server.
 */
export function decksConfigOf(body: unknown): DecksConfig {
  if (!body || typeof body !== 'object' || Array.isArray(body)) {
    throw new Error('The decks server answered /config with no object.');
  }
  const raw = body as Record<string, unknown>;
  const mcp = raw.mcp_server;
  if (!mcp || typeof mcp !== 'object') {
    throw new Error(
      `The decks server names no MCP server in /config: it is older than ${DECKS_MIN_VERSION}, ` +
        `or it was not started by \`decks server\` in a folder — update it with \`${DECKS_INSTALL_LINE} --upgrade\`.`,
    );
  }
  const server = mcp as Record<string, unknown>;
  const url = typeof server.url === 'string' ? server.url : '';
  if (!url.startsWith('/')) {
    throw new Error(
      `The decks server's MCP server is at ${JSON.stringify(url)}: a path of its own origin was expected (/mcp).`,
    );
  }
  return {
    mcpServer: {
      url,
      name: typeof server.name === 'string' ? server.name : '',
      tools: strings(server.tools),
      toolsets: strings(server.toolsets),
    },
    sandbox: Boolean(raw.sandbox),
    aiInferenceUrl:
      typeof raw.ai_inference_url === 'string' && raw.ai_inference_url
        ? raw.ai_inference_url
        : null,
  };
}

/**
 * The origin of a decks server on a port: what the page is loaded from, and
 * the one origin its MCP server answers.
 *
 * @param port - Its port.
 *
 * @returns `http://127.0.0.1:<port>`.
 */
export function decksOriginOf(port: number): string {
  return loopbackSourcesOf(port)[0];
}

/**
 * The page a host shows: the decks, or one deck.
 *
 * @param origin - The server's origin.
 * @param deckId - A deck's id, or nothing for the list.
 *
 * @returns `<origin>/`, or `<origin>/decks/<id>`.
 */
export function deckPageUrl(origin: string, deckId?: string): string {
  const root = origin.replace(/\/+$/, '');
  if (!deckId) {
    return `${root}/`;
  }
  return `${root}/decks/${deckIdChecked(deckId)
    .split('/')
    .map(encodeURIComponent)
    .join('/')}`;
}

/**
 * Whether an address stays on the decks server's origin: a host keeps its
 * deck view there, and opens anything else in the person's browser.
 *
 * @param url - Where the page goes.
 * @param origin - The server's origin.
 *
 * @returns Whether it is that origin.
 */
export function onDecksOrigin(url: string, origin: string): boolean {
  try {
    return new URL(url).origin === new URL(origin).origin;
  } catch {
    return false;
  }
}

/**
 * Whether an address is a loopback one (`127.0.0.1`, `localhost`, `[::1]`):
 * the only kind the decks server's MCP server answers a page of.
 *
 * @param url - The address the page is shown from.
 *
 * @returns Whether its host is loopback.
 */
export function onLoopback(url: string): boolean {
  try {
    const { hostname } = new URL(url);
    return (
      hostname === 'localhost' ||
      hostname === '[::1]' ||
      /^127(\.\d{1,3}){3}$/.test(hostname)
    );
  } catch {
    return false;
  }
}

/**
 * The environment of a decks server: the trimmed set of the person's shell,
 * where decks are kept and where the page's model is reached when set — no
 * token, no credential.
 *
 * @param host - The host's environment (`process.env`).
 *
 * @returns The environment.
 */
export function decksEnvironment(
  host: Record<string, string | undefined>,
): Record<string, string> {
  const environment: Record<string, string> = {};
  for (const name of [...TRIMMED_VARIABLES, ...DECKS_VARIABLES]) {
    const value = host[name];
    if (value !== undefined && value !== '') {
      environment[name] = value;
    }
  }
  environment.PYTHONUNBUFFERED = '1';
  environment.NO_COLOR = '1';
  return environment;
}

/** What a host says of its decks server, in one place. */
export const DECKS_WORDS = {
  starting: (folder: string): string =>
    `Starting the decks server in ${folder} (its agent's Jupyter first)…`,
  ready: (folder: string, origin: string, mcp: DecksMcpServer): string =>
    `The decks server of ${folder} is at ${origin}; its agent's MCP server at ${origin}${mcp.url} (tools: ${mcp.tools.join(', ') || 'none'}).`,
  exited: (folder: string, why: string, last: string): string =>
    `The decks server of ${folder} exited (${why}) before it answered /config: ${last || 'nothing was written'}.`,
  timedOut: (folder: string, words: DecksHostWords): string =>
    `The decks server of ${folder} did not answer /config within ${DECKS_START_TIMEOUT_MS / 1000} s: its output is in ${words.logPlace}.`,
  stopped: (folder: string): string => `The decks server of ${folder} stopped.`,
  newDeckPrompt: 'The new deck’s title',
  created: (id: string): string => `Deck ${id} created.`,
  forwarded: (address: string): string =>
    `This window reaches the decks server through ${address}, not this machine's own address: the deck opens and is edited, but its agent's MCP server (the file tools of the folder) answers a page of its own loopback address only and refuses this one. Open the folder in a local window to use the file tools.`,
  noFolder:
    'Open a folder first: the decks server runs in a folder, whose files its agent reads and writes.',
} as const;
