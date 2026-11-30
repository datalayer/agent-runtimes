/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Runtimes mixin for managing computational environments and runtime instances.
 * @module client/mixins/RuntimesMixin
 */

import * as environments from '../../api/runtimes/environments';
import * as runtimes from '../../api/runtimes/runtimes';
import * as snapshots from '../../api/runtimes/snapshots';
import type { CreateRuntimeRequest } from '../../models/RuntimeDTO';
import type { IRuntimeKind } from '../../models/Runtime';
import type { CreateCodeSandboxSnapshotRequest } from '../../models/CodeSandboxSnapshotDTO';
import type {
  RuntimeMemory,
  RuntimeMemoryShare,
  ListRuntimeMemoriesOptions,
} from '../../api/runtimes/runtimes';
import type { Constructor } from '@datalayer/core/lib/client/utils/mixins';
import { EnvironmentDTO } from '../../models/EnvironmentDTO';
import { RuntimeDTO } from '../../models/RuntimeDTO';
import { CodeSandboxSnapshotDTO } from '../../models/CodeSandboxSnapshotDTO';
import { HealthCheck } from '@datalayer/core/lib/models/HealthCheck';

/** What creating a runtime is asked for, when it is asked with an object. */
export interface CreateRuntimeOptions {
  /**
   * A platform environment by its name, or an environment somebody built,
   * named `<account-handle>/<name>` or by its uid.
   */
  environmentName: string;
  /**
   * Which version of a user environment to launch: its number, or a version
   * uid. Absent means the version its owner promoted.
   */
  environmentVersion?: number | string;
  /** Type of runtime */
  type?: 'notebook' | 'terminal' | 'job';
  /** User-friendly name for the runtime */
  givenName?: string;
  /** How long to reserve, in minutes */
  minutesLimit?: number;
  /** Snapshot to restore into the runtime */
  fromSnapshotId?: string;
}

/** Options for ensuring a runtime is available. */
export interface EnsureRuntimeOptions {
  /** Name of the environment to use */
  environmentName?: string;
  /** Maximum credits to allocate */
  creditsLimit?: number;
  /** Whether to wait for runtime to be ready */
  waitForReady?: boolean;
  /** Maximum time to wait for ready state (ms) */
  maxWaitTime?: number;
  /** Whether to reuse existing suitable runtime */
  reuseExisting?: boolean;
  /** Snapshot ID to create runtime from */
  snapshotId?: string;
}

