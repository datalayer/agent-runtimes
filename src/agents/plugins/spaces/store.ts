/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The browser's state: who is signed in, the spaces and what each holds,
 * how they are shown, and the artifact being opened.
 *
 * One store for the sidebar panel, the wide browser and the commands an
 * agent calls, so the three never disagree: an agent that lists a space
 * fills the tree a person then expands, and a person's choice of tree or
 * list holds in both places.
 *
 * @module agents/plugins/spaces/store
 */

import { useSyncExternalStore } from 'react';
import type { ArtifactRef, OpenArtifactRequest } from '@datalayer/reactor';
import {
  SignedOutError,
  type Space,
  type SpaceArtifact,
  type SpacesSession,
  type SpacesSource,
} from './source';

/** How the content of the spaces is shown: a tree of spaces, or the list of one. */
export type SpacesView = 'tree' | 'list';

/** What the list is sorted by. */
export type SpacesSort = 'name' | 'modified' | 'type';

/** Something read from the source, and how far along it is. */
export type Loaded<T> = {
  status: 'idle' | 'loading' | 'ready' | 'failed';
  data: T;
  error?: string;
};

export type SpacesState = {
  session: SpacesSession;
  spaces: Loaded<Space[]>;
  /** The artifacts of each space read so far, by space id. */
  artifacts: Record<string, Loaded<SpaceArtifact[]>>;
  view: SpacesView;
  sort: SpacesSort;
  /** The spaces open in the tree. */
  expanded: string[];
  /** The space the list shows. */
  selected?: string;
  /** What the person typed to narrow the artifacts down. */
  filter: string;
  /** The artifact being opened, by id. */
  opening?: string;
  /** What the last opening said. */
  notice?: { tone: 'success' | 'danger'; text: string };
  /** Whether the wide browser is on screen. */
  browsing: boolean;
  /** Whether the sign-in form is on screen. */
  signingIn: boolean;
};

const VIEW_KEY = 'datalayer-spaces-view';

const storedView = (): SpacesView => {
  try {
    return globalThis.localStorage?.getItem(VIEW_KEY) === 'list'
      ? 'list'
      : 'tree';
  } catch {
    return 'tree';
  }
};

const EMPTY_SPACES: Loaded<Space[]> = { status: 'idle', data: [] };

const firstFrame = (): SpacesState => ({
  session: { signedIn: false },
  spaces: EMPTY_SPACES,
  artifacts: {},
  view: storedView(),
  sort: 'name',
  expanded: [],
  filter: '',
  browsing: false,
  signingIn: false,
});

let state: SpacesState = firstFrame();
let source: SpacesSource | undefined;
let unsubscribeSource: (() => void) | undefined;
const listeners = new Set<() => void>();

const set = (patch: Partial<SpacesState>): void => {
  state = { ...state, ...patch };
  listeners.forEach(listener => listener());
};

export const getSpacesState = (): SpacesState => state;

export const subscribeSpaces = (listener: () => void): (() => void) => {
  listeners.add(listener);
  return () => listeners.delete(listener);
};

export const useSpacesState = (): SpacesState =>
  useSyncExternalStore(subscribeSpaces, getSpacesState, getSpacesState);

/** The source configured, if one is: what the agent's tools read, else the Datalayer one. */
export const configuredSpacesSource = (): SpacesSource | undefined => source;

/** The source the store reads from. Throws before the plugin configured one. */
export const spacesSource = (): SpacesSource => {
  if (!source) {
    throw new Error(
      'The spaces plugin has no source: configure one before reading spaces.',
    );
  }
  return source;
};

const message = (error: unknown): string =>
  error instanceof Error ? error.message : String(error);

/** Follow who is signed in: their spaces once they are, nothing once they are not. */
const followSession = (): void => {
  const next = spacesSource().session();
  const was = state.session;
  if (was.signedIn === next.signedIn && was.handle === next.handle) {
    return;
  }
  if (!next.signedIn) {
    set({
      session: next,
      spaces: EMPTY_SPACES,
      artifacts: {},
      expanded: [],
      selected: undefined,
      opening: undefined,
    });
    return;
  }
  // Somebody else, or somebody at last: what was read was not theirs.
  set({
    session: next,
    spaces: EMPTY_SPACES,
    artifacts: {},
    expanded: [],
    selected: undefined,
    signingIn: false,
  });
  void loadSpaces();
};

/**
 * Read from `next` from now on. Called by the plugin when it starts; the
 * returned function stops following the source's session.
 */
export const configureSpacesSource = (next: SpacesSource): (() => void) => {
  unsubscribeSource?.();
  source = next;
  state = firstFrame();
  unsubscribeSource = next.subscribe(followSession);
  followSession();
  return () => {
    unsubscribeSource?.();
    unsubscribeSource = undefined;
  };
};

