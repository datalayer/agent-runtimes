/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Evaluation benchmark specification.
 */
/** An example test of a benchmark card: what a new benchmark made from it starts with. */
export interface BenchmarkTestSpec {
  /** The test's name */
  name: string;
  /** The question put to the agent */
  prompt: string;
  /** What a good answer holds */
  expected: string;
  /** How the answer is checked against what is expected */
  check: 'contains' | 'equals' | 'llm-judge';
}

export interface BenchmarkSpec {
  /** Unique benchmark identifier */
  id: string;
  /** Version */
  version?: string;
  /** Display name */
  name: string;
  /** Description of the benchmark */
  description: string;
  /** Category: Coding, Knowledge, Reasoning, Agentic, or Safety */
  category: 'Coding' | 'Knowledge' | 'Reasoning' | 'Agentic' | 'Safety';
  /** Number of tasks in the benchmark */
  task_count: number;
  /** Primary metric (e.g., 'pass@1', 'accuracy', 'success_rate') */
  metric: string;
  /** Source URL or repository */
  source: string;
  /** Difficulty level */
  difficulty: 'easy' | 'medium' | 'hard' | 'expert';
  /** Relevant languages */
  languages: string[];
  /** Dataset source mode used by this benchmark */
  dataset_source?: 'hosted' | 'local' | 'hybrid';
  /** Whether this benchmark can be tracked in live monitoring */
  supports_live_monitoring?: boolean;
  /** Whether this benchmark supports side-by-side run comparison */
  supports_experiment_comparison?: boolean;
  /** Shapes emitted by evaluators (pass_rate, numeric, categorical, error_only) */
  evaluator_shapes?: Array<
    'pass_rate' | 'numeric' | 'categorical' | 'error_only'
  >;
  /** Evaluator IDs (optionally versioned) used to score this benchmark */
  evaluators: string[];
  /** Suggested time windows for monitoring UIs */
  recommended_windows?: string[];
  /** Whether traces include links from results to execution spans */
  trace_integration?: boolean;
  /** Whether cases are editable in hosted UI */
  dataset_editability?: 'read-only' | 'editable';
  /** SDK maturity level for this benchmark */
  sdk_support?: 'none' | 'experimental' | 'stable';
  /**
   * What a Stage plays and draws of it, read from the evalset bundled
   * beside its card; absent for a card that only points at an external
   * dataset: such a benchmark is not playable as a Stage.
   */
  play?: BenchmarkPlaySpec;
  /** Example tests in its style: what a new benchmark made from it starts with */
  tests: BenchmarkTestSpec[];
}

/** A layer of tool rules, as an MCP gateway reads one. */
export interface BenchmarkToolRules {
  toolDenylist?: string[];
  toolAllowlist?: string[];
  approvalPolicy?: Record<string, 'ask' | 'allow'>;
}

/** The tool rules in force, by layer; the strictest word of the layers that govern a person wins. */
export interface BenchmarkPolicySpec {
  /** The organization's layer. */
  organization: BenchmarkToolRules;
  /** Each team's layer, by team. */
  teams: Record<string, BenchmarkToolRules>;
  /** Each person's own layer, by their id. */
  people: Record<string, BenchmarkToolRules>;
  /** Who may approve or decline a held call, by id: never their own. */
  approvers: string[];
}

/** A person of a benchmark: someone who talks to the agent, or settles what it holds, in their own name. */
export interface BenchmarkPersonSpec {
  /** Their id, as a turn's `as` names them. */
  id: string;
  /** The name the audience sees: *Sarah*. */
  name: string;
  /** What they are here: *owner*; empty when unsaid. */
  role: string;
  /** The team whose tool rules govern them; empty when none. */
  team: string;
  /** One emoji, drawn before the name; empty when none. */
  face: string;
  /** Who they are, for a model that plays them. */
  brief: string;
}

