/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * One sandbox, four places it can run.
 *
 * `browser` is Pyodide in the page. The other three are server-backed and
 * differ in what the server is asked to run: a Jupyter server beside you, an
 * anonymous one anybody can reach, or a Datalayer runtime. A workspace should
 * not care which; the notebook binds to whatever kernel is there, and the
 * switch is one control.
 *
 * Local and `datalayer` bring an agent with them. Browser and anonymous
 * Jupyter are sandbox-only, which is why `hasAgent` is part of the target's
 * description rather than something each caller works out.
 *
 * The composite owns both implementations and delegates to the active one, so
 * switching is a real swap rather than a flag: the old backing is disconnected
 * before the new one starts, and every signal a view reads follows across.
 *
 * @module agents/plugins/agents/switchable
 */

import {
  computed,
  signal,
  type ReadonlySignal,
  type Signal,
} from '@datalayer/reactor';
import type { Kernel } from '@jupyterlab/services';
import { insideJupyterLab } from './host';
import type { SandboxSnapshot } from '../../core';
import {
  browserSource,
  createBrowserSandboxService,
  type ServiceManagerSource,
} from './browserService';
import {
  createServerSandboxService,
  serverTokenOf,
  type SandboxExecution,
  type SandboxService,
  type SandboxStatusPayload,
  type ServerToken,
} from './service';
import { runtimeAuthHeaders } from '../../../hooks/ownRoutes';

/** Where the sandbox runs. */
export type SandboxTarget = 'browser' | 'local' | 'jupyter' | 'datalayer';

/**
 * The anonymous Jupyter server the `jupyter` target uses.
 *
 * The same one the jupyter-react examples point at: a real server, reachable
 * without an account, so a workspace can execute code with nothing installed
 * and nobody signed in.
 */
export const ANONYMOUS_JUPYTER_URL =
  'https://core1.datalayer.run/api/jupyter-server';
export const ANONYMOUS_JUPYTER_TOKEN =
  '60c1661cc408f978c309d04157af55c9588ff9557c9380e4fb50785750703da6';

/** What a target is, and what it can do. */
export type SandboxTargetSpec = {
  label: string;
  hint: string;
  /**
   * Whether an agent runs alongside the sandbox.
   *
   * True in the browser as well now, though not the same kind: there the loop
   * turns in the page rather than on a server. {@link targetRunsAgentInPage}
   * is the question a chat asks to know which of the two it is talking to.
   */
  hasAgent: boolean;
  /** Why there is nothing to chat with. Empty when there is. */
  noAgentReason: string;
  /** What the server is asked to run. Absent for the in-page target. */
  configure?: { variant: string; jupyter_url?: string; jupyter_token?: string };
};

/** The four, in the order the control shows them: nearest first. */
export const SANDBOX_TARGETS: readonly SandboxTarget[] = [
  'browser',
  'local',
  'jupyter',
  'datalayer',
];

/**
 * Why a target is shown but not offered here — said on it — or nothing when
 * it is offered.
 *
 * A host that fixed the target (`fixed`) offers that one and no other: a
 * session the terminal handed over runs where it was started — on a Datalayer
 * runtime, or on this machine — and the page cannot move it. The others stay
 * in the switch, held, saying so.
 *
 * *Local* is a local agent with the Jupyter server it starts beside itself,
 * and a web page has no machine of the reader's to start them on. Decided
 * 2026-10-10 (Eric): not offered on the web for now, and left in the switch,
 * held, so that a reader sees what exists and why it is not here. Inside
 * JupyterLab it is offered as before — the same line the code-sandbox picker
 * draws for a Jupyter Server's kernels (`codeSandboxProviders`).
 */
export function heldTargetReason(
  target: SandboxTarget,
  serverUrl: string,
  fixed?: SandboxTarget,
): string | undefined {
  if (fixed && target !== fixed) {
    return `This session runs on ${TARGET_SPECS[fixed].label}: it cannot be moved from here.`;
  }
  // A host that names its own agent-runtimes server — `app.mount`, `agent specs
  // run --web` — is not asking for the reader's machine:
  // Local is that server, and it is offered. Held, every message of a page
  // served by its own server went to the Anonymous Shared Runtime instead
  // (seen 2026-10-10 on 1.3.96).
  if (target === 'local' && !serverUrl && !insideJupyterLab()) {
    return 'Not offered on the web for now: a local agent and the Jupyter server it starts run beside JupyterLab, not in a page.';
  }
  return undefined;
}

