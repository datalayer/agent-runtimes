/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A live stage drawn: its actors and props with their states, its
 * messages with their times (a line clicked is shown on the stage and
 * opened whole), its details on hover (kept by a click, closed by Escape),
 * and the main actor's documents, a tab per kind, opened by id.
 */

// @vitest-environment jsdom
import React from 'react';
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { StageLiveView } from '../StageLiveView';
import { useStageLiveSource } from '../useStageLive';
import { fixtureStageSource, type StageLiveSource } from '../stageLiveSource';
import { CLOUD_STAGE_FIXTURE, STAGE_FIXTURES } from '../stageLiveFixtures';
import type { StageFixture } from '../stageLiveSource';
import { stageTime } from '../StageMessages';

// The editors are the libraries' own, loaded when a tab opens: stood in for
// by what they were given, so the panel is what is tested here.
vi.mock('../StageSheetEditor', () => ({
  default: ({ item }: { item: { content: unknown } }) => (
    <div data-stage-sheet-editor="">{JSON.stringify(item.content)}</div>
  ),
}));
vi.mock('../StageDeckEditor', () => ({
  default: ({ item }: { item: { content: { slides: unknown[] } } }) => (
    <div data-stage-deck-editor={item.content.slides.length} />
  ),
}));
vi.mock('../StageDocumentEditor', () => ({
  default: ({ markdown }: { markdown: string }) => (
    <div data-stage-document-editor="">{markdown}</div>
  ),
}));

/** When the events are made, in epoch milliseconds. */
const AT = 1_767_016_000_000;

const source = fixtureStageSource(CLOUD_STAGE_FIXTURE, { speed: 1000 });

/** The cloud stage as a scene with no initial memory would be: nothing held before an episode writes. */
const BARE_FIXTURE: StageFixture = {
  ...CLOUD_STAGE_FIXTURE,
  name: 'no-initial-memory',
  snapshot: { ...CLOUD_STAGE_FIXTURE.snapshot, memory: [] },
  episode: CLOUD_STAGE_FIXTURE.episode.map(event => {
    if (event.type !== 'episode') {
      return event;
    }
    const { memory: _initial, ...bare } = event;
    return bare;
  }),
};
const bareSource = fixtureStageSource(BARE_FIXTURE, { speed: 1000 });

function Stage({ from = source }: { from?: StageLiveSource }) {
  const live = useStageLiveSource(from);
  return (
    <StageLiveView
      live={live}
      accent="#fb7185"
      label="AI Cloud Operations, live"
    />
  );
}

