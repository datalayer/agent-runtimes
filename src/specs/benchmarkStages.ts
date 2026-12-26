/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A benchmark as a Stage plays it: one shape for the page, whether a Stage
 * names the benchmark (`StageSpec.benchmark`) or the benchmark is shown on
 * its own.
 *
 * A benchmark is playable when its cases are in the catalogue: its spec
 * carries `play` (agentspecs reads it from the evalset bundled beside its
 * card). A card that only points at an external dataset has no `play`, and
 * is not a Stage. A `StageSpec` naming the benchmark adds what puts it on
 * the always-on list: a name, a face, its deployments, who may watch.
 *
 * What the page draws, all read here: the agent beside its people (or the
 * asker alone, *You*, for a benchmark that names none), the systems it
 * reaches, each case as an act with the tool rules in force for it, each
 * turn cued by who plays it (said, simulated, approved, declined, a session
 * paused, resumed or read, a rule set), the session it is said in, what is
 * expected of it (words, decisions, a settlement refused), and the
 * backdrop it is drawn on.
 *
 * Written by hand, beside the generated catalogues it reads.
 */

import type {
  BenchmarkAgentSpec,
  BenchmarkCaseSpec,
  BenchmarkPersonSpec,
  BenchmarkPolicySpec,
  BenchmarkSpec,
  BenchmarkSystemSpec,
  BenchmarkTurnSpec,
} from '../types/benchmarks';
import type { StageSpec } from '../types/agentspecs';
import { BENCHMARK_CATALOG, getBenchmarkSpec } from './benchmarks';
import { getStage, listStages } from './stages';

/** Who plays every turn of a benchmark that names no people: the one asking. */
export const BENCHMARK_ASKER: BenchmarkPersonSpec = {
  id: 'you',
  name: 'You',
  role: 'asker',
  team: '',
  face: '',
  brief: '',
};

/** A benchmark as a Stage plays and draws it. */
export interface BenchmarkStage {
  /** The Stage's id: the `StageSpec`'s when one names it, else the benchmark's. */
  id: string;
  /** The `StageSpec` that names it; absent when the benchmark is shown on its own. */
  stage?: StageSpec;
  /** The benchmark, playable. */
  benchmark: BenchmarkSpec;
  /** The Stage's name, else the benchmark's. */
  name: string;
  /** The Stage's description, else the benchmark's. */
  description: string;
  /** The Stage's face, else the benchmark's. */
  emoji: string;
  /** The backdrop it is drawn on: a scene backdrop id (`stageBackdropOf({ stage: { backdrop } })`). */
  backdrop: string;
  /** The agent it tests: `member` is the key of `deployments`. */
  agent: BenchmarkAgentSpec;
  /** The systems the agent reaches. */
  systems: BenchmarkSystemSpec[];
  /** Who plays the turns: its people, or the asker alone (`BENCHMARK_ASKER`). */
  people: BenchmarkPersonSpec[];
  /** Whether the benchmark names its people; false when the asker alone plays it. */
  hasPeople: boolean;
  /** The benchmark's own tool rules, under each case's; null when none. */
  policy: BenchmarkPolicySpec | null;
  /** Its cases, in order: the Stage's acts, each with the tool rules in force for it. */
  cases: BenchmarkCaseSpec[];
  /** Each member on a runtime to its deployment's slug: the Stage's; none on its own. */
  deployments: Record<string, string>;
  /** Whether its page needs no account: the Stage's; false on its own. */
  public: boolean;
}

/** Whether a benchmark is playable as a Stage: its cases are in the catalogue. */
export const isPlayableBenchmark = (
  benchmark?: BenchmarkSpec | null,
): boolean => Boolean(benchmark?.play && benchmark.play.cases.length > 0);

const stageOf = (
  benchmark: BenchmarkSpec,
  stage?: StageSpec,
): BenchmarkStage => {
  const play = benchmark.play!;
  const hasPeople = play.people.length > 0;
  return {
    id: stage?.id ?? benchmark.id,
    stage,
    benchmark,
    name: stage?.name || benchmark.name,
    description: stage?.description || benchmark.description,
    emoji: stage?.emoji || play.emoji,
    backdrop: play.backdrop,
    agent: play.agent,
    systems: play.systems,
    people: hasPeople ? play.people : [BENCHMARK_ASKER],
    hasPeople,
    policy: play.policy,
    cases: play.cases,
    deployments: stage?.deployments ?? {},
    public: stage?.public ?? false,
  };
};

