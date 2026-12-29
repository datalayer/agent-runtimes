/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A shared document: its skeleton while the door is asked, the room of
 * `@datalayer/docs` joined once from the options it is given, the editor
 * once the room sent the document, a view room said, a refusal shown.
 *
 * The room is a fake: `@datalayer/loro-sync` is the contract, its CRDT is
 * not what is tested here.
 */

import React from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render } from '@testing-library/react';

const USER = { id: 'u-ada', name: 'Ada Lovelace', color: '#8250df' };

const sync = vi.hoisted(() => ({
  joins: [] as any[],
  leaves: 0,
  plugin: [] as any[],
  state: {
    status: 'connected',
    synced: true,
    readOnly: false,
    error: null as any,
  },
  room: {
    whenSynced: async () => undefined,
    on: () => () => undefined,
    presence: {
      getUser: () => ({ id: 'u-ada', name: 'Ada Lovelace', color: '#8250df' }),
      peers: () => [] as any[],
      subscribe: () => () => undefined,
    },
  },
}));

const NONE: any[] = [];

vi.mock('@datalayer/loro-sync/react', async () => {
  const react = await import('react');
  return {
    useRoom: (options: any) => {
      const key = options
        ? `${options.url}\n${options.kind}\n${options.id}`
        : null;
      // Joined for as long as it is mounted and the address and the
      // document stay the same, as the real hook does.
      react.useEffect(() => {
        if (!key) {
          return;
        }
        sync.joins.push(options);
        return () => {
          sync.leaves += 1;
        };
      }, [key]);
      return options
        ? { room: sync.room, ...sync.state }
        : {
            room: null,
            status: 'disconnected',
            synced: false,
            readOnly: false,
            error: null,
          };
    },
    useRoomState: () => sync.state,
    useCollaborators: () => NONE,
  };
});
// The plugin binding the editor to its room is recorded; the rest (the
// collaboration context the editor reads) is the real one.
vi.mock('@datalayer/loro-sync/lexical', async importOriginal => ({
  ...(await importOriginal<typeof import('@datalayer/loro-sync/lexical')>()),
  LoroCollaborationPlugin: (props: any) => {
    sync.plugin.push(props);
    return null;
  },
}));

vi.mock('@datalayer/jupyter-react', () => {
  class Kernel {
    ready = Promise.resolve();
    connection = null;
  }
  class OutputAdapter {
    outputArea = {
      model: { toJSON: () => [], changed: { connect: () => undefined } },
    };
    setOutputs() {}
  }
  return {
    Kernel,
    OutputAdapter,
    newUuid: () => Math.random().toString(36).slice(2),
    disposeServiceManager: () => undefined,
    JupyterReactTheme: ({ children }: { children: React.ReactNode }) =>
      children,
    KernelIndicator: () => null,
    // The document's skeleton, as a place to look for.
    SkeletonRegion: ({ label }: { label: string }) => (
      <div data-testid="document-skeleton" aria-label={label} />
    ),
    EditorHeaderSkeleton: () => null,
    loadJupyterConfig: () => ({}),
    OperationRunner: class {},
  };
});

vi.mock('../../../hooks/useAgentRuntimes', () => ({
  useAgentsRuntimes: () => ({ runtimes: [], refetchRuntimes: async () => {} }),
}));

const { EphemeralDocument } = await import('../EphemeralDocument');

/** Room options made again at every call, as a host's render would. */
const options = () => ({
  url: 'wss://spacer.example/api/spacer/v1/sync/ws',
  id: 'doc-1',
  user: { ...USER },
  readOnly: false,
  token: async () => 'room-token',
});

const SAVED = JSON.stringify({
  root: {
    type: 'root',
    version: 1,
    format: '',
    indent: 0,
    direction: null,
    children: [
      {
        type: 'paragraph',
        version: 1,
        format: '',
        indent: 0,
        direction: null,
        children: [
          {
            type: 'text',
            version: 1,
            text: 'Kept in this page only',
            format: 0,
            detail: 0,
            mode: 'normal',
            style: '',
          },
        ],
      },
    ],
  },
});

