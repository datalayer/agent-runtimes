/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The layout of an agent, chosen on the Canvas's Configuration:
 * **Chat** (the conversation alone), **Page** (the composed page, the
 * conversation over it) or **Split** (both, side by side). Each choice is a
 * small picture drawn from the agent's own blocks, so what a person
 * will see is seen before it is chosen; the one in use is marked, its kind's
 * default said.
 *
 * When the page composed here is hidden by a Chat layout, the chooser says so
 * at its top, in plain words, with the fix in one click (Split). A fix button
 * elsewhere (Save, Deploy, a runtime that cannot start) leads here
 * (`AGENT_LAYOUT_ID`, `focus`): the chooser scrolls into view and takes the focus.
 *
 * A radio group: Tab reaches the one in use, the arrows move and choose.
 *
 * @module agents/composer/AgentLayoutChooser
 */

import type { JSX, KeyboardEvent } from 'react';
import { useEffect, useRef } from 'react';
import { Button, Flash, Heading, Label, Text } from '@primer/react';
import { Box, Card } from '@datalayer/primer-addons';
import {
  AlertIcon,
  CheckCircleFillIcon,
  EyeClosedIcon,
} from '@primer/octicons-react';
import type { AgentLayout } from '../../types/agentspecs';
import type { AgentDraft } from './draft';
import {
  AGENT_LAYOUT_ID,
  LAYOUT_CHOICES,
  isKindDefault,
  layoutFixOf,
  layoutOf,
  layoutUnshown,
  pageBlocks,
  withLayout,
} from './agentLayout';
import { VERDICT_TONES } from './tones';

export type AgentLayoutChooserProps = {
  definition: AgentDraft;
  disabled?: boolean;
  onChange: (next: AgentDraft) => void;
  /** Asked for by a fix button: scrolled into view and focused once shown. */
  focus?: boolean;
};

/* --- The pictures --------------------------------------------------------- */

const ink = 'fg.muted';

function Bubble({
  mine = false,
  width,
}: {
  mine?: boolean;
  width: string;
}): JSX.Element {
  return (
    <Box
      height="7px"
      width={width}
      borderRadius="4px"
      bg={mine ? 'accent.muted' : 'neutral.muted'}
      alignSelf={mine ? 'flex-end' : 'flex-start'}
    />
  );
}

/** The conversation, small: two turns and the box to write in. */
function MiniChat({
  hiddenBlocks = 0,
}: {
  hiddenBlocks?: number;
}): JSX.Element {
  return (
    <Box
      display="flex"
      flexDirection="column"
      gap="5px"
      height="100%"
      p="8px"
      minWidth={0}
    >
      <Bubble width="62%" />
      <Bubble mine width="48%" />
      <Bubble width="70%" />
      <Box flex={1} />
      {hiddenBlocks > 0 ? (
        <Box
          display="flex"
          alignItems="center"
          gap="4px"
          sx={{
            color: VERDICT_TONES['Needs attention'].fg,
            fontSize: '10px',
            lineHeight: 1,
          }}
        >
          <EyeClosedIcon size={10} />
          {hiddenBlocks === 1
            ? '1 block not shown'
            : `${hiddenBlocks} blocks not shown`}
        </Box>
      ) : null}
      <Box
        height="12px"
        borderRadius="6px"
        border="1px solid"
        borderColor="border.default"
        bg="canvas.default"
      />
    </Box>
  );
}

/** Its page, small: one tile per block, named; ghosts when none is composed yet. */
function MiniPage({ blocks }: { blocks: string[] }): JSX.Element {
  const shown = blocks.length ? blocks.slice(0, 4) : ['', ''];
  return (
    <Box
      display="flex"
      flexDirection="column"
      gap="5px"
      p="8px"
      height="100%"
      minWidth={0}
    >
      {shown.map((block, index) => (
        <Box
          key={`${block}-${index}`}
          flex={1}
          maxHeight="18px"
          borderRadius="4px"
          border="1px solid"
          borderColor={block ? 'border.default' : 'border.muted'}
          borderStyle={block ? 'solid' : 'dashed'}
          bg="canvas.default"
          px="5px"
          display="flex"
          alignItems="center"
          sx={{
            fontSize: '9px',
            color: ink,
            overflow: 'hidden',
            whiteSpace: 'nowrap',
            textOverflow: 'ellipsis',
          }}
        >
          {block}
        </Box>
      ))}
      {blocks.length > 4 ? (
        <Text sx={{ fontSize: '9px', color: ink }}>
          +{blocks.length - 4} more
        </Text>
      ) : null}
    </Box>
  );
}

function Picture({
  layout,
  blocks,
}: {
  layout: AgentLayout;
  blocks: string[];
}): JSX.Element {
  return (
    <Box
      aria-hidden
      height="104px"
      borderRadius={2}
      bg="canvas.inset"
      border="1px solid"
      borderColor="border.muted"
      overflow="hidden"
      position="relative"
      display="flex"
    >
      {layout === 'chat' ? <MiniChat hiddenBlocks={blocks.length} /> : null}
      {layout === 'page' ? (
        <>
          <Box flex={1} minWidth={0}>
            <MiniPage blocks={blocks} />
          </Box>
          {/* The conversation, over the page: a bubble in its corner. */}
          <Box
            position="absolute"
            right="8px"
            bottom="8px"
            width="22px"
            height="22px"
            borderRadius="50%"
            bg="accent.emphasis"
            boxShadow="shadow.medium"
          />
        </>
      ) : null}
      {layout === 'split' ? (
        <>
          <Box width="44%" borderRight="1px solid" borderColor="border.muted">
            <MiniChat />
          </Box>
          <Box flex={1} minWidth={0}>
            <MiniPage blocks={blocks} />
          </Box>
        </>
      ) : null}
    </Box>
  );
}

