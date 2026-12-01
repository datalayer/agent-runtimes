/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The Configuration tab's parts (the user, 29 November 2026): one card per
 * concern — its icon in its tone, its title, a sentence on what it is for and
 * how many it holds — with the rows it lists, each read at a glance and
 * opened in place to be changed, and the one action an empty card offers.
 *
 * Theme tokens only, and the builder's two colours (T-14, T-17): the accent,
 * for its glyph and what is chosen, and a verdict's, read from `tones`, for
 * what is wrong. The cards are told apart by their glyphs and by the picture
 * each draws of what a person sees, not by colours of their own.
 *
 * @module agents/composer/ConfigCard
 */

import type { FormEvent, JSX, KeyboardEvent, ReactNode } from 'react';
import { useEffect, useId, useRef, useState } from 'react';
import {
  Button,
  CounterLabel,
  Flash,
  Heading,
  IconButton,
  Text,
} from '@primer/react';
import { Box, Card } from '@datalayer/primer-addons';
import {
  ArrowDownIcon,
  ArrowUpIcon,
  CheckIcon,
  PencilIcon,
  PlusIcon,
  TrashIcon,
  type Icon,
} from '@primer/octicons-react';
import { VERDICT_TONES } from './tones';

/**
 * Two columns when the tab is wide enough for two cards of 360px, one
 * otherwise: read from the grid's own width, not the window's, so the
 * cards fold the same beside a docked chat as on a full page.
 */
export const CONFIG_GRID_COLUMNS =
  'repeat(auto-fill, minmax(min(100%, max(360px, calc(50% - 8px))), 1fr))';

/** The grid the cards stand in. */
export function ConfigGrid({
  children,
  label,
}: {
  children: ReactNode;
  label: string;
}): JSX.Element {
  return (
    <Box
      role="group"
      aria-label={label}
      display="grid"
      gridTemplateColumns={CONFIG_GRID_COLUMNS}
      gap={3}
      alignItems="start"
      data-config-grid=""
    >
      {children}
    </Box>
  );
}

export type ConfigCardProps = {
  icon: Icon;
  title: string;
  about: string;
  /** How many it holds; none for a card that holds no list. */
  count?: number;
  /** The most it holds, said beside the count. */
  max?: number;
  /** Why the last change was refused, said in the card it was made in. */
  refusal?: string;
  children: ReactNode;
};

/** A card of the Configuration tab: its head, then what it holds. */
export function ConfigCard({
  icon,
  title,
  about,
  count,
  max,
  refusal,
  children,
}: ConfigCardProps): JSX.Element {
  const id = useId();
  return (
    <Card
      as="section"
      aria-labelledby={id}
      border
      shadow="none"
      p={3}
      gap={3}
      minWidth={0}
      data-config-card={title}
    >
      <Box display="flex" flexDirection="row" alignItems="flex-start" gap={2}>
        <Card.Icon icon={icon} size={32} mb={0} aria-hidden="true" />
        <Box flex={1} minWidth={0}>
          <Box display="flex" flexDirection="row" alignItems="center" gap={2}>
            <Heading as="h4" id={id} sx={{ fontSize: 2, m: 0 }}>
              {title}
            </Heading>
            {count !== undefined ? (
              <CounterLabel
                aria-label={
                  max !== undefined ? `${count} of ${max}` : `${count}`
                }
              >
                {max !== undefined ? `${count}/${max}` : count}
              </CounterLabel>
            ) : null}
          </Box>
          <Text as="p" sx={{ color: 'fg.muted', fontSize: 1, m: 0, mt: 1 }}>
            {about}
          </Text>
        </Box>
      </Box>
      {refusal ? (
        <Flash role="alert" sx={{ py: 2, px: 3 }}>
          {refusal}
        </Flash>
      ) : null}
      {children}
    </Card>
  );
}

