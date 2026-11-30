/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

import { Kernel } from '@jupyterlab/services';

export const BACKWARDS_COMPATIBLE_KERNEL_TYPES_MAP = {
  // Backwards compatible mapping.
  default: 'notebook' as IRuntimeType,
  snippet: 'cell' as IRuntimeType,
  notebook: 'notebook' as IRuntimeType,
  cell: 'cell' as IRuntimeType,
};

/**
 * Error thrown when a runtime has been created
 * but it can ont be reached.
 */
export class RuntimeUnreachable extends Error {
  name = 'RuntimeUnreachable';
}

/**
 * Runtime location.
 */
export type IRuntimeLocation = 'browser' | 'local' | string;

/**
 * A live runtime.
 *
 * Composition of the control-plane runtime pod ({@link IRuntimeRecord}) and the
 * JupyterLab kernel model ({@link Kernel.IModel}, e.g. `id`, `name`,
 * `execution_state`). This is the canonical shape used across the app once a
 * pod has an attached kernel: `IRuntimeRecord` supplies the pod/control-plane
 * fields (snake_case) and `Kernel.IModel` supplies the live kernel fields.
 *
 * Note on identity: `Kernel.IModel.id` is the *kernel* id (only present once a
 * kernel is attached), while {@link IRuntimeRecord.uid} is the stable *pod* id.
 * Prefer `uid` for pod identity and `id` for kernel identity.
 */
export interface IRuntimeModel extends IRuntimeRecord, Kernel.IModel {}

export interface IRuntimeEnvironment {
  name: string;
  title?: string;
  cpu?: string;
  memory?: string;
  gpu?: string;
  resources?: Record<string, string>;
}

/**
 * A runtime pod as returned by the Datalayer control-plane.
 *
 * This is the canonical snake_case transport shape for a runtime pod. The
 * Datalayer Client's `RuntimeData` (see `RuntimeDTO.ts`) is a type alias of
 * this interface, so there is a single source of truth for the pod payload.
 * It is the source of the pod-level fields composed into {@link IRuntimeModel}.
 *
 * It is distinct from {@link IRuntimeDesc}, which is the camelCase,
 * location-agnostic UI descriptor used by pickers/launchers - do not merge the
 * two (see `IRuntimeDesc`).
 */
export interface IRuntimeRecord {
  /**
   * Stable runtime pod identifier (ULID) assigned by the control-plane.
   *
   * Distinct from the kernel `id` carried by {@link Kernel.IModel}: a pod may
   * exist before a kernel is attached, so prefer `uid` for pod identity.
   */
  uid: string;
  /** Runtime environment details. */
  environment: IRuntimeEnvironment;
  /**
   * Runtime name
   */
  runtime_name: string;
  /**
   * Runtime ingress URL
   */
  ingress: string;
  /**
   * Runtime user given name
   */
  given_name: string;
  /**
   * Runtime type
   */
  type: IRuntimeType;
  /**
   * Server authentication token
   */
  token: string;
  /**
   * Credits burning rate per second
   */
  burning_rate: number;
  /**
   * Kernel reservation ID
   */
  reservation_id?: string;
  /**
   * Runtime usage starting timestamp
   */
  started_at: string;
  /**
   * Runtime credits reservation expiration timestamp
   */
  expired_at?: string;
  /**
   * Why the runtime's pod does not run yet, in Kubernetes' own words — the
   * scheduler's `Unschedulable: 0/6 nodes are available: 4 Insufficient
   * cpu.`, or an image that cannot be pulled — or empty once it runs.
   */
  waiting?: string;
  /**
   * The deployment this runtime serves, `''` for none. A deployment's
   * runtime answers only its application's own routes (the session API),
   * never an agent picked by name.
   */
  deployment_uid?: string;
  /** The application of the deployment this runtime serves, `''` for none. */
  app_uid?: string;
  /**
   * Its deployment's slug, `''` for none: an application's runtime is
   * opened at `/apps/<slug>` (or its preview's).
   */
  deployment_slug?: string;
  /** For a preview deployment's runtime, the version previewed; `0` otherwise. */
  deployment_preview_version?: number;
  /**
   * The agentspec it runs: an agent's, or an application's agent (from its
   * Appspec); `''` or absent for a sandbox.
   */
  agent_spec_id?: string;
  /**
   * What it runs, as the Operator decided it at launch and wrote it on the
   * runtime: read it, never derive it from the other ids. Absent only on a
   * row announced by a remote runtimes service (`location: 'remote'`),
   * whose Operator this one cannot read.
   */
  kind?: IRuntimeKind;
  /** What holds it: a Pod, an Agent Substrate actor, Kagent, a local runtime, or an external provider. */
  backend?: IRuntimeBackend;
  /** `datalayer`, or the external sandbox's provider (`e2b`, `daytona`, `modal`…). */
  provider?: string;
  /** The Kagent Agent it serves, `namespace--agent`; `''` for none. */
  kagent_agent?: string;
  /**
   * Where it is in its life, as the Operator answers it on every record (its
   * Runtime object): a paused or pending always-on application with no pod
   * is answered with backend `pod`, empty ingress and token (uid
   * `deployment-<uid>` when it never ran). An ended runtime is never listed.
   * Absent only on a remote runtimes service's row.
   */
  phase?: IRuntimePhase;
  /** `remote` on a row announced by a remote runtimes service (federation): it carries no kind. */
  location?: string;
}

/** What a runtime runs, as the Operator says it. */
export type IRuntimeKind = 'application' | 'agent' | 'sandbox';

/** The kinds, in the order lists show them. */
export const RUNTIME_KINDS: readonly IRuntimeKind[] = [
  'application',
  'agent',
  'sandbox',
];

/** What holds a runtime. */
export type IRuntimeBackend = 'pod' | 'ate' | 'kagent' | 'local' | 'external';

/** Where a runtime is in its life (`ended` is never listed). */
export type IRuntimePhase =
  'pending' | 'starting' | 'running' | 'paused' | 'stopping';

/**
 * Runtime description (UI layer).
 *
 * A lightweight, camelCase, location-agnostic descriptor used by the runtime
 * pickers/launchers to describe a *desired or selected* runtime across all
 * locations (browser / local / remote). It is intentionally kept separate from
 * {@link IRuntimeRecord}:
 *  - naming: camelCase (UI) vs snake_case (backend transport);
 *  - scope: spans all {@link IRuntimeLocation}s vs remote pod only;
 *  - lifecycle: a selection/description (may not exist yet) vs a concrete
 *    running pod.
 * Map between the two at the boundary (e.g. `runtimeName` <-> `runtime_name`,
 * `burningRate` <-> `burning_rate`) rather than merging them.
 */
export interface IRuntimeDesc {
  /**
   * Runtime ID.
   */
  id?: string;
  /**
   * Runtime Kernel ID.
   */
  kernelId?: string;
  /**
   * Runtime name.
   */
  name: string;
  /**
   * Runtime language.
   */
  language: string;
  /**
   * Runtime location.
   */
  location: IRuntimeLocation;
  /**
   * Runtime display name.
   */
  displayName?: string;
  /**
   * Runtime parameters.
   */
  params?: Record<string, any>;
  /**
   * Runtime credits burning rate.
   */
  burningRate?: number;
  /**
   * The runtime's name, which is its uid (if applicable).
   */
  runtimeName?: string;
}

/**
 * Runtime type.
 *
 * TODO refactor with type `IRuntimeLocation`
 */
export type IRuntimeType = 'notebook' | 'cell';

/**
 * Runtime optional capabilities.
 */
export type IRuntimeCapabilities = 'home-folder';
