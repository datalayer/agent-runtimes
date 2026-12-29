/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A file a person gives, read and checked as the File upload block reads it:
 * apart from the block (`FileUpload`), so that the composer's attachments
 * read files without loading A2UI's renderer.
 *
 * @module components/a2ui/datalayer/givenFile
 */

import { acceptsFile } from '../../../agents/agents/uploads';

/** A file as the agent receives it. */
export type GivenFile = {
  name: string;
  type: string;
  size: number;
  data_url: string;
};

/**
 * Why a file is refused, or `null` when it is taken: its kinds are
 * extensions (`.csv`), media types (`application/pdf`) or families
 * (`image/*`), as the Agentspec's uploads say them.
 */
export function refusal(
  file: Pick<File, 'name' | 'size'> & { type?: string },
  accept: string[] | undefined,
  maxMb: number,
): string | null {
  if (!acceptsFile(accept, { name: file.name, type: file.type ?? '' })) {
    return `${file.name} is not one it takes (${(accept ?? []).join(', ')}).`;
  }
  if (file.size > maxMb * 1024 * 1024) {
    return `${file.name} is larger than ${maxMb} MB.`;
  }
  return null;
}

/** A file as the agent receives it: its content as a data URL. */
export const readFile = (file: File): Promise<GivenFile> =>
  new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () =>
      resolve({
        name: file.name,
        type: file.type,
        size: file.size,
        data_url: String(reader.result),
      });
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(file);
  });
