/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The end of an agent's runtime, running or paused.
 *
 * @module hooks/useTerminateAgent
 */

import { useMutation, useQueryClient } from '@tanstack/react-query';
import { agentQueryKeys } from './useAgentRuntimes';

export type TerminateAgentParams = {
  runtimeName: string;
};

/**
 * Hook to terminate an agent runtime (delete it), running or paused.
 */
export function useTerminateAgent() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async (params: TerminateAgentParams) => {
      const { iamStore, coreStore } = await import('@datalayer/core/lib/state');
      const token = iamStore.getState().token || '';
      const runtimesUrl = coreStore.getState().configuration?.runtimesUrl || '';
      const { deleteRuntime } = await import('../api/runtimes/runtimes');
      return deleteRuntime(token, params.runtimeName, runtimesUrl);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({
        queryKey: agentQueryKeys.agentRuntimes.all(),
      });
    },
  });
}
