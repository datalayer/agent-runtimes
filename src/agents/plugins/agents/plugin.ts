/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The Agents plugin: where the agent runs, and the sandbox that comes with it.
 *
 * Picking a target decides where *code* runs and where the *agent* runs — in this page with the Vercel AI SDK, or
 * on a server with pydantic-ai — because the location is what a harness can
 * be, whatever a spec asks for. One control, one answer.
 *
 * It owns the sandbox and publishes it as a service; the notebook and document
 * plugins depend on this plugin rather than on a connection of their own.
 *
 * Which agentspec the session runs is a different question, and belongs to
 * `@datalayer/agent-plugin-agentspecs`.
 *
 * @module agents/plugins/agents/plugin
 */

import type { DatalayerVisitors } from '../../agents/visitorToken';
import { ServerIcon } from '@primer/octicons-react';
import { contribution, definePlugin } from '@datalayer/reactor';
import type { ReactorSlotComponent } from '@datalayer/reactor/react';
import {
  AgentBlueprint,
  AgentGate,
  AgentCommand,
  AgentSlots,
  AgentViewType,
} from '../../core';
import { SandboxStatusBridge } from './SandboxStatusBridge';
import { DatalayerAgentMount } from './DatalayerAgentMount';
import type { ServiceManagerSource } from './browserService';
import type { ServerToken } from './service';
import { AgentSummaryPanel } from './AgentSummaryPanel';
import {
  AnonymousKeyBadge,
  AnonymousKeyHeaderBadge,
} from './AnonymousKeyBadge';
import { SandboxSelector } from './SandboxSelector';
import { TeamMemberPicker } from './TeamMemberPicker';
import { createTeamSelection, type TeamSelection } from './team';
import {
  createSwitchableSandboxService,
  heldTargetReason,
  isEnabledTarget,
  JUPYTER_DISABLED_REASON,
  type SandboxTarget,
  type SwitchableSandboxService,
  TARGET_SPECS,
  targetHasAgent,
} from './switchable';

/**
 * The tutor.
 *
 * The front door of the notebook team, and the agent a person landing on a
 * Datalayer runtime should meet first. A host that wants another names it in
 * this plugin's config. Here, beside the plugin rather than in the bridge, so
 * that a host describing the agent its workspace runs on Datalayer can name
 * it without loading the bridge's runtime stack.
 */
export const DEFAULT_DATALAYER_AGENTSPEC = 'jupyter-tutor';

import { AGENTS_PLUGIN_NAME } from './pluginName';

export { AGENTS_PLUGIN_NAME };

export type AgentsConfig = {
  /** Server the server-backed targets are reached through. */
  serverUrl: string;
  /**
   * The token that server takes, when it asks for one: sent with what the
   * workspace asks of it (`Authorization: Bearer`, the `token` query of its
   * websocket). A server on this machine asks for one as any other does
   * (its owner's Datalayer token, or the token it printed at its start). A
   * Datalayer runtime is not this server: it is spoken to with the person's
   * own token.
   */
  serverToken?: ServerToken;
  /**
   * Where the sandbox starts.
   *
   * `browser` runs Python in the page through a Pyodide kernel; `local` and
   * `cloud` are server-backed and differ in the variant the server runs. A
   * reader can move it afterwards from the header — the same interface, three
   * things behind it, which is the test of whether it is an interface at all.
   */
  target?: SandboxTarget;
  /** Agent creation payload used by the Local target. */
  localAgent?: { createPayload: Record<string, unknown> };
  /**
   * Whether the workspace header carries the agent summary badge.
   *
   * True by default: the badge is how the workspace says what it is talking
   * to. False for a host whose page already introduces the agent — a landing
   * page names it in the copy around the embed, and a second summary inside
   * is the introduction made twice.
   */
  showAgentSummary?: boolean;
  /**
   * Where the in-page kernel comes from, when the host has one of its own.
   *
   * JupyterLab supplies `suppliedSource(agent.serviceManager)`, so the agent runs
   * in the kernel the user is already looking at.
   */
  kernelSource?: ServiceManagerSource;
  /**
   * Whether a reader may choose where the agent runs.
   *
   * True by default: the control in the header is the thing that makes
   * "browser, local or cloud" a choice rather than a build-time decision.
   *
   * A host that has already decided passes `false`, and then only the browser
   * is offered — no control, and the target pinned to the one location that
   * needs nothing behind it. That is what a public page wants: a visitor with
   * no account cannot reach a local server or a Datalayer runtime, so offering
   * them is offering three doors of which two are locked.
   */
  showAgentVariants?: boolean;
  /**
   * The team this workspace works with, by id.
   *
   * A team is a group of agents with one front door — `jupyter` is a
   * tutor and a compactor behind a supervising tutor. Given one, the header
   * gains a control for choosing which member the next prompt reaches, and the
   * teamspec decides what each of them is told about the conversation.
   */
  teamId?: string;
  /**
   * What a visitor's key for an in-page agent is for (`visitorForOf`):
   * `team:<id>`, `scene:<id>`, an agent (an example's id, `at:<slug>`,
   * `library:<uid>`) or `battle:<id>`. ai-inference serves the key the models
   * of what it names and mints none for nothing. Unsaid, the team's.
   */
  visitorFor?: string;
  /**
   * Whether the header offers the team's member picker.
   *
   * True by default: with a team there is a choice to make, and the picker is
   * what makes it. A host that draws the choice itself — a presence strip
   * whose avatars address a member, say — passes `false`, and the choice
   * stays available from the composer's agents menu regardless.
   */
  showTeamPicker?: boolean;
  /**
   * The agentspec the Datalayer target runs.
   *
   * That target allocates a runtime and creates an agent on it from this spec.
   * The other targets take their agent from wherever they already run one.
   */
  datalayerAgentSpecId?: string;
  /**
   * What the agent created on that runtime is created with besides its spec:
   * an agent's `agentspec`, so that the runtime runs the agent and
   * decides its tool calls by its rules.
   */
  datalayerCreatePayload?: Record<string, unknown>;
  /**
   * A conversation without an account: the agent's base agent
   * is already on the agent's own runtime, so nothing is allocated or created,
   * and the chat speaks to it with a visitor's token for the agent.
   */
  datalayerVisitors?: DatalayerVisitors;
  /**
   * An agent already on a runtime of its own, so nothing is allocated or
   * created: an always-on agent there, its agent made from the
   * deployment record when the runtime started, which the chat speaks to
   * with the person's own token; or the runtime a terminal session runs on,
   * handed over by `/browser`, reached through the terminal's relay, which
   * adds the token itself. `url` is the runtime's agent-runtimes address.
   *
   * `jupyter` is the runtime's Jupyter server, when the page opens notebooks
   * on it: its base URL (the ingress) and its own token. Given, the sandbox
   * is reported running there; absent, the chat is all the page talks to.
   * `name` is the runtime's.
   */
  datalayerOnRuntime?: {
    url: string;
    name?: string;
    jupyter?: { url: string; token: string };
  };
  /**
   * An embed token for the agent: what an embedded
   * agent's chat speaks to its session with, for a visitor the platform
   * does not know — it runs a session of the agent's deployment, and
   * reaches nothing else.
   */
  embedToken?: string;
  /**
   * The target is the host's decision, not the reader's: started there even
   * with the control hidden, and, with the control shown, every other target
   * held in it with the reason (`heldTargetReason`). For an agent that
   * runs where it is deployed, and for a session handed over from the
   * terminal, which runs where it was started; a workspace leaves it unset.
   */
  targetFixed?: boolean;
};

