/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * What a chat host service (Slack, Discord, WhatsApp) shares, on Node: the ai-agents
 * host contracts and client, the agent client over the session API, the
 * semantic events a turn is reduced to, approval renderers, deliveries, the
 * turn's state, application resolution, the records, durable queue, quotas and
 * dead letters kept in the service's Solr collection, secrets at rest,
 * observability, health and the forbidden-graph gate.
 *
 * Imported as `@datalayer/agent-runtimes/lib/portable/hosts`, and only by a
 * Node service, which bundles it with esbuild. It reaches `src/portable/` and
 * this folder only, the package `zod` and Node's `node:async_hooks`,
 * `node:crypto`, `node:http` and `node:timers/promises`;
 * never React, DOM, Jupyter, Lumino, Primer, Reactor, `pg` or another folder
 * of Agent Runtimes (`src/__tests__/portable.unit.test.ts` holds it to that).
 * It imports its siblings by name, never `'../index'`, whose types reach
 * Reactor; so a service never imports `@datalayer/agent-runtimes/lib/portable`
 * itself: what it needs of it is re-exported here.
 *
 * @module portable/hosts
 */

// The run stream and its reduction, from the portable entry's own modules.
export { AgUiFrames, readRunStream, type AgUiEvent } from '../agui';
export * from '../semantic';
export {
  askQuestionOf,
  semanticOf,
  turnOf,
  type TurnInfo,
} from '../semanticOfAgUi';

export * from './contracts';
export {
  DatalayerHostClient,
  HostRefusedError,
  type BoundHost,
  type HostProvider,
  type HostSelf,
} from './client';
export {
  agUiEventsOf,
  assertTrustedStreamUrl,
  DevelopmentCredentials,
  HostKeyCredentials,
  hostSessionOf,
  HostStarters,
  HttpAgentClient,
  InstallationCredentials,
  lastAnswer,
  type AgentClient,
  type HostCredentials,
  type HostKeyLookup,
  type HostSession,
  type HostShape,
  type HostTurnRequest,
  type Place,
  type SessionBinder,
  type Starter,
  type StarterSource,
  type TurnProvenance,
  type TurnStream,
} from './agentClient';
export {
  DATALAYER_ONLY,
  isPapConfirm,
  MAIL_WORDS,
  RENDERERS,
  renderApproval,
  type RenderedAction,
  type RenderedField,
} from './approvalRenderers';
export {
  DELIVERY_PATH,
  DELIVERY_ROUTE,
  DeliveryPoller,
  DeliveryRenewal,
  deliveryRoute,
  receiveDelivery,
  type BoundHostKey,
  type DeliveryClaimStore,
  type DeliveryJob,
  type DeliverySecret,
  type DeliverySink,
} from './deliveries';
export {
  TurnState,
  type TurnEnding,
  type TurnFile,
  type TurnTool,
} from './turnState';
export {
  resolveApplication,
  scopeOf,
  usableAllowances,
  type AllowanceView,
  type ApplicationRefusal,
  type ApplicationResolution,
  type ChannelRule,
} from './resolution';
export {
  deliveryPlacement,
  MemoryWorkQueue,
  NotYet,
  SHORTS,
  TURNS,
  type MemoryQueueOptions,
  type Placement,
  type WorkQueue,
} from './queue';
export {
  CLAIM,
  SolrWorkQueue,
  type DeadJob,
  type SolrQueueOptions,
} from './solrQueue';
export {
  SolrClient,
  SolrConflict,
  solrDate,
  SolrError,
  term,
  textOf,
  type SolrDoc,
  type SolrSearch,
  type SolrSettings,
  type SolrValue,
  type SolrWrite,
} from './solrClient';
export {
  documentOf,
  lockKey,
  SolrRecords,
  storedOf,
  type Fields,
  type FindOptions,
  type RecordsOptions,
  type Stored,
} from './solrRecords';
export { MemorySolr } from './memorySolr';
export { ulid } from './ulid';
export { SILENT_MS, withApprovals, type Waiting } from './waiting';
export {
  DEFAULT_QUOTAS,
  MemoryQuotaStore,
  SolrQuotaStore,
  quotaEntries,
  quotaWords,
  resetOf,
  userQuotaKey,
  windowOf,
  type QuotaEntry,
  type QuotaLimits,
  type QuotaScope,
  type QuotaStore,
  type QuotaTake,
  type QuotaTaken,
} from './quotas';
export { SecretCipher, type EncryptedSecret } from './secretCipher';
export {
  Logger,
  LogTracer,
  noTracer,
  pseudonym,
  redact,
  redactCredentials,
  REDACTED,
  TOKEN_PATTERNS,
  type LogSink,
  type Tracer,
} from './observability';
export {
  DEAD_LETTERS_USAGE,
  payloadHash,
  runDeadLettersCli,
  SolrDeadLetters,
  type CliOutput,
  type DeadLetter,
} from './deadLetters';
export {
  answerHealth,
  HEALTH_PATHS,
  healthServer,
  readiness,
  REQUEST_WINDOW_SECONDS,
  timestampWithinWindow,
  type ReadinessChecks,
} from './health';
export { systemClock, type Clock } from './rateLimit';
export {
  FORBIDDEN,
  forbiddenInBundle,
  forbiddenInGraph,
  forbiddenInInstalled,
  importsOf,
  installedGraph,
  isForbidden,
  packageOf,
  productionGraph,
  type BundleMetafile,
  type InstalledTree,
  type Lockfile,
  type Reached,
} from './forbiddenGraph';
