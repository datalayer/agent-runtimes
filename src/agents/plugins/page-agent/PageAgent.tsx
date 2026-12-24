/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The chat of {@link PageAgentPlugin}, loaded when the plugin is on: an agent
 * whose loop runs in the page, on a spec the host holds in memory, with the
 * commands the page's plugins offer an agent as its tools, and the tools of
 * the MCP server its host serves, if it serves one. No runtime is started;
 * the one remote service it reaches is AI inference.
 *
 * The host's MCP server is in the chat's footer, in its MCP menu
 * ({@link pageAgentHostMcpServer}): its name, whether it is connecting,
 * connected or failed and why, and its tools, each with a switch — a tool
 * switched off is not offered to the model from the next message on. The
 * Tools menu beside it lists the agent's other tools. A server that cannot
 * be reached leaves the chat without its tools, and the menu says why.
 *
 * What the MCP server's tools ask the person — replacing a file that exists
 * — stands with the chat's tool approvals (its banner and review dialog,
 * the assistant's balloon), and the call waits for their answer.
 *
 * Who pays for an answer is who is signed in. With `visitors: 'sign-in'`
 * nobody else is answered: the chat's window holds the sign-in form until
 * somebody is. With `visitors: 'trial'` a visitor gets the temporary key the
 * inference service grants, its clock in the chat's header.
 *
 * @module agents/plugins/page-agent/PageAgent
 */

import type { JSX } from 'react';
import {
  useCallback,
  useEffect,
  useMemo,
  useState,
  useSyncExternalStore,
} from 'react';
import { Button, Flash, Text } from '@primer/react';
import { SignOutIcon } from '@primer/octicons-react';
import { Box, useThemeStore } from '@datalayer/primer-addons';
import { AiAgentIcon } from '@datalayer/icons-react';
import { AnonymousKeyTimer } from '@datalayer/core/lib/components/anonymous/AnonymousKeyTimer';
import { SignInSimple } from '@datalayer/core/lib/views/iam';
import { iamStore, useIAMStore } from '../../../state';
import {
  ChatFloating,
  type FloatingConversation,
} from '../../../chat/ChatFloating';
import { useBrowserInference } from '../../../hooks/useBrowserInference';
import { browserProtocolConfig } from '../../../runtimes/browser/protocol';
import { useAgentCommandTools } from '../../../tools/adapters/commands/frontendCommandTools';
import { useContributions } from '@datalayer/reactor/react';
import { AgentChatExtras } from '../../core';
import {
  pageAgentSandboxNote,
  pageAgentSandboxProblem,
  pageAgentSandboxTool,
  usesHostSandbox,
} from './sandbox';
import {
  connectPageAgentMcp,
  PageAgentApprovals,
  pageAgentHostMcpServer,
  type McpState,
  type PageAgentMcpConnection,
} from './mcp';
import { pageAgentModels } from './models';
import {
  PAGE_AGENT_SIDEBAR_SELECTOR,
  PAGE_AGENT_VIEW_MODE_KEY,
  type PageAgentMcpServer,
  type PageAgentSandbox,
  type PageAgentSpec,
  type PageAgentVisitors,
} from './spec';

/** Where an account is made and a password reset: the form stands on a page that has neither. */
const DATALAYER_SITE = 'https://datalayer.ai';

export type PageAgentProps = {
  /** The agent, held by the host: nothing is read from the catalogue. */
  agent: PageAgentSpec;
  /** What somebody who is not signed in gets. */
  visitors: PageAgentVisitors;
  /** What the host adds to the agent's prompt: the page it is on. */
  instructions?: string;
  /**
   * The code sandbox the host serves, for an agent whose spec computes in
   * one (`sandboxVariant`): its `execute_code` runs there.
   */
  sandbox?: PageAgentSandbox;
  /**
   * The MCP server the host serves, for the agent to call its tools: the
   * chat connects to it, and each tool it lists is one of the agent's.
   */
  mcpServer?: PageAgentMcpServer;
};

/** The footer's models, read once: the catalogue does not change in a page. */
const PAGE_AGENT_MODELS = pageAgentModels();

/**
 * The host's MCP server, connected for as long as the chat is mounted.
 * A server that cannot be reached is said (the footer's MCP menu), never
 * worked around: the agent is told of no tool it cannot call.
 */
