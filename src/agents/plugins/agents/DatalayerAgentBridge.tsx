/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The Datalayer target: a real agent, launched from a spec.
 *
 * It used to be a *sandbox* setting. Choosing Datalayer told the host's own
 * agent-runtimes server to run its sandbox on a Datalayer runtime, which gave
 * a Jupyter server in the cloud and an agent still running locally. That is a
 * different thing from what the target says it is, and it showed: a person
 * picked Datalayer and stayed on whatever agent the host had.
 *
 * So this target goes through the agent hook instead — the same one every
 * example uses — and asks for an agentspec by name. The platform allocates a
 * runtime, creates the agent on it from the spec, and hands back both halves:
 * the Jupyter ingress the notebook binds to, and the agent-runtimes base URL
 * the chat talks to. Both are reported into the sandbox service, because that
 * is where every surface already reads from.
 *
 * A component rather than part of the switchable service, because launching is
 * a hook and a service is not a React thing. It renders nothing.
 *
 * @module agents/plugins/agents/DatalayerAgentBridge
 */

import type { JSX } from 'react';
import { useEffect, useMemo, useState } from 'react';
import { useReactorPlatform, useSignalValue } from '@datalayer/reactor/react';

import { useAgentRuntimes } from '../../../hooks/useAgentRuntimes';
import {
  ensureVisitorAgent,
  VisitorRuntimeUnreachable,
  visitorRetrySeconds,
} from '../../agents/visitorToken';
import { AGENTSPECS } from '../../../specs/agents/agents';
import { IDLE_SANDBOX_TARGET_SIGNAL } from '../../core';
import { agentLaunchOf } from './agentLaunch';
import {
  AGENTS_PLUGIN_NAME,
  DEFAULT_DATALAYER_AGENTSPEC,
  type AgentsConfig,
} from './plugin';
import { useOptionalSandboxService } from './useSandboxService';

