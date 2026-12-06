/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Who answers, in the chat's title bar: the agent's emoji, its name, and
 * what it does, all from its presentation, on one line. The description follows the name, cut by Primer's `Truncate` to
 * the room the row leaves (the status beside it, *Ready*, and the (i) keep
 * theirs), the whole description on hover; the (i) still opens the agent's
 * details.
 *
 * In its own file, loaded lazily: the plugin's module stays a manifest.
 *
 * @module agents/plugins/agent-identity/AgentIdentity
 */

import type { JSX } from 'react';
import { Heading, Truncate as NameTruncate } from '@primer/react';
import { Box, FluentEmoji, Truncate } from '@datalayer/primer-addons';
import type { AgentWorkspaceContext } from '../../core';
import { presentationOrFail, useWorkspaceAgentId } from './agentOfWorkspace';

/** Under this width of the header's row, in pixels, the description is left out; the name and the (i) keep the room. */
export const IDENTITY_DESCRIPTION_NARROW = 480;

export function AgentIdentity({
  workspace,
}: {
  workspace?: AgentWorkspaceContext;
}): JSX.Element {
  const agentId = useWorkspaceAgentId(workspace);
  const agent = presentationOrFail(agentId);
  return (
    <Box
      display="flex"
      alignItems="center"
      gap={2}
      minWidth={0}
      flex="1 1 auto"
      data-agent-identity={agent.id}
    >
      <Box
        as="span"
        aria-hidden="true"
        display="inline-flex"
        flexShrink={0}
        lineHeight={1}
      >
        <FluentEmoji emoji={agent.emoji} size={24} label="" />
      </Box>
      <Heading
        as="h3"
        sx={{
          fontSize: 2,
          fontWeight: 'semibold',
          lineHeight: '20px',
          // Half the row, the description the other half (both `1 1 0`): each
          // seen, each cut with "…" by its Truncate, its whole in the tooltip.
          // The description hidden in a short row, the name takes it all.
          flex: '1 1 0',
          minWidth: 0,
          whiteSpace: 'nowrap',
        }}
        data-agent-identity-name=""
      >
        <NameTruncate title={agent.name} maxWidth="100%">
          {agent.name}
        </NameTruncate>
      </Heading>
      {/* A row too short to say it leaves it out, rather than show its first letter ("W…"): primer-addons' Truncate keeps
          the container query in its sx. */}
      <Truncate
        title={agent.description}
        maxWidth="100%"
        sx={{
          // A block, not Truncate's `display: inherit`: inherited, it is the row's flex, where text-overflow does not
          // apply, and the description was cut with no trailing "…".
          display: 'block',
          flex: '1 1 0',
          minWidth: 0,
          fontSize: 1,
          color: 'fg.muted',
          [`@container (max-width: ${IDENTITY_DESCRIPTION_NARROW}px)`]: {
            display: 'none',
          },
        }}
        data-agent-identity-description=""
      >
        {agent.description}
      </Truncate>
    </Box>
  );
}

export default AgentIdentity;
