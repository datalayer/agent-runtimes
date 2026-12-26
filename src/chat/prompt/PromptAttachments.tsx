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
 * The rules are the chat's own first (`PromptFileLimits`: the largest file,
 * the most together, the kinds by type or extension — `ChatBase`'s
 * `maxFileSize`, `maxTotalFileSize`, `acceptedMimeTypes`,
 * `acceptedExtensions`), then the agent's (`interface.uploads`, else the
 * default kinds `DEFAULT_UPLOADS`), which the runtime holds the files to
 * again. A refusal is a chip that flashes, then stays until it is dismissed
 * or the next files are taken.
 *
 * Picked, dropped from the system or pasted, the files go the same way:
 * `choose`. While files are dragged over the prompt it says it takes them
 * (`usePromptDrop`, `PromptDropZone`); a drag of words is left to the editor.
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
import {
  AlertIcon,
  FileIcon,
  PaperclipIcon,
  XIcon,
} from '@primer/octicons-react';
import { Box, Card } from '@datalayer/primer-addons';
import type { AgentUploadsSpec } from '../../types/agentspecs';
import {
  readFile,
  type GivenFile,
} from '../../components/a2ui/datalayer/FileUpload';
import { holdFiles, uploadsInWords } from '../../agents/agents/uploads';
import {
  limitsAccept,
  limitsRefusal,
  promptFileLimits,
  type PromptFileLimits,
} from './promptFileLimits';

/** What the composer holds to send, and how to change it. */
export type PromptAttachments = {
  /** The files held for the next message. */
  files: readonly GivenFile[];
  /** Why the last files chosen were refused; none when they were taken. */
  refused: string | null;
  /** How many refusals so far: a new one flashes its chip again. */
  refusals: number;
  /** What the agent takes. */
  uploads: AgentUploadsSpec;
  /** The chat's own limits, every one said. */
  limits: PromptFileLimits;
  /** Files chosen, dropped or pasted: held, or refused in a sentence. */
  choose: (chosen: readonly File[]) => Promise<void>;
  /** A file held, removed before the message is sent. */
  remove: (file: GivenFile) => void;
  /** The refusal shown, dismissed. */
  dismiss: () => void;
  /** The files held, for the message sent now: let go here. */
  take: () => GivenFile[];
};

type Held = { files: GivenFile[]; refused: string | null; refusals: number };

/**
 * The composer's attachments for an agent named `name`, taking `uploads`;
 * none when the chat cannot carry a file (`uploads` null). `limits` are the
 * chat's own (`promptFileLimits`: the defaults for what it does not say).
 */
export function usePromptAttachments(
  name: string,
  uploads: AgentUploadsSpec | null,
  read: (file: File) => Promise<GivenFile> = readFile,
  said: Partial<PromptFileLimits> = {},
): PromptAttachments | undefined {
  const {
    maxFileSize,
    maxTotalFileSize,
    acceptedMimeTypes,
    acceptedExtensions,
  } = said;
  const limits = useMemo(
    () =>
      promptFileLimits({
        maxFileSize,
        maxTotalFileSize,
        acceptedMimeTypes,
        acceptedExtensions,
      }),
    [maxFileSize, maxTotalFileSize, acceptedMimeTypes, acceptedExtensions],
  );
  const [held, setHeld] = useState<Held>({
    files: [],
    refused: null,
    refusals: 0,
  });
  // What `take` reads: the files held now, whatever render it is called from.
  const heldRef = useRef(held);
  heldRef.current = held;
  const keep = useCallback((next: Held) => {
    heldRef.current = next;
    setHeld(next);
  }, []);
  const choose = useCallback(
    async (chosen: readonly File[]) => {
      if (!uploads || chosen.length === 0) {
        return;
      }
      const before = heldRef.current;
      // The chat's limits first: nothing too large is ever read.
      const refusal = limitsRefusal(before.files, chosen, limits);
      if (refusal) {
        keep({
          files: before.files,
          refused: refusal.message,
          refusals: before.refusals + 1,
        });
        return;
      }
      const next = await holdFiles(name, uploads, before.files, chosen, read);
      keep({
        ...next,
        refusals: next.refused ? before.refusals + 1 : before.refusals,
      });
    },
    [name, uploads, read, keep, limits],
  );
  const remove = useCallback(
    (file: GivenFile) =>
      keep({
        ...heldRef.current,
        files: heldRef.current.files.filter(kept => kept !== file),
        refused: null,
      }),
    [keep],
  );
  const dismiss = useCallback(
    () => keep({ ...heldRef.current, refused: null }),
    [keep],
  );
  const take = useCallback(() => {
    const files = heldRef.current.files;
    if (files.length > 0 || heldRef.current.refused) {
      keep({ ...heldRef.current, files: [], refused: null });
    }
    return files;
  }, [keep]);
  return useMemo(
    () =>
      uploads
        ? {
            files: held.files,
            refused: held.refused,
            refusals: held.refusals,
            uploads,
            limits,
            choose,
            remove,
            dismiss,
            take,
          }
        : undefined,
    [uploads, limits, held, choose, remove, dismiss, take],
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
    <Card
      border
      shadow="none"
      variant="subtle"
      data-file-chip=""
      display="inline-flex"
      flexDirection="row"
      alignItems="center"
      gap={1}
      pl={2}
      pr={onRemove ? 0 : 2}
      py={onRemove ? 0 : '2px'}
      maxWidth="100%"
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
    </Card>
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
        accept={limitsAccept(attachments.limits)}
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

/**
 * The refusal chip's flash: three pulses of the danger tone, 1.2 s in all,
 * then still; none for a reader who asked for less motion.
 */
export const REFUSAL_FLASH = {
  '@keyframes dla-prompt-refusal-flash': {
    '0%, 100%': {},
    '50%': {
      backgroundColor: 'var(--bgColor-danger-muted)',
      borderColor: 'var(--borderColor-danger-emphasis)',
    },
  },
  animation: 'dla-prompt-refusal-flash 400ms ease-in-out 3',
  '@media (prefers-reduced-motion: reduce)': { animation: 'none' },
} as const;

/**
 * Why the last files were refused, as a chip in the danger tone: it flashes
 * a few times when it comes (not for a reader who asked for less motion),
 * then stays until dismissed or the next files are taken.
 */
export function RefusalChip({
  message,
  onDismiss,
}: {
  message: string;
  onDismiss: () => void;
}): JSX.Element {
  return (
    <Card
      border
      shadow="none"
      variant="danger"
      data-refusal-chip=""
      display="inline-flex"
      flexDirection="row"
      alignItems="center"
      gap={1}
      pl={2}
      pr={0}
      maxWidth="100%"
      fontSize={0}
      color="danger.fg"
      sx={REFUSAL_FLASH}
    >
      <AlertIcon size={12} aria-hidden="true" />
      <Text role="alert" sx={{ fontSize: 0, minWidth: 0 }}>
        {message}
      </Text>
      <IconButton
        icon={XIcon}
        size="small"
        variant="invisible"
        aria-label="Dismiss"
        onClick={onDismiss}
      />
    </Card>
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
        <RefusalChip
          // Another refusal is another chip: it flashes again.
          key={attachments.refusals}
          message={attachments.refused}
          onDismiss={attachments.dismiss}
        />
      ) : null}
    </Box>
  );
}

