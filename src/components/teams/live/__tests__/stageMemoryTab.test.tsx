/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A memory tab opens its item in an editor the reader may change: a newer
 * version from the agent replaces the reader's copy and says so, a hidden tab
 * keeps its copy and fetches nothing, and a host with a sign-in offers to
 * keep one's own in a Space.
 */

// @vitest-environment jsdom
import React from 'react';
import { act, cleanup, fireEvent, render } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  STAGE_MEMORY_WORDS,
  StageMemoryTab,
  type StageMemoryCache,
} from '../StageMemory';
import type { StageLiveSource } from '../stageLiveSource';
import type { StageMemoryContent, StageMemoryEntry } from '../stageLiveTypes';

vi.mock('../StageDocumentEditor', () => ({
  default: ({ markdown }: { markdown: string }) => (
    <div data-stage-document-editor="">{markdown}</div>
  ),
}));

afterEach(cleanup);

const entry = (seq: number): StageMemoryEntry => ({
  id: 'notes',
  kind: 'document',
  title: 'Notes',
  updated_seq: seq,
});

/** A source whose document says which version it is. */
const sourceOf = () => {
  let version = 0;
  const memory = vi.fn(async (id: string): Promise<StageMemoryContent> => ({
    id,
    kind: 'document',
    title: 'Notes',
    content: `# Version ${++version}`,
  }));
  return { source: { memory } as unknown as StageLiveSource, memory };
};

const flush = async () => {
  for (let tick = 0; tick < 5; tick += 1) {
    await act(async () => {
      await Promise.resolve();
    });
  }
};

const Tab = (props: {
  source: StageLiveSource;
  cache: StageMemoryCache;
  seq: number;
  active: boolean;
  onSignIn?: () => void;
}) => (
  <StageMemoryTab
    kind="document"
    items={[entry(props.seq)]}
    source={props.source}
    owner="the Cloud Ops Lead"
    cache={props.cache}
    active={props.active}
    height={400}
    onSignIn={props.onSignIn}
  />
);

describe('StageMemoryTab', () => {
  it('replaces the reader’s copy with the agent’s newer version, and says so', async () => {
    const { source, memory } = sourceOf();
    const cache: StageMemoryCache = new Map();
    const { container, rerender } = render(
      <Tab source={source} cache={cache} seq={1} active />,
    );
    await flush();
    expect(
      container.querySelector('[data-stage-document-editor]')?.textContent,
    ).toBe('# Version 1');
    expect(container.querySelector('[data-stage-memory-replaced]')).toBeNull();

    rerender(<Tab source={source} cache={cache} seq={2} active />);
    await flush();
    expect(memory).toHaveBeenCalledTimes(2);
    expect(
      container.querySelector('[data-stage-document-editor]')?.textContent,
    ).toBe('# Version 2');
    expect(
      container.querySelector('[data-stage-memory-replaced]')?.textContent,
    ).toBe(STAGE_MEMORY_WORDS.updated);
  });

  it('keeps its copy while hidden, fetching nothing, and opens the newer one when shown again', async () => {
    const { source, memory } = sourceOf();
    const cache: StageMemoryCache = new Map();
    const { container, rerender } = render(
      <Tab source={source} cache={cache} seq={1} active />,
    );
    await flush();
    rerender(<Tab source={source} cache={cache} seq={2} active={false} />);
    await flush();
    expect(memory).toHaveBeenCalledTimes(1);
    expect(
      container.querySelector('[data-stage-document-editor]')?.textContent,
    ).toBe('# Version 1');

    rerender(<Tab source={source} cache={cache} seq={2} active />);
    await flush();
    expect(memory).toHaveBeenCalledTimes(2);
    expect(
      container.querySelector('[data-stage-document-editor]')?.textContent,
    ).toBe('# Version 2');
  });

  it('offers a reader with no account to sign in, when the host gives the way', async () => {
    const { source } = sourceOf();
    const onSignIn = vi.fn();
    const { container } = render(
      <Tab
        source={source}
        cache={new Map()}
        seq={1}
        active
        onSignIn={onSignIn}
      />,
    );
    await flush();
    const link = container.querySelector('[data-stage-memory-sign-in]');
    expect(link?.textContent).toBe(STAGE_MEMORY_WORDS.signIn);
    fireEvent.click(link!);
    expect(onSignIn).toHaveBeenCalledTimes(1);
  });
});
