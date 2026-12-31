/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Sessions: one agent, several conversations, the pane beside its chat.
 *
 * The *Chat* agent of the catalogue (`assistant`) is created on the local
 * agent-runtimes server under its id, and its sessions are read under the
 * agent's ULID (`agent_uid`, what `GET /api/v1/runtime-agents` answers):
 * `GET /api/v1/agents/{agent_uid}/sessions`. The pane on the left lists
 * them — *New* opens one silent under a new ULID, a row switches the chat
 * to it, its menu renames, forks, exports or deletes it (the delete answers
 * the conversation exported, handed to you as a file) — and the current one
 * is kept per agent in the tab's storage, so a reload lands on the most
 * recent. Each session's address, `<AGENT_ULID>:<SESSION_ULID>`, is shown
 * small under its title.
 *
 * The server's routes that make and list its agents are its owner's: every
 * call here carries the token of the person signed in on the examples (the
 * create, the list, the sessions and the chat, which reads core's IAM store).
 * A local server is the account's whose `DATALAYER_API_KEY` it was started
 * with, so that person is who signs in.
 *
 * A local server keeps no ended sessions (the platform does): the *Ended*
 * heading is not drawn here.
 *
 * Another server than `http://localhost:8765` is named with
 * `?agentRuntimesUrl=`.
 *
 * @module examples/AgentSessionsExample
 */

import React, { useEffect, useMemo, useState } from 'react';
import { Heading, Text } from '@primer/react';
import { Box, setupPrimerPortals } from '@datalayer/primer-addons';
import { useSimpleAuthStore } from '@datalayer/core/lib/views/otel';
import { ThemedProvider } from './utils/themedProvider';
import { resolveExampleAgentRuntimesUrl } from './utils/useExampleAgentRuntimesUrl';
import { Agent, type AgentOnRuntime } from '../agents/Agent';
import { agentDatalayerCreatePayload } from '../agents/agents/AgentRenderer';
import { useRuntimeAgent } from '../agents/runtimeAgent';
import { runtimeAuthHeaders } from '../hooks/ownRoutes';
import { agentSessionsClient } from '../portable/sessions';
import { useAgentSessions } from '../hooks/useAgentSessions';
import { SessionsPane } from '../components/agents/SessionsPane';
import { AGENT_CATALOGUE } from '../specs/agentCatalogue';

setupPrimerPortals();

/** The local server: `?agentRuntimesUrl=` when given, else the examples' own. */
function serverUrlOf(): string {
  const named =
    typeof window === 'undefined'
      ? null
      : new URLSearchParams(window.location.search).get('agentRuntimesUrl');
  return resolveExampleAgentRuntimesUrl('local', named ?? undefined);
}

/** Hand the person a file to save. */
function download(name: string, text: string): void {
  const url = URL.createObjectURL(
    new Blob([text], { type: 'application/json' }),
  );
  const link = document.createElement('a');
  link.href = url;
  link.download = name;
  link.click();
  URL.revokeObjectURL(url);
}

/**
 * The agent made on the server under its id, once: `POST /api/v1/runtime-agents`
 * with its spec, signed with the person's token. One made already answers as
 * made.
 */
function useCreatedAgent(
  serverUrl: string,
  app: (typeof AGENT_CATALOGUE)[string],
  token: string | null,
): { created: boolean; error?: string } {
  const [state, setState] = useState<{ created: boolean; error?: string }>({
    created: false,
  });
  useEffect(() => {
    let current = true;
    fetch(`${serverUrl}/api/v1/runtime-agents`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...runtimeAuthHeaders(token),
      },
      body: JSON.stringify(agentDatalayerCreatePayload(app)),
    })
      .then(async response => {
        // 409: made already, by an earlier visit of this page.
        if (!response.ok && response.status !== 409) {
          const body = (await response.json().catch(() => ({}))) as {
            detail?: unknown;
          };
          throw new Error(
            typeof body.detail === 'string'
              ? body.detail
              : `The server did not make the agent (${response.status}).`,
          );
        }
        if (current) {
          setState({ created: true });
        }
      })
      .catch(error => {
        if (current) {
          setState({
            created: false,
            error: error instanceof Error ? error.message : String(error),
          });
        }
      });
    return () => {
      current = false;
    };
  }, [serverUrl, app, token]);
  return state;
}

