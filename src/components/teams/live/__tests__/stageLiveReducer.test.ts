/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A live stage's state from its snapshot and its events: a prop's state
 * follows the `prop` events, a new episode puts it back, an event is applied
 * once, and the feed stays bounded.
 */

import { describe, expect, it, vi } from 'vitest';
import {
  INITIAL_STAGE_LIVE_STATE,
  STAGE_FEED_LIMIT,
  beatOf,
  stageLiveReducer,
  traceKey,
  type StageLiveState,
} from '../stageLiveReducer';
import {
  fixtureEventAt,
  fixtureStageSource,
  parseStageEvent,
} from '../stageLiveSource';
import { newestOf } from '../StageMemory';
import {
  DATA_STAGE_FIXTURE,
  CLOUD_STAGE_FIXTURE,
  STAGE_FIXTURES,
} from '../stageLiveFixtures';
import { STAGE_AUDIENCE, type StageEvent } from '../stageLiveTypes';
import { layoutStage } from '../stageLayout';

/** When the events are made, in epoch milliseconds. */
const AT = 1_767_016_000_000;

const fixture = CLOUD_STAGE_FIXTURE;
/** The events of the fixture's first episode, the security one, with the wait that follows it. */
const FIRST = fixture.episode.findIndex(event => event.type === 'waiting') + 1;
const snapshot = (): StageLiveState =>
  stageLiveReducer(INITIAL_STAGE_LIVE_STATE, {
    type: 'snapshot',
    snapshot: fixture.snapshot,
  });
const apply = (state: StageLiveState, events: StageEvent[]): StageLiveState =>
  events.reduce(
    (current, event) => stageLiveReducer(current, { type: 'event', event }),
    state,
  );
/** The fixture's first `count` events, as the stream sends them. */
const played = (count: number): StageEvent[] =>
  Array.from({ length: count }, (_, k) => fixtureEventAt(fixture, k, AT));

/** What the cloud stage's memory holds when an episode starts: its scene's initial items. */
const INITIAL = ['runbook', 'spend', 'weekly-review', 'spend-analysis'];
const KINDS = ['document', 'spreadsheet', 'deck', 'notebook'] as const;

