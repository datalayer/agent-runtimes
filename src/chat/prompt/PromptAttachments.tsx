/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Files attached in the composer, sent with the next message.
 *
 * A paper clip beside the send button picks files — several at once —
 * and a file dropped on the prompt or pasted in it is attached as well.
 * Each file attached is a chip above the typing: its name, cut short when
 * long, a tooltip with its whole name, type and size, and a button that
 * removes it before the message is sent. What the agent does not take
 * (`filesRefusal`: its kinds, each one's largest size, how many at once,
 * 25 MB together) is refused in a sentence and never read. The files held
 * go with the next message (`take`) and the chips clear.
 *
 * The rules are the agent's (`interface.uploads`), else the default kinds
 * (`DEFAULT_UPLOADS`); the runtime holds the files to them again.
 *
 * @module chat/prompt/PromptAttachments
 */

import {
  useCallback,
  useMemo,
  useRef,
  useState,
  type ClipboardEvent,
  type DragEvent,
  type JSX,
} from 'react';
import { IconButton, Text, Tooltip } from '@primer/react';
import { FileIcon, PaperclipIcon, XIcon } from '@primer/octicons-react';
import { Box } from '@datalayer/primer-addons';
import type { AgentUploadsSpec } from '../../types/agentspecs';
import {
  readFile,
  type GivenFile,
} from '../../components/a2ui/datalayer/FileUpload';
import {
  holdFiles,
  uploadsAccept,
  uploadsInWords,
} from '../../agents/agents/uploads';

/** What the composer holds to send, and how to change it. */
export type PromptAttachments = {
  /** The files held for the next message. */
  files: readonly GivenFile[];
  /** Why the last files chosen were refused; none when they were taken. */
  refused: string | null;
  /** What the agent takes. */
  uploads: AgentUploadsSpec;
  /** Files chosen, dropped or pasted: held, or refused in a sentence. */
  choose: (chosen: readonly File[]) => Promise<void>;
  /** A file held, removed before the message is sent. */
  remove: (file: GivenFile) => void;
  /** The files held, for the message sent now: let go here. */
  take: () => GivenFile[];
};

/**
 * The composer's attachments for an agent named `name`, taking `uploads`;
 * none when the chat cannot carry a file (`uploads` null).
 */
export function usePromptAttachments(
  name: string,
  uploads: AgentUploadsSpec | null,
  read: (file: File) => Promise<GivenFile> = readFile,
): PromptAttachments | undefined {
  const [held, setHeld] = useState<{
    files: GivenFile[];
    refused: string | null;
  }>({ files: [], refused: null });
  // What `take` reads: the files held now, whatever render it is called from.
  const heldRef = useRef(held);
  heldRef.current = held;
  const keep = useCallback((next: typeof held) => {
    heldRef.current = next;
    setHeld(next);
  }, []);
  const choose = useCallback(
    async (chosen: readonly File[]) => {
      if (!uploads || chosen.length === 0) {
        return;
      }
      keep(await holdFiles(name, uploads, heldRef.current.files, chosen, read));
    },
    [name, uploads, read, keep],
  );
  const remove = useCallback(
    (file: GivenFile) =>
      keep({
        files: heldRef.current.files.filter(kept => kept !== file),
        refused: null,
      }),
    [keep],
  );
  const take = useCallback(() => {
    const files = heldRef.current.files;
    if (files.length > 0 || heldRef.current.refused) {
      keep({ files: [], refused: null });
    }
    return files;
  }, [keep]);
  return useMemo(
    () =>
      uploads
        ? {
            files: held.files,
            refused: held.refused,
            uploads,
            choose,
            remove,
            take,
          }
        : undefined,
    [uploads, held, choose, remove, take],
  );
}

/** A size in words: bytes, KB or MB. */
export function sizeInWords(size: number): string {
  if (size < 1024) {
    return `${size} B`;
  }
  if (size < 1024 * 1024) {
    return `${(size / 1024).toFixed(1)} KB`;
  }
  return `${(size / (1024 * 1024)).toFixed(1)} MB`;
}

/** What a chip's tooltip says of a file: its whole name, its type, its size. */
export const fileDetails = (file: {
  name: string;
  type: string;
  size: number;
}): string =>
  `${file.name} — ${file.type || 'unknown type'}, ${sizeInWords(file.size)}`;

