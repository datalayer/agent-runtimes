/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Runtimes APIs.
 */
import { URLExt } from '@jupyterlab/coreutils';
import { PromiseDelegate } from '@lumino/coreutils';
import { requestDatalayerAPI } from '@datalayer/core/lib/api';
import type { IRuntimeOptions } from './apis';
import {
  runtimeUrl,
  runtimesUrl,
  sandboxSnapshotUrl,
  sandboxSnapshotsUrl,
} from './lifecycle';
import { asCodeSandboxSnapshot } from '../models';
import type {
  ICodeSandboxSnapshot,
  IAPICodeSandboxSnapshot,
  IDatalayerEnvironment,
  IRuntimeRecord,
} from '../models';
import { iamStore, runtimesStore } from '../state/substates';

/**
 * Get available Environments.
 */
export async function getEnvironments(): Promise<IDatalayerEnvironment[]> {
  const data = await requestDatalayerAPI<{
    success: boolean;
    message: string;
    environments?: IDatalayerEnvironment[];
  }>({
    url: URLExt.join(
      runtimesStore.getState().runtimesUrl,
      'api/runtimes/v1/environments',
    ),
    token: iamStore.getState().token,
  });
  if (!data.success) {
    console.error('Failed to fetch available environments.', data);
    return [];
  }
  return data.environments ?? [];
}

/**
 * Create a Runtime.
 */
export async function createRuntime(
  options: IRuntimeOptions,
): Promise<IRuntimeRecord> {
  const { externalToken, token } = iamStore.getState();
  /*
   * A limit is required; ZERO is one of the answers.
   *
   * The environments of an external provider — Kaggle, Modal — burn no
   * credits of the platform: their sandbox runs on the account of the user,
   * at their provider, and the platform only records it. Their burning rate
   * is `0`, so the limit computed for them is `0` too, and refusing that
   * threw here — before any request was made, which is why the failure
   * showed as a sandbox that could not be created with nothing in the
   * network log to explain it. What is still refused is a limit that is not
   * a number at all, or one below zero.
   */
  if (
    typeof options.creditsLimit !== 'number' ||
    !Number.isFinite(options.creditsLimit) ||
    options.creditsLimit < 0
  ) {
    throw new Error(
      `Invalid runtime creditsLimit for environment ${options.environmentName}. ` +
        'A number of zero or more is required.',
    );
  }
  /*
   * An agent's launch carries its Agentspec, as
   * `RuntimesClient.create` does in Python: the Operator hands it to the
   * companion, which gives the runtime the secrets its connections declare
   * before its agent is made. Refused here, before any request, as the
   * Operator would refuse it (422).
   */
  if (options.deploymentUid && !options.agentspecUid) {
    throw new Error(
      `Deployment ${options.deploymentUid} is named without its agent: give agentspecUid.`,
    );
  }
  if (options.agentspecUid && !options.agentspec) {
    throw new Error(
      `Agent ${options.agentspecUid} is launched without its Agentspec: give agentspec, ` +
        'so its runtime is given the secrets its connections declare.',
    );
  }
  /*
   * `environment: {name, version}` — and the version is ADDITIVE.
   *
   * Without one this is, byte for byte, the request every runtime has been
   * launched with since before user environments existed, and the platform
   * resolves the promoted version itself.
   */
  const environment: Record<string, unknown> = {
    name: options.environmentName,
  };
  if (
    options.environmentVersion !== undefined &&
    options.environmentVersion !== ''
  ) {
    environment['version'] = options.environmentVersion;
  }
  const body: Record<string, unknown> = {
    environment,
    type: options.type ?? 'notebook',
    given_name: options.givenName,
    credits_limit: options.creditsLimit,
  };
  if (options.capabilities) {
    body['capabilities'] = options.capabilities;
  }
  if (options.snapshot) {
    body['from'] = options.snapshot;
  }
  if (options.agentspecUid) {
    body['agentspec_uid'] = options.agentspecUid;
  }
  if (options.deploymentUid) {
    body['deployment_uid'] = options.deploymentUid;
  }
  if (options.runtimeEngine) {
    // A deployment's engine, overriding its agent spec's: the Operator does
    // not read the spec of a deployment's launch, so a Kagent deployment
    // reaches Kagent only when its launch says so.
    body['runtime_engine'] = options.runtimeEngine;
  }
  if (options.agentspec) {
    body['agentspec'] = options.agentspec;
  }
  const data = await requestDatalayerAPI<{
    success: boolean;
    message: string;
    runtime?: IRuntimeRecord;
  }>({
    url: runtimesUrl(runtimesStore.getState().runtimesUrl),
    method: 'POST',
    body,
    token: token,
    // externalToken may be needed for addons (like credits...).
    headers: externalToken
      ? {
          'X-External-Token': externalToken,
        }
      : undefined,
  });
  if (!data.success || !data.runtime) {
    const msg = `Failed to create a kernel for the environment ${options.environmentName}.`;
    console.error(msg, data);
    throw new Error(msg);
  }

  return data.runtime;
}

