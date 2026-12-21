/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

import type { SkillSpec } from './skills';
import type { MCPServer, AgentMCPServerToolConfig } from './mcp';
import type {
  BackendToolSpec,
  FrontendToolSpec,
  FrontendRenderToolSpec,
} from './tools';
import type { AgentTriggerConfig } from './triggers';
import type { AgentModelConfig } from './models';
import type { AgentOutputConfig } from './outputs';
import type { AgentGuardrail } from './guardrails';
import type { AgentNotificationConfig } from './notifications';
import type { AgentCodemodeConfig, AgentAdvancedConfig } from './config';
import type { RuntimeEngine } from '../specs/runtimeEngines';

export type { RuntimeEngine } from '../specs/runtimeEngines';

/**
 * Specification for an AI agent.
 *
 * Defines the configuration for a reusable agent template that can be
 * instantiated as an Agent Runtime.
 */
/**
 * An opener offered to somebody arriving at an empty chat.
 *
 * Text and, optionally, a mark to show beside it. It was a bare string, which
 * is enough for a chip in an empty state and not enough for anywhere else a
 * suggestion is offered — a menu, a launcher, a list of what an agent is for —
 * where an unmarked row of sentences is hard to scan. Both marks are optional
 * and independent: an octicon suits chrome already drawn in line art, an emoji
 * suits a place that has colour.
 */
export interface AgentSuggestion {
  /** What is sent when the suggestion is taken. */
  text: string;
  /**
   * A few words shown as the label where the text is too long to be one — a
   * chip, a menu row. The text itself is then the tooltip.
   */
  summary?: string;
  /**
   * The heading it is offered under: the suggestions of one category
   * together, those without one first. Absent when unsaid.
   */
  category?: string;
  /** Octicon name to show beside it. */
  icon?: string;
  /** Unicode emoji to show beside it. */
  emoji?: string;
}

/**
 * Conversation checkpoint configuration.
 *
 * Snapshots of the message history the agent (or the person) can rewind to.
 * Complementary to runtime checkpoints (CRIU), which freeze the whole process.
 */
export interface AgentCheckpointsConfig {
  /** Whether checkpointing is on for this agent. */
  enabled?: boolean;
  /** When a checkpoint is taken on its own. */
  frequency?: 'every_turn' | 'every_tool' | 'manual_only';
  /** Rolling window: the oldest checkpoint goes when this is exceeded. */
  max_checkpoints?: number;
  /** Where checkpoints are kept. */
  store?: 'in_memory' | 'file';
}

/**
 * One kind of work an agent can be delegated, and what it takes and returns.
 *
 * The unit `agents.discover` matches on. It maps onto an A2A agent card's
 * `skills` entry, so a Datalayer agentspec and a third-party A2A worker are
 * discoverable through one query rather than two.
 */
export interface AgentCapability {
  /** One of the closed vocabulary in `agent_runtimes.types`. */
  id: string;
  /** Display label; the vocabulary's own description when absent. */
  name?: string;
  /** What this agent in particular does under that capability. */
  description?: string;
  /** Context reference kinds it accepts — notebook, dataset, file, sandbox. */
  inputs?: string[];
  /** Artifact types it produces — notebook, report, dataset, file. */
  outputs?: string[];
  /** Free text, for humans reading a catalogue; never matched on. */
  tags?: string[];
}

/**
 * A visual component a UI plugin renders, named as a surface names
 * it. A standard one's properties are its protocol's own; Datalayer's own
 * carry theirs as a JSON Schema, from which its properties form is drawn.
 */
export interface ComponentSpec {
  /** The name a surface gives it (e.g. 'Table'). */
  id: string;
  name: string;
  /** What it is for, in a sentence. */
  description: string;
  /** text, input, action, data, conversation, media, layout. */
  category: string;
  /** Its face on the palette. */
  emoji: string;
  /** Its version in the catalog. */
  version: string;
  /** Named and drawn as its protocol says (A2UI's basic catalog). */
  standard: boolean;
  /** Its properties as a JSON Schema: what a builder sets. */
  properties: Record<string, unknown>;
  /** What it can be bound to: what it shows, what it sends. */
  bindings?: { shows: string[]; sends: string[] };
  /** What it reports. */
  events: string[];
  /** A valid configuration of it. */
  example?: Record<string, unknown>;
}

/**
 * A UI plugin (`agentspecs/ui`, R8): one Reactor plugin of this
 * package a Maker composes an interface with, read from its registration, and
 * the UI renderers it may be exposed through. An agent's or an agent's
 * `ui` names plugins, each with its renderer.
 */
export interface UISpec {
  /** What a `ui` choice's `plugin` names (e.g. 'chat'). */
  id: string;
  version: string;
  /** What a Maker reads. */
  name: string;
  /** What it is, in a Maker's words. */
  description: string;
  /** Its face. */
  emoji: string;
  /** Its Octicon. */
  octicon?: string;
  /** The name the Reactor plugin registers under. */
  plugin: string;
  /** Its folder under `src/agents/plugins`. */
  folder: string;
  /** Where its plugin is: `import { <export> } from '<package>/<module>'`. */
  implementation: UiImplementationSpec;
  /** Registered once per agent, source or UI spec, as `<plugin>-<its id>`. */
  per?: 'agent' | 'source' | 'ui';
  /** Its Contributions, as the reactor registers them. */
  contributions: {
    /** The Slots it fills. */
    slots: string[];
    /** The Contribution Points it contributes to. */
    points: string[];
    /** The Commands it adds: Reactor Commands by id, the composer's `/` commands by name. */
    commands: string[];
  };
  /** The Contribution Points it offers. */
  contributionPoints: string[];
  /** Its settings, as the JSON Schema of an object; each default the plugin's. */
  settings: Record<string, unknown>;
  /** The UI renderers it may be exposed through, ids of `agentspecs/ui-renderers`. */
  renderers: string[];
  /**
   * Where in the chat it may go, its default first (agentspecs 0.0.197): the
   * chat's chrome — `header`, `toolbar`, `footer`, `banner` — a side panel,
   * `left` or `right`, or a `message`. None for a part of the workspace itself.
   */
  placements?: Array<
    'header' | 'toolbar' | 'footer' | 'banner' | 'left' | 'right' | 'message'
  >;
  /**
   * What it puts in the chat's title bar, and the frontend tool that sets it
   * (a UI whose first placement is `header`).
   */
  header?: UiHeaderSpec;
  /** The UI plugins it stands in for: a chat that has it leaves them out. */
  supersedes?: string[];
  /** The catalog its components are written in. */
  catalog: string;
  /** The visual components it renders. */
  components: ComponentSpec[];
}

/**
 * Where a UI spec's Reactor plugin is (agentspecs 0.1.10): the package, the
 * module and the export that are it, and its backend part, if any.
 */
export interface UiImplementationSpec {
  /** The npm package that ships the plugin: `@datalayer/agent-runtimes`. */
  package: string;
  /** The module of the package that exports it, from its root: `lib/agents/plugins/chat`. */
  module: string;
  /** The name it is exported under: `ChatPlugin`. */
  export: string;
  /**
   * What the export is: the plugin; a list of plugins, one per instance
   * (`per: source`, `per: ui`); or a factory, called with the agent
   * for a plugin `per: agent`, with its placement for one whose first
   * placement is in the chat's chrome or a side panel, with nothing otherwise.
   */
  kind: 'plugin' | 'plugins' | 'factory';
  /** Its backend (Python) Reactor plugin, when it has a server side. */
  backend?: { package: string; entryPoint: string };
}

/** What an indicator's colour says, in the theme's own tokens. */
export type UiHeaderTone =
  'neutral' | 'accent' | 'success' | 'attention' | 'danger';

/** One option of a header drop-down. */
export interface UiHeaderOptionSpec {
  /** What the page sends when it is chosen. */
  id: string;
  /** What the person reads. */
  label: string;
  /** What the agent is told while it is chosen, in place of the item's; empty for nothing. */
  says?: string;
}

/**
 * One item of a header UI: a button that says its `message` (`action`), a
 * drop-down told to the agent with every turn (`choice`), or something the
 * agent shows through the header's frontend tool (`indicator`).
 */
export interface UiHeaderItemSpec {
  /** Its name: the argument of the header's frontend tool that sets it. */
  id: string;
  kind: 'action' | 'choice' | 'indicator';
  /** Its name, as the person reads and hears it. */
  label: string;
  /** What it means: the person's tooltip, and what the model reads. */
  description: string;
  octicon?: string;
  /** An action's: what pressing it says to the agent, as the person. */
  message?: string;
  /** A choice's options, in order. */
  options?: UiHeaderOptionSpec[];
  /** A choice's option to start with; its first unsaid. */
  default?: string;
  /** A choice's: what the agent is told with every turn, `{label}` the option chosen. */
  says?: string;
  /** An indicator's: how it is drawn. */
  display?: 'label' | 'counter' | 'status' | 'meter';
  /** A meter's unit, after its value. */
  unit?: string;
  /** A meter's full value; 100 unsaid. */
  max?: number;
}

/** A header UI's declaration (`agentspecs/ui/<id>.yaml`, `header`). */
export interface UiHeaderSpec {
  /** The frontend tool its agent sets it with: `set_<the UI's id>`. */
  tool?: string;
  /** When the agent calls the tool, as the model reads it. */
  when?: string;
  /** Three items at most. */
  items: UiHeaderItemSpec[];
}

/** A runtime engine (`agentspecs/runtime-engines`): what runs and hosts an agent. */
export interface RuntimeEngineSpec {
  /** What an agent's `runtimeEngine` says (e.g. 'kagent'). */
  id: string;
  version: string;
  /** Its name, as a person reads it. */
  name: string;
  description: string;
  /** Its own documentation. */
  docsUrl: string;
  /** Its place where the engines are offered; 1 is the default. */
  position: number;
  /** The harnesses it runs, by id; null when it runs any. */
  harnesses: readonly string[] | null;
  /** Whether an agent may run on it today. */
  enabled: boolean;
}

/**
 * A UI renderer (`agentspecs/ui-renderers`, R8): how a UI plugin's
 * interface reaches a host that is not Datalayer's own page.
 */
export interface UiRendererSpec {
  /** What a plugin's `renderers` lists (e.g. 'a2ui'). */
  id: string;
  version: string;
  name: string;
  description: string;
  /** Its own documentation. */
  docsUrl: string;
  /** Whether an agent may be exposed through it today. */
  enabled: boolean;
}

/** A UI plugin an agent or an agent names, and the renderer it is exposed through, when it is. */
export interface UiChoice {
  /** A UI plugin of `agentspecs/ui`, by id. */
  plugin: string;
  /** The UI renderer of `agentspecs/ui-renderers` it is exposed through, by id. */
  renderer?: string;
  /** Where in the chat it goes, one of its spec's `placements`; its default unsaid. */
  placement?:
    'header' | 'toolbar' | 'footer' | 'banner' | 'left' | 'right' | 'message';
  /** Its visible name in a left or right panel tab; the UI spec's name unsaid. */
  tab?: string;
}

/** The layer of an agent's visit a protocol answers. */
export type ProtocolLayer =
  'transport' | 'consent' | 'identity' | 'commerce' | 'ui';