/** Whether a drag carries files from the system, not words. */
export const dragsFiles = (event: Pick<DragEvent, 'dataTransfer'>): boolean =>
  Array.from(event.dataTransfer?.types ?? []).includes('Files');

/**
 * What the prompt does with a file dropped on it or pasted in it: attaches
 * it, as the paper clip does (`choose`). Words dragged or pasted stay the
 * editor's. `onDragging` is told while files are over the prompt.
 */
export function attachOnDropAndPaste(
  attachments: PromptAttachments,
  onDragging?: (dragging: boolean) => void,
) {
  return {
    onDragOver: (event: DragEvent) => {
      if (dragsFiles(event)) {
        event.preventDefault();
        if (event.dataTransfer) {
          event.dataTransfer.dropEffect = 'copy';
        }
        onDragging?.(true);
      }
    },
    onDragLeave: (event: DragEvent) => {
      // Leaving for one of its own children is still over the prompt.
      const into = event.relatedTarget as Node | null;
      if (!into || !(event.currentTarget as Node).contains(into)) {
        onDragging?.(false);
      }
    },
    onDrop: (event: DragEvent) => {
      onDragging?.(false);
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

/**
 * The prompt's drop, paste and drag state: `handlers` go on the element
 * files are dropped on, `dragging` says files are over it now. No handlers
 * when there is nowhere to attach (`attachments` undefined).
 */
export function usePromptDrop(attachments: PromptAttachments | undefined): {
  dragging: boolean;
  handlers: ReturnType<typeof attachOnDropAndPaste> | Record<string, never>;
} {
  const [dragging, setDragging] = useState(false);
  const handlers = useMemo(
    () => (attachments ? attachOnDropAndPaste(attachments, setDragging) : {}),
    [attachments],
  );
  return { dragging: Boolean(attachments) && dragging, handlers };
}

/**
 * What the prompt shows while files are dragged over it: a dashed card in
 * the accent tone over the whole prompt, saying they will be attached. It
 * lets the drop through to the prompt beneath (no pointer events); the
 * element it covers is `position: relative`.
 */
export function PromptDropZone({
  attachments,
}: {
  attachments: PromptAttachments;
}): JSX.Element {
  return (
    <Card
      border
      dashed
      shadow="none"
      variant="accent"
      data-prompt-drop-zone=""
      aria-hidden="true"
      position="absolute"
      top={0}
      right={0}
      bottom={0}
      left={0}
      zIndex={1}
      display="flex"
      flexDirection="column"
      alignItems="center"
      justifyContent="center"
      gap={1}
      p={2}
      color="accent.fg"
      sx={{ pointerEvents: 'none' }}
    >
      <Box display="flex" alignItems="center" gap={2}>
        <PaperclipIcon size={16} />
        <Text sx={{ fontWeight: 'semibold', fontSize: 1 }}>
          Drop files to attach
        </Text>
      </Box>
      <Text sx={{ fontSize: 0, color: 'fg.muted', textAlign: 'center' }}>
        {uploadsInWords(attachments.uploads)}
      </Text>
    </Card>
  );
}