/** A file as a chip: its name, cut short, its details on hover. */
export function FileChip({
  file,
  onRemove,
}: {
  file: { name: string; type: string; size: number };
  /** Without it, the chip only says the file (a message sent). */
  onRemove?: () => void;
}): JSX.Element {
  return (
    <Box
      data-file-chip=""
      display="inline-flex"
      alignItems="center"
      gap={1}
      pl={2}
      pr={onRemove ? 0 : 2}
      py={onRemove ? 0 : '2px'}
      maxWidth="100%"
      border="1px solid"
      borderColor="border.default"
      borderRadius={2}
      bg="canvas.subtle"
      fontSize={0}
    >
      <Tooltip text={fileDetails(file)} direction="n">
        <Box
          as="button"
          type="button"
          display="inline-flex"
          alignItems="center"
          gap={1}
          minWidth={0}
          p={0}
          border="none"
          bg="transparent"
          color="fg.default"
          fontSize={0}
          sx={{ cursor: 'default', font: 'inherit' }}
        >
          <FileIcon size={12} aria-hidden="true" />
          <Text
            data-file-name=""
            sx={{
              maxWidth: 180,
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              whiteSpace: 'nowrap',
            }}
          >
            {file.name}
          </Text>
        </Box>
      </Tooltip>
      {onRemove ? (
        <IconButton
          icon={XIcon}
          size="small"
          variant="invisible"
          aria-label={`Remove ${file.name}`}
          onClick={onRemove}
        />
      ) : null}
    </Box>
  );
}

/** The paper clip: picks files to attach. */
export function PromptAttachButton({
  attachments,
  disabled = false,
}: {
  attachments: PromptAttachments;
  disabled?: boolean;
}): JSX.Element {
  const input = useRef<HTMLInputElement>(null);
  const said = `Attach files. ${uploadsInWords(attachments.uploads)}`;
  return (
    <>
      <IconButton
        icon={PaperclipIcon}
        size="small"
        variant="invisible"
        aria-label={said}
        disabled={disabled}
        onClick={() => input.current?.click()}
      />
      <input
        ref={input}
        type="file"
        hidden
        multiple={attachments.uploads.maxFiles > 1}
        accept={uploadsAccept(attachments.uploads)}
        aria-label="Attach files"
        data-prompt-attach=""
        onChange={event => {
          const chosen = Array.from(event.target.files ?? []);
          event.target.value = '';
          void attachments.choose(chosen);
        }}
      />
    </>
  );
}

/** The files attached, as chips, and why the last were refused. */
export function PromptAttachedFiles({
  attachments,
}: {
  attachments: PromptAttachments;
}): JSX.Element | null {
  if (attachments.files.length === 0 && !attachments.refused) {
    return null;
  }
  return (
    <Box
      data-prompt-attachments=""
      display="flex"
      flexWrap="wrap"
      alignItems="center"
      gap={1}
      width="100%"
      aria-label="Files attached"
    >
      {attachments.files.map((file, index) => (
        <FileChip
          key={`${file.name}-${index}`}
          file={file}
          onRemove={() => attachments.remove(file)}
        />
      ))}
      {attachments.refused ? (
        <Text role="alert" sx={{ fontSize: 0, color: 'danger.fg' }}>
          {attachments.refused}
        </Text>
      ) : null}
    </Box>
  );
}

/**
 * What the prompt does with a file dropped on it or pasted in it: attaches
 * it. Pasted words stay the editor's.
 */
export function attachOnDropAndPaste(attachments: PromptAttachments) {
  return {
    onDragOver: (event: DragEvent) => {
      if (Array.from(event.dataTransfer?.types ?? []).includes('Files')) {
        event.preventDefault();
      }
    },
    onDrop: (event: DragEvent) => {
      const files = Array.from(event.dataTransfer?.files ?? []);
      if (files.length > 0) {
        event.preventDefault();
        void attachments.choose(files);
      }
    },
    // Before the editor's own: a pasted file is attached, never written.
    onPasteCapture: (event: ClipboardEvent) => {
      const files = Array.from(event.clipboardData?.files ?? []);
      if (files.length > 0) {
        event.preventDefault();
        event.stopPropagation();
        void attachments.choose(files);
      }
    },
  };
}