/**
 * An agent protocol Datalayer targets (`agentspecs/protocols`).
 * An agent spec's or an agent's `protocols` names the ones it speaks.
 */
export interface ProtocolSpec {
  /** What `protocols` lists (e.g. 'poppy'). */
  id: string;
  version: string;
  name: string;
  description: string;
  /** Who publishes the specification. */
  publisher: string;
  layer: ProtocolLayer;
  /** The specification. */
  specUrl: string;
  /** The version implemented. */
  specVersion: string;
  /** Implemented by agent-runtimes today, or only planned: an agent cannot ship a planned one. */
  status: 'shipped' | 'planned';
  /** What it connects an agent to. */
  connects: string;
  /** What a runtime can be in it: client, server, signer, verifier… */
  roles: string[];
  /** The packages implementing it, by language. */
  packages: { python: string[]; typescript: string[] };
  /** Its tools' action-class tables (`agentspecs/protocol-tools`). */
  protocolTools: string[];
  /** The Agentspec block it configures, if any: refused unless `protocols` lists it. */
  agentspecBlock?: 'pap' | 'pact' | 'a2a' | 'signed_fetch';
}

/** How a harness is launched and driven over ACP. */
export interface HarnessAcpSpec {
  /** The executable, as the runtime image has it. */
  command: string;
  /** Its arguments, the adapter's version pinned among them. */
  args: string[];
  protocolVersion: number;
  /** Whether it answers `session/load`. */
  loadSession: boolean;
  /** `lend`: the Shield lends MCP servers through the gateway; `own`; or `none`. */
  mcp: 'lend' | 'own' | 'none';
  /** The session modes it advertises, as it names them. */
  modes: string[];
  /** Plain variables the launch needs, never a secret. */
  env: Record<string, string>;
  /** Whether the adapter exposes the vendor's own session id (`meta`) or not (`none`). */
  nativeSession: 'meta' | 'none';
}

/**
 * An agent program driven over the Agent Client Protocol
 * (`agentspecs/harnesses`). An agent spec's `harness:` names
 * one beside `pydantic-ai` and `vercel-ai`; the Datalayer runtime serves it
 * through its ACP adapter, `ACPAgent`, never the browser.
 */
/**
 * A Shield policy document the platform ships or shows (`agentspecs/policies`):
 * the catalogue's fields around a document of
 * `@datalayer/agent-shield`'s `Policy`, whose schema agentspecs carries verbatim.
 */
export interface PolicySpec {
  id: string;
  version: string;
  name: string;
  description: string;
  enabled: boolean;
  tags: string[];
  /** The Shield's document: scope, version, rules, limits, network, mcp, harnesses, authorize, authorizer. */
  policy: {
    scope: 'organization' | 'team' | 'session';
    version?: number;
    expires?: string | null;
    rules?: Array<{
      name: string;
      decision: 'allow' | 'ask' | 'deny';
      classes?: string[];
      kinds?: string[];
      where?: 'inside' | 'outside' | 'any';
      paths?: string[];
      commands?: string[];
      reason?: string | null;
    }>;
    limits?: Record<string, { soft: number; hard: number } | null>;
    network?: { fetch?: string[] };
    mcp?: { allow?: string[] };
    harnesses?: {
      admit?: string[];
      credentials?: 'account' | 'platform' | 'either';
    };
    /** The classes that need an authorizer's allow beside the Rules. */
    authorize?: Array<'read' | 'write' | 'send' | 'buy' | 'delete' | 'execute'>;
    /** The standalone Shield's decision point: exactly one of these. */
    authorizer?: {
      local?: {
        grants?: Array<{ subject: string; relation: string; object: string }>;
      };
      openfga?: { url: string; store: string; model?: string | null };
      authzen?: { url: string; headers?: Record<string, string> };
      opa?: { url: string; package?: string; headers?: Record<string, string> };
    } | null;
    /**
     * A Dogwood policy set deciding every classed action over the session's
     * history (AgentCore Policy's language): `enforce` refuses what it denies,
     * `log_only` records it and lets it through.
     */
    dogwood?: { policies: string; mode?: 'enforce' | 'log_only' } | null;
    /** Per user, through the organization's AgentCore Gateways: requests, tokens and connections per second or minute. */
    rate_limits?: Record<string, unknown> | null;
    /** The Shield firewall's document, as agent-shield takes it. */
    firewall?: Record<string, unknown> | null;
  };
}

/**
 * One control of a standard, as its spec carries it (`agentspecs/standards`).
 */
export interface StandardControl {
  id: string;
  title: string;
  domain: string;
  application: 'mandatory' | 'optional';
  retired: boolean;
  retired_in?: string | null;
  url?: string;
  cadence_months?: number | null;
  type?: 'preventative' | 'detective' | null;
  summary?: string;
  keywords?: string[];
  capabilities?: string[];
  activities?: Array<{ required: 'core' | 'supplemental'; activity: string }>;
  evidence?: Array<{
    id: string;
    kind:
      | 'documentation'
      | 'config'
      | 'logs'
      | 'evals'
      | 'report'
      | 'demonstration'
      | 'retired';
    title: string;
    required: 'core' | 'supplemental';
    category?: string;
    locations?: string[];
    description?: string;
  }>;
  /** Framework id → the references of that framework this control maps to. */
  crosswalks?: Record<string, string[]>;
  /** For a standard that maps to another: that standard's controls covering this one, and how far. */
  covered_by?: string[] | null;
  coverage?: 'full' | 'partial' | 'none' | null;
  coverage_note?: string;
}

/**
 * A standard a conformance report answers (`agentspecs/standards`):
 * its version, domains and controls, carried whole.
 */
export interface StandardSpec {
  id: string;
  /** The standard's own version (2026.4, 2023). */
  version: string;
  name: string;
  description: string;
  enabled: boolean;
  tags: string[];
  publishedBy: string;
  url: string;
  releasedOn: string;
  nextReleaseOn: string | null;
  /** The day the spec was read from the published pages. */
  readOn: string;
  certificateValidMonths: number;
  mapsTo: string | null;
  evidenceKinds: Record<string, string>;
  frameworks: Record<string, string>;
  domains: Array<{ id: string; name: string; url?: string }>;
  controls: StandardControl[];
}

/**
 * The agent a node of an Agent Flow runs (`agentspecs/flows`): a catalogue
 * agentspec (`<id>` or `<id>:<version>`), the uid of one of the person's
 * agents, or an agentspec of the node's own that `extends` one of them and
 * overrides or adds fields — lists add (`"!replace"` starts from nothing,
 * `"!remove x"` drops one), mappings merge, scalars override,
 * `system_prompt_append` follows the parent's prompt.
 */
export type FlowNodeAgentspec =
  string | ({ extends: string } & Record<string, unknown>);

/** One agent of a flow and what it is asked (`agentspecs.flows.FlowNode`). */
export interface FlowNode {
  id: string;
  agentspec: FlowNodeAgentspec;
  label?: string;
  /** What it is asked; the outputs of its upstream agents follow it. */
  prompt?: string;
  position?: { x: number; y: number } | null;
}

/**
 * The output of `source` is an input of `target`. `start` as the source: the
 * agent begins the flow; `end` as the target: its output is the flow's.
 */
export interface FlowEdge {
  source: string;
  target: string;
}

/** The flow's start or end: always there, never removed; where it is drawn. */
export interface FlowTerminal {
  position: { x: number; y: number };
}

/**
 * An Agent Flow (`agentspecs.flows.Flow`): a DAG of agents, each given the
 * outputs of the agents before it. What the scheduler keeps of a person's
 * flow — it refuses one this model refuses.
 */
export interface Flow {
  name: string;
  description?: string;
  tags?: string[];
  /** Where the flow begins: its edges name `start` as their source. */
  start: FlowTerminal;
  /** Where the flow ends: its edges name `end` as their target; their outputs are the flow's. */
  end: FlowTerminal;
  nodes: FlowNode[];
  edges: FlowEdge[];
}

/** The shapes a catalogue flow illustrates. */
export type FlowPattern =
  'sequential' | 'fan-out-fan-in' | 'diamond' | 'critic';

/** A flow of the catalogue (`agentspecs/flows`): a {@link Flow} with an id, a version and its gallery fields. */
export interface FlowSpec extends Flow {
  id: string;
  version: string;
  description: string;
  tags: string[];
  enabled: boolean;
  pattern: FlowPattern;
  icon: string;
  emoji: string;
}

/**
 * A harness of the register's *listed* tier: known to speak ACP,
 * its documented command, licence, terms and credential read and cited; not
 * drilled, so offered by nothing — naming one is refused *listed, not drilled yet*.
 */
export interface ListedHarness {
  id: string;
  name: string;
  docs: string;
  adapter: string;
  version: string;
  /** The launch command its project documents; null when undocumented. */
  command: string | null;
  licence: string;
  licenceSource: string;
  termsSource: string;
  credential: string;
  servedToThirdParties: 'api_key_only' | 'permitted' | 'refused' | 'unknown';
  note: string;
}

/** The capabilities table of a harness (`capabilities:` in `agentspecs/harnesses`). */
export interface HarnessCapabilitiesSpec {
  /** How its own session comes back after its process ended. */
  resume: 'none' | 'load' | 'native';
  /** What a clone carries of its history. */
  forkHistory: 'none' | 'replay' | 'rebuild';
  /** Whether a running turn can be cancelled. */
  interrupt: boolean;
  /** Whether it takes input mid-turn (false for every ACP harness). */
  steering: boolean;
  /** Whether a prompt may carry an image. */
  images: boolean;
  /** Who compacts the context window. */
  compaction: 'own' | 'none';
  /** The session modes a swap or a clone may set, as `acp.modes` names them. */
  modes: string[];
  /** The commands it runs without asking its client, one anchored regular expression per family; empty when it asks about every command. */
  autoRun: string[];
}

export interface HarnessSpec {
  /** What `harness:` names (e.g. 'claude-code'). */
  id: string;
  version: string;
  name: string;
  description: string;
  /** Whether the shared catalogue offers it: `custom` is not. */
  enabled: boolean;
  /** Why it is not offered today, in a sentence said wherever it is named; set when `enabled` is false, and only then. */
  unavailable_because: string;
  tags: string[];
  /** Where its ACP use is documented. */
  docs: string;
  /** Absent only on `custom`, whose command an organization's own spec names. */
  acp?: HarnessAcpSpec;
  /** What it needs in the pod: secrets as ids of the env-vars catalogue, executables. */
  requires: { secrets: string[]; binaries: string[] };
  /** The terms it is served under, as the register says them. */
  terms: {
    servedToThirdParties:
      'api_key_only' | 'permitted' | 'refused' | 'organizations_own';
    licence: string;
    tierRestrictions?: string;
  };
  /** Where the Shield writes an agent's skills for it. */
  skills: { format: 'skill-md' | 'none'; dir: string };
  /** What of an agent spec it can honour; the rest is refused at load. */
  honours: { model: boolean; subagents: boolean };
  /**
   * What a session may rely on of it: read by swap, clone and
   * resume instead of branching on the harness's id.
   */
  capabilities: HarnessCapabilitiesSpec;
  /** The workspace file it reads its instructions from. */
  instructionsFile: string;
  /** The register's line: what was checked, and where. */
  registered: {
    adapter: string;
    version: string;
    licenceSource: string;
    termsSource: string;
    credential: string;
    binaries: string;
    note: string;
  };
}

