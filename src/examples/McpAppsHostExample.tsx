/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * McpAppsHostExample
 *
 * A host of MCP Apps with no model: it lists the apps of an agent's MCP
 * servers, calls the tool of the one picked with the input typed, through
 * the runtime, and draws the app with the tool's result in a sandboxed frame.
 */

import React, {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import {
  ActionList,
  Button,
  Flash,
  Heading,
  Label,
  Spinner,
  Text,
  Textarea,
} from '@primer/react';
import { AppsIcon, PlayIcon } from '@primer/octicons-react';
import { Box, setupPrimerPortals } from '@datalayer/primer-addons';
import { useIAMStore } from '@datalayer/core/lib/state/substates/IAMState';
import {
  McpAppFrame,
  openInNewTab,
  relayOf,
  type McpAppData,
  type McpAppsRuntime,
} from '../agents/plugins/mcp-apps';
import { ensureServerAgent } from '../agents/plugins/agents/switchable';
import { ThemedProvider } from './utils/themedProvider';
import { uniqueAgentId } from './utils/agentId';
import { resolveExampleAgentRuntimesUrl } from './utils/useExampleAgentRuntimesUrl';
import {
  ALL_MCP_APPS_SERVERS,
  ensureMcpAppsSandbox,
  mcpAppsAgentPayload,
} from './mcp-apps/mcpAppsExamples';

setupPrimerPortals();

const AGENT_NAME = 'mcp-apps-host-example-agent';

/** How long the servers are given to start before the list is shown as it is. */
const LIST_ATTEMPTS = 20;
const LIST_INTERVAL_MS = 1500;

/** An app as the runtime lists it: a tool with a page, of one server. */
type ListedApp = {
  serverId: string;
  toolName: string;
  title: string;
  description: string;
  inputSchema: {
    properties?: Record<string, { default?: unknown }>;
  };
  resourceUri: string;
  visibility: string[];
};

const keyOf = (app: ListedApp): string => `${app.serverId}/${app.toolName}`;

/** The input a tool is called with when nothing is typed: its schema's defaults. */
function defaultInputOf(app: ListedApp): string {
  const input: Record<string, unknown> = {};
  for (const [name, property] of Object.entries(
    app.inputSchema?.properties ?? {},
  )) {
    if (property && property.default !== undefined) {
      input[name] = property.default;
    }
  }
  return JSON.stringify(input, null, 2);
}

/** The words of a tool's result: what is shown where the app cannot be drawn. */
function textOf(result: unknown): string {
  const content = (result as { content?: unknown } | null)?.content;
  if (!Array.isArray(content)) {
    return '';
  }
  return content
    .map(part =>
      part && typeof part === 'object' && 'text' in part
        ? String((part as { text: unknown }).text)
        : '',
    )
    .filter(Boolean)
    .join('\n');
}

/** The apps of an agent, asked of its runtime once. */
async function listApps(
  runtime: McpAppsRuntime,
  signal: AbortSignal,
): Promise<ListedApp[]> {
  const response = await fetch(
    `${runtime.serverUrl}/api/v1/mcp/apps/${encodeURIComponent(runtime.agentId)}`,
    {
      headers: runtime.token
        ? { Authorization: `Bearer ${runtime.token}` }
        : undefined,
      signal,
    },
  );
  if (!response.ok) {
    throw new Error(
      `The apps were not listed (${response.status} ${response.statusText}).`,
    );
  }
  const body = (await response.json()) as { apps?: ListedApp[] };
  return body.apps ?? [];
}

const McpAppsHostInner: React.FC = () => {
  ensureMcpAppsSandbox();
  const token = useIAMStore(state => state.token) ?? undefined;
  const agentId = useMemo(() => uniqueAgentId(AGENT_NAME), []);
  const serverUrl = useMemo(() => resolveExampleAgentRuntimesUrl('local'), []);
  const runtime = useMemo<McpAppsRuntime>(
    () => ({ serverUrl, agentId, ...(token ? { token } : {}) }),
    [serverUrl, agentId, token],
  );

  const [apps, setApps] = useState<ListedApp[]>();
  const [startError, setStartError] = useState<string>();
  const [selected, setSelected] = useState<string>();
  const [input, setInput] = useState('{}');
  const [calling, setCalling] = useState(false);
  const [callError, setCallError] = useState<string>();
  const [drawn, setDrawn] = useState<{ app: McpAppData; turn: number }>();
  const [said, setSaid] = useState<string[]>([]);
  const turn = useRef(0);

  // The agent, then its apps: listed once for the agent. Its servers start
  // beside the runtime after the agent is created, so the list is asked
  // again, a bounded number of times, until each server has answered.
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    const start = async (): Promise<void> => {
      await ensureServerAgent(
        serverUrl,
        agentId,
        mcpAppsAgentPayload(
          ALL_MCP_APPS_SERVERS,
          'An agent with every MCP Apps example server.',
        ),
        token,
      );
      let listed: ListedApp[] = [];
      for (let attempt = 0; attempt < LIST_ATTEMPTS; attempt += 1) {
        if (signal.aborted) {
          return;
        }
        listed = await listApps(runtime, signal);
        const answered = new Set(listed.map(app => app.serverId));
        if (ALL_MCP_APPS_SERVERS.every(server => answered.has(server.id))) {
          break;
        }
        await new Promise(resolve => setTimeout(resolve, LIST_INTERVAL_MS));
      }
      if (signal.aborted) {
        return;
      }
      setApps(listed);
      if (listed[0]) {
        setSelected(keyOf(listed[0]));
        setInput(defaultInputOf(listed[0]));
      }
    };
    start().catch((error: unknown) => {
      if (!signal.aborted) {
        setStartError(error instanceof Error ? error.message : String(error));
      }
    });
    return () => controller.abort();
  }, [serverUrl, agentId, token, runtime]);

  // One relay for a server, for as long as the runtime is the same: an app
  // reaches the server it came from, and nothing else.
  const relays = useMemo(() => {
    const made = new Map<string, ReturnType<typeof relayOf>>();
    return (serverId: string) => {
      let relay = made.get(serverId);
      if (!relay) {
        relay = relayOf(runtime, serverId);
        made.set(serverId, relay);
      }
      return relay;
    };
  }, [runtime]);

  const app = apps?.find(each => keyOf(each) === selected);
  const callable = app?.visibility.includes('app') ?? false;

  const pick = useCallback((picked: ListedApp) => {
    setSelected(keyOf(picked));
    setInput(defaultInputOf(picked));
    setCallError(undefined);
  }, []);

  const open = useCallback(async () => {
    if (!app) {
      return;
    }
    let toolInput: Record<string, unknown>;
    try {
      const parsed: unknown = JSON.parse(input || '{}');
      if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
        throw new Error('The input is a JSON object.');
      }
      toolInput = parsed as Record<string, unknown>;
    } catch (error) {
      setCallError(error instanceof Error ? error.message : String(error));
      return;
    }
    setCalling(true);
    setCallError(undefined);
    try {
      // The tool, called by the host in place of a model, through the runtime.
      const result = await relays(app.serverId).callTool(
        app.toolName,
        toolInput,
      );
      turn.current += 1;
      setDrawn({
        app: {
          serverId: app.serverId,
          resourceUri: app.resourceUri,
          toolName: app.toolName,
          toolInput,
          result,
        },
        turn: turn.current,
      });
    } catch (error) {
      setCallError(error instanceof Error ? error.message : String(error));
    } finally {
      setCalling(false);
    }
  }, [app, input, relays]);

  // What an app asks of its host besides its server: there is no
  // conversation here, so what it says is shown under it.
  const actions = useMemo(
    () => ({
      say: (text: string): boolean => {
        setSaid(previous => [...previous.slice(-4), text]);
        return true;
      },
      openLink: openInNewTab,
    }),
    [],
  );

  if (startError) {
    return (
      <Box p={4}>
        <Flash variant="danger">{startError}</Flash>
      </Box>
    );
  }

  return (
    <Box height="100%" minHeight={0} display="flex" bg="canvas.default">
      <Box
        width={340}
        flexShrink={0}
        borderRight="1px solid"
        borderColor="border.default"
        display="flex"
        flexDirection="column"
        minHeight={0}
      >
        <Box p={3} borderBottom="1px solid" borderColor="border.default">
          <Box display="flex" alignItems="center" gap={2}>
            <AppsIcon size={16} />
            <Heading as="h3" sx={{ fontSize: 2 }}>
              MCP Apps host
            </Heading>
          </Box>
          <Text as="p" sx={{ fontSize: 0, color: 'fg.muted', m: 0, mt: 1 }}>
            The apps of the agent’s MCP servers. Pick one, edit its input and
            open it: the host calls the tool, no model is involved.
          </Text>
        </Box>
        <Box flex={1} minHeight={0} overflow="auto">
          {!apps ? (
            <Box display="flex" alignItems="center" gap={2} p={3}>
              <Spinner size="small" />
              <Text sx={{ fontSize: 1, color: 'fg.muted' }}>
                Starting the agent and its MCP servers…
              </Text>
            </Box>
          ) : apps.length === 0 ? (
            <Text as="p" sx={{ fontSize: 1, color: 'fg.muted', p: 3, m: 0 }}>
              No MCP server of the agent ships an app: none has started.
            </Text>
          ) : (
            <ActionList selectionVariant="single" aria-label="Apps">
              {apps.map(each => (
                <ActionList.Item
                  key={keyOf(each)}
                  selected={keyOf(each) === selected}
                  onSelect={() => pick(each)}
                >
                  {each.title}
                  <ActionList.Description variant="block">
                    {each.serverId}
                    {each.visibility.includes('model') ? '' : ' · app only'}
                  </ActionList.Description>
                </ActionList.Item>
              ))}
            </ActionList>
          )}
        </Box>
        {app && (
          <Box
            p={3}
            borderTop="1px solid"
            borderColor="border.default"
            display="flex"
            flexDirection="column"
            gap={2}
          >
            <Text sx={{ fontSize: 0, color: 'fg.muted' }}>
              {app.description}
            </Text>
            <Textarea
              aria-label={`Input of ${app.toolName}, as JSON`}
              value={input}
              onChange={event => setInput(event.target.value)}
              rows={6}
              block
              resize="vertical"
              sx={{ fontFamily: 'mono', fontSize: 0 }}
            />
            <Button
              variant="primary"
              leadingVisual={PlayIcon}
              disabled={calling || !callable}
              onClick={() => void open()}
            >
              {calling ? 'Calling…' : `Call ${app.toolName} and open`}
            </Button>
            {!callable && (
              <Text sx={{ fontSize: 0, color: 'fg.muted' }}>
                Its server offers this tool to the model alone.
              </Text>
            )}
            {callError && <Flash variant="danger">{callError}</Flash>}
          </Box>
        )}
      </Box>
      <Box flex={1} minWidth={0} overflow="auto" p={3}>
        {drawn ? (
          <>
            <Box display="flex" alignItems="center" gap={2} mb={2}>
              <Heading as="h4" sx={{ fontSize: 1 }}>
                {drawn.app.toolName}
              </Heading>
              <Label>{drawn.app.serverId}</Label>
              <Label variant="secondary">{drawn.app.resourceUri}</Label>
            </Box>
            <McpAppFrame
              // A frame for a call: its result does not change once drawn.
              key={drawn.turn}
              app={drawn.app}
              relay={relays(drawn.app.serverId)}
              actions={actions}
              fallback={
                <Text sx={{ whiteSpace: 'pre-wrap' }}>
                  {textOf(drawn.app.result)}
                </Text>
              }
            />
            {said.length > 0 && (
              <Box mt={3}>
                <Heading as="h5" sx={{ fontSize: 0, color: 'fg.muted', mb: 1 }}>
                  What the app said to the conversation
                </Heading>
                {said.map((text, index) => (
                  <Text
                    as="p"
                    key={`${index}-${text}`}
                    sx={{ fontSize: 1, m: 0, mb: 1, whiteSpace: 'pre-wrap' }}
                  >
                    {text}
                  </Text>
                ))}
              </Box>
            )}
          </>
        ) : (
          <Text as="p" sx={{ fontSize: 1, color: 'fg.muted', m: 0 }}>
            The app is drawn here, in a sandboxed frame, with the result of its
            tool.
          </Text>
        )}
      </Box>
    </Box>
  );
};

const McpAppsHostExample: React.FC = () => (
  <ThemedProvider>
    <McpAppsHostInner />
  </ThemedProvider>
);

export default McpAppsHostExample;
