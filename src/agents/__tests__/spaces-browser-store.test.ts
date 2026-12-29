/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The browser's rules, against a source in memory: it reads nothing until
 * somebody is signed in, forgets what it read when they sign out, reads a
 * space once until asked again, and opens an artifact through the platform's
 * openers — saying why when none takes it.
 */

import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  ArtifactOpeners,
  buildReactorFromPlugins,
  contribution,
  definePlugin,
  openArtifact,
  type OpenArtifactRequest,
} from '@datalayer/reactor';
import {
  configureSpacesSource,
  formatModified,
  getSpacesState,
  groupByType,
  loadArtifacts,
  loadSpaces,
  matchesFilter,
  openSpaceArtifact,
  resetSpaces,
  selectSpace,
  setSpacesView,
  sortArtifacts,
  toggleSpace,
  typeLabel,
} from '../plugins/spaces/store';
import {
  SignedOutError,
  type SpaceArtifact,
  type SpacesSource,
} from '../plugins/spaces/source';
import { toArtifact, toSpace } from '../plugins/spaces/records';

const ARTIFACTS: SpaceArtifact[] = [
  {
    id: 'd1',
    type: 'deck',
    name: 'Quarterly review',
    modified: '2026-12-17T10:00:00Z',
    spaceId: 's1',
  },
  {
    id: 'n1',
    type: 'notebook',
    name: 'Analysis',
    modified: '2026-12-18T08:00:00Z',
    spaceId: 's1',
  },
  {
    id: 'd2',
    type: 'deck',
    name: 'All hands',
    description: 'Monthly',
    spaceId: 's1',
  },
];

const memorySource = () => {
  let signedIn = false;
  const listeners = new Set<() => void>();
  const notify = () => listeners.forEach(listener => listener());
  const listArtifacts = vi.fn(async (spaceId: string) =>
    ARTIFACTS.filter(a => a.spaceId === spaceId),
  );
  const listSpaces = vi.fn(async () => [
    { id: 's2', name: 'Zeta' },
    { id: 's1', name: 'Alpha', handle: 'alpha' },
  ]);
  const write = vi.fn(async () => undefined);
  const source: SpacesSource = {
    id: 'memory',
    name: 'Memory',
    session: () => ({ signedIn, handle: signedIn ? 'eric' : undefined }),
    subscribe: listener => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    signOut: () => {
      signedIn = false;
      notify();
    },
    SignIn: () => null,
    listSpaces,
    listArtifacts,
    fetchArtifact: async (id: string) => ({
      artifact: ARTIFACTS.find(a => a.id === id)!,
      content: { id },
    }),
    content: artifact => ({ read: async () => ({ id: artifact.id }), write }),
  };
  return {
    source,
    listSpaces,
    listArtifacts,
    write,
    signIn: () => {
      signedIn = true;
      notify();
    },
  };
};

const settle = () => new Promise(resolve => setTimeout(resolve, 0));

afterEach(() => resetSpaces());

describe('the session', () => {
  it('reads nothing signed out, the spaces once signed in, and forgets them on sign-out', async () => {
    const memory = memorySource();
    configureSpacesSource(memory.source);
    expect(getSpacesState().session.signedIn).toBe(false);
    expect(await loadSpaces()).toEqual([]);
    expect(memory.listSpaces).not.toHaveBeenCalled();

    memory.signIn();
    await settle();
    const state = getSpacesState();
    expect(state.session).toEqual({ signedIn: true, handle: 'eric' });
    // Sorted by name, and the list shows the first.
    expect(state.spaces.data.map(s => s.name)).toEqual(['Alpha', 'Zeta']);
    expect(state.selected).toBe('s1');

    toggleSpace('s1');
    await settle();
    expect(getSpacesState().artifacts.s1.status).toBe('ready');

    memory.source.signOut();
    expect(getSpacesState().spaces.data).toEqual([]);
    expect(getSpacesState().artifacts).toEqual({});
    expect(getSpacesState().expanded).toEqual([]);
  });

  it('asks to sign in again when the source says the session ended', async () => {
    const memory = memorySource();
    memory.listArtifacts.mockRejectedValueOnce(new SignedOutError());
    configureSpacesSource(memory.source);
    memory.signIn();
    await settle();
    await expect(loadArtifacts('s1')).rejects.toThrow(SignedOutError);
    expect(getSpacesState().session.signedIn).toBe(false);
  });
});

