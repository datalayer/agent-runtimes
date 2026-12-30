/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * MessageList — Renders the scrollable list of chat messages, tool calls,
 * and the typing indicator.
 *
 * @module chat/messages/MessageList
 */

import { MicrophoneIcon } from '@datalayer/icons-react';
import {
  Fragment,
  lazy,
  Suspense,
  type ReactNode,
  type RefObject,
  useState,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useSyncExternalStore,
  useContext,
} from 'react';
import { useOptionalReactorPlatform } from '@datalayer/reactor/react';
import {
  AgentUiPlatformContext,
  PlatformDisplay,
} from '../../agents/toolCards/kit';
import { ToolResultsContext } from '../../agents/toolCards/toolResults';
import {
  resolveToolResult,
  type Display,
  type UiAct,
  type UiUpload,
} from '@datalayer/reactor/ui';
import { DisplayText, ReactorDisplay } from '@datalayer/reactor/ui/react';
import { Text, Spinner, Link, Label, RelativeTime } from '@primer/react';
import {
  ArrowRightIcon,
  BroadcastIcon,
  ClockIcon,
  DependabotIcon,
  PersonIcon,
  SkipIcon,
  ToolsIcon,
  XCircleFillIcon,
} from '@primer/octicons-react';
import { Box, Card } from '@datalayer/primer-addons';
import { streamdownCodeBlockStyles } from '../styles/streamdownStyles';
import { ChatMarkdown, type ChatDensity } from './ChatMarkdown';
import { ToolCallDisplay } from '../tools/ToolCallDisplay';
import { AnonymousToolSignIn } from '../anonymous/AnonymousChat';
import { marksOfToolCall, skillIdOfCall, type MarkedMcpServer } from '../marks';
import { TypingDots } from '../indicators/TypingDots';
import { TurnFooter } from './TurnFooter';
import { parseFormSubmission } from './formSubmission';
import { FormSubmissionMessage } from './FormSubmissionMessage';
import { FileChip } from '../prompt/PromptAttachments';
import { MessageAuthorAvatar, MessageAuthorName } from './MessageAuthorFace';

import { isToolCallMessage, getMessageText } from '../../utils';
import { a2aAgentDetails } from '../tools/a2aAgentDetails';
import { SUBAGENT_STOPPED } from '../../types/stream';
import { standsOf } from '../../portable/approvals';
import {
  useAgentRuntimeStore,
  useAgentRuntimeSubagentActivity,
  useAgentRuntimeSubagentActivityByToolCall,
  agentRuntimeStore,
} from '../../stores/agentRuntimeStore';
import type {
  DisplayItem,
  ToolCallMessage,
  AvatarConfig,
  RespondCallback,
  ToolCallRenderContext,
} from '../../types/chat';
import type { ChatMessage } from '../../types/messages';
import type { AgentStreamSubagentPayload } from '../../types/stream';
import type { ContextSnapshotData } from '../../types/context';

/** Subscribing to nothing, for a transcript with no Reactor platform behind it. */
const NO_SUBSCRIPTION = () => () => {};

/*
 * The notebook's cell surfaces, loaded when a chat names a notebook: they
 * bring the Jupyter output area, which a transcript without one never needs.
 */
const NotebookToolSurfaces = lazy(() => import('./NotebookToolSurfaces'));

/** The A2A agent's card, loaded when "card" is first opened on a delegated run. */
const A2AAgentDialog = lazy(() => import('../tools/A2AAgentDialog'));

// ---------------------------------------------------------------------------
// Props
// ---------------------------------------------------------------------------

export interface ChatMessageListProps {
  /** All display items (messages + tool calls) */
  displayItems: DisplayItem[];
  /**
   * How a message's display presses what it offered (RU-W):
   * the chat sends it up the conversation's ui socket. Absent, its
   * displays offer nothing to press.
   */
  actOn?: (display: Display) => UiAct;
  /**
   * How a message's display uploads a file the person chose: its ref, to press with. Absent, nothing is uploaded.
   */
  upload?: UiUpload;
  /** Whether the agent is loading */
  isLoading: boolean;
  /** Whether the agent is currently streaming */
  isStreaming: boolean;
  /** Show the pulsing-dot typing indicator */
  showLoadingIndicator: boolean;
  /** Hide assistant messages that follow a rendered tool call UI */
  hideMessagesAfterToolUI: boolean;
  /** Resolved avatar configuration */
  avatarConfig: Required<
    Pick<
      AvatarConfig,
      | 'userAvatar'
      | 'assistantAvatar'
      | 'showAvatars'
      | 'avatarSize'
      | 'userAvatarBg'
      | 'assistantAvatarBg'
    >
  >;
  /** Layout padding */
  padding: number;
  /**
   * Show notebook tool results as read-only cell surfaces, addressed to this
   * notebook document id (`ChatBase.notebookToolSurfacesId`). The surfaces
   * stand in for the default row of the notebook tools.
   */
  notebookToolSurfacesId?: string;
  /** Content to render when there are no messages */
  emptyContent: ReactNode;
  /** Ref attached to the sentinel div at the bottom for auto-scrolling */
  messagesEndRef: RefObject<HTMLDivElement>;
  /**
   * Callback for human-in-the-loop tool responses.
   * Called when the user responds to an 'executing' tool.
   */
  onRespond: (toolCallId: string, result: unknown) => Promise<void>;
  /**
   * Whether each turn closes with a `TurnFooter` — the quiet accounting row
   * (`ctx · turn ▲▼`) with copy/remove actions once the turn is over.
   */
  showTurnFooters?: boolean;
  /** The live usage snapshot the footers read while their turn is current. */
  agentUsage?: ContextSnapshotData;
  /**
   * Take these display items out of the transcript — the remove action of a
   * turn's footer, handing the whole turn's ids back to the state owner.
   */
  onRemoveItems?: (ids: string[]) => void;
  /**
   * Renders below a message's bubble — an escape hatch for whatever a host's
   * own domain knows about it (an answer's document link, what it spent)
   * that this list has no opinion on. Not called for tool calls or for a
   * `note`, which has no footer of its own.
   */
  renderMessageFooter?: (
    message: ChatMessage,
    at: { turn: number },
  ) => ReactNode;
  /**
   * The answer a sentence is being said from: its row is
   * marked `aria-current` and `data-voice-saying`, with a bar beside it —
   * the sentence itself is underlined by `useSaidSentence`.
   */
  saidMessageId?: string;
  /**
   * The MCP servers the agent has, with the tools each serves: a tool call is
   * drawn with the marks of the server it belongs to. Skills, frontend tools
   * and runtime tools are found in the catalogues.
   */
  mcpServers?: readonly MarkedMcpServer[];
  /**
   * How dense it draws: the chat's own (`comfortable`), or the floating
   * assistant's balloon (`compact`: no avatars, smaller bubbles and tool
   * rows, no turn footers). The same components either way.
   */
  density?: ChatDensity;
}

