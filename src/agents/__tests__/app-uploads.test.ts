/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * What a person sends: the kinds and sizes an agent takes
 * in its composer without asking, read and written as agentspecs says them,
 * checked as it checks them, refused in the runtime's sentences before
 * anything is read, and told to the chat whose paper clip holds them.
 */

import { describe, expect, it } from 'vitest';
import { AgentChatExtras, AgentRunProps } from '../core';
import { defineAgentComposerPlugin } from '../agents/AgentComposer';
import { agentPreset } from '../agents/AgentRenderer';
import { dumpAgentspec, parseAgentspec } from '../agents/agentspec';
import { checkAgentspec } from '../agents/checks';
import {
  DEFAULT_UPLOADS,
  acceptsFile,
  holdFiles,
  kindTakes,
  uploadsAccept,
  uploadsOf,
  uploadsInWords,
  uploadsRefusal,
} from '../agents/uploads';
import { refusal } from '../../components/a2ui/datalayer/FileUpload';
import type { GivenFile } from '../../components/a2ui/datalayer/FileUpload';

const BASE = {
  schema: 'agent/v1',
  id: 'desk',
  name: 'Desk',
  kind: 'chat',
  extends: 'crawler:0.0.1',
};

const UPLOADS = {
  kinds: [
    { type: 'image/*', max_mb: 5 },
    { type: 'application/pdf' },
    { type: '.csv', max_mb: 1.5 },
  ],
  max_files: 2,
};

const DESK = { ...BASE, interface: { uploads: UPLOADS } };

const MB = 1024 * 1024;

const sent = (name: string, type: string, size = 10) => ({ name, type, size });

