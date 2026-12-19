/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The chat of {@link PageAgentPlugin}, loaded when the plugin is on: an agent
 * whose loop runs in the page, on a spec the host holds in memory, with the
 * commands the page's plugins offer an agent as its tools. No runtime is
 * started; the one service it reaches is AI inference.
 *
 * Who pays for an answer is who is signed in. With `visitors: 'sign-in'`
 * nobody else is answered: the chat's window holds the sign-in form until
 * somebody is. With `visitors: 'trial'` a visitor gets the temporary key the
 * inference service grants, its clock in the chat's header.
 *
 * @module agents/plugins/page-agent/PageAgent
 */

import type { JSX } from 'react';
import { useCallback, useMemo, useState } from 'react';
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
  PAGE_AGENT_SIDEBAR_SELECTOR,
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
};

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
    />
  );
}

function PageAgentChat({
  agent,
  visitors,
  instructions,
  sandbox,
}: PageAgentProps): JSX.Element {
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
  // And the sandbox's, when the agent computes in code on the host's kernel.
  const tools = useMemo(
    () => [
      ...commandTools,
      ...extrasTools,
      ...(sandbox ? [pageAgentSandboxTool(sandbox)] : []),
    ],
    [commandTools, extrasTools, sandbox],
  );
  const { colorMode, theme } = useThemeStore();

  const protocol = useMemo(
    () =>
      browserProtocolConfig({
        agentId: agent.id,
        instructions: [
          agent.systemPrompt,
          sandbox ? pageAgentSandboxNote(sandbox) : undefined,
          instructions,
        ]
          .filter(Boolean)
          .join('\n\n'),
        model: agent.model,
        frontendTools: tools,
        inference,
      }),
    [agent, inference, instructions, sandbox, tools],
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
      // Where the header's "Sidebar panel" docks the chat: the element the
      // host's layout marks. Without one, that option is greyed out.
      sidebarMountPoint={PAGE_AGENT_SIDEBAR_SELECTOR}
      width={440}
      height={620}
      showModelSelector={false}
      showToolsMenu={tools.length > 0}
      showSkillsMenu={false}
      showTokenUsage
      enableEphemeralNotebook={false}
      launching={trial && needsSignIn}
      launchingMessage={
        refused
          ? 'Temporary AI access is unavailable.'
          : 'Preparing secure AI access…'
      }
      panelProps={{ headerContent: header }}
      buttonTooltip={agent.description}
    />
  );
}

export default PageAgent;
