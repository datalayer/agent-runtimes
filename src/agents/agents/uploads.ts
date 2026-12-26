/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * What a person sends, as rules: the kinds of file an
 * agent takes in its composer without asking (`interface.uploads`),
 * each with its largest size, and how many at once — and why a file is
 * refused, in the sentence the runtime says when it was sent all the same.
 * agentspecs' own (`AgentUploads.refusal`, `too_many`, `upload_kind_takes`),
 * said again for the page.
 *
 * An agent whose Agentspec names no uploads takes `DEFAULT_UPLOADS` —
 * images, recordings, PDFs and text files — unless its page asks for its
 * files (a File upload block): then its page says what it takes, and the
 * composer none. The files sent at once weigh `MAX_TOTAL_MB` together at
 * most. The runtime's `agents/uploads.py` says the same.
 *
 * Pure: no React, no network.
 *
 * @module agents/agents/uploads
 */

import type { AgentSpec, AgentUploadsSpec } from '../../types/agentspecs';
import type { GivenFile } from '../../components/a2ui/datalayer/FileUpload';

/** The largest file a person may send an agent, in megabytes. */
export const MAX_UPLOAD_MB = 25;

/** What a kind takes when it does not say, in megabytes. */
export const DEFAULT_UPLOAD_MB = 10;

/** How many files go with one message when it does not say. */
export const DEFAULT_MAX_FILES = 5;

/** The most the files sent with one message weigh together, in megabytes. */
export const MAX_TOTAL_MB = 25;

/** The largest text file, in megabytes: a text file goes in the message. */
export const TEXT_MAX_MB = 0.5;

/** The kinds of file read as text, by type and extension (the runtime's `TEXT_KINDS`). */
export const TEXT_KINDS: readonly string[] = [
  'text/*',
  'application/json',
  'application/xml',
  'application/yaml',
  'application/x-yaml',
  'application/csv',
  '.csv',
  '.tsv',
  '.txt',
  '.md',
  '.json',
  '.jsonl',
  '.xml',
  '.yaml',
  '.yml',
  '.log',
];

/**
 * What an agent whose Agentspec names no uploads takes in its composer:
 * images, recordings and PDFs of 10 MB each, which its model is given
 * whole, and text files, which go in the message; five at once.
 */
export const DEFAULT_UPLOADS: AgentUploadsSpec = {
  kinds: [
    { type: 'image/*', maxMb: DEFAULT_UPLOAD_MB },
    { type: 'audio/*', maxMb: DEFAULT_UPLOAD_MB },
    { type: 'application/pdf', maxMb: DEFAULT_UPLOAD_MB },
    ...TEXT_KINDS.map(type => ({ type, maxMb: TEXT_MAX_MB })),
  ],
  maxFiles: DEFAULT_MAX_FILES,
};

/** Whether an agent's page asks for its files: a File upload block. */
export const pageAsksFiles = (app: Pick<AgentSpec, 'interface'>): boolean =>
  (app.interface.surface?.components ?? []).some(
    component => component.component === 'FileUpload',
  );

/**
 * What an agent takes in its composer: its Agentspec's uploads; else none
 * when its page asks for its files; else `DEFAULT_UPLOADS`.
 */
export function uploadsOf(
  app: Pick<AgentSpec, 'interface'>,
): AgentUploadsSpec | null {
  if (app.interface.uploads) {
    return app.interface.uploads;
  }
  return pageAsksFiles(app) ? null : DEFAULT_UPLOADS;
}

/** A media type, a family of them, or an extension, lowercase. */
export const UPLOAD_KIND =
  /^(?:[a-z0-9][a-z0-9.+-]*\/(?:\*|[a-z0-9][a-z0-9.+-]*)|\.[a-z0-9][a-z0-9_+-]*)$/;

/** A file as the person gives it: its name, its type, its size in bytes. */
export type SentFile = { name: string; type: string; size: number };

/**
 * Whether a kind of file takes a file: an extension (`.csv`) by its name, a
 * media type (`application/pdf`) or a family (`image/*`) by its type.
 */
