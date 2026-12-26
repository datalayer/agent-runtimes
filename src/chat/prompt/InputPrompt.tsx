/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The prompt, with everything under it.
 *
 * Wraps the editor and adds the row beneath: the agent, tools, skills and
 * model menus, and the context-window bar. The menus themselves live in
 * `./menus` — they were private sub-components here, which made one module
 * carry four unrelated overlays.
 *
 * @module chat/prompt/InputPrompt
 */

import type { ReactNode } from 'react';
import { Suspense, lazy, useMemo, useState } from 'react';
import { createPortal } from 'react-dom';
import { Box } from '@datalayer/primer-addons';
import { Text } from '@primer/react';
import type { KernelMessage } from '@jupyterlab/services';
import type {
  BuiltinTool,
  ContextSnapshotData,
  MCPServerConfig,
  McpToolsetsStatusResponse,
  ModelConfig,
  SkillInfo,
} from '../../types';
import { InputPromptBase, type InputPromptVariant } from './InputPromptBase';
import { FloatingCard } from './FloatingCard';
import { BelowPromptHeader } from './header';
import { BelowPromptFooter } from './footer';
import {
  AgentsMenu,
  InlineAgentsMenu,
  ToolsMenu,
  ModelSelector,
  SuggestionsMenu,
} from './menus';
import type { PromptSuggestion } from './menus/SuggestionsMenu';
import {
  EquipmentMenu,
  EquipmentModelMenu,
  type EquipmentSwitches,
} from './menus/EquipmentMenus';
import { equipmentLists } from './menus/equipmentRows';
import type { Equipment } from '../../hooks/useEquipment';
import type { MentionableAgent } from './plugins/AgentMentionPlugin';
import type { PromptCommand } from './plugins/CommandPlugin';
import {
  PromptAttachButton,
  PromptAttachedFiles,
  PromptDropZone,
  usePromptDrop,
  type PromptAttachments,
} from './PromptAttachments';

/*
 * The context-window pie, fetched when there is usage to draw.
 *
 * It renders with ECharts — about 350 KiB compressed — and this composer is
 * part of every embedded workspace, so a static import put ECharts in the
 * first download of any page with a chat, whether or not it ever showed a
 * figure. Usage arrives after the first turn at the earliest, and a host that
 * hides the counters never draws it.
 */
const ContextPie = lazy(() =>
  import('../usage/ContextPie').then(module => ({
    default: module.ContextPie,
  })),
);

// ---------------------------------------------------------------------------
// Props
// ---------------------------------------------------------------------------

/** One agent the footer may offer. */
import type { FooterAgent } from '../../types/chat';
import type { Decisions } from '../base/modelChoice';
import { useChatWords } from '../ChatLanguage';

/*
 * Re-exported, not defined here.
 *
 * It lived in this module and was imported back by the menus this module
 * renders, and by `types/chat` — a component importing its own children
 * importing the component. Definition moved to `types`; this keeps the name
 * reachable from where callers already look for it.
 */
export type { FooterAgent };

/** Where the prompt stands: in the flow, or in a draggable card over it. */
export type InputPromptPlacement = 'docked' | 'floating';

/* Shared, so a defaulted prop is the same object on every render: a fresh
   `new Map()` per render is a new dependency for anything memoising on it. */
const EMPTY_TOOL_MAP: Map<string, Set<string>> = new Map();
const EMPTY_ID_SET: Set<string> = new Set();

