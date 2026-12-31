/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/// <reference types="vite/client" />

import type { ExampleRuntimeTarget } from './utils/runtimeTargetStore';

export type ExampleLoader = () => Promise<{ default: React.ComponentType }>;

export interface ExampleEntry {
  id: string;
  title: string;
  description: string;
  tags: string[];
  loader: ExampleLoader;
  /**
   * The header's runtime targets this example cannot run on, each with why:
   * shown disabled in the header's selector, the reason in its tooltip. The
   * selector is on every example's header; none listed, every target is
   * offered.
   */
  unavailableTargets?: Partial<Record<ExampleRuntimeTarget, string>>;
}

const DISPLAY_NAME_EXCEPTIONS: [RegExp, string][] = [
  [/\bAg Ui\b/g, 'AG-UI'],
  [/\bA2 Ui\b/g, 'A2UI'],
  [/\bA2 A\b/g, 'A2A'],
  [/\bPap\b/g, 'PAP'],
  [/\bUcp\b/g, 'UCP'],
  [/\bCopilot Kit\b/g, 'CopilotKit'],
  [/\bGen Ui\b/g, 'Gen UI'],
  [/\bM C P\b/g, 'MCP'],
  [/\bMcp\b/g, 'MCP'],
  [/\bQr\b/g, 'QR'],
  [/\bOtel\b/g, 'OTEL'],
  [/\bAgentspecs\b/g, 'Agent Specifications'],
  // The document editor is Lexical underneath; the examples are about the
  // document.
  [/\bLexical\b/g, 'Document'],
  // The scenes of the catalogue are agents at work together.
  [/^Scenes$/, 'Agent Scenes'],
];

function humanizeExampleName(name: string): string {
  let result = name
    .replace(/Example$/, '')
    .replace(/([A-Z])/g, ' $1')
    .replace(/^\s+/, '')
    .trim();
  for (const [pattern, replacement] of DISPLAY_NAME_EXCEPTIONS) {
    result = result.replace(pattern, replacement);
  }
  return result;
}

function inferTags(id: string): string[] {
  const tags = new Set<string>(['example']);
  if (id.startsWith('Agent')) tags.add('agent');
  if (id.startsWith('AgUi')) tags.add('ag-ui');
  if (id.startsWith('A2Ui')) tags.add('a2ui');
  if (id.startsWith('AgentA2A')) tags.add('a2a');
  if (id.startsWith('Poppy')) tags.add('poppy');
  if (id.includes('Notebook')) tags.add('notebook');
  if (id.includes('Lexical') || id.includes('Document')) tags.add('document');
  if (id.includes('Chat')) tags.add('chat');
  if (id.startsWith('Avatar')) tags.add('avatar');
  if (id.includes('Sandbox')) tags.add('sandbox');
  if (id.includes('Monitoring') || id.includes('Otel'))
    tags.add('observability');
  if (id.includes('Skills')) tags.add('skills');
  if (id.includes('Subagent')) tags.add('subagents');
  if (id.includes('MCP') || id.startsWith('McpApps')) tags.add('mcp');
  return Array.from(tags);
}

function makeEntry(
  id: string,
  loader: ExampleLoader,
  description: string,
  tags?: string[],
  unavailableTargets?: ExampleEntry['unavailableTargets'],
): ExampleEntry {
  return {
    id,
    title: humanizeExampleName(id),
    description,
    tags: tags ?? inferTags(id),
    loader,
    ...(unavailableTargets ? { unavailableTargets } : {}),
  };
}

/** Why an `Agent` has no Browser target. */
const AI_APPLICATION_RUNS_ON =
  'An Agent runs on an agent-runtimes server (Local) or a Datalayer runtime.';

/**
 * Central examples registry. Keep all example definitions in this list so
 * the header dropdown and the home cards always stay in sync.
 */
