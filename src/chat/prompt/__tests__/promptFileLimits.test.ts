/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The chat's own limits on files attached in its composer: the largest
 * file, the most together, the kinds by media type or extension.
 */

import { describe, expect, it } from 'vitest';
import {
  DEFAULT_ACCEPTED_EXTENSIONS,
  DEFAULT_ACCEPTED_MIME_TYPES,
  DEFAULT_MAX_FILE_SIZE,
  DEFAULT_MAX_TOTAL_FILE_SIZE,
  DEFAULT_PROMPT_FILE_LIMITS,
  bytesInWords,
  fileExtension,
  kindAccepted,
  limitsAccept,
  limitsRefusal,
  promptFileLimits,
} from '../promptFileLimits';

const MB = 1024 * 1024;
const limits = DEFAULT_PROMPT_FILE_LIMITS;

describe('the chat’s file limits', () => {
  it('defaults to 10 MB a file and 25 MB together', () => {
    expect(DEFAULT_MAX_FILE_SIZE).toBe(10 * MB);
    expect(DEFAULT_MAX_TOTAL_FILE_SIZE).toBe(25 * MB);
    expect(promptFileLimits()).toEqual(DEFAULT_PROMPT_FILE_LIMITS);
    expect(promptFileLimits({ maxFileSize: 5 }).maxFileSize).toBe(5);
    expect(promptFileLimits({ maxFileSize: 5 }).acceptedExtensions).toBe(
      DEFAULT_ACCEPTED_EXTENSIONS,
    );
  });

  it('takes text and code, documents and images by default', () => {
    for (const extension of [
      '.txt',
      '.md',
      '.csv',
      '.tsv',
      '.json',
      '.yaml',
      '.yml',
      '.xml',
      '.html',
      '.css',
      '.js',
      '.ts',
      '.tsx',
      '.jsx',
      '.py',
      '.ipynb',
      '.sql',
      '.sh',
      '.log',
      '.pdf',
      '.docx',
      '.xlsx',
      '.pptx',
      '.odt',
      '.ods',
      '.png',
      '.jpg',
      '.jpeg',
      '.gif',
      '.webp',
      '.svg',
    ]) {
      expect(DEFAULT_ACCEPTED_EXTENSIONS).toContain(extension);
    }
    expect(DEFAULT_ACCEPTED_MIME_TYPES).toContain('application/pdf');
    expect(DEFAULT_ACCEPTED_MIME_TYPES).toContain('image/png');
  });

  it('reads both the type and the extension', () => {
    // By type.
    expect(kindAccepted({ name: 'chart', type: 'image/png' }, limits)).toBe(
      true,
    );
    // No type from the browser: the extension decides.
    expect(kindAccepted({ name: 'main.py', type: '' }, limits)).toBe(true);
    expect(kindAccepted({ name: 'tool.exe', type: '' }, limits)).toBe(false);
    // An odd type, a known extension (`.ts` reads `video/mp2t`).
    expect(kindAccepted({ name: 'app.ts', type: 'video/mp2t' }, limits)).toBe(
      true,
    );
    expect(
      kindAccepted({ name: 'a.zip', type: 'application/zip' }, limits),
    ).toBe(false);
    expect(
      kindAccepted(
        { name: 'NOTES.MD', type: 'application/octet-stream' },
        limits,
      ),
    ).toBe(true);
    // A family, and extensions said without their dot.
    const said = {
      acceptedMimeTypes: ['image/*'],
      acceptedExtensions: ['csv'],
    };
    expect(kindAccepted({ name: 'x', type: 'image/avif' }, said)).toBe(true);
    expect(kindAccepted({ name: 'd.CSV', type: '' }, said)).toBe(true);
    expect(kindAccepted({ name: 'd.pdf', type: 'application/pdf' }, said)).toBe(
      false,
    );
    // Neither said: any kind.
    expect(
      kindAccepted(
        { name: 'a.zip', type: 'application/zip' },
        { acceptedMimeTypes: [], acceptedExtensions: [] },
      ),
    ).toBe(true);
    expect(fileExtension('archive.tar.gz')).toBe('.gz');
    expect(fileExtension('.bashrc')).toBe('');
    expect(fileExtension('README')).toBe('');
  });

  it('gives the picker the same kinds', () => {
    expect(
      limitsAccept({
        acceptedMimeTypes: ['image/*', 'application/pdf'],
        acceptedExtensions: ['csv', '.md'],
      }),
    ).toBe('image/*,application/pdf,.csv,.md');
  });

  it('refuses a file too large, saying its name, its size and the limit', () => {
    expect(
      limitsRefusal(
        [],
        [{ name: 'scan.pdf', type: 'application/pdf', size: 12.5 * MB }],
        limits,
      ),
    ).toEqual({
      reason: 'too-large',
      name: 'scan.pdf',
      size: 12.5 * MB,
      limit: 10 * MB,
      message: 'scan.pdf is too large: 12.5 MB, 10 MB at most per file.',
    });
    expect(
      limitsRefusal(
        [],
        [{ name: 'ok.pdf', type: 'application/pdf', size: 10 * MB }],
        limits,
      ),
    ).toBeNull();
  });

  it('refuses a kind not taken, and too much together with those held', () => {
    expect(
      limitsRefusal(
        [],
        [{ name: 'a.zip', type: 'application/zip', size: 10 }],
        limits,
      )?.message,
    ).toBe('a.zip is not a kind of file this chat takes (application/zip).');
    expect(
      limitsRefusal([], [{ name: 'bin', type: '', size: 10 }], limits)?.message,
    ).toBe('bin is not a kind of file this chat takes (no type).');
    const together = limitsRefusal(
      [{ size: 9 * MB }, { size: 9 * MB }],
      [{ name: 'c.png', type: 'image/png', size: 8 * MB }],
      limits,
    );
    expect(together?.reason).toBe('too-much-together');
    expect(together?.message).toBe(
      'The files attached are too large together: 26 MB, 25 MB at most with one message.',
    );
  });

  it('says sizes in words', () => {
    expect(bytesInWords(512)).toBe('512 B');
    expect(bytesInWords(1536)).toBe('1.5 KB');
    expect(bytesInWords(10 * MB)).toBe('10 MB');
    expect(bytesInWords(14.25 * MB)).toBe('14.3 MB');
  });
});