export function DatalayerAgentBridge(): JSX.Element | null {
  const reactor = useReactorPlatform();
  const agentsConfig = reactor.getConfig<AgentsConfig>(AGENTS_PLUGIN_NAME);
  const agentSpecId =
    agentsConfig?.datalayerAgentSpecId ?? DEFAULT_DATALAYER_AGENTSPEC;
  const createPayload = agentsConfig?.datalayerCreatePayload;
  // A conversation without an account: the agent is already on
  // the Anonymous Shared Runtime, kept warm there; nothing is allocated or made.
  const visitors = agentsConfig?.datalayerVisitors;
  // An always-on deployment, on a runtime of its own: its agent was made
  // there from the deployment record as the runtime started; nothing is
  // allocated or made either.
  const kept = agentsConfig?.datalayerKept;
  const already = visitors?.url ?? kept?.url;

  const service = useOptionalSandboxService();
  const target = useSignalValue(service?.target ?? IDLE_SANDBOX_TARGET_SIGNAL);
  const onDatalayer = target === 'datalayer';

  /*
   * On the Anonymous Shared Runtime, the agent's base agent made before the page
   * follows it: an agent at its address has none until
   * a visitor opens it, and its runtime holds no plugin of it until then —
   * so the page's plugin of the pair would stand down and its chat
   * have nothing to speak to. Asked with a visitor's token, the runtime
   * makes it and says which agent it is; the runtime is reported only then,
   * and its refusal is said in its sentence.
   */
  const visitorAgentId = (
    createPayload?.agentspec as { id?: unknown } | undefined
  )?.id;
  const [visitorAgent, setVisitorAgent] = useState<{
    ready?: boolean;
    error?: string;
  }>({});
  useEffect(() => {
    setVisitorAgent({});
    if (!visitors || !onDatalayer) {
      return;
    }
    if (typeof visitorAgentId !== 'string' || !visitorAgentId) {
      setVisitorAgent({
        error:
          'A conversation without an account runs an agent: none was given.',
      });
      return;
    }
    let current = true;
    let retry: ReturnType<typeof setTimeout> | undefined;
    let attempt = 0;
    /*
     * Tried again while the Anonymous Shared Runtime cannot be reached — a reup
     * rolling it, a refused preflight, a network change — rather than a
     * dead chat that said "Failed to fetch" until the page was reloaded
     * (14 November 2026). The sentence says what failed and when it is
     * tried again; a refusal in the runtime's own sentence is said once.
     */
    const ask = () => {
      ensureVisitorAgent(visitors, visitorAgentId)
        .then(() => {
          if (current) {
            setVisitorAgent({ ready: true });
          }
        })
        .catch((error: unknown) => {
          if (!current) {
            return;
          }
          const said = error instanceof Error ? error.message : String(error);
          if (!(error instanceof VisitorRuntimeUnreachable)) {
            setVisitorAgent({ error: said });
            return;
          }
          attempt += 1;
          const seconds = visitorRetrySeconds(attempt);
          setVisitorAgent({
            error: `${said} Trying again in ${seconds} s.`,
          });
          retry = setTimeout(ask, seconds * 1000);
        });
    };
    ask();
    return () => {
      current = false;
      if (retry) {
        clearTimeout(retry);
      }
    };
    // By what it is, not by the host's object.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    visitors?.url,
    visitors?.app,
    visitors?.inferenceUrl,
    visitorAgentId,
    onDatalayer,
  ]);

  /*
   * The agent hook, asked for a spec.
   *
   * `autoStart` only while Datalayer is the target: mounting this bridge must
   * not allocate a cloud runtime for somebody working in their browser, and a
   * runtime allocated by accident is one somebody pays for.
   */
  /*
   * The spec, restated as the config the agent is created from.
   *
   * `agentSpecId` as a hook option says which runtime to allocate. Creating
   * the agent on it reads `agentConfig`, and that is a different object —
   * which this passed nothing for, so the create refused with "Agent model is
   * required. Provide config.model from the selected spec/config." The
   * failure surfaced as `connected-dead` because nothing else about it
   * reached the page.
   *
   * The Notebook Agent example does not hit this: it builds a config with the
   * spec id in it and hands that over. Same thing, said in the place the
   * creation actually looks.
   */
  // An agent names its own agent and transport; a bare spec, the spec's.
  const agentName =
    typeof createPayload?.name === 'string' ? createPayload.name : agentSpecId;
  /*
   * AG-UI unless the agent names another: the workspace's chat speaks
   * AG-UI to an agent on a server (`/api/v1/ag-ui/<agent>/`). Left unsaid, a
   * bare spec's agent was created with the runtime's default, Vercel AI, and
   * every message the workspace sent it on Datalayer was a 404 (2026-10-12).
   */
  const protocol: 'ag-ui' | 'vercel-ai' =
    createPayload?.transport === 'vercel-ai' ? 'vercel-ai' : 'ag-ui';
  const agentConfig = useMemo(
    () => ({
      name: agentName,
      protocol,
      agentSpecId,
      model: AGENTSPECS[agentSpecId]?.model,
      description: AGENTSPECS[agentSpecId]?.description,
      // An agent's spec, when the workspace runs one.
      ...(createPayload ? { createPayload } : {}),
    }),
    [agentSpecId, agentName, protocol, createPayload],
  );

  /*
   * The agent the runtime is launched for: its Agentspec
   * and where it runs, read from the payload its agent is created with — the
   * Studio's Preview, the hosted page signed in. Sent with the launch, so the
   * runtime is given the secrets its connections declare before its agent is
   * made; without it, a connection needing a secret is refused on the
   * runtime. A bare spec launches none.
   */
  const agentLaunch = useMemo(
    () => agentLaunchOf(createPayload),
    [createPayload],
  );

  const { runtime, status, error } = useAgentRuntimes({
    agentSpecId,
    agentConfig,
    ...(agentLaunch ? { agentLaunch } : {}),
    variant: 'cloud-pydanticai',
    autoStart: onDatalayer && !already,
    autoCreateAgent: onDatalayer && !already,
  });

  useEffect(() => {
    if (!service || !onDatalayer) {
      return;
    }
    if (visitors) {
      if (visitorAgent.error) {
        service.setState('error', visitorAgent.error);
        return;
      }
      if (!visitorAgent.ready) {
        service.setState('starting');
        return;
      }
    }
    if (already) {
      // The runtime's Jupyter, when the host gave it — a terminal session
      // handed over by `/browser` does: the notebook opens on it, as the
      // terminal's `/notebook` does. Without it the agent is already on its
      // runtime and the chat is all the page talks to.
      const jupyter = visitors ? undefined : kept?.jupyter;
      service.report({
        variant: 'datalayer',
        sandbox_running: Boolean(jupyter),
        ...(jupyter
          ? { jupyter_url: jupyter.url, jupyter_token: jupyter.token }
          : {}),
        agent_base_url: already,
      });
      return;
    }
    if (error) {
      // The reason travels with the state. "connected-dead" and a column of
      // "unknown" is what a reader saw before, which names the symptom and
      // hides the cause.
      // `error` is already a message from the hook; `String()` on it would
      // only matter if it were not, and would print `[object Object]` if so.
      service.setState('error', error);
      return;
    }
    if (!runtime?.jupyterBaseUrl) {
      // Still allocating. Said as a lifecycle state rather than a status, so
      // the surfaces show "starting" instead of claiming there is nothing.
      service.setState(status === 'error' ? 'error' : 'starting');
      return;
    }
    service.report({
      variant: 'datalayer',
      // The *sandbox*, not the agent. `runtime.isReady` answers "is the agent
      // registered and reachable", which is a separate and later event than
      // "does this runtime serve kernels". Gating the sandbox on it left the
      // workspace showing a live r1 server URL with no notebook and no chat
      // behind it, and a kernel indicator reporting `connected-dead` for a
      // pod that was up: the ingress was usable the whole time, nothing had
      // been told it was.
      sandbox_running: Boolean(runtime.serviceManager),
      jupyter_url: runtime.jupyterBaseUrl,
      // The ingress token travels with the manager the platform built, not
      // on the connection itself.
      jupyter_token: runtime.serviceManager?.serverSettings?.token,
      kernel_id: runtime.kernelId,
      // Where the agent actually is. Without this the chat would address the
      // host's server for an agent that is not on it.
      agent_base_url: runtime.agentBaseUrl,
    });
  }, [
    service,
    onDatalayer,
    runtime,
    status,
    error,
    already,
    kept,
    visitors,
    visitorAgent,
  ]);

  return null;
}

export default DatalayerAgentBridge;
