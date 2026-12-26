/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The chat's own limits on the files attached in its composer — how large
 * one file may be, how much the files of one message weigh together, and
 * which kinds are taken (by media type or by extension) — and why a file is
 * refused by them, in a sentence.
 *
 * These are the host's (`ChatBase`'s `maxFileSize`, `maxTotalFileSize`,
 * `acceptedMimeTypes`, `acceptedExtensions`), checked before the agent's own
 * rules (`agents/agents/uploads`: its `interface.uploads`, which the runtime
 * holds the files to again). A file is attached only when both take it.
 *
 * Pure: no React, no network.
 *
 * @module chat/prompt/promptFileLimits
 */

import { kindTakes } from '../../agents/agents/uploads';

const MB = 1024 * 1024;

/**
 * The largest file attached, in bytes, unless the chat says: 10 MB. The
 * runtime's own default per kind (`DEFAULT_UPLOAD_MB`): an image, a PDF or a
 * recording of that size is already many thousand tokens once given to the
 * model, and in an AG-UI message it travels base64-encoded (a third more),
 * so a larger one mostly costs the context and the network without helping.
 */
export const DEFAULT_MAX_FILE_SIZE = 10 * MB;

/**
 * The most the files of one message weigh together, in bytes, unless the
 * chat says: 25 MB. The runtime refuses more with one message
 * (`MAX_TOTAL_MB`), so the composer refuses it before anything is read or
 * sent: two or three large files, not a folder.
 */
export const DEFAULT_MAX_TOTAL_FILE_SIZE = 25 * MB;

/**
 * The media types taken unless the chat says: text and code, documents,
 * images and recordings. A browser gives no type for many code files (or an
 * odd one: `.ts` reads `video/mp2t`), so the extensions below decide those.
 */
export const DEFAULT_ACCEPTED_MIME_TYPES: readonly string[] = [
  // Text and code.
  'text/plain',
  'text/markdown',
  'text/x-markdown',
  'text/csv',
  'text/tab-separated-values',
  'text/html',
  'text/css',
  'text/javascript',
  'text/xml',
  'text/yaml',
  'text/x-python',
  'text/x-sql',
  'text/x-sh',
  'application/json',
  'application/x-ndjson',
  'application/xml',
  'application/yaml',
  'application/x-yaml',
  'application/javascript',
  'application/typescript',
  'application/x-ipynb+json',
  'application/sql',
  'application/x-sh',
  // Documents.
  'application/pdf',
  'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  'application/vnd.openxmlformats-officedocument.presentationml.presentation',
  'application/vnd.oasis.opendocument.text',
  'application/vnd.oasis.opendocument.spreadsheet',
  // Images.
  'image/png',
  'image/jpeg',
  'image/gif',
  'image/webp',
  'image/svg+xml',
  // Recordings: the agent's default kinds take them (`DEFAULT_UPLOADS`).
  'audio/mpeg',
  'audio/wav',
  'audio/webm',
  'audio/ogg',
  'audio/mp4',
];

/** The extensions taken unless the chat says, the same kinds by name. */
export const DEFAULT_ACCEPTED_EXTENSIONS: readonly string[] = [
  // Text and code.
  '.txt',
  '.md',
  '.markdown',
  '.csv',
  '.tsv',
  '.json',
  '.jsonl',
  '.yaml',
  '.yml',
  '.xml',
  '.html',
  '.htm',
  '.css',
  '.js',
  '.mjs',
  '.jsx',
  '.ts',
  '.tsx',
  '.py',
  '.ipynb',
  '.sql',
  '.sh',
  '.log',
  // Documents.
  '.pdf',
  '.docx',
  '.xlsx',
  '.pptx',
  '.odt',
  '.ods',
  // Images.
  '.png',
  '.jpg',
  '.jpeg',
  '.gif',
  '.webp',
  '.svg',
  // Recordings.
  '.mp3',
  '.wav',
  '.weba',
  '.ogg',
  '.m4a',
];

/** The chat's limits on the files attached, every one said. */
export type PromptFileLimits = {
  /** The largest file, in bytes. */
  maxFileSize: number;
  /** The most the files of one message weigh together, in bytes. */
  maxTotalFileSize: number;
  /** The media types taken (`image/*` takes a family); none: by extension only. */
  acceptedMimeTypes: readonly string[];
  /** The extensions taken, with or without their dot; none: by type only. */
  acceptedExtensions: readonly string[];
};

/** The limits unless the chat says otherwise. */
export const DEFAULT_PROMPT_FILE_LIMITS: PromptFileLimits = {
  maxFileSize: DEFAULT_MAX_FILE_SIZE,
  maxTotalFileSize: DEFAULT_MAX_TOTAL_FILE_SIZE,
  acceptedMimeTypes: DEFAULT_ACCEPTED_MIME_TYPES,
  acceptedExtensions: DEFAULT_ACCEPTED_EXTENSIONS,
};