/** A check a Frame requires of the output of work done under it. */
export interface FrameGuardSpec {
  id: string;
  /**
   * What kind of check it is: algorithmic, source-grounding, consensus,
   * expert, policy-safety, regression-drift or outcome.
   */
  category: string;
  description: string;
  /** Whether the output counts only once this Guard has passed. */
  required: boolean;
}

/** A reusable prompt fragment an agent loads into its context. */
export interface FramePromptSpec {
  id: string;
  text: string;
}

/**
 * The context work happens in, written down (`agentspecs/frames`): owned,
 * scoped, versioned and inherited. A Frame in the generated catalogue is
 * resolved — what it inherits through `extends` is already in it.
 */
export interface FrameSpec {
  id: string;
  version: string;
  name: string;
  description: string;
  /** organization, department, team, project, role or relationship. */
  scope: string;
  /** Who manages the Frame and answers for it. */
  owner: string;
  /** The parent Frame, as the spec names it. */
  extends?: string;
  /** The Frames it inherits from, nearest parent first. */
  lineage: string[];
  tags: string[];
  /** Whether an agent may name it today. */
  enabled: boolean;
  icon?: string;
  emoji?: string;
  rules: string[];
  terminology: Record<string, string>;
  goals: string[];
  style: string[];
  norms: string[];
  process: string[];
  architecture: string;
  prompts: FramePromptSpec[];
  skills: string[];
  /** Backend tools (agentspecs/backend-tools), `id:version`. */
  backendTools: string[];
  mcpServers: string[];
  guards: FrameGuardSpec[];
}

/** Something a Guard reports, which a Gate's condition reads. */
export interface GuardSignalSpec {
  name: string;
  /** boolean, number or string. */
  type: string;
  description: string;
}

/**
 * A reusable check (`agentspecs/guards`): a Guard extends a Policy, the
 * Shield's document whose rules the Guard verifies the work stayed within.
 * Resolved: `policy` names the Policy it extends, `id:version`, and
 * `policyOf` gives it from the policies catalogue; nothing of the Policy is
 * merged into the Guard.
 */
export interface GuardSpec {
  id: string;
  version: string;
  name: string;
  description: string;
  /** The Policy it extends, `id:version`, of the policies catalogue. */
  policy: string;
  /**
   * algorithmic, source-grounding, consensus, expert, policy-safety,
   * regression-drift or outcome.
   */
  category: string;
  /** preflight, in_flight, post_run, continuous: where it may run. */
  stages: string[];
  /** algorithmic, cog or human. */
  method: string;
  /** What is verified. */
  check: string;
  /** What it reports for a Gate to decide on. */
  signals: GuardSignalSpec[];
  /** Whether the work counts only once it has passed. */
  required: boolean;
  enabled: boolean;
  tags: string[];
  icon?: string;
  emoji?: string;
}

/** A decision point of an Op (`agentspecs/gates`): Guards check, Gates decide. */
export interface GateSpec {
  id: string;
  version: string;
  name: string;
  description: string;
  /** The stage it decides at. */
  stage: string;
  /** The Guards whose results it reads. */
  guards: string[];
  /** The condition on its Guards' signals, or `always`. */
  when: string;
  /** What happens when the condition holds. */
  then: string;
  /** What happens when it does not. */
  otherwise: string;
  /** The signals the condition reads. */
  signals: string[];
  /** The roles a decision is handed to. */
  reviewers: string[];
  maxRetries: number;
  enabled: boolean;
  tags: string[];
  icon?: string;
  emoji?: string;
}

/** What evidence a run keeps, and for how long (`agentspecs/tracks`). */
export interface TrackSpec {
  id: string;
  version: string;
  name: string;
  description: string;
  /** The retention, e.g. `7_years`. */
  retainFor: string;
  retentionDays: number;
  /** What a record has to include. */
  include: string[];
  /** The roles that may read a record. */
  readers: string[];
  /** Field patterns kept out of the record. */
  redact: string[];
  /** Whether corrections and overrides feed Organizational Memory. */
  feedsMemory: boolean;
  /** Whether a record may leave the Hub that produced it: it may not. */
  exchangeable: boolean;
  enabled: boolean;
  tags: string[];
  icon?: string;
  emoji?: string;
}

/**
 * What an appearance on stage plays differently of its agent: a Battle's contestant or a
 * scene's cast member, as a child spec says it with `extends`, for one place
 * on stage. Four keys, nothing else; each whole when said.
 */
export interface AgentOverridesSpec {
  /** The model it answers with: a model of the catalogue, `provider:name`. */
  model?: string;
  /** Said after its system prompt. */
  instructions?: string;
  skills?: string[];
  context?: string[];
}

/** One side of a Battle: a scene of the catalogue played whole, or one agent. */
export interface BattleContestantSpec {
  /** Its id in the Battle: `blue`, `red`, `left`. */
  id: string;
  /** The name the audience sees; the id, capitalised, when unsaid. */
  name: string;
  /** A scene of the catalogue, `id` or `id:version`, played whole. One of `scene` and `agent`. */
  scene: string;
  /** An agent of the catalogue, `id` or `id:version`. */
  agent: string;
  /** For an agent: `browser` or `runtime`. */
  runsIn?: 'browser' | 'runtime';
  /** Its colour on stage: a palette name or a hex; empty for none. */
  color: string;
  /** What it plays differently of its agent; on a scene, of every member played in the page. Empty, or absent, for nothing. */
  overrides?: AgentOverridesSpec;
  /**
   * A game's contestant played by a decision model, `provider:name` of one that answers typed decisions
   * (`cloudflare:wrk/typesafe/jev`): the page asks it a choice on what the arena shows its side and makes
   * the move it chooses; its agent gives only the face. Empty, or absent, for an agent that plays.
   */
  decisionModel?: string;
}

/** How a Battle's winner is decided. */
export interface BattleRefereeSpec {
  /** `first_done` for a race, `score` for a game, `measure` for a challenge. */
  decidesBy: 'first_done' | 'score' | 'measure';
  /** For `measure`: the Guard whose number signal scores each outcome. */
  measure: string;
}

/** An eval of the catalogue that confirms a contestant's result: run once the referee has a verdict; the winner is declared only when its evals all pass. */
export interface BattleEvalSpec {
  /** An eval of the catalogue a Battle can run where it plays, `id` or `id:version`: `contains`, `equals`, `equals-expected`, `max-duration`, `llm-judge`. */
  eval: string;
  /** What the evaluator is given: `expected_output`, `max_duration_ms`, `rubric`, `threshold`. */
  config: Record<string, unknown>;
  /** What passing confirms, in a sentence. */
  says: string;
}

/** Scenes composed against each other, under one clock and a referee (`agentspecs/battles`). */
export interface BattleSpec {
  id: string;
  version: string;
  name: string;
  description: string;
  /** `race`, `game` or `challenge`. */
  variant: 'race' | 'game' | 'challenge';
  /** What every contestant is told, in the same words. */
  goal: string;
  /** How long it may run, ten seconds at least. */
  clockSeconds: number;
  /** Two or more. */
  contestants: BattleContestantSpec[];
  referee: BattleRefereeSpec;
  /** The arena drawn in the page: a game's, which keeps the score (`pong`, `invaders`); a `deck` or a `sheet` the contestants of a race or a challenge work in. */
  arena?: 'pong' | 'invaders' | 'deck' | 'sheet';
  /** The evals that confirm each contestant's result once the referee has a verdict; empty for none. */
  evals: BattleEvalSpec[];
  /** What a played Battle has to show. */
  rehearsal: { expects: string[] };
  enabled: boolean;
  tags: string[];
  icon?: string;
  emoji?: string;
}

/**
 * Something of the catalogue put on stage, and where it plays
 * (`agentspecs/stages`): exactly one of a scene played whole, an agent or a
 * Battle; each member on a runtime at the deployment that answers for it;
 * whether anyone may watch without an account. Resolved: its name, face and
 * description are what it stages says, unless it says otherwise.
 */
export interface StageSpec {
  id: string;
  version: string;
  name: string;
  description: string;
  /** A scene of the catalogue, `id` or `id:version`, played whole. One of `scene`, `agent`, `battle` and `benchmark`; the others empty. */
  scene: string;
  /** An agent of the catalogue, `id` or `id:version`. */
  agent: string;
  /** A Battle of the catalogue, `id` or `id:version`. */
  battle: string;
  /** A playable benchmark of the catalogue, `id` or `id:version`, played case by case: its `play` is what the Stage draws. */
  benchmark: string;
  /** Each member on a runtime to the slug of the deployment that answers for it on Datalayer (for a benchmark, the agent it tests); none for a scripted scene or a Battle. */
  deployments: Record<string, string>;
  /** Whether it has a page of its own that needs no account. */
  public: boolean;
  enabled: boolean;
  tags: string[];
  icon: string;
  emoji: string;
}

/**
 * Who is acting when an agent acts, issued by whom and proven how
 * (`agentspecs/identities`): a person, an agent, an agent, an
 * organization, a visitor or a service, under Datalayer IAM, the Personal
 * Agent Protocol, Amazon Bedrock AgentCore Identity or an organization's OIDC.
 */
export interface IdentitySpec {
  id: string;
  version: string;
  name: string;
  description: string;
  subject: 'person' | 'agent' | 'organization' | 'visitor' | 'service';
  provider: 'datalayer' | 'poppy' | 'aws-agentcore' | 'oidc';
  /** Protocols of the catalogue it speaks, by id. */
  protocols: string[];
  /** How a caller proves it on the way in. */
  inbound: {
    kind:
      | 'none'
      | 'session'
      | 'jwt'
      | 'sigv4'
      | 'api-key'
      | 'dpop'
      | 'http-signature';
    issuer: string;
    discoveryUrl: string;
    algorithms: string[];
    audiences: string[];
    clients: string[];
    scopes: string[];
    claims: Record<string, string>;
    lifetimeSeconds: number;
  };
  /** The token the agent holds while it acts. */
  workload: {
    token:
      | 'none'
      | 'acting'
      | 'client-credentials'
      | 'agentcore-runtime'
      | 'agentcore-jwt';
    lifetimeSeconds: number;
  };
  /** Where third-party credentials are kept, and for which providers. */
  credentials: {
    vault: 'none' | 'datalayer' | 'agentcore';
    providers: {
      name: string;
      kind: 'oauth2' | 'api-key';
      flow: '' | 'user-federation' | 'm2m';
      scopes: string[];
    }[];
  };
  /** Who keeps the signing keys, and the algorithm. */
  custody: { keys: string; algorithm: string };
  /** Who consents, who hosts it, and whether it is bound to the session that asked. */
  consent: { by: string; hostedBy: string; binding: boolean };
  /** For a PAP identity: what the protocol binds. */
  pap?: {
    roles: ('personal-agent' | 'company')[];
    clientIdPerApplication: boolean;
    pairwise: boolean;
    dpop: boolean;
  };
  enabled: boolean;
  tags: string[];
  icon: string;
  emoji: string;
}

/** What is on a Stage. */
export type StageKind = 'scene' | 'agent' | 'battle' | 'benchmark';

