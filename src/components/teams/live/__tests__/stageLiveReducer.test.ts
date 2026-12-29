/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A live stage's state from its snapshot and its events: a prop's state
 * follows the `prop` events, a new episode puts it back, an event is applied
 * once, and the feed stays bounded.
 */

import { describe, expect, it } from 'vitest';
import {
  INITIAL_STAGE_LIVE_STATE,
  STAGE_FEED_LIMIT,
  stageLiveReducer,
  traceKey,
  type StageLiveState,
} from '../stageLiveReducer';
import { fixtureEventAt } from '../stageLiveSource';
import {
  DATA_STAGE_FIXTURE,
  SECURITY_STAGE_FIXTURE,
  STAGE_FIXTURES,
} from '../stageLiveFixtures';
import { STAGE_AUDIENCE, type StageEvent } from '../stageLiveTypes';
import { layoutStage } from '../stageLayout';

const fixture = SECURITY_STAGE_FIXTURE;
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
  Array.from({ length: count }, (_, k) => fixtureEventAt(fixture, k));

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
    ]);
    expect(state.props['deploy-role'].state).toBe('ok');
    expect(state.castById['soc-lead'].group).toBe('SOC Lead');
    expect(state.castById.recon.color).toBe('orange');
  });

  it('changes a prop on its prop events, and only on them', () => {
    const events = fixture.episode.map((_, k) => fixtureEventAt(fixture, k));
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
    const length = fixture.episode.length;
    const first = apply(snapshot(), played(length));
    expect(first.props['customer-data'].state).toBe('protected');
    // Between two episodes the title is empty.
    expect(first.title).toBe('');
    const second = apply(first, [fixtureEventAt(fixture, length)]);
    expect(second.episode).toBe(2);
    expect(second.title).toBe('Stolen keys and an open bucket');
    expect(second.props['customer-data'].state).toBe('ok');
    expect(second.traces).toEqual({});
    expect(second.working).toEqual({});
    // The feed carries on across episodes.
    expect(second.feed.length).toBe(first.feed.length);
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
    const state = apply(snapshot(), played(fixture.episode.length));
    expect(state.memory.map(item => item.id)).toEqual([
      'timeline',
      'findings',
      'briefing',
    ]);
    // The timeline, written first, was updated after the findings.
    expect(state.memory[0].updated_seq).toBeGreaterThan(
      state.memory[1].updated_seq,
    );
  });

  it('waits past its budget, the last episode kept, and plays again on the next event', () => {
    const played_ = apply(snapshot(), played(fixture.episode.length - 1));
    const waiting = apply(played_, [
      {
        type: 'waiting',
        seq: played_.seq + 1,
        episode: played_.episode,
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
        beat_id: 'b',
        cue: 'Again',
      },
    ]);
    expect(back.status).toBe('live');
    expect(back.waiting).toBeNull();
  });

  it('starts when idle or warming up, and refuses a reason it does not read', () => {
    const length = fixture.episode.length;
    expect(fixtureEventAt(fixture, length - 1)).toMatchObject({
      type: 'waiting',
      reason: 'warming up',
    });
    const warming = apply(snapshot(), played(length));
    expect(warming.status).toBe('starting');
    expect(warming.waiting?.reason).toBe('warming up');
    expect(warming.memory.map(item => item.id)).toEqual([
      'timeline',
      'findings',
      'briefing',
    ]);
    const idle = apply(snapshot(), [
      { type: 'waiting', seq: 101, episode: 0, reason: 'idle' },
    ]);
    expect(idle.status).toBe('starting');
    expect(idle.waiting?.reason).toBe('idle');
    expect(() =>
      apply(snapshot(), [
        {
          type: 'waiting',
          seq: 101,
          episode: 1,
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
        phase: 'start',
        title: 'Short',
        beat_count: 4,
      },
      { type: 'beat', seq: 102, episode: 1, beat_id: 'one', cue: 'One' },
      {
        type: 'episode',
        seq: 103,
        episode: 1,
        phase: 'end',
        title: 'Short',
        beat_count: 1,
      },
      { type: 'waiting', seq: 104, episode: 1, reason: 'idle' },
    ]);
    expect(state.title).toBe('');
    expect(state.beat).toBeNull();
    expect(state.status).toBe('starting');
  });

  it('feeds the audience cues and the actions on no prop, with no trace', () => {
    const events = DATA_STAGE_FIXTURE.episode.map((_, k) =>
      fixtureEventAt(DATA_STAGE_FIXTURE, k),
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