/** The limits the chat says, the defaults for what it does not. */
export const promptFileLimits = (
  said: Partial<PromptFileLimits> = {},
): PromptFileLimits => ({
  maxFileSize: said.maxFileSize ?? DEFAULT_MAX_FILE_SIZE,
  maxTotalFileSize: said.maxTotalFileSize ?? DEFAULT_MAX_TOTAL_FILE_SIZE,
  acceptedMimeTypes: said.acceptedMimeTypes ?? DEFAULT_ACCEPTED_MIME_TYPES,
  acceptedExtensions: said.acceptedExtensions ?? DEFAULT_ACCEPTED_EXTENSIONS,
});

/** An extension as compared: lowercase, with its dot. */
const dotted = (extension: string): string => {
  const lower = extension.trim().toLowerCase();
  return lower.startsWith('.') ? lower : `.${lower}`;
};

/** A file's extension, lowercase with its dot; `''` when it has none. */
export function fileExtension(name: string): string {
  const dot = name.lastIndexOf('.');
  return dot > 0 && dot < name.length - 1 ? name.slice(dot).toLowerCase() : '';
}

/**
 * Whether the limits take a file's kind. Both its type and its name are
 * read: taken when its media type is one accepted, or its extension is.
 * A browser that gives no type (or a generic one) leaves it to the
 * extension; a file with no extension is taken by its type alone. With
 * neither list said, every kind is taken.
 */
export function kindAccepted(
  file: { name: string; type: string },
  limits: Pick<PromptFileLimits, 'acceptedMimeTypes' | 'acceptedExtensions'>,
): boolean {
  const { acceptedMimeTypes, acceptedExtensions } = limits;
  if (acceptedMimeTypes.length === 0 && acceptedExtensions.length === 0) {
    return true;
  }
  if (
    file.type &&
    acceptedMimeTypes.some(type =>
      kindTakes(type, { name: '', type: file.type }),
    )
  ) {
    return true;
  }
  const extension = fileExtension(file.name);
  return (
    extension !== '' &&
    acceptedExtensions.some(each => dotted(each) === extension)
  );
}

/** The `accept` of the file input: the types and extensions taken. */
export const limitsAccept = (
  limits: Pick<PromptFileLimits, 'acceptedMimeTypes' | 'acceptedExtensions'>,
): string =>
  [...limits.acceptedMimeTypes, ...limits.acceptedExtensions.map(dotted)].join(
    ',',
  );

/** A size in words, for a refusal: bytes, KB or MB. */
export function bytesInWords(size: number): string {
  if (size < 1024) {
    return `${size} B`;
  }
  if (size < MB) {
    return `${(size / 1024).toFixed(1)} KB`;
  }
  const mb = size / MB;
  return `${Number.isInteger(mb) ? mb : mb.toFixed(1)} MB`;
}

/** Why a file was refused by the chat's limits. */
export type FileLimitRefusal = {
  /** Too large alone, too much together, or not a kind taken. */
  reason: 'too-large' | 'too-much-together' | 'not-accepted';
  /** The file refused; none when the files together are too much. */
  name?: string;
  /** Its size, or the files' together, in bytes. */
  size: number;
  /** The limit it went past, in bytes; none for a kind not taken. */
  limit?: number;
  /** The sentence the chip says. */
  message: string;
};

/**
 * Why files chosen are refused by the chat's limits, with those held
 * already, or `null` when they are all taken. The first file refused is
 * said; nothing chosen is attached when one is refused.
 */
export function limitsRefusal(
  held: readonly { size: number }[],
  chosen: readonly { name: string; type: string; size: number }[],
  limits: PromptFileLimits,
): FileLimitRefusal | null {
  for (const file of chosen) {
    if (file.size > limits.maxFileSize) {
      return {
        reason: 'too-large',
        name: file.name,
        size: file.size,
        limit: limits.maxFileSize,
        message: `${file.name} is too large: ${bytesInWords(file.size)}, ${bytesInWords(limits.maxFileSize)} at most per file.`,
      };
    }
    if (!kindAccepted(file, limits)) {
      const kind = file.type || fileExtension(file.name) || 'no type';
      return {
        reason: 'not-accepted',
        name: file.name,
        size: file.size,
        message: `${file.name} is not a kind of file this chat takes (${kind}).`,
      };
    }
  }
  const total = [...held, ...chosen].reduce((sum, file) => sum + file.size, 0);
  if (total > limits.maxTotalFileSize) {
    return {
      reason: 'too-much-together',
      size: total,
      limit: limits.maxTotalFileSize,
      message: `The files attached are too large together: ${bytesInWords(total)}, ${bytesInWords(limits.maxTotalFileSize)} at most with one message.`,
    };
  }
  return null;
}
