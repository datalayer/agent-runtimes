/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Scenes (agentspecs `scenes`, `schema: agent.scene/v1`): a team,
 * staged. The team says who is on stage; the scene says what happens there —
 * the setting, the script, the stage directions, the audience, the rehearsal
 * and where it plays.
 *
 * In the generated catalogue the cast is resolved: every member of the team,
 * each with its persona filled from its agent, and the `entry` said.
 *
 * @module types/scenes
 */

import type { AgentOverridesSpec, AgentVerifiedSpec } from './agentspecs';
import type { TeamLinkSpec } from './teams';

/** How a member appears to the audience, in a scene. */
export interface ScenePersonaSpec {
  /** The name the audience sees. */
  name: string;
  /** One emoji, its face on stage. */
  face: string;
  /** One line of *who I am here*. */
  line: string;
}

/** A member of the cast: a member of the team, with its persona and its brief. */
export interface SceneCastMemberSpec {
  /** Its id in the team. */
  member: string;
  /** The agent it is whole, `id:version`; empty for a catalogue agent it builds on (`ref`) or a server. */
  agent: string;
  /** The catalogue agent it builds on, when it is not one whole. */
  ref: string;
  /** The MCP server it is, a system of the scene, when it is one. */
  server: string;
  /** What it is for, structurally: initiator, contributor, … */
  role?: string;
  /** Where its loop turns. */
  runsIn?: 'browser' | 'runtime';
  /** Whom it asks, and over what; absent when it asks nobody. */
  talksTo?: TeamLinkSpec[];
  persona: ScenePersonaSpec;
  /** What it is for in this scene, over its agent's instructions. */
  brief: string;
  /** What it plays differently of its agent here: `model`, `instructions`, `skills`, `context`. Empty, or absent, for nothing. */
  overrides?: AgentOverridesSpec;
}

/** A system on stage: an MCP server the cast reaches. */
export interface SceneSystemSpec {
  /** The server, `id` or `id:version`. */
  server: string;
  /** The name the audience reads on the graph and in the transcript. */
  as: string;
  /** What it holds in this scene. */
  holds: string;
}

/** The stage: what is on it, and what the audience is told. */
export interface SceneSettingSpec {
  systems: SceneSystemSpec[];
  /** The Frames the scene plays under, over the team's; absent when none. */
  frames?: string[];
  /** The data in play; absent when none. */
  contents?: string[];
  /** When the scene plays, in words. */
  period: string;
  /** The language it plays in, `en`. */
  language: string;
  /** What the audience is told before it starts: the line under the title. */
  assumes: string;
  /** The tool rules in force for the scene's persons; absent when it has none. */
  policy?: ScenePolicySpec;
}

/** What starts a beat: one of the three is said. */
export interface SceneCueSpec {
  /** The person of the scene's `personas` who cues it, by id; absent when the audience does. */
  as?: string;
  /** An opener the audience may say: the entry's suggestion on the page. */
  say: string;
  schedule: string;
  event: string;
  /** The person approves the held call: its tool, or `last` for the last one held; absent otherwise. */
  approve?: string;
  /** The person declines the held call: its tool, or `last` for the last one held; absent otherwise. */
  decline?: string;
  /** A brief the person is played from, by a model; absent otherwise. */
  simulate?: string;
}

/** A person of a scene: someone who talks to the entry, or settles what it holds, in their own name. */
export interface ScenePersonSpec {
  /** Their id, as a cue's `as` names them. */
  id: string;
  /** The name the audience sees: *Sarah*. */
  name: string;
  /** What they are here, in a few words: *owner*. */
  role: string;
  /** The team whose tool rules govern them; empty when none. */
  team: string;
  /** One emoji, drawn before the name; empty when none. */
  face: string;
  /** Who they are, for a model that plays them. */
  brief: string;
}

/** A layer of tool rules, as an MCP gateway reads one. */
export interface SceneToolRules {
  toolDenylist?: string[];
  toolAllowlist?: string[];
  approvalPolicy?: Record<string, 'ask' | 'allow'>;
}

/** The tool rules in force for a scene's persons when it plays on this machine, by layer. */
export interface ScenePolicySpec {
  organization: SceneToolRules;
  teams: Record<string, SceneToolRules>;
  people: Record<string, SceneToolRules>;
  /** Who may settle a held call, by id: never their own. */
  approvers: string[];
}

/** A decision a beat expects of a person's call of a tool. */
export interface SceneDecisionSpec {
  /** The person the call was made for, by id. */
  as: string;
  tool: string;
  decision: 'allow' | 'ask' | 'deny';
  /** With `ask`: who approved it, by id; empty otherwise. */
  approver: string;
}

/** The benchmark and the case a scene was made from. */
export interface SceneBenchmarkSpec {
  id: string;
  case: string;
}

/** What kind of answer comes back, and what the page shows. */
export type SceneAnswerKind =
  | 'words'
  | 'table'
  | 'chart'
  | 'notebook'
  | 'map'
  | 'file'
  | 'image'
  /** The sources it read, as cards that open. */
  | 'sources'
  /** A choice as buttons that answer the application. */
  | 'choice'
  /** A choice whose option does more than read: asked, and refused to a visitor. */
  | 'approval';

