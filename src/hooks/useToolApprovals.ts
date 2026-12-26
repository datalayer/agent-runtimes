/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * What waits for a person's yes, and their answer: the approvals of the
 * AI Agents service, over its websocket (`portable/approvalsSocket`).
 *
 * Every hook of a page reads one connection, one per signed-in person, kept
 * open while one of them is mounted. A decision ends when the server answers
 * it: `mutateAsync` resolves with the approval as settled, or rejects with
 * `ApprovalRefused`, whose message is a sentence to show.
 *
 * @module hooks/useToolApprovals
 */

import {
  useCallback,
  useEffect,
  useMemo,
  useState,
  useSyncExternalStore,
} from 'react';
import { useCoreStore, useIAMStore } from '@datalayer/core/lib/state';
import { DEFAULT_SERVICE_URLS } from '@datalayer/core/lib/api/constants';
import type { ToolApprovalFilters } from '../types/tool-approvals';
import type { ApprovalRecord } from '../portable/approvals';
import {
  ApprovalRefused,
  ApprovalsSocket,
  APPROVALS_SOCKET_WORDS,
  PERSONAL_APPROVALS,
  approvalScopeKey,
  approvalsSocketUrl,
  type ApprovalScope,
  type ApprovalsConnection,
  type ApprovalsList,
  type SocketLike,
} from '../portable/approvalsSocket';

export type { ApprovalRecord, ApprovalScope };

// ─── The connection ──────────────────────────────────────────────────

const sockets = new Map<string, ApprovalsSocket>();

/** The one connection to an address. */
function socketAt(url: string): ApprovalsSocket {
  let socket = sockets.get(url);
  if (!socket) {
    socket = new ApprovalsSocket(() => new WebSocket(url) as SocketLike);
    sockets.set(url, socket);
  }
  return socket;
}

const NOTHING: ApprovalsList = { approvals: null, error: '' };
const nothingToHear = (): (() => void) => () => undefined;

/** The signed-in person's connection, watching a scope while mounted; `null` signed out. */
function useApprovalsSocket(scope: ApprovalScope): ApprovalsSocket | null {
  const token = useIAMStore((s: { token?: string | null }) => s.token) ?? '';
  const aiAgentsUrl =
    useCoreStore(
      (s: { configuration?: { aiAgentsUrl?: string } }) =>
        s.configuration?.aiAgentsUrl,
    ) ?? DEFAULT_SERVICE_URLS.AI_AGENTS;
  const socket = useMemo(
    () => (token ? socketAt(approvalsSocketUrl(aiAgentsUrl, token)) : null),
    [aiAgentsUrl, token],
  );
  const key = approvalScopeKey(scope);
  useEffect(
    () => socket?.watch(scope),
    // The scope by what it says: a new object saying the same is the same.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [socket, key],
  );
  return socket;
}

function useConnection(socket: ApprovalsSocket | null): ApprovalsConnection {
  return useSyncExternalStore(
    useCallback(
      listener => (socket ? socket.subscribe(listener) : nothingToHear()),
      [socket],
    ),
    () => socket?.connection ?? 'closed',
    () => 'closed',
  );
}

// ─── The lists ───────────────────────────────────────────────────────

/** The approvals asked for, and whether they were read. */
export type ApprovalsQuery = {
  data: { approvals: ApprovalRecord[]; total: number } | undefined;
  /** Not read yet, and nothing said why. */
  isLoading: boolean;
  isError: boolean;
  error: Error | null;
  connectionState: ApprovalsConnection;
};

const matches = (
  approval: ApprovalRecord,
  filters: ToolApprovalFilters | undefined,
): boolean =>
  (!filters?.agentId || approval.agent_id === filters.agentId) &&
  (!filters?.status || approval.status === filters.status) &&
  (!filters?.toolName || approval.tool_name === filters.toolName);

/**
 * The approvals of a person, or of an organization or a team they may read,
 * newest first, as they change.
 */
export function useToolApprovalsQuery(
  filters?: ToolApprovalFilters,
  scope: ApprovalScope = PERSONAL_APPROVALS,
): ApprovalsQuery {
  const socket = useApprovalsSocket(scope);
  const connectionState = useConnection(socket);
  const read = (): ApprovalsList => socket?.list(scope) ?? NOTHING;
  const list = useSyncExternalStore(
    useCallback(
      listener => (socket ? socket.subscribe(listener) : nothingToHear()),
      [socket],
    ),
    read,
    () => NOTHING,
  );
  const { agentId, status, toolName } = filters ?? {};
  return useMemo(() => {
    const approvals = list.approvals?.filter(approval =>
      matches(approval, { agentId, status, toolName }),
    );
    return {
      data: approvals && { approvals, total: approvals.length },
      isLoading: Boolean(socket) && !list.approvals && !list.error,
      isError: Boolean(list.error),
      error: list.error ? new Error(list.error) : null,
      connectionState,
    };
  }, [list, agentId, status, toolName, socket, connectionState]);
}