beforeEach(() => {
  vi.useFakeTimers();
  // jsdom lays nothing out: the stage is given a width.
  vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(800);
  // Primer's Dialog watches its size; jsdom has no ResizeObserver.
  vi.stubGlobal(
    'ResizeObserver',
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  );
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

const settle = async () => {
  // The snapshot read, and the stream open after it.
  for (let tick = 0; tick < 5; tick += 1) {
    await act(async () => {
      await Promise.resolve();
    });
  }
};

/** Steps the stage, at a thousand times its pace, until `selector` shows. */
const playUntil = async (selector: string) => {
  for (
    let step = 0;
    step < 400 && !document.querySelector(selector);
    step += 1
  ) {
    await act(async () => {
      vi.advanceTimersByTime(1);
    });
  }
};

const playEpisode = async () => {
  await settle();
  const status = document.querySelector('[data-stage-status="live"]');
  // Written in advance and played in the page: never said to be live.
  expect(status?.textContent).toContain('Replay');
  expect(status?.textContent).not.toContain('Live');
  // One episode whole: until its last memory item, before the next one starts.
  await playUntil('[data-stage-memory-item="briefing"]');
};

describe('StageLiveView', () => {
  it('draws the actors by group, and the props in the state the events left', async () => {
    const { container } = render(<Stage />);
    await playEpisode();
    const groups = [...container.querySelectorAll('[data-stage-group]')].map(
      node => node.getAttribute('data-stage-group'),
    );
    // The Cost Analyst stands in the defenders' column: its group's label
    // would run into theirs, and is left out.
    expect(groups).toEqual(['Cloud Ops Lead', 'Defenders', 'Attackers']);
    expect(container.querySelectorAll('[data-stage-member]')).toHaveLength(9);
    expect(
      container
        .querySelector('[data-stage-prop="customer-data"]')
        ?.getAttribute('data-stage-prop-state'),
    ).toBe('protected');
    expect(
      container
        .querySelector('[data-stage-trace="credential-stuffer->deploy-role"]')
        ?.getAttribute('data-stage-outcome'),
    ).toBe('breached');
  });

  it('plays the cost control episode next: its changes drawn held, its props as they were', async () => {
    const { container } = render(<Stage />);
    await playEpisode();
    // The next episode whole: until the Cost Analyst has asked for its last change.
    await playUntil(
      '[data-stage-trace="cost-analyst->monthly-budget"][data-stage-outcome="held"]',
    );
    for (const prop of ['batch-fleet', 'orders-db', 'monthly-budget']) {
      expect(
        container
          .querySelector(`[data-stage-trace="cost-analyst->${prop}"]`)
          ?.getAttribute('data-stage-outcome'),
      ).toBe('held');
      // Asked, not made: the prop stands as the episode found it.
      expect(
        container
          .querySelector(`[data-stage-prop="${prop}"]`)
          ?.getAttribute('data-stage-prop-state'),
      ).toBe('ok');
    }
    expect(
      container.querySelector('[data-stage-memory-item="savings"]'),
    ).toBeTruthy();
    // The security episode's documents went with it.
    expect(
      container.querySelector('[data-stage-memory-item="briefing"]'),
    ).toBeNull();
  });

  it('shows a line on the stage and opens it whole, and lets it go when closed', async () => {
    const { container } = render(<Stage />);
    await playEpisode();
    const line = container.querySelector<HTMLButtonElement>(
      '[data-stage-message-type="action"]',
    )!;
    const id = line.getAttribute('data-stage-message');
    fireEvent.click(line);
    expect(line.getAttribute('aria-pressed')).toBe('true');
    const dialog = screen.getByRole('dialog');
    expect(dialog.querySelector(`[data-stage-entry="${id}"]`)).toBeTruthy();
    for (const fact of ['Caller', 'Target', 'Status', 'Outcome', 'Duration']) {
      expect(dialog.textContent).toContain(fact);
    }
    expect(dialog.querySelector('[data-stage-entry-call]')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Close' }));
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(line.getAttribute('aria-pressed')).toBe('false');
  });

  it('opens a message whole: its ends, its full text, its episode and beat', async () => {
    const { container } = render(<Stage />);
    await playEpisode();
    const line = [
      ...container.querySelectorAll<HTMLButtonElement>(
        '[data-stage-message-type="message"]',
      ),
    ].find(one => !one.querySelector('[data-stage-audience]'))!;
    fireEvent.click(line);
    const dialog = screen.getByRole('dialog');
    const text = dialog.querySelector('[data-stage-entry-text]')?.textContent;
    expect(text?.length).toBeGreaterThan(0);
    expect(line.textContent).toContain(text!.slice(0, 20));
    expect(dialog.textContent).toContain('Episode');
    expect(dialog.textContent).toContain('Beat');
    fireEvent.keyDown(dialog, { key: 'Escape' });
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('shows a message’s A2A payload folded, printed once opened', async () => {
    const { container } = render(<Stage />);
    await playEpisode();
    const line = [
      ...container.querySelectorAll<HTMLButtonElement>(
        '[data-stage-message-type="message"]',
      ),
    ].find(one => !one.querySelector('[data-stage-audience]'))!;
    fireEvent.click(line);
    const dialog = screen.getByRole('dialog');
    const text = dialog.querySelector('[data-stage-entry-text]')!.textContent;
    const details = dialog.querySelector<HTMLDetailsElement>(
      '[data-stage-entry-a2a]',
    )!;
    expect(details.textContent).toContain('SendStreamingMessage request');
    // Its ids are facts of the line; its JSON is printed only once opened.
    expect(dialog.textContent).toContain('Context');
    expect(dialog.textContent).toContain('Message');
    expect(dialog.querySelector('[data-stage-entry-a2a-json]')).toBeNull();
    details.open = true;
    fireEvent(details, new Event('toggle'));
    const json = JSON.parse(
      dialog.querySelector('[data-stage-entry-a2a-json]')!.textContent!,
    );
    expect(json.method).toBe('SendStreamingMessage');
    expect(json.params.message.role).toBe('ROLE_USER');
    expect(json.params.message.parts).toEqual([{ text }]);
    expect(
      screen.getByRole('button', { name: 'Copy the A2A payload' }),
    ).toBeTruthy();
  });

  it('says when each line was made, in the reader’s locale', async () => {
    const { container } = render(<Stage />);
    await playEpisode();
    const times = [
      ...container.querySelectorAll<HTMLTimeElement>(
        '[data-stage-message-time]',
      ),
    ];
    expect(times.length).toBeGreaterThan(0);
    for (const time of times) {
      const at = Date.parse(time.getAttribute('datetime')!);
      expect(Number.isFinite(at)).toBe(true);
      expect(time.textContent).toBe(stageTime(at));
    }
  });

  it('keeps only one actor’s lines when filtered', async () => {
    const { container } = render(<Stage />);
    await playEpisode();
    const filter = container.querySelector<HTMLSelectElement>(
      '[data-stage-messages-filter]',
    )!;
    fireEvent.change(filter, { target: { value: 'responder' } });
    const rows = [...container.querySelectorAll('[data-stage-message]')];
    expect(rows.length).toBeGreaterThan(0);
    expect(rows.length).toBeLessThan(6);
  });

  it('peeks the details on hover, keeps them on a click, closes them on Escape', async () => {
    const { container } = render(<Stage />);
    await playEpisode();
    const sentinel = container.querySelector<HTMLButtonElement>(
      '[data-stage-member="threat-hunter"]',
    )!;
    fireEvent.pointerEnter(sentinel);
    expect(screen.getByRole('tooltip').textContent).toContain('Threat Hunter');
    fireEvent.pointerLeave(sentinel);
    expect(screen.queryByRole('tooltip')).toBeNull();
    fireEvent.click(sentinel);
    expect(sentinel.getAttribute('aria-expanded')).toBe('true');
    expect(screen.getByRole('tooltip')).toBeTruthy();
    fireEvent.keyDown(sentinel, { key: 'Escape' });
    expect(screen.queryByRole('tooltip')).toBeNull();
  });

  it.each(Object.entries(STAGE_FIXTURES))(
    'opens each tab of %s on its initial item at once, uncounted',
    async (_name, recorded) => {
      const from = fixtureStageSource(recorded, { speed: 1000 });
      const memory = vi.spyOn(from, 'memory');
      const { container } = render(<Stage from={from} />);
      // The snapshot only: no event played yet.
      await settle();
      for (const kind of ['document', 'spreadsheet', 'deck', 'notebook']) {
        expect(
          container.querySelector(`[data-stage-memory-empty="${kind}"]`),
        ).toBeNull();
        const items = container.querySelectorAll(
          `[data-stage-memory-item][data-stage-memory-kind="${kind}"]`,
        );
        expect(items).toHaveLength(1);
        expect(items[0].getAttribute('aria-pressed')).toBe('true');
        // No count: the counts are for what the episode writes.
        expect(
          container.querySelector(`[data-stage-tab="${kind}"]`)?.textContent,
        ).not.toMatch(/\d/);
      }
      // Nothing read for a hidden tab; the tab opened reads its item, from the fixture.
      expect(memory).not.toHaveBeenCalled();
      await act(async () => {
        fireEvent.click(
          container.querySelector('[data-stage-tab="spreadsheet"]')!,
        );
        await Promise.resolve();
      });
      expect(memory).toHaveBeenCalledTimes(1);
      const sheet = recorded.snapshot.memory.find(
        item => item.kind === 'spreadsheet',
      )!;
      expect(memory.mock.calls[0][0]).toBe(sheet.id);
      await settle();
      expect(
        container.querySelector(
          `[data-stage-memory-open="${sheet.id}"] [data-stage-sheet-editor]`,
        )?.textContent,
      ).toContain('columns');
    },
  );

  it('puts what the episode writes on top of the initial item, and counts it', async () => {
    const { container } = render(<Stage />);
    await playEpisode();
    const documents = [
      ...container.querySelectorAll(
        '[data-stage-memory-item][data-stage-memory-kind="document"]',
      ),
    ];
    expect(
      documents.map(item => [
        item.getAttribute('data-stage-memory-item'),
        item.getAttribute('aria-pressed'),
      ]),
    ).toEqual([
      ['runbook', 'false'],
      ['timeline', 'true'],
    ]);
    expect(
      container.querySelector('[data-stage-tab="document"]')?.textContent,
    ).toContain('1');
    // The notebook, which the episode did not write, stays on its initial item, uncounted.
    expect(
      container.querySelector('[data-stage-tab="notebook"]')?.textContent,
    ).not.toMatch(/\d/);
  });

  it('says what each document tab will hold before anything is written, for a scene with no initial memory', async () => {
    const { container } = render(<Stage from={bareSource} />);
    await settle();
    for (const kind of ['document', 'spreadsheet', 'deck', 'notebook']) {
      const empty = container.querySelector(
        `[data-stage-memory-empty="${kind}"]`,
      );
      expect(empty?.textContent).toContain(`No ${kind} yet`);
      expect(empty?.textContent).toContain('The Cloud Ops Lead');
    }
    // The messages are the tab open first.
    expect(
      container
        .querySelector('[data-stage-panel]')
        ?.getAttribute('data-stage-panel'),
    ).toBe('messages');
  });

  it('opens a tab’s newest item, fetched by its id, and fetches nothing for a hidden tab', async () => {
    const memory = vi.spyOn(source, 'memory');
    const { container } = render(<Stage />);
    await playEpisode();
    expect(memory).not.toHaveBeenCalled();
    await act(async () => {
      fireEvent.click(
        container.querySelector('[data-stage-tab="spreadsheet"]')!,
      );
      await Promise.resolve();
    });
    expect(
      container
        .querySelector('[data-stage-panel]')
        ?.getAttribute('data-stage-panel'),
    ).toBe('spreadsheet');
    expect(memory).toHaveBeenCalledTimes(1);
    expect(memory.mock.calls[0][0]).toBe('findings');
    await settle();
    expect(
      container.querySelector('[data-stage-memory-open="findings"]')
        ?.textContent,
    ).toContain('T1530');
    // The messages stay mounted, hidden, with their rows.
    expect(container.querySelector('[data-stage-message]')).toBeTruthy();
    // Back and forth: the item is read again from the cache.
    await act(async () => {
      fireEvent.click(container.querySelector('[data-stage-tab="messages"]')!);
      await Promise.resolve();
    });
    await act(async () => {
      fireEvent.click(
        container.querySelector('[data-stage-tab="spreadsheet"]')!,
      );
      await Promise.resolve();
    });
    expect(memory).toHaveBeenCalledTimes(1);
  });

  it('opens the deck tab on its newest deck, in the deck editor', async () => {
    const { container } = render(<Stage />);
    await playEpisode();
    await act(async () => {
      fireEvent.click(container.querySelector('[data-stage-tab="deck"]')!);
      await Promise.resolve();
    });
    const briefing = container.querySelector(
      '[data-stage-memory-item="briefing"]',
    );
    expect(briefing?.getAttribute('aria-pressed')).toBe('true');
    await settle();
    expect(
      container
        .querySelector(
          '[data-stage-memory-open="briefing"] [data-stage-deck-editor]',
        )
        ?.getAttribute('data-stage-deck-editor'),
    ).toBe('3');
    // No sign-in offered by a host that gives none.
    expect(container.querySelector('[data-stage-memory-sign-in]')).toBeNull();
  });

  it('says the audience cues from an Audience chip, with no edge on the stage', async () => {
    const { container } = render(<Stage />);
    await playEpisode();
    expect(
      container.querySelectorAll('[data-stage-audience]').length,
    ).toBeGreaterThan(0);
    expect(
      container.querySelector('[data-stage-trace^="audience->"]'),
    ).toBeNull();
  });

  it('starts the next episode, the last one still shown', async () => {
    const { container } = render(<Stage />);
    await playEpisode();
    await playUntil('[data-stage-status="starting"]');
    expect(
      container.querySelector('[data-stage-status="starting"]')?.textContent,
    ).toContain('Starting the next episode…');
    // No error over the stage, and the last episode's memory stays.
    expect(container.querySelector('[data-stage-waiting]')).toBeNull();
    expect(
      container.querySelector('[data-stage-memory-item="briefing"]'),
    ).toBeTruthy();
    await playUntil('[data-stage-status="live"]');
    expect(container.querySelector('[data-stage-status="live"]')).toBeTruthy();
  });

  it('says the day’s budget is used below the stage, the stage still drawn', async () => {
    const spent: StageLiveSource = {
      ...source,
      key: 'spent',
      replay: false,
      events: (after, { onEvent }) => {
        const timer = setTimeout(() =>
          onEvent({
            type: 'waiting',
            seq: after + 1,
            episode: 0,
            at: AT,
            reason: 'spend limit',
          }),
        );
        return () => clearTimeout(timer);
      },
    };
    function Spent() {
      const live = useStageLiveSource(spent);
      return <StageLiveView live={live} accent="#fb7185" label="Spent" />;
    }
    const { container } = render(<Spent />);
    await settle();
    await playUntil('[data-stage-status="waiting"]');
    expect(container.querySelector('[data-stage-waiting]')?.textContent).toBe(
      "The stage has used today's budget. It plays again tomorrow.",
    );
    expect(container.querySelectorAll('[data-stage-member]')).toHaveLength(9);
  });
});