/** What a card with nothing in it says, and the one thing to do. */
export function ConfigEmpty({
  says,
  action,
  disabled,
  onAction,
}: {
  says: string;
  action: string;
  disabled: boolean;
  onAction: () => void;
}): JSX.Element {
  return (
    <Box
      display="flex"
      flexDirection="column"
      alignItems="center"
      gap={2}
      p={3}
      border="1px dashed"
      borderColor="border.default"
      borderRadius="medium"
      bg="canvas.subtle"
      textAlign="center"
    >
      <Text as="p" sx={{ color: 'fg.muted', fontSize: 1, m: 0 }}>
        {says}
      </Text>
      <Button
        variant="primary"
        size="small"
        leadingVisual={PlusIcon}
        disabled={disabled}
        onClick={onAction}
      >
        {action}
      </Button>
    </Box>
  );
}

/** The quiet button under a card's rows that opens its add form. */
export function ConfigAddButton({
  label,
  disabled,
  onClick,
}: {
  label: string;
  disabled: boolean;
  onClick: () => void;
}): JSX.Element {
  return (
    <Box>
      <Button
        size="small"
        variant="invisible"
        leadingVisual={PlusIcon}
        disabled={disabled}
        onClick={onClick}
      >
        {label}
      </Button>
    </Box>
  );
}

/** A card's add form: its fields, then Add and Cancel. */
export function ConfigAddForm({
  label,
  submit,
  disabled,
  onSubmit,
  onCancel,
  children,
}: {
  /** The form's name for a screen reader. */
  label: string;
  submit: string;
  disabled: boolean;
  onSubmit: () => void;
  onCancel: () => void;
  children: ReactNode;
}): JSX.Element {
  return (
    <Box
      as="form"
      aria-label={label}
      onSubmit={(event: FormEvent) => {
        event.preventDefault();
        onSubmit();
      }}
      onKeyDown={(event: KeyboardEvent) => {
        if (event.key === 'Escape') {
          event.preventDefault();
          onCancel();
        }
      }}
      display="flex"
      flexDirection="column"
      gap={2}
      p={2}
      borderRadius="medium"
      bg="canvas.subtle"
    >
      {children}
      <Box display="flex" flexDirection="row" gap={2} justifyContent="flex-end">
        <Button type="button" size="small" onClick={onCancel}>
          Cancel
        </Button>
        <Button
          type="submit"
          size="small"
          variant="primary"
          disabled={disabled}
        >
          {submit}
        </Button>
      </Box>
    </Box>
  );
}

/** A Remove button by itself: an option of a mode, say. */
export function ConfigRemove({
  what,
  disabled,
  onRemove,
}: {
  what: string;
  disabled: boolean;
  onRemove: () => void;
}): JSX.Element {
  return (
    <IconButton
      icon={TrashIcon}
      size="small"
      variant="invisible"
      aria-label={`Remove ${what}`}
      disabled={disabled}
      onClick={onRemove}
    />
  );
}

/** The submit button of a small form inside a row. */
export function ConfigSubmit({
  label,
  disabled,
}: {
  label: string;
  disabled: boolean;
}): JSX.Element {
  return (
    <Button
      type="submit"
      size="small"
      leadingVisual={PlusIcon}
      disabled={disabled}
    >
      {label}
    </Button>
  );
}

/** What is wrong with a row, said under it in the Studio's red. */
export function ConfigProblems({
  problems,
}: {
  problems: string[];
}): JSX.Element | null {
  return problems.length ? (
    <Box
      as="ul"
      m={0}
      pl={3}
      color={VERDICT_TONES['Not ready'].fg}
      fontSize={0}
    >
      {problems.map(problem => (
        <li key={problem}>{problem}</li>
      ))}
    </Box>
  ) : null;
}

export type ConfigRowProps = {
  /** The row's name in a sentence: `suggested question 2`, `the command /summarise`. */
  what: string;
  index: number;
  count: number;
  disabled: boolean;
  /** What the row reads as, closed. */
  summary: ReactNode;
  /** Its fields, open; changed as they are typed. */
  editor: ReactNode;
  problems?: string[];
  /** Moved by one place; without it, the row has no Move up or Move down. */
  onMove?: (delta: -1 | 1) => void;
  onRemove: () => void;
  /** Why it cannot be removed, when it cannot. */
  removeDisabled?: boolean;
};

/**
 * One item of a card: closed, its summary with Edit, Move up, Move down and
 * Remove; open, its fields in place under the summary, and Done gives the
 * keyboard back to Edit. A row with a problem says it, open or closed.
 */
