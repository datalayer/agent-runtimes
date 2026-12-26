/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A conversation's files as references.
 *
 * What the page holds of a file it was given — File upload and the composer
 * read it as `{name, type, data_url}` — is uploaded to the agent's
 * runtime before the run that names it (Reactor's `uploadFile`), and the run
 * carries the ref it answers (`forwardedProps.agent.files`): a file's bytes
 * never ride in the run.
 *
 * A chat with no upload route — a runtime's agent over AG-UI at its own
 * address — puts the files in the message itself instead (`inlineContent`),
 * as the runtime's session does for its agent: an image, a recording or a
 * PDF as AG-UI's typed part, its bytes inline, which pydantic-ai gives the
 * model whole; a text file as text, fenced, after the words. Any other file
 * is refused, in a sentence, before anything is sent.
 *
 * @module chat/base/uiFiles
 */

import { isFileRef, type FileRef } from '@datalayer/reactor/ui';

/** How a file is uploaded to the conversation: its ref. */
export type UploadToConversation = (
  file: Blob & { name: string },
) => Promise<FileRef>;

/** A file's bytes from the data URL the page read it as, its media type and base64. */
export function bytesOfDataUrl(
  dataUrl: string,
  name: string,
): { bytes: Uint8Array<ArrayBuffer>; mediaType: string; base64: string } {
  const comma = dataUrl.indexOf(',');
  const head = comma < 0 ? '' : dataUrl.slice(0, comma);
  const body = dataUrl.slice(comma + 1);
  if (!head.startsWith('data:')) {
    throw new Error(`${name} could not be read: it is not a data URL.`);
  }
  const mediaType = head.slice('data:'.length).split(';')[0];
  // Backed by an ArrayBuffer, as Blob takes it (a SharedArrayBuffer-backed view it refuses).
  let bytes: Uint8Array<ArrayBuffer>;
  let base64: string;
  if (head.endsWith(';base64')) {
    base64 = body;
    const binary = atob(body);
    bytes = new Uint8Array(binary.length);
    for (let index = 0; index < binary.length; index += 1) {
      bytes[index] = binary.charCodeAt(index);
    }
  } else {
    bytes = new TextEncoder().encode(decodeURIComponent(body));
    let binary = '';
    for (const byte of bytes) {
      binary += String.fromCharCode(byte);
    }
    base64 = btoa(binary);
  }
  return { bytes, mediaType, base64 };
}

/** A file's bytes from the data URL the page read it as. */
export function blobOfDataUrl(
  dataUrl: string,
  name: string,
  type?: string,
): Blob & { name: string } {
  const { bytes, mediaType } = bytesOfDataUrl(dataUrl, name);
  return Object.assign(new Blob([bytes], { type: type || mediaType }), {
    name,
  });
}

/** A file the page holds: what File upload and the composer read. */
export type HeldFile = {
  name: string;
  type: string;
  size: number;
  data_url: string;
};

/** What a message says of the files sent with it: never their bytes. */
export type SentFileNote = { name: string; type: string; size: number };

/** The kinds of file read as text, besides `text/*` (the runtime's `TEXT_TYPES`). */
const TEXT_TYPES = new Set([
  'application/json',
  'application/xml',
  'application/yaml',
  'application/x-yaml',
  'application/csv',
]);

/** The extensions read as text whatever type the browser gives. */
const TEXT_EXTENSIONS = /\.(csv|tsv|txt|md|json|jsonl|xml|ya?ml|log)$/i;

/** The longest text file a message carries, in characters (the runtime's). */
export const MAX_TEXT_CHARACTERS = 120_000;

/** Whether a file is read as text: the runtime's `is_text`. */
export const isTextFile = (file: { name: string; type: string }): boolean =>
  file.type.startsWith('text/') ||
  TEXT_TYPES.has(file.type) ||
  TEXT_EXTENSIONS.test(file.name);

/** Whether a model is given a file whole: an image, a recording, a PDF. */
export const seenWhole = (type: string): boolean =>
  type.startsWith('image/') ||
  type.startsWith('audio/') ||
  type === 'application/pdf';

/** A file as AG-UI's user message carries it whole: the runtime's `media_part`. */
export type MediaPart = {
  type: 'image' | 'audio' | 'video' | 'document';
  source: { type: 'data'; value: string; mimeType: string };
};

export function mediaPart(mediaType: string, base64: string): MediaPart {
  const kind = mediaType.split('/', 1)[0];
  return {
    type:
      kind === 'image' || kind === 'audio' || kind === 'video'
        ? kind
        : 'document',
    source: { type: 'data', value: base64, mimeType: mediaType },
  };
}

/** A text file in a message, its contents fenced: the runtime's `text_in_words`. */
export function textInWords(file: HeldFile, bytes: Uint8Array): string {
  let text: string;
  try {
    text = new TextDecoder('utf-8', { fatal: true }).decode(bytes);
  } catch {
    throw new Error(`${file.name} is not UTF-8 text.`);
  }
  if (text.length > MAX_TEXT_CHARACTERS) {
    throw new Error(
      `${file.name} is too long to send in a message: ${text.length.toLocaleString('en')} characters, at most ${MAX_TEXT_CHARACTERS.toLocaleString('en')}.`,
    );
  }
  const fence = text.includes('```') ? '~~~~' : '```';
  const body = text.endsWith('\n') ? text.slice(0, -1) : text;
  return `The file ${file.name} (${file.type || 'text'}):\n${fence}\n${body}\n${fence}`;
}

/** An AG-UI user message's content: its words, else its words and parts. */
export type InlineContent =
  string | Array<{ type: 'text'; text: string } | MediaPart>;

/**
 * A message with its files in it, as the runtime's session puts them for its
 * agent: what it is told of each after the words — a text file's
 * contents, that an image, a recording or a PDF is attached — and those
 * its model is given whole beside them.
 *
 * @throws for a file that is neither text nor given whole (its sentence).
 */
export function inlineContent(
  text: string,
  files: readonly HeldFile[],
): InlineContent {
  if (files.length === 0) {
    return text;
  }
  const words: string[] = [];
  const parts: MediaPart[] = [];
  for (const file of files) {
    const { bytes, mediaType, base64 } = bytesOfDataUrl(
      file.data_url,
      file.name,
    );
    const type = file.type || mediaType;
    const asText = isTextFile({ name: file.name, type });
    if (!asText && seenWhole(type)) {
      parts.push(mediaPart(type, base64));
      words.push(`The file ${file.name} (${type}) is attached.`);
    } else if (asText) {
      words.push(textInWords({ ...file, type }, bytes));
    } else {
      throw new Error(
        `${file.name} is not a file an agent is given here: it takes images, recordings and PDFs, and text files.`,
      );
    }
  }
  const said = `${text}\n\n${words.join('\n\n')}`;
  return parts.length > 0 ? [{ type: 'text', text: said }, ...parts] : said;
}

/** The files a run's `forwardedProps` holds, as the page read them. */
export function heldFilesOf(
  forwardedProps: Record<string, unknown> | undefined,
): HeldFile[] {
  const files = (forwardedProps?.agent as { files?: unknown } | undefined)
    ?.files;
  if (!Array.isArray(files)) {
    return [];
  }
  return files.map(given => {
    const held = given as Partial<HeldFile>;
    if (typeof held.name !== 'string' || typeof held.data_url !== 'string') {
      throw new Error('A file given is not one the page read.');
    }
    return {
      name: held.name,
      type: typeof held.type === 'string' ? held.type : '',
      size: typeof held.size === 'number' ? held.size : 0,
      data_url: held.data_url,
    };
  });
}

/** A run's `forwardedProps` without its files: they went in the message. */
export function withoutFiles(
  forwardedProps: Record<string, unknown>,
): Record<string, unknown> | undefined {
  const { files: _files, ...agentProps } = (forwardedProps.agent ??
    {}) as Record<string, unknown>;
  const { agent: _agent, ...rest } = forwardedProps;
  const kept =
    Object.keys(agentProps).length > 0 ? { ...rest, agent: agentProps } : rest;
  return Object.keys(kept).length > 0 ? kept : undefined;
}

/** What a message says of the files sent with it: name, type and size. */
export function sentFileNotes(
  forwardedProps: Record<string, unknown> | undefined,
): SentFileNote[] {
  const files = (forwardedProps?.agent as { files?: unknown } | undefined)
    ?.files;
  if (!Array.isArray(files)) {
    return [];
  }
  return files.flatMap(given => {
    const file = given as {
      name?: unknown;
      type?: unknown;
      media_type?: unknown;
      size?: unknown;
    };
    if (typeof file.name !== 'string') {
      return [];
    }
    const type =
      typeof file.type === 'string'
        ? file.type
        : typeof file.media_type === 'string'
          ? file.media_type
          : '';
    return [
      {
        name: file.name,
        type,
        size: typeof file.size === 'number' ? file.size : 0,
      },
    ];
  });
}

/** Whether a run's `forwardedProps` names files. */
export function namesFiles(
  forwardedProps: Record<string, unknown> | undefined,
): boolean {
  const files = (forwardedProps?.agent as { files?: unknown } | undefined)
    ?.files;
  return Array.isArray(files) && files.length > 0;
}

/**
 * The run's `forwardedProps` with its files uploaded: each file the page
 * holds replaced by the ref its upload answered, a ref kept as it is.
 *
 * @throws for a file that is neither, or an upload refused (its sentence).
 */
export async function withUploadedFiles(
  forwardedProps: Record<string, unknown>,
  upload: UploadToConversation,
): Promise<Record<string, unknown>> {
  const agentProps = forwardedProps.agent as Record<string, unknown>;
  const files = agentProps.files as unknown[];
  const refs: FileRef[] = [];
  for (const given of files) {
    if (isFileRef(given)) {
      refs.push(given);
      continue;
    }
    const held = given as {
      name?: unknown;
      type?: unknown;
      data_url?: unknown;
    };
    if (typeof held.name !== 'string' || typeof held.data_url !== 'string') {
      throw new Error('A file given is neither the page’s nor a ref.');
    }
    refs.push(
      await upload(
        blobOfDataUrl(
          held.data_url,
          held.name,
          typeof held.type === 'string' ? held.type : undefined,
        ),
      ),
    );
  }
  return { ...forwardedProps, agent: { ...agentProps, files: refs } };
}
