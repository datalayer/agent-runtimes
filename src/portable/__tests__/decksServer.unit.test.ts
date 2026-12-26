/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A decks server as a host starts it: where `decks` is looked for, the
 * version floor, the arguments, the environment (no token), `/config` read
 * with its MCP server required, the deck ids and the page's address on the
 * server's own origin.
 *
 * @module portable/__tests__/decksServer
 */

import { describe, expect, it } from 'vitest';
import {
  candidateDecksPaths,
  DECKS_INSTALL_LINE,
  DECKS_MIN_VERSION,
  decksConfigOf,
  decksDetection,
  decksEnvironment,
  decksInvocation,
  decksNewArguments,
  decksOriginOf,
  decksServerArguments,
  deckIdChecked,
  deckIdOf,
  deckIdsOf,
  deckPageUrl,
  DESKTOP_DECKS_HOST,
  DECKS_WORDS,
  onDecksOrigin,
  onLoopback,
  VSCODE_DECKS_HOST,
} from '../decksServer';

describe('where decks is looked for', () => {
  it("takes the configured path, PATH, then uv tool's and pipx's bins", () => {
    expect(
      candidateDecksPaths({
        platform: 'linux',
        home: '/home/ada',
        pathVariable: '/usr/bin',
        configured: '/opt/decks',
      }),
    ).toEqual([
      '/opt/decks',
      '/usr/bin/decks',
      '/home/ada/.local/bin/decks',
      '/home/ada/.local/share/uv/tools/datalayer-decks/bin/decks',
      '/home/ada/.local/share/uv/tools/datalayer_decks/bin/decks',
      '/home/ada/.local/pipx/venvs/datalayer-decks/bin/decks',
      '/home/ada/.local/pipx/venvs/datalayer_decks/bin/decks',
    ]);
  });

  it('looks for decks.exe on Windows', () => {
    const paths = candidateDecksPaths({
      platform: 'win32',
      home: 'C:\\Users\\ada',
      pathVariable: 'C:\\Python\\Scripts',
      configured: '',
    });
    expect(paths[0]).toBe('C:\\Python\\Scripts\\decks.exe');
    expect(paths).toContain(
      'C:\\Users\\ada\\AppData\\Roaming\\uv\\tools\\datalayer-decks\\Scripts\\decks.exe',
    );
  });
});

describe('the version', () => {
  it('needs the first release whose server carries the MCP server', () => {
    expect(DECKS_MIN_VERSION).toBe('1.0.30');
  });

  it('reads it from decks about', () => {
    expect(
      decksDetection(
        {
          path: '/bin/decks',
          versionOutput: '\n☰ 🃏 Datalayer Decks 1.0.31\n',
        },
        VSCODE_DECKS_HOST,
      ),
    ).toEqual({ ok: true, path: '/bin/decks', version: '1.0.31' });
  });

  it('refuses an older one, naming the upgrade', () => {
    const refused = decksDetection(
      { path: '/bin/decks', versionOutput: 'Datalayer Decks 1.0.29' },
      DESKTOP_DECKS_HOST,
    );
    expect(refused).toMatchObject({ ok: false, reason: 'too-old' });
    expect(refused.ok ? '' : refused.sentence).toContain(
      `Datalayer Desktop needs ${DECKS_MIN_VERSION} or later`,
    );
    expect(refused.ok ? '' : refused.sentence).toContain(
      `${DECKS_INSTALL_LINE} --upgrade`,
    );
  });

  it('refuses none found, naming the install line and the setting', () => {
    const refused = decksDetection(null, VSCODE_DECKS_HOST);
    expect(refused).toMatchObject({ ok: false, reason: 'absent' });
    expect(refused.ok ? '' : refused.sentence).toContain(
      'set datalayer.decks.path to where it is',
    );
  });

  it('refuses one that does not answer, with its first line', () => {
    const refused = decksDetection(
      {
        path: '/bin/decks',
        versionOutput: null,
        failure: 'No module named reactor\n',
      },
      VSCODE_DECKS_HOST,
    );
    expect(refused).toMatchObject({ ok: false, reason: 'unanswered' });
    expect(refused.ok ? '' : refused.sentence).toContain(
      '(No module named reactor)',
    );
  });
});