describe('stageLiveReducer', () => {
  it('reads a snapshot: live, its cast, its props in their state', () => {
    const state = snapshot();
    expect(state.status).toBe('live');
    expect(state.seq).toBe(100);
    expect(state.castById['soc-lead'].main).toBe(true);
    expect(state.propIds).toEqual([
      'customer-data',
      'deploy-role',
      'web-fleet',
      'orders-db',
      'billing-function',
      'public-api',
      'audit-trail',
      'batch-fleet',
      'cost-explorer',
      'monthly-budget',
    ]);
    expect(state.props['deploy-role'].state).toBe('ok');
    expect(state.castById['soc-lead'].group).toBe('Cloud Ops Lead');
    expect(state.castById['cost-analyst'].group).toBe('Cost control');
    expect(state.castById.recon.color).toBe('orange');
  });

  it('changes a prop on its prop events, and only on them', () => {
    const events = played(FIRST);
    const breachAt = events.findIndex(
      event => event.type === 'action' && event.outcome === 'breached',
    );
    // The breaching action alone does not change the prop: the runtime says it.
    const afterAction = apply(snapshot(), events.slice(0, breachAt + 1));
    expect(afterAction.props['deploy-role'].state).toBe('ok');
    expect(
      afterAction.traces[traceKey('credential-stuffer', 'deploy-role')].outcome,
    ).toBe('breached');
    const afterProp = apply(afterAction, [events[breachAt + 1]]);
    expect(afterProp.props['deploy-role'].state).toBe('breached');
    const end = apply(snapshot(), events);
    expect(end.props['customer-data'].state).toBe('protected');
    expect(end.props['deploy-role'].state).toBe('isolated');
    expect(end.props['web-fleet'].state).toBe('probed');
  });

  it('puts the props back and clears the traces when an episode starts', () => {
    const length = FIRST;
    const first = apply(snapshot(), played(length));
    expect(first.props['customer-data'].state).toBe('protected');
    // Between two episodes the title is empty.
    expect(first.title).toBe('');
    const second = apply(first, [fixtureEventAt(fixture, length, AT)]);
    expect(second.episode).toBe(2);
    // The stage's second episode is its cost control one.
    expect(second.title).toBe(
      'Above budget: idle workers and an oversized database',
    );
    expect(second.props['customer-data'].state).toBe('ok');
    expect(second.traces).toEqual({});
    expect(second.working).toEqual({});
    // The feed carries on across episodes.
    expect(second.feed.length).toBe(first.feed.length);
  });

  it('plays the cost control episode after the security one: reads, then changes held for approval', () => {
    const length = fixture.episode.length;
    const state = apply(snapshot(), played(length));
    expect(state.episode).toBe(2);
    // Its memory is its own: at its start, the scene's initial items again,
    // and nothing of the security episode.
    expect(state.memory.map(item => item.id)).toEqual([
      ...INITIAL,
      'cost-report',
      'savings',
    ]);
    const cost = played(length).slice(FIRST);
    const actions = cost.filter(event => event.type === 'action');
    expect(
      actions.map(event => event.type === 'action' && event.outcome),
    ).toEqual(['ok', 'ok', 'ok', 'ok', 'ok', 'ok', 'held', 'held', 'held']);
    // Every call is the Cost Analyst's, and none changes a prop: nothing was made.
    expect(
      actions.every(
        event => event.type === 'action' && event.from === 'cost-analyst',
      ),
    ).toBe(true);
    expect(cost.some(event => event.type === 'prop')).toBe(false);
    for (const id of state.propIds) {
      expect(state.props[id].state).toBe('ok');
    }
    expect(state.traces[traceKey('cost-analyst', 'batch-fleet')].outcome).toBe(
      'held',
    );
    // Then the stage plays its first episode again, as the third.
    const again = apply(state, [fixtureEventAt(fixture, length, AT)]);
    expect(again.episode).toBe(3);
    expect(again.title).toBe('Stolen keys and an open bucket');
    expect(fixtureEventAt(fixture, 2 * length + FIRST, AT).episode).toBe(6);
  });

  it('applies an event once', () => {
    const events = played(5);
    const once = apply(snapshot(), events);
    const twice = apply(once, events);
    expect(twice).toBe(once);
    expect(twice.seq).toBe(105);
  });

  it('keeps the last messages and actions only', () => {
    const state = apply(snapshot(), played(fixture.episode.length * 20));
    expect(state.feed.length).toBe(STAGE_FEED_LIMIT);
    expect(state.feed[state.feed.length - 1].seq).toBeGreaterThan(
      state.feed[0].seq,
    );
    expect(new Set(state.feed.map(entry => entry.id)).size).toBe(
      STAGE_FEED_LIMIT,
    );
  });

  it('lists the memory as it is written, an update in place', () => {
    const state = apply(snapshot(), played(FIRST));
    expect(state.memory.map(item => item.id)).toEqual([
      ...INITIAL,
      'timeline',
      'findings',
      'briefing',
    ]);
    // The timeline, written first, was updated after the findings.
    expect(state.memory[4].updated_seq).toBeGreaterThan(
      state.memory[5].updated_seq,
    );
  });

  it('reads why the stage waits from its snapshot, for a visitor who came after the event', () => {
    const late = stageLiveReducer(INITIAL_STAGE_LIVE_STATE, {
      type: 'snapshot',
      snapshot: {
        ...fixture.snapshot,
        waiting: { reason: 'spend limit', seq: 99 },
      },
    });
    expect(late.status).toBe('waiting');
    expect(late.waiting).toEqual({ reason: 'spend limit', seq: 99 });
    const idle = stageLiveReducer(INITIAL_STAGE_LIVE_STATE, {
      type: 'snapshot',
      snapshot: { ...fixture.snapshot, waiting: { reason: 'idle', seq: 99 } },
    });
    expect(idle.status).toBe('starting');
    expect(snapshot().waiting).toBeNull();
  });

  it('waits past its budget, the last episode kept, and plays again on the next event', () => {
    const played_ = apply(snapshot(), played(FIRST - 1));
    const waiting = apply(played_, [
      {
        type: 'waiting',
        seq: played_.seq + 1,
        episode: played_.episode,
        at: AT,
        reason: 'spend limit',
      },
    ]);
    expect(waiting.status).toBe('waiting');
    expect(waiting.waiting).toEqual({
      reason: 'spend limit',
      seq: played_.seq + 1,
    });
    // The last episode stays: its feed, its memory, its props.
    expect(waiting.feed).toBe(played_.feed);
    expect(waiting.memory).toBe(played_.memory);
    expect(waiting.props).toBe(played_.props);
    const back = apply(waiting, [
      {
        type: 'beat',
        seq: played_.seq + 2,
        episode: played_.episode,
        at: AT,
        beat_id: 'b',
        cue: 'Again',
      },
    ]);
    expect(back.status).toBe('live');
    expect(back.waiting).toBeNull();
  });

  it('starts when idle or warming up, and refuses a reason it does not read', () => {
    const length = FIRST;
    expect(fixtureEventAt(fixture, length - 1, AT)).toMatchObject({
      type: 'waiting',
      reason: 'warming up',
    });
    const warming = apply(snapshot(), played(length));
    expect(warming.status).toBe('starting');
    expect(warming.waiting?.reason).toBe('warming up');
    expect(warming.memory.map(item => item.id)).toEqual([
      ...INITIAL,
      'timeline',
      'findings',
      'briefing',
    ]);
    const idle = apply(snapshot(), [
      { type: 'waiting', seq: 101, episode: 0, at: AT, reason: 'idle' },
    ]);
    expect(idle.status).toBe('starting');
    expect(idle.waiting?.reason).toBe('idle');
    expect(() =>
      apply(snapshot(), [
        {
          type: 'waiting',
          seq: 101,
          episode: 1,
          at: AT,
          reason: 'pacing' as 'idle',
        },
      ]),
    ).toThrow(/pacing/);
  });

  it('ends an episode early, with fewer beats than it announced', () => {
    const state = apply(snapshot(), [
      {
        type: 'episode',
        seq: 101,
        episode: 1,
        at: AT,
        phase: 'start',
        title: 'Short',
        beat_count: 4,
      },
      {
        type: 'beat',
        seq: 102,
        episode: 1,
        at: AT,
        beat_id: 'one',
        cue: 'One',
      },
      {
        type: 'episode',
        seq: 103,
        episode: 1,
        at: AT,
        phase: 'end',
        title: 'Short',
        beat_count: 1,
      },
      { type: 'waiting', seq: 104, episode: 1, at: AT, reason: 'idle' },
    ]);
    expect(state.title).toBe('');
    expect(state.beat).toBeNull();
    expect(state.status).toBe('starting');
  });

  it('feeds the audience cues and the actions on no prop, with no trace', () => {
    const events = DATA_STAGE_FIXTURE.episode.map((_, k) =>
      fixtureEventAt(DATA_STAGE_FIXTURE, k, AT),
    );
    const state = apply(
      stageLiveReducer(INITIAL_STAGE_LIVE_STATE, {
        type: 'snapshot',
        snapshot: DATA_STAGE_FIXTURE.snapshot,
      }),
      events,
    );
    const cues = state.feed.filter(entry => entry.from === STAGE_AUDIENCE);
    expect(cues.map(entry => entry.to)).toEqual([
      'product-manager',
      'analyst',
      'analyst',
    ]);
    const nowhere = state.feed.filter(
      entry => entry.type === 'action' && entry.to === '',
    );
    expect(nowhere).toHaveLength(1);
    expect(Object.keys(state.traces).some(key => key.endsWith('->'))).toBe(
      false,
    );
  });

  it('refuses a prop the snapshot does not have', () => {
    expect(() =>
      apply(snapshot(), [
        {
          type: 'prop',
          seq: 101,
          episode: 1,
          at: AT,
          id: 'nowhere',
          state: 'breached',
          by: 'x',
          reason: '',
        },
      ]),
    ).toThrow(/nowhere/);
  });

  it('lays every fixture out, each prop beside its member', () => {
    for (const each of Object.values(STAGE_FIXTURES)) {
      const layout = layoutStage(
        each.snapshot.cast,
        each.snapshot.props,
        720,
        420,
      );
      for (const prop of each.snapshot.props) {
        const at = layout.props[prop.id];
        const by = layout.members[prop.attached_to];
        expect(Math.hypot(at.x - by.x, at.y - by.y)).toBeLessThan(90);
      }
    }
  });

  it('lays the stage out where its scene places it, all or none', () => {
    const { cast, props } = fixture.snapshot;
    const ids = [...cast.map(one => one.id), ...props.map(one => one.id)];
    const positions = Object.fromEntries(
      ids.map((id, at) => [id, { x: at / ids.length, y: 0.5 }]),
    );
    const layout = layoutStage(cast, props, 800, 400, positions);
    expect(layout.members.recon.y).toBe(layout.props['orders-db'].y);
    const { recon: _dropped, ...partial } = positions;
    expect(() => layoutStage(cast, props, 800, 400, partial)).toThrow(/recon/);
  });
});

