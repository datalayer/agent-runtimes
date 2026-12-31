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
 * A task of an MCP tool call that waits for somebody (`mcp_task`, a message
 * to a member whose turn stopped on an approval) is one more line, "Researcher
 * (agent) waits for Ann", in place of that member's working line.
 *
 * @module chat/presence/AgentsWorking
 */

import type { JSX } from 'react';
import { Text } from '@primer/react';
import { AiAgentIcon } from '@datalayer/icons-react';
import { Box } from '@datalayer/primer-addons';
import type { AgentWorking } from '../../portable/teamMentions';
import { PresenceFace } from './Presence';
import { taskWaitingLine, type McpTaskTold } from './teamOps';

const FACE = 14;

const LINE = {
  fontSize: 0,
  overflow: 'hidden',
  textOverflow: 'ellipsis',
  whiteSpace: 'nowrap',
} as const;

export function AgentsWorking({
  working,
  waiting = [],
}: {
  working: readonly AgentWorking[];
  /** The tasks that wait for somebody now. */
  waiting?: readonly McpTaskTold[];
}): JSX.Element | null {
  if (working.length === 0 && waiting.length === 0) {
    return null;
  }
  const byUid = new Map(working.map(one => [one.uid.toUpperCase(), one]));
  // A member whose message waits for somebody is said waiting, not working.
  const waits = new Set(waiting.map(task => task.to).filter(Boolean));
  const atWork = working.filter(one => !waits.has(one.uid.toUpperCase()));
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
      {waiting.map(task => (
        <Box
          key={task.taskId}
          data-task-waiting={task.taskId}
          display="flex"
          alignItems="center"
          sx={{ gap: 2, minWidth: 0 }}
        >
          <PresenceFace
            face={byUid.get(task.to)?.emoji || <AiAgentIcon size={FACE} />}
            size={FACE}
            state="waiting"
          />
          <Text sx={{ ...LINE, color: 'fg.default' }}>
            {taskWaitingLine(task, uid => byUid.get(uid)?.name)}
          </Text>
        </Box>
      ))}
      {atWork.map(one => (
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
          <Text sx={{ ...LINE, color: 'fg.muted' }}>
            {one.name} (agent) is working…
          </Text>
        </Box>
      ))}
    </Box>
  );
}
