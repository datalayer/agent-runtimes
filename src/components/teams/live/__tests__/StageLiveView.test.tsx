/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A live stage drawn: its actors and props with their states, its
 * messages (a line clicked is shown on the stage), its details on hover
 * (kept by a click, closed by Escape), and its main actor's memory, opened
 * by id.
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
import { SECURITY_STAGE_FIXTURE } from '../stageLiveFixtures';

const source = fixtureStageSource(SECURITY_STAGE_FIXTURE, { speed: 1000 });

function Stage() {
  const live = useStageLiveSource(source);
  return (
    <StageLiveView
      live={live}
      accent="#fb7185"
      label="AI Security Operations, live"
    />
  );
}

beforeEach(() => {
  vi.useFakeTimers();
  // jsdom lays nothing out: the stage is given a width.
  vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(800);
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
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
  expect(document.querySelector('[data-stage-status="live"]')).toBeTruthy();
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
    expect(groups).toEqual(['SOC Lead', 'Defenders', 'Attackers']);
    expect(container.querySelectorAll('[data-stage-member]')).toHaveLength(8);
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

  it('shows a line of the messages on the stage, and lets it go', async () => {
    const { container } = render(<Stage />);
    await playEpisode();
    const line = container.querySelector<HTMLButtonElement>(
      '[data-stage-message-type="action"]',
    )!;
    fireEvent.click(line);
    expect(line.getAttribute('aria-pressed')).toBe('true');
    fireEvent.click(line);
    expect(line.getAttribute('aria-pressed')).toBe('false');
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

  it('opens a memory item, fetched by its id', async () => {
    const { container } = render(<Stage />);
    await playEpisode();
    const findings = container.querySelector<HTMLButtonElement>(
      '[data-stage-memory-item="findings"]',
    )!;
    await act(async () => {
      fireEvent.click(findings);
      await Promise.resolve();
    });
    expect(
      container.querySelector('[data-stage-memory-open="findings"]')
        ?.textContent,
    ).toContain('T1530');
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
      events: (after, { onEvent }) => {
        const timer = setTimeout(() =>
          onEvent({
            type: 'waiting',
            seq: after + 1,
            episode: 0,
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
    expect(container.querySelectorAll('[data-stage-member]')).toHaveLength(8);
  });
});