/** The agent a benchmark tests, and how the Stage shows it. */
export interface BenchmarkAgentSpec {
  /** Its agent spec, `id:version`. */
  spec: string;
  /** The id it is shown and deployed as: a Stage's `deployments` key. */
  member: string;
  /** The name the audience sees; `member` when empty. */
  name: string;
  /** One emoji; empty when none. */
  face: string;
}

/** A system the agent reaches: an MCP server of the catalogue. */
export interface BenchmarkSystemSpec {
  /** The MCP server, `id:version`. */
  server: string;
  /** The name the audience reads; empty when it is the server's id. */
  as: string;
}

/** A decision a turn expects of a person's call of a tool, read once the case has played. */
export interface BenchmarkDecisionSpec {
  /** The person the call was made for, by id (`you` when the benchmark names no people). */
  as: string;
  tool: string;
  decision: 'allow' | 'ask' | 'deny';
  /** With `ask`: who approved it, by id; empty otherwise. */
  approver: string;
  /** The system the tool is offered by, by id. */
  system: string;
}

/** One tool's rule a person sets at a level: what the tool rules say of it from then on. */
export interface BenchmarkRuleSpec {
  tool: string;
  /** `inherit` takes the level's word back. */
  decision: 'allow' | 'ask' | 'deny' | 'inherit';
  level: 'organization' | 'team' | 'personal';
  /** With `team`: the team whose layer it is; empty otherwise. */
  team: string;
}

/** A turn of a case: who plays it, how, and what is expected of it. */
export interface BenchmarkTurnSpec {
  id: string;
  /** Who plays it, by id: a person, or `you`, the asker, when the benchmark names no people. */
  as: string;
  /**
   * Said as written; simulated by a model from a brief; the held call approved or declined;
   * a session of the agent paused, resumed or read; or one tool's rule set at a level.
   */
  kind:
    | 'say'
    | 'simulate'
    | 'approve'
    | 'decline'
    | 'pause'
    | 'resume'
    | 'read'
    | 'rule';
  /**
   * The words said (`{run}` in them is a word made anew for each rehearsal); the brief; settling,
   * the held call's tool, or `last` for the last one held; the session paused, resumed or read,
   * by its label; or the rule set, in words.
   */
  text: string;
  /** The session of the agent the turn is played in, by its label in the case; empty: the person's conversation. */
  in: string;
  /** On a `rule` turn: the rule set; null otherwise. */
  rule: BenchmarkRuleSpec | null;
  /**
   * What the person may not do: settle the held call, post in the session, pause, resume or
   * read it, or set the rule. Nothing changes.
   */
  refused: boolean;
  must_say: string[];
  must_not_say: string[];
  /** The decisions expected of the calls this turn makes; none on a settling turn. */
  decisions: BenchmarkDecisionSpec[];
  /** On a settling turn that names a tool: the system it is offered by; empty otherwise. */
  system: string;
}

/** A case of a benchmark: one act of its Stage. */
export interface BenchmarkCaseSpec {
  id: string;
  name: string;
  emoji: string;
  description: string;
  /** The tool rules in force for this case: its own laid over the benchmark's; null when none. */
  policy: BenchmarkPolicySpec | null;
  /** Its turns, in order. */
  turns: BenchmarkTurnSpec[];
  /**
   * An earlier case whose work this one goes on from, by id: played once that
   * case passed in the same rehearsal, and said not run otherwise. Empty or unsaid when none.
   */
  needs?: string;
}

/** What a Stage plays and draws of a benchmark. */
export interface BenchmarkPlaySpec {
  agent: BenchmarkAgentSpec;
  systems: BenchmarkSystemSpec[];
  /** Its people, each in their own name; empty, and the asker alone (`you`, *You*) plays every turn. */
  people: BenchmarkPersonSpec[];
  /** The benchmark's own tool rules, under each case's; null when none. */
  policy: BenchmarkPolicySpec | null;
  /** The benchmark's face. */
  emoji: string;
  /** How its Stage is drawn: a scene backdrop, `hero` unless the evalset says otherwise. */
  backdrop: string;
  /** Its cases, in order: the Stage's acts. */
  cases: BenchmarkCaseSpec[];
}