describe('what a person sends', () => {
  it('is read and written as the spec says it', () => {
    const app = parseAgentspec(DESK).app;
    expect(app.interface.uploads).toEqual({
      kinds: [
        { type: 'image/*', maxMb: 5 },
        { type: 'application/pdf', maxMb: 10 },
        { type: '.csv', maxMb: 1.5 },
      ],
      maxFiles: 2,
    });
    expect(dumpAgentspec(app).interface).toEqual({ uploads: UPLOADS });
    expect(parseAgentspec(dumpAgentspec(app)).app).toEqual(app);
    expect(parseAgentspec(BASE).app.interface.uploads).toBeUndefined();
    expect(checkAgentspec(DESK).problems).toEqual([]);
  });

  it('takes a kind by its type, its family or its extension', () => {
    expect(kindTakes('image/*', { name: 'a.png', type: 'image/png' })).toBe(
      true,
    );
    expect(
      kindTakes('application/pdf', {
        name: 'a',
        type: 'application/pdf; charset=binary',
      }),
    ).toBe(true);
    expect(
      kindTakes('.csv', { name: 'Orders.CSV', type: 'application/x' }),
    ).toBe(true);
    expect(
      kindTakes('audio/*', { name: 'talk.webm', type: 'video/webm' }),
    ).toBe(false);
    expect(acceptsFile(undefined, { name: 'x', type: '' })).toBe(true);
  });

  it('refuses in the runtime’s sentences', () => {
    const app = parseAgentspec(DESK).app;
    expect(uploadsRefusal(app, [sent('p.png', 'image/png', 5 * MB)])).toBe(
      null,
    );
    expect(uploadsRefusal(app, [sent('p.png', 'image/png', 6 * MB)])).toBe(
      'p.png is 6.0 MB: Desk takes image/* of at most 5 MB.',
    );
    expect(uploadsRefusal(app, [sent('a.zip', 'application/zip')])).toBe(
      'a.zip is not a kind of file Desk takes: it takes image/*, application/pdf, .csv.',
    );
    expect(
      uploadsRefusal(app, [
        sent('a.csv', 'text/csv'),
        sent('b.csv', 'text/csv'),
        sent('c.csv', 'text/csv'),
      ]),
    ).toBe('3 files were sent at once: Desk takes at most 2.');
    // Naming none, it takes the default kinds.
    const plain = parseAgentspec(BASE).app;
    expect(uploadsOf(plain)).toBe(DEFAULT_UPLOADS);
    expect(uploadsRefusal(plain, [sent('a.csv', 'text/csv')])).toBeNull();
    expect(uploadsRefusal(plain, [sent('a.zip', 'application/zip')])).toMatch(
      /^a\.zip is not a kind of file Desk takes: it takes image\/\*, audio\/\*, application\/pdf, text\/\*/,
    );
    // 25 MB together at most, whatever each may weigh.
    expect(
      uploadsRefusal(plain, [
        sent('a.png', 'image/png', 9 * MB),
        sent('b.png', 'image/png', 9 * MB),
        sent('c.png', 'image/png', 9 * MB),
      ]),
    ).toBe(
      'The files sent at once are 27.0 MB together: at most 25 MB go with one message.',
    );
    const uploads = app.interface.uploads!;
    expect(uploadsAccept(uploads)).toBe('image/*,application/pdf,.csv');
    expect(uploadsInWords(uploads)).toBe(
      'Takes image/* up to 5 MB, application/pdf up to 10 MB, .csv up to 1.5 MB; 2 at most at once, 25 MB together.',
    );
    expect(uploadsInWords(DEFAULT_UPLOADS)).toBe(
      'Takes images, recordings and PDFs up to 10 MB each, and text files up to 0.5 MB; 5 at most at once, 25 MB together.',
    );
  });

  it('refuses what agentspecs refuses', () => {
    const said = (uploads: unknown) =>
      checkAgentspec({ ...BASE, interface: { uploads } }).problems;
    expect(said({ kinds: [] })).toContain(
      'interface.uploads.kinds: are one at least.',
    );
    expect(said({ max_files: 2 })).toContain(
      'interface.uploads.kinds: is missing.',
    );
    expect(said({ kinds: [{ type: 'Image/*' }] })).toContain(
      'interface.uploads.kinds.0.type: is a media type (application/pdf), a family (image/*) or an extension (.csv), lowercase.',
    );
    expect(
      said({ kinds: [{ type: 'image/*' }, { type: 'image/*' }] }),
    ).toContain('interface.uploads.kinds.1.type: names image/* a second time.');
    expect(said({ kinds: [{ type: 'image/*', max_mb: 26 }] })).toContain(
      'interface.uploads.kinds.0.max_mb: is more than 0 and 25 at most.',
    );
    expect(said({ kinds: [{ type: 'image/*' }], max_files: 0 })).toContain(
      'interface.uploads.max_files: is a whole number from 1 to 20.',
    );
    expect(said({ kinds: [{ type: 'image/*', accept: 'x' }] })).toContain(
      'interface.uploads.kinds.0.accept: is not a key of a kind of upload: type, max_mb.',
    );
  });

  it('reads nothing when one file is refused, and holds the rest', async () => {
    const app = parseAgentspec(DESK).app;
    const read = async (file: File): Promise<GivenFile> => ({
      name: file.name,
      type: file.type,
      size: file.size,
      data_url: `data:${file.type};base64,eA==`,
    });
    const png = new File(['x'], 'p.png', { type: 'image/png' });
    const first = await holdFiles(app.name, uploadsOf(app), [], [png], read);
    expect(first.refused).toBeNull();
    expect(first.files.map(file => file.name)).toEqual(['p.png']);
    const zip = new File(['x'], 'a.zip', { type: 'application/zip' });
    const second = await holdFiles(
      app.name,
      uploadsOf(app),
      first.files,
      [zip],
      read,
    );
    expect(second).toEqual({
      files: first.files,
      refused:
        'a.zip is not a kind of file Desk takes: it takes image/*, application/pdf, .csv.',
    });
    const third = await holdFiles(
      app.name,
      uploadsOf(app),
      first.files,
      [png, png],
      read,
    );
    expect(third.refused).toBe(
      '3 files were sent at once: Desk takes at most 2.',
    );
  });

  it('is told to the chat by an agent that names uploads, sent by none of its run props', () => {
    const names = (spec: unknown) =>
      agentPreset(parseAgentspec(spec).app).plugins.map(
        item => (item as { name: string }).name,
      );
    expect(names(DESK)).toContain('@datalayer/agent-plugin-app-composer-desk');
    expect(names(BASE)).not.toContain(
      '@datalayer/agent-plugin-app-composer-desk',
    );
    const plugin = defineAgentComposerPlugin(parseAgentspec(DESK).app);
    const contributed = plugin.contributes ?? [];
    // The chat's paper clip holds and sends the files: no run props here.
    expect(
      contributed.filter(
        (item: { point?: unknown }) => item.point === AgentRunProps,
      ),
    ).toEqual([]);
    const [told] = contributed.filter(
      (item: { point?: unknown }) => item.point === AgentChatExtras,
    ) as Array<{
      value: { extras: { value: { uploads?: unknown } } };
    }>;
    expect(told.value.extras.value.uploads).toEqual(
      parseAgentspec(DESK).app.interface.uploads,
    );
  });

  it('takes no file in the composer of an agent whose page asks for its files', () => {
    const app = parseAgentspec({
      ...BASE,
      interface: {
        surface: {
          protocol: 'a2ui',
          components: [{ id: 'f', component: 'FileUpload' }],
          composed_by: 'x',
          composed_at: 'y',
        },
      },
    }).app;
    expect(app.interface.surface?.components).toHaveLength(1);
    expect(uploadsOf(app)).toBeNull();
    expect(uploadsRefusal(app, [sent('a.csv', 'text/csv')])).toBe(
      'Desk takes no file sent with a message: its page asks for the files it takes.',
    );
  });

  it('lets a File upload block take kinds as the spec says them', () => {
    expect(
      refusal({ name: 'p.png', size: 1, type: 'image/png' }, ['image/*'], 1),
    ).toBeNull();
    expect(
      refusal({ name: 'a.CSV', size: 1, type: '' }, ['.csv', 'image/*'], 1),
    ).toBeNull();
    expect(
      refusal({ name: 'a.txt', size: 1, type: 'text/plain' }, ['image/*'], 1),
    ).toBe('a.txt is not one it takes (image/*).');
  });
});