export const EXAMPLE_ENTRIES: ExampleEntry[] = [
  makeEntry(
    'HomeExample',
    () => import('./HomeExample'),
    'Browse all available examples with search and quick navigation.',
    ['home', 'navigation'],
  ),
  makeEntry(
    'A2UiComponentsGalleryExample',
    () => import('./A2UiComponentsGalleryExample'),
    'Consolidated A2UI components gallery with Primer-themed color modes.',
  ),
  makeEntry(
    'A2UiContactCardExample',
    () => import('./A2UiContactCardExample'),
    'A2UI example rendering contact card interactions.',
  ),
  makeEntry(
    'A2UiRestaurantExample',
    () => import('./A2UiRestaurantExample'),
    'A2UI restaurant flow example.',
  ),
  makeEntry(
    'A2UiViewerExample',
    () => import('./A2UiViewerExample'),
    'A2UI viewer integration example.',
  ),
  makeEntry(
    'A2UiJupyterOutputExample',
    () => import('./A2UiJupyterOutputExample'),
    'One Jupyter execution shown twice: raw kernel outputs, and the A2UI surface the server converter makes of them.',
  ),
  makeEntry(
    'A2UiAgentExample',
    () => import('./A2UiAgentExample'),
    'A2UI Agent with built-in chat component and Python A2UI UI plugin surface.',
  ),
  makeEntry(
    'AgUiAgenticExample',
    () => import('./AgUiAgenticExample'),
    'AG-UI agentic workflow example.',
  ),
  makeEntry(
    'AgUiBackendToolRenderingExample',
    () => import('./AgUiBackendToolRenderingExample'),
    'AG-UI backend tool rendering example.',
  ),
  makeEntry(
    'AgUiHaikuGenUiExample',
    () => import('./AgUiHaikuGenUiExample'),
    'AG-UI generative UI Haiku example.',
  ),
  makeEntry(
    'AgUiHumanInTheLoopExample',
    () => import('./AgUiHumanInTheLoopExample'),
    'AG-UI human-in-the-loop approvals example.',
  ),
  makeEntry(
    'AgUiSharedStateExample',
    () => import('./AgUiSharedStateExample'),
    'AG-UI shared state synchronization example.',
  ),
  makeEntry(
    'AgUiToolsBasedGenUiExample',
    () => import('./AgUiToolsBasedGenUiExample'),
    'AG-UI tool-based generative UI example.',
  ),
  makeEntry(
    'AgentspecsExample',
    () => import('./AgentspecsExample'),
    'Configure and run agents from specs and transports.',
  ),
  makeEntry(
    'NotebookPageAgent',
    () => import('./NotebookPageAgent'),
    'A notebook as a page: floating prompt on top, a team of agents working in it.',
  ),
  makeEntry(
    'DocumentPageAgent',
    () => import('./DocumentPageAgent'),
    'A document as a page: floating prompt on top, an agent writing in it.',
  ),
  makeEntry(
    'AgentDecksExample',
    () => import('./AgentDecksExample'),
    'A deck beside the chat: the decks plugin in the Agent workspace, and an agent that writes presentations as data.',
  ),
  makeEntry(
    'CellExample',
    () => import('./CellExample'),
    'Simple cell example.',
  ),
  makeEntry(
    'AvatarExample',
    () => import('./AvatarExample'),
    'The floating assistant: the chat as a character on the page.',
  ),
  makeEntry(
    'VoiceChatExample',
    () => import('./VoiceChatExample'),
    'A voice chat with the floating assistant: push-to-talk heard in the page, answers read aloud by the speech service, the mouth moving with the sound.',
  ),
  makeEntry(
    'AvatarGalleryExample',
    () => import('./AvatarGalleryExample'),
    'Every representation of the floating assistant: each character in each state, its balloon, light and dark, still or moving, one at a time or as a grid.',
  ),
  makeEntry(
    'ChatCustomExample',
    () => import('./ChatCustomExample'),
    'Custom chat experience composition example.',
  ),
  makeEntry(
    'ChatExample',
    () => import('./ChatExample'),
    'Baseline chat integration example.',
  ),
  makeEntry(
    'ChatStandaloneExample',
    () => import('./ChatStandaloneExample'),
    'Standalone chat component usage example.',
  ),
  makeEntry(
    'CopilotKitLexicalExample',
    () => import('./CopilotKitLexicalExample'),
    'CopilotKit integration with the document editor.',
  ),
  makeEntry(
    'CopilotKitNotebookExample',
    () => import('./CopilotKitNotebookExample'),
    'CopilotKit integration with notebook workflows.',
  ),
  makeEntry(
    'AgentCheckpointsExample',
    () => import('./AgentCheckpointsExample'),
    'Conversation checkpoints of an agent: saved, listed, rewound to.',
  ),
  makeEntry(
    'AgentSessionsExample',
    () => import('./AgentSessionsExample'),
    'Several sessions on one agent: the pane beside its chat — new, switch, rename, fork, export, delete — each addressed <AGENT_ULID>:<SESSION_ULID>.',
    ['example', 'agent', 'sessions', 'conversation', 'fork'],
  ),
  makeEntry(
    'AgentCompactionExample',
    () => import('./AgentCompactionExample'),
    'Set a context token budget and watch history compaction summarize older messages, with live from/to token and timing details.',
    ['example', 'agent', 'compaction', 'context', 'tokens'],
  ),
  makeEntry(
    'AgentCodemodeExample',
    () => import('./AgentCodemodeExample'),
    'Code mode execution and tool orchestration example.',
  ),
  makeEntry(
    'AgentCodeSandboxesExample',
    () => import('./AgentCodeSandboxesExample'),
    'Launch sandbox-variant agent specs and compare code execution across backends.',
    ['example', 'agent', 'sandbox', 'codemode'],
  ),
  makeEntry(
    'AgentDecideExample',
    () => import('./AgentDecideExample'),
    'Decide: typed decisions asked of Jev — yes or no, a choice, a score — from the chat, where the agent calls decide, and from the floating assistant’s Ask a decision.',
    ['example', 'agent', 'app', 'decisions', 'jev', 'assistant'],
  ),
  makeEntry(
    'AgentEvalsExample',
    () => import('./AgentEvalsExample'),
    'Evaluation workflows for agent outputs.',
  ),
  makeEntry(
    'AgentGuardrailsExample',
    () => import('./AgentGuardrailsExample'),
    'Guardrails and safety checks for agent runs.',
  ),
  makeEntry(
    'AgentHooksExample',
    () => import('./AgentHooksExample'),
    'Pre-hooks and post-hooks lifecycle execution example.',
  ),
  makeEntry(
    'AgentInferenceProviderExample',
    () => import('./AgentInferenceProviderExample'),
    'Switch local and datalayer inference providers with live low-level provider events.',
    ['example', 'agent', 'inference', 'provider', 'runtime'],
  ),
  makeEntry(
    'AgentUiExample',
    () => import('./AgentUiExample'),
    'An extensible AI agent: Agent with an Agentspec written in the page or named from the catalogue, run where the header says (Local or Datalayer), composed of the chat, the plugins manager (the plug button in its footer, which lists every plugin it runs), the presentation plugin and a plugin of its own in the title bar and the right panel.',
    ['example', 'app', 'ai-application', 'plugins', 'extensible'],
    { browser: AI_APPLICATION_RUNS_ON },
  ),
  makeEntry(
    'AgentWorkspaceExample',
    () => import('./AgentWorkspaceExample'),
    'The Agent workspace: a blank shell, with the chat, the editors and the plugin list all contributed as plugins.',
    // Its sandbox follows the header's target: its own switch is left out.
    ['example', 'agent', 'workspace', 'sandbox'],
  ),
  makeEntry(
    'AgentComputerExample',
    () => import('./AgentComputerExample'),
    'An agent beside its computer: what its agent ran on its sandbox, its files, and Take over and Hand back (R-23).',
    ['example', 'agent', 'app', 'computer', 'sandbox'],
    {
      browser:
        'Its computer is a sandbox on a server: its browser, files and shell cannot run in this page.',
    },
  ),
  makeEntry(
    'ScenesExample',
    () => import('./ScenesExample'),
    'The scenes of the catalogue in tabs — Sales & Accounting, Month-end Close, Crop Monitoring, Disaster Assessment — each its graph and transcript, its cues as suggestions, played against the local servers (A-15).',
    ['example', 'agent', 'scenes', 'a2a', 'agentspecs', 'team'],
  ),
  makeEntry(
    'AgentShellExample',
    () => import('./AgentShellExample'),
    'The Agent shell at its most naked: a blank canvas, a floating draggable prompt, and an editor selector in the corner — none, notebook or document.',
    ['example', 'agent', 'shell', 'prompt', 'editors'],
  ),
  makeEntry(
    'AgentStrategyExample',
    () => import('./AgentStrategyExample'),
    'Define and launch an agent reasoning strategy (a control loop: observe/think/act/evaluate) over a live notebook, driven by generic strategy specs.',
    ['example', 'agent', 'strategy', 'notebook', 'agentspecs'],
  ),
  makeEntry(
    'AgentToolApprovalsExample',
    () => import('./AgentToolApprovalsExample'),
    'Tool approval workflows and manual decisions.',
  ),
  makeEntry(
    'AgentMemoryExample',
    () => import('./AgentMemoryExample'),
    'Memory-aware conversation and retrieval example.',
  ),
  makeEntry(
    'AgentSkillsExample',
    () => import('./AgentSkillsExample'),
    'Skills discovery, execution, and monitoring example.',
  ),
  makeEntry(
    'AgentMCPExample',
    () => import('./AgentMCPExample'),
    'MCP servers and toolset integration example.',
  ),
  makeEntry(
    'AgentOtelExample',
    () => import('./AgentOtelExample'),
    'OpenTelemetry instrumentation and traces example.',
  ),
  makeEntry(
    'AgentCodeSandboxExample',
    () => import('./AgentCodeSandboxExample'),
    'Sandbox execution variants and context controls.',
  ),
  makeEntry(
    'AgentMonitoringExample',
    () => import('./AgentMonitoringExample'),
    'Runtime monitoring and live metrics example.',
  ),
  makeEntry(
    'AgentSubagentsExample',
    () => import('./AgentSubagentsExample'),
    'Multi-agent delegation with the in-repo subagents capability.',
  ),
  makeEntry(
    'AgentA2AExample',
    () => import('./AgentA2AExample'),
    'Delegation to separate agents over the A2A protocol, launched locally or on Datalayer runtimes.',
  ),
  makeEntry(
    'AgentA2ATeamExample',
    () => import('./AgentA2ATeamExample'),
    'Two agents as a team over A2A: Sales in the browser (@a2a-js/sdk) asks Accounting on a runtime (fasta2a, Odoo read only), each an Office Assistant character.',
  ),
  makeEntry(
    'ProtocolSignedRequestsExample',
    () => import('./ProtocolSignedRequestsExample'),
    'Web Bot Auth in the browser: a key made in the page signs a request — its three headers and the signature base — verified, then a replay and a changed path refused.',
  ),
  makeEntry(
    'ProtocolUcpCheckoutExample',
    () => import('./ProtocolUcpCheckoutExample'),
    'A UCP checkout at a test store in the page: the exact purchase proposed, approved on a card once, bought once.',
  ),
  // MCP Apps: the apps MCP servers ship with their tools, drawn in a sandbox.
  makeEntry(
    'McpAppsHostExample',
    () => import('./McpAppsHostExample'),
    "A host of MCP Apps with no model: lists the apps of an agent's MCP servers, calls the tool picked with the input typed and draws its app in a sandboxed frame. Needs `npm run server:mcp-apps-sandbox`.",
  ),
  makeEntry(
    'McpAppsBasicExample',
    () => import('./McpAppsBasicExample'),
    'A chat whose agent has an MCP server with an app: the server time, with buttons that call the tool again, say something in the conversation and open a link. Needs `npm run server:mcp-apps-sandbox`.',
  ),
  makeEntry(
    'McpAppsQrExample',
    () => import('./McpAppsQrExample'),
    "A chat whose agent turns a text or a link into a QR code, drawn by its MCP server's app in the conversation. Needs `npm run server:mcp-apps-sandbox`.",
  ),
  makeEntry(
    'McpAppsSystemMonitorExample',
    () => import('./McpAppsSystemMonitorExample'),
    'A chat whose agent shows a live system monitor: an app that polls a tool its MCP server offers to the app alone. Needs `npm run server:mcp-apps-sandbox`.',
  ),
  makeEntry(
    'McpAppsMapExample',
    () => import('./McpAppsMapExample'),
    'A chat whose agent shows a place on a map: an app that loads a library and map tiles from the origins its page declares. Needs `npm run server:mcp-apps-sandbox`.',
  ),
  makeEntry(
    'McpAppsBudgetExample',
    () => import('./McpAppsBudgetExample'),
    "A chat whose agent opens a budget allocator: the app of a TypeScript MCP server, drawn from the tool's structured result. Needs `npm run server:mcp-apps-sandbox`.",
  ),
  // The Shield: a native agent behind it, and its policy's types.
  makeEntry(
    'ShieldHarnessExample',
    () => import('./ShieldHarnessExample'),
    'A native agent behind the Shield in the web chat: its changes as diffs, its commands as terminals, what a rule asks first in the approval banner. Needs `python examples/shield/harness_on_the_runtime.py --serve` (the fake agent, no key).',
    ['example', 'shield', 'harness', 'acp', 'ag-ui', 'chat'],
  ),
  makeEntry(
    'ShieldPolicyExample',
    () => import('./ShieldPolicyExample'),
    'The Shield’s policy from TypeScript: an organization’s document typed by @datalayer/agent-shield, what it decides by class, the tool kinds classed, the limits soft then hard, decisions in describeDecision’s words.',
    ['example', 'shield', 'policy'],
  ),
  makeEntry(
    'PoppyCompanyDiscoveryExample',
    () => import('./PoppyCompanyDiscoveryExample'),
    'Validate a PAP company document and reduce it to the public capabilities safe for an agent or UI.',
  ),
  makeEntry(
    'PoppyAgentIdentityExample',
    () => import('./PoppyAgentIdentityExample'),
    'Verify personal-agent client metadata and signing policy without exposing JWK coordinates.',
  ),
  makeEntry(
    'PoppyAuthorizationBoundaryExample',
    () => import('./PoppyAuthorizationBoundaryExample'),
    'Generate real Session and Direct Sign-In security material while showing only safe policy status.',
  ),
  makeEntry(
    'PoppySessionJwtExample',
    () => import('./PoppySessionJwtExample'),
    'Create fresh request-bound Session JWTs while withholding the JWT, token, identifiers, and key material.',
  ),
  makeEntry(
    'PoppySessionLifecycleExample',
    () => import('./PoppySessionLifecycleExample'),
    'Start, retry, and renew a signed-out PAP Session while credentials remain host-owned.',
  ),
  makeEntry(
    'PoppyGuidedJourneyExample',
    () => import('./PoppyGuidedJourneyExample'),
    'Follow a visual PAP return journey across discovery, signed-out conversation, Direct Sign-In, and an exact user-authorized result.',
  ),
  makeEntry(
    'PoppyUserWithACompanyExample',
    () => import('./PoppyUserWithACompanyExample'),
    'Replay, step by step, Ada, her personal agent and one company: question, Device Sign-In, the same conversation, and one exactly approved operation.',
  ),
  makeEntry(
    'PoppyTwoCompaniesExample',
    () => import('./PoppyTwoCompaniesExample'),
    "Replay two companies working together: Ledgerly is a company to Ada's agent and her personal agent at Northwind Bank; every approval is an Operation.",
  ),
  makeEntry(
    'PoppyAccountTokensExample',
    () => import('./PoppyAccountTokensExample'),
    'Replay refresh, rotation, narrowing, re-consent and revocation, with the token kept behind a host reference.',
  ),
  makeEntry(
    'PoppyMediatedSignInExample',
    () => import('./PoppyMediatedSignInExample'),
    "Replay Mediated Sign-In: credentials and a one-time code on the host's protected input, sent once to the company's own endpoint.",
  ),
  makeEntry(
    'PoppyConversationStreamingExample',
    () => import('./PoppyConversationStreamingExample'),
    'Replay a PAP conversation over SSE: display-only text deltas, complete events, and a Last-Event-ID resume.',
  ),
  makeEntry(
    'PoppyConversationControlExample',
    () => import('./PoppyConversationControlExample'),
    'Replay conversation control: a Direct Conversation, a handoff to a person, and closing.',
  ),
  makeEntry(
    'PoppyOperationsExample',
    () => import('./PoppyOperationsExample'),
    'Replay PAP Operations version 2: the person asked about every revision, new terms asked again, performed at most once.',
  ),
  makeEntry(
    'PoppySignInDisplayExample',
    () => import('./PoppySignInDisplayExample'),
    'The sign-in card as a display: a PapSignIn tool result drawn with resolveToolResult and ReactorDisplay, its link and code never in the model view.',
  ),
  makeEntry(
    'AgentNotificationsExample',
    () => import('./AgentNotificationsExample'),
    'Notifications and event routing example.',
  ),
  makeEntry(
    'AgentOutputsExample',
    () => import('./AgentOutputsExample'),
    'Structured outputs and rendering patterns.',
  ),
  makeEntry(
    'AgentParametersExample',
    () => import('./AgentParametersExample'),
    'Launch-time parameterized agent creation with JSON schema.',
  ),
  makeEntry(
    'AgentTriggersExample',
    () => import('./AgentTriggersExample'),
    'Scheduled and one-shot trigger flows.',
  ),
  makeEntry(
    'LexicalAgentExample',
    () => import('./LexicalAgentExample'),
    'Document agent integration example.',
  ),
  makeEntry(
    'LexicalAgentSidebarExample',
    () => import('./LexicalAgentSidebarExample'),
    'Document agent with sidebar orchestration example.',
  ),
  makeEntry(
    'NotebookAgentExample',
    () => import('./NotebookAgentExample'),
    'Notebook orchestration and runtime example.',
  ),
  makeEntry(
    'NotebookAgentSidebarExample',
    () => import('./NotebookAgentSidebarExample'),
    'Notebook plus sidebar controls example.',
  ),
  makeEntry(
    'NotebookExample',
    () => import('./NotebookExample'),
    'Minimal notebook integration example.',
  ),
  makeEntry(
    'NotebookCollaborationExample',
    () => import('./NotebookCollaborationExample'),
    'Notebook collaboration runtime integration example.',
  ),
  makeEntry(
    'DatalayerNotebookExample',
    () => import('./DatalayerNotebookExample'),
    'A notebook on a Datalayer runtime: the Datalayer service manager, and real-time collaboration when it is switched on.',
    ['example', 'notebook', 'datalayer', 'collaboration'],
  ),
  makeEntry(
    'NotebookMutationsKernel',
    () => import('./NotebookMutationsKernel'),
    'One notebook moved between kernels: none, the browser (Lite), a Jupyter server, Datalayer CPU or GPU.',
    ['example', 'notebook', 'kernel'],
  ),
  makeEntry(
    'NotebookMutationsServiceManager',
    () => import('./NotebookMutationsServiceManager'),
    'One notebook moved between service managers, its content kept across each change.',
    ['example', 'notebook', 'service-manager'],
  ),
  makeEntry(
    'ReactRouterExample',
    () => import('./ReactRouterExample'),
    'Core’s navigation hooks (useNavigate, useLocation, useParams, useHistory) inside a React Router.',
    ['example', 'navigation', 'react-router'],
  ),
  makeEntry(
    'NativeNavigationExample',
    () => import('./NativeNavigationExample'),
    'Core’s navigation hooks without a router: they fall back to the browser’s own history.',
    ['example', 'navigation'],
  ),
];