export const TARGET_SPECS: Record<SandboxTarget, SandboxTargetSpec> = {
  browser: {
    label: 'Browser',
    hint: 'Python in this page (Pyodide), with the agent loop running here too. Only the model is asked over the network.',
    // The agent runs here now, with the Vercel AI SDK. "No server" stopped
    // meaning "no agent" when the loop learned to turn in the page — and the
    // location decides the harness, whatever a spec's own `harness` asks for,
    // because a page cannot turn a pydantic-ai loop at all.
    hasAgent: true,
    noAgentReason: '',
  },
  local: {
    label: 'Local',
    hint: 'A local agent, with the Jupyter server it starts beside itself.',
    hasAgent: true,
    noAgentReason: '',
    /*
     * `jupyter-server` with the URL explicitly cleared.
     *
     * The variant names *where the sandbox is relative to the agent*, not
     * which server it is: colocated, so the agent starts one and the UI drives
     * that. Sending no URL is not the same as sending an empty one — the
     * server reads a missing URL as "keep what you have", so coming here from
     * the Jupyter target left the local agent driving the anonymous server on
     * prod1, which is the opposite of what this target means.
     */
    configure: {
      variant: 'jupyter-server',
      jupyter_url: '',
      jupyter_token: '',
    },
  },
  jupyter: {
    label: 'Jupyter',
    // Named, unlike Local and Datalayer, whose servers belong to their agent.
    hint: 'A named Jupyter server: the anonymous one on core1.datalayer.run.',
    hasAgent: false,
    noAgentReason: 'No agent on an anonymous Jupyter server',
    configure: {
      variant: 'jupyter-server',
      jupyter_url: ANONYMOUS_JUPYTER_URL,
      jupyter_token: ANONYMOUS_JUPYTER_TOKEN,
    },
  },
  datalayer: {
    label: 'Datalayer',
    hint: 'A Datalayer runtime running the agent this workspace asks for.',
    hasAgent: true,
    noAgentReason: '',
    /*
     * No `configure`, and that is the change.
     *
     * It used to tell the *host's* agent-runtimes server to put its sandbox on
     * a Datalayer runtime — a Jupyter server in the cloud with the agent still
     * running locally, which is not what the target says it is. A person
     * picked Datalayer and stayed on whatever agent the host had.
     *
     * The agent is launched from an agentspec instead, by
     * `DatalayerAgentBridge`, which reports the runtime it gets back.
     */
  },
};

/** Whether an agent runs on this target — the question the chat asks. */
export function targetHasAgent(target: SandboxTarget): boolean {
  return TARGET_SPECS[target]?.hasAgent ?? false;
}

/**
 * Whether that agent's loop turns in this page rather than on a server.
 *
 * The other half of {@link targetHasAgent}, and the one that decides which
 * protocol a chat speaks: an in-page agent is reached by calling it, not by
 * addressing it.
 */
export function targetRunsAgentInPage(target: SandboxTarget): boolean {
  return target === 'browser';
}

export type SwitchableSandboxService = SandboxService & {
  /** Where the sandbox currently runs. */
  readonly target: ReadonlySignal<SandboxTarget>;
  /** The one target offered, when the host fixed it; every other is held. */
  readonly fixedTarget?: SandboxTarget;
  /** Move it. Disconnects the old backing before starting the new one. */
  setTarget: (target: SandboxTarget) => Promise<void>;
  /** The in-browser services, when the browser is the active target. */
  getServiceManager: () => unknown | null;
  /** The in-browser kernel's connection, when the browser is the active target. */
  getKernelConnection: () => Kernel.IKernelConnection | null;
};

