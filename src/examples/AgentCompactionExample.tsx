/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * AgentCompactionExample
 *
 * Demonstrates history compaction. Before launching, the user picks a context
 * token ceiling (capped at the agentspec model's tokens_limit). A lower ceiling
 * makes the agent summarize older messages sooner. When compaction runs, a
 * live panel shows a spinner and the details (from/to tokens, from/to messages,
 * and time taken).
 */

/// <reference types="vite/client" />

import React, { useMemo, useState, useRef } from 'react';
import {
  Text,
  Spinner,
  Heading,
  Label,
  Button,
  FormControl,
} from '@primer/react';
import {
  HistoryIcon,
  ClockIcon,
  ArrowRightIcon,
  CheckCircleIcon,
  StackIcon,
} from '@primer/octicons-react';
import { Box } from '@datalayer/primer-addons';
import { useSimpleAuthStore } from '@datalayer/core/lib/views/otel';
import { ThemedProvider } from './utils/themedProvider';
import { uniqueAgentId } from './utils/agentId';
import { AgentEmbed } from '../agents';
import { createAgentCompactionPlugin } from '../agents/plugins/agent-compaction';
import { useAgentRuntimeCompaction, agentRuntimeStore } from '../stores';
import { getAgentspecs } from '../specs/agents';
import { AI_MODEL_CATALOGUE } from '../specs';
import { resolveExampleAgentRuntimesUrl } from './utils/useExampleAgentRuntimesUrl';

const AGENT_NAME = 'compaction-example-agent';
const AGENTSPEC_ID = 'story-writer';
const MIN_MAX_TOKENS = 1000;
const DEFAULT_MAX_TOKENS = 4000;

/** Resolve the agentspec model's token limit as the upper bound the user can set. */
function resolveAgentspecTokenLimit(): number {
  const spec = getAgentspecs(AGENTSPEC_ID);
  const model = spec?.model;
  const limit = model ? AI_MODEL_CATALOGUE[model]?.tokensLimit : undefined;
  return typeof limit === 'number' && limit > 0 ? limit : 64000;
}

const numberFmt = new Intl.NumberFormat();

/** Live compaction status: spinner while running, details when complete. */
const CompactionPanel: React.FC<{ maxTokens: number }> = ({ maxTokens }) => {
  const compaction = useAgentRuntimeCompaction();

  return (
    <Box p={3} borderBottom="1px solid" borderColor="border.default">
      <Heading as="h4" sx={{ fontSize: 1, mb: 2 }}>
        Compaction
      </Heading>

      <Box display="flex" alignItems="center" gap={2} mb={2}>
        <StackIcon size={14} />
        <Text sx={{ fontSize: 0, color: 'fg.muted' }}>
          Budget: {numberFmt.format(maxTokens)} tokens
        </Text>
      </Box>

      {!compaction && (
        <Text as="p" sx={{ fontSize: 0, color: 'fg.muted', m: 0 }}>
          No compaction yet. Keep chatting — once the history exceeds the token
          budget, older messages are summarized automatically.
        </Text>
      )}

      {compaction?.phase === 'start' && (
        <Box
          display="flex"
          alignItems="center"
          gap={2}
          p={2}
          border="1px solid"
          borderColor="attention.emphasis"
          borderRadius={2}
          bg="attention.subtle"
        >
          <Spinner size="small" />
          <Box>
            <Text sx={{ fontSize: 1, fontWeight: 'bold' }}>Compacting…</Text>
            <Text as="p" sx={{ fontSize: 0, color: 'fg.muted', m: 0 }}>
              Summarizing {numberFmt.format(compaction.beforeMessages)} messages
              (~{numberFmt.format(compaction.beforeTokens)} tokens)
            </Text>
          </Box>
        </Box>
      )}

      {compaction?.phase === 'end' && (
        <Box
          p={2}
          border="1px solid"
          borderColor={
            compaction.reduced ? 'success.emphasis' : 'border.default'
          }
          borderRadius={2}
          bg={compaction.reduced ? 'success.subtle' : 'canvas.subtle'}
        >
          <Box display="flex" alignItems="center" gap={2} mb={2}>
            <CheckCircleIcon size={14} />
            <Text sx={{ fontSize: 1, fontWeight: 'bold' }}>
              {compaction.reduced ? 'Compacted' : 'History already minimal'}
            </Text>
          </Box>

          <Box display="flex" flexDirection="column" gap={1} fontSize={0}>
            <Box display="flex" alignItems="center" gap={1}>
              <Text sx={{ color: 'fg.muted', minWidth: 64 }}>Tokens</Text>
              <Text sx={{ fontFamily: 'mono' }}>
                {numberFmt.format(compaction.beforeTokens)}
              </Text>
              <ArrowRightIcon size={12} />
              <Text sx={{ fontFamily: 'mono' }}>
                {numberFmt.format(
                  compaction.afterTokens ?? compaction.beforeTokens,
                )}
              </Text>
            </Box>
            <Box display="flex" alignItems="center" gap={1}>
              <Text sx={{ color: 'fg.muted', minWidth: 64 }}>Messages</Text>
              <Text sx={{ fontFamily: 'mono' }}>
                {numberFmt.format(compaction.beforeMessages)}
              </Text>
              <ArrowRightIcon size={12} />
              <Text sx={{ fontFamily: 'mono' }}>
                {numberFmt.format(
                  compaction.afterMessages ?? compaction.beforeMessages,
                )}
              </Text>
            </Box>
            <Box display="flex" alignItems="center" gap={1}>
              <ClockIcon size={12} />
              <Text sx={{ color: 'fg.muted', minWidth: 52 }}>Time</Text>
              <Text sx={{ fontFamily: 'mono' }}>
                {numberFmt.format(Math.round(compaction.durationMs ?? 0))} ms
              </Text>
            </Box>
            {typeof compaction.compactionCount === 'number' && (
              <Box display="flex" alignItems="center" gap={1}>
                <Text sx={{ color: 'fg.muted', minWidth: 64 }}>Total runs</Text>
                <Text sx={{ fontFamily: 'mono' }}>
                  {numberFmt.format(compaction.compactionCount)}
                </Text>
              </Box>
            )}
          </Box>
        </Box>
      )}
    </Box>
  );
};

const AgentCompactionInner: React.FC = () => {
  const agentName = useRef(uniqueAgentId(AGENT_NAME)).current;
  const tokenLimit = useRef(resolveAgentspecTokenLimit()).current;
  // The server's routes are its owner's: the workspace asks them with the
  // token of the person signed in on the examples.
  const { token } = useSimpleAuthStore();
  const agentBaseUrl = useMemo(
    () => resolveExampleAgentRuntimesUrl('local'),
    [],
  );

  const [maxTokensInput, setMaxTokensInput] = useState<number>(
    Math.min(DEFAULT_MAX_TOKENS, tokenLimit),
  );
  const [launchedMaxTokens, setLaunchedMaxTokens] = useState<number | null>(
    null,
  );

  // The capacity for the chosen budget: the Agent creates the agent from its
  // blueprint, compaction budget included, once the budget is picked.
  const plugins = useMemo(
    () =>
      launchedMaxTokens === null
        ? []
        : [createAgentCompactionPlugin(launchedMaxTokens)],
    [launchedMaxTokens],
  );

  // Setup phase: choose the compaction token budget before launching.
  if (launchedMaxTokens === null) {
    return (
      <Box
        display="flex"
        alignItems="center"
        justifyContent="center"
        height="100%"
        bg="canvas.default"
      >
        <Box
          width={460}
          maxWidth="90%"
          p={4}
          border="1px solid"
          borderColor="border.default"
          borderRadius={2}
          bg="canvas.subtle"
        >
          <Box display="flex" alignItems="center" gap={2} mb={2}>
            <HistoryIcon size={20} />
            <Heading as="h3" sx={{ fontSize: 3 }}>
              History Compaction
            </Heading>
          </Box>
          <Text as="p" sx={{ fontSize: 1, color: 'fg.muted', mt: 0, mb: 3 }}>
            Set the context token budget before launching. When the conversation
            grows past this budget, older messages are summarized so the input
            stays within the limit. A lower budget triggers compaction sooner.
          </Text>

          <FormControl>
            <FormControl.Label>
              Max context tokens: {numberFmt.format(maxTokensInput)}
            </FormControl.Label>
            <Box mt={2}>
              <input
                type="range"
                min={MIN_MAX_TOKENS}
                max={tokenLimit}
                step={500}
                value={maxTokensInput}
                onChange={e => setMaxTokensInput(Number(e.target.value))}
                style={{ width: '100%' }}
              />
            </Box>
            <FormControl.Caption>
              Agentspec max: {numberFmt.format(tokenLimit)} tokens (model limit)
            </FormControl.Caption>
          </FormControl>

          <Box display="flex" justifyContent="flex-end" mt={3}>
            <Button
              variant="primary"
              leadingVisual={HistoryIcon}
              data-compaction-launch
              onClick={() => {
                // Clear any prior compaction status from a previous stream.
                agentRuntimeStore.getState().setCompaction(null);
                setLaunchedMaxTokens(maxTokensInput);
              }}
            >
              Launch agent
            </Button>
          </Box>
        </Box>
      </Box>
    );
  }

  return (
    <Box
      height="100%"
      display="flex"
      flexDirection="column"
      bg="canvas.default"
    >
      <Box
        display="flex"
        alignItems="center"
        gap={2}
        px={3}
        py={2}
        borderBottom="1px solid"
        borderColor="border.default"
        flexShrink={0}
      >
        <HistoryIcon size={16} />
        <Heading as="h3" sx={{ fontSize: 2, flex: 1 }}>
          Compaction Demo
        </Heading>
        <Label variant="accent">local</Label>
        <Label variant="accent">
          {numberFmt.format(launchedMaxTokens)} tok budget
        </Label>
      </Box>

      <Box flex={1} minHeight={0} display="flex">
        <Box flex={1} minWidth={0}>
          {/* The variants stay visible: hidden, the Agent pins the agent to
              the page, and compaction happens in the server-side loop. */}
          <AgentEmbed
            key={launchedMaxTokens}
            serverUrl={agentBaseUrl}
            serverToken={token ?? undefined}
            target="local"
            showAgentVariants
            agentId={agentName}
            editors={false}
            showHeader
            plugins={plugins}
          />
        </Box>

        <Box
          width={320}
          borderLeft="1px solid"
          borderColor="border.default"
          display="flex"
          flexDirection="column"
          overflow="auto"
        >
          <CompactionPanel maxTokens={launchedMaxTokens} />

          <Box p={3}>
            <Heading as="h4" sx={{ fontSize: 1, mb: 2 }}>
              How It Works
            </Heading>
            <Text as="p" sx={{ fontSize: 0, color: 'fg.muted', mb: 2 }}>
              Before each model request, the compaction capability estimates the
              history size. When it exceeds a fraction of the{' '}
              {numberFmt.format(launchedMaxTokens)}-token budget, older messages
              are replaced by an LLM-generated summary while recent messages are
              preserved.
            </Text>
            <Text as="p" sx={{ fontSize: 0, color: 'fg.muted', mb: 0 }}>
              The budget is capped at the agentspec model's token limit (
              {numberFmt.format(tokenLimit)}). Lower it to trigger compaction
              with a shorter conversation.
            </Text>
          </Box>
        </Box>
      </Box>
    </Box>
  );
};

const AgentCompactionExample: React.FC = () => (
  <ThemedProvider>
    <AgentCompactionInner />
  </ThemedProvider>
);

export default AgentCompactionExample;