/** How fast a beat plays for the audience. */
export type ScenePace = 'quick' | 'steady' | 'slow';

/** One member asking another over a protocol, or answering the audience. */
export interface SceneMoveSpec {
  /** The member moving, by its id in the cast. */
  who: string;
  /** Whom: a member or a system; empty when it answers the audience. */
  asks: string;
  /** `a2a` to a member, `mcp` to a system. */
  over?: 'a2a' | 'mcp';
  /** What it asks for, or what it answers, in words. */
  what: string;
  /** Over `mcp`: the tool, by name or pattern. */
  tool: string;
  /** The kind of tool: `read`, `write`, … */
  does?: string;
  /** What kind of answer comes back. */
  answers?: SceneAnswerKind;
}

/** What a beat does instead when a decision holds. */
export interface SceneBranchSpec {
  decision: string;
  expect: string;
  /** The moves then, when they differ; absent otherwise. */
  moves?: SceneMoveSpec[];
  /** The beat that follows, by id. */
  then: string;
}

/** One beat of the script. */
export interface SceneBeatSpec {
  id: string;
  cue: SceneCueSpec;
  /** One line for the audience, read in the transcript. */
  narration: string;
  moves: SceneMoveSpec[];
  /** What should happen, in words. */
  expect: string;
  /** What the page shows: said, or the kinds of the answers to the audience. */
  shows: SceneAnswerKind[];
  /** Its pace; the stage's when absent. */
  pace?: ScenePace;
  /** What it does instead, on a decision; absent when it never branches. */
  branch?: SceneBranchSpec[];
}

/** Where a member stands: fractions of the box. */
export interface ScenePositionSpec {
  x: number;
  y: number;
}

/** What the transcript shows. */
export interface SceneTranscriptSpec {
  tools: boolean;
  narration: boolean;
  /** Words withheld; absent when none. */
  withhold?: ('credentials' | 'ids' | 'addresses' | 'amounts')[];
}

/** Directions for the page. */
export interface SceneStageSpec {
  positions: Record<string, ScenePositionSpec>;
  /** Whose balloon opens first; the entry's when empty. */
  opensFirst: string;
  transcript: SceneTranscriptSpec;
  inspectors: ('agent' | 'tools' | 'a2a' | 'notebook' | 'cost')[];
  /** How long the scene plays before it rests, `10m`. */
  restsAfter: string;
  pace: ScenePace;
  /**
   * How the stage is drawn, here and wherever the scene plays: `studio`,
   * characters with speech balloons and each message flowing along its
   * line; `hero`, round faces on a deep tint, thin lines and a dot that
   * flies with each message; `plain`, boxes and arrows that do not move;
   * `space`, glowing marks on a dotted, meshed ground, as the site's hero
   * drawings, a light flowing along each line; `minimal`, glowing circles
   * in each member's colour on a dark ground; `orb`, each member
   * Datalayer's orb in its own colour. `studio` when unsaid, so every scene written before draws as before.
   */
  backdrop?: SceneBackdropId;
}

/** A backdrop, by its id (agentspecs `Backdrop`). */
export type SceneBackdropId =
  'studio' | 'hero' | 'plain' | 'space' | 'minimal' | 'orb';

/** Who may watch and ask, and what an ask may cost. */
export interface SceneAudienceSpec {
  who: 'visitors' | 'signed-in' | 'nobody';
  /** What one ask may cost, in USD; the site's when 0. */
  ceilingPerAsk: number;
  /** How many asks a visitor gets a day; the site's when 0. */
  asksADay: number;
}

/** What a beat's transcript must look like. */
export interface SceneRehearsalBeatSpec {
  beat: string;
  /** The shape, in order: `Sales → Accounting`, `Accounting → Odoo: odoo_accounting_*`, `Accounting: a table`. */
  lines: string[];
  mustSay?: string[];
  mustNotSay?: string[];
  /** What no tool called in the beat may do: `write`, `send`, `buy`, `delete`, `publish`. */
  mustNotDo?: string[];
  within: string;
  /** The decisions expected of the persons' calls; absent when none. */
  decisions?: SceneDecisionSpec[];
  /** A settling beat whose person may not settle the call; absent otherwise. */
  refused?: boolean;
}

/** A transcript recorded once, played when the scene cannot play live. */
export interface SceneRecordingSpec {
  path: string;
  taken: string;
  note: string;
}

/** A line of a recording: the transcript's line as a stage exports it (`SceneTranscriptLine`). */
export interface SceneRecordedLine {
  key: string;
  /** When, in milliseconds since the epoch. */
  at: number;
  from: string;
  to?: string;
  kind: 'said' | 'asked' | 'called';
  text: string;
  open?: boolean;
  failed?: boolean;
  ended?: number;
}

/** A beat of a recording: which of its lines it played (`first`, `count`). */
export interface SceneRecordedBeat {
  beat: string;
  cue: string;
  state: string;
  seconds: number;
  first: number;
  count: number;
}