export interface InputPromptProps {
  // ---- Input ----
  input: string;
  setInput: (value: string) => void;
  isLoading: boolean;
  kernelStatus?: KernelMessage.Status;
  connectionConfirmed: boolean;
  placeholder?: string;
  /**
   * Openers to type out in the placeholder, one after another, on a loop.
   *
   * Forwarded to the prompt itself — see `InputPromptBase`. The chat's own
   * suggestions, usually: the empty state offers them until the first message
   * and then stops, while the box they would be typed into is there the whole
   * time.
   */
  typingSuggestions?: string[];
  autoFocus: boolean;
  focusTrigger?: number;
  padding: number;
  /**
   * The host's own controls, at the trailing edge of the footer bar.
   *
   * The bar under the input carries the session's menus — agent, tools,
   * skills, model — and this is the opening for whatever the host wants
   * beside them: an icon with an action, a badge, a shortcut. The menus stay
   * at the leading edge; extras hold the trailing one, so additions read as
   * additions rather than reshuffling the controls people know.
   */
  footerExtras?: ReactNode;
  /**
   * What stays usable in the footer while the prompt is disabled, at its
   * trailing end: never dimmed, never inert (`PromptStack.live`). A
   * visitor's limited preview stands here, so that once their turns are
   * spent its refusal and *Sign in* are still reached.
   */
  footerLive?: ReactNode;
  /**
   * The words in the box are still being heard by the microphone:
   * shown greyed, in italics, until they are final.
   */
  interim?: boolean;
  /**
   * Panels inside the prompt's card, above and below the composer itself.
   *
   * Inside rather than beside, so a floating prompt carries them: the Agent's
   * page layout hangs the current turn under the composer this way, and it
   * travels with the card when the card is dragged.
   */
  leadingPanel?: ReactNode;
  trailingPanel?: ReactNode;
  /**
   * Where the prompt stands.
   *
   * `'docked'` (the default) renders it in the flow, claiming its strip of
   * the layout. `'floating'` wraps the same prompt — editor, header, usage
   * band, the tools/skills/model footer — in a draggable `FloatingCard`:
   * absolutely positioned against the nearest positioned ancestor,
   * bottom-centre until picked up by its handle. For a host whose page is
   * mostly canvas, where a docked composer would claim a permanent strip
   * of it. Dragging is the floating placement's own feature; nothing else
   * need be wired for it.
   */
  placement?: InputPromptPlacement;
  /**
   * Which edge a floating prompt starts on: `bottom` (the default) or
   * `top`, for a layout whose composer is the command line over a page.
   * Ignored when docked.
   */
  floatingAnchor?: 'bottom' | 'top';
  /**
   * Where to mount the prompt, docked or floating.
   *
   * When given, the prompt renders into this element through a portal
   * instead of in place — for a host that composes the prompt in one part
   * of its tree but wants it standing in another (a workspace overlay, a
   * header-owned dock). The floating card measures its drag bounds against
   * the nearest *positioned* ancestor of this element, so give it one.
   */
  container?: Element | null;
  /**
   * Called with the message when it is sent.
   *
   * The argument is handed straight through from `InputPromptBase`, which has
   * always passed it — the type here simply said `() => void` and hid that, so
   * a caller wanting the text had to read the source to learn it was there.
   * Declaring it costs callers that ignore it nothing.
   */
  onSend: (message: string) => void;
  onStop: () => void;
  /** Stopping the turn pauses the conversation's session: the button says so. */
  stopPausesSession?: boolean;
  disableInputPrompt?: boolean;
  /**
   * Which editor the prompt uses.
   *
   * Forwarded to `InputPrompt`, which is the one prompt component either way —
   * this toolbar is chrome around it, not a second implementation. Without the
   * pass-through the toolbar could only ever be the plain textarea, so a host
   * wanting the `@` menu had to stop using the toolbar to get it.
   */
  promptVariant?: InputPromptVariant;
  /** Agents the prompt may address by typing `@`. Lexical only. */
  mentionableAgents?: MentionableAgent[];
  /** Commands listed while `/` is typed, before the prompt's own. Lexical only. */
  promptCommands?: PromptCommand[];
  /**
   * What was sent to this agent before this page loaded, oldest first.
   *
   * The runtime's own memory of it, read with the rest of the initial state;
   * the arrow keys walk back through it, and through whatever is sent here
   * afterwards.
   */
  promptHistory?: readonly string[];
  /** Rendered inside the prompt, above where the typing goes. */
  headerContent?: ReactNode;
  /**
   * Files attached to the next message (`usePromptAttachments`): a paper
   * clip beside the send button, a chip per file above the typing, and a
   * file dropped on the prompt or pasted in it attached. None where the
   * chat cannot carry a file.
   */
  attachments?: PromptAttachments;

