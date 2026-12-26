/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * EmptyState — Placeholder content shown when the chat has no messages.
 *
 * Supports a custom render function, icon overrides, description text, and
 * clickable suggestion pills. Its icon, name, description and suggestions
 * are each drawn unless the host leaves one out (`emptyState.show`).
 *
 * @module chat/display/EmptyState
 */

import { type KeyboardEvent, type ReactNode } from 'react';
import { Text, LabelGroup, Label, ThemeProvider } from '@primer/react';
import { Box, Card, Truncate } from '@datalayer/primer-addons';
import { AiAgentIcon } from '@datalayer/icons-react';

import type { EmptyStateConfig, Suggestion } from '../../types/chat';
import { groupSuggestions } from './groupSuggestions';
import { useChatWords } from '../ChatLanguage';

export { groupSuggestions } from './groupSuggestions';

/**
 * How wide a suggestion chip stands, in pixels — fixed, not a cap.
 *
 * An opener is a whole request in the words somebody would type, and some
 * are a sentence long — "Explain this notebook cell by cell, as if I am new
 * to Python" — while others are a few words — "Rerun with another model".
 * Sized to their own words, a row of them read as uneven lines of text
 * rather than as one set of options. One width, for every chip and every
 * place that draws them (the empty state below and the page layout's row
 * under the composer); past it the label truncates, and the chip's own
 * title still carries the whole sentence on hover.
 */
export const SUGGESTION_CHIP_WIDTH = 140;

// ---------------------------------------------------------------------------
// Props
// ---------------------------------------------------------------------------