export type SwitchableConfig = {
  serverUrl: string;
  /** The token that server takes, when it asks for one (`ServerToken`). */
  serverToken?: ServerToken;
  initialTarget?: SandboxTarget;
  /**
   * Whether the initial target is the only one: the host decided where the
   * agent runs, and the reader cannot move it (`heldTargetReason`).
   */
  targetFixed?: boolean;
  /**
   * Agent to create when Local is selected.
   *
   * A local agent owns its Jupyter sandbox. Supplying this payload makes the
   * Local transition create/reuse that agent instead of starting the server's
   * unrelated global sandbox.
   */
  localAgent?: { createPayload: Record<string, unknown> };
  /**
   * The capacity plugins' account of the agent, read at switch time.
   *
   * A lazy getter rather than a value: blueprints are contributions, and the
   * plugin that contributes one may register after this service is built.
   * When it returns a payload it wins over `localAgent` — a mounted capacity
   * plugin is the more specific statement about what this workspace runs.
   */
  blueprint?: () => Record<string, unknown> | undefined;
  /**
   * Where the in-page kernel comes from.
   *
   * Defaults to JupyterLite. A JupyterLab host supplies the agent's own
   * services instead, so the agent runs in the kernel the user is already
   * looking at rather than a second one beside it.
   */
  kernelSource?: ServiceManagerSource;
};