/** What is on a Stage: the one of `scene`, `agent`, `battle` and `benchmark` it names. */
export const stageKindOf = (
  stage: Pick<StageSpec, 'scene' | 'agent' | 'battle' | 'benchmark'>,
): StageKind =>
  stage.scene
    ? 'scene'
    : stage.agent
      ? 'agent'
      : stage.battle
        ? 'battle'
        : 'benchmark';

/** What a Stage stages: the scene's, the agent's, the Battle's or the benchmark's reference. */
export const stagedRefOf = (
  stage: Pick<StageSpec, 'scene' | 'agent' | 'battle' | 'benchmark'>,
): string => stage.scene || stage.agent || stage.battle || stage.benchmark;

/** An agent as an Op names it. */
export interface OpAgentSpec {
  id: string;
  /** The agent it extends, `id:version`; empty when it extends none. */
  extends: string;
  frames: string[];
}

/** The Guards of an Op, by the stage they run at, each resolved. */
export interface OpGuardsSpec {
  preflight: GuardSpec[];
  inFlight: GuardSpec[];
  postRun: GuardSpec[];
  continuous: GuardSpec[];
}

/**
 * An orchestrated, supervised workflow (`agentspecs/ops`): Cogs do the work,
 * and a validation strategy says how it is verified — Guards by stage, the
 * Gates that decide, the Track kept as evidence. Resolved: everything it
 * names is in it.
 */
export interface OpSpec {
  id: string;
  version: string;
  name: string;
  description: string;
  /** Who is accountable for the outcome. */
  owner: string;
  goal: string;
  agents: OpAgentSpec[];
  /** Frames applied at the workflow level. */
  frames: string[];
  /** Every Frame that orients the Op, its agents' included. */
  lineage: string[];
  supervisor: { model: string; instructions: string };
  guards: OpGuardsSpec;
  /** The checks its Frames declare. */
  frameGuards: FrameGuardSpec[];
  /** The Gates, in the order they are met. */
  gates: GateSpec[];
  track: TrackSpec;
  /** launcher, command, button, schedule. */
  triggers: string[];
  enabled: boolean;
  tags: string[];
  icon?: string;
  emoji?: string;
  color?: string;
}

/** What a tool does to the world (`agentspecs.actions`). */
export type ActionClass =
  'read' | 'write' | 'send' | 'buy' | 'delete' | 'publish';

/** An argument that makes a tool do something more than its own class. */
export interface ActionConditionSpec {
  /** The argument of the call. */
  argument: string;
  /** Holds when the argument is any of these: a word, a number, true or false. */
  equals?: Array<string | number | boolean>;
  /** Holds when the argument's values include any of these. */
  includes?: Array<string | number | boolean>;
  /** What the tool is then, besides its own. */
  classes: ActionClass[];
}

/** A condition, and what an agent does when it holds. */
export interface AgentEscalation extends ActionConditionSpec {
  behaviour: AgentBehaviour;
}

/** What the tools of an MCP server do. */
export interface ServerActionsSpec {
  /** The day the tool names were read off the running server; absent when nobody looked. */
  checked?: string;
  /** The classes of a tool nothing else names; empty means unknown. */
  default: ActionClass[];
  /** What each tool does of its own, by name or pattern. */
  tools: Record<string, ActionClass[]>;
  /** What an argument makes a tool do besides, by tool. */
  conditions: Record<string, ActionConditionSpec[]>;
  /** The argument carrying what a tool sends, signed with the agent's byline, by tool. */
  signs?: Record<string, string>;
}

/** What kind of agent it is: what its user meets. */
export type AgentKind = 'chat' | 'widget' | 'decision' | 'worker';

/**
 * How an agent was built: in Python (its `app.py`), on the Canvas (its
 * page composed there) or written out as its spec. Carried beside the
 * catalogue (`AGENT_BUILT`), since an Agentspec does not hold it.
 */
export type AgentBuilt = 'python' | 'canvas' | 'written';

/** What an agent does when it meets an action. */
export type AgentBehaviour = 'do_it' | 'if_asked' | 'ask_first' | 'leave_to_me';

export type AgentLayout = 'chat' | 'page' | 'split';

/** The one colour of an agent; everything else is neutral. */
export type AgentAccent = 'green' | 'rose' | 'sky' | 'lime' | 'sun' | 'violet';

/** A theme of Appearance's, which an agent may run in. */
export type AgentThemeVariant =
  | 'datalayer'
  | 'spatial'
  | 'lovely'
  | 'matrix'
  | 'earth'
  | 'sand'
  | 'ivory'
  | 'sun'
  | 'agent'
  | 'vscode';

/** The colour mode it is worn in: `auto` follows the device. */
export type AgentThemeMode = 'light' | 'dark' | 'auto';

/**
 * The theme an agent runs in by default: at its address,
 * embedded, in the Studio's Preview and as an example. The user's own
 * when unsaid; the mode, when unsaid, is the person's.
 */
export interface AgentThemeSpec {
  variant: AgentThemeVariant;
  mode?: AgentThemeMode;
}

/**
 * An avatar named by id: the id an enabled plugin contributes it
 * under to `agent.assistant.character` — Datalayer's orb is `orb`, in the
 * theme's colours, acting out each of the assistant's states; its own drawings are
 * `paperclip`, `wizard`, `cat` and `eyes`; the characters clippy.js
 * publishes, Microsoft's and fetched from jsDelivr when shown, are
 * `clippy-js-clippy` to `clippy-js-bonzi`; a plugin may bring another
 * Microsoft Agent character. The spec checks its shape (`AGENT_ASSISTANT_AVATAR_ID`);
 * whether a plugin gives it is known only where the plugins are.
 */
export type AgentAvatarId = string;

/**
 * An avatar that is a 3D model (glTF), drawn with three.js: idle while
 * quiet, talking with its voice. Its `url` is an https `.glb` or `.gltf`;
 * Datalayer's default robot when unsaid (`DEFAULT_AVATAR_MODEL_URL`).
 */
export interface AgentAvatarModel3D {
  kind: 'model3d';
  url?: string;
}

/**
 * The appearance an agent's floating assistant shows: an avatar by
 * id (a drawing, or a Microsoft Agent character), or a 3D model.
 */
export type AgentAvatar = AgentAvatarId | AgentAvatarModel3D;

/** How a floating assistant's balloon shows the conversation. */
export type AgentBalloonDisplay = 'history' | 'current';

/** How an agent sits in another product's page. */
export type AgentEmbedMode = 'inline' | 'bubble' | 'panel' | 'assistant';

/** Something an agent reaches. */
export interface AgentConnectionSpec {
  /** An MCP server, `id` or `id:version`. */
  server: string;
  access: 'read' | 'write';
  /** In whose name: the builder's account, or each user's own. */
  as: 'owner' | 'user';
  /** The tools it may use, by name or pattern; all when empty. */
  only: string[];
  /**
   * Its owner lends it: an `as: user` connection to a server the catalogue
   * says is `lendable`, reached with the owner's secrets for whoever opens a
   * session on the agent, each call still decided for the person who asks.
   * Said only when it is.
   */
  lent?: boolean;
}

/** How a Personal Agent Protocol company is reached (PAP §3.1). */
export type PapInterface = 'agent' | 'openapi' | 'mcp' | 'web';

/**
 * How a person signs in at a company, in the order the agent prefers;
 * which of them the company offers is read from its issuer
 * (`grant_types_supported`, Mediated from its `poppy.json`; PAP draft 0.3).
 */
export type PapSignIn = 'direct' | 'device' | 'mediated';

/** The most consequential thing a scope lets an agent do (PAP draft 0.3 §4.4). */
export type PapScopeChanges = 'none' | 'reversible' | 'irreversible';

/**
 * A scope the company offers (PAP draft 0.3 §4.4): never under `poppy:`,
 * with what it allows (published as `auth.scopes`) and, when the Maker
 * says so, its hints (`auth.scope_hints`); left out, they are derived from
 * the Rules classes of the tools behind it.
 */
export interface AgentPapCompanyScopeSpec {
  /** The scope: `orders:read`. */
  name: string;
  /** What it allows, as a person reads it. */
  description: string;
  changes?: PapScopeChanges;
  personalData?: boolean;
}

/** Where an alternative points (PAP draft 0.3 §8.2). */
export interface AgentPapReferenceSpec {
  type: 'openapi' | 'mcp' | 'web';
  /** Its HTTPS URL: an API or server the company lists, or a page. */
  url: string;
  /** For `openapi`: the operation. */
  operationId?: string;
  /** For `mcp`: the tool. */
  tool?: string;
}

/** Another way to do an excluded task: instructions, references, or both. */
export interface AgentPapAlternativeSpec {
  instructions?: string;
  references: AgentPapReferenceSpec[];
}

/** A task the company does not offer through the protocol (PAP draft 0.3 §8.1). */
export interface AgentPapExcludedTaskSpec {
  /** The task, as a person says it, at most 200 characters. */
  task: string;
  alternative?: AgentPapAlternativeSpec;
}

/**
 * A company the agent works with as a personal agent: named by its domain, nothing else; what discovery
 * verifies is the deployment's, never the spec's.
 */
export interface AgentPapConnectionSpec {
  /** Stable within the agent: `orders`. */
  id: string;
  /** The company's domain, as discovery takes it: `example.com`. */
  company: string;
  access: 'read' | 'write';
  /** In whose account: each person's own (`user`), or the builder's. */
  as: 'owner' | 'user';
  /** The fewest scopes the agent needs. */
  scopes: string[];
  interfaces: PapInterface[];
  /** Sign-in modes it accepts, preferred first. */
  signIn: PapSignIn[];
  extensions: string[];
}

/** The agent as a company personal agents work with. */
export interface AgentPapCompanySpec {
  /** Whether it publishes itself as a company at Deploy. */
  enabled: boolean;
  /** Whether a personal agent may ask before signing in. */
  signedOut: boolean;
  /**
   * Whether it offers personal agents no sign-in (PAP `auth.disabled`, 0.3 as
   * published): they ask only what anybody may ask, in nobody's account.
   */
  signInDisabled: boolean;
  /**
   * Whether it publishes the agent's skills to personal agents as a
   * `skill_index` (PAP 0.3 §9.4): only the public, secret-free ones, which the
   * platform decides at Deploy.
   */
  publishSkills: boolean;
  /**
   * Whether a browser signed in for the person on its website has everything
   * the account can do there (PAP `web.unscoped`, draft 0.4 §6).
   */
  webUnscoped: boolean;
  /**
   * Whether it asks personal agents to use its agent and APIs rather than its
   * website (PAP `web.disabled`, draft 0.4 §6).
   */
  webDisabled: boolean;
  interfaces: PapInterface[];
  /** The scopes it offers, each with what it allows and its hints. */
  scopes: AgentPapCompanyScopeSpec[];
  /** Tasks it does not offer through the protocol, each with another way when there is one. */
  excludedTasks: AgentPapExcludedTaskSpec[];
  extensions: string[];
  /** `any`, or `registered` personal agents only. */
  personalAgents: 'any' | 'registered';
  /** The personal agents it accepts when `registered` only, by `client_id` URL. */
  registeredAgents: string[];
  /**
   * What it does for the person once they confirm (the
   * `operations` extension): each action and each tool once. Derived from
   * the agent's `openapi` (its operations carrying `x-pap`), never written.
   */
  operations: AgentPapOperationSpec[];
}