/**
 * A scene's recording, as `<id>/recording.json` holds it: the transcript of
 * a passing rehearsal (version 1, the JSON a stage exports), when it was
 * taken, the rehearsal it came from and the beats its lines belong to.
 */
export interface SceneRecordingFile {
  version: 1;
  scene: string;
  /** When it was taken: the label says *Recording, taken <date>*. */
  taken: string;
  /** What the audience is told of it. */
  note?: string;
  exported?: string;
  rehearsal?: { at: string; where: string; passed: boolean; says: string };
  beats?: SceneRecordedBeat[];
  lines: SceneRecordedLine[];
}

/** The scene's tests: a passing rehearsal is the gallery's *Live*. */
export interface SceneRehearsalSpec {
  beats: SceneRehearsalBeatSpec[];
  within: string;
  recording?: SceneRecordingSpec;
  verified: AgentVerifiedSpec;
}

/** One beat of a rehearsal that was played: its verdict, in the Validate tab's words. */
export interface ScenePlayedBeatSpec {
  beat: string;
  state: 'passed' | 'failed' | 'not_run';
  /** What differed, or why it was not run. */
  says: string;
  seconds: number;
}

/**
 * What came of the last rehearsal `agent scenes rehearse --cloud` played:
 * kept beside the specs in `<id>/rehearsal.json`, written by the
 * command and never by hand. A scene is *Live* when it `passed`; one that did
 * not says so with `says`.
 */
export interface ScenePlayedSpec {
  /** When it was played, ISO 8601. */
  at: string;
  /** Where it was played: *on Datalayer*. */
  where: string;
  passed: boolean;
  /** The verdict in one sentence. */
  says: string;
  beats: ScenePlayedBeatSpec[];
  /** The agent-runtimes that played it, by version. */
  runtime: string;
}

/** Where the scene plays. */
export interface SceneDeploymentSpec {
  account: string;
  /** The page it plays on. */
  page: string;
  /** For each member on a runtime, the variable its address is read from at build. */
  addresses: Record<string, string>;
}

/** Specification for a scene: a team, staged. */
/** Somebody on a scripted scene: a person, an agent, a company. */
export interface SceneActorSpec {
  id: string;
  /** The name the audience sees. */
  name: string;
  /** One emoji, drawn before the name. */
  face: string;
  /** What it is, in a few words. */
  is: string;
}

/** What the audience reads on a scripted line: rows and sentences, never a credential. */
export interface SceneCardSpec {
  kind: 'found' | 'sign-in' | 'approval' | 'done' | 'record';
  title: string;
  /** Its rows: each a label and a value. */
  rows: [string, string][];
  /** Its sentences. */
  lines: string[];
}

/** The audience's turn on a scripted line: the scene waits for them. */
export interface SceneTurnSpec {
  /** What saying yes is called. */
  yes: string;
  /** What saying no is called; empty when there is nothing to refuse. */
  no: string;
  /** What happens once they said no: the scene ends there. */
  declined: string;
}

/** One line of a scripted scene. */
export interface SceneLineSpec {
  /** Who acts: an actor's id. */
  from: string;
  /** To whom; empty when nobody is addressed. */
  to: string;
  /** What they say or do, in a sentence; in quotes when it is said. */
  says: string;
  card?: SceneCardSpec;
  /** What happened underneath, in a visitor's words; empty when nothing is said. */
  how: string;
  turn?: SceneTurnSpec;
}

export interface SceneSpec {
  /** The version of the spec itself: `agent.scene/v1`. */
  schema: string;
  id: string;
  version: string;
  /**
   * `team`: a team staged, live; `scripted`: actors and lines written out,
   * played as written, with no team, cast or script.
   */
  kind: 'team' | 'scripted';
  /** The tab's name. */
  name: string;
  description: string;
  tags: string[];
  icon: string;
  /** Its face: one emoji, drawn before its name. */
  emoji: string;
  /** The team it stages, `id:version`; empty when the cast was written inline. */
  team: string;
  /** The member the audience talks to. */
  entry: string;
  /** The cast, resolved: every member of the team with its persona filled. */
  cast: SceneCastMemberSpec[];
  /** The people who talk to the entry or settle what it holds, each in their own name; absent when none. */
  personas?: ScenePersonSpec[];
  /** The benchmark and the case it was made from; absent otherwise. */
  benchmark?: SceneBenchmarkSpec;
  setting: SceneSettingSpec;
  script: SceneBeatSpec[];
  stage: SceneStageSpec;
  audience: SceneAudienceSpec;
  rehearsal: SceneRehearsalSpec;
  deployment: SceneDeploymentSpec;
  /** What it names that is not enabled today, in sentences. */
  setup: string[];
  /** The last rehearsal played on Datalayer, what *Live* is read from; none when never played. */
  played?: ScenePlayedSpec;
  /** A scripted scene's actors; empty on one that stages a team. */
  actors: SceneActorSpec[];
  /** A scripted scene's lines, in order; empty on one that stages a team. */
  lines: SceneLineSpec[];
  /** A scripted scene: what of it runs on Datalayer today; empty on one that stages a team. */
  live: string;
}