export function createSwitchableSandboxService({
  serverUrl,
  serverToken,
  initialTarget = 'local',
  targetFixed = false,
  kernelSource,
  localAgent,
  blueprint,
}: SwitchableConfig): SwitchableSandboxService {
  const target: Signal<SandboxTarget> = signal(initialTarget);
  const fixedTarget = targetFixed ? initialTarget : undefined;

  // Both implementations exist from the start, but neither connects until it is
  // the active one — a Pyodide kernel that nobody asked for is megabytes of
  // download, and a WebSocket to a server nobody chose is noise in the logs.
  const server = createServerSandboxService(serverUrl, serverToken);
  const authHeaders = () => runtimeAuthHeaders(serverTokenOf(serverToken));
  const browser = createBrowserSandboxService(kernelSource ?? browserSource());

  const active = computed<SandboxService>(() =>
    target.value === 'browser' ? browser : (server as SandboxService),
  );

  let disconnect: (() => void) | null = null;
  let agentId: string | undefined;

  const snapshot = computed<SandboxSnapshot>(() => active.value.snapshot.value);
  const status = computed<SandboxStatusPayload | null>(
    () => active.value.status.value,
  );
  const ready = computed(() => active.value.ready.value);
  const lastExecution = computed<SandboxExecution | null>(
    () => active.value.lastExecution.value,
  );

  /**
   * Ask the server to run what this target means, and wait for it to say yes.
   *
   * Awaited and checked rather than fired and forgotten: a switch that quietly
   * failed left the control showing the new target while the old sandbox kept
   * running, which is the worst of both — the header lies and nothing moved.
   * The error travels back to the caller so the control can stay where it was.
   */
  async function applyVariant(next: SandboxTarget): Promise<void> {
    /*
     * Local needs both: an agent, and a sandbox told where to be.
     *
     * It used to return here, having started the agent — and never sent the
     * `configure` below. The sandbox therefore kept whatever it was last set
     * to, so arriving from the Jupyter target left the local agent executing
     * on the anonymous server at prod1: `!hostname` in a cell answered with
     * a pod name from the cloud.
     *
     * Starting the agent is a precondition for the switch, not the whole of
     * it. The configure that follows is what makes the sandbox colocated.
     */
    if (next === 'local') {
      // The blueprint — a capacity plugin's contribution — wins over the
      // host's own `localAgent`: mounting the capacity is the more specific
      // statement about what this workspace runs.
      const createPayload = blueprint?.() ?? localAgent?.createPayload;
      if (createPayload) {
        await ensureLocalAgent(createPayload);
      }
    }
    const configure = TARGET_SPECS[next]?.configure;
    if (!configure) {
      return;
    }
    const label = TARGET_SPECS[next].label;
    let response: Response;
    try {
      response = await fetch(
        `${serverUrl}/api/v1/runtime-agents/sandbox/configure`,
        {
          method: 'POST',
          headers: { 'content-type': 'application/json', ...authHeaders() },
          body: JSON.stringify(configure),
        },
      );
    } catch (reason) {
      // `fetch` rejects rather than answering when nothing is listening, and
      // the browser's message for that is "Failed to fetch" — which names
      // neither the address nor the thing that should be at it. Every target
      // but Browser needs an agent-runtimes server, and the commonest reason
      // a switch does nothing is that nobody started one.
      throw new Error(
        `${label} needs an agent-runtimes server at ${serverUrl}, and nothing answered there. ` +
          `Start one and try again. (${
            reason instanceof Error ? reason.message : String(reason)
          })`,
        { cause: reason },
      );
    }
    if (!response.ok) {
      throw new Error(
        `The server could not switch to ${label} (${response.status} ${response.statusText}). ` +
          (await detail(response)),
      );
    }

    // Configure only changes what will be created on the next use. Starting it
    // here makes the segmented control an operation rather than a preference:
    // when the promise resolves, the selected sandbox has actually launched.
    const restart = await fetch(
      `${serverUrl}/api/v1/runtime-agents/sandbox/restart`,
      {
        method: 'POST',
        headers: authHeaders(),
      },
    );
    if (!restart.ok) {
      throw new Error(
        `The server could not start ${label} (${restart.status} ${restart.statusText}). ` +
          (await detail(restart)),
      );
    }
  }

  /** The agent backing Local, on this workspace's server. */
  function ensureLocalAgent(
    createPayload: Record<string, unknown>,
  ): Promise<void> {
    return ensureServerAgent(
      serverUrl,
      agentId,
      createPayload,
      serverTokenOf(serverToken),
    );
  }

  function connectActive(): void {
    disconnect?.();
    /*
     * Datalayer connects nothing here, and that is the whole of the fix.
     *
     * Every other server target is the host's own sandbox, and `connect`
     * subscribes to that server's status stream. Datalayer is not: the agent
     * runs on a runtime allocated from an agentspec, and `DatalayerAgentBridge`
     * reports it through `report()`.
     *
     * Subscribing anyway meant the host's stream kept answering — with the
     * variant it was last configured for, which is `jupyter-server` — and
     * overwrote the bridge's report on its next poll. Picking Datalayer moved
     * the target and left the workspace describing a Jupyter server, which is
     * exactly what it looked like: a switch that did not take.
     */
    if (target.peek() === 'datalayer') {
      disconnect = null;
      // Said out loud, so the surfaces show "starting" rather than claiming
      // there is nothing here while the runtime is allocated.
      server.setState('starting');
      return;
    }
    disconnect = active.peek().connect(agentId);
  }

  return {
    get kind() {
      return target.peek() === 'browser'
        ? ('browser' as const)
        : ('server' as const);
    },
    target,
    fixedTarget,
    snapshot,
    status,
    ready,
    lastExecution,
    serverUrl,
    getServiceManager: () =>
      target.peek() === 'browser' ? browser.getServiceManager() : null,
    getKernelConnection: () =>
      target.peek() === 'browser' ? browser.getKernelConnection() : null,
    report(next) {
      active.peek().report(next);
    },
    setState(state, reason) {
      // With its reason: the chat says why there is nothing to talk to.
      active.peek().setState(state, reason);
    },
    execute(code) {
      return active.peek().execute(code);
    },
    connect(id?: string) {
      agentId = id;
      /*
       * Starting on Local is a switch nobody made, and the agent still has to
       * exist. A workspace that opens there with something to create it from
       * — a capacity plugin's blueprint, or the host's own payload — used to
       * connect straight to an agent nobody had created: the header said
       * "running", and the first message came back 404. So the agent is
       * ensured first, the way a switch to Local ensures it, and connected
       * once it is there. Only the agent, not the sandbox reconfiguration a
       * switch also does: at start there is no previous target to move away
       * from, and restarting an existing agent's sandbox on every open would
       * cost a reader the kernel they had.
       */
      const createPayload =
        target.peek() === 'local' && id
          ? (blueprint?.() ?? localAgent?.createPayload)
          : undefined;
      if (!createPayload) {
        connectActive();
        return () => {
          disconnect?.();
          disconnect = null;
        };
      }
      let cancelled = false;
      server.setState('starting');
      void ensureLocalAgent(createPayload).then(
        () => {
          if (!cancelled) {
            connectActive();
          }
        },
        (error: unknown) => {
          // No control to hand this back to at start: the sandbox says so
          // instead, and the console has the reason.
          if (!cancelled) {
            server.setState('error');
            console.error('[agent] Local agent could not be started:', error);
          }
        },
      );
      return () => {
        cancelled = true;
        disconnect?.();
        disconnect = null;
      };
    },
    async setTarget(next: SandboxTarget) {
      const previous = target.peek();
      if (next === previous) {
        return;
      }
      // Held here: refused whoever asks, not only by the switch's button.
      const held = heldTargetReason(next, serverUrl, fixedTarget);
      if (held) {
        throw new Error(held);
      }
      // Disconnect first: two live sandboxes would race to report status, and
      // the reader would watch the header flicker between them.
      disconnect?.();
      disconnect = null;

      try {
        await applyVariant(next);
      } catch (error) {
        // Put the old one back rather than leaving the workspace with nothing:
        // a failed switch should cost the person the switch, not the sandbox
        // they already had.
        connectActive();
        throw error;
      }
      target.value = next;
      // Connect the new backing, so choosing a target *starts* it rather than
      // arming it for whenever something happens to ask.
      connectActive();
    },
  };
}