/**
 * Something a personal agent may ask the agent to do for the person,
 * done only once they approve its exact terms: the call of `tool` is proposed
 * instead of made, its arguments the terms.
 */
export interface AgentPapOperationSpec {
  /** The action's name at this company: `orders.exchange`. */
  action: string;
  /** The agent's tool that does it, called with the terms. */
  tool: string;
  /** What the person is shown, `{term}` for each term; never the model's. */
  summary: string;
}

/**
 * A Personal Agent Protocol profile Datalayer speaks: `draft-01` names
 * the profile the Agentspec has said since the first draft; the SDK it is read
 * with implements draft 0.3.
 */
export type PapProfile = 'draft-01';

/** Personal Agent Protocol: the companies it works with, and whether it is one. */
export interface AgentPapSpec {
  /** The profile its `pap` block is written for: one Datalayer speaks, or the block is refused. */
  profile: PapProfile;
  connections: AgentPapConnectionSpec[];
  company: AgentPapCompanySpec;
}

/**
 * A business the agent asks for each person over PACT 1.0: its domain, and the audience its Provider
 * assigned. Always in each person's own name; never a credential.
 */
export interface AgentPactConnectionSpec {
  /** Stable within the agent: `support`. */
  id: string;
  /** The business's domain: `example.com`; its card is at `/.well-known/agent-card.json`. */
  brand: string;
  /** The audience the Brand's Provider assigned (PACT §3.1). */
  audience: string;
  /** `read`: asks as the agent alone; `write`: also for the person, delegated. */
  access: 'read' | 'write';
  /** The Brand's scopes it may ask the person for: `orders:read`. */
  scopes: string[];
}

/** A personal agent a PACT business accepts (PACT 1.0 §3.1): its issuer and its keys. */
export interface AgentPactRegisteredAgentSpec {
  /** The personal agent's `iss`, an HTTPS URL. */
  issuer: string;
  /** Where its public keys are (a JWKS), an HTTPS URL. */
  jwksUri: string;
}

/**
 * The agent as a PACT business: its card
 * names Datalayer as the Provider and its owner as the Brand; it accepts the
 * personal agents its Maker registered, and a person delegates the scopes it
 * offers through their Datalayer sign-in.
 */
export interface AgentPactBusinessSpec {
  /** Whether it is published as a business at Deploy. */
  enabled: boolean;
  /** The Brand's name on its card: the agent's `owner` when empty. */
  brand: string;
  /** What a person may let a personal agent do, `{scope: what the person is shown}`. */
  scopes: Record<string, string>;
  registeredAgents: AgentPactRegisteredAgentSpec[];
}

/** PACT: the businesses it asks for each person, and whether it answers as one. */
export interface AgentPactSpec {
  connections: AgentPactConnectionSpec[];
  /** As a business: absent or not `enabled`, it is none. Read, it is always said. */
  business?: AgentPactBusinessSpec;
}

/** The most one purchase may cost at a merchant. */
export interface AgentSpendLimitSpec {
  /** As written: `50`, `12.50`. */
  amount: string;
  /** ISO 4217: `USD`. */
  currency: string;
}

/**
 * A merchant the agent shops at for each person, over UCP or ACP.
 * Test merchants only, every purchase asked of the
 * person. Never a credential.
 */
export interface AgentCommerceMerchantSpec {
  /** Stable within the agent: `example-store`. */
  id: string;
  protocol: 'ucp' | 'acp';
  /** The merchant's domain: `store.example`. */
  merchant: string;
  /** `read`: searches and reads; `write`: also fills a checkout and buys, each purchase asked. */
  access: 'read' | 'write';
  /** The most one purchase may cost: required for `write`. */
  limit?: AgentSpendLimitSpec;
}

/** UCP and ACP: the merchants it shops at for each person. */
export interface AgentCommerceSpec {
  merchants: AgentCommerceMerchantSpec[];
}

/**
 * A website the agent reads pages of, each request signed with its
 * own Web Bot Auth key: the
 * gateway's `signed-fetch` toolset reads there with GET only. Never a
 * credential.
 */
export interface AgentSignedFetchSiteSpec {
  /** Stable within the agent: `example-verifier`. */
  id: string;
  /** The site's domain, exactly: `verify.examples.datalayer.run`. */
  site: string;
}

/** Signed fetch: the exact sites it reads pages of, an allow-list. */
export interface AgentSignedFetchSpec {
  sites: AgentSignedFetchSiteSpec[];
}

/**
 * One of a pair of examples, a PACT business and the personal agent that
 * asks it: when a person has
 * copied both, the Studio registers the personal agent's copy with the
 * business's copy and points the personal agent there.
 */
export interface AgentPairSpec {
  /** The pair's id, the same on both of its agents. */
  id: string;
  /** Which side of the pair it is. */
  role: 'business' | 'personal_agent';
}

/**
 * An A2A extension the agent's Agent Card advertises, beside the
 * runtime's own. Its params are public: never a
 * credential.
 */
export interface AgentA2AExtensionSpec {
  /** The extension's URI: an `https://` URL or a `urn:`. */
  uri: string;
  /** What it adds, for whoever reads the card. */
  description: string;
  /** Whether a client must support it to talk to the agent at all. */
  required: boolean;
  /** Its parameters on the card, as the extension defines them. */
  params: Record<string, unknown>;
}

/** A2A: the extensions its Agent Card advertises. */
export interface AgentA2ASpec {
  extensions: AgentA2AExtensionSpec[];
}

/** When an agent acts alone, and when it asks. */
export interface AgentRuleSpec {
  /** The action, in the words a person reads. */
  action: string;
  /** Classes of action, or tools (`server.tool`), the rule applies to. */
  appliesTo: string[];
  behaviour: AgentBehaviour;
}

/** What an agent may reach beside its connections. Nothing, unless said. */
export interface AgentPermissionsSpec {
  /** The Spaces it reads or writes. */
  spaces: Array<{ space: string; access: 'read' | 'write' }>;
  /** Its computer; each off until it is turned on. */
  computer: {
    browse: boolean;
    files: boolean;
    shell: boolean;
    /** A repository lent to it, checked out at one commit as its workspace. */
    repository?: AgentRepositorySpec;
  };
}

/** A repository lent to an agent's computer, checked out at one commit as its workspace. */
export interface AgentRepositorySpec {
  /** The repository, an https:// git URL. */
  url: string;
  /** The full commit sha it is checked out at. */
  revision: string;
}

/** A suggestion it offers before the first message: what is sent, and its short label. */
export interface AgentSuggestionSpec {
  /** What is sent. */
  text: string;
  /** Its short label; the text itself when unsaid. */
  summary?: string;
  /**
   * The heading it is offered under: the suggestions of one
   * category together, those without one first. Absent when unsaid.
   */
  category?: string;
  emoji?: string;
  icon?: string;
}

/**
 * One of several assistants in one agent: picked before
 * the conversation starts — the first unless another is — and kept to its
 * end. Its instructions are told in every run, its model run in place of the
 * agent's (a mode's wins over it), its starters offered in place of
 * the agent's.
 */
export interface AgentProfileSpec {
  id: string;
  label: string;
  description: string;
  instructions: string;
  model: string | null;
  suggestions: AgentSuggestionSpec[];
}

/**
 * What a person reads of an agent in another language:
 * each part keyed by what names it in the spec — a starter by its label, a
 * category by its words, a setting by its field, a command by its name, a
 * mode and a profile by their ids. Every key present; empty is untranslated.
 */
export interface AgentTranslationSpec {
  name: string;
  description: string;
  welcomeMessage: string;
  suggestions: Record<string, { summary: string; text: string }>;
  categories: Record<string, string>;
  settings: Record<
    string,
    { title: string; description: string; options: Record<string, string> }
  >;
  commands: Record<string, string>;
  modes: Record<
    string,
    {
      label: string;
      options: Record<string, { label: string; description: string }>;
    }
  >;
  profiles: Record<string, { label: string; description: string }>;
}

/** A slash command the user picks in the composer. */
export interface AgentCommandSpec {
  /** What follows the slash: lower-case letters, digits and hyphens. */
  name: string;
  /** What the composer's menu says it does. */
  description: string;
  /** What picking it sends: `{input}` the words typed after it. */
  prompt: string;
}

/**
 * An action of its code a person presses: `@agent.action`,
 * typed — the JSON Schema of its payload, written from the pydantic model its
 * code declares; none when it takes nothing. The runtime offers it with a
 * token and refuses a press of anything else, or with anything else.
 */
export interface AgentActionSpec {
  name: string;
  /** What it does, in a sentence. */
  description?: string;
  /** The JSON Schema of its payload, an object; none when it takes nothing. */
  payload?: Record<string, unknown>;
}

/** One position of a mode switch. */
export interface AgentModeOptionSpec {
  id: string;
  label: string;
  description?: string;
  /** What the agent is told in every run in this mode. */
  instructions?: string;
  /** The model a run in this mode runs on, in place of the agent's. */
  model?: string | null;
}

/** A mode switch in the composer. */
export interface AgentModeSpec {
  id: string;
  label: string;
  /** Its positions, two at least. */
  options: AgentModeOptionSpec[];
  /** The option it starts on; the first when unsaid. */
  default?: string | null;
}

/**
 * What a run in the modes chosen is told, and the model it runs on: agentspecs' `ModeEffect`.
 */
export interface AgentModeEffect {
  /** The instructions of the options chosen, in the order of the modes. */
  instructions: string;
  /** The model an option chosen names; the agent's when unsaid. */
  model?: string;
}

/**
 * One field of a form: its JSON Schema — a `type`, the `title` a
 * person reads, its `default`, and what it takes (`enum`, `minimum`,
 * `maximum`…).
 */
export type AgentFormField = {
  type?: string;
  title?: string;
  description?: string;
  default?: unknown;
  enum?: unknown[];
  minimum?: number;
  maximum?: number;
  [keyword: string]: unknown;
};

/**
 * The JSON Schema of a form: an object of named fields, drawn with
 * `@datalayer/primer-rjsf` and checked by the runtime against the same schema.
 * An agent's settings are one (`interface.settings`), as a Form block's
 * schema is.
 */
export type AgentFormSchema = {
  type: 'object';
  properties: Record<string, AgentFormField>;
  required?: string[];
  [keyword: string]: unknown;
};

/** The component tree a user meets, over the approved catalog (A2UI). */
export interface AgentSurfaceSpec {
  protocol: string;
  components: Array<{
    id: string;
    component: string;
    [property: string]: unknown;
  }>;
  composedBy: string;
  composedAt: string;
}

/** What a page's output is drawn with of the catalog. */
export type AgentPageOutputComponent = 'Text' | 'Image' | 'Table' | 'Chart';

/**
 * A component its developer wrote, of one agent only: the
 * catalog grows for it, it does not open. Reviewed as the catalog's own — its
 * properties a JSON Schema, what it shows and sends bindings — and drawn in a
 * sandboxed frame of no origin from the built ES module at `source`.
 */