function usePageAgentMcp(server: PageAgentMcpServer | undefined): McpState {
  const [state, setState] = useState<McpState>(
    server ? { status: 'connecting' } : { status: 'none' },
  );
  useEffect(() => {
    if (!server) {
      setState({ status: 'none' });
      return;
    }
    const described = server;
    let ended = false;
    let held: PageAgentMcpConnection | undefined;
    setState({ status: 'connecting' });
    connectPageAgentMcp(described).then(
      connection => {
        if (ended) {
          void connection.close();
          return;
        }
        held = connection;
        setState({ status: 'connected', connection });
      },
      (failure: unknown) => {
        if (!ended) {
          setState({
            status: 'failed',
            problem: `The agent's MCP server (${described.name}, at ${described.url}) could not be reached: ${
              failure instanceof Error ? failure.message : String(failure)
            }`,
          });
        }
      },
    );
    return () => {
      ended = true;
      void held?.close();
    };
  }, [server]);
  return state;
}

/** Nothing to ask while no MCP server is connected. */
const NO_APPROVALS = new PageAgentApprovals();

/** The sign-in form in the chat's window, and what the sign-in said when it failed. */
function PageAgentSignIn({ agent }: { agent: PageAgentSpec }): JSX.Element {
  const iamUrl = useIAMStore(state => state.iamUrl);
  const [error, setError] = useState<string>();
  // A password's token and a pasted API key alike: checked with IAM, then kept
  // by the IAM store, as everywhere else in Datalayer.
  const signIn = useCallback((token: string) => {
    setError(undefined);
    iamStore
      .getState()
      .login(token.trim())
      .catch((failure: unknown) =>
        setError(failure instanceof Error ? failure.message : String(failure)),
      );
  }, []);
  return (
    <Box
      data-page-agent-sign-in=""
      sx={{ flex: 1, minHeight: 0, overflowY: 'auto', p: 3 }}
    >
      {error ? (
        <Flash variant="danger" sx={{ mb: 3 }}>
          Unable to sign in: {error}
        </Flash>
      ) : null}
      <SignInSimple
        name={`Sign in to talk to the ${agent.name}`}
        icon={<AiAgentIcon colored size={24} />}
        description="It answers through Datalayer AI inference, on your account’s credits."
        loginUrl={`${iamUrl}/api/iam/v1/login`}
        onSignIn={signIn}
        onApiKeySignIn={signIn}
        apiKey
        fillHeight={false}
        signUpHref={`${DATALAYER_SITE}/signup`}
        forgotPasswordHref={`${DATALAYER_SITE}/password`}
      />
    </Box>
  );
}

/** Who the agent answers as, and the way out. */
function SignedIn(): JSX.Element {
  const handle = useIAMStore(state => state.user?.handle);
  return (
    <Box sx={{ display: 'flex', alignItems: 'center', gap: 2, minWidth: 0 }}>
      {handle ? (
        <Text sx={{ fontSize: 0, color: 'fg.muted' }}>{handle}</Text>
      ) : null}
      <Button
        size="small"
        variant="invisible"
        leadingVisual={SignOutIcon}
        onClick={() => iamStore.getState().logout()}
      >
        Sign out
      </Button>
    </Box>
  );
}

export function PageAgent({
  agent,
  visitors,
  instructions,
  sandbox,
  mcpServer,
}: PageAgentProps): JSX.Element {
  // An agent that computes in code and a host with nothing to run it on:
  // said in the chat's place, never answered without its sandbox.
  const problem = pageAgentSandboxProblem(agent, sandbox);
  if (problem) {
    return (
      <Flash
        variant="danger"
        data-page-agent-sandbox-problem=""
        sx={{
          position: 'fixed',
          right: 20,
          bottom: 20,
          zIndex: 1001,
          maxWidth: 440,
        }}
      >
        {problem}
      </Flash>
    );
  }
  return (
    <PageAgentChat
      agent={agent}
      visitors={visitors}
      instructions={instructions}
      sandbox={usesHostSandbox(agent) ? sandbox : undefined}
      mcpServer={mcpServer}
    />
  );
}

