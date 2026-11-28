/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Who answers, in the chat's title bar: the agent's emoji, its name, and
 * what it does, all from its presentation, on one line (the user, 28
 * November 2026: "to gain place, the identity plugin should show on one
 * line"). The description follows the name, cut by Primer's `Truncate` to
 * the room the row leaves (the status beside it, *Ready*, and the (i) keep
 * theirs), the whole description on hover; the (i) still opens the agent's
 * details.
 *
 * In its own file, loaded lazily: the plugin's module stays a manifest.
 *
 * @module apps/plugins/agent-identity/AgentIdentity
 */

import type { JSX } from 'react';
import { Heading } from '@primer/react';
import { Box } from '@datalayer/primer-addons';
import { FluentEmoji } from '@datalayer/core/lib/components/emoji';
import type { AgentWorkspaceContext } from '../../core';
import { presentationOrFail, useWorkspaceAgentId } from './agentOfWorkspace';
import { Truncate } from '@datalayer/core/lib/components/truncate';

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
          flexShrink: 0,
          whiteSpace: 'nowrap',
        }}
        data-agent-identity-name=""
      >
        {agent.name}
      </Heading>
      {/* A row too short to say it leaves it out, rather than show its first letter ("W…"): core's Truncate keeps
          the container query in its sx. */}
      <Truncate
        title={agent.description}
        maxWidth="100%"
        sx={{
          // A block, not Truncate's `display: inherit`: inherited, it is the row's flex, where text-overflow does not
          // apply, and the description was cut with no trailing "…" (the user, 28 November 2026).
          display: 'block',
          flex: '1 1 auto',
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