/** Forget everything: for tests. */
export const resetSpaces = (): void => {
  unsubscribeSource?.();
  unsubscribeSource = undefined;
  source = undefined;
  state = firstFrame();
  listeners.forEach(listener => listener());
};

/** A refusal for want of a session signs the browser out, so it asks to sign in rather than fail. */
const refused = (error: unknown): boolean => {
  if (error instanceof SignedOutError) {
    set({
      session: { signedIn: false },
      spaces: EMPTY_SPACES,
      artifacts: {},
      expanded: [],
      selected: undefined,
    });
    return true;
  }
  return false;
};

/** Read the spaces, unless they are read already or `force`. */
export const loadSpaces = async (force = false): Promise<Space[]> => {
  if (!state.session.signedIn) {
    return [];
  }
  if (
    !force &&
    (state.spaces.status === 'ready' || state.spaces.status === 'loading')
  ) {
    return state.spaces.data;
  }
  set({ spaces: { status: 'loading', data: state.spaces.data } });
  try {
    const spaces = await spacesSource().listSpaces();
    const sorted = [...spaces].sort((a, b) => a.name.localeCompare(b.name));
    set({
      spaces: { status: 'ready', data: sorted },
      // The list shows a space as soon as there is one to show.
      selected:
        state.selected && sorted.some(s => s.id === state.selected)
          ? state.selected
          : sorted[0]?.id,
    });
    return sorted;
  } catch (error) {
    if (!refused(error)) {
      set({
        spaces: {
          status: 'failed',
          data: state.spaces.data,
          error: message(error),
        },
      });
    }
    throw error;
  }
};

/** Read what a space holds, unless it is read already or `force`. */
export const loadArtifacts = async (
  spaceId: string,
  force = false,
): Promise<SpaceArtifact[]> => {
  const current = state.artifacts[spaceId];
  if (
    !force &&
    current &&
    (current.status === 'ready' || current.status === 'loading')
  ) {
    return current.data;
  }
  const put = (loaded: Loaded<SpaceArtifact[]>) =>
    set({ artifacts: { ...state.artifacts, [spaceId]: loaded } });
  put({ status: 'loading', data: current?.data ?? [] });
  try {
    const artifacts = await spacesSource().listArtifacts(spaceId);
    put({ status: 'ready', data: artifacts });
    return artifacts;
  } catch (error) {
    if (!refused(error)) {
      put({
        status: 'failed',
        data: current?.data ?? [],
        error: message(error),
      });
    }
    throw error;
  }
};

/** Read everything again: the spaces, and what the open ones hold. */
export const refreshSpaces = async (): Promise<void> => {
  await loadSpaces(true).catch(() => undefined);
  const open = new Set([
    ...state.expanded,
    ...(state.selected ? [state.selected] : []),
  ]);
  await Promise.all(
    [...open].map(id => loadArtifacts(id, true).catch(() => undefined)),
  );
};

export const setSpacesView = (view: SpacesView): void => {
  try {
    globalThis.localStorage?.setItem(VIEW_KEY, view);
  } catch {
    // A browser that keeps nothing keeps the view for this page.
  }
  set({ view });
  if (view === 'list' && state.selected) {
    void loadArtifacts(state.selected).catch(() => undefined);
  }
};

export const setSpacesSort = (sort: SpacesSort): void => set({ sort });
export const setSpacesFilter = (filter: string): void => set({ filter });

/** Open or close a space in the tree; its artifacts are read when it opens. */
export const toggleSpace = (
  spaceId: string,
  open = !state.expanded.includes(spaceId),
): void => {
  const expanded = state.expanded.filter(id => id !== spaceId);
  set({ expanded: open ? [...expanded, spaceId] : expanded });
  if (open) {
    void loadArtifacts(spaceId).catch(() => undefined);
  }
};

/** Show a space in the list. */
export const selectSpace = (spaceId: string): void => {
  set({ selected: spaceId });
  void loadArtifacts(spaceId).catch(() => undefined);
};

export const beginBrowsing = (): void => {
  set({ browsing: true });
  void loadSpaces().catch(() => undefined);
  if (state.selected) {
    void loadArtifacts(state.selected).catch(() => undefined);
  }
};
export const endBrowsing = (): void => set({ browsing: false });
export const beginSignIn = (): void => set({ signingIn: true });
export const endSignIn = (): void => set({ signingIn: false });
export const dismissNotice = (): void => set({ notice: undefined });

export const signOutOfSpaces = (): void => {
  spacesSource().signOut();
  followSession();
};

/** A space by id, among those read. */
export const spaceById = (spaceId: string): Space | undefined =>
  state.spaces.data.find(s => s.id === spaceId);

/** What the opener of an artifact is told about it. */
export const artifactRef = (artifact: SpaceArtifact): ArtifactRef => {
  const space = spaceById(artifact.spaceId);
  return {
    id: artifact.id,
    type: artifact.type,
    name: artifact.name,
    location: {
      id: artifact.spaceId,
      name: space?.name,
      handle: space?.handle,
    },
    source: spacesSource().id,
  };
};