export type AgentsOutput = {
  sandbox: SwitchableSandboxService;
  /**
   * Who the next prompt goes to, when this workspace runs a team.
   *
   * Absent for the ordinary case of one agent: a workspace with nothing to
   * choose between should not have to carry a selection, and a picker with one
   * option is furniture.
   */
  team?: TeamSelection;
  /** Rendered by `ReactorSlot`; see `ReactorReactOutput`. */
  components: ReactorSlotComponent[];
};

/** The target asked for, or the page itself when this page holds it. */
const offeredTarget = (
  target: SandboxTarget,
  serverUrl: string,
): SandboxTarget => {
  // A disabled target is not moved to the page for the host: it is refused.
  if (!isEnabledTarget(target)) {
    throw new Error(JUPYTER_DISABLED_REASON);
  }
  return heldTargetReason(target, serverUrl) ? 'browser' : target;
};

export const AgentsPlugin = definePlugin<AgentsConfig, unknown, AgentsOutput>({
  name: AGENTS_PLUGIN_NAME,
  displayName: 'Agents',
  description:
    'Where the agent and its code run: this page, a local server, or a Datalayer runtime.',
  octicon: 'container',
  emoji: '\u{1F4E6}',
  config: { serverUrl: '', target: 'local' },
  // The capacity plugins' opening: what the Local agent is created from.
  contributionPoints: [AgentBlueprint],
  // This plugin owns a sandbox — a kernel, a WebSocket, an execution history.
  // Rebuilding it on enable would hand every view a fresh service while the
  // old one kept the connection: toggling the checkbox would silently detach
  // the notebook from the kernel it is showing.
  preserveOutput: true,
  build({ config, reactor }) {
    // Read once: it decides both what is offered and where the sandbox starts,
    // and those two must not be able to disagree.
    const showVariants = config.showAgentVariants ?? true;
    // Undefined for a workspace with no team, or a team id that names nothing:
    // a picker is worth having only when there is a choice to make.
    const team = config.teamId ? createTeamSelection(config.teamId) : undefined;
    return {
      team,
      sandbox: createSwitchableSandboxService({
        serverUrl: config.serverUrl,
        serverToken: config.serverToken,
        // Pinned when there is no choice to make: a host that hid the control
        // must not be started on a target the reader cannot move off — unless
        // the host fixed the target itself, as an agent deployed on
        // Datalayer is (AgentRenderer): there is nothing for the reader to move.
        //
        // And never on a target this page holds: *Local*, the default, is
        // held on the web (`heldTargetReason`), so a page starts in itself.
        // A host that names no target gets the service's own default, Local —
        // read here, so that it is held on the web like any other.
        initialTarget: offeredTarget(
          (showVariants || config.targetFixed ? config.target : 'browser') ??
            'local',
          config.serverUrl,
        ),
        targetFixed: config.targetFixed,
        kernelSource: config.kernelSource,
        localAgent: config.localAgent,
        // The capacity plugins' say, read at switch time — lazily, because a
        // blueprint is a contribution and its plugin may register after this
        // build runs.
        blueprint: () => {
          const entry = reactor.getContributions(AgentBlueprint)[0]?.value;
          if (!entry) {
            return undefined;
          }
          return {
            ...(entry.specId ? { agent_spec_id: entry.specId } : null),
            ...entry.createPayload,
          };
        },
      }),
      // In a slot rather than inside the sandbox view: the sandbox does not
      // stop existing when someone switches to the chat tab, and neither
      // should the connection that tracks it.
      components: [
        {
          slot: AgentSlots.status,
          id: 'sandbox-status',
          Component: SandboxStatusBridge as never,
        },
        {
          // Renders nothing; it launches the Datalayer target's agent and
          // reports the runtime. In the status slot because that is where the
          // things that keep the workspace informed live. It reads the spec
          // from this plugin's config itself, so no closure is needed here,
          // and it is loaded lazily so the runtime stack it needs stays out
          // of every host's module graph.
          slot: AgentSlots.status,
          id: 'datalayer-agent',
          Component: DatalayerAgentMount as never,
        },
        // In the header, where the reader can see where their code is running
        // and move it. Left out entirely rather than disabled when the host
        // gave no choice: a control with one option is furniture.
        // Beside the sandbox control: one says where the agent runs, the
        // other which agent it is, and a person reads them together. The
        // footer under the prompt offers the same choice for a workspace
        // mounted without a header.
        ...(team && config.showTeamPicker !== false
          ? [
              {
                slot: AgentSlots.header,
                id: 'team-member-picker',
                Component: TeamMemberPicker as never,
              },
            ]
          : []),
        ...(showVariants
          ? [
              {
                slot: AgentSlots.header,
                id: 'sandbox-selector',
                Component: SandboxSelector as never,
              },
            ]
          : []),
        // What the workspace is talking to. Contributed here rather than drawn
        // by whichever page embeds the workspace: the agent is chosen inside
        // it, by this plugin, so this plugin is the only thing that can
        // describe it without going stale. Left out entirely when the host
        // has said no — an unmounted component costs nothing.
        ...(config.showAgentSummary === false
          ? []
          : [
              {
                slot: AgentSlots.header,
                id: 'agent-summary',
                Component: AgentSummaryPanel as never,
              },
            ]),
        // How long a visitor with no account has left. In both headers,
        // because a host shows at most one of them and the clock must survive
        // either choice. The badge renders
        // nothing without an anonymous key, so the workspace that shows both
        // rows costs a duplicate only in the one anonymous case.
        {
          slot: AgentSlots.chatHeader,
          id: 'anonymous-key',
          Component: AnonymousKeyBadge as never,
        },
        {
          slot: AgentSlots.header,
          id: 'anonymous-key-header',
          // The ordered variant: in the trailing cluster, just before the
          // full-screen icon — see `AnonymousKeyHeaderBadge`.
          Component: AnonymousKeyHeaderBadge as never,
        },
      ],
    };
  },
  /**
   * Tell the chat whether there is anything to talk to.
   *
   * Through `ctx.contribute` rather than the declarative `contributes` list,
   * because the answer depends on the service this plugin *built* — the target
   * it is currently on. This is the whole of the coupling between the two
   * plugins: the chat imports no sandbox, the sandbox imports no chat, and the
   * reactor carries the one fact that has to cross.
   */
  register({ contribute, state }) {
    const sandbox = state.getOutput()?.sandbox;
    if (!sandbox) {
      return;
    }
    return contribute(
      AgentGate,
      {
        // Read from the workspace, not from the signal: this is called during
        // the chat's render, and the workspace is what React re-runs it for.
        check: workspace => {
          // No agent yet on the host's own server (being made, or refused):
          // nothing is sent before it is there.
          if (workspace.sandbox.agentAwaited) {
            return workspace.sandbox.agentAwaited;
          }
          const target =
            (workspace.sandbox.target as SandboxTarget) ??
            sandbox.target.peek();
          return targetHasAgent(target) || TARGET_SPECS[target].noAgentReason;
        },
      },
      { id: 'sandbox-target' },
    );
  },
  contributes: [
    contribution(
      AgentViewType,
      {
        viewType: 'sandbox',
        title: 'Sandbox',
        icon: ServerIcon,
        order: 40,
        load: () => import('./SandboxView'),
      },
      { id: 'sandbox', order: 40 },
    ),
    contribution(
      AgentCommand,
      {
        name: 'sandbox',
        aliases: ['code-sandbox'],
        description: 'Show the code sandbox: variant, kernel, Jupyter server',
        group: 'Capabilities',
        run: async ({ workspace }) => {
          workspace.setActiveViewType('sandbox');
        },
      },
      { id: 'sandbox' },
    ),
  ],
});

export default AgentsPlugin;