export interface AgentCustomComponentSpec {
  /** Its name on a surface (`Gauge`); none of the catalog's own. */
  name: string;
  /** What it is for, in a sentence: what the palette says. */
  description: string;
  /** Its properties: the JSON Schema of an object. */
  props: Record<string, unknown>;
  /** What it shows from the page's data: bindings. */
  shows: string[];
  /** What it sends back: bindings it writes, then its action. */
  sends: string[];
  /** The address of its module: `https://`, or `http://localhost` while written. */
  source: string;
  /** Its Subresource Integrity hash (`sha384-…`); empty when unsaid. */
  integrity: string;
  /** Its height on the page, in pixels. */
  height: number;
  /** A configuration its schema accepts: what the palette previews. */
  example?: Record<string, unknown>;
}

/** One thing a widget's page shows for its inputs, at `/outputs/<name>`. */
export interface AgentPageOutputSpec {
  name: string;
  /** What a person reads above it; none when empty. */
  title: string;
  /**
   * `Text` (words) unless said, `Image` (an address), `Table` (rows), `Chart`
   * (points) — an `AgentPageOutputComponent` — or a component of the
   * agent's own, its value what it shows first.
   */
  component: string;
  /** The component's other properties: a Table's `columns`, a Chart's `kind`, `x`, `y`. */
  props: Record<string, unknown>;
}

/**
 * A widget's page written in its code (`@agent.page`): its inputs a
 * form, drawn at `/inputs/<name>`; its outputs values, shown at
 * `/outputs/<name>`. As an input changes, the function its code names runs
 * again on all of them, and the outputs change in place.
 */
export interface AgentPageSpec {
  /** The function of its code that runs it. */
  function: string;
  inputs: AgentFormSchema;
  /** How the inputs are drawn, as `settingsUi` draws the settings. */
  inputsUi?: Record<string, unknown>;
  outputs: AgentPageOutputSpec[];
  /** Whether it runs again as an input changes; else when Run is pressed. */
  live: boolean;
}

/**
 * An agent's voice, off unless said: whether a person
 * may talk to it, whether its answers are heard, with which voice of the
 * catalogue (`specs/voices`), in which language (BCP 47) and where its
 * speech runs.
 */
export interface AgentVoiceSpec {
  enabled: boolean;
  /** `hands_free` is refused until it is built. */
  input: 'off' | 'push_to_talk' | 'hands_free';
  output: 'off' | 'on_request' | 'always';
  voice: string;
  language: string;
  where: 'auto' | 'device' | 'server';
}

/**
 * A kind of file a person may send, and how large: a media type
 * (`application/pdf`), a family (`image/*`, `audio/*`) or an extension
 * (`.csv`), lowercase.
 */
export interface AgentUploadKindSpec {
  type: string;
  /** The largest file of this kind, in megabytes; 10 unless said, 25 at most. */
  maxMb: number;
}

/**
 * What a person may send in the composer without being asked:
 * the kinds it takes, each with its largest size, and how many at once.
 */
export interface AgentUploadsSpec {
  kinds: AgentUploadKindSpec[];
  /** The most files sent with one message; 5 unless said. */
  maxFiles: number;
}

/** What the user of an agent sees. */
export interface AgentInterfaceSpec {
  layout: AgentLayout;
  /**
   * Its one colour, over whichever theme it runs in; unsaid, it wears the
   * theme's own colours.
   */
  accent?: AgentAccent;
  /** The theme it runs in by default; the person's own when unsaid. */
  theme?: AgentThemeSpec;
  /** Slash commands picked in the composer: typing `/` lists them. */
  commands: AgentCommandSpec[];
  /** Mode switches in the composer, the option picked going with every run. */
  modes: AgentModeSpec[];
  /**
   * The actions of its code a person presses, typed:
   * written by its code (`@agent.action`); absent from a spec without code.
   */
  actions?: AgentActionSpec[];
  /**
   * Several assistants in one agent: two at least, or none.
   * Absent from a spec made before profiles.
   */
  profiles?: AgentProfileSpec[];
  /**
   * What a person may set: the JSON Schema of a form, drawn beside the
   * conversation and on a deployment's Deploy card; none when unsaid.
   */
  settings?: AgentFormSchema;
  /**
   * How the settings' fields are drawn: a uiSchema as
   * `@datalayer/primer-rjsf` reads it, by field name — `ui:widget` one of
   * `select`, `radio`, `range`, `updown`, `switch`, `checkbox`, `text`,
   * `textarea`, `date`, `checkboxes`, `tags`. Each field's own when unsaid.
   */
  settingsUi?: Record<string, unknown>;
  /** The language its own words are in, BCP 47; `en` when absent. */
  language?: string;
  /** Its words in other languages, by BCP 47 tag. */
  translations?: Record<string, AgentTranslationSpec>;
  /**
   * What a person may send in the composer without being asked: none
   * when unsaid — the composer offers no attachment, and the runtime refuses
   * a file sent with a message.
   */
  uploads?: AgentUploadsSpec;
  /** The components of the catalog the surface may use. */
  components: string[];
  /** Components its developer wrote; absent from a spec made before them. */
  customComponents?: AgentCustomComponentSpec[];
  surface?: AgentSurfaceSpec;
  /** A widget's page written in its code; none when unsaid. */
  page?: AgentPageSpec;
  /**
   * The avatar its floating assistant shows; the paper clip when unsaid.
   * Said, it wins over the one the person chose in their settings.
   */
  avatar?: AgentAvatar;
  /**
   * How its floating assistant's balloon shows the conversation: `history`
   * (every message, the composer last) or `current` (only what it says or
   * does now). The page's own when unsaid.
   */
  balloon?: AgentBalloonDisplay;
  /**
   * The formats its answers come in, by media type, words first:
   * `text/markdown`, then `application/x-ipynb+json` for a Jupyter notebook.
   * Over A2A, its agent card's output modes. Empty: plain text alone.
   */
  outputs: string[];
  /**
   * Its chat leaves out the Composer button (`composer-portal`), which every
   * agent's chat has in its toolbar otherwise. Said only when true.
   */
  composerPortalDisabled?: boolean;
  /**
   * It leaves out the plugins manager's button (`plugin-manager`), which
   * every agent has in its chat's footer otherwise. Said only when true.
   */
  pluginManagerDisabled?: boolean;
}

/** A text file a test gives with what it asks, as a person gives one on its page. */
export interface AgentTestFileSpec {
  /** Its name, without a folder: `orders.csv`. */
  name: string;
  /** What it holds. */
  text: string;
}

/**
 * One turn of a test's conversation: what the person says, the option of a
 * choice they pick, or an action of its code they press with its payload —
 * exactly one of `say`, `choose` and `press`.
 */
export interface AgentTestTurnSpec {
  /** What the person says. */
  say?: string;
  /** The option they pick, of the choice it asked. */
  choose?: string;
  /** The action of its code they press, by name (`@agent.action`). */
  press?: string;
  /** What the action is given with its press. */
  payload?: Record<string, unknown>;
}

export interface AgentTestCaseSpec {
  /** What it is asked, in one message; empty when it has `turns`. */
  ask: string;
  /**
   * The conversation it is had in, turn by turn, in place of one message,
   * judged whole. Absent for a case of one message.
   */
  turns?: AgentTestTurnSpec[];
  expect: string;
  /**
   * The function of its code that decides the case, by name
   * (`@agent.test`); `expect` still says it in words, and decides it without
   * the file. Empty, or absent, for a case in words alone.
   */
  code?: string;
  /**
   * Text files it is given with what it is asked, each in the message after
   * it. Absent for a case in words alone.
   */
  files?: AgentTestFileSpec[];
}

/**
 * What was verified, and how, each in a sentence a person reads:
 * what was tried live, what runs on recorded data, what is not verified yet.
 */
export interface AgentVerifiedSpec {
  live: string[];
  recorded: string[];
  unverified: string[];
}

/** A benchmark suite it is evaluated on. */
export interface AgentEvalSuiteSpec {
  name: string;
  category?: string;
  taskCount?: number;
}

/** How an agent is verified. */
export interface AgentEvalsSpec {
  /** The share of cases that has to pass for it to be ready. */
  readyAt: number;
  evalset: string;
  cases: AgentTestCaseSpec[];
  /** What was verified live, what runs on recorded data, what is not yet. */
  verified: AgentVerifiedSpec;
  /** The benchmark suites it is evaluated on. */
  suites: AgentEvalSuiteSpec[];
}

/** A run view's evals, as its spec says them. */
export interface AgentspecEvals {
  ready_at?: number;
  evalset?: string;
  cases?: Array<{ ask?: string; expect: string; [key: string]: unknown }>;
  verified?: { live?: string[]; recorded?: string[]; unverified?: string[] };
  suites?: { name: string; category?: string; task_count?: number }[];
}

/** What is kept of what an agent did, and for how long. */
export interface AgentRecordSpec {
  /** The retention, e.g. `1_years`. */
  keepFor: string;
  retentionDays: number;
  include: string[];
  /**
   * Whether its conversations may be used to suggest tests: off
   * unless said, and only those kept while it is on are sampled.
   */
  suggestTests: boolean;
}

/** Where a check of an agent's code runs. */
export type AgentCheckStage = 'answer' | 'tool_call';

/** A check written in an agent's code (`@agent.check`). */
export interface AgentCodeCheckSpec {
  /** The function of its code that checks. */
  name: string;
  /** On every answer, or every tool call the rules let through. */
  on: AgentCheckStage;
  /** What it checks, in a sentence a person reads. */
  description: string;
}

/** Optional checks from the catalogue, and its code's own. */
export interface AgentChecksSpec {
  guards: string[];
  gates: string[];
  track: string;
  /** Checks written in its code; absent when it has none. */
  code?: AgentCodeCheckSpec[];
}

/**
 * A tool of an agent's own, written in its code
 * (`@agent.tool`): its agent calls it, and the rules decide each call by what
 * it `does`, or by a rule that names it by its name alone.
 */
export interface AgentCodeToolSpec {
  name: string;
  /** What it does, for the agent. */
  description: string;
  /** The JSON Schema of its arguments, an object. */
  parameters: Record<string, unknown>;
  /** What it does, by class of action: `read`, `write`, `send`… */
  does: string[];
}

/** A function of the host page the agent's base agent may call. */
export interface AgentHostFunctionSpec {
  /** Lower-case words joined by `_`: called as the tool `host_<name>`. */
  name: string;
  /** What it does, for the agent: when to call it. */
  description: string;
  /** Its arguments, a JSON Schema of `type: object`. */
  parameters: Record<string, unknown>;
}

/**
 * What the host page and an embedded agent say to each other: the host's values it reads (`user`, `page`, or the host's own),
 * through the tool `host_context`, and the host's functions it may call,
 * each through `host_<name>` — every one of them decided by a rule that
 * names it.
 */
export interface AgentHostBridgeSpec {
  context: string[];
  functions: AgentHostFunctionSpec[];
  /**
   * Who its user is: `claimed`, what the page says (unless
   * said); `signed`, only a token the host's server signed with the
   * deployment's secret — the unsigned one refused.
   */
  user?: AgentHostUser;
}

/** What the host page's word on its visitor is worth. */
export type AgentHostUser = 'claimed' | 'signed';

export interface AgentDeploymentSpec {
  hosted?: {
    visibility: 'private' | 'invited' | 'organization' | 'link' | 'public';
    slug: string;
    /**
     * At its address, only its avatar: the conversation
     * opens in its balloon, as when it is shipped as `assistant`. Off
     * unless said.
     */
    avatarAlone?: boolean;
  };
  embedded?: {
    mode: AgentEmbedMode;
    origins: string[];
    /** What the host page passes it and the functions of the host it may call. */
    host?: AgentHostBridgeSpec;
  };
}