/**
 * Registry of available examples with dynamic imports.
 */
export const EXAMPLES: Record<string, ExampleLoader> = Object.fromEntries(
  EXAMPLE_ENTRIES.map(entry => [entry.id, entry.loader]),
) as Record<string, ExampleLoader>;

/**
 * Get the list of available example names
 */
export function getExampleNames(): string[] {
  return EXAMPLE_ENTRIES.map(entry => entry.id);
}

export function getExampleEntries(): ExampleEntry[] {
  return [...EXAMPLE_ENTRIES];
}

/**
 * Get the selected example based on environment variable
 * Falls back to 'NotebookExample' if not specified or invalid
 */
export function getSelectedExample(): () => Promise<{
  default: React.ComponentType;
}> {
  // import.meta.env.EXAMPLE is defined in vite config
  const exampleName = (import.meta.env.EXAMPLE as string) || 'NotebookExample';

  if (!EXAMPLES[exampleName]) {
    console.warn(
      `Example "${exampleName}" not found. Available examples:`,
      getExampleNames(),
    );
    return EXAMPLES['NotebookExample'];
  }

  return EXAMPLES[exampleName];
}

/**
 * Get the selected example name
 */
export function getSelectedExampleName(): string {
  // import.meta.env.EXAMPLE is defined in vite config
  const exampleName = (import.meta.env.EXAMPLE as string) || 'NotebookExample';
  return EXAMPLES[exampleName] ? exampleName : 'NotebookExample';
}