describe('reading spaces', () => {
  it('reads a space once until forced, and keeps a failure to show', async () => {
    const memory = memorySource();
    configureSpacesSource(memory.source);
    memory.signIn();
    await settle();
    await loadArtifacts('s1');
    await loadArtifacts('s1');
    expect(memory.listArtifacts).toHaveBeenCalledTimes(1);
    await loadArtifacts('s1', true);
    expect(memory.listArtifacts).toHaveBeenCalledTimes(2);

    memory.listArtifacts.mockRejectedValueOnce(new Error('Spacer is down'));
    await expect(loadArtifacts('s2', true)).rejects.toThrow('Spacer is down');
    expect(getSpacesState().artifacts.s2).toMatchObject({
      status: 'failed',
      error: 'Spacer is down',
    });
  });

  it('keeps the view chosen, and reads the space the list shows', async () => {
    const memory = memorySource();
    configureSpacesSource(memory.source);
    memory.signIn();
    await settle();
    setSpacesView('list');
    expect(getSpacesState().view).toBe('list');
    expect(
      globalThis.localStorage?.getItem('reactor-spaces-view') ?? 'list',
    ).toBe('list');
    selectSpace('s2');
    await settle();
    expect(getSpacesState().selected).toBe('s2');
    expect(memory.listArtifacts).toHaveBeenCalledWith('s2');
  });
});

describe('opening', () => {
  const platform = async (open: (request: OpenArtifactRequest) => void) => {
    const decks = definePlugin({
      name: '@x/decks',
      contributes: [
        contribution(ArtifactOpeners, {
          types: ['deck'],
          label: 'Open in Decks',
          open,
        }),
      ],
    });
    const reactor = buildReactorFromPlugins([decks]);
    reactor.start();
    await reactor.whenReady();
    return reactor;
  };

  it('hands the opener the artifact, its space and its content, and says it opened', async () => {
    const memory = memorySource();
    configureSpacesSource(memory.source);
    memory.signIn();
    await settle();
    const received: OpenArtifactRequest[] = [];
    const reactor = await platform(request => {
      received.push(request);
    });
    const answer = await openSpaceArtifact(ARTIFACTS[0], request =>
      openArtifact(reactor, request),
    );
    expect(answer).toEqual({ ok: true, plugin: '@x/decks' });
    expect(received[0]).toMatchObject({
      id: 'd1',
      type: 'deck',
      name: 'Quarterly review',
      source: 'memory',
      location: { id: 's1', name: 'Alpha', handle: 'alpha' },
    });
    expect(await received[0].content.read()).toEqual({ id: 'd1' });
    await received[0].content.write?.({ changed: true });
    expect(memory.write).toHaveBeenCalledWith({ changed: true });
    expect(getSpacesState().notice).toEqual({
      tone: 'success',
      text: 'Quarterly review is open.',
    });
    expect(getSpacesState().opening).toBeUndefined();
  });

  it('says why an artifact nobody opens did not open', async () => {
    const memory = memorySource();
    configureSpacesSource(memory.source);
    memory.signIn();
    await settle();
    const reactor = await platform(() => undefined);
    const answer = await openSpaceArtifact(ARTIFACTS[1], request =>
      openArtifact(reactor, request),
    );
    expect(answer).toEqual({
      ok: false,
      error: 'Analysis did not open: No application here opens notebooks.',
    });
    expect(getSpacesState().notice?.tone).toBe('danger');
  });
});