describe('the arguments', () => {
  it('serves on loopback, on the port given, no browser', () => {
    expect(decksServerArguments(41231)).toEqual([
      'server',
      '--host',
      '127.0.0.1',
      '--port',
      '41231',
      '--no-open',
    ]);
    expect(() => decksServerArguments(0)).toThrow(/1 to 65535/);
  });

  it('creates the starter deck under an id', () => {
    expect(decksNewArguments('q4-review', 'Q4 review')).toEqual([
      'new',
      'q4-review',
      '--title=Q4 review',
    ]);
    expect(() => decksNewArguments('../x', 'X')).toThrow(/is not a deck id/);
  });

  it('gives a title as one argument, never an option of its own', () => {
    expect(decksNewArguments('x', '--decks-dir /etc')).toEqual([
      'new',
      'x',
      '--title=--decks-dir /etc',
    ]);
    expect(decksNewArguments('x', '  ')).toEqual(['new', 'x', '--title=x']);
  });

  it('refuses an id that is no deck of the store', () => {
    for (const id of [
      '..',
      '../../etc/passwd',
      '/abs',
      'a/../b',
      '-rf',
      '--title',
      'a b',
      'a;b',
      'a/b/c',
      '',
      'a\\b',
    ]) {
      expect(() => decksNewArguments(id, 'T')).toThrow(/is not a deck id/);
    }
    // `decks new talk.deck` would write a file where it runs; the earlier
    // names of a deck file are refused with it.
    for (const id of [
      'talk.deck',
      'talks/talk.deck',
      'talk.yaml',
      'talks/talk.yml',
      'talk.json',
    ]) {
      expect(() => decksNewArguments(id, 'T')).toThrow(/names a deck file/);
    }
    // A dot elsewhere, or the word without the dot, is an id like any other.
    expect(decksNewArguments('v1.2-deck', 'T')).toEqual([
      'new',
      'v1.2-deck',
      '--title=T',
    ]);
  });
});

describe('how decks is run', () => {
  const args = decksNewArguments('q4', 'Q4 & "review" | calc');

  it('runs it without a shell: a title is an argument, whatever it holds', () => {
    expect(
      decksInvocation('linux', '/home/ada/.local/bin/decks', args),
    ).toEqual({
      command: '/home/ada/.local/bin/decks',
      args: ['new', 'q4', '--title=Q4 & "review" | calc'],
      shell: false,
    });
    expect(
      decksInvocation('win32', 'C:\\Users\\ada\\.local\\bin\\decks.exe', args)
        .shell,
    ).toBe(false);
  });

  it('quotes everything for a command file on Windows, the one thing cmd.exe runs', () => {
    expect(
      decksInvocation(
        'win32',
        'C:\\Program Files\\decks.cmd',
        decksNewArguments('q4', 'Q4 & review | calc'),
      ),
    ).toEqual({
      command: '"C:\\Program Files\\decks.cmd"',
      args: ['"new"', '"q4"', '"--title=Q4 & review | calc"'],
      shell: true,
    });
  });

  it('refuses what cmd.exe reads inside quotes', () => {
    for (const title of ['a "b" & calc', '%PATH%', 'a\nb', 'ends\\']) {
      expect(() =>
        decksInvocation('win32', 'C:\\decks.cmd', [
          'new',
          'x',
          `--title=${title}`,
        ]),
      ).toThrow(/cannot be given/);
    }
  });
});

describe('the deck ids', () => {
  it('makes one from a title, free among those there are', () => {
    expect(deckIdOf('Q4 Review: Ça va!')).toBe('q4-review-ca-va');
    expect(deckIdOf('Q4 review', ['q4-review', 'q4-review-2'])).toBe(
      'q4-review-3',
    );
    expect(() => deckIdOf('!!!')).toThrow(/needs a letter or a digit/);
  });

  it('makes an id the store takes from any title', () => {
    for (const title of [
      '../../etc/passwd',
      '-rf /',
      '--title',
      'notes.yaml',
      'Plan.YML',
      'a/b/c',
      'x'.repeat(300),
      '...hidden',
      'Ünïcödé — 日本 2026',
    ]) {
      const id = deckIdOf(title);
      expect(deckIdChecked(id)).toBe(id);
      expect(id).not.toMatch(/[/.]/);
      expect(decksNewArguments(id, title)[1]).toBe(id);
    }
    expect(deckIdOf('notes.yaml')).toBe('notes-yaml');
  });

  it('checks an id as the store does', () => {
    expect(deckIdChecked('talks/q4')).toBe('talks/q4');
    expect(() => deckIdChecked('a/b/c')).toThrow();
    expect(() => deckIdChecked('Upper')).toThrow();
  });

  it('reads the ids the server lists', () => {
    expect(deckIdsOf([{ id: 'a' }, { id: 'talks/b' }, {}])).toEqual([
      'a',
      'talks/b',
    ]);
    expect(() => deckIdsOf({})).toThrow(/no list/);
  });
});