const idOf = (ref: string): string => {
  const at = ref.lastIndexOf(':');
  return at > 0 && ref.slice(at + 1).includes('.') ? ref.slice(0, at) : ref;
};

/**
 * A benchmark as a Stage plays it, from a Stage that names one, a
 * benchmark, or an id of either (a Stage's id first); undefined when what
 * is named is not a playable benchmark.
 */
export function benchmarkStageOf(
  of: StageSpec | BenchmarkSpec | string,
): BenchmarkStage | undefined {
  if (typeof of === 'string') {
    const stage = getStage(of);
    if (stage?.benchmark) {
      return benchmarkStageOf(stage);
    }
    if (stage) {
      return undefined;
    }
    const benchmark = getBenchmarkSpec(of);
    return benchmark ? benchmarkStageOf(benchmark) : undefined;
  }
  if ('benchmark' in of && 'deployments' in of) {
    if (!of.benchmark) {
      return undefined;
    }
    const benchmark = getBenchmarkSpec(of.benchmark);
    return benchmark && isPlayableBenchmark(benchmark)
      ? stageOf(benchmark, of)
      : undefined;
  }
  if (!isPlayableBenchmark(of as BenchmarkSpec)) {
    return undefined;
  }
  const benchmark = of as BenchmarkSpec;
  const naming = listStages().find(
    stage => stage.benchmark && idOf(stage.benchmark) === benchmark.id,
  );
  return stageOf(benchmark, naming);
}

/** Every playable benchmark as a Stage, through the Stage that names it when one does. */
export function listBenchmarkStages(): BenchmarkStage[] {
  return Object.values(BENCHMARK_CATALOG)
    .filter(isPlayableBenchmark)
    .map(benchmark => benchmarkStageOf(benchmark)!);
}

/** A person of the Stage by id (the asker for `you`); undefined for nobody of it. */
export const personOf = (
  stage: BenchmarkStage,
  id: string,
): BenchmarkPersonSpec | undefined =>
  stage.people.find(person => person.id === id);

/** The name a system is shown with: its `as`, else its id; the id itself when the Stage has none of that id. */
export const systemNameOf = (stage: BenchmarkStage, id: string): string => {
  const system = stage.systems.find(one => idOf(one.server) === id);
  return system ? system.as || idOf(system.server) : id;
};

/** Whether a turn settles a held call: an approval or a decline. */
export const settles = (turn: BenchmarkTurnSpec): boolean =>
  turn.kind === 'approve' || turn.kind === 'decline';

/** What a person does to a session or to the rules, as their line says it. */
const ACT_WORDS: Record<string, string> = {
  pause: 'Pause the session',
  resume: 'Resume the session',
  read: 'Read the session',
  rule: 'Set the rule',
};

/**
 * What a turn does that is neither words to the agent nor a settlement:
 * `pause`, `resume` or `read` a session, or set a `rule`; empty otherwise.
 */
export const actOf = (turn: BenchmarkTurnSpec): string =>
  turn.kind in ACT_WORDS ? turn.kind : '';

/**
 * An acting turn in words, as the transcript writes the person's line:
 * *Pause the session 'notes'*, *Set the rule: tool: allow, for the team X*;
 * empty for a turn that does not act.
 */
export const actWordsOf = (turn: BenchmarkTurnSpec): string => {
  const act = actOf(turn);
  if (!act) {
    return '';
  }
  return act === 'rule'
    ? `${ACT_WORDS[act]}: ${turn.text}`
    : `${ACT_WORDS[act]} '${turn.in}'`;
};

/** The session a turn is said in or acts on, by its label in the case; empty for a turn outside any. */
export const sessionOf = (turn: BenchmarkTurnSpec): string => turn.in || '';

/** The held call a settling turn names: its tool, or empty for the last one held (`last`). */
export const heldToolOf = (turn: BenchmarkTurnSpec): string =>
  settles(turn) && turn.text !== 'last' ? turn.text : '';