/** Runtimes mixin providing computational environment and runtime management. */
export function RuntimesMixin<TBase extends Constructor>(Base: TBase) {
  return class extends Base {
    // ========================================================================
    // Helper Functions
    // ========================================================================

    _extractRuntimeName(runtimeNameOrInstance: string | RuntimeDTO): string {
      return typeof runtimeNameOrInstance === 'string'
        ? runtimeNameOrInstance
        : runtimeNameOrInstance.runtimeName;
    }

    _extractSnapshotId(
      snapshotIdOrInstance: string | CodeSandboxSnapshotDTO,
    ): string {
      return typeof snapshotIdOrInstance === 'string'
        ? snapshotIdOrInstance
        : snapshotIdOrInstance.uid;
    }
    // ========================================================================
    // Environments
    // ========================================================================

    /**
     * List all available computational environments.
     * @returns Array of Environment model instances
     */
    async listEnvironments(): Promise<EnvironmentDTO[]> {
      const token = (this as any).getToken();
      const runtimesUrl = (this as any).getRuntimesUrl();
      const response = await environments.listEnvironments(token, runtimesUrl);
      // Save for later use after first call
      (this as any).environments = response.environments.map(
        env => new EnvironmentDTO(env, this as any),
      );
      return (this as any).environments;
    }

    // ========================================================================
    // Runtimes
    // ========================================================================

    /**
     * Create a new computational runtime.
     *
     * Asked either with an options object — which is the only way to pin a
     * version of a user environment — or with the positional arguments
     * every caller used before there were versions.
     *
     * @param environmentNameOrOptions - The environment's name, or the options
     * @param type - Type of runtime
     * @param givenName - User-friendly name for the runtime
     * @param minutesLimit - How long to reserve, in minutes
     * @param fromSnapshotId - Snapshot to restore
     * @returns Created runtime
     */
    async createRuntime(
      environmentNameOrOptions: string | CreateRuntimeOptions,
      type?: 'notebook' | 'terminal' | 'job',
      givenName?: string,
      minutesLimit?: number,
      fromSnapshotId?: string,
    ): Promise<RuntimeDTO> {
      const options: CreateRuntimeOptions =
        typeof environmentNameOrOptions === 'string'
          ? {
              environmentName: environmentNameOrOptions,
              type,
              givenName,
              minutesLimit,
              fromSnapshotId,
            }
          : environmentNameOrOptions;
      const { environmentName, environmentVersion } = options;
      if (!(this as any).environments) {
        await this.listEnvironments();
      }

      if ((this as any).environments) {
        const env = (this as any).environments.find(
          (e: EnvironmentDTO) => e.name === environmentName,
        );
        if (!env) {
          throw new Error(
            `Environment "${environmentName}" not found. Available environments: ${(this as any).environments.map((e: EnvironmentDTO) => e.name).join(', ')}`,
          );
        } else {
          const token = (this as any).getToken();
          const runtimesUrl = (this as any).getRuntimesUrl();
          /*
           * What a second costs is READ FROM THE LISTING, never written here:
           * a platform entry carries its pool's rate, a user environment the
           * rate of the size class its promoted version names. A
           * class nothing prices is refused rather than reserved at zero,
           * which would ask for a runtime the platform will not start.
           */
          if (env.sizeClass && !env.burningRate) {
            throw new Error(
              `Environment "${environmentName}" runs on the size class "${env.sizeClass}", ` +
                'which has no burning rate: it cannot be priced, so no runtime is created.',
            );
          }
          const creditsLimit = (this as any).calculateCreditsFromMinutes(
            options.minutesLimit,
            env.burningRate,
          );

          const data: CreateRuntimeRequest = {
            environment: {
              name: environmentName,
              // Additive: without it this is the request runtimes have always
              // been created with, and the platform resolves the promoted
              // version itself.
              ...(environmentVersion !== undefined && environmentVersion !== ''
                ? { version: environmentVersion }
                : {}),
            },
            type: options.type ?? 'notebook',
            given_name: options.givenName,
            credits_limit: creditsLimit,
            from: options.fromSnapshotId,
          };

          const response = await runtimes.createRuntime(
            token,
            data,
            runtimesUrl,
          );
          return new RuntimeDTO(response.runtime, this as any);
        }
      } else {
        throw new Error('Environments not loaded');
      }
    }

    /**
     * List the runtimes, of one kind or of every kind.
     * @param kind - Only the runtimes of this kind, as the Operator says it
     * @returns Array of runtimes
     */
    async listRuntimes(kind?: IRuntimeKind): Promise<RuntimeDTO[]> {
      const token = (this as any).getToken();
      const runtimesUrl = (this as any).getRuntimesUrl();
      const response = await runtimes.listRuntimes(token, runtimesUrl, kind);
      return response.runtimes.map(r => new RuntimeDTO(r, this as any));
    }

    /**
     * Get details for a specific runtime by pod name.
     * @param runtimeName - Runtime pod name
     * @returns Runtime details
     */
    async getRuntime(runtimeName: string): Promise<RuntimeDTO> {
      const token = (this as any).getToken();
      const runtimesUrl = (this as any).getRuntimesUrl();
      const runtimeData = await runtimes.getRuntime(
        token,
        runtimeName,
        runtimesUrl,
      );
      return new RuntimeDTO(runtimeData, this as any);
    }

    /**
     * Delete a runtime permanently.
     * @param runtimeName - Runtime pod name
     */
    async deleteRuntime(runtimeName: string): Promise<void> {
      const token = (this as any).getToken();
      const runtimesUrl = (this as any).getRuntimesUrl();
      await runtimes.deleteRuntime(token, runtimeName, runtimesUrl);
    }

    /**
     * List persisted memories for the authenticated caller.
     *
     * Backend scoping rules apply: non-admin callers are limited to their own
     * personal account.
     */
    async listRuntimeMemories(
      options: ListRuntimeMemoriesOptions = {},
    ): Promise<RuntimeMemory[]> {
      const token = (this as any).getToken();
      const runtimesUrl = (this as any).getRuntimesUrl();
      const response = await runtimes.listRuntimeMemories(
        token,
        options,
        runtimesUrl,
      );
      return response.memories;
    }

    /**
     * Fetch one persisted memory by id.
     */
    async getRuntimeMemory(memoryId: string): Promise<RuntimeMemory> {
      const token = (this as any).getToken();
      const runtimesUrl = (this as any).getRuntimesUrl();
      const response = await runtimes.getRuntimeMemory(
        token,
        memoryId,
        runtimesUrl,
      );
      return response.memory;
    }

    /**
     * Forget one of the caller's own memories; answers how many were forgotten.
     */
    async forgetRuntimeMemory(memoryId: string): Promise<number> {
      const token = (this as any).getToken();
      const runtimesUrl = (this as any).getRuntimesUrl();
      const response = await runtimes.forgetRuntimeMemory(
        token,
        memoryId,
        runtimesUrl,
      );
      return response.forgotten;
    }

    /**
     * Correct one of the caller's own memories in place: its
     * words become `text`, kept with who corrected it and when.
     */
    async correctRuntimeMemory(
      memoryId: string,
      text: string,
    ): Promise<RuntimeMemory> {
      const token = (this as any).getToken();
      const runtimesUrl = (this as any).getRuntimesUrl();
      const response = await runtimes.correctRuntimeMemory(
        token,
        memoryId,
        text,
        runtimesUrl,
      );
      return response.memory;
    }

    /**
     * Forget everything an agent or application (`app:<uid>`) remembers of
     * the caller, no more than the `count` confirmed.
     */
    async forgetRuntimeMemories(
      agentId: string,
      count: number,
    ): Promise<number> {
      const token = (this as any).getToken();
      const runtimesUrl = (this as any).getRuntimesUrl();
      const response = await runtimes.forgetRuntimeMemories(
        token,
        agentId,
        count,
        runtimesUrl,
      );
      return response.forgotten;
    }

    /**
     * The caller's allowances to share what an application remembers of
     * them with another, by `source` or by `reader`.
     */
    async listRuntimeMemoryShares(filter: {
      source?: string;
      reader?: string;
    }): Promise<RuntimeMemoryShare[]> {
      const token = (this as any).getToken();
      const runtimesUrl = (this as any).getRuntimesUrl();
      return runtimes.listRuntimeMemoryShares(token, filter, runtimesUrl);
    }

    /** Allow `reader` to use what `source` remembers of the caller. */
    async allowRuntimeMemoryShare(
      source: string,
      reader: string,
    ): Promise<RuntimeMemoryShare> {
      const token = (this as any).getToken();
      const runtimesUrl = (this as any).getRuntimesUrl();
      return runtimes.allowRuntimeMemoryShare(
        token,
        source,
        reader,
        runtimesUrl,
      );
    }

    /** Stop sharing what `source` remembers of the caller with `reader`. */
    async stopRuntimeMemoryShare(
      source: string,
      reader: string,
    ): Promise<void> {
      const token = (this as any).getToken();
      const runtimesUrl = (this as any).getRuntimesUrl();
      await runtimes.stopRuntimeMemoryShare(token, source, reader, runtimesUrl);
    }

    /**
     * Terminate all runtimes.
     * Lists all runtimes and deletes them in parallel.
     * @returns Array of results for each deletion (fulfilled or rejected)
     */
    async terminateAllRuntimes(): Promise<PromiseSettledResult<void>[]> {
      const token = (this as any).getToken();
      const runtimesUrl = (this as any).getRuntimesUrl();

      // List all runtimes
      const response = await runtimes.listRuntimes(token, runtimesUrl);

      // Delete all runtimes in parallel
      const deletePromises = response.runtimes.map(runtime =>
        runtimes.deleteRuntime(token, runtime.runtime_name, runtimesUrl),
      );

      return Promise.allSettled(deletePromises);
    }

    // ========================================================================
    // Snapshots
    // ========================================================================

    /**
     * Create a snapshot of a runtime.
     * @param runtimeName - Pod name of the runtime to snapshot
     * @param name - Name for the snapshot
     * @param description - Description of the snapshot
     * @param stop - Whether to stop the runtime after creating snapshot (defaults to false)
     * @returns Created snapshot
     */
    async createSnapshot(
      runtimeName: string,
      name: string,
      description: string,
      stop: boolean = false,
    ): Promise<CodeSandboxSnapshotDTO> {
      const token = (this as any).getToken();
      const runtimesUrl = (this as any).getRuntimesUrl();

      const data: CreateCodeSandboxSnapshotRequest = {
        runtime_name: runtimeName,
        name,
        description,
        stop,
      };

      const response = await snapshots.createSnapshot(token, data, runtimesUrl);
      return new CodeSandboxSnapshotDTO(response.snapshot, this as any);
    }

    /**
     * List all code sandbox snapshots.
     * @returns Array of snapshots
     */
    async listSnapshots(): Promise<CodeSandboxSnapshotDTO[]> {
      const token = (this as any).getToken();
      const runtimesUrl = (this as any).getRuntimesUrl();
      const response = await snapshots.listSnapshots(token, runtimesUrl);
      return response.snapshots.map(
        s => new CodeSandboxSnapshotDTO(s, this as any),
      );
    }

    /**
     * Get details for a specific snapshot by ID.
     * @param id - Snapshot ID
     * @returns Snapshot details
     */
    async getSnapshot(id: string): Promise<CodeSandboxSnapshotDTO> {
      const token = (this as any).getToken();
      const runtimesUrl = (this as any).getRuntimesUrl();
      const response = await snapshots.getSnapshot(token, id, runtimesUrl);
      return new CodeSandboxSnapshotDTO(response.snapshot, this as any);
    }

    /**
     * Delete a snapshot permanently.
     * @param id - Snapshot ID
     */
    async deleteSnapshot(id: string): Promise<void> {
      const token = (this as any).getToken();
      const runtimesUrl = (this as any).getRuntimesUrl();
      await snapshots.deleteSnapshot(token, id, runtimesUrl);
    }

    // ========================================================================
    // Service Health Checks
    // ========================================================================

    /**
     * Check the health status of the Runtimes service.
     * @returns Health check result with status and response time
     */
    async checkRuntimesHealth(): Promise<HealthCheck> {
      const startTime = Date.now();
      const errors: string[] = [];
      let status: string;
      let healthy = false;

      try {
        // Test basic connectivity by listing environments (lightweight operation)
        const environments = await this.listEnvironments();
        const responseTime = Date.now() - startTime;

        if (Array.isArray(environments)) {
          healthy = true;
          status = 'operational';
        } else {
          status = 'degraded';
          errors.push('Unexpected response format from environments endpoint');
        }

        return new HealthCheck(
          {
            healthy,
            status,
            responseTime,
            errors,
            timestamp: new Date(),
          },
          this as any,
        );
      } catch (error) {
        const responseTime = Date.now() - startTime;
        status = 'down';
        errors.push(`Service unreachable: ${error}`);

        return new HealthCheck(
          {
            healthy: false,
            status,
            responseTime,
            errors,
            timestamp: new Date(),
          },
          this as any,
        );
      }
    }
  };
}