// ---------------------------------------------------------------------------
// Normalize helper
// ---------------------------------------------------------------------------

function normalizeName(name: string): string {
  return name
    .replace(/:[0-9]+\.[0-9]+\.[0-9]+.*$/, '')
    .replace(/[-_]/g, '')
    .toLowerCase();
}

// ---------------------------------------------------------------------------
// Speakers — a message's name, tone and initials, for a chat that holds more
// than one non-user voice (a team's supervisor and its members, a
// delegation's asker and asked — not just "the assistant").
// ---------------------------------------------------------------------------

/**
 * A speaker's tone as the four Primer functional colours its header, its
 * bubble and its avatar are drawn in. `'neutral'` (the default, for a
 * speaker with no tone of its own) falls back to plain canvas/border/fg
 * tokens, since Primer has no `neutral.subtle`.
 */
function toneColorsOf(tone: string | undefined): {
  emphasis: string;
  subtle: string;
  muted: string;
  fg: string;
} {
  if (!tone || tone === 'neutral') {
    return {
      emphasis: 'neutral.emphasis',
      subtle: 'canvas.subtle',
      muted: 'border.default',
      fg: 'fg.default',
    };
  }
  return {
    emphasis: `${tone}.emphasis`,
    subtle: `${tone}.subtle`,
    muted: `${tone}.muted`,
    fg: `${tone}.fg`,
  };
}

// ---------------------------------------------------------------------------
// SubagentChatPanel — renders a delegated subagent's live run using the same
// message rendering as the main chat (markdown, tool cards, approvals), inside
// a fixed-height scrollable viewport.
// ---------------------------------------------------------------------------

type SubagentAvatarConfig = Required<
  Pick<
    AvatarConfig,
    | 'userAvatar'
    | 'assistantAvatar'
    | 'showAvatars'
    | 'avatarSize'
    | 'userAvatarBg'
    | 'assistantAvatarBg'
  >
>;

/** A message with no words and nothing else to show: no text, and no part but empty text. */
export function isEmptyMessage(message: ChatMessage): boolean {
  // Still being written, or carrying something of its own to show: never empty.
  if (
    message.live ||
    message.displays?.length ||
    message.toolCalls?.length ||
    message.toolChips?.length ||
    message.activityType
  ) {
    return false;
  }
  if (typeof message.content === 'string') {
    return message.content.trim() === '';
  }
  const parts = (message.content ?? []) as Array<{
    type: string;
    text?: string;
  }>;
  return parts.every(part => part.type === 'text' && !(part.text ?? '').trim());
}

const SUBAGENT_AVATAR_CONFIG: SubagentAvatarConfig = {
  userAvatar: <PersonIcon size={14} />,
  assistantAvatar: <DependabotIcon size={14} />,
  showAvatars: true,
  avatarSize: 24,
  userAvatarBg: 'neutral.muted',
  assistantAvatarBg: 'accent.emphasis',
};

/**
 * Convert streamed subagent activity into the `DisplayItem[]` shape the main
 * chat renders: text deltas merge into markdown messages, and tool events pair
 * into tool-call cards (with approval controls when the runtime requests one).
 * Reasoning (`thinking`) is omitted to mirror the primary agent view.
 */
function buildSubagentDisplayItems(
  events: readonly AgentStreamSubagentPayload[],
  keyPrefix: string,
): DisplayItem[] {
  const items: DisplayItem[] = [];
  const openByName = new Map<string, ToolCallMessage>();
  let textBuffer = '';
  let seq = 0;

  const flushText = () => {
    if (textBuffer.trim()) {
      items.push({
        id: `${keyPrefix}:msg:${seq++}`,
        role: 'assistant',
        content: textBuffer,
        createdAt: new Date(0),
      } as ChatMessage);
    }
    textBuffer = '';
  };

  for (const event of events) {
    switch (event.phase) {
      case 'text':
        textBuffer += event.text ?? '';
        break;
      case 'tool_call': {
        flushText();
        const id = `${keyPrefix}:tool:${seq++}`;
        const toolCall: ToolCallMessage = {
          id,
          type: 'tool-call',
          toolCallId: id,
          toolName: event.toolName ?? 'tool',
          args: event.toolArgs ?? {},
          status: 'inProgress',
        };
        items.push(toolCall);
        if (event.toolName) {
          openByName.set(event.toolName, toolCall);
        }
        break;
      }
      case 'tool_result': {
        flushText();
        const open = event.toolName
          ? openByName.get(event.toolName)
          : undefined;
        if (open) {
          open.result = event.result;
          open.status = 'complete';
          if (event.toolName) {
            openByName.delete(event.toolName);
          }
        } else {
          const id = `${keyPrefix}:tool:${seq++}`;
          items.push({
            id,
            type: 'tool-call',
            toolCallId: id,
            toolName: event.toolName ?? 'tool',
            args: {},
            result: event.result,
            status: 'complete',
          } as ToolCallMessage);
        }
        break;
      }
      case 'error':
        flushText();
        items.push({
          id: `${keyPrefix}:msg:${seq++}`,
          role: 'assistant',
          content: `**\u26a0\ufe0f ${event.error ?? 'Subagent failed'}**`,
          createdAt: new Date(0),
        } as ChatMessage);
        break;
      // `start`, `thinking`, and `end` do not produce display items.
      default:
        break;
    }
  }
  flushText();
  return items;
}

