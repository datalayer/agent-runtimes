/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The accounting buttons on one line over the composer. The line scrolls
 * sideways when the chat is narrow, so the composer keeps its place on a
 * phone; a pressed button keeps the keyboard's focus while the agent answers.
 *
 * @module agents/plugins/accounting-actions/ActionBar
 */

import type { ComponentType, JSX } from 'react';
import { Fragment } from 'react';
import { Button } from '@primer/react';
import {
  AlertIcon,
  CalendarIcon,
  ChecklistIcon,
  ClockIcon,
  CreditCardIcon,
  FileIcon,
  OrganizationIcon,
  PeopleIcon,
  QuestionIcon,
  SearchIcon,
} from '@primer/octicons-react';
import { Box } from '@datalayer/primer-addons';
import type { AccountingAction, ActionIconName } from './actions';

export const ACTION_ICON: Record<
  ActionIconName,
  ComponentType<{ size?: number }>
> = {
  alert: AlertIcon,
  calendar: CalendarIcon,
  checklist: ChecklistIcon,
  clock: ClockIcon,
  'credit-card': CreditCardIcon,
  file: FileIcon,
  organization: OrganizationIcon,
  people: PeopleIcon,
  question: QuestionIcon,
  search: SearchIcon,
};

export function ActionBar({
  label,
  actions,
  busy = false,
  onAsk,
}: {
  /** Its name for a screen reader. */
  label: string;
  actions: readonly AccountingAction[];
  /** The agent is answering: it takes no other request. */
  busy?: boolean;
  onAsk: (action: AccountingAction) => void;
}): JSX.Element | null {
  if (actions.length === 0) {
    return null;
  }
  return (
    <Box
      role="group"
      aria-label={label}
      data-accounting-actions=""
      display="flex"
      alignItems="center"
      width="100%"
      maxWidth={920}
      mx="auto"
      px={2}
      py={2}
      overflowX="auto"
      sx={{
        gap: 2,
        minWidth: 0,
        overscrollBehaviorX: 'contain',
        scrollbarWidth: 'none',
        '&::-webkit-scrollbar': { display: 'none' },
        '& button': { flexShrink: 0 },
        '& button[aria-disabled="true"]': { opacity: 0.5, cursor: 'default' },
        // A finger needs more room than a pointer.
        '@media (pointer: coarse)': { '& button': { minHeight: 40 } },
      }}
    >
      {actions.map((action, index) => (
        <Fragment key={action.id}>
          {index > 0 && actions[index - 1].group !== action.group ? (
            <Box
              aria-hidden="true"
              width="1px"
              height={16}
              bg="border.default"
              flexShrink={0}
            />
          ) : null}
          <Button
            size="small"
            leadingVisual={ACTION_ICON[action.icon]}
            // Not `disabled`, which would drop the keyboard's focus at each press.
            aria-disabled={busy || undefined}
            data-accounting-action={action.id}
            onClick={() => {
              if (!busy) {
                onAsk(action);
              }
            }}
          >
            {action.label}
          </Button>
        </Fragment>
      ))}
    </Box>
  );
}
