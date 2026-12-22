/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

import React, { useEffect, useRef, useState } from 'react';
import { Spinner } from '@primer/react';
import { Box, Card } from '@datalayer/primer-addons';
import { strip } from '@datalayer/core/lib/utils';
import {
  isCreatingAgent,
  type AgentSummaryData,
} from '../../portable/runtimes';

// The summary and when an agent is being created are the portable contract every client reads.
export type { AgentSummaryData } from '../../portable/runtimes';

export interface AgentSummaryProps {
  summary: AgentSummaryData | null;
  title?: string;
}

const MAX_AGENT_NAME_LENGTH = 32;

const toSandboxStatusUrl = (value?: string): string | undefined => {
  const raw = String(value || '').trim();
  if (!raw) {
    return undefined;
  }
  try {
    const parsed = new URL(raw);
    parsed.pathname = `${parsed.pathname.replace(/\/$/, '')}/api`;
    return parsed.toString();
  } catch {
    const normalized = raw.replace(/\/$/, '');
    return normalized.endsWith('/api') ? normalized : `${normalized}/api`;
  }
};

/** How wide the details card is; the side it opens on is chosen to fit it. */
const OVERLAY_WIDTH = 360;

/**
 * Compact agent summary badge with a hover overlay for details.
 */
export const AgentSummary: React.FC<AgentSummaryProps> = ({
  summary,
  title = 'Active Agent',
}) => {
  const [isHovering, setIsHovering] = useState(false);
  /*
   * Which way the details card opens.
   *
   * Not pinned `right: 0`: this badge sits in a header's leading cluster,
   * where 360px of card growing leftward would leave the viewport. Measured
   * when the hover opens, because the badge does not know
   * which header it is in.
   */
  const [opensLeftward, setOpensLeftward] = useState(false);
  const badgeRef = useRef<HTMLDivElement | null>(null);
  const closeTimerRef = useRef<number | null>(null);

  const clearCloseTimer = () => {
    if (closeTimerRef.current !== null) {
      window.clearTimeout(closeTimerRef.current);
      closeTimerRef.current = null;
    }
  };

  const handleMouseEnter = () => {
    clearCloseTimer();
    const badge = badgeRef.current?.getBoundingClientRect();
    // Grow rightward while there is room for the card, leftward only when
    // the right edge would cut it off instead.
    setOpensLeftward(
      Boolean(badge && badge.left + OVERLAY_WIDTH > window.innerWidth),
    );
    setIsHovering(true);
  };

  const handleMouseLeave = () => {
    clearCloseTimer();
    closeTimerRef.current = window.setTimeout(() => {
      setIsHovering(false);
      closeTimerRef.current = null;
    }, 300);
  };

  useEffect(() => {
    return () => {
      clearCloseTimer();
    };
  }, []);

  // Agent status is served by the agent-runtimes API server.
  const apiBase = summary?.baseUrl
    ? (() => {
        const normalized = summary.baseUrl.replace(/\/$/, '');
        return normalized.endsWith('/api/v1')
          ? normalized
          : `${normalized}/api/v1`;
      })()
    : undefined;
  const agentStatusUrl = apiBase ? `${apiBase}/runtime/status` : undefined;
  const sandboxStatusUrl = toSandboxStatusUrl(summary?.sandboxBaseUrl);

  if (!summary) {
    return null;
  }

  // Only show the spinner while the agent is genuinely being created.
  const isCreating = isCreatingAgent(summary);
  const hasError = Boolean(summary.error);
  // The agent is optional: some examples run only a code sandbox. Show the
  // agent status when there is an agent (or one is being created).
  const hasAgent = Boolean(summary.agentId) || isCreating;
  const shortAgentName = strip(summary.agentName, MAX_AGENT_NAME_LENGTH);
  const badgeLabel = `${summary.agentName} · ${summary.location}`;
  const badgeLabelShort = `${shortAgentName} · ${summary.location}`;

  return (
    <Box
      ref={badgeRef}
      position="relative"
      onMouseEnter={handleMouseEnter}
      onMouseLeave={handleMouseLeave}
    >
      <Card
        border
        shadow="none"
        as="button"
        type="button"
        title={badgeLabel}
        px={2}
        py="6px"
        maxWidth={280}
        minWidth={0}
        variant={hasError ? 'danger' : 'default'}
        borderColor={hasError ? 'danger.emphasis' : 'border.default'}
        color={hasError ? 'danger.fg' : 'fg.default'}
        fontSize={0}
        cursor="default"
        display="flex"
        flexDirection="row"
        alignItems="center"
        gap={1}
      >
        {isCreating && <Spinner size="small" sx={{ width: 12, height: 12 }} />}
        {hasError && <span aria-hidden>⚠</span>}
        <Box
          as="span"
          display="block"
          minWidth={0}
          overflow="hidden"
          textOverflow="ellipsis"
          whiteSpace="nowrap"
        >
          {badgeLabelShort}
        </Box>
      </Card>

      {isHovering && (
        <Card
          border
          shadow="large"
          variant="overlay"
          position="absolute"
          top="calc(100% + 8px)"
          width={OVERLAY_WIDTH}
          p={2}
          zIndex={120}
          fontSize={0}
          color="fg.default"
          right={opensLeftward ? 0 : undefined}
          left={opensLeftward ? undefined : 0}
        >
          <Box mb={1} fontWeight={600}>
            {title}
          </Box>
          <Box color="fg.muted">Name: {summary.agentName}</Box>
          <Box color="fg.muted">Location: {summary.location}</Box>
          <Box color="fg.muted">Spec: {summary.specId || '—'}</Box>
          <Box color="fg.muted">Harness: {summary.harness || '—'}</Box>
          <Box color="fg.muted">Variant: {summary.variant || '—'}</Box>
          <Box color="fg.muted">
            Status: {isCreating ? 'creating' : summary.status || '—'}
          </Box>
          <Box color="fg.muted" wordBreak="break-all">
            Agent base URL: {summary.baseUrl || '—'}
          </Box>
          <Box color="fg.muted" wordBreak="break-all">
            Code sandbox base URL:{' '}
            {summary.sandboxBaseUrl ? (
              <Box
                as="a"
                href={summary.sandboxBaseUrl}
                target="_blank"
                rel="noopener noreferrer"
                color="accent.fg"
                textDecoration="underline"
              >
                {summary.sandboxBaseUrl}
              </Box>
            ) : (
              '—'
            )}
          </Box>
          <Box
            color="fg.muted"
            wordBreak="break-all"
            display="flex"
            alignItems="center"
            gap={1}
          >
            Agent ID:{' '}
            {summary.agentId ? (
              summary.agentId
            ) : isCreating ? (
              <>
                <Spinner size="small" sx={{ width: 12, height: 12 }} />
                Creating…
              </>
            ) : (
              '—'
            )}
          </Box>
          <Box color="fg.muted" wordBreak="break-all">
            Agent status:{' '}
            {hasAgent && agentStatusUrl ? (
              <Box
                as="a"
                href={agentStatusUrl}
                target="_blank"
                rel="noopener noreferrer"
                color="accent.fg"
                textDecoration="underline"
              >
                {agentStatusUrl}
              </Box>
            ) : (
              'n/a'
            )}
          </Box>
          <Box color="fg.muted" wordBreak="break-all">
            Code sandbox status:{' '}
            {sandboxStatusUrl ? (
              <Box
                as="a"
                href={sandboxStatusUrl}
                target="_blank"
                rel="noopener noreferrer"
                color="accent.fg"
                textDecoration="underline"
              >
                {sandboxStatusUrl}
              </Box>
            ) : (
              'n/a'
            )}
          </Box>
          {hasError && (
            <Card
              border
              shadow="none"
              variant="danger"
              display="block"
              mt={1}
              p={1}
              color="danger.fg"
              wordBreak="break-word"
            >
              Error: {summary.error}
            </Card>
          )}
        </Card>
      )}
    </Box>
  );
};