export interface SubagentChatPanelProps {
  /** Parent `delegate_task` tool call id used to look up streamed events. */
  toolCallId: string;
  /** Subagent name used as a fallback when the tool-call id does not match. */
  subagentName?: string;
  /** Fixed viewport height in pixels. */
  height?: number;
  /** Avatar configuration for the embedded message list. */
  avatarConfig?: SubagentAvatarConfig;
}

/**
 * Fixed-height, chat-style viewport for a single delegated subagent run.
 * Reuses {@link ChatMessageList} so subagent output is formatted exactly like
 * the primary agent, including tool-call cards and inline approvals. Tool
 * approval decisions are sent over the shared monitoring socket.
 */
export function SubagentChatPanel({
  toolCallId,
  subagentName: subagentNameHint,
  height = 280,
  avatarConfig = SUBAGENT_AVATAR_CONFIG,
}: SubagentChatPanelProps): React.ReactElement | null {
  const events = useAgentRuntimeSubagentActivityByToolCall(
    toolCallId,
    subagentNameHint,
  );
  const displayItems = useMemo(
    () => buildSubagentDisplayItems(events, toolCallId),
    [events, toolCallId],
  );
  const messagesEndRef = useRef<HTMLDivElement>(null);

  const subagentName = useMemo(() => {
    for (const event of events) {
      if (event.subagentName) return event.subagentName;
    }
    return subagentNameHint ?? 'subagent';
  }, [events, subagentNameHint]);
  const isDone = useMemo(
    () => events.some(e => e.phase === 'end' || e.phase === 'error'),
    [events],
  );
  const hasError = useMemo(
    () => events.some(e => e.phase === 'error'),
    [events],
  );
  // A stop is an error the person asked for: shown as stopped, not failed.
  const isStopped = useMemo(
    () => events.some(e => e.phase === 'error' && e.error === SUBAGENT_STOPPED),
    [events],
  );
  /*
   * A run over A2A is a separate agent's: the box says so, names where it
   * runs, links its card, and while the agent is still being launched says
   * that rather than "working".
   */
  const remote = useMemo(
    () => a2aAgentDetails(events, subagentNameHint),
    [events, subagentNameHint],
  );
  const overA2A = remote !== null;
  // "card" in the header opens the agent's details over the chat rather than
  // a tab: the run's facts, the card fetched live, and the link out.
  const [cardOpen, setCardOpen] = useState(false);

  // Forward inline tool-approval decisions to the shared monitoring socket.
  const handleRespond = useCallback(
    async (_toolCallId: string, result: unknown) => {
      if (result && typeof result === 'object') {
        const record = result as Record<string, unknown>;
        if (
          record.type === 'tool-approval-decision' &&
          typeof record.approved === 'boolean' &&
          typeof record.approvalId === 'string'
        ) {
          agentRuntimeStore
            .getState()
            .sendDecision(record.approvalId, record.approved);
        }
      }
    },
    [],
  );

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView?.({ block: 'end' });
  }, [displayItems]);

  if (events.length === 0) {
    return null;
  }

  /*
   * Coloured for what it is: a run under way is accent, a finished one
   * success, a failed one danger — the frame, the header and the name all
   * say so, so the box reads as a subagent's at a glance rather than as one
   * more grey card among the tool cards.
   */
  const tone = hasError
    ? isStopped
      ? 'attention'
      : 'danger'
    : isDone
      ? 'success'
      : 'accent';
  const progress = hasError
    ? isStopped
      ? 'stopped'
      : 'failed'
    : isDone
      ? 'done'
      : overA2A && remote?.state === 'launching'
        ? 'launching\u2026'
        : 'working\u2026';
  return (
    <Card
      border
      shadow="none"
      data-subagent-panel={subagentName}
      data-subagent-transport={overA2A ? 'a2a' : 'in-process'}
      mt={2}
      display="flex"
      flexDirection="column"
      height={height}
      width="100%"
      borderColor={`${tone}.emphasis`}
      overflow="hidden"
      bg="canvas.default"
    >
      <Box
        display="flex"
        alignItems="center"
        gap={1}
        px={2}
        py={1}
        borderBottom="1px solid"
        borderColor={`${tone}.muted`}
        bg={`${tone}.subtle`}
        flexShrink={0}
      >
        <Box display="flex" color={`${tone}.fg`}>
          {overA2A ? <BroadcastIcon size={14} /> : <DependabotIcon size={14} />}
        </Box>
        <Text sx={{ fontSize: 0, color: `${tone}.fg` }}>
          {overA2A ? 'A2A agent' : 'Subagent'}
        </Text>
        <Text sx={{ fontSize: 0, fontWeight: 'bold', color: `${tone}.fg` }}>
          {subagentName}
        </Text>
        {remote?.launch ? (
          <Text sx={{ fontSize: 0, color: `${tone}.fg`, opacity: 0.8 }}>
            {remote.launch}
          </Text>
        ) : null}
        {remote ? (
          <Link
            as="button"
            type="button"
            data-a2a-card-button
            onClick={() => setCardOpen(true)}
            sx={{ fontSize: 0, ml: 1 }}
          >
            card
          </Link>
        ) : null}
        <Text sx={{ fontSize: 0, color: `${tone}.fg`, ml: 'auto' }}>
          {progress}
        </Text>
      </Box>

      {cardOpen && remote ? (
        <Suspense fallback={null}>
          <A2AAgentDialog details={remote} onClose={() => setCardOpen(false)} />
        </Suspense>
      ) : null}

      <Box flex={1} minHeight={0} overflowY="auto">
        <ChatMessageList
          displayItems={displayItems}
          isLoading={!isDone}
          isStreaming={!isDone}
          showLoadingIndicator={!isDone}
          hideMessagesAfterToolUI={false}
          avatarConfig={avatarConfig}
          padding={2}
          onRespond={handleRespond}
          messagesEndRef={messagesEndRef as RefObject<HTMLDivElement>}
          emptyContent={
            <Box
              display="flex"
              alignItems="center"
              gap={1}
              color="fg.muted"
              p={2}
            >
              <Spinner size="small" />
              <Text sx={{ fontSize: 0 }}>Starting…</Text>
            </Box>
          }
        />
      </Box>
    </Card>
  );
}