/* --- The chooser ---------------------------------------------------------- */

export function AgentLayoutChooser({
  definition,
  disabled = false,
  onChange,
  focus = false,
}: AgentLayoutChooserProps): JSX.Element | null {
  const frame = useRef<HTMLDivElement | null>(null);
  const radios = useRef<Array<HTMLButtonElement | null>>([]);
  useEffect(() => {
    if (focus && frame.current) {
      frame.current.scrollIntoView({ behavior: 'smooth', block: 'center' });
      frame.current.focus({ preventScroll: true });
    }
  }, [focus]);
  if (!definition.spec) {
    return null;
  }
  const current = layoutOf(definition);
  const blocks = pageBlocks(definition);
  const unshown = layoutUnshown(definition);
  const fix = unshown ? layoutFixOf(unshown) : null;
  const choose = (layout: AgentLayout) => {
    if (!disabled && layout !== current) {
      onChange(withLayout(definition, layout));
    }
  };
  const onKeyDown = (
    event: KeyboardEvent<HTMLButtonElement>,
    index: number,
  ) => {
    const step =
      event.key === 'ArrowRight' || event.key === 'ArrowDown'
        ? 1
        : event.key === 'ArrowLeft' || event.key === 'ArrowUp'
          ? -1
          : 0;
    if (!step) {
      return;
    }
    event.preventDefault();
    const next = (index + step + LAYOUT_CHOICES.length) % LAYOUT_CHOICES.length;
    choose(LAYOUT_CHOICES[next].layout);
    radios.current[next]?.focus();
  };
  return (
    <Card
      ref={frame}
      id={AGENT_LAYOUT_ID}
      tabIndex={-1}
      border
      shadow="none"
      variant="default"
      data-agent-layout={current}
      sx={{
        mb: 3,
        p: 3,
        gap: 3,
        outline: 'none',
        borderColor: fix ? VERDICT_TONES['Needs attention'].border : undefined,
        transition: 'border-color 160ms ease',
        '&:focus-visible': { boxShadow: 'primer.shadow.focus' },
      }}
    >
      <Box>
        <Heading
          as="h3"
          id={`${AGENT_LAYOUT_ID}-title`}
          sx={{ fontSize: 2, mb: 1 }}
        >
          Layout
        </Heading>
        <Text as="p" sx={{ color: 'fg.muted', fontSize: 1, m: 0 }}>
          What a person sees when they open it.
        </Text>
      </Box>

      {fix ? (
        // Something to decide before it can be saved or run: *Needs attention*.
        <Flash
          variant={VERDICT_TONES['Needs attention'].flash}
          data-agent-layout-unshown=""
        >
          <Box display="flex" gap={2} alignItems="flex-start" flexWrap="wrap">
            <Box sx={{ color: VERDICT_TONES['Needs attention'].fg, mt: '2px' }}>
              <AlertIcon />
            </Box>
            <Box flex="1 1 260px" minWidth={0}>
              <Text as="p" sx={{ fontWeight: 'semibold', m: 0 }}>
                {fix.title}
              </Text>
              <Text as="p" sx={{ fontSize: 1, m: 0, mt: 1 }}>
                {fix.explain}
              </Text>
            </Box>
            <Button
              size="small"
              variant="primary"
              disabled={disabled}
              onClick={() => choose('split')}
              data-agent-layout-fix=""
            >
              Show it beside the conversation
            </Button>
          </Box>
        </Flash>
      ) : null}

      <Box
        role="radiogroup"
        aria-labelledby={`${AGENT_LAYOUT_ID}-title`}
        display="grid"
        gridTemplateColumns={['1fr', '1fr', 'repeat(3, minmax(0, 1fr))']}
        gap={3}
      >
        {LAYOUT_CHOICES.map((choice, index) => {
          const selected = choice.layout === current;
          return (
            <Card
              key={choice.layout}
              as="button"
              type="button"
              ref={(node: HTMLButtonElement | null) => {
                radios.current[index] = node;
              }}
              role="radio"
              aria-checked={selected}
              aria-disabled={disabled || undefined}
              tabIndex={selected ? 0 : -1}
              interactive
              selected={selected}
              border
              shadow="none"
              variant={selected ? 'accent' : 'default'}
              onClick={() => choose(choice.layout)}
              onKeyDown={(event: KeyboardEvent<HTMLButtonElement>) =>
                onKeyDown(event, index)
              }
              data-agent-layout-choice={choice.layout}
              sx={{
                p: 2,
                gap: 2,
                textAlign: 'left',
                cursor: disabled ? 'not-allowed' : 'pointer',
                transition: 'transform 140ms ease, border-color 140ms ease',
                '&:hover': disabled
                  ? undefined
                  : { transform: 'translateY(-1px)' },
                '@media (prefers-reduced-motion: reduce)': {
                  transition: 'none',
                  '&:hover': { transform: 'none' },
                },
              }}
            >
              <Picture layout={choice.layout} blocks={blocks} />
              <Box display="flex" alignItems="center" gap={2} flexWrap="wrap">
                <Text sx={{ fontWeight: 'semibold' }}>{choice.label}</Text>
                {isKindDefault(definition, choice.layout) ? (
                  <Label variant="secondary">Default</Label>
                ) : null}
                <Box flex={1} />
                {selected ? (
                  <Box sx={{ color: 'accent.fg' }} aria-hidden>
                    <CheckCircleFillIcon size={16} />
                  </Box>
                ) : null}
              </Box>
              <Text as="p" sx={{ color: 'fg.muted', fontSize: 0, m: 0 }}>
                {choice.shows}
              </Text>
            </Card>
          );
        })}
      </Box>
    </Card>
  );
}

export default AgentLayoutChooser;