export interface ChatEmptyStateProps {
  /** Empty-state configuration (icon, title, subtitle, render) */
  emptyState?: EmptyStateConfig;
  /** Brand icon override (falls back to AiAgentIcon) */
  brandIcon?: ReactNode;
  /** Description text for the subtitle */
  description: string;
  /** Suggestion pills */
  suggestions?: Suggestion[];
  /** Called when a suggestion is clicked and should be auto-submitted */
  onSuggestionSubmit?: (suggestion: Suggestion) => void;
  /** Called when a suggestion is clicked but should only fill the input */
  onSuggestionFill?: (message: string) => void;
  /** Whether clicking a suggestion auto-submits it */
  submitOnSuggestionClick?: boolean;
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export function ChatEmptyState({
  emptyState,
  brandIcon,
  description,
  suggestions,
  onSuggestionSubmit,
  onSuggestionFill,
  submitOnSuggestionClick = true,
}: ChatEmptyStateProps) {
  const chatText = useChatWords();
  // Custom render takes precedence
  if (emptyState?.render) {
    return <>{emptyState.render()}</>;
  }

  const handleSuggestionClick = (suggestion: Suggestion) => {
    if (submitOnSuggestionClick) {
      onSuggestionSubmit?.(suggestion);
    } else {
      onSuggestionFill?.(suggestion.message);
    }
  };

  /*
   * The openers in blocks: the ungrouped ones first, as the one row they
   * always were, then each group under its own heading in the order the
   * groups first appear. A team's openers and, beneath them, the addressed
   * member's own is the case this draws — and when the host gave the empty
   * state *levels*, each level takes its own group's openers and the blocks
   * below are only what no level claimed.
   */
  // Each element is drawn unless the host says not to.
  const showIcon = emptyState?.show?.icon !== false;
  const showName = emptyState?.show?.name !== false;
  const showDescription = emptyState?.show?.description !== false;
  const showSuggestions = emptyState?.show?.suggestions !== false;

  const sections = emptyState?.sections ?? [];
  const claimed = new Set(sections.map(section => section.group));
  const blocks = groupSuggestions(
    (showSuggestions ? (suggestions ?? []) : []).filter(
      suggestion =>
        suggestion.group === undefined || !claimed.has(suggestion.group),
    ),
  );

  const chips = (items: Suggestion[]) => (
    <LabelGroup sx={{ justifyContent: 'center' }}>
      {items.map((suggestion, index) => (
        <Label
          key={index}
          variant="accent"
          // The whole request: the chip may show only its summary.
          title={suggestion.message}
          sx={{
            cursor: 'pointer',
            display: 'inline-flex',
            alignItems: 'center',
            // A short opener sits in the middle of its fixed-width chip, not
            // against its left edge with the rest of the chip empty.
            justifyContent: 'center',
            width: SUGGESTION_CHIP_WIDTH,
            flex: `0 0 ${SUGGESTION_CHIP_WIDTH}px`,
            '&:hover': {
              bg: 'accent.emphasis',
              color: 'var(--button-primary-fgColor-rest)',
              borderColor: 'accent.emphasis',
            },
          }}
          onClick={() => handleSuggestionClick(suggestion)}
          // A chip is a button to the keyboard as well as to the pointer.
          role="button"
          tabIndex={0}
          onKeyDown={(event: KeyboardEvent) => {
            if (event.key === 'Enter' || event.key === ' ') {
              event.preventDefault();
              handleSuggestionClick(suggestion);
            }
          }}
        >
          {/* `maxWidth="100%"` truncates to whatever room the chip's own
              fixed width leaves once its padding is spoken for, rather than
              a second, separately-guessed pixel figure; `minWidth: 0` is
              what lets it actually shrink there instead of overflowing the
              chip — a plain flex child defaults to its content's width.
              `inline` makes it a block box: without it, Truncate takes
              `display: inherit` and becomes the Label's `inline-flex`, a
              flex container, where `text-overflow` does not apply — a long
              opener was cut mid-letter instead of ending in an ellipsis. */}
          <Truncate
            inline
            title={suggestion.message}
            maxWidth="100%"
            sx={{ minWidth: 0 }}
          >
            {suggestion.title}
          </Truncate>
        </Label>
      ))}
    </LabelGroup>
  );

  /*
   * The openers that say what they do, or have an icon, as larger choices:
   * the words in full, a line under them, the whole surface pressed. Three
   * across at most, one under the other on a phone.
   */
  const choices = (items: Suggestion[]) => (
    <Box
      display="grid"
      width="100%"
      data-chat-choices=""
      sx={{
        gap: 2,
        gridTemplateColumns:
          'repeat(auto-fit, minmax(max(200px, calc((100% - 16px) / 3)), 1fr))',
      }}
    >
      {items.map(({ Icon, ...item }, index) => (
        <Card
          key={index}
          as="button"
          type="button"
          interactive
          shadow="none"
          title={item.message}
          onClick={() => handleSuggestionClick(item)}
          display="flex"
          alignItems="flex-start"
          p={3}
          sx={{ gap: 2, width: '100%', minWidth: 0 }}
        >
          {Icon ? (
            <Box color="fg.muted" flexShrink={0} pt="2px" aria-hidden="true">
              <Icon size={16} />
            </Box>
          ) : null}
          <Box as="span" minWidth={0}>
            <Text
              as="span"
              sx={{
                display: 'block',
                fontSize: 1,
                fontWeight: 'semibold',
                color: 'fg.default',
              }}
            >
              {item.title}
            </Text>
            {item.description ? (
              <Text
                as="span"
                sx={{ display: 'block', fontSize: 0, color: 'fg.muted' }}
              >
                {item.description}
              </Text>
            ) : null}
          </Box>
        </Card>
      ))}
    </Box>
  );
  const isChoice = (item: Suggestion) => Boolean(item.description || item.Icon);

  return (
    <ThemeProvider>
      <Box
        display="flex"
        flexDirection="column"
        // Centred across the column, anchored to its top: the introduction
        // is where a conversation starts, and the first message should
        // appear under it rather than push it around the canvas.
        alignItems="center"
        justifyContent="flex-start"
        p={4}
        color="fg.muted"
        textAlign="center"
        gap={2}
      >
        {sections.length > 0 ? (
          /*
           * Levels: the first at full size, the ones under it a step
           * smaller and set off by a rule — a team, then the member of it
           * being addressed, each introducing itself and offering its own
           * openers.
           */
          sections.map((section, level) => (
            <Box
              key={section.group}
              display="flex"
              flexDirection="column"
              alignItems="center"
              gap={2}
              width="100%"
              mt={level > 0 ? 3 : undefined}
              pt={level > 0 ? 3 : undefined}
              borderTop={level > 0 ? '1px solid' : undefined}
              borderColor={level > 0 ? 'border.muted' : undefined}
            >
              {showIcon ? section.icon : null}
              {showName ? (
                <Text
                  data-empty-state-name
                  sx={{
                    fontSize: level === 0 ? 2 : 1,
                    fontWeight: level === 0 ? 'normal' : 'semibold',
                  }}
                >
                  {section.title}
                </Text>
              ) : null}
              {showDescription && section.subtitle ? (
                <Text sx={{ fontSize: level === 0 ? 1 : 0 }}>
                  {section.subtitle}
                </Text>
              ) : null}
              {(() => {
                const own = (showSuggestions ? (suggestions ?? []) : []).filter(
                  suggestion => suggestion.group === section.group,
                );
                return own.length > 0 ? chips(own) : null;
              })()}
            </Box>
          ))
        ) : (
          <>
            {showIcon
              ? emptyState?.icon ||
                brandIcon || <AiAgentIcon colored size={48} />
              : null}
            {showName ? (
              <Text data-empty-state-name sx={{ fontSize: 2 }}>
                {emptyState?.title || chatText.startConversation}
              </Text>
            ) : null}
            {/* One line, the whole introduction in its tooltip: a welcome
                runs to a paragraph ("I'm the Accountant, in a demo on…")
                and pushed the openers under the fold. */}
            {showDescription && (emptyState?.subtitle || description) && (
              <Truncate
                inline
                data-empty-state-description
                title={emptyState?.subtitle || description}
                maxWidth="100%"
                sx={{ fontSize: 1, minWidth: 0 }}
              >
                {emptyState?.subtitle || description}
              </Truncate>
            )}
          </>
        )}
        {blocks.map(block => {
          const large = block.items.some(isChoice);
          return (
            <Box
              key={block.group ?? ''}
              display="flex"
              flexDirection="column"
              alignItems={large ? 'stretch' : 'center'}
              gap={large ? 2 : 1}
              mt={2}
              {...(large
                ? { width: '100%', maxWidth: 720, textAlign: 'left' }
                : {})}
            >
              {block.group ? (
                <Text sx={{ fontSize: 0, color: 'fg.muted' }}>
                  {block.group}
                </Text>
              ) : null}
              {large ? choices(block.items) : chips(block.items)}
            </Box>
          );
        })}
      </Box>
    </ThemeProvider>
  );
}