describe('the time of a stage event', () => {
  it('refuses an event with no at', () => {
    expect(() =>
      parseStageEvent(
        JSON.stringify({
          type: 'beat',
          seq: 1,
          episode: 1,
          beat_id: 'b',
          cue: 'c',
        }),
      ),
    ).toThrow(/at/);
    expect(
      parseStageEvent(
        JSON.stringify({
          type: 'beat',
          seq: 1,
          episode: 1,
          at: AT,
          beat_id: 'b',
          cue: 'c',
        }),
      ).at,
    ).toBe(AT);
  });

  it('stamps a recorded event with the time it plays', () => {
    vi.useFakeTimers();
    try {
      vi.setSystemTime(AT);
      const seen: StageEvent[] = [];
      const close = fixtureStageSource(fixture, { speed: 1000 }).events(
        fixture.snapshot.seq,
        { onEvent: event => seen.push(event), onError: () => undefined },
      );
      vi.advanceTimersByTime(50);
      close();
      expect(seen.length).toBeGreaterThan(1);
      expect(seen[0].at).toBeGreaterThan(AT);
      for (let k = 1; k < seen.length; k += 1) {
        expect(seen[k].at).toBeGreaterThanOrEqual(seen[k - 1].at);
      }
    } finally {
      vi.useRealTimers();
    }
  });

  it('says the beat a line was said in, from the cue before it', () => {
    const events = played(FIRST);
    const state = apply(snapshot(), events);
    const said = state.feed.filter(
      entry => entry.type === 'message' && entry.from !== STAGE_AUDIENCE,
    );
    const last = said[said.length - 1];
    const cue = [...state.feed]
      .slice(0, state.feed.indexOf(last))
      .reverse()
      .find(entry => entry.type === 'message' && entry.from === STAGE_AUDIENCE);
    expect(beatOf(state.feed, last)).toBe(
      cue && cue.type === 'message' ? cue.text : null,
    );
    expect(beatOf(state.feed, last)).toBeTruthy();
  });

  it.each(Object.entries(STAGE_FIXTURES))(
    'starts %s on one initial item of each kind, with its content and no request',
    async (name, recorded) => {
      const state = stageLiveReducer(INITIAL_STAGE_LIVE_STATE, {
        type: 'snapshot',
        snapshot: recorded.snapshot,
      });
      expect(state.memory.map(item => item.kind).sort()).toEqual(
        [...KINDS].sort(),
      );
      const fetched = vi.spyOn(globalThis, 'fetch');
      const source = fixtureStageSource(recorded);
      for (const item of state.memory) {
        expect(item).toMatchObject({ updated_seq: 0, initial: true });
        const content = await source.memory(
          item.id,
          new AbortController().signal,
        );
        expect(content).toMatchObject({
          id: item.id,
          kind: item.kind,
          title: item.title,
        });
        // Small: a tab opens it at once.
        expect(JSON.stringify(content).length).toBeLessThan(4096);
      }
      expect(fetched).not.toHaveBeenCalled();
      fetched.mockRestore();
      // Every episode starts on them again, as its start says.
      const starts = recorded.episode.filter(
        event => event.type === 'episode' && event.phase === 'start',
      );
      expect(starts.length).toBeGreaterThan(0);
      for (const start of starts) {
        expect(start.type === 'episode' && start.memory).toEqual(
          recorded.snapshot.memory,
        );
      }
      expect(name).toBe(recorded.name);
    },
  );

  it('puts an episode’s item on top of the initial one, which a new version replaces', () => {
    const state = apply(snapshot(), played(FIRST));
    const documents = state.memory.filter(item => item.kind === 'document');
    expect(documents.map(item => [item.id, item.initial ?? false])).toEqual([
      ['runbook', true],
      ['timeline', false],
    ]);
    expect(newestOf(documents)?.id).toBe('timeline');
    // A kind the episode did not write stays open on its initial item.
    expect(
      newestOf(state.memory.filter(item => item.kind === 'notebook'))?.id,
    ).toBe('spend-analysis');
    // A new version of an initial item is the episode's: no longer initial.
    const rewritten = apply(state, [
      {
        type: 'memory',
        seq: state.seq + 1,
        episode: state.episode,
        at: AT,
        id: 'runbook',
        kind: 'document',
        title: 'Cloud operations runbook',
        op: 'update',
      },
    ]);
    const runbook = rewritten.memory.find(item => item.id === 'runbook');
    expect(runbook).toEqual({
      id: 'runbook',
      kind: 'document',
      title: 'Cloud operations runbook',
      updated_seq: state.seq + 1,
    });
    expect(
      newestOf(rewritten.memory.filter(item => item.kind === 'document'))?.id,
    ).toBe('runbook');
  });

  it('starts an episode on an empty memory when its scene has no initial item', () => {
    const state = apply(snapshot(), [
      {
        type: 'episode',
        seq: 101,
        episode: 1,
        at: AT,
        phase: 'start',
        title: 'A scene with no initial memory',
        beat_count: 1,
      },
    ]);
    expect(state.memory).toEqual([]);
  });

  it('opens the newest item of a kind: the one changed last', () => {
    expect(
      newestOf([
        { id: 'a', kind: 'deck', title: 'A', updated_seq: 9 },
        { id: 'b', kind: 'deck', title: 'B', updated_seq: 4 },
      ])?.id,
    ).toBe('a');
    expect(newestOf([])).toBeUndefined();
  });
});