/**
 * Get the Runtimes.
 */
export async function getRuntimes(): Promise<IRuntimeRecord[]> {
  const data = await requestDatalayerAPI<{
    success: boolean;
    message: string;
    runtimes?: IRuntimeRecord[];
  }>({
    url: runtimesUrl(runtimesStore.getState().runtimesUrl),
    token: iamStore.getState().token,
  });
  if (!data.success) {
    const msg = 'Failed to list the running kernels.';
    console.error(msg, data);
    throw new Error(msg);
  }
  return data.runtimes ?? [];
}

/**
 * One runtime as the platform answers it now — why its pod waits included —
 * or `null` when there is none by that uid.
 */
export async function getRuntimeRecord(
  id: string,
): Promise<IRuntimeRecord | null> {
  try {
    const data = await requestDatalayerAPI<{ runtime?: IRuntimeRecord }>({
      url: runtimeUrl(runtimesStore.getState().runtimesUrl, id),
      token: iamStore.getState().token,
    });
    return data.runtime ?? null;
  } catch (error) {
    if (
      (error as { response?: { status?: number } }).response?.status === 404
    ) {
      return null;
    }
    throw error;
  }
}

/**
 * Delete a Runtime
 */
export async function deleteRuntime(options: {
  /**
   * Runtime ID
   */
  id: string;
  /**
   * Deletion reason
   */
  reason?: string;
}): Promise<void> {
  const externalToken = iamStore.getState().externalToken;
  await requestDatalayerAPI({
    url:
      runtimeUrl(runtimesStore.getState().runtimesUrl, options.id) +
      URLExt.objectToQueryString(
        options.reason ? { reason: options.reason } : {},
      ),
    method: 'DELETE',
    token: iamStore.getState().token,
    // externalToken may be needed for addons (like credits...).
    headers: externalToken
      ? {
          'X-External-Token': externalToken,
        }
      : undefined,
  });
}

/**
 * Snapshot a Runtime.
 */
export async function snapshotRuntime(options: {
  /**
   * Runtime ID.
   */
  id: string;
  /**
   * Snapshot name.
   */
  name?: string;
  /**
   * Snapshot description.
   */
  description?: string;
  /**
   * Whether to stop the runtime after the snapshot completion or not.
   */
  stop?: boolean;
}): Promise<ICodeSandboxSnapshot | undefined> {
  const data = await requestDatalayerAPI<{
    success: boolean;
    message: string;
    snapshot?: IAPICodeSandboxSnapshot;
  }>({
    url: sandboxSnapshotsUrl(runtimesStore.getState().runtimesUrl),
    method: 'POST',
    body: {
      runtime_name: options.id,
      name: options.name,
      description: options.description,
      stop: options.stop,
    },
    token: iamStore.getState().token,
  });
  if (!data.success) {
    throw new Error(
      `Failed to take the code sandbox snapshot ${options.id} - ${data}`,
    );
  }

  // Runtimes service can return 202 Accepted without inline snapshot payload
  // while the snapshot lifecycle completes asynchronously via pub-sub events.
  if (!data.snapshot) {
    return undefined;
  }

  return asCodeSandboxSnapshot(data.snapshot);
}

/**
 * Get Code Sandbox Snapshots.
 */
export async function getSandboxSnapshots(): Promise<ICodeSandboxSnapshot[]> {
  const data = await requestDatalayerAPI<{
    success: boolean;
    message: string;
    snapshots?: IAPICodeSandboxSnapshot[];
  }>({
    url: sandboxSnapshotsUrl(runtimesStore.getState().runtimesUrl),
    token: iamStore.getState().token,
  });
  if (!data.success) {
    console.error('Failed to fetch code sandbox snapshots.', data);
    return [];
  }
  return (data.snapshots ?? []).map(asCodeSandboxSnapshot);
}

/**
 * Load a Code Sandbox Snapshot within a Runtime.
 */