export function kindTakes(
  kind: string,
  file: Pick<SentFile, 'name' | 'type'>,
): boolean {
  const wanted = kind.trim().toLowerCase();
  if (wanted.startsWith('.')) {
    return file.name.toLowerCase().endsWith(wanted);
  }
  const type = (file.type || '').split(';', 1)[0].trim().toLowerCase();
  if (wanted.endsWith('/*')) {
    return type.startsWith(wanted.slice(0, -1));
  }
  return type === wanted;
}

/** Whether any of `kinds` takes a file; any file when there are none. */
export const acceptsFile = (
  kinds: readonly string[] | undefined,
  file: Pick<SentFile, 'name' | 'type'>,
): boolean => !kinds?.length || kinds.some(kind => kindTakes(kind, file));

const megabytes = (size: number): string =>
  `${(size / (1024 * 1024)).toFixed(1)} MB`;

/** The `accept` of a file input for what the agent takes. */
export const uploadsAccept = (uploads: AgentUploadsSpec): string =>
  uploads.kinds.map(kind => kind.type).join(',');

/**
 * Why files sent without being asked are refused, in a sentence — the
 * runtime's — or `null` when the agent takes every one of them.
 */
export const uploadsRefusal = (
  app: Pick<AgentSpec, 'name' | 'interface'>,
  files: readonly SentFile[],
): string | null => filesRefusal(app.name, uploadsOf(app), files);

/**
 * Why files are refused by what `name` takes (`uploads`; none when
 * `null`), in a sentence, or `null` when every one is taken.
 */
export function filesRefusal(
  name: string,
  uploads: AgentUploadsSpec | null,
  files: readonly SentFile[],
): string | null {
  if (files.length === 0) {
    return null;
  }
  if (!uploads) {
    return `${name} takes no file sent with a message: its page asks for the files it takes.`;
  }
  if (files.length > uploads.maxFiles) {
    return `${files.length} files were sent at once: ${name} takes at most ${uploads.maxFiles}.`;
  }
  for (const file of files) {
    const kind = uploads.kinds.find(candidate =>
      kindTakes(candidate.type, file),
    );
    if (!kind) {
      const taken = uploads.kinds.map(candidate => candidate.type).join(', ');
      return `${file.name} is not a kind of file ${name} takes: it takes ${taken}.`;
    }
    if (file.size > kind.maxMb * 1024 * 1024) {
      return `${file.name} is ${megabytes(file.size)}: ${name} takes ${kind.type} of at most ${kind.maxMb} MB.`;
    }
  }
  const total = files.reduce((sum, file) => sum + file.size, 0);
  if (total > MAX_TOTAL_MB * 1024 * 1024) {
    return `The files sent at once are ${megabytes(total)} together: at most ${MAX_TOTAL_MB} MB go with one message.`;
  }
  return null;
}

/** What is held to send: the files, and why the last were refused. */
export type HeldFiles = { files: GivenFile[]; refused: string | null };

/**
 * Files chosen, held for the next message: the refusal the runtime would
 * say for what `name` does not take, else the files read. Nothing is read
 * when one is refused.
 */
export async function holdFiles(
  name: string,
  uploads: AgentUploadsSpec | null,
  held: readonly GivenFile[],
  chosen: readonly File[],
  read: (file: File) => Promise<GivenFile>,
): Promise<HeldFiles> {
  const refused = filesRefusal(name, uploads, [
    ...held,
    ...chosen.map(file => ({
      name: file.name,
      type: file.type,
      size: file.size,
    })),
  ]);
  if (refused) {
    return { files: [...held], refused };
  }
  return {
    files: [...held, ...(await Promise.all(chosen.map(read)))],
    refused: null,
  };
}

/** What the composer says it takes, in a sentence. */
export function uploadsInWords(uploads: AgentUploadsSpec): string {
  if (uploads === DEFAULT_UPLOADS) {
    return `Takes images, recordings and PDFs up to ${DEFAULT_UPLOAD_MB} MB each, and text files up to ${TEXT_MAX_MB} MB; ${uploads.maxFiles} at most at once, ${MAX_TOTAL_MB} MB together.`;
  }
  const kinds = uploads.kinds
    .map(kind => `${kind.type} up to ${kind.maxMb} MB`)
    .join(', ');
  return `Takes ${kinds}; ${uploads.maxFiles} at most at once, ${MAX_TOTAL_MB} MB together.`;
}