/** The request an opener is handed: the reference and the content. */
export const openRequest = (artifact: SpaceArtifact): OpenArtifactRequest => ({
  ...artifactRef(artifact),
  content: spacesSource().content(artifact),
});

/**
 * Open an artifact with `open` (the platform's `openArtifact`, bound), and
 * keep what happened for the browser to say. Resolves either way: the
 * outcome is in the answer, and in the notice.
 */
export const openSpaceArtifact = async (
  artifact: SpaceArtifact,
  open: (request: OpenArtifactRequest) => Promise<{ plugin: string }>,
): Promise<{ ok: true; plugin: string } | { ok: false; error: string }> => {
  set({ opening: artifact.id, notice: undefined });
  try {
    const { plugin } = await open(openRequest(artifact));
    set({
      opening: undefined,
      notice: { tone: 'success', text: `${artifact.name} is open.` },
      browsing: false,
    });
    return { ok: true, plugin };
  } catch (error) {
    refused(error);
    const text = `${artifact.name} did not open: ${message(error)}`;
    set({ opening: undefined, notice: { tone: 'danger', text } });
    return { ok: false, error: text };
  }
};

/** Whether an artifact answers to what was typed: its name, its type or its description. */
export const matchesFilter = (
  artifact: SpaceArtifact,
  filter: string,
): boolean => {
  const words = filter.toLowerCase().split(/\s+/).filter(Boolean);
  if (words.length === 0) {
    return true;
  }
  const haystack =
    `${artifact.name} ${artifact.type} ${artifact.description ?? ''}`.toLowerCase();
  return words.every(word => haystack.includes(word));
};

/** The artifacts sorted for the list: by name, by type then name, or the latest change first. */
export const sortArtifacts = (
  artifacts: readonly SpaceArtifact[],
  sort: SpacesSort,
): SpaceArtifact[] =>
  [...artifacts].sort((a, b) => {
    if (sort === 'modified') {
      return (
        (b.modified ?? '').localeCompare(a.modified ?? '') ||
        a.name.localeCompare(b.name)
      );
    }
    if (sort === 'type') {
      return a.type.localeCompare(b.type) || a.name.localeCompare(b.name);
    }
    return a.name.localeCompare(b.name);
  });

/** The artifacts of a space, grouped by type for the tree, each group sorted by name. */
export const groupByType = (
  artifacts: readonly SpaceArtifact[],
): [string, SpaceArtifact[]][] => {
  const groups = new Map<string, SpaceArtifact[]>();
  for (const artifact of sortArtifacts(artifacts, 'name')) {
    groups.set(artifact.type, [...(groups.get(artifact.type) ?? []), artifact]);
  }
  return [...groups.entries()].sort(([a], [b]) =>
    typeLabel(a, true).localeCompare(typeLabel(b, true)),
  );
};

const TYPE_LABELS: Record<string, [string, string]> = {
  deck: ['Deck', 'Decks'],
  document: ['Document', 'Documents'],
  notebook: ['Notebook', 'Notebooks'],
  spreadsheet: ['Spreadsheet', 'Spreadsheets'],
  cell: ['Cell', 'Cells'],
  dataset: ['Dataset', 'Datasets'],
  lesson: ['Lesson', 'Lessons'],
  exercise: ['Exercise', 'Exercises'],
  assignment: ['Assignment', 'Assignments'],
  environment: ['Environment', 'Environments'],
};

/** What a person calls a type: `Deck`, or `Decks` for a group of them. */
export const typeLabel = (type: string, many = false): string => {
  const known = TYPE_LABELS[type];
  if (known) {
    return known[many ? 1 : 0];
  }
  const word = type ? type.charAt(0).toUpperCase() + type.slice(1) : 'Artifact';
  return many ? `${word}s` : word;
};

/** When an artifact changed, as a person says it: `just now`, `3 h ago`, `12 Dec`. */
export const formatModified = (
  iso: string | undefined,
  now: Date = new Date(),
): string => {
  if (!iso) {
    return '';
  }
  const when = new Date(iso);
  if (Number.isNaN(when.getTime())) {
    return '';
  }
  const seconds = Math.round((now.getTime() - when.getTime()) / 1000);
  if (seconds < 60) {
    return 'just now';
  }
  if (seconds < 3600) {
    return `${Math.floor(seconds / 60)} min ago`;
  }
  if (seconds < 86400) {
    return `${Math.floor(seconds / 3600)} h ago`;
  }
  if (seconds < 2 * 86400) {
    return 'yesterday';
  }
  const sameYear = when.getFullYear() === now.getFullYear();
  return when.toLocaleDateString('en-GB', {
    day: 'numeric',
    month: 'short',
    ...(sameYear ? {} : { year: 'numeric' }),
  });
};