  // ---- Agents ----
  /**
   * Whether the agent chooser is offered.
   *
   * Beside the tools, the skills and the model rather than in a bar at the top
   * of the workspace: all four decide what the *next message* does, and a
   * person setting them up is composing, not configuring.
   */
  showAgentsMenu?: boolean;
  /** Everyone this conversation may be addressed to. */
  agents?: FooterAgent[];
  /** Who is being addressed now. */
  selectedAgentId?: string;
  /** Address somebody else. */
  onSelectAgent?: (agentId: string) => void;
  /**
   * Whether the agent chip is also drawn inside the prompt.
   *
   * True by default: the chip says who is answering while a person is
   * writing, which the footer's menu says too but further from the eye.
   *
   * False for a host that would rather have one place for every control than
   * two — the footer keeps the chooser either way, so nothing is lost but the
   * duplication.
   */
  showInlineAgentsMenu?: boolean;

  // ---- Token usage ----
  showTokenUsage: boolean;
  /**
   * Whether the usage bar draws its context ring.
   *
   * False by default — see `TokenUsageBar`. The numbers appear either way;
   * this is the pie beside them.
   */
  showContextRing?: boolean;
  agentUsage?: ContextSnapshotData;

  // ---- Selectors visibility ----
  showModelSelector: boolean;
  /** The runtime's and the page's tools, to read. */
  showToolsMenu: boolean;
  /**
   * The MCP servers' menu in the footer: the same overlay as the MCP dot
   * beside the send button. As `showToolsMenu` unless said.
   */
  showMcpMenu?: boolean;
  /** The skills' menu in the footer: the same overlay as the skills dot. */
  showSkillsMenu: boolean;
  /**
   * Whether the MCP and skills shortcuts are repeated inside the prompt.
   *
   * True by default. Anonymous agents keep the complete menus in the
   * footer but turn these compact prompt indicators off, leaving the writing
   * area visually quiet without hiding what the agent can use.
   */
  showInlineEquipmentMenus?: boolean;
  /**
   * Whether the footer's model control shows the model's name beside its
   * icon; off unless said, the tooltip naming it either way.
   */
  showModelName?: boolean;
  /**
   * Whether the footer offers the agent's suggestions.
   *
   * True by default: beside agents, tools, skills and model, a menu of the
   * openers the agent's spec (or its team) offers. Picking one puts the text
   * in the box — it does not send. The list is `suggestions`, or, when a
   * host gave only `typingSuggestions`, those.
   */
  showSuggestionsMenu?: boolean;
  /** The openers behind that menu: what the item shows, and what lands. */
  suggestions?: PromptSuggestion[];
  codemodeEnabled: boolean;
  /**
   * Called when codemode is switched, in the MCP overlay. Without it the
   * switch is drawn disabled, with why.
   */
  onToggleCodemode?: (enabled: boolean) => void | Promise<void>;
  isA2AProtocol: boolean;
  hasConfigData: boolean;
  hasSkillsData: boolean;
  /**
   * Whether the config request is still in flight.
   *
   * Separate from `hasConfigData` because "not here yet" and "not coming" want
   * different words, and only the caller can tell them apart. Without it the
   * bar said "Loading controls..." for ever whenever a request failed or the
   * agent had no config endpoint to ask.
   */
  configLoading?: boolean;

  /*
    Everything below is optional.

    A host that renders this toolbar for one of its features — an agent
    chooser and a context bar, say — should not have to invent a model list,
    an MCP toggle handler and a skills query to get there. Each menu is drawn
    only when it is switched on, so the props it needs are only needed then.
  */
  // ---- Model ----
  models?: ModelConfig[];
  /**
   * The typed-decision models the runtime lists apart (Jev): shown read-only
   * under the models, never one to pick. See `modelChoice`'s `Decisions`.
   */
  decisions?: Decisions;
  selectedModel?: string;
  onModelSelect?: (modelId: string) => void;