const AgentSessionsExample: React.FC = () => {
  const app = AGENT_CATALOGUE['assistant'];
  const serverUrl = useMemo(serverUrlOf, []);
  const { token } = useSimpleAuthStore();
  const made = useCreatedAgent(serverUrl, app, token);
  // The agent as the server lists it: its ULID, and its most recent session.
  const found = useRuntimeAgent({
    url: made.created ? serverUrl : '',
    recordAgentId: app.id,
    specId: app.id,
    token,
  });
  const agentUid = found && 'agentUid' in found ? found.agentUid : '';
  const client = useMemo(
    () =>
      agentSessionsClient({
        baseUrl: serverUrl,
        agentUid,
        getAccessToken: () => token ?? undefined,
        fetch: (input, init) => fetch(input, init),
      }),
    [serverUrl, agentUid, token],
  );
  // Read again after each turn: the chat tells its thread's turns through `refresh`.
  const [turns, setTurns] = useState(0);
  const sessions = useAgentSessions({
    agentUid,
    client,
    enabled: Boolean(agentUid),
    refresh: turns,
  });
  const runsOn = useMemo<AgentOnRuntime | undefined>(
    () =>
      agentUid
        ? {
            kind: 'runtime',
            url: serverUrl,
            agentId: app.id,
            ...(sessions.current
              ? {
                  thread: {
                    id: sessions.current,
                    messages: [],
                    fromRuntime: true,
                    onStarted: () => setTurns(value => value + 1),
                  },
                }
              : {}),
          }
        : undefined,
    [agentUid, serverUrl, app.id, sessions.current],
  );
  const error = made.error ?? (found && 'error' in found ? found.error : '');
  return (
    <ThemedProvider>
      <Box height="100%" minHeight={0} display="flex" bg="canvas.default">
        <Box
          as="aside"
          width={300}
          flexShrink={0}
          p={2}
          borderRight="1px solid"
          borderColor="border.default"
          overflowY="auto"
          display="flex"
          flexDirection="column"
          gap={3}
        >
          <Box px={2}>
            <Heading as="h2" sx={{ fontSize: 2, mb: 1 }}>
              {app.emoji} Sessions
            </Heading>
            <Text as="p" sx={{ fontSize: 0, color: 'fg.muted', m: 0 }}>
              Several conversations with one agent, each addressed by the
              agent&rsquo;s ULID and its own. New, switch, rename, fork, export,
              delete.
            </Text>
            <Text as="p" sx={{ fontSize: 0, color: 'fg.subtle', mt: 1, mb: 0 }}>
              {agentUid ? `Agent ${agentUid}` : `Asking ${serverUrl}…`}
            </Text>
          </Box>
          {error ? (
            <Text
              as="p"
              role="alert"
              sx={{ fontSize: 0, color: 'danger.fg', px: 2, m: 0 }}
            >
              {error}
            </Text>
          ) : null}
          {agentUid ? (
            <SessionsPane
              sessions={sessions.sessions}
              ended={sessions.ended}
              currentUid={sessions.current}
              busy={sessions.loading}
              error={sessions.error}
              onNew={mode => void sessions.open('', mode)}
              onSwitch={sessions.switchTo}
              onRename={(uid, title) => void sessions.rename(uid, title)}
              onFork={(uid, mode) => void sessions.fork(uid, undefined, mode)}
              onDelete={uid =>
                void sessions.remove(uid).then(exported => {
                  if (exported) {
                    download(
                      `${exported.address}.conversation.json`,
                      JSON.stringify(exported, null, 2),
                    );
                  }
                })
              }
              onExport={uid =>
                void sessions.exportOf(uid).then(exported => {
                  if (exported) {
                    download(
                      `${exported.address}.conversation.json`,
                      JSON.stringify(exported, null, 2),
                    );
                  }
                })
              }
            />
          ) : null}
        </Box>
        <Box flex={1} minWidth={0} minHeight={0}>
          {runsOn ? (
            // Keyed by its session: another one is another conversation.
            <Agent
              key={sessions.current || 'new'}
              agent={app}
              runsOn={runsOn}
            />
          ) : (
            <Box p={3}>
              <Text sx={{ fontSize: 1, color: 'fg.muted' }}>
                Starting {app.name} on {serverUrl}…
              </Text>
            </Box>
          )}
        </Box>
      </Box>
    </ThemedProvider>
  );
};

export default AgentSessionsExample;
