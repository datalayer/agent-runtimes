/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The composer, rendered from the props the chat view assembled.
 *
 * Plus whatever was hung on it: the `AgentPromptPanel` point takes panels for
 * above and below the composer, and this view stacks them inside the prompt's
 * own card — so a floating composer carries its panels with it. The page
 * layout's current-turn panel is the first of these; the point is open to any
 * plugin.
 *
 * Lent to the floating assistant's balloon (`lent`), the composer stands
 * there without its panels — the balloon says the turn itself — and where it
 * stood in the flow the chat says so, with *Write here* to bring it back.
 *
 * @module agents/plugins/input-prompt/ComposerView
 */

import type { JSX } from 'react';
import { useMemo } from 'react';
import { Button, Text } from '@primer/react';
import { Box } from '@datalayer/primer-addons';
import { useContributions } from '@datalayer/reactor/react';
import { InputPrompt } from '../../../chat/prompt/InputPrompt';
import {
  AgentPromptPanel,
  type AgentChatComposerProps,
  type PromptPanelContribution,
} from '../../core';

function byOrder(
  left: { value: PromptPanelContribution },
  right: { value: PromptPanelContribution },
): number {
  return (left.value.order ?? 100) - (right.value.order ?? 100);
}

export function ComposerView({
  workspace,
  composer,
  lent,
}: AgentChatComposerProps): JSX.Element {
  const panels = useContributions(AgentPromptPanel);
  const { above, below } = useMemo(() => {
    const sorted = [...panels].sort(byOrder);
    return {
      above: sorted.filter(entry => entry.value.placement === 'above'),
      below: sorted.filter(entry => entry.value.placement !== 'above'),
    };
  }, [panels]);

  const stack = (entries: typeof panels) =>
    entries.length > 0 ? (
      <>
        {entries.map(entry => {
          const Panel = entry.value.Component;
          return <Panel key={entry.value.id} workspace={workspace} />;
        })}
      </>
    ) : undefined;

  return (
    <Box flex="0 0 auto">
      <InputPrompt
        {...composer}
        leadingPanel={lent ? undefined : stack(above)}
        trailingPanel={lent ? undefined : stack(below)}
      />
      {lent?.inPlace ? (
        <Box
          // Its place kept: the floating assistant stays above it.
          data-chat-composer=""
          data-chat-composer-lent=""
          display="flex"
          alignItems="center"
          flexWrap="wrap"
          gap={2}
          px={3}
          py={2}
          borderTop="1px solid"
          borderColor="border.default"
          bg="canvas.subtle"
        >
          <Text sx={{ fontSize: 1, color: 'fg.muted' }}>{lent.says}</Text>
          <Button size="small" onClick={lent.onBack}>
            {lent.back}
          </Button>
        </Box>
      ) : null}
    </Box>
  );
}

export default ComposerView;