export function ConfigRow({
  what,
  index,
  count,
  disabled,
  summary,
  editor,
  problems = [],
  onMove,
  onRemove,
  removeDisabled = false,
}: ConfigRowProps): JSX.Element {
  const [open, setOpen] = useState(false);
  const [refocus, setRefocus] = useState(false);
  const editRef = useRef<HTMLButtonElement | null>(null);
  const fieldsId = useId();
  useEffect(() => {
    if (refocus && !open) {
      editRef.current?.focus();
      setRefocus(false);
    }
  }, [refocus, open]);
  const close = () => {
    setOpen(false);
    setRefocus(true);
  };
  return (
    <Box
      as="li"
      display="flex"
      flexDirection="column"
      gap={2}
      p={2}
      border="1px solid"
      borderColor={
        problems.length
          ? VERDICT_TONES['Not ready'].border
          : open
            ? 'accent.muted'
            : 'border.muted'
      }
      borderRadius="medium"
      bg={open ? 'canvas.subtle' : 'canvas.default'}
      data-config-row={what}
      data-open={open ? '' : undefined}
    >
      <Box display="flex" flexDirection="row" alignItems="center" gap={2}>
        <Box
          flexShrink={0}
          width={20}
          textAlign="center"
          color="fg.muted"
          fontSize={0}
          fontFamily="mono"
          aria-hidden="true"
        >
          {index + 1}
        </Box>
        <Box flex={1} minWidth={0}>
          {summary}
        </Box>
        <Box display="flex" flexDirection="row" gap={0} flexShrink={0}>
          <IconButton
            ref={editRef}
            icon={open ? CheckIcon : PencilIcon}
            size="small"
            variant="invisible"
            aria-label={open ? `Done with ${what}` : `Edit ${what}`}
            aria-expanded={open}
            aria-controls={fieldsId}
            onClick={() => (open ? close() : setOpen(true))}
          />
          {onMove ? (
            <>
              <IconButton
                icon={ArrowUpIcon}
                size="small"
                variant="invisible"
                aria-label={`Move ${what} up`}
                disabled={disabled || index === 0}
                onClick={() => onMove(-1)}
              />
              <IconButton
                icon={ArrowDownIcon}
                size="small"
                variant="invisible"
                aria-label={`Move ${what} down`}
                disabled={disabled || index === count - 1}
                onClick={() => onMove(1)}
              />
            </>
          ) : null}
          <IconButton
            icon={TrashIcon}
            size="small"
            variant="invisible"
            aria-label={`Remove ${what}`}
            disabled={disabled || removeDisabled}
            onClick={onRemove}
          />
        </Box>
      </Box>
      <Box
        id={fieldsId}
        hidden={!open}
        display={open ? 'flex' : 'none'}
        flexDirection="column"
        gap={2}
        pl={open ? '28px' : 0}
        onKeyDown={(event: KeyboardEvent) => {
          if (event.key === 'Escape') {
            event.preventDefault();
            close();
          }
        }}
      >
        {open ? editor : null}
      </Box>
      <ConfigProblems problems={problems} />
    </Box>
  );
}

/** The rows of a card, a list for a screen reader. */
export function ConfigRows({
  label,
  children,
}: {
  label: string;
  children: ReactNode;
}): JSX.Element {
  return (
    <Box
      as="ul"
      aria-label={label}
      m={0}
      p={0}
      display="flex"
      flexDirection="column"
      gap={2}
      sx={{ listStyle: 'none' }}
    >
      {children}
    </Box>
  );
}

/** A card's picture of what a person sees: drawn from its rows, read by no screen reader. */
export function ConfigPreview({
  label,
  children,
}: {
  label: string;
  children: ReactNode;
}): JSX.Element {
  return (
    <Box
      aria-hidden="true"
      p={2}
      borderRadius="medium"
      bg="canvas.inset"
      data-config-preview=""
    >
      <Text
        as="div"
        sx={{
          fontSize: 0,
          color: 'fg.muted',
          textTransform: 'uppercase',
          letterSpacing: '0.06em',
          mb: 2,
        }}
      >
        {label}
      </Text>
      {children}
    </Box>
  );
}