describe('what the views show', () => {
  it('filters on every word, in the name, the type or the description', () => {
    expect(
      ARTIFACTS.filter(a => matchesFilter(a, 'deck')).map(a => a.id),
    ).toEqual(['d1', 'd2']);
    expect(
      ARTIFACTS.filter(a => matchesFilter(a, 'monthly HANDS')).map(a => a.id),
    ).toEqual(['d2']);
    expect(ARTIFACTS.filter(a => matchesFilter(a, '  ')).length).toBe(3);
  });

  it('sorts by name, by type, or the latest change first', () => {
    expect(sortArtifacts(ARTIFACTS, 'name').map(a => a.id)).toEqual([
      'd2',
      'n1',
      'd1',
    ]);
    expect(sortArtifacts(ARTIFACTS, 'type').map(a => a.id)).toEqual([
      'd2',
      'd1',
      'n1',
    ]);
    expect(sortArtifacts(ARTIFACTS, 'modified').map(a => a.id)).toEqual([
      'n1',
      'd1',
      'd2',
    ]);
  });

  it('groups the tree by type, and names the types', () => {
    expect(
      groupByType(ARTIFACTS).map(([type, list]) => [type, list.map(a => a.id)]),
    ).toEqual([
      ['deck', ['d2', 'd1']],
      ['notebook', ['n1']],
    ]);
    expect(typeLabel('spreadsheet', true)).toBe('Spreadsheets');
    expect(typeLabel('evalset')).toBe('Evalset');
  });

  it('says when an artifact changed as a person would', () => {
    const now = new Date('2026-12-18T12:00:00Z');
    expect(formatModified('2026-12-18T11:59:30Z', now)).toBe('just now');
    expect(formatModified('2026-12-18T11:15:00Z', now)).toBe('45 min ago');
    expect(formatModified('2026-12-18T09:00:00Z', now)).toBe('3 h ago');
    expect(formatModified('2026-12-17T08:00:00Z', now)).toBe('yesterday');
    expect(formatModified('2026-11-02T08:00:00Z', now)).toBe('2 Nov');
    expect(formatModified('2025-11-02T08:00:00Z', now)).toBe('2 Nov 2025');
    expect(formatModified(undefined, now)).toBe('');
    expect(formatModified('not a date', now)).toBe('');
  });
});

describe('Spacer records', () => {
  it('reads spaces and artifacts, and drops a record that says not what it is', () => {
    expect(
      toSpace({
        uid: 's1',
        name_t: 'Team',
        handle_s: 'team',
        variant_s: 'default',
        public_b: true,
      }),
    ).toEqual({
      id: 's1',
      name: 'Team',
      handle: 'team',
      description: undefined,
      variant: 'default',
      public: true,
    });
    expect(toSpace({ name_t: 'No id' })).toBeUndefined();
    expect(
      toArtifact(
        {
          uid: 'a1',
          type_s: 'deck',
          name_t: 'Pitch',
          last_update_ts_dt: '2026-12-01T00:00:00Z',
        },
        's1',
      ),
    ).toEqual({
      id: 'a1',
      type: 'deck',
      name: 'Pitch',
      description: undefined,
      modified: '2026-12-01T00:00:00Z',
      spaceId: 's1',
    });
    expect(toArtifact({ uid: 'a2', type_s: 'notebook' }, 's1')?.name).toBe(
      'Untitled notebook',
    );
    expect(toArtifact({ uid: 'a3' }, 's1')).toBeUndefined();
    // The space a record is in, when the caller does not know it.
    expect(
      toArtifact({ uid: 'a4', type_s: 'deck', space_uid: 's9' })?.spaceId,
    ).toBe('s9');
    expect(toArtifact({ uid: 'a6', type_s: 'deck' })?.spaceId).toBe('');
    // Spacer stores a document as a lexical: the tree groups it as Documents.
    expect(toArtifact({ uid: 'a7', type_s: 'lexical' }, 's1')?.type).toBe(
      'document',
    );
    expect(
      typeLabel(toArtifact({ uid: 'a7', type_s: 'lexical' }, 's1')!.type, true),
    ).toBe('Documents');
  });
});
