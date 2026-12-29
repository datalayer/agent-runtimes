/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Skill status as tracked by the server-side skills area.
 *
 * - `available`: in catalog, not yet enabled
 * - `enabled`: enabled, SKILL.md loading pending
 * - `loaded`: SKILL.md loaded, included in the LLM system prompt
 */
import type { UiChoice } from './agentspecs';
export type SkillStatus = 'available' | 'enabled' | 'loaded';

/**
 * Skill information from the WebSocket snapshot.
 */
export interface SkillInfo {
  id: string;
  name: string;
  description?: string;
  version?: string;
  tags?: string[];
  has_scripts?: boolean;
  has_resources?: boolean;
  /** Lifecycle status from the server-side skills area */
  status?: SkillStatus;
  /** Whether the skill is approved (defaults to true when omitted) */
  approved?: boolean;
  /** Raw SKILL.md content (populated once status is 'loaded') */
  skill_definition?: string | null;
  /** Discovery/source variant for this skill */
  source_variant?: 'module' | 'package' | 'path' | 'unknown';
  module?: string;
  package?: string;
  method?: string;
  path?: string;
}

/**
 * Loaded skill normalized for UI/state consumption.
 *
 * This representation is resolved from an agent's active spec and optional
 * catalog enrichment, then persisted per-agent in the runtime store.
 */
export interface LoadedSkillInfo {
  id: string;
  name: string;
  description: string;
  variant: 'module' | 'package' | 'path' | 'unknown';
  module?: string;
  package?: string;
  method?: string;
  path?: string;
  license?: string;
  compatibility?: string;
  allowedTools?: string[];
  skillMetadata?: Record<string, string>;
  tags?: string[];
  emoji?: string;
}

/**
 * Skills response from backend
 */
export interface SkillsResponse {
  skills: SkillInfo[];
  total: number;
  skills_path?: string;
}

/**
 * Specification for a skill.
 *
 * Supports three variants:
 * - Variant 1 (name-based): Uses `module` to discover and load a skill
 *   from a Python module path (e.g. `agent_skills.events`).
 * - Variant 2 (package-based): Uses `package` and `method` to reference
 *   a callable in an installable Python package.  Attributes such as
 *   `license`, `compatibility`, `allowedTools`, and `skillMetadata`
 *   are discovered at runtime from the `SKILL.md` packaged inside the
 *   Python package — they should NOT be duplicated in the YAML spec.
 * - Variant 3 (path-based): Uses `path` to load a local skill directory
 *   containing `SKILL.md` (relative to the configured skills folder).
 */
export interface SkillSpec {
  /**
   * The UI plugins it brings to the chat that uses it (agentspecs 0.0.196):
   * injected after the agent's own while it is in use (`agents/agentUiPlugins`).
   */
  ui?: UiChoice[];
  /** Unique skill identifier */
  id: string;
  /** Skill version */
  version: string;
  /** Display name for the skill */
  name: string;
  /** Skill description */
  description: string;
  /** Python module path for name-based discovery (variant 1) */
  module?: string;
  /** Python package containing the skill implementation (variant 2) */
  package?: string;
  /** Callable/function name in the package (variant 2) */
  method?: string;
  /** Path to a local skill directory or SKILL.md file (variant 3) */
  path?: string;
  /** License name or reference (agentskills.io spec) */
  license?: string;
  /** Environment requirements (agentskills.io spec) */
  compatibility?: string;
  /** Pre-approved tools the skill may use (agentskills.io spec) */
  allowedTools?: string[];
  /** Arbitrary key-value metadata (agentskills.io spec) */
  skillMetadata?: Record<string, string>;
  /** Environment variables required by this skill */
  requiredEnvVars: string[];
  /** Optional environment variables: given when the account has them, never required */
  optionalEnvVars?: string[];
  /** Its activation rule: one at least of these must be set, or the skill is left out */
  anyOfEnvVars?: string[];
  /** Python package dependencies */
  dependencies?: string[];
  /** How it is installed where an agent runs it */
  install?: InstallSpec;
  /** Tags for categorization */
  tags: string[];
  /** The icon, `<package>:<name>` — `@datalayer/icons-react:odoo` (agentspecs.marks; see `SpecMark`) */
  icon?: string;
  /** Drawn where there is no icon */
  emoji?: string;
  /** Whether the skill is enabled */
  enabled: boolean;
  /**
   * The requests its tools may make (agentspecs `emits`): a call none allows
   * is refused and recorded as an `error` action. Absent when it makes none.
   */
  emits?: SkillEmitSpec[];
}

/** A request a skill's tools may make: over what, with which method, to which targets. */
export interface SkillEmitSpec {
  over: 'http' | 'ucp';
  /** The method; any when absent. */
  method?: 'GET' | 'HEAD' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
  /** The targets, as a glob: a URL, or `service:Action[:resource]`. */
  targetPattern: string;
}

/**
 * How an MCP server or a skill is installed where an agent runs it: what is
 * installed, the shell command that installs it on a person's own machine
 * (`''` when nothing is run), and what else to know.
 */
export interface InstallSpec {
  type: 'npm' | 'python' | 'docker' | 'git' | 'remote' | 'built-in' | 'other';
  command: string;
  note?: string;
}