const show = (collaboration: any, onContentChange = vi.fn()) => (
  <EphemeralDocument
    documentId="doc-1"
    withoutRuntime
    inheritTheme
    autoFocus={false}
    showToolbar={false}
    content={SAVED}
    onContentChange={onContentChange}
    collaboration={collaboration}
  />
);

const editorOf = (container: HTMLElement) =>
  container.querySelector('[aria-label="Ephemeral document editor"]');

beforeEach(() => {
  sync.joins.length = 0;
  sync.leaves = 0;
  sync.plugin.length = 0;
  sync.state = {
    status: 'connected',
    synced: true,
    readOnly: false,
    error: null,
  };
});

describe('a shared document', () => {
  it('waits for its door: no editor, no room joined, nothing restored', async () => {
    const { container } = render(show({ id: 'doc-1' }));
    await act(async () => {
      await Promise.resolve();
    });
    expect(editorOf(container)).toBeNull();
    expect(
      container.querySelector('[data-testid="document-skeleton"]'),
    ).not.toBeNull();
    expect(sync.joins).toHaveLength(0);
    expect(container.textContent).not.toContain('Kept in this page only');
  });

  it('joins its room once and shows the editor when the room sent the document', async () => {
    const onContentChange = vi.fn();
    const { container, rerender } = render(
      show({ id: 'doc-1', room: options() }, onContentChange),
    );
    await vi.waitFor(() => expect(sync.plugin.length).toBeGreaterThan(0));
    // The host renders again with options made again: nothing is rejoined.
    rerender(show({ id: 'doc-1', room: options() }, onContentChange));
    rerender(show({ id: 'doc-1', room: options() }, onContentChange));
    expect(sync.joins).toHaveLength(1);
    expect(sync.leaves).toBe(0);
    expect(sync.joins[0]).toMatchObject({
      url: 'wss://spacer.example/api/spacer/v1/sync/ws',
      kind: 'document',
      id: 'doc-1',
    });
    const bound = sync.plugin[sync.plugin.length - 1];
    expect(bound.room).toBe(sync.room);
    // The server seeds a document room: this page writes nothing into it.
    expect(bound.shouldBootstrap).toBe(false);

    // Not drawn before the room sent the document.
    expect(editorOf(container)).toBeNull();
    await act(async () => {
      bound.onInitialization(true);
    });
    await vi.waitFor(() => expect(editorOf(container)).not.toBeNull());
    // The room is what the document holds: the local copy is left alone.
    expect(container.textContent).not.toContain('Kept in this page only');
    expect(onContentChange).not.toHaveBeenCalled();
  });

  it('says a room is view only', async () => {
    sync.state = { ...sync.state, readOnly: true };
    const { container } = render(
      show({ id: 'doc-1', room: { ...options(), readOnly: true } }),
    );
    await vi.waitFor(() =>
      expect(
        container.querySelector('.editor-collaboration')?.textContent,
      ).toContain('View only'),
    );
  });

  it('shows what the door refused in place of the document', async () => {
    const { container } = render(
      show({ id: 'doc-1', error: 'You do not have access to this document.' }),
    );
    await act(async () => {
      await Promise.resolve();
    });
    expect(container.textContent).toContain(
      'You do not have access to this document.',
    );
    expect(editorOf(container)).toBeNull();
    expect(sync.joins).toHaveLength(0);
  });

  it('shows why a room stopped for good', async () => {
    sync.state = {
      ...sync.state,
      synced: false,
      error: { code: 'refused', message: 'The room refused you.', fatal: true },
    };
    const { container } = render(show({ id: 'doc-1', room: options() }));
    await vi.waitFor(() =>
      expect(container.textContent).toContain('The room refused you.'),
    );
    expect(editorOf(container)).toBeNull();
  });
});

describe('a document edited alone', () => {
  it('restores its content and joins nothing', async () => {
    const { container } = render(show(undefined));
    await vi.waitFor(() =>
      expect(container.textContent).toContain('Kept in this page only'),
    );
    expect(sync.joins).toHaveLength(0);
    expect(container.querySelector('.editor-collaboration')).toBeNull();
  });
});
