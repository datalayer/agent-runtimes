/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A session's title in the chat's title bar, renamed in place: its person
 * clicks it (or the pencil beside it), types, Enter saves and Esc cancels.
 * The new title is shown at once and taken back if the rename is refused,
 * with the refusal's sentence under it; it is not edited again until the
 * rename is answered, and only the latest rename's answer is drawn. Leaving
 * the field saves, but not for its own buttons: Tab reaches "Keep the
 * title". Anybody else sees it read only: the agent's owner and the people
 * it is shared with join a session, and never rename it.
 *
 * @module chat/base/SessionTitleEditor
 */

import {
  useEffect,
  useRef,
  useState,
  type FocusEvent,
  type JSX,
  type KeyboardEvent,
} from 'react';
import { IconButton, Text, TextInput } from '@primer/react';
import { CheckIcon, PencilIcon, XIcon } from '@primer/octicons-react';
import { Box } from '@datalayer/primer-addons';
import { SESSION_TITLE_LIMIT, checkedTitle } from '../../portable/sessionInfo';

/** What a key does while the title is edited. */
export function titleKeyAction(key: string): 'save' | 'cancel' | null {
  if (key === 'Enter') return 'save';
  if (key === 'Escape') return 'cancel';
  return null;
}

/** The words the editor says. */
export const TITLE_EDITOR_WORDS = {
  untitled: 'Untitled session',
  rename: 'Rename this session',
  save: 'Save the title',
  cancel: 'Keep the title',
  label: 'Session title',
  readOnly: 'Only the person who opened this session renames it',
} as const;

export function SessionTitleEditor({
  title,
  rename,
}: {
  /** The session's title; `''` for none yet. */
  title: string;
  /** Renames it; unsaid, the title is read only. Throws the refusal's sentence. */
  rename?: (title: string) => Promise<void>;
}): JSX.Element {
  const [shown, setShown] = useState(title);
  const [draft, setDraft] = useState(title);
  const [editing, setEditing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [refused, setRefused] = useState('');
  const input = useRef<HTMLInputElement>(null);
  // The latest rename: an older one answered late draws nothing.
  const latest = useRef(0);

  // A new title said by the host (another session, a rename elsewhere) is shown.
  useEffect(() => {
    setShown(title);
  }, [title]);

  useEffect(() => {
    if (editing) input.current?.select();
  }, [editing]);

  const start = (): void => {
    if (!rename || saving) return;
    setDraft(shown);
    setRefused('');
    setEditing(true);
  };

  const cancel = (): void => {
    setEditing(false);
    setDraft(shown);
  };

  const save = async (): Promise<void> => {
    if (!rename) return;
    let next: string;
    try {
      next = checkedTitle(draft);
    } catch (wrong) {
      setRefused((wrong as Error).message);
      return;
    }
    setEditing(false);
    if (next === shown) return;
    const before = shown;
    const asked = ++latest.current;
    // Shown at once; taken back if refused.
    setShown(next);
    setSaving(true);
    try {
      await rename(next);
      if (asked === latest.current) setRefused('');
    } catch (refusal) {
      if (asked === latest.current) {
        setShown(before);
        setRefused((refusal as Error)?.message || String(refusal));
      }
    } finally {
      if (asked === latest.current) setSaving(false);
    }
  };

  // Leaving the field for its own buttons is not leaving the editor.
  const onBlur = (event: FocusEvent<HTMLInputElement>): void => {
    const to = event.relatedTarget as Node | null;
    const editor = event.currentTarget.closest(
      '[data-session-title-editor="editing"]',
    );
    if (to && editor?.contains(to)) return;
    void save();
  };

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>): void => {
    const action = titleKeyAction(event.key);
    if (!action) return;
    event.preventDefault();
    event.stopPropagation();
    if (action === 'save') void save();
    else cancel();
  };

  if (editing) {
    return (
      <Box
        display="inline-flex"
        alignItems="center"
        gap={1}
        data-session-title-editor="editing"
      >
        <TextInput
          ref={input}
          size="small"
          value={draft}
          maxLength={SESSION_TITLE_LIMIT}
          aria-label={TITLE_EDITOR_WORDS.label}
          placeholder={TITLE_EDITOR_WORDS.untitled}
          onChange={event => setDraft(event.target.value)}
          onKeyDown={onKeyDown}
          onBlur={onBlur}
          sx={{ width: 220 }}
        />
        <IconButton
          size="small"
          variant="invisible"
          icon={CheckIcon}
          aria-label={TITLE_EDITOR_WORDS.save}
          onMouseDown={event => event.preventDefault()}
          onClick={() => void save()}
        />
        <IconButton
          size="small"
          variant="invisible"
          icon={XIcon}
          aria-label={TITLE_EDITOR_WORDS.cancel}
          onMouseDown={event => event.preventDefault()}
          onClick={cancel}
        />
      </Box>
    );
  }

  return (
    <Box
      display="inline-flex"
      flexDirection="column"
      minWidth={0}
      maxWidth={260}
      data-session-title-editor={rename ? 'renamable' : 'read-only'}
    >
      <Box display="inline-flex" alignItems="center" gap={1} minWidth={0}>
        <Text
          as={rename ? 'button' : 'span'}
          onClick={rename && !saving ? start : undefined}
          disabled={rename ? saving : undefined}
          title={
            rename
              ? TITLE_EDITOR_WORDS.rename
              : shown || TITLE_EDITOR_WORDS.untitled
          }
          aria-busy={saving || undefined}
          sx={{
            all: rename ? 'unset' : undefined,
            fontSize: 1,
            fontWeight: 'semibold',
            color: shown ? 'fg.default' : 'fg.muted',
            fontStyle: shown ? 'normal' : 'italic',
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            whiteSpace: 'nowrap',
            cursor: rename ? 'text' : 'default',
            borderRadius: 1,
            px: 1,
            opacity: saving ? 0.6 : 1,
            transition: 'background-color 120ms ease, opacity 120ms ease',
            ':hover': rename ? { bg: 'neutral.subtle' } : undefined,
            ':focus-visible': rename
              ? { outline: '2px solid', outlineColor: 'accent.fg' }
              : undefined,
          }}
        >
          {shown || TITLE_EDITOR_WORDS.untitled}
        </Text>
        {rename ? (
          <IconButton
            size="small"
            variant="invisible"
            icon={PencilIcon}
            aria-label={TITLE_EDITOR_WORDS.rename}
            onClick={start}
            disabled={saving}
            sx={{ color: 'fg.muted' }}
          />
        ) : null}
      </Box>
      {refused ? (
        <Text role="alert" sx={{ fontSize: 0, color: 'danger.fg', px: 1 }}>
          {refused}
        </Text>
      ) : null}
    </Box>
  );
}