/** What starts a worker's work. */
export interface AgentTriggerSpec {
  type: 'schedule' | 'event' | 'once';
  cron: string;
  event: string;
  at: string;
  description: string;
  prompt: string;
}

export interface AgentCriterionSpec {
  name: string;
  kind: 'metric' | 'noul' | 'choice' | 'score';
  weight: number;
  instructions: string;
  options: string[];
  direction: 'higher' | 'lower';
  measure: '' | 'pass_rate' | 'cost_per_task' | 'seconds_per_task';
}

export interface AgentScenarioSpec {
  name: string;
  weights: Record<string, number>;
}

/** What a decision agent decides. */
export interface AgentDecisionSpec {
  question: string;
  alternatives: string[];
  criteria: AgentCriterionSpec[];
  minConfidence: number;
  scenarios: AgentScenarioSpec[];
  decisionModel: string;
}

/** A document of its `contents`, as Datalayer publishes it with the agent. */
export interface AgentSampleDocumentSpec {
  /** The document, as its `contents` names it. */
  name: string;
  /** The file it is given as, in a sandbox: `price-list.csv`. */
  file: string;
  /** What it holds. */
  text: string;
}

/** An alternative a decision is tried on, and what is known about it. */
export interface AgentSampleAlternativeSpec {
  name: string;
  /** What is known about it: the text its typed questions are asked on. */
  evidence: string;
  /** What each metric criterion found for it, by the criterion's name. */
  metrics: Record<string, number>;
}

/**
 * What it is tried on before it is anybody's: published
 * with it by Datalayer, read only — what a visitor without an account
 * computes from, or decides on, in the browser.
 */
export interface AgentSamplesSpec {
  documents: AgentSampleDocumentSpec[];
  alternatives: AgentSampleAlternativeSpec[];
}

/** How a custom UI shows a value it reads (`agents/plugins/custom-ui`). */
export type CustomUiFormat = 'text' | 'number' | 'money' | 'percent' | 'date';

/** A field of a custom message card: a label and the value at `path` of the tool's result. */
export interface CustomUiField {
  label: string;
  /** A dotted path into the tool's result: `total`, `invoice.amount`, `items.0.name`. */
  path: string;
  format?: CustomUiFormat;
}

/**
 * A button of a custom message card: the turn it sends in the person's
 * name, each `{{path}}` filled from the tool's result as plain text.
 */
export interface CustomUiAction {
  label: string;
  send: string;
}

/**
 * A UI plugin a builder defines in the Studio, without code: data only,
 * drawn by the generic plugin of its kind (`agents/plugins/custom-ui`).
 *
 * - `message`: a card shown with `tool`'s result, its `fields` and `actions`;
 * - `button`: a button at its `placement` that sends `send` as the person's turn;
 * - `indicator`: a chip at its `placement` with the value at `path` of `tool`'s latest result.
 */
export interface CustomUi {
  /** `^[a-z][a-z0-9-]{1,47}$`, unique within the agent. */
  id: string;
  kind: 'message' | 'button' | 'indicator';
  /** 1 to 60 characters. */
  name: string;
  /** Message and indicator: the tool whose result it reads (required for those). */
  tool?: string;
  /** Message: up to 12. */
  fields?: CustomUiField[];
  /** Message: up to 3. */
  actions?: CustomUiAction[];
  /** Button and indicator: an octicon of `CUSTOM_UI_ICONS`. */
  icon?: string;
  /** Button: the turn it sends (required), up to 2000 characters, no `{{}}`. */
  send?: string;
  /** Indicator: the value it shows (required). */
  path?: string;
  /** Indicator: how it shows it. */
  format?: CustomUiFormat;
  /** Button and indicator: `header` by default for an indicator, `toolbar` for a button. */
  placement?: 'header' | 'toolbar' | 'footer';
}

/**
 * An agent (`agentspecs/agents`): the Agentspec. An agent with an interface,
 * rules, tests and a place to run — a chat, a widget, a decision or a worker.
 * It stands alone: Guards, Gates and a Track are optional, under `checks`.
 * In the generated catalogue it carries its layout, and what it names that
 * is not enabled (`setup`).
 */
export interface AgentSpec {
  /** The version of the spec itself: `agent/v1`. */
  schema: string;
  id: string;
  version: string;
  name: string;
  kind: AgentKind;
  description: string;
  /** What it does, in one line. */
  tagline: string;
  owner: string;
  /** The agent it extends, `id` or `id:version`; empty when it extends none. */
  extends: string;
  /** What it is told; what the agent it extends is told when empty. */
  systemPrompt: string;
  /** Said after the system prompt of the agent it extends. */
  systemPromptAppend: string;
  model: string;
  skills: string[];
  /** Backend tools (agentspecs/backend-tools) it adds to the agent it extends'. */
  backendTools: string[];
  /** The page's tools it calls (agentspecs/frontend-tools). */
  frontendTools: string[];
  /** Tools of its own, written in its code. */
  codeTools: AgentCodeToolSpec[];
  /**
   * What it answers when called, as an OpenAPI 3.1 document (agentspecs checks
   * it): its MCP tools, REST endpoints and PAP operations (`x-pap`). Absent: one
   * operation, `ask`.
   */
  openapi?: Record<string, unknown>;
  /** The Frames it works under. */
  context: string[];
  /** The documents and datasets it answers from. */
  contents: string[];
  /** The MCP servers it reaches, each with its access, in whose name and the tools it may use. */
  mcpServers: AgentConnectionSpec[];
  /**
   * The agent protocols it speaks, ids of `agentspecs/protocols`: its `pap`, `pact` and `a2a` blocks are refused unless their protocol
   * is listed, and a planned one only while it is not offered.
   */
  protocols: string[];
  /** Its UI plugins, each with the renderer it is exposed through, when it is (R8). */
  ui: UiChoice[];
  /** The UI plugins its builder defined in the Studio, without code: at most 12. */
  customUi?: CustomUi[];
  /** Personal Agent Protocol; absent, the agent has none. */
  pap?: AgentPapSpec;
  /** PACT: the businesses it asks for each person. */
  pact?: AgentPactSpec;
  /** UCP and ACP: the merchants it shops at for each person. */
  commerce?: AgentCommerceSpec;
  /** Signed fetch: the sites it reads pages of, each request signed. */
  signedFetch?: AgentSignedFetchSpec;
  /** One of a pair of examples: a PACT business, or the personal agent that asks it. */
  pair?: AgentPairSpec;
  /** A2A: the extensions its Agent Card advertises. */
  a2a?: AgentA2ASpec;
  rules: AgentRuleSpec[];
  permissions: AgentPermissionsSpec;
  interface: AgentInterfaceSpec;
  /** What it says first. */
  welcomeMessage: string;
  /** What it offers to ask before the first message. */
  suggestions: AgentSuggestionSpec[];
  /** Its voice: off unless said. */
  voice: AgentVoiceSpec;
  evals: AgentEvalsSpec;
  record: AgentRecordSpec;
  checks: AgentChecksSpec;
  deployment: AgentDeploymentSpec;
  /** For a worker: what it works toward. */
  goal: string;
  triggers: AgentTriggerSpec[];
  memory: string;
  notifications: string[];
  decision?: AgentDecisionSpec;
  /** What it is tried on before it is anybody's, published with it. */
  samples: AgentSamplesSpec;
  /** What it names that is not enabled today, in sentences. */
  setup: string[];
  enabled: boolean;
  /** Whether a gallery lists it. */
  listed: boolean;
  /** Whether it is one of the examples the Studio lists to start from. */
  example: boolean;
  /**
   * Why it is not offered today, in a sentence its page shows: said when
   * `enabled` is false, and only then (empty otherwise).
   */
  unavailableBecause: string;
  tags: string[];
  icon?: string;
  /** Its face: one emoji, shown wherever the agent appears. */
  emoji: string;
  /**
   * Its avatar, by name: a drawing of the set people choose theirs from on
   * their profile. Empty, its emoji stands for it.
   */
  avatar: string;
  /** Its banner, by name, from the same profile's set. Empty, its id seeds one. */
  banner: string;
  /**
   * What it is, as one Markdown document, for a page that presents it beside
   * its conversation: what a host's plugin draws in the workspace's left
   * panel (`AgentSlots.leftPanel`). A paragraph, a bullet list of what it
   * does, a note wholly in emphasis, and a paragraph of links for its
   * actions, the main one in bold. Unsaid or empty, nothing is presented.
   */
  presentation?: string;
  /**
   * The attributes it says `null` (YAML `null`, `~`): what its agent says of
   * them is reset, not inherited (`mergeAgentOntoExtended`). Read from its
   * document, written back as `null`. agentspecs' `AgentSpec.resets`.
   */
  resets?: string[];
  /**
   * What its lists say of the lists of the agent it extends, by field:
   * `!replace` (start from nothing) or `!remove <ref>`. Read from its
   * document, written back first in each list.
   */
  directives?: Record<string, string[]>;
  /**
   * The keys it says over the agent it extends, by their name in the spec:
   * written back even at their default, since over another agent a default
   * still says something.
   */
  explicit?: string[];
  /**
   * What it says of how it runs that a page does not edit — its harness,
   * codemode, policy, identity, optional servers… — by its key in the spec,
   * kept as written.
   */
  runSettings?: Record<string, unknown>;
}

/**
 * agent-shield's firewall rules for an agent's runtime (`policy.shield`).
 * `egress`: '*' alone (any public address), or exact hosts, host:port, IPv4
 * addresses and CIDRs with an optional port; `ingress`: 'platform' (the
 * default), '*', or addresses and CIDRs with the agent's port.
 */
export interface AgentShieldFirewall {
  egress?: string[];
  ingress?: string[];
}

/** An agent's own ask of the Shield. */
export interface AgentPolicy {
  shield?: AgentShieldFirewall;
}

/**
 * Whether the pickers offer an agent: the catalogue enables it and does not
 * keep it out (`listed: false`).
 */
export const isAgentspecOffered = (
  spec: Pick<Agentspec, 'enabled' | 'listed'> | undefined | null,
): boolean => spec?.enabled === true && spec.listed !== false;

/**
 * What an agent starts without (agentspecs 0.0.188): MCP servers and skills of its own, by id without version. One whose
 * secrets are not set up is left out, and the agent told which, instead of
 * holding the start back; of each group of `atLeastOne`, one must be set up.
 */
export interface AgentspecOptional {
  mcpServers: string[];
  skills: string[];
  /**
   * Backend tools set up by an account the person links in Settings
   * (`linkedAccounts`, agentspecs 0.0.189): the posting tools of
   * datalayer-social, left out while that account is not linked.
   */
  backendTools?: string[];
  atLeastOne: string[][];
}

/** A component of an agent: one of its MCP servers, skills or backend tools. */
export type AgentspecComponentKind = 'mcpServer' | 'skill' | 'backendTool';

const componentIdOf = (ref: string): string => String(ref ?? '').split(':')[0];