export async function loadSandboxSnapshot(options: {
  /**
   * Runtime ID
   */
  id: string;
  /**
   * Snapshot UID
   */
  from: string;
}): Promise<void> {
  const data = await requestDatalayerAPI<{
    success: boolean;
    message: string;
  }>({
    url: runtimeUrl(runtimesStore.getState().runtimesUrl, options.id),
    method: 'PUT',
    body: {
      from: options.from,
    },
    token: iamStore.getState().token,
  });

  if (!data.success) {
    throw new Error(
      `Failed to load the code sandbox snapshot; ${data.message}`,
    );
  }
}

/**
 * Returns the Code Sandbox Snapshot download URL.
 *
 * @param id Snapshot UID to download
 * @returns The download URL
 */
export function createSandboxSnapshotDownloadURL(id: string): string {
  return (
    sandboxSnapshotUrl(runtimesStore.getState().runtimesUrl, id) +
    URLExt.objectToQueryString({
      download: '1',
      token: iamStore.getState().token ?? '',
    })
  );
}

/**
 * Export a Code Sandbox Snapshot.
 *
 * @param id Code Sandbox snapshot UID to download
 */
export function exportCodeSandboxSnapshot(id: string): void {
  const url = createSandboxSnapshotDownloadURL(id);
  const element = document.createElement('a');
  element.href = url;
  element.download = '';
  document.body.appendChild(element);
  element.click();
  document.body.removeChild(element);
}

/**
 * Delete a Code Sandbox Snapshot.
 */
export async function deleteCodeSandboxSnapshot(id: string): Promise<void> {
  await requestDatalayerAPI<{
    success: boolean;
    message: string;
    snapshots?: IAPICodeSandboxSnapshot[];
  }>({
    url: sandboxSnapshotUrl(runtimesStore.getState().runtimesUrl, id),
    method: 'DELETE',
    token: iamStore.getState().token,
  });
}

/**
 * Update Code Sandbox Snapshot metadata.
 */
export async function updateCodeSandboxSnapshot(
  id: string,
  metadata: { name?: string; description?: string },
): Promise<void> {
  if (metadata.name || metadata.description) {
    await requestDatalayerAPI<{
      success: boolean;
      message: string;
      snapshot?: IAPICodeSandboxSnapshot;
    }>({
      url: sandboxSnapshotUrl(runtimesStore.getState().runtimesUrl, id),
      method: 'PATCH',
      body: { ...metadata },
      token: iamStore.getState().token,
    });
  }
}

/**
 * Upload a Code Sandbox Snapshot.
 *
 * Note: The promise will be rejected if the runtime state is empty.
 */
export async function uploadCodeSandboxSnapshot(options: {
  file: File | Blob;
  metadata: { filename: string; [key: string]: string };
  onProgress?: (bytesUploaded: number, bytesTotal: number) => void;
}): Promise<void> {
  if (options.file.size === 0) {
    return Promise.reject('Empty Code Sandbox Snapshot.');
  }
  const tracker = new PromiseDelegate<void>();
  // The tus client loads with the first upload: an embedded conversation never
  // uploads a snapshot, and its first load does not carry the client.
  const { Upload } = await import('tus-js-client');
  // Create a new tus upload.
  const upload = new Upload(options.file, {
    // Endpoint is the upload creation URL from your tus server.
    endpoint: `${sandboxSnapshotsUrl(runtimesStore.getState().runtimesUrl)}/upload`,
    headers: { Authorization: `Bearer ${iamStore.getState().token}` },
    // Retry delays will enable tus-js-client to automatically retry on errors.
    // retryDelays: [0, 3000, 5000, 10000, 20000],
    retryDelays: null,
    // Attach additional meta data about the file for the server.
    metadata: options.metadata,
    // Callback for errors which cannot be fixed using retries.
    onError: error => {
      console.error(`Failed to upload ${options.metadata.filename}.`, error);
      tracker.reject(error);
    },
    // Callback for reporting upload progress.
    onProgress: options.onProgress,
    // Callback for once the upload is completed.
    onSuccess: () => {
      tracker.resolve();
    },
  });
  // Check if there are any previous uploads to continue then start the upload.
  const previousUploads = await upload.findPreviousUploads();
  // Found previous uploads so we select the first one.
  if (previousUploads.length) {
    upload.resumeFromPreviousUpload(previousUploads[0]);
  }
  // Start the upload.
  upload.start();
  return tracker.promise;
}
