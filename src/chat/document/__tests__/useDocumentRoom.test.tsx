/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The room of a shared document, from its door: the id at once, the room
 * once the door answered, a view room read only, a refusal said — and the
 * door asked once however many times the host renders.
 */

import { afterEach, describe, expect, it, vi } from 'vitest';
import { renderHook, waitFor } from '@testing-library/react';
import { useDocumentRoom, type DocumentRoomRequest } from '../useDocumentRoom';

const DOOR = 'https://spacer.example/api/spacer/v1/sync/document/doc-1';
const USER = { id: 'u-ada', name: 'Ada', color: '#8250df' };

const answer = (body: unknown, status = 200) =>
  ({
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
  }) as Response;

const door = (access: 'update' | 'view' = 'update', token = 'room-token') =>
  answer({
    endpoint: '/api/spacer/v1/sync/ws',
    kind: 'document',
    token,
    access,
  });

/** A request made again at every render, as a host would. */
const request = (bearer = 'iam-token'): DocumentRoomRequest => ({
  doorUrl: DOOR,
  id: 'doc-1',
  user: { ...USER },
  bearer: () => bearer,
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('the room of a shared document', () => {
  it('is nothing for a document edited alone, and asks no door', () => {
    const fetcher = vi.fn();
    vi.stubGlobal('fetch', fetcher);
    const { result } = renderHook(() => useDocumentRoom(undefined));
    expect(result.current).toBeUndefined();
    expect(fetcher).not.toHaveBeenCalled();
  });

  it('gives the id at once and the room once the door answered, asked once', async () => {
    const fetcher = vi.fn(async () => door());
    vi.stubGlobal('fetch', fetcher);
    const { result, rerender } = renderHook(() => useDocumentRoom(request()));
    // While the door is asked: the document is known, its room is not.
    expect(result.current).toEqual({ id: 'doc-1' });
    await waitFor(() => expect(result.current?.room).toBeDefined());
    const first = result.current;
    expect(first?.room).toMatchObject({
      // A path is on the door's own host, `https` answering `wss`.
      url: 'wss://spacer.example/api/spacer/v1/sync/ws',
      id: 'doc-1',
      user: USER,
      readOnly: false,
    });
    expect(fetcher).toHaveBeenCalledTimes(1);
    const [url, init] = fetcher.mock.calls[0] as unknown as [
      string,
      RequestInit,
    ];
    expect(url).toBe(DOOR);
    expect(init.headers).toMatchObject({ Authorization: 'Bearer iam-token' });

    // Renders, a new sign-in token: nothing is asked, the same object comes back.
    rerender();
    rerender();
    expect(result.current).toBe(first);
    expect(fetcher).toHaveBeenCalledTimes(1);
  });

  it('opens the first connection with the token of that answer, and asks again for the next', async () => {
    const fetcher = vi
      .fn()
      .mockResolvedValueOnce(door('update', 'first'))
      .mockResolvedValueOnce(door('update', 'second'));
    vi.stubGlobal('fetch', fetcher);
    const { result } = renderHook(() => useDocumentRoom(request()));
    await waitFor(() => expect(result.current?.room).toBeDefined());
    const token = (result.current?.room as { token: () => Promise<string> })
      .token;
    expect(await token()).toBe('first');
    expect(fetcher).toHaveBeenCalledTimes(1);
    // The room asks again only when its token has to be renewed.
    expect(await token()).toBe('second');
    expect(fetcher).toHaveBeenCalledTimes(2);
  });

  it('is read only when the door opens to view', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => door('view')),
    );
    const { result } = renderHook(() => useDocumentRoom(request()));
    await waitFor(() => expect(result.current?.room).toBeDefined());
    expect(result.current?.room).toMatchObject({ readOnly: true });
  });

  it('says what the door refused, and does not ask again', async () => {
    const fetcher = vi.fn(async () =>
      answer({ detail: 'You do not have access to this document.' }, 403),
    );
    vi.stubGlobal('fetch', fetcher);
    const { result, rerender } = renderHook(() => useDocumentRoom(request()));
    await waitFor(() => expect(result.current?.error).toBeDefined());
    expect(result.current).toEqual({
      id: 'doc-1',
      error: 'You do not have access to this document.',
    });
    rerender();
    expect(fetcher).toHaveBeenCalledTimes(1);
  });
});