describe('/config', () => {
  it('reads the MCP server it names', () => {
    expect(
      decksConfigOf({
        ai_inference_url: null,
        sandbox: { root: '/home/ada/project' },
        mcp_server: {
          url: '/mcp',
          name: 'datalayer-decks',
          toolsets: ['files'],
          tools: ['list_files', 'read_file', 'write_file'],
        },
      }),
    ).toEqual({
      mcpServer: {
        url: '/mcp',
        name: 'datalayer-decks',
        toolsets: ['files'],
        tools: ['list_files', 'read_file', 'write_file'],
      },
      sandbox: true,
      aiInferenceUrl: null,
    });
  });

  it('refuses a server that names none', () => {
    expect(() => decksConfigOf({ mcp_server: null })).toThrow(
      /names no MCP server/,
    );
    expect(() =>
      decksConfigOf({ mcp_server: { url: 'http://elsewhere/mcp' } }),
    ).toThrow(/a path of its own origin/);
  });
});

describe('the page', () => {
  it('is on the server own origin', () => {
    const origin = decksOriginOf(41231);
    expect(origin).toBe('http://127.0.0.1:41231');
    expect(deckPageUrl(origin)).toBe('http://127.0.0.1:41231/');
    expect(deckPageUrl(`${origin}/`, 'talks/q4')).toBe(
      'http://127.0.0.1:41231/decks/talks/q4',
    );
  });

  it('keeps the view on that origin only', () => {
    const origin = decksOriginOf(41231);
    expect(onDecksOrigin('http://127.0.0.1:41231/decks/a', origin)).toBe(true);
    expect(onDecksOrigin('http://localhost:41231/decks/a', origin)).toBe(false);
    expect(onDecksOrigin('https://datalayer.ai', origin)).toBe(false);
    expect(onDecksOrigin('not a url', origin)).toBe(false);
  });

  it('refuses a deck id that would leave /decks', () => {
    const origin = decksOriginOf(41231);
    expect(() => deckPageUrl(origin, '../config')).toThrow(/is not a deck id/);
    expect(() => deckPageUrl(origin, 'a?b=c')).toThrow(/is not a deck id/);
  });

  it('knows a loopback address from a forwarded one', () => {
    expect(onLoopback('http://127.0.0.1:41231/')).toBe(true);
    expect(onLoopback('http://localhost:3000')).toBe(true);
    expect(onLoopback('http://[::1]:3000')).toBe(true);
    expect(onLoopback('https://name-41231.app.github.dev/')).toBe(false);
    expect(onLoopback('http://127.0.0.1.evil.example/')).toBe(false);
    expect(onLoopback('not a url')).toBe(false);
    expect(DECKS_WORDS.forwarded('https://x.dev')).toContain(
      'refuses this one',
    );
  });
});

describe('the environment', () => {
  it('is the trimmed shell, where decks are kept, no token', () => {
    const environment = decksEnvironment({
      PATH: '/usr/bin',
      HOME: '/home/ada',
      DATALAYER_DECKS_DIR: '/home/ada/decks',
      DATALAYER_API_KEY: 'secret',
      ANTHROPIC_API_KEY: 'secret',
      AWS_SECRET_ACCESS_KEY: 'secret',
    });
    expect(environment).toEqual({
      PATH: '/usr/bin',
      HOME: '/home/ada',
      DATALAYER_DECKS_DIR: '/home/ada/decks',
      PYTHONUNBUFFERED: '1',
      NO_COLOR: '1',
    });
  });
});