function PageAgentChat({
  agent,
  visitors,
  instructions,
  sandbox,
  mcpServer,
}: PageAgentProps): JSX.Element {
  const mcp = usePageAgentMcp(mcpServer);
  const trial = visitors === 'trial';
  const { inference, anonymous, needsSignIn } = useBrowserInference(
    trial,
    trial ? agent.id : '',
  );
  // Every command the plugins on this page offer an agent, run through the
  // reactor: switch a plugin off and its tools go with it.
  const commandTools = useAgentCommandTools();
  // The frontend tools plugins hand any chat of the page with its extras
  // (the spaces' tools, for one), as the agent's chat elsewhere gets them.
  const extrasEntries = useContributions(AgentChatExtras);
  const extrasTools = useMemo(
    () =>
      extrasEntries.flatMap(
        entry => entry.value.extras.value.frontendTools ?? [],
      ),
    [extrasEntries],
  );
  // And the sandbox's, when the agent computes in code on the host's kernel;
  // and the host's MCP server's, once connected.
  const mcpConnection = mcp.status === 'connected' ? mcp.connection : undefined;
  // What its tools ask the person, waiting with the chat's tool approvals.
  const approvals = mcpConnection?.approvals ?? NO_APPROVALS;
  const pendingApprovals = useSyncExternalStore(
    approvals.subscribe,
    approvals.pending,
    // Rendered on a server too (a host's static pages): nothing waits there.
    approvals.pending,
  );
  const approve = useCallback(
    (id: string) => {
      approvals.decide(id, true);
    },
    [approvals],
  );
  const decline = useCallback(
    (id: string) => {
      approvals.decide(id, false);
    },
    [approvals],
  );
  // The page's own tools, which the footer's Tools menu lists; the MCP
  // server's are in its MCP menu, with their switches.
  const pageTools = useMemo(
    () => [
      ...commandTools,
      ...extrasTools,
      ...(sandbox ? [pageAgentSandboxTool(sandbox)] : []),
    ],
    [commandTools, extrasTools, sandbox],
  );
  const tools = useMemo(
    () => [...pageTools, ...(mcpConnection?.tools ?? [])],
    [pageTools, mcpConnection],
  );
  const hostMcpServers = useMemo(
    () => (mcpServer ? [pageAgentHostMcpServer(mcpServer, mcp)] : undefined),
    [mcpServer, mcp],
  );

  const { colorMode, theme } = useThemeStore();

  const protocol = useMemo(
    () =>
      browserProtocolConfig({
        agentId: agent.id,
        instructions: [
          agent.systemPrompt,
          sandbox ? pageAgentSandboxNote(sandbox) : undefined,
          mcpConnection?.instructions,
          instructions,
        ]
          .filter(Boolean)
          .join('\n\n'),
        model: agent.model,
        frontendTools: tools,
        inference,
      }),
    [agent, inference, instructions, sandbox, tools, mcpConnection],
  );
  const suggestions = useMemo(
    () =>
      (agent.suggestions ?? []).map(item => ({
        title: item.summary || item.text,
        message: item.text,
      })),
    [agent],
  );

  const signIn: FloatingConversation | undefined =
    !trial && needsSignIn
      ? {
          body: <PageAgentSignIn agent={agent} />,
          presence: 'idle',
          answering: false,
        }
      : undefined;
  const refused = trial && anonymous.status === 'failed';
  const header = !needsSignIn ? (
    anonymous.expiresAt ? (
      <AnonymousKeyTimer
        expiresAt={anonymous.expiresAt}
        grantedMs={anonymous.grantedMs}
        label="AI key"
      />
    ) : (
      <SignedIn />
    )
  ) : null;

  const connecting = mcp.status === 'connecting';

  return (
    <ChatFloating
      protocol={protocol}
      useStore={false}
      conversation={signIn}
      themeVariant={theme}
      colorMode={colorMode}
      title={agent.name}
      description={agent.welcomeMessage ?? agent.description}
      suggestions={suggestions}
      position="bottom-right"
      defaultViewMode="floating-small"
      // The mode the person chose is found again after a reload: a chat made draggable stays resizable.
      viewModeMemoryKey={PAGE_AGENT_VIEW_MODE_KEY}
      // Where the header's "Sidebar panel" docks the chat: the element the
      // host's layout marks. Without one, that option is greyed out.
      sidebarMountPoint={PAGE_AGENT_SIDEBAR_SELECTOR}
      width={440}
      height={620}
      // The footer's model menu: what AI inference routes, opening on the
      // agent's own model; the choice is sent with the next message.
      showModelSelector
      availableModels={PAGE_AGENT_MODELS}
      showToolsMenu={pageTools.length > 0}
      showToolApprovalBanner
      pendingApprovals={pendingApprovals}
      onApproveApproval={approve}
      onRejectApproval={decline}
      showSkillsMenu={false}
      showTokenUsage
      enableEphemeralNotebook={false}
      launching={(trial && needsSignIn) || connecting}
      launchingMessage={
        refused
          ? 'Temporary AI access is unavailable.'
          : connecting
            ? 'Connecting to the agent’s MCP server…'
            : 'Preparing secure AI access…'
      }
      panelProps={{
        headerContent: header,
        initialModel: agent.model,
        // The footer's MCP menu, for a host that serves a server; none
        // otherwise: this agent has no runtime to bring any.
        showMcpMenu: hostMcpServers !== undefined,
        hostMcpServers,
      }}
      buttonTooltip={agent.description}
    />
  );
}

export default PageAgent;