/** How many wait for the person. */
export function usePendingApprovalCount(): { data: { count: number } } {
  const { data } = useToolApprovalsQuery({ status: 'pending' });
  const count = data?.total ?? 0;
  return useMemo(() => ({ data: { count } }), [count]);
}

// ─── The answers ─────────────────────────────────────────────────────

export type ApprovalAnswer = { id: string; note?: string };

export type ApprovalMutation = {
  isPending: boolean;
  /** The approval being answered, and why the last one was refused. */
  variables: ApprovalAnswer | null;
  error: Error | null;
  /** Answer one; a refusal is kept in `error`. */
  mutate: (answer: ApprovalAnswer) => void;
  /** Answer one: the approval as settled, or `ApprovalRefused`. */
  mutateAsync: (answer: ApprovalAnswer) => Promise<ApprovalRecord>;
  /** Live connection state, so a button can say why it waits. */
  connectionState: ApprovalsConnection;
};

function useApprovalMutation(
  send: (
    socket: ApprovalsSocket,
    answer: ApprovalAnswer,
  ) => Promise<ApprovalRecord>,
): ApprovalMutation {
  const socket = useApprovalsSocket(PERSONAL_APPROVALS);
  const connectionState = useConnection(socket);
  const [sending, setSending] = useState(0);
  const [variables, setVariables] = useState<ApprovalAnswer | null>(null);
  const [error, setError] = useState<Error | null>(null);

  const mutateAsync = useCallback(
    async (answer: ApprovalAnswer) => {
      setSending(count => count + 1);
      setVariables(answer);
      setError(null);
      try {
        if (!socket) {
          throw new ApprovalRefused(APPROVALS_SOCKET_WORDS.offline, 0);
        }
        return await send(socket, answer);
      } catch (why) {
        setError(why as Error);
        throw why;
      } finally {
        setSending(count => count - 1);
      }
    },
    [socket, send],
  );
  const mutate = useCallback(
    (answer: ApprovalAnswer) => {
      // Said in `error`, where the caller shows it.
      mutateAsync(answer).catch(() => undefined);
    },
    [mutateAsync],
  );
  return useMemo(
    () => ({
      isPending: sending > 0,
      variables,
      error,
      mutate,
      mutateAsync,
      connectionState,
    }),
    [sending, variables, error, mutate, mutateAsync, connectionState],
  );
}

const approve = (socket: ApprovalsSocket, { id, note }: ApprovalAnswer) =>
  socket.decide(id, true, note);
const reject = (socket: ApprovalsSocket, { id, note }: ApprovalAnswer) =>
  socket.decide(id, false, note);
const read = (socket: ApprovalsSocket, { id }: ApprovalAnswer) =>
  socket.markRead(id, true);
const unread = (socket: ApprovalsSocket, { id }: ApprovalAnswer) =>
  socket.markRead(id, false);
const remove = (socket: ApprovalsSocket, { id }: ApprovalAnswer) =>
  socket.remove(id);

export const useApproveToolRequest = (): ApprovalMutation =>
  useApprovalMutation(approve);

export const useRejectToolRequest = (): ApprovalMutation =>
  useApprovalMutation(reject);

export const useMarkToolApprovalRead = (): ApprovalMutation =>
  useApprovalMutation(read);

export const useMarkToolApprovalUnread = (): ApprovalMutation =>
  useApprovalMutation(unread);

/** Take one off the person's list, on every surface; what waits on it is told nothing. */
export const useDeleteToolApproval = (): ApprovalMutation =>
  useApprovalMutation(remove);

/** The list and every answer, for a page about the approvals themselves. */
export function useToolApprovals(
  filters?: ToolApprovalFilters,
  scope: ApprovalScope = PERSONAL_APPROVALS,
) {
  return {
    approvalsQuery: useToolApprovalsQuery(filters, scope),
    pendingCountQuery: usePendingApprovalCount(),
    approve: useApproveToolRequest(),
    reject: useRejectToolRequest(),
    markRead: useMarkToolApprovalRead(),
    markUnread: useMarkToolApprovalUnread(),
    remove: useDeleteToolApproval(),
  };
}