  // ---- Tools ----
  /** The runtime's tools. */
  availableTools?: BuiltinTool[];
  /** The frontend tools: the ones this page runs for the agent. */
  availableFrontendTools?: BuiltinTool[];
  /** MCP servers to render (already filtered by selection) */
  mcpServers?: MCPServerConfig[];
  enabledMcpTools?: Map<string, Set<string>>;
  onToggleMcpTool?: (serverId: string, toolName: string) => void;
  onToggleAllMcpServerTools?: (
    serverId: string,
    toolNames: string[],
    enable: boolean,
  ) => void;
  /** Approved MCP tools per server (default: all tools approved) */
  approvedMcpTools?: Map<string, Set<string>>;
  onToggleMcpToolApproval?: (serverId: string, toolName: string) => void;

  // ---- Skills ----
  skills?: SkillInfo[];
  skillsLoading?: boolean;
  enabledSkills?: Set<string>;
  onToggleSkill?: (skillId: string) => void;
  onToggleAllSkills?: (skillIds: string[], enable: boolean) => void;
  /** Approved skills set (default: all skills approved) */
  approvedSkills?: Set<string>;
  onToggleSkillApproval?: (skillId: string) => void;

  // ---- Equipment: the MCP and skills dots and menus ----
  /** The MCP servers' live status, from the runtime's monitoring stream. */
  mcpStatusData?: McpToolsetsStatusResponse | null;
  /**
   * An agent's equipment (`useEquipment`): its MCP servers and skills
   * as its runtime says them, each with its state and why one is off, and
   * its model, listed to read in the footer.
   */
  equipment?: Equipment;
  /**
   * Why the switches cannot be used here (no channel to the runtime takes
   * them); none when they can. Every switch is then drawn disabled, with it.
   */
  switchesLocked?: string;
  /**
   * The skills the conversation switched, on or off, where its runtime keeps
   * them for it (the session API's switches): over the agent's own word.
   */
  skillsSwitched?: Record<string, boolean>;
  /** The runtime's sentence for the last switch it refused: said in the overlay. */
  switchRefusal?: string;
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export function InputPrompt({
  input,
  setInput,
  isLoading,
  kernelStatus,
  connectionConfirmed,
  placeholder,
  typingSuggestions,
  autoFocus,
  focusTrigger,
  padding,
  placement,
  floatingAnchor = 'bottom',
  container,
  footerExtras,
  footerLive,
  interim = false,
  leadingPanel,
  trailingPanel,
  onSend,
  onStop,
  stopPausesSession = false,
  disableInputPrompt = false,
  promptVariant,
  mentionableAgents,
  promptCommands,
  promptHistory,
  headerContent,
  attachments,
  showAgentsMenu = false,
  showInlineAgentsMenu = true,
  agents = [],
  selectedAgentId,
  onSelectAgent,
  showTokenUsage,
  showContextRing = false,
  agentUsage,
  showModelSelector,
  showToolsMenu,
  showMcpMenu = showToolsMenu,
  showSkillsMenu,
  // Off unless asked: the footer carries MCP and skills.
  showInlineEquipmentMenus = false,
  showModelName = false,
  showSuggestionsMenu = true,
  suggestions,
  codemodeEnabled,
  onToggleCodemode,
  isA2AProtocol,
  hasConfigData,
  hasSkillsData,
  configLoading = false,
  models = [],
  decisions,
  selectedModel = '',
  onModelSelect = () => {},
  availableTools = [],
  availableFrontendTools = [],
  mcpServers = [],
  enabledMcpTools = EMPTY_TOOL_MAP,
  onToggleMcpTool = () => {},
  onToggleAllMcpServerTools = () => {},
  approvedMcpTools = EMPTY_TOOL_MAP,
  onToggleMcpToolApproval = () => {},
  skills = [],
  skillsLoading = false,
  enabledSkills = EMPTY_ID_SET,
  onToggleSkill = () => {},
  onToggleAllSkills = () => {},
  approvedSkills = EMPTY_ID_SET,
  onToggleSkillApproval = () => {},
  mcpStatusData,
  equipment,
  switchesLocked,
  skillsSwitched,
  switchRefusal,
}: InputPromptProps) {
  const chatText = useChatWords();
  const isKernelBusy = kernelStatus === 'busy';
  /*
   * Each menu is offered when it is switched on *and* has something behind
   * it, each on its own: a model menu that is ready does not wait on a config
   * request.
   */
  /*
   * Offered for one agent as much as for several.
   *
   * `> 1` treated the control as a *switch* — useless with nothing to switch
   * to — but it is also a label: it says who is answering, which is worth
   * knowing in a chat with exactly one agent and no other place that says so.
   * The menu then simply has one row, already selected.
   */
  /*
   * Offered because the host asked for them, not because they have contents.
   *
   * The row's shape does not change as answers arrive, and "no skills" is
   * not "skills not reported". A menu that opens onto nothing says nothing is there, which is an answer.
   * An absent menu is not.
   */
  const agentsOffered = showAgentsMenu && agents.length > 0;
  /* The same control, drawn in the prompt as well as under it. */
  const inlineAgents = agentsOffered && showInlineAgentsMenu;
  const modelsOffered = showModelSelector;
  const toolsOffered = showToolsMenu;
  const mcpOffered = showMcpMenu;
  const skillsOffered = showSkillsMenu;
  /*
   * The MCP servers and the skills, as rows: one source for the two dots
   * beside the send button and the two menus in the footer, which open the
   * same overlay. The agent's equipment,
   * the runtime's servers and their status, and what the conversation
   * switched on.
   */
  const lists = useMemo(
    () =>
      equipmentLists({
        equipment,
        mcpServers,
        mcpStatus: mcpStatusData,
        enabledMcpTools,
        approvedMcpTools,
        skills,
        enabledSkills,
        skillsSwitched,
        approvedSkills,
        locked: switchesLocked,
      }),
    [
      equipment,
      mcpServers,
      mcpStatusData,
      enabledMcpTools,
      approvedMcpTools,
      skills,
      enabledSkills,
      skillsSwitched,
      approvedSkills,
      switchesLocked,
    ],
  );
  const switches: EquipmentSwitches = {
    onToggleMcpTool,
    onToggleAllMcpServerTools,
    onToggleMcpToolApproval,
    onToggleSkill,
    onToggleAllSkills,
    onToggleSkillApproval,
    ...(switchRefusal ? { refusal: switchRefusal } : {}),
    // Where the chat offers codemode: an agent's chat, or a host that
    // switches it.
    ...(toolsOffered || onToggleCodemode
      ? { codemode: { enabled: codemodeEnabled, onToggle: onToggleCodemode } }
      : {}),
  };
  /* An agent's model, to read, where the model is not chosen. */
  const equipmentModelShown = Boolean(equipment) && !showModelSelector;
  /*
   * The suggestions control: the openers as a menu, when there are any.
   *
   * `suggestions` when the host gave them; otherwise the typing openers,
   * which are the same sentences in the placeholder's clothes. Picking one
   * writes the box and bumps a local focus nonce, so the caret lands where
   * the words did without the host having to wire anything.
   */
  const suggestionItems: PromptSuggestion[] =
    suggestions ??
    (typingSuggestions ?? []).map(text => ({ title: text, message: text }));
  const suggestionsOffered = showSuggestionsMenu && suggestionItems.length > 0;
  const [pickedFocus, setPickedFocus] = useState(0);
  const anyOffered =
    agentsOffered ||
    modelsOffered ||
    toolsOffered ||
    mcpOffered ||
    skillsOffered ||
    equipmentModelShown;
  const extrasOffered = Boolean(footerExtras);

  /* Still coming, as opposed to never coming. Only a menu that was asked for
     and is genuinely waiting justifies the word "loading". */
  const stillLoading =
    (showToolsMenu && !hasConfigData && configLoading) ||
    (showSkillsMenu && !hasSkillsData && skillsLoading);

  // No bar at all when there is nothing to put in it and nothing on its way:
  // an empty bordered strip is worse than no strip.
  const liveOffered = Boolean(footerLive);
  const showSelectorsBar =
    anyOffered || stillLoading || extrasOffered || liveOffered;
  /*
   * The agents are in hand the moment the bar renders — they come from the
   * team the workspace was opened with, not from a query — so a bar that
   * carries them has content whether or not the tool and skill requests have
   * come back yet. Without this a workspace with only an agent chooser sat on
   * "Loading controls..." for ever.
   */

  /*
   * Shown as soon as the agent accounts for itself, not once it has spent
   * something.
   *
   * `totalTokens > 0` kept the bar hidden until after the first answer, so it
   * arrived mid-conversation and pushed the prompt down with it — and the
   * counts beside the ring could never read zero, which is the one state that
   * says "connected, nothing sent yet". Both harnesses now report a snapshot
   * from the start; this shows it.
   */
  const hasContext = Boolean(agentUsage && !agentUsage.error);

  const drop = usePromptDrop(
    attachments && !disableInputPrompt ? attachments : undefined,
  );

  const body = (
    <Box
      // Words still being heard, greyed until final; the same Box
      // either way, so the editor is never mounted again.
      data-voice-interim={interim ? '' : undefined}
      // A file dropped on the prompt or pasted in it is attached; while
      // files are dragged over it, it says so (`PromptDropZone`).
      {...drop.handlers}
      position={drop.dragging ? 'relative' : undefined}
      sx={
        interim
          ? {
              '& [contenteditable="true"], & textarea': {
                color: 'fg.muted',
                fontStyle: 'italic',
              },
            }
          : undefined
      }
    >
      {drop.dragging && attachments ? (
        <PromptDropZone attachments={attachments} />
      ) : null}
      {leadingPanel}
      {/* Input Area — powered by the standalone InputPrompt component */}
      <InputPromptBase
        variant={promptVariant}
        mentionableAgents={mentionableAgents}
        promptCommands={promptCommands}
        promptHistory={promptHistory}
        /*
          Whatever the host puts inside the prompt, and the agent chip beside
          it. Both, rather than either: a host contributing its own controls
          should not lose the one control that says who is being addressed.
        */
        headerContent={
          inlineAgents || headerContent || attachments ? (
            <>
              {attachments ? (
                <PromptAttachedFiles attachments={attachments} />
              ) : null}
              {inlineAgents ? (
                <InlineAgentsMenu
                  agents={agents}
                  selectedAgentId={selectedAgentId}
                  onSelectAgent={onSelectAgent}
                />
              ) : null}
              {headerContent}
            </>
          ) : undefined
        }
        placeholder={placeholder || chatText.typeMessage}
        typingSuggestions={typingSuggestions}
        isLoading={isLoading}
        isKernelBusy={isKernelBusy}
        disabled={disableInputPrompt}
        readOnly={!connectionConfirmed}
        onSend={onSend}
        onStop={onStop}
        stopPausesSession={stopPausesSession}
        autoFocus={autoFocus}
        focusTrigger={(focusTrigger ?? 0) + pickedFocus}
        padding={padding}
        value={input}
        onChange={setInput}
        footerRightContent={
          attachments ||
          (showInlineEquipmentMenus && (mcpOffered || skillsOffered)) ? (
            <>
              {attachments ? (
                <PromptAttachButton
                  attachments={attachments}
                  disabled={disableInputPrompt}
                />
              ) : null}
              {showInlineEquipmentMenus && mcpOffered ? (
                <EquipmentMenu
                  kind="servers"
                  trigger="dot"
                  lists={lists}
                  switches={switches}
                />
              ) : null}
              {showInlineEquipmentMenus && skillsOffered ? (
                <EquipmentMenu
                  kind="skills"
                  trigger="dot"
                  lists={lists}
                  switches={switches}
                />
              ) : null}
            </>
          ) : undefined
        }
      />

      {/*
        Under the box, before its controls: what *describes* the prompt rather
        than acts on it. Declared as a band so the region can grow a second one
        without this file changing shape — see `chat/prompt/stack`.
      */}
      <BelowPromptHeader
        disabled={disableInputPrompt}
        stacks={
          showTokenUsage
            ? [
                {
                  id: 'context-usage',
                  // `ContextPie` is the band: it brings its own padding and
                  // background and expects the full width. As a flex item it
                  // shrank to its content and left a pale stripe beside it.
                  layout: 'block',
                  /*
                    No band when there is nothing to put in it.

                    The 8px was there to stop the layout jumping when usage
                    arrived late. For an agent that never reports any — an
                    in-page one with no server keeping the account — it is a
                    permanent white stripe between the prompt and its footer,
                    reserved for a thing that is not coming.
                  */
                  minHeight: hasContext && agentUsage ? 28 : 0,
                  px: 0,
                  py: 0,
                  content:
                    hasContext && agentUsage ? (
                      <Suspense fallback={null}>
                        <ContextPie
                          agentUsage={agentUsage}
                          padding={padding}
                          showContextRing={showContextRing}
                        />
                      </Suspense>
                    ) : null,
                },
              ]
            : []
        }
      />

      {/*
        Under the box, last: what chooses how the *session* behaves rather than
        what the sentence says. One band today; the region is a list because it
        has already had two — see `chat/prompt/stack`.
      */}
      <BelowPromptFooter
        disabled={disableInputPrompt}
        stacks={
          showSelectorsBar
            ? [
                {
                  id: 'session-controls',
                  px: padding,
                  // Its right end — the voice controls — is never under
                  // the floating assistant in its corner.
                  clearsAssistant: true,
                  py: 0.5,
                  minHeight: 36,
                  bordered: true,
                  subtle: true,
                  live: footerLive,
                  content: (
                    <>
                      {anyOffered ||
                      extrasOffered ||
                      suggestionsOffered ||
                      liveOffered ? (
                        <>
                          {/* Agents Menu */}
                          {agentsOffered && (
                            <AgentsMenu
                              agents={agents}
                              selectedAgentId={selectedAgentId}
                              onSelectAgent={onSelectAgent}
                            />
                          )}

                          {/* Tools Menu */}
                          {toolsOffered && (
                            <ToolsMenu
                              availableTools={availableTools}
                              availableFrontendTools={availableFrontendTools}
                            />
                          )}

                          {/* The MCP servers and the skills: the overlays
                              the dots beside the send button open too. */}
                          {mcpOffered && (
                            <EquipmentMenu
                              kind="servers"
                              trigger="button"
                              lists={lists}
                              switches={switches}
                            />
                          )}
                          {skillsOffered && (
                            <EquipmentMenu
                              kind="skills"
                              trigger="button"
                              lists={lists}
                              switches={switches}
                            />
                          )}

                          {/* An agent's model, to read. */}
                          {equipmentModelShown && equipment && (
                            <EquipmentModelMenu
                              equipment={equipment}
                              showName={showModelName}
                            />
                          )}

                          {/* Model Selector */}
                          {modelsOffered && (
                            <ModelSelector
                              models={models}
                              decisions={decisions}
                              selectedModel={selectedModel}
                              onModelSelect={onModelSelect}
                              isA2AProtocol={isA2AProtocol}
                              showName={showModelName}
                            />
                          )}

                          {/* Suggestions: the agent's openers, one click
                              from the box. Picking one prompts, not sends. */}
                          {suggestionsOffered && (
                            <SuggestionsMenu
                              suggestions={suggestionItems}
                              onPick={text => {
                                setInput(text);
                                setPickedFocus(n => n + 1);
                              }}
                            />
                          )}

                          {/* Whatever the host brought; see `footerExtras`. */}
                          {extrasOffered && (
                            <Box
                              marginLeft="auto"
                              display="inline-flex"
                              alignItems="center"
                              gap={1}
                            >
                              {footerExtras}
                            </Box>
                          )}
                        </>
                      ) : (
                        <Text sx={{ fontSize: 0, color: 'fg.muted' }}>
                          Loading controls...
                        </Text>
                      )}
                    </>
                  ),
                },
              ]
            : []
        }
      />
      {trailingPanel}
    </Box>
  );

  // The same prompt either way: the placement only decides where it stands,
  // and the container only decides which subtree it stands in.
  const floating = placement === 'floating';
  const framed = floating ? (
    <FloatingCard anchor={floatingAnchor}>{body}</FloatingCard>
  ) : (
    body
  );
  return container ? createPortal(framed, container) : framed;
}

// ---------------------------------------------------------------------------
