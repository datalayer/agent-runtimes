/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The agents at work in a session on a mention, under its messages: each
 * with its face in motion (`PresenceFace`, working) and one line,
 * "Researcher (agent) is working…". Nothing while none is: the line comes
 * and goes with the ui socket's `agent_working` op, never asked for.
 *
 * @module chat/presence/AgentsWorking
 */

import type { JSX } from 'react';
import { Text } from '@primer/react';
import { AiAgentIcon } from '@datalayer/icons-react';
import { Box } from '@datalayer/primer-addons';
import type { AgentWorking } from '../../portable/teamMentions';
import { PresenceFace } from './Presence';

const FACE = 14;

export function AgentsWorking({
  working,
}: {
  working: readonly AgentWorking[];
}): JSX.Element | null {
  if (working.length === 0) {
    return null;
  }
  return (
    <Box
      role="status"
      aria-live="polite"
      data-agents-working={working.length}
      display="flex"
      flexDirection="column"
      px={3}
      py={1}
      sx={{ gap: 1 }}
    >
      {working.map(one => (
        <Box
          key={one.uid}
          data-agent-working={one.uid}
          display="flex"
          alignItems="center"
          sx={{ gap: 2, minWidth: 0 }}
        >
          <PresenceFace
            face={one.emoji || <AiAgentIcon size={FACE} />}
            size={FACE}
            state="working"
          />
          <Text
            sx={{
              fontSize: 0,
              color: 'fg.muted',
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              whiteSpace: 'nowrap',
            }}
          >
            {one.name} (agent) is working…
          </Text>
        </Box>
      ))}
    </Box>
  );
}