/**
 * Create the agent whose per-agent Jupyter sandbox backs Local, on the
 * agent-runtimes server at `serverUrl`, unless it is there already — then
 * only its sandbox is asked for. Exported for a host that addresses the
 * agent without a workspace: the embed's floating modes (`EmbeddedAgent`).
 */
export async function ensureServerAgent(
  serverUrl: string,
  agentId: string | undefined,
  createPayload: Record<string, unknown>,
  token?: string,
): Promise<void> {
  const id = agentId?.trim();
  if (!id) {
    throw new Error('Local needs an agent id before its runtime can start.');
  }

  let existing: Response;
  try {
    existing = await fetch(
      `${serverUrl}/api/v1/runtime-agents/${encodeURIComponent(id)}`,
      { headers: runtimeAuthHeaders(token) },
    );
  } catch (reason) {
    throw new Error(
      `Local needs an agent-runtimes server at ${serverUrl}, and nothing answered there. ` +
        `Start one and try again. (${
          reason instanceof Error ? reason.message : String(reason)
        })`,
      { cause: reason },
    );
  }
  if (existing.ok) {
    // The agent is there, which does not mean its sandbox is. Reconfiguring
    // or restarting the manager stops the per-agent sandboxes, because they
    // were built under the previous settings — so coming back to Local after
    // a spell on Jupyter finds the agent alive and nothing behind it. Asking
    // for the sandbox is idempotent, so it costs a round trip and nothing
    // else when one is already running.
    await ensureServerSandbox(serverUrl, id, token);
    return;
  }
  if (existing.status !== 404) {
    throw new Error(
      `The server could not inspect local agent ${id} (${existing.status} ${existing.statusText}). ` +
        (await detail(existing)),
    );
  }

  const created = await fetch(`${serverUrl}/api/v1/runtime-agents`, {
    method: 'POST',
    headers: {
      'content-type': 'application/json',
      ...runtimeAuthHeaders(token),
    },
    body: JSON.stringify({
      // Defaults first, so a blueprint that names its own transport or
      // sandbox variant — the sandbox capacity plugins do — wins over
      // them; the name last, because Local's agent id is not negotiable.
      transport: 'ag-ui',
      sandbox_variant: 'jupyter-server',
      ...createPayload,
      name: id,
    }),
  });
  if (!created.ok && created.status !== 409) {
    throw new Error(
      `The server could not launch local agent ${id} (${created.status} ${created.statusText}). ` +
        (await detail(created)),
    );
  }
  // A 409 means somebody else created it between the two calls above, and
  // that agent is as unlikely to have a sandbox as one found by the GET.
  if (created.status === 409) {
    await ensureServerSandbox(serverUrl, id, token);
  }
}

/**
 * Make sure the agent has somewhere to run.
 *
 * Creating an agent starts its sandbox, so this is only ever needed for one
 * that already existed. Selecting a target is an operation, not a
 * preference: when the promise resolves the sandbox is meant to be up, and
 * without this the kernel indicator sits empty and the notebook binds to
 * nothing.
 */
async function ensureServerSandbox(
  serverUrl: string,
  id: string,
  token?: string,
): Promise<void> {
  const response = await fetch(
    `${serverUrl}/api/v1/runtime-agents/${encodeURIComponent(id)}/sandbox/ensure`,
    { method: 'POST', headers: runtimeAuthHeaders(token) },
  );
  if (!response.ok) {
    throw new Error(
      `The server could not start a sandbox for local agent ${id} ` +
        `(${response.status} ${response.statusText}). ` +
        (await detail(response)),
    );
  }
}

/**
 * What the server said went wrong, when it said anything.
 *
 * FastAPI puts the reason in `detail`, and a status code on its own sends a
 * reader to the network tab for something the response already contained.
 */
async function detail(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown };
    return typeof body.detail === 'string' ? body.detail : '';
  } catch {
    return '';
  }
}