// ---------------------------------------------------------------------------
// DefaultToolCallRenderer — reads approvals from the Zustand store,
// sends decisions over the shared WebSocket (no REST polling).
// ---------------------------------------------------------------------------

function DefaultToolCallRenderer({
  item,
  onRespond,
  mcpServers,
  density,
}: {
  item: ToolCallMessage;
  onRespond: RespondCallback;
  mcpServers?: readonly MarkedMcpServer[];
  density?: ChatDensity;
}) {
  const resultObject =
    item.result && typeof item.result === 'object'
      ? (item.result as Record<string, unknown>)
      : undefined;

  // Detect pending approval from tool result (pydantic-deferred mode)
  const isPendingFromResult =
    item.status === 'inProgress' && resultObject?.pending_approval === true;

  // Extract the approval_id carried in the tool result by the adapter.
  // This is always available when the SSE stream contained a
  // `tool-approval-request` event, even when the Zustand store has not been
  // populated (e.g. no monitoring WS open).
  const resultApprovalId =
    typeof resultObject?.approval_id === 'string'
      ? resultObject.approval_id
      : undefined;

  // In ai-agents-wrapper mode, the server blocks waiting for approval and
  // never sends a tool-result with pending_approval. The tool stays in
  // 'executing' status.
  const isExecuting = item.status === 'executing';

  const [decision, setDecision] = useState<'approved' | 'denied' | undefined>();

  const normalizedToolName = useMemo(
    () => normalizeName(item.toolName),
    [item.toolName],
  );

  // Skill tools (`run_skill_script`, `load_skill`, `read_skill_resource`) are
  // gated by the server under a synthetic approval ``tool_name`` of the form
  // ``skill:<skill_id>`` (see ``SkillsGuardrailCapability._request_skill_approval``).
  // Capture the skill id carried in the tool-call arguments so we can match
  // the inline approval button against that synthetic approval entry.
  const skillApprovalKey = useMemo(() => {
    // The base skill id, without an optional ``<name>:<version>`` suffix.
    const skillId = skillIdOfCall(item.toolName, item.args);
    return skillId ? `skill:${skillId}`.toLowerCase() : null;
  }, [item.toolName, item.args]);

  // Whose tool it is — its MCP server, skill, frontend tool set or runtime
  // tool — for the mark drawn before its name.
  const marks = useMemo(
    () => marksOfToolCall(item.toolName, item.args, mcpServers),
    [item.toolName, item.args, mcpServers],
  );

  // Read pending approvals from the Zustand store (fed by the agent-runtime WS).
  const approvals = useAgentRuntimeStore(s => s.approvals);

  // Prefer an exact match by approval id (when present in SSE tool result).
  const matchedByResultId = useMemo(() => {
    if (!resultApprovalId) return null;
    return approvals.find(a => a.uid === resultApprovalId) ?? null;
  }, [approvals, resultApprovalId]);

  // Match the synthetic ``skill:<id>`` approval for skill tool calls.  This
  // runs whenever the tool call is a skill tool so the inline Approve/Deny
  // buttons surface even when the server is blocked in
  // ``ToolApprovalManager.request_and_wait`` (status stays ``executing`` and
  // no ``pending_approval=True`` result is ever emitted).
  const matchedBySkill = useMemo(() => {
    if (!skillApprovalKey) return null;
    return (
      approvals.find(a => a.tool_name?.toLowerCase() === skillApprovalKey) ??
      null
    );
  }, [approvals, skillApprovalKey]);

  // Fallback to matching by tool name for inline approval flows that don't
  // always provide approval_id in the tool result payload.
  const matchedByName = useMemo(() => {
    if (!isPendingFromResult && !isExecuting) return null;
    return (
      approvals.find(a => normalizeName(a.tool_name) === normalizedToolName) ??
      null
    );
  }, [approvals, normalizedToolName, isPendingFromResult, isExecuting]);

  const matchedApproval = matchedByResultId ?? matchedBySkill ?? matchedByName;

  // Prefer the store-matched approval id, fall back to the id from the tool
  // result (SSE path). This ensures the approve/deny buttons work even when
  // the monitoring WS is not connected.
  const effectiveApprovalId = matchedApproval?.uid ?? resultApprovalId ?? null;

  // Reflect approval decisions that happened outside this card (e.g. sidebar).
  const externalDecision: 'approved' | 'denied' | undefined =
    matchedApproval?.status === 'approved'
      ? 'approved'
      : matchedApproval?.status === 'rejected'
        ? 'denied'
        : undefined;

  const makeDecision = useCallback(
    (action: 'approve' | 'reject') => {
      if (!effectiveApprovalId) return;
      const approved = action === 'approve';
      // Use ONLY the adapter continuation path (SSE/POST). Sending both WS and
      // continuation decisions can trigger duplicate approval cycles.
      setDecision(approved ? 'approved' : 'denied');
      onRespond({
        type: 'tool-approval-decision',
        approved,
        approvalId: effectiveApprovalId,
        toolName: item.toolName,
      });
    },
    [effectiveApprovalId, onRespond, item.toolName],
  );

  // Show approval UI when we have a confirmed pending approval (from result
  // or discovered via the store) or after a decision has been made.
  const hasApproval =
    isPendingFromResult || !!effectiveApprovalId || !!externalDecision;

  const approvalState: 'pending' | 'approved' | 'denied' | undefined =
    decision || externalDecision || (hasApproval ? 'pending' : undefined);

  const approvalDecisionSource: 'inline' | 'external' | undefined = decision
    ? 'inline'
    : externalDecision
      ? 'external'
      : undefined;

  /*
   * A delegation, either way it is spelled.
   *
   * A server-side harness delegates through one `delegate_task` tool that
   * names the subagent in its arguments; the in-page loop gives the parent
   * one tool *per* subagent, named after it. The store is keyed by the parent
   * tool call whichever way, so a call that has activity under its id is a
   * delegation — and the box below shows the run, boxed like the tool card
   * above it and named for who is running.
   */
  const delegationEvents = useAgentRuntimeSubagentActivity(item.toolCallId);
  const isSubagentDelegation =
    normalizedToolName === 'delegatetask' || delegationEvents.length > 0;
  const delegatedSubagentName =
    typeof item.args?.subagent_name === 'string'
      ? item.args.subagent_name
      : typeof item.args?.subagent === 'string'
        ? item.args.subagent
        : normalizedToolName === 'delegatetask'
          ? undefined
          : item.toolName;

  return (
    <>
      <ToolCallDisplay
        toolCallId={item.toolCallId}
        toolName={item.toolName}
        args={item.args}
        result={item.result}
        status={item.status}
        error={item.error}
        executionError={item.executionError}
        codeError={item.codeError}
        exitCode={item.exitCode}
        approvalRequired={hasApproval}
        approvalState={approvalState}
        approvalDecisionSource={approvalDecisionSource}
        approvalStands={matchedApproval ? standsOf(matchedApproval) : ''}
        onApprove={
          effectiveApprovalId && !decision && !externalDecision
            ? () => makeDecision('approve')
            : undefined
        }
        onDeny={
          effectiveApprovalId && !decision && !externalDecision
            ? () => makeDecision('reject')
            : undefined
        }
        approvalLoading={false}
        marks={marks}
        summary={item.summary}
        density={density}
      />
      {/* Refused for want of an account, in an anonymous conversation:
       *Sign in to use* it, at this turn. */}
      <AnonymousToolSignIn call={item} />
      {isSubagentDelegation && (
        <SubagentChatPanel
          toolCallId={item.toolCallId}
          subagentName={delegatedSubagentName}
        />
      )}
    </>
  );
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export function ChatMessageList({
  displayItems,
  actOn,
  upload,
  isLoading,
  isStreaming,
  showLoadingIndicator,
  hideMessagesAfterToolUI,
  avatarConfig,
  padding,
  notebookToolSurfacesId,
  emptyContent,
  messagesEndRef,
  onRespond,
  showTurnFooters = false,
  agentUsage,
  onRemoveItems,
  renderMessageFooter,
  saidMessageId,
  mcpServers,
  density = 'comfortable',
}: ChatMessageListProps) {
  /*
   * Who draws a tool call: the Reactor plugins of the page, when it has a
   * platform. Each plugin binds its own tools (`ToolBindings`) and renders its
   * own display types (`Renderers`), so two plugins never silence each other
   * and a tool nobody claims keeps the chat's own row. Subscribed to the
   * platform's revision, so a plugin enabled later redraws the transcript.
   */
  // A `Chat` given its agent's own UI plugins draws from their platform
  // (`agents/agentUiPlugins`); every other chat from the page's reactor.
  const agentUiPlatform = useContext(AgentUiPlatformContext);
  // The calls answered, for the agent's UI in the chat's chrome to read
  // (`agents/toolCards/toolResults`): the header chips say only what came back.
  const toolResults = useContext(ToolResultsContext);
  // A conversation started over (it held messages, it holds none): what its
  // calls said is forgotten, so the title bar starts over with it.
  const heldItems = useRef(false);
  useEffect(() => {
    if (displayItems.length === 0) {
      if (heldItems.current) {
        toolResults.clear();
      }
      heldItems.current = false;
      return;
    }
    heldItems.current = true;
    toolResults.record(displayItems as never);
  }, [toolResults, displayItems]);
  const pagePlatform = useOptionalReactorPlatform();
  const platform = agentUiPlatform ?? pagePlatform;
  useSyncExternalStore(
    platform?.subscribe ?? NO_SUBSCRIPTION,
    () => platform?.getRevision() ?? 0,
  );
  const compact = density === 'compact';
  if (compact) {
    // The balloon's: no avatars, no turn footers.
    avatarConfig = { ...avatarConfig, showAvatars: false };
    showTurnFooters = false;
  }
  if (displayItems.length === 0) {
    return <>{emptyContent}</>;
  }

  // Create respond callback for a tool call (human-in-the-loop)
  const createRespondCallback = (toolCallId: string): RespondCallback => {
    return (result: unknown) => {
      onRespond(toolCallId, result);
    };
  };

  // Every tool call draws something — a plugin's renderer or the chat's own
  // row — which is what hideMessagesAfterToolUI hides behind.
  const hasRenderedToolCall = displayItems.some(isToolCallMessage);

  /*
   * Turn boundaries: a turn opens at each of the person's messages and runs
   * to the item before the next one. The footer stands after a turn's last
   * item — attached by index, not to the item's own rendering, so a turn
   * whose closing item happens to be hidden still gets its accounting row.
   */
  const turnEnds = new Map<number, number>();
  if (showTurnFooters) {
    let start = -1;
    displayItems.forEach((item, index) => {
      const opensTurn =
        !isToolCallMessage(item) && (item as ChatMessage).role === 'user';
      if (opensTurn) {
        if (start >= 0) {
          turnEnds.set(index - 1, start);
        }
        start = index;
      }
    });
    if (start >= 0) {
      turnEnds.set(displayItems.length - 1, start);
    }
  }

  /** The turn as text: the person's ask, the answers, the tools by name. */
  const copyTurn = (start: number, end: number): Promise<void> => {
    const lines: string[] = [];
    for (let index = start; index <= end; index += 1) {
      const item = displayItems[index];
      if (isToolCallMessage(item)) {
        lines.push(`[tool · ${item.toolName}]`);
      } else {
        const message = item as ChatMessage;
        const text = getMessageText(message);
        if (text) {
          lines.push(message.role === 'user' ? `You: ${text}` : text);
        }
      }
    }
    return (
      navigator.clipboard?.writeText(lines.join('\n\n')) ?? Promise.resolve()
    );
  };

  const footerAt = (index: number): ReactNode => {
    const start = turnEnds.get(index);
    if (start === undefined) {
      return null;
    }
    const isLastTurn = index === displayItems.length - 1;
    const running = isLoading || isStreaming;
    return (
      <TurnFooter
        usage={agentUsage}
        live={isLastTurn && running}
        latest={isLastTurn && !running}
        padding={padding}
        onCopy={() => copyTurn(start, index)}
        onRemove={() =>
          onRemoveItems?.(
            displayItems.slice(start, index + 1).map(entry => entry.id),
          )
        }
      />
    );
  };

  /**
   * The person's turn an item belongs to: how many of their messages come
   * up to and including it. A footer's action on a turn names it by this.
   */
  const turnOfItem = (item: DisplayItem): number => {
    let turn = 0;
    for (const each of displayItems) {
      if (!isToolCallMessage(each) && each.role === 'user') {
        turn += 1;
      }
      if (each.id === item.id) {
        break;
      }
    }
    return turn;
  };

  const renderItem = (item: DisplayItem, index: number): ReactNode => {
    // ---- Tool call item ----
    if (isToolCallMessage(item)) {
      const respond =
        item.status === 'executing' || item.status === 'inProgress'
          ? createRespondCallback(item.toolCallId)
          : undefined;

      /*
            The row the chat would draw by itself — with the notebook's cell
            surfaces under it when a notebook was named — handed to the
            renderer as `defaultUI`, so a renderer composes with it or falls
            back to it rather than reimplementing it.
          */
      const row = (
        <DefaultToolCallRenderer
          item={item}
          onRespond={createRespondCallback(item.toolCallId)}
          mcpServers={mcpServers}
          density={density}
        />
      );
      const context: ToolCallRenderContext = {
        toolCallId: item.toolCallId,
        toolName: item.toolName,
        name: item.toolName,
        args: item.args,
        result: item.result,
        status: item.status,
        error: item.error,
        respond,
        defaultUI: row,
      };
      const defaultUI = notebookToolSurfacesId ? (
        <Suspense fallback={row}>
          <NotebookToolSurfaces
            documentId={notebookToolSurfacesId}
            context={context}
          />
        </Suspense>
      ) : (
        row
      );
      const display = platform
        ? resolveToolResult(platform, {
            toolName: item.toolName,
            result: item.result,
            toolCallId: item.toolCallId,
          })
        : undefined;
      const toolUI = display ? (
        agentUiPlatform ? (
          <PlatformDisplay
            platform={agentUiPlatform}
            display={display}
            context={{ ...context, defaultUI }}
            fallback={defaultUI}
          />
        ) : (
          <ReactorDisplay
            display={display}
            context={{ ...context, defaultUI }}
            fallback={defaultUI}
          />
        )
      ) : (
        defaultUI
      );

      return (
        <Box
          key={item.id}
          data-chat-tool-row={item.toolName}
          display="flex"
          flexDirection="column"
          alignItems="flex-start"
          /*
                  The full column. `maxWidth: '95%'` with content-driven
                  width left every tool card as wide as its longest line, so
                  a transcript of executions was a ragged stack of
                  differently-sized boxes. The default row still hugs its
                  content under `alignItems`; anything that declares
                  `width: '100%'` — the cell and output surfaces do — gets
                  the whole measure.
                */
          width="100%"
          px={padding}
          py={compact ? '2px' : 1}
        >
          {toolUI}
        </Box>
      );
    }

    // ---- Chat message item ----
    const message = item as ChatMessage;
    const isUser = message.role === 'user';
    const speaker = message.speaker;
    // Who wrote a person's message, as the runtime stamped it: drawn with
    // their face and name, so several people in one session read apart.
    // None (or `null`, stored before authors) keeps the plain look.
    const author = isUser && !speaker ? (message.author ?? null) : null;

    /*
     * A note — a wait, a failure, a stop — is not a speaker's turn: no
     * avatar, no side, no bubble. Centred and pill-shaped, the way the
     * transcript already sets apart what *happened* from what was *said*.
     */
    if (message.note) {
      const noteColor =
        message.note === 'failed'
          ? 'danger.fg'
          : message.note === 'waiting'
            ? 'attention.fg'
            : 'fg.muted';
      const NoteIcon =
        message.note === 'failed'
          ? XCircleFillIcon
          : message.note === 'waiting'
            ? ClockIcon
            : SkipIcon;
      return (
        <Box
          key={message.id}
          display="flex"
          justifyContent="center"
          px={padding}
          py={1}
        >
          <Card
            border
            shadow="none"
            variant="subtle"
            display="inline-flex"
            flexDirection="row"
            gap={2}
            alignItems="center"
            px={3}
            py={1}
            borderRadius={999}
            borderColor="border.muted"
            color={noteColor}
            fontSize={0}
            maxWidth="90%"
          >
            <NoteIcon size={14} />
            {speaker ? (
              <Text sx={{ fontWeight: 'semibold' }}>{speaker.name}</Text>
            ) : null}
            <Text sx={{ color: 'fg.muted' }}>{getMessageText(message)}</Text>
            {message.createdAt ? (
              <RelativeTime
                datetime={message.createdAt.toISOString()}
                sx={{ color: 'fg.muted' }}
              />
            ) : null}
          </Card>
        </Box>
      );
    }

    /*
     * An answer that says nothing, between two steps: no bubble. A model
     * opens a text message before its next tool call and writes nothing in
     * it. The last item is kept: an empty one there is an answer arriving.
     */
    if (!isUser && index < displayItems.length - 1 && isEmptyMessage(message)) {
      return null;
    }

    // Optionally hide assistant messages that follow a rendered tool call
    if (!isUser && hideMessagesAfterToolUI && hasRenderedToolCall) {
      const messageText = getMessageText(message);

      const prevIndex = index - 1;
      if (prevIndex >= 0) {
        const prevItem = displayItems[prevIndex];
        if (isToolCallMessage(prevItem)) {
          return null;
        }
      }

      // Check for HITL-specific patterns
      const hitlToolCall = displayItems.find(
        di =>
          isToolCallMessage(di) &&
          di.args &&
          'steps' in di.args &&
          Array.isArray(di.args.steps),
      ) as ToolCallMessage | undefined;

      if (hitlToolCall && messageText) {
        const steps = hitlToolCall.args.steps as Array<{
          description?: string;
        }>;
        const hasStepContent =
          steps.some(
            step =>
              step.description &&
              messageText
                .toLowerCase()
                .includes(step.description.toLowerCase().slice(0, 20)),
          ) ||
          /^\s*(\d+\.\s|[-*]\s|\*\*)/.test(messageText) ||
          messageText.includes('**Enabled**') ||
          messageText.includes('steps below');

        if (hasStepContent) {
          return null;
        }
      }
    }

    // The host's footer, asked once: a row only when it draws something —
    // told the person's turn the message belongs to.
    const messageFooter = renderMessageFooter?.(message, {
      turn: turnOfItem(message),
    });
    // The answer being said: marked by a bar and for assistive tech.
    const said = saidMessageId !== undefined && message.id === saidMessageId;

    return (
      <Box
        key={message.id}
        data-chat-message={message.role}
        data-voice-saying={said ? '' : undefined}
        aria-current={said ? 'true' : undefined}
        sx={
          said
            ? {
                boxShadow:
                  'inset 3px 0 0 var(--borderColor-accent-emphasis, #0969da)',
              }
            : undefined
        }
        display="flex"
        flexDirection="column"
        alignItems={isUser ? 'flex-end' : 'flex-start'}
        px={padding}
        py={compact ? '2px' : 1}
      >
        <Box
          display="flex"
          gap={2}
          flexDirection={isUser ? 'row-reverse' : 'row'}
          alignItems="flex-start"
          /*
                  Full width, always.

                  A full-width row is fixed ground for the bubble's
                  `maxWidth: '85%'`, whatever is streamed:
                  `row-reverse` pins the person's bubble to the right edge,
                  `row` pins the agent's to the left, and 85% means 85% of
                  the column whatever is being generated below.
                */
          width="100%"
        >
          {/* Avatar */}
          {avatarConfig.showAvatars && author ? (
            <MessageAuthorAvatar
              author={author}
              size={avatarConfig.avatarSize}
            />
          ) : null}
          {avatarConfig.showAvatars && !author && (
            <Box
              width={avatarConfig.avatarSize}
              height={avatarConfig.avatarSize}
              borderRadius="50%"
              bg={
                speaker
                  ? toneColorsOf(speaker.tone).emphasis
                  : isUser
                    ? avatarConfig.userAvatarBg
                    : avatarConfig.assistantAvatarBg
              }
              color={
                speaker
                  ? 'fg.onEmphasis'
                  : isUser
                    ? 'fg.default'
                    : 'var(--button-primary-fgColor-rest, var(--fgColor-onEmphasis))'
              }
              display="flex"
              alignItems="center"
              justifyContent="center"
              flexShrink={0}
              fontSize={speaker ? 0 : undefined}
              fontWeight={speaker ? 'bold' : undefined}
            >
              {speaker
                ? speaker.initials || '?'
                : isUser
                  ? avatarConfig.userAvatar
                  : avatarConfig.assistantAvatar}
            </Box>
          )}

          <Box maxWidth={compact ? '92%' : '85%'} minWidth={0}>
            {/* Speaker header — who said it, and who it was said to */}
            {speaker ? (
              <Box
                display="flex"
                gap={2}
                alignItems="baseline"
                flexWrap="wrap"
                flexDirection={isUser ? 'row-reverse' : 'row'}
                mb={1}
              >
                <Text
                  sx={{
                    fontWeight: 'semibold',
                    fontSize: 1,
                    color: toneColorsOf(speaker.tone).fg,
                  }}
                >
                  {speaker.name}
                </Text>
                {message.directedTo ? (
                  <>
                    <Text
                      sx={{
                        color: 'fg.muted',
                        fontSize: 0,
                        display: 'inline-flex',
                        alignItems: 'center',
                        gap: 1,
                      }}
                    >
                      {message.steer ? 'steers' : 'asks'}{' '}
                      <ArrowRightIcon size={12} />
                    </Text>
                    <Text
                      sx={{
                        fontWeight: 'semibold',
                        fontSize: 1,
                        color: toneColorsOf(message.directedTo.tone).fg,
                      }}
                    >
                      {message.directedTo.name}
                    </Text>
                  </>
                ) : speaker.role ? (
                  <Label size="small">{speaker.role}</Label>
                ) : null}
                {message.createdAt ? (
                  <RelativeTime
                    datetime={message.createdAt.toISOString()}
                    sx={{ fontSize: 0, color: 'fg.muted' }}
                  />
                ) : null}
              </Box>
            ) : null}

            {/* Author header — who wrote a person's message */}
            {author ? (
              <Box
                display="flex"
                gap={2}
                alignItems="baseline"
                flexWrap="wrap"
                flexDirection="row-reverse"
                mb={1}
              >
                <MessageAuthorName author={author} />
                {message.createdAt ? (
                  <RelativeTime
                    datetime={message.createdAt.toISOString()}
                    sx={{ fontSize: 0, color: 'fg.muted' }}
                  />
                ) : null}
              </Box>
            ) : null}

            {/* Message bubble */}
            <Box
              p={compact ? 1 : 2}
              px={compact ? 2 : 2}
              overflowX="auto"
              // The theme's bubble: today's 6px elsewhere.
              borderRadius="bubble"
              // A message arriving, at the theme's pace: no
              // motion in a theme that sets none, nor when motion is reduced.
              animation="chatMessageArrive var(--theme-motion-message) var(--theme-motion-easing) both"
              reducedMotion={{ animation: 'none' }}
              backgroundColor={
                isUser
                  ? 'accent.emphasis'
                  : speaker
                    ? toneColorsOf(speaker.tone).subtle
                    : 'canvas.subtle'
              }
              border={!isUser && speaker ? '1px solid' : undefined}
              borderColor={
                !isUser && speaker
                  ? toneColorsOf(speaker.tone).muted
                  : undefined
              }
              // Use primary-button text token for better contrast when
              // accent.emphasis is bright (e.g. Matrix dark theme).
              color={
                isUser
                  ? 'var(--button-primary-fgColor-rest, var(--fgColor-onEmphasis))'
                  : 'fg.default'
              }
              sx={{
                '@keyframes chatMessageArrive': {
                  from: { opacity: 0, transform: 'translateY(4px)' },
                  to: { opacity: 1, transform: 'none' },
                },
                ...streamdownCodeBlockStyles,
              }}
            >
              {/* Tool chips — the turn's own tool calls, named rather than carded */}
              {message.toolChips?.length ? (
                <Box display="flex" gap={1} flexWrap="wrap" mb={2}>
                  {message.toolChips.map((label, chipIndex) => (
                    <Label
                      key={`${label}-${chipIndex}`}
                      variant="secondary"
                      size="small"
                    >
                      <Box
                        as="span"
                        display="inline-flex"
                        gap={1}
                        alignItems="center"
                      >
                        <ToolsIcon size={10} /> {label}
                      </Box>
                    </Label>
                  ))}
                </Box>
              ) : null}
              {isUser ? (
                (() => {
                  // A submitted form is drawn as the form, not as the JSON
                  // the agent reads — see `formSubmission`.
                  const text = getMessageText(message);
                  const submission = parseFormSubmission(text);
                  return submission ? (
                    <FormSubmissionMessage submission={submission} />
                  ) : (
                    <Text
                      sx={{
                        fontSize: compact ? 0 : 1,
                        whiteSpace: 'pre-wrap',
                        wordBreak: 'break-word',
                      }}
                    >
                      {/* Said aloud: a small microphone, and its name. */}
                      {message.metadata?.input === 'voice' ? (
                        <Box
                          as="span"
                          data-spoken=""
                          title="Said aloud"
                          aria-label="Said aloud:"
                          display="inline-flex"
                          verticalAlign="text-bottom"
                          mr={1}
                          opacity={0.85}
                        >
                          <MicrophoneIcon size={14} aria-hidden="true" />
                        </Box>
                      ) : null}
                      {text}
                    </Text>
                  );
                })()
              ) : message.live && !getMessageText(message) ? (
                <TypingDots size={6} />
              ) : (
                <ChatMarkdown
                  density={density}
                  text={getMessageText(message) || (isStreaming ? '...' : '')}
                />
              )}
            </Box>
            {/* The files sent with it: a chip each, its details on hover. */}
            {isUser && Array.isArray(message.metadata?.files) ? (
              <Box
                data-message-files=""
                display="flex"
                flexWrap="wrap"
                justifyContent="flex-end"
                gap={1}
                mt={1}
                aria-label="Files sent"
              >
                {(
                  message.metadata.files as Array<{
                    name: string;
                    type: string;
                    size: number;
                  }>
                ).map((file, fileIndex) => (
                  <FileChip key={`${file.name}-${fileIndex}`} file={file} />
                ))}
              </Box>
            ) : null}
            {/* What it shows besides its words: each
                display drawn by its type's renderer, else its text. */}
            {message.displays?.length ? (
              <Box
                data-chat-displays=""
                display="flex"
                flexDirection="column"
                gap={2}
                mt={2}
                width="100%"
              >
                {message.displays.map(display =>
                  platform ? (
                    <ReactorDisplay
                      key={display.id}
                      display={display}
                      act={actOn?.(display)}
                      upload={upload}
                    />
                  ) : (
                    <DisplayText key={display.id} display={display} />
                  ),
                )}
              </Box>
            ) : null}
            {messageFooter ? (
              <Box
                display="flex"
                gap={2}
                alignItems="center"
                mt={1}
                flexWrap="wrap"
                flexDirection={isUser ? 'row-reverse' : 'row'}
              >
                {messageFooter}
              </Box>
            ) : null}
          </Box>
        </Box>
      </Box>
    );
  };

  return (
    <>
      {displayItems.map((item, index) => {
        const itemUI = renderItem(item, index);
        const footer = footerAt(index);
        if (itemUI === null && footer === null) {
          return null;
        }
        return (
          <Fragment key={item.id}>
            {itemUI}
            {footer}
          </Fragment>
        );
      })}

      {/* Typing indicator cursor — shows when waiting for response */}
      {showLoadingIndicator && (isLoading || isStreaming) && (
        <Box
          data-chat-typing=""
          display="flex"
          alignItems="flex-start"
          px={padding}
          py={1}
        >
          <Box display="flex" gap={2} alignItems="flex-start">
            {/* Avatar */}
            {avatarConfig.showAvatars && (
              <Box
                width={avatarConfig.avatarSize}
                height={avatarConfig.avatarSize}
                borderRadius="50%"
                bg={avatarConfig.assistantAvatarBg}
                color="var(--button-primary-fgColor-rest, var(--fgColor-onEmphasis))"
                display="flex"
                alignItems="center"
                justifyContent="center"
                flexShrink={0}
              >
                {avatarConfig.assistantAvatar}
              </Box>
            )}
            {/* Pulsing cursor dots */}
            <Box
              display="flex"
              alignItems="center"
              p={compact ? 1 : 2}
              borderRadius="var(--theme-radius-bubble, 6px)"
              bg="canvas.subtle"
              minHeight={compact ? '20px' : '32px'}
            >
              <TypingDots />
            </Box>
          </Box>
        </Box>
      )}
      <div ref={messagesEndRef} />
    </>
  );
}
