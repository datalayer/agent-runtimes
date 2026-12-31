/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A session's mode, wherever a session is shown: its mark and its name
 * (*Team mode*, *Session mode*), and on hover and to a screen reader what it
 * is in a line. The mode says what an invited agent reads, so it is said
 * beside a session's name, in its information, in its row of a list and in
 * its invites. It rides on what was already read of the session: nothing is
 * asked for it.
 *
 * @module chat/base/SessionModeLabel
 */

import type { JSX } from 'react';
import { CommentDiscussionIcon, PeopleIcon } from '@primer/octicons-react';
import {
  modeDescribed,
  modeSaid,
  type SessionMode,
} from '../../portable/sessionInfo';

/** Each mode's mark. */
export const SESSION_MODE_ICONS = {
  team: PeopleIcon,
  session: CommentDiscussionIcon,
} as const satisfies Record<SessionMode, unknown>;

/**
 * A session's mode as a small label. `compact` draws the mark alone (a
 * narrow title bar); its name and its line are still said to a screen
 * reader and on hover.
 */
export function SessionModeLabel({
  mode,
  compact = false,
  size = 12,
}: {
  mode: SessionMode;
  compact?: boolean;
  /** The mark's size, in pixels. */
  size?: number;
}): JSX.Element {
  const Icon = SESSION_MODE_ICONS[mode];
  const label = modeSaid(mode);
  const description = modeDescribed(mode);
  return (
    <span
      role="img"
      aria-label={`${label}: ${description}`}
      title={compact ? `${label}: ${description}` : description}
      data-session-mode={mode}
      style={{
        display: 'inline-flex',
        alignItems: 'center',
        gap: 4,
        flexShrink: 0,
        padding: compact ? 0 : '0 6px',
        border: compact
          ? 'none'
          : '1px solid var(--borderColor-default, var(--color-border-default))',
        borderRadius: 999,
        fontSize: 12,
        lineHeight: '18px',
        whiteSpace: 'nowrap',
        color: 'var(--fgColor-muted, var(--color-fg-muted))',
      }}
    >
      <Icon size={size} />
      {compact ? null : <span aria-hidden="true">{label}</span>}
    </span>
  );
}