/** Whether the agent starts without this MCP server, skill or backend tool when it is not set up. */
export const isAgentspecComponentOptional = (
  spec: Pick<Agentspec, 'optional'> | undefined | null,
  kind: AgentspecComponentKind,
  id: string,
): boolean => {
  const listed =
    kind === 'mcpServer'
      ? spec?.optional?.mcpServers
      : kind === 'skill'
        ? spec?.optional?.skills
        : spec?.optional?.backendTools;
  return (listed ?? []).includes(componentIdOf(id));
};

/**
 * The groups of an agent's optional components none of which is set up:
 * each names its members by id. `isSetUp` says whether one is, by id.
 */
export const unmetAgentspecGroups = (
  spec: Pick<Agentspec, 'optional'> | undefined | null,
  isSetUp: (id: string) => boolean,
): string[][] =>
  (spec?.optional?.atLeastOne ?? []).filter(
    group => !group.some(id => isSetUp(componentIdOf(id))),
  );

export interface Agentspec {
  /** Unique agent identifier */
  id: string;
  /** What it is: a chat, a widget, a decision or a worker. */
  kind?: AgentKind;
  /** Version */
  version?: string;
  /** Display name for the agent */
  name: string;
  /** Agent description */
  description: string;
  /** System prompt for the agent */
  systemPrompt?: string;
  /** System prompt addons when codemode is enabled */
  systemPromptCodemodeAddons?: string;
  /** Tags for categorization */
  tags: string[];
  /** Domain used to group agents in the gallery */
  domain?: string;
  /** Whether the agent is enabled */
  enabled: boolean;
  /**
   * Whether the pickers offer the agent (the new agent page, the chats, the
   * assign menu, `agent`'s pickers), true unless said: an enabled agent that is
   * not listed runs by id and as a default, without being offered.
   */
  listed?: boolean;
  /**
   * What the agent starts without (agentspecs 0.0.188): its MCP servers and
   * skills, by id, left out when their secrets are not set up, and groups of
   * which one must be.
   */
  optional?: AgentspecOptional;
  /** AI model identifier to use for this agent */
  model?: string;
  /**
   * Other models of the catalogue this agent may be switched to, beside its
   * `model`. The runtime offers those of them its inference serves.
   */
  modelAdditionals?: string[];
  /** Inference provider routing strategy */
  inferenceProvider?: 'local' | 'datalayer';
  /** MCP servers used by this agent */
  mcpServers: MCPServer[];
  /** Skills available to this agent */
  skills: SkillSpec[];
  /** Backend tools available to this agent: they run on the runtime */
  backendTools?: BackendToolSpec[];
  /** Disable tool approvals for this spec (default: false). */
  disableToolApprovals?: boolean;
  /** Frontend tool sets available to this agent */
  frontendTools?: FrontendToolSpec[];
  /** Bindings of backend tools to frontend renderers (tool name + css) */
  frontendRenderTools?: FrontendRenderToolSpec[];
  /** Runtime environment name for this agent */
  environmentName: string;
  /** Icon identifier or URL for the agent */
  icon?: string;
  /** Emoji identifier for the agent */
  emoji?: string;
  /** Its colour: a name of the palette (`teal`, `indigo`…), drawn in the theme's value for it, or a hex where no name fits (`resolvePaletteColor`, primer-addons) */
  color?: string;
  /** What it does on its own, in one line: under its name in a list of agents. */
  tagline?: string;
  /**
   * What it is, as one Markdown document, for a page that presents it: a
   * paragraph, a bullet list of what it does, links for where to read more.
   */
  presentation?: string;
  /** Chat suggestions to show users what this agent can do */
  suggestions?: AgentSuggestion[];
  /** Welcome message shown when agent starts */
  welcomeMessage?: string;
  /** Path to Jupyter notebook to show on agent creation */
  welcomeNotebook?: string;
  /** Path to Lexical document to show on agent creation */
  welcomeDocument?: string;
  /**
   * Which agent framework runs this agent's loop.
   *
   * `pydantic-ai` (the default) runs it server-side in the agent runtime;
   * `vercel-ai` runs it in the browser with the Vercel AI SDK, for an agent
   * that has to work with no server behind it. Distinct from `protocol`,
   * which says how a client and an agent talk rather than what runs the loop.
   */
  harness?: string;
  /**
   * What runs and hosts this agent.
   *
   * `datalayer` (the default) is a Datalayer agent runtime, from the
   * platform's pools or on your own machine; `kagent` is Kagent, a Kubernetes
   * control plane for agents: a Kagent Agent (an AgentTemplate and a Harness
   * running `agent-runtimes serve --target kagent`), reached through Kagent's
   * A2A gateway at `/agents/{namespace}/{name}`, each conversation a session
   * actor of Agent Substrate, suspended when idle and resumed on the next
   * message; `agentcore` is Amazon Bedrock AgentCore Runtime in the AWS
   * account of the organization that launches it. The spec's engine is the
   * default a launch may override (`runtime_engine` on `POST /runtimes`).
   * Distinct from `harness`, which says which agent program turns the loop;
   * `kagent` and `agentcore` run `pydantic-ai` only.
   */
  runtimeEngine?: RuntimeEngine;
  /** Sandbox variant to use for this agent (e.g. 'eval', 'jupyter-server', 'kaggle'). */
  sandboxVariant?: string;
  /** User-facing objective for the agent */
  goal?: string;
  /**
   * What work this agent can be delegated.
   *
   * `protocol` below says how a client and an agent talk; this says what it
   * is worth handing the agent. Ids come from a closed vocabulary, because
   * `agents.discover --capability notebook.validate` has to match something
   * and free text does not: two specs saying "analysis" and "analyse"
   * describe the same work and find each other never.
   *
   * Deliberately not called `capabilities`: that name is already taken on
   * this type for pydantic-ai capability configurations, which are runtime
   * behaviours attached to an agent rather than work handed to it.
   */
  delegable?: AgentCapability[];
  /** How a page reaches it: 'ag-ui', 'acp', 'a2a' or 'vercel-ai'. */
  transport?: string;
  /**
   * The agent protocols it speaks, ids of `agentspecs/protocols`. `transport` says how a page reaches it; this, what it speaks to the world.
   */
  protocols?: string[];
  /** Its UI plugins, each with the renderer it is exposed through, when it is (R8). */
  ui?: UiChoice[];
  /** The UI plugins its builder defined in the Studio, without code: at most 12. */
  customUi?: CustomUi[];
  /** What starts it without a person: each trigger (type, cron, event source, prompt). */
  triggers?: AgentTriggerConfig[];
  /** Model configuration (temperature, max_tokens) */
  modelConfig?: AgentModelConfig;
  /** MCP server tool configurations with approval settings */
  mcpServerTools?: AgentMCPServerToolConfig[];
  /** The agent's guardrails: the budgets and limits the runtime enforces. */
  guardrails?: AgentGuardrail[];
  /** How it is verified: the share of cases that has to pass, its cases and its suites. */
  evals?: AgentspecEvals;
  /** Codemode configuration (enabled, token_reduction, speedup) */
  codemode?: AgentCodemodeConfig;
  /** Output configuration (type/formats, template) */
  output?: AgentOutputConfig;
  /** Advanced settings (cost_limit, time_limit, max_iterations, validation) */
  advanced?: AgentAdvancedConfig;
  /** Conversation checkpoints: auto-snapshots of the history, with tools to save, list and rewind. */
  checkpoints?: AgentCheckpointsConfig;
  /** Authorization policy */
  authorizationPolicy?: string;
  /** The agent's own ask of the Shield: its firewall rules under `shield`. */
  policy?: AgentPolicy;
  /** Where it sends what it notifies (email, slack). */
  notificationAddresses?: AgentNotificationConfig;
  /** Memory backend identifier (e.g., 'ephemeral', 'mem0', 'memu', 'simplemem') */
  memory?: string;
  /**
   * How the agent decides: a decisions spec of the catalogue, `id:version`
   * (e.g. 'jev:0.0.1'). Only an agent that names one decides; it brings the
   * `decide` backend tool, asked of that spec's model.
   */
  decider?: string;
  /** Pre-launch hooks (package installs and sandbox code). */
  preHooks?: {
    packages?: string[];
    sandbox?: string | string[];
  };
  /** Post-stop hooks (sandbox cleanup code). */
  postHooks?: {
    sandbox?: string | string[];
  };
  /** Per-tool-call hooks (authorization/audit integration). */
  toolHooks?: Record<string, any>;
  /** JSON schema for launch-time parameter values. */
  parameters?: Record<string, any>;
  /** Subagent delegation configuration. */
  subagents?: SubAgentsConfig;
  /**
   * Its voice, for an agent that is not an agent:
   * the fields an Agentspec says under `interface.voice`; absent when unsaid.
   */
  voice?: AgentVoiceSpec;
  /**
   * Who it acts as: an Identity of the catalogue (`agentspecs/identities`),
   * `id` or `id:version`; absent when unsaid (the platform's default).
   */
  identity?: string;
}

/**
 * Where a subagent reached over A2A lives, or how to launch it.
 *
 * Either `url` names an agent already running, or the subagent's `ref` names
 * the agentspec to launch one from — on the local agent-runtimes server when
 * the parent runs locally and on a Datalayer runtime when it runs in the
 * cloud (`launch: 'auto'`, the default), or on one of those explicitly.
 */
export interface A2ASubagentConfig {
  /** JSON-RPC endpoint of an A2A agent already running. */
  url?: string;
  /** Where to launch the agent named by `ref`. */
  launch?: 'local' | 'cloud' | 'auto';
  /** Runtime environment for a cloud launch. */
  environment?: string;
}

/**
 * Configuration for a subagent within an agent specification.
 */
export interface SubAgentspecConfig {
  /** Unique identifier for the subagent */
  name: string;
  /** Brief description shown to the parent agent */
  description: string;
  /**
   * System prompt for the subagent. Optional when `ref` names an agentspec to
   * take it from.
   */
  instructions?: string;
  /**
   * An agentspec this subagent *is*, as `<id>:<version>`.
   *
   * A specialist defined once and referenced by many parents, rather than its
   * instructions copy-pasted into each — which is how they drift apart.
   */
  ref?: string;
  /**
   * Reach this subagent over A2A, as a separate agent, instead of running it
   * inside the parent's process.
   */
  a2a?: A2ASubagentConfig;
  /** LLM model to use (defaults to parent agent's model) */
  model?: string;
  /** Whether the subagent can ask the parent for clarification */
  canAskQuestions?: boolean;
  /** Maximum questions the subagent may ask per task */
  maxQuestions?: number;
  /** Default execution mode preference */
  preferredMode?: 'sync' | 'async' | 'auto';
  /** Typical task complexity hint for auto-mode selection */
  typicalComplexity?: 'simple' | 'moderate' | 'complex';
  /** Whether this subagent typically needs user context */
  typicallyNeedsContext?: boolean;
}

/**
 * Top-level subagents configuration for an agent specification.
 */
export interface SubAgentsConfig {
  /** List of subagent configurations */
  subagents: SubAgentspecConfig[];
  /** Default model for subagents that don't specify one */
  defaultModel?: string;
  /** Include a general-purpose fallback subagent */
  includeGeneralPurpose?: boolean;
  /** Maximum depth for nested subagent delegation (0 = no nesting) */
  maxNestingDepth?: number;
}
