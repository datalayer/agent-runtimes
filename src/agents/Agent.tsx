/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * An agent, as a React component of the host's own page (the user,
 * 16 November 2026: "make sure the Application is a first class React
 * component"; named `Agent` on 1 December 2026, "just use Agent as
 * component name", as the Python `Agent` is the agent written in Python): what `<datalayer-agent>` draws in its shadow root, drawn here
 * in the page itself — no custom element, no script of its own to load —
 * and what the element is a thin wrapper around.
 *
 *   <Agent agent="marketer-anonymous-shared" runsOn={{ kind: 'anonymous-shared', maxTurns: 10 }} />
 *
 *   <Agent
 *     agent={specOfAgent(spec)}
 *     runsOn={{ kind: 'runtime', url, agentId: 'default', thread }}
 *   />
 *
 * **What** it shows (`agent`): an Agentspec, or a name — an example of the
 * catalogue (`web-research`), an agent at its address on Datalayer
 * (`marketer-anonymous-shared`), or a decision's id, framed from Datalayer's run page. A
 * name is read as the element reads one (`readVisitorAgent`), a skeleton in its
 * place meanwhile, never a sentence that says it loads; what cannot be run
 * is said in one sentence, in place (fail fast).
 *
 * **Where** it runs (`runsOn`):
 *
 * - `anonymous-shared` — signed out, on the Anonymous Shared Runtime beside ai-agents, with
 *   a visitor's token the chat mints from ai-inference for that one
 *   agent; in agent-runtimes' anonymous mode unless
 *   `anonymous: false`: the limited preview, the turns left (`maxTurns`),
 *   the temporary key's clock, *Sign in* (`signInUrl` or `onSignIn`, or the
 *   host's own words and action in its place, `callToAction`), and
 *   what its agent would bring that needs a connection of the visitor's
 *   locked in the title bar;
 * - `runtime` — an agent already running on a runtime: a person's own
 *   (its agent-runtimes address `url`, the agent by its name there
 *   `agentId`), or an always-on deployment (no `agentId`: the
 *   agent's own agent); the session to go on with (`thread`); spoken
 *   to with the signed-in person's token (core's IAM store), nothing
 *   launched;
 * - `server` — an agent-runtimes server of the host's own (`url`), with the
 *   visit's embed token when it has one;
 * - `datalayer` — launched on a Datalayer runtime with the signed-in
 *   person's credentials.
 *
 * **How** it looks: in the host's primer-addons theme (`theme: 'host'`, the
 * default) — the page's colours and mode, the agent's accent over
 * them in its conversation — unless its Agentspec names a theme
 * (`interface.theme`) or the host says a mode or a face; `theme: 'own'`
 * draws it in its own theme (`agent` unless it names one), as the element
 * does. Inline, it fills its container (`height`, `100%` by default); `mode`
 * floats it as a bubble, a panel or an avatar instead. `renderer` hands its
 * renderer what a host's own page adds: its plugins, the UI plugins its
 * organization turned off, its computer, the caret (Datalayer's page at an
 * agent's address, `/agents/<slug>`).
 *
 * @module agents/Agent
 */

import { useEffect, useMemo, useState } from 'react';
import type { JSX, ReactNode } from 'react';
import { SkeletonText } from '@primer/react/experimental';
import { Box } from '@datalayer/primer-addons';
import { coreStore } from '@datalayer/core/lib/state/substates/CoreState';
import type { Agentspec, AgentSpec } from '../types/agentspecs';
import type { ResumedThread } from '../types/chat';
import type { ChatCallToAction } from '../chat/anonymous/anonymousMode';
import { getCatalogueAgent } from '../specs/agentCatalogue';
import { UI_CATALOGUE } from '../specs/ui';
import { emptyAgentspec } from './agents/agentspec';
import type { DatalayerVisitors } from './agents/visitorToken';
import { agentUiChoicesOf } from './agentUiPlugins';
import { EmbeddedAgent, type EmbeddedAgentProps } from './embed/EmbeddedAgent';
import { frameInLanguage, frameSrcOf } from './embed/embedConfig';
import {
  DEFAULT_API,
  DEFAULT_INFERENCE,
  MISSING_SENTENCE,
  readVisitorAgent,
  visitorsAt,
} from './embed/visitorAgent';

/** Signed out, on the Anonymous Shared Runtime. */
export type AgentAnonymousShared = {
  kind: 'anonymous-shared';
  /**
   * ai-agents, where an address is read and beside which the anonymous shared
   * runtime answers: the platform's configuration unless given, else the AI
   * plane. Given, it is ai-inference's too unless `inference` says it.
   */
  api?: string;
  /** ai-inference, which mints the visitor's token. */
  inference?: string;
  /** Where Datalayer's run page is, for a decision framed: the page's origin unless given. */
  origin?: string;
  /**
   * Where the conversation runs and what the visitor's token is for, when
   * the host has read it already (the element): a name read here otherwise.
   */
  visitors?: DatalayerVisitors;
  /** The limited preview (agent-runtimes' anonymous mode); on unless false. */
  anonymous?: boolean;
  /** The turns a visitor has today, as the preview counts them. */
  maxTurns?: number;
  /** Where *Sign in* goes. */
  signInUrl?: string;
  /** What *Sign in* does, in place of `signInUrl`. */
  onSignIn?: () => void;
  /**
   * The preview's call to action in the host's words, in place of *Sign in*:
   * for a viewer the host knows is signed in, who tries the demo on the
   * Anonymous Shared Runtime all the same (*Open your own Shopper*).
   */
  callToAction?: ChatCallToAction;
  /**
   * The agent is one of this bundle's (one of the landing's anonymous shared agents):
   * drawn from the catalogue this bundle carries, never from a deployment's
   * copy — one the bundle does not carry is refused in a sentence rather
   * than read from elsewhere (`readVisitorAgent`'s `bundled`).
   */
  bundled?: boolean;
};

/** A person's own agent, already running on a runtime of theirs. */
export type AgentOnRuntime = {
  kind: 'runtime';
  /** The runtime's agent-runtimes address (`…/agent-runtimes/<pool>/<name>`). */
  url: string;
  /**
   * The agent that answers, by its name on that runtime (`default`): a
   * person's own agent, made from its agentspec. Unsaid, the agent's
   * own agent, made there under its id — an always-on deployment.
   */
  agentId?: string;
  /** The runtime's name. */
  name?: string;
  /** The session to go on with: one it holds, or one resumed onto it (`fromRuntime`). */
  thread?: ResumedThread;
};

/** An agent-runtimes server of the host's own. */
export type AgentOnServer = {
  kind: 'server';
  url: string;
  /** The visit's embed token. */
  embedToken?: string;
};

/** Launched on a Datalayer runtime, with the signed-in person's credentials. */
export type AgentOnDatalayer = {
  kind: 'datalayer';
  /** A conversation to go on with, read from its runtime (`fromRuntime`): one opened from the person's history. */
  thread?: ResumedThread;
};

export type AgentRunsOn =
  AgentAnonymousShared | AgentOnRuntime | AgentOnServer | AgentOnDatalayer;

/** What a name, or an Agentspec, comes to where it runs. */
export type ResolvedAgent =
  /** An Agentspec to draw; with `visitors`, on the Anonymous Shared Runtime. */
  | { kind: 'spec'; app: AgentSpec; visitors?: DatalayerVisitors }
  /** A decision: Datalayer's run page, framed. */
  | { kind: 'frame'; src: string }
  /** Not run, and why, in a sentence. */
  | { kind: 'said'; text: string }
  /** Nothing at the address: said to the person in one sentence, the detail to the developer. */
  | { kind: 'missing'; detail: string };

/** ai-agents for a visitor: the host's, else the platform's, else the AI plane's. */
export function visitorApiOf(
  runsOn: Pick<AgentAnonymousShared, 'api'>,
): string {
  return (
    runsOn.api ||
    coreStore.getState().configuration?.aiAgentsUrl ||
    DEFAULT_API
  ).replace(/\/+$/, '');
}

/**
 * ai-inference for a visitor: the host's, else its `api` (as the element's
 * `api` attribute is both), else the platform's, else the AI plane's — never
 * the control plane, where none answers.
 */
export function visitorInferenceOf(
  runsOn: Pick<AgentAnonymousShared, 'api' | 'inference'>,
): string {
  return (
    runsOn.inference ||
    runsOn.api ||
    coreStore.getState().configuration?.aiInferenceUrl ||
    DEFAULT_INFERENCE
  ).replace(/\/+$/, '');
}

const pageOrigin = (): string =>
  typeof window === 'undefined' ? '' : window.location.origin;

/**
 * What an Agentspec comes to where it runs, at once: for a visitor, on the
 * Anonymous Shared Runtime — the one the host read, else the example's of its id.
 */
export function resolvedSpec(
  app: AgentSpec,
  runsOn: AgentRunsOn,
): ResolvedAgent {
  if (runsOn.kind !== 'anonymous-shared') {
    return { kind: 'spec', app };
  }
  return {
    kind: 'spec',
    app,
    visitors:
      runsOn.visitors ??
      visitorsAt(
        visitorApiOf(runsOn),
        app.id,
        undefined,
        visitorInferenceOf(runsOn),
      ),
  };
}

/**
 * Read what a named agent is where it runs: for a visitor, as the
 * element reads one (`readVisitorAgent`: an example kept warm, an address open
 * to visitors, a decision framed, a refusal said); elsewhere, an
 * agent of the catalogue by its id.
 */
export async function resolveAgent({
  app,
  runsOn,
  fetcher,
}: {
  app: AgentSpec | string;
  runsOn: AgentRunsOn;
  fetcher?: typeof fetch;
}): Promise<ResolvedAgent> {
  if (typeof app !== 'string') {
    return resolvedSpec(app, runsOn);
  }
  if (runsOn.kind === 'anonymous-shared') {
    const visitor = await readVisitorAgent({
      api: visitorApiOf(runsOn),
      inference: visitorInferenceOf(runsOn),
      app,
      ...(runsOn.bundled ? { bundled: true } : {}),
      ...(fetcher ? { fetcher } : {}),
    });
    if (visitor.kind === 'decision') {
      return {
        kind: 'frame',
        src: frameSrcOf(runsOn.origin || pageOrigin(), visitor.app),
      };
    }
    if (visitor.kind === 'said' || visitor.kind === 'missing') {
      return visitor;
    }
    return { kind: 'spec', app: visitor.app, visitors: visitor.visitors };
  }
  const found = getCatalogueAgent(app.trim());
  return found
    ? { kind: 'spec', app: found }
    : {
        kind: 'said',
        text: `“${app}” is not an agent of the catalogue: give its Agentspec.`,
      };
}

/**
 * A person's own agent as an agent (the Personal page): a chat whose
 * name, face, welcome, starters and UI are its agentspec's, answered by the
 * agent made from that spec on the person's runtime — nothing of its own
 * enforced there, since the runtime runs the agent as its spec says. An agent
 * that declares a Reactor UI which contributes a chat surface opens with that
 * surface beside the conversation. The host knows neither the surface nor its
 * tool names: the UI spec says what it contributes, and the injected plugin
 * supplies its own tools and handlers.
 */
export function specOfAgent(
  spec: Pick<
    Agentspec,
    | 'id'
    | 'name'
    | 'description'
    | 'emoji'
    | 'welcomeMessage'
    | 'suggestions'
    | 'presentation'
  >,
): AgentSpec {
  const app = emptyAgentspec('chat');
  app.id = spec.id;
  app.name = spec.name;
  app.description = spec.description;
  app.agent = spec.id;
  app.owner = 'Datalayer <info@datalayer.io>';
  if (spec.emoji) {
    app.emoji = spec.emoji;
  }
  // How it presents itself, for a host that adds a panel for it (`AgentSlots.leftPanel`).
  if (spec.presentation) {
    app.presentation = spec.presentation;
  }
  // The resolved choices include the agent's own UI and the UI injected by
  // its MCP servers, skills and backend tools.
  const ownUi = agentUiChoicesOf(spec.id);
  // A chat-only agent deliberately does not mount work surfaces. The
  // agentspec's UI choices are the sole source of that decision: any injected
  // Reactor UI whose catalogue entry contributes `agent.chat.surface` gets a
  // split work area. There is no coupling here to a notebook, document, tool
  // id or handler; each plugin owns those details.
  const hasWorkSurface = ownUi.some(
    choice =>
      choice.placement === 'message' &&
      UI_CATALOGUE[choice.plugin]?.contributions.points.includes(
        'agent.chat.surface',
      ),
  );
  app.interface.layout = hasWorkSurface ? 'split' : 'chat';
  app.interface.welcome = spec.welcomeMessage || spec.description;
  app.interface.starters = (spec.suggestions ?? []).map(suggestion => ({
    label: suggestion.summary || suggestion.text,
    message: suggestion.text,
  }));
  // Its own UI and that of the MCP servers, skills and tools it uses: the
  // Marketer's post previews, *Sign in to LinkedIn* (15 November 2026).
  app.ui = [...app.ui, ...ownUi];
  return app;
}

export type AgentProps = Pick<
  EmbeddedAgentProps,
  | 'mode'
  | 'accent'
  | 'colorMode'
  | 'font'
  | 'language'
  | 'speech'
  | 'host'
  | 'plugins'
  | 'ownPortal'
  | 'resume'
  | 'instance'
  | 'renderer'
> & {
  /** The agent: an Agentspec, a catalogue example's id, an address on Datalayer, or a decision's id. */
  agent: AgentSpec | string;
  /** Where it runs. */
  runsOn: AgentRunsOn;
  /** In the host's primer-addons theme (the default), or in its own (the element's). */
  theme?: 'host' | 'own';
  /** Inline, its height: it fills its container (`100%`) unless given. */
  height?: number | string;
  /** What holds its place while a name is read; a skeleton unless given. */
  skeleton?: ReactNode;
};

/** The skeleton of a conversation while its agent is read. */
export function AgentSkeleton({
  height = '100%',
}: {
  height?: number | string;
}): JSX.Element {
  return (
    <div
      role="status"
      aria-busy="true"
      aria-label="Loading the agent"
      className="datalayer-agent-waiting"
      style={{
        height,
        padding: 16,
        display: 'flex',
        flexDirection: 'column',
        gap: 12,
        boxSizing: 'border-box',
      }}
      data-agent-skeleton=""
    >
      <SkeletonText lines={1} />
      <SkeletonText lines={3} />
      <SkeletonText lines={2} />
    </div>
  );
}

/**
 * Where no agent is at the address: one sentence, centred in the
 * agent's frame in the theme's muted ink — no internal name, no
 * prefix. The detail (which examples are kept for visitors, the embed
 * token) goes to the developer, in the console.
 */
export function AgentMissing({
  height,
  detail,
}: {
  height: number | string;
  detail: string;
}): JSX.Element {
  useEffect(() => {
    console.warn(detail);
  }, [detail]);
  return (
    <Box
      role="status"
      className="datalayer-agent-missing"
      height={height}
      minHeight="160px"
      p={3}
      display="flex"
      alignItems="center"
      justifyContent="center"
      textAlign="center"
      color="fg.muted"
      fontSize={1}
      sx={{ boxSizing: 'border-box' }}
      data-agent-missing=""
    >
      {MISSING_SENTENCE}
    </Box>
  );
}

export function Agent({
  agent: app,
  runsOn,
  theme = 'host',
  height = '100%',
  skeleton,
  ...look
}: AgentProps): JSX.Element {
  // An Agentspec is drawn at once; a name is read first.
  const given = typeof app === 'string' ? undefined : app;
  const named = typeof app === 'string' ? app : '';
  // Where it runs, by what it is: a host that writes it inline must not read it again.
  const where = JSON.stringify({ ...runsOn, onSignIn: undefined });
  const atOnce = useMemo(
    () => (given ? resolvedSpec(given, runsOn) : undefined),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [given, where],
  );
  const [read, setRead] = useState<{
    key: string;
    resolved: ResolvedAgent;
  }>();
  const key = `${named}\n${where}`;
  useEffect(() => {
    if (!named) {
      return undefined;
    }
    let current = true;
    resolveAgent({ app: named, runsOn })
      .catch((error: unknown): ResolvedAgent => ({
        kind: 'said',
        text: error instanceof Error ? error.message : String(error),
      }))
      .then(resolved => {
        if (current) {
          setRead({ key, resolved });
        }
      });
    return () => {
      current = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  const resolved = atOnce ?? (read?.key === key ? read.resolved : undefined);
  if (!resolved) {
    return <>{skeleton ?? <AgentSkeleton height={height} />}</>;
  }
  if (resolved.kind === 'missing') {
    return <AgentMissing height={height} detail={resolved.detail} />;
  }
  if (resolved.kind === 'said') {
    return (
      <p role="status" className="datalayer-agent-said">
        {resolved.text}
      </p>
    );
  }
  if (resolved.kind === 'frame') {
    return (
      <iframe
        className="datalayer-agent-frame"
        src={frameInLanguage(resolved.src, look.language)}
        title="Datalayer agent"
        style={{ width: '100%', height, border: 0 }}
        allow="clipboard-write"
      />
    );
  }
  const visitor = runsOn.kind === 'anonymous-shared' ? runsOn : undefined;
  const anonymous = Boolean(visitor && visitor.anonymous !== false);
  return (
    <EmbeddedAgent
      app={resolved.app}
      {...look}
      height={height}
      followHost={theme === 'host'}
      {...(resolved.visitors ? { visitors: resolved.visitors } : {})}
      {...(visitor && anonymous
        ? {
            runAsAnonymous: true,
            ...(visitor.maxTurns ? { maxTurns: visitor.maxTurns } : {}),
            ...(visitor.signInUrl ? { signInUrl: visitor.signInUrl } : {}),
            ...(visitor.onSignIn ? { onSignIn: visitor.onSignIn } : {}),
            ...(visitor.callToAction
              ? { callToAction: visitor.callToAction }
              : {}),
          }
        : {})}
      {...(runsOn.kind === 'runtime'
        ? {
            kept: {
              url: runsOn.url.replace(/\/+$/, ''),
              ...(runsOn.name ? { name: runsOn.name } : {}),
            },
            ...(runsOn.agentId ? { agentId: runsOn.agentId } : {}),
            ...(runsOn.thread ? { thread: runsOn.thread } : {}),
          }
        : {})}
      {...(runsOn.kind === 'datalayer' && runsOn.thread
        ? { thread: runsOn.thread }
        : {})}
      {...(runsOn.kind === 'server'
        ? {
            serverUrl: runsOn.url,
            ...(runsOn.embedToken ? { embedToken: runsOn.embedToken } : {}),
          }
        : {})}
    />
  );
}

export default Agent;
