/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The person's Datalayer Spaces on the page: the five frontend tools on the
 * Datalayer source (Spacer's routes mocked here), an artifact opened in the
 * plugin of the page that opens its type or else in a tab of the Spaces
 * panel, the tabs of that panel, and the save of what a tab holds.
 */

import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import {
  ArtifactOpeners,
  buildReactorFromPlugins,
  contribution,
  definePlugin,
  type OpenArtifactRequest,
} from '@datalayer/reactor';

const state = vi.hoisted(() => ({
  token: 'token-1' as string | undefined,
  spacerUrl: 'https://spacer.example' as string | undefined,
  calls: [] as Array<{
    path: string;
    method: string;
    body?: unknown;
    headers?: Record<string, string>;
  }>,
  answers: {} as Record<string, unknown>,
  failures: {} as Record<string, Error>,
  revealed: [] as string[],
  live: {} as Record<string, unknown>,
  listeners: new Set<() => void>(),
  logouts: 0,
}));

vi.mock('@datalayer/core/lib/state', () => ({
  iamStore: {
    getState: () => ({
      token: state.token,
      user: state.token ? { handle: 'eric' } : undefined,
      iamUrl: 'https://iam.example',
      logout: () => {
        state.logouts += 1;
        state.token = undefined;
        state.listeners.forEach(listener => listener());
      },
      login: async () => undefined,
    }),
    subscribe: (listener: () => void) => {
      state.listeners.add(listener);
      return () => state.listeners.delete(listener);
    },
  },
  coreStore: {
    getState: () => ({ configuration: { spacerUrl: state.spacerUrl } }),
  },
}));

// Spacer, by route: what each answers, or how it fails.
vi.mock('@datalayer/core/lib/api/spacer', () => ({
  spacerSegment: (value: string) => encodeURIComponent(value),
  spacerRequest: async (
    _options: unknown,
    path: string,
    init?: {
      method?: string;
      body?: unknown;
      headers?: Record<string, string>;
    },
  ) => {
    const method = init?.method ?? 'GET';
    state.calls.push({
      path,
      method,
      body: init?.body,
      ...(init?.headers ? { headers: init.headers } : {}),
    });
    const failure = state.failures[`${method} ${path}`];
    if (failure) {
      throw failure;
    }
    return state.answers[`${method} ${path}`] ?? { success: true };
  },
}));

vi.mock('@datalayer/core/lib/views/iam', () => ({
  SignInSimple: () => <div data-testid="sign-in-form" />,
}));

vi.mock('../shell/sidePanelReveal', () => ({
  revealPanelFor: (name: string) => state.revealed.push(name),
}));

// The notebooks drawn on the page, by the id each is drawn under.
vi.mock('../../chat/notebook/liveNotebookModel', () => ({
  liveNotebookModel: (id: string) => state.live[id] ?? null,
}));

// The editors are heavy: a tab draws what it holds instead.
vi.mock('../plugins/spaces/SpaceItemView', () => ({
  default: ({ item }: { item: { uid: string; type: string } }) => (
    <div data-testid="item-view" data-uid={item.uid} data-type={item.type} />
  ),
}));

const { spacesTools, SPACES_WORDS, SPACES_TOOL_NAMES } =
  await import('../plugins/spaces/tools');
const {
  openSpaceItemsOf,
  openSpaceItemOf,
  resetSpaceItems,
  spaceItemViewId,
  updateSpaceItemContent,
} = await import('../plugins/spaces/openItems');
const { default: SpacesPanel } = await import('../plugins/spaces/SpacesPanel');
const { spacesCallLine } = await import('../plugins/spaces');
const { configureSpacesSource, resetSpaces } =
  await import('../plugins/spaces/store');
const { datalayerSpaces } = await import('../plugins/spaces/datalayer');
const { attachSpacesPlatform, resetSpacesPlatforms } =
  await import('../plugins/spaces/opening');

const DOCUMENT_STATE = { root: { type: 'root', children: [] } };
const NOTEBOOK = {
  cells: [{ cell_type: 'code', source: 'print(1)', outputs: [], metadata: {} }],
  metadata: {},
  nbformat: 4,
  nbformat_minor: 5,
};
const DECK = 'title: Review\nslides:\n  - kind: title\n    title: Review\n';

const record = (uid: string, type: string, name: string, model?: unknown) => ({
  uid,
  type_s: type,
  name_t: name,
  description_t: `${name} described`,
  space_uid: 'space-1',
  ...(model === undefined
    ? {}
    : { model_s: typeof model === 'string' ? model : JSON.stringify(model) }),
});

function spacer() {
  state.calls = [];
  state.failures = {};
  state.answers = {
    'GET /spaces/users/me': {
      success: true,
      spaces: [
        {
          uid: 'space-1',
          name_t: 'Research',
          handle_s: 'research',
          variant_s: 'default',
          description_t: 'Papers',
        },
        {
          uid: 'space-2',
          name_t: 'Ops',
          handle_s: 'ops',
          variant_s: 'default',
        },
      ],
    },
    'GET /spaces/space-1/items': {
      success: true,
      items: [
        record('doc-1', 'document', 'Report'),
        record('nb-1', 'notebook', 'Analysis'),
        record('deck-1', 'deck', 'Pitch'),
        record('cell-1', 'cell', 'A cell'),
      ],
    },
    'GET /lexicals/doc-1': {
      success: true,
      document: record('doc-1', 'document', 'Report', DOCUMENT_STATE),
    },
    'GET /notebooks/nb-1': {
      success: true,
      notebook: record('nb-1', 'notebook', 'Analysis', NOTEBOOK),
    },
    'GET /decks/deck-1': {
      success: true,
      deck: record('deck-1', 'deck', 'Pitch', DECK),
    },
  };
}

const withTabs = spacesTools({ tabs: true });
const withoutTabs = spacesTools({ tabs: false });
const call = (
  name: string,
  args: Record<string, unknown> = {},
  conversation = 'c1',
  tools = withTabs,
) => tools.find(tool => tool.name === name)!.handler!(args, { conversation });

/** A page with a plugin that opens decks, as Decks does. */
async function decksPage() {
  const opened: OpenArtifactRequest[] = [];
  const reactor = buildReactorFromPlugins([
    definePlugin({
      name: 'decks-test',
      contributes: [
        contribution(
          ArtifactOpeners,
          {
            types: ['deck'],
            label: 'Open in Decks',
            open: async (request: OpenArtifactRequest) => {
              opened.push(request);
            },
          },
          { id: 'decks' },
        ),
      ],
    }),
  ]);
  reactor.start();
  await reactor.whenReady();
  return { reactor, opened };
}

beforeEach(async () => {
  state.token = 'token-1';
  state.spacerUrl = 'https://spacer.example';
  state.revealed = [];
  state.live = {};
  state.logouts = 0;
  spacer();
  resetSpaceItems();
  resetSpacesPlatforms();
  configureSpacesSource(datalayerSpaces);
  // The browser reads the spaces as somebody signed in is found: not a call of a tool.
  await new Promise(resolve => setTimeout(resolve, 0));
  state.calls = [];
});

afterEach(() => {
  cleanup();
  resetSpaces();
});

describe('the Spaces tools', () => {
  it('are the five tools, each described in words of its own', () => {
    expect(withTabs.map(tool => tool.name)).toEqual([...SPACES_TOOL_NAMES]);
    expect(SPACES_TOOL_NAMES).toEqual([
      'spacesList',
      'spacesListItems',
      'spacesListItemsOfType',
      'spacesOpenItem',
      'spacesSaveItem',
    ]);
    for (const tool of withTabs) {
      expect(tool.description.length, tool.name).toBeGreaterThan(80);
      expect(tool.description, tool.name).not.toMatch(/\bitems?\b/);
    }
  });

  it('list the spaces through Spacer, with the page’s sign-in', async () => {
    const answer = (await call('spacesList')) as Record<string, unknown>;
    expect(state.calls).toEqual([
      { path: '/spaces/users/me', method: 'GET', body: undefined },
    ]);
    expect(answer.total).toBe(2);
    expect(answer.spaces).toEqual([
      {
        uid: 'space-1',
        name: 'Research',
        handle: 'research',
        variant: 'default',
        description: 'Papers',
      },
      {
        uid: 'space-2',
        name: 'Ops',
        handle: 'ops',
        variant: 'default',
        description: '',
      },
    ]);
  });

  it('list every artifact of a space, saying which this page opens', async () => {
    const all = (await call('spacesListItems', { spaceUid: 'space-1' })) as {
      items: Array<{ uid: string; type: string; openable: boolean }>;
    };
    expect(all.items.map(each => [each.uid, each.type, each.openable])).toEqual(
      [
        ['doc-1', 'document', true],
        ['nb-1', 'notebook', true],
        ['deck-1', 'deck', false],
        ['cell-1', 'cell', false],
      ],
    );
    // Without the panel, nothing on a bare page opens a document; with
    // Decks on the page, a deck opens.
    attachSpacesPlatform((await decksPage()).reactor);
    const bare = (await call(
      'spacesListItems',
      { spaceUid: 'space-1' },
      'c1',
      withoutTabs,
    )) as {
      items: Array<{ uid: string; openable: boolean }>;
    };
    expect(bare.items.map(each => [each.uid, each.openable])).toEqual([
      ['doc-1', false],
      ['nb-1', false],
      ['deck-1', true],
      ['cell-1', false],
    ]);
    const decks = (await call('spacesListItemsOfType', {
      spaceUid: 'space-1',
      type: 'deck',
    })) as { items: Array<{ uid: string }>; type: string };
    expect(decks.type).toBe('deck');
    expect(decks.items).toEqual([
      {
        uid: 'deck-1',
        type: 'deck',
        name: 'Pitch',
        description: 'Pitch described',
        openable: true,
      },
    ]);
  });

  it('answer in a sentence, never throwing, when signed out or refused', async () => {
    state.token = undefined;
    for (const name of SPACES_TOOL_NAMES) {
      const args =
        name === 'spacesSaveItem'
          ? {}
          : { spaceUid: 'space-1', uid: 'doc-1', type: 'document' };
      const answer = await call(name, args);
      if (name === 'spacesSaveItem') {
        expect(answer).toBe(SPACES_WORDS.nothingOpen);
      } else {
        expect(answer, name).toBe(SPACES_WORDS.signedOut);
      }
    }
    expect(state.calls).toEqual([]);
    state.token = 'token-1';
    state.spacerUrl = '';
    expect(await call('spacesList')).toBe(SPACES_WORDS.noSpacer);
    state.spacerUrl = 'https://spacer.example';
    state.failures['GET /spaces/users/me'] = new Error(
      '503 Service Unavailable',
    );
    expect(await call('spacesList')).toBe(
      SPACES_WORDS.refused('list your spaces', '503 Service Unavailable'),
    );
    expect(await call('spacesListItems', {})).toBe(SPACES_WORDS.noSpace);
    expect(
      await call('spacesListItemsOfType', {
        spaceUid: 'space-1',
        type: 'cell',
      }),
    ).toBe(SPACES_WORDS.noType('cell'));
    expect(await call('spacesOpenItem', { type: 'document' })).toBe(
      SPACES_WORDS.noItem,
    );
    // Nothing on this page opens a deck, and it has no panel for one.
    expect(await call('spacesOpenItem', { uid: 'deck-1', type: 'deck' })).toBe(
      'No application here opens decks.',
    );
    expect(await call('spacesSaveItem', { uid: 'doc-9' })).toBe(
      SPACES_WORDS.notOpen('doc-9'),
    );
  });
});

describe('an artifact opened in the plugin that opens its type', () => {
  it('is handed to it with its content, and saved back to its space', async () => {
    const { reactor, opened } = await decksPage();
    attachSpacesPlatform(reactor);
    const answer = await call('spacesOpenItem', {
      uid: 'deck-1',
      type: 'deck',
    });
    expect(answer).toEqual({
      uid: 'deck-1',
      type: 'deck',
      name: 'Pitch',
      spaceUid: 'space-1',
      opened: true,
      openedIn: 'Decks',
    });
    // Not in a tab of the panel.
    expect(openSpaceItemsOf('c1').items).toEqual([]);
    expect(state.revealed).toEqual([]);
    const [request] = opened;
    expect(request).toMatchObject({
      id: 'deck-1',
      type: 'deck',
      name: 'Pitch',
      location: { id: 'space-1' },
      source: 'datalayer',
    });
    expect(await request.content.read()).toMatchObject({ title: 'Review' });
    await request.content.write!({ title: 'Edited' });
    // Sent as YAML, as Spacer keeps a deck.
    expect(state.calls.at(-1)).toEqual({
      path: '/decks/deck-1/model',
      method: 'PUT',
      body: 'title: Edited\n',
      headers: { 'Content-Type': 'application/yaml' },
    });
  });
});

describe('an artifact opened in a tab', () => {
  it('is loaded from its space and opened in the conversation, its panel revealed', async () => {
    const answer = await call('spacesOpenItem', {
      uid: 'doc-1',
      type: 'document',
    });
    expect(answer).toEqual({
      uid: 'doc-1',
      type: 'document',
      name: 'Report',
      spaceUid: 'space-1',
      opened: true,
      openedIn: 'a tab of the Spaces panel',
    });
    expect(state.calls.map(each => each.path)).toEqual(['/lexicals/doc-1']);
    expect(state.revealed).toEqual(['spacesOpenItem']);
    const held = openSpaceItemsOf('c1');
    expect(held.selected).toBe('doc-1');
    expect(held.items[0].content).toBe(JSON.stringify(DOCUMENT_STATE));
    // Another conversation has none of it.
    expect(openSpaceItemsOf('c2').items).toEqual([]);

    await call('spacesOpenItem', { uid: 'nb-1', type: 'notebook' });
    expect(openSpaceItemsOf('c1').items.map(each => each.uid)).toEqual([
      'doc-1',
      'nb-1',
    ]);
    expect(openSpaceItemOf('nb-1', 'c1')?.content).toEqual(NOTEBOOK);
    expect(openSpaceItemsOf('c1').selected).toBe('nb-1');

    // Opened again, it is loaded again, in the tab where it was.
    const before = openSpaceItemOf('doc-1', 'c1')!.loaded;
    await call('spacesOpenItem', { uid: 'doc-1', type: 'document' });
    expect(openSpaceItemsOf('c1').items.map(each => each.uid)).toEqual([
      'doc-1',
      'nb-1',
    ]);
    expect(openSpaceItemOf('doc-1', 'c1')!.loaded).toBeGreaterThan(before);
  });

  it('is browsed in the panel’s tree and shown in a tab of it, which closes', async () => {
    render(<SpacesPanel conversation="c1" />);
    fireEvent.click(
      await screen.findByRole('treeitem', { name: /^Research, private space/ }),
    );
    // The document and the notebook open here; the deck and the cell say why not.
    const analysis = await screen.findByRole('treeitem', {
      name: /^Analysis, Notebook.*Open in a tab/,
    });
    // The decks are folded away, the types this page opens first.
    expect(screen.getByText('Decks')).toBeTruthy();
    expect(screen.queryByText('Pitch')).toBeNull();
    fireEvent.click(analysis);
    await waitFor(() =>
      expect(screen.getByTestId('item-view').getAttribute('data-uid')).toBe(
        'nb-1',
      ),
    );
    expect(
      screen
        .getByRole('tab', { name: /Analysis/ })
        .getAttribute('aria-selected'),
    ).toBe('true');
    // The agent opens another: its tab is shown.
    await act(async () => {
      await call('spacesOpenItem', { uid: 'doc-1', type: 'document' });
    });
    expect(screen.getByTestId('item-view').getAttribute('data-type')).toBe(
      'document',
    );
    expect(screen.getAllByRole('tab').map(tab => tab.textContent)).toEqual([
      'Spaces',
      'Analysis',
      'Report',
    ]);
    fireEvent.click(screen.getByRole('button', { name: 'Close Report' }));
    expect(screen.getByTestId('item-view').getAttribute('data-uid')).toBe(
      'nb-1',
    );
    fireEvent.click(screen.getByRole('tab', { name: /Spaces/ }));
    expect(screen.queryByTestId('item-view')).toBeNull();
    expect(
      await screen.findByRole('treeitem', { name: /^Research, private space/ }),
    ).toBeTruthy();
  });

  it('are tabs a keyboard moves through, each controlling the panel it labels', async () => {
    await call('spacesOpenItem', { uid: 'nb-1', type: 'notebook' });
    await call('spacesOpenItem', { uid: 'doc-1', type: 'document' });
    render(<SpacesPanel conversation="c1" />);
    const tabs = () => screen.getAllByRole('tab');
    const panel = screen.getByRole('tabpanel');
    const shown = () =>
      tabs().find(tab => tab.getAttribute('aria-selected') === 'true')!;
    expect(shown().textContent).toBe('Report');
    expect(tabs().map(tab => tab.tabIndex)).toEqual([-1, -1, 0]);
    for (const tab of tabs()) {
      expect(tab.getAttribute('aria-controls')).toBe(panel.id);
    }
    expect(panel.getAttribute('aria-labelledby')).toBe(shown().id);
    fireEvent.keyDown(shown(), { key: 'ArrowRight' });
    expect(shown().textContent).toBe('Spaces');
    expect(document.activeElement).toBe(shown());
    expect(screen.queryByTestId('item-view')).toBeNull();
    fireEvent.keyDown(shown(), { key: 'ArrowRight' });
    expect(shown().textContent).toBe('Analysis');
    fireEvent.keyDown(shown(), { key: 'ArrowLeft' });
    expect(shown().textContent).toBe('Spaces');
    fireEvent.keyDown(shown(), { key: 'End' });
    expect(shown().textContent).toBe('Report');
    fireEvent.keyDown(shown(), { key: 'Home' });
    expect(shown().textContent).toBe('Spaces');
    expect(tabs().map(tab => tab.tabIndex)).toEqual([0, -1, -1]);
  });

  it('offers to sign in, in the panel, when the person is signed out', async () => {
    state.token = undefined;
    resetSpaces();
    configureSpacesSource(datalayerSpaces);
    render(<SpacesPanel conversation="c1" />);
    expect(
      await screen.findByText(/Sign in to Datalayer to browse your spaces/),
    ).toBeTruthy();
    expect(state.calls).toEqual([]);
  });

  it('signs the page out when Spacer says the session ended', async () => {
    const { RunResponseError } =
      await import('@datalayer/core/lib/api/DatalayerApi');
    state.failures['GET /spaces/users/me'] = new RunResponseError(
      { status: 401 } as Response,
      'Unauthorized',
    );
    expect(await call('spacesList')).toMatch(/sign in again/);
    expect(state.logouts).toBe(1);
  });
});

describe('saving an artifact open in a tab', () => {
  it('writes a document as its tab holds it, as JSON text', async () => {
    await call('spacesOpenItem', { uid: 'doc-1', type: 'document' });
    const edited = {
      root: { type: 'root', children: [{ type: 'paragraph' }] },
    };
    updateSpaceItemContent(
      'doc-1',
      JSON.stringify(edited),
      'c1',
      openSpaceItemOf('doc-1', 'c1')!.loaded,
    );
    const answer = await call('spacesSaveItem', {});
    expect(answer).toEqual({
      uid: 'doc-1',
      type: 'document',
      name: 'Report',
      saved: true,
    });
    expect(state.calls.at(-1)).toEqual({
      path: '/lexicals/doc-1/model',
      method: 'PUT',
      body: { model: JSON.stringify(edited) },
    });
  });

  it('writes a notebook drawn in its tab as it stands at the save, not as it last said', async () => {
    await call('spacesOpenItem', { uid: 'nb-1', type: 'notebook' });
    const said = { ...NOTEBOOK, cells: [] };
    updateSpaceItemContent(
      'nb-1',
      said,
      'c1',
      openSpaceItemOf('nb-1', 'c1')!.loaded,
    );
    await call('spacesSaveItem', { uid: 'nb-1' });
    expect(state.calls.at(-1)).toEqual({
      path: '/notebooks/nb-1/model',
      method: 'PUT',
      body: { nbformat: said },
    });
    const live = {
      ...NOTEBOOK,
      cells: [
        { cell_type: 'code', source: 'print(2)', outputs: [], metadata: {} },
      ],
    };
    state.live[spaceItemViewId('nb-1', 'c1')] = live;
    await call('spacesSaveItem', {});
    expect(state.calls.at(-1)?.body).toEqual({ nbformat: live });
    expect(openSpaceItemOf('nb-1', 'c1')!.current).toEqual(live);
  });

  it('is not overwritten by the view of a load it replaced', async () => {
    await call('spacesOpenItem', { uid: 'nb-1', type: 'notebook' });
    const first = openSpaceItemOf('nb-1', 'c1')!.loaded;
    await call('spacesOpenItem', { uid: 'nb-1', type: 'notebook' });
    const second = openSpaceItemOf('nb-1', 'c1')!;
    expect(second.loaded).not.toBe(first);
    updateSpaceItemContent('nb-1', { ...NOTEBOOK, cells: [] }, 'c1', first);
    expect(openSpaceItemOf('nb-1', 'c1')!.current).toEqual(NOTEBOOK);
    const edited = { ...NOTEBOOK, metadata: { edited: true } };
    updateSpaceItemContent('nb-1', edited, 'c1', second.loaded);
    expect(openSpaceItemOf('nb-1', 'c1')!.current).toEqual(edited);
  });

  it('says so in a sentence when Spacer refuses', async () => {
    await call('spacesOpenItem', { uid: 'nb-1', type: 'notebook' });
    state.failures['PUT /notebooks/nb-1/model'] = new Error('Not authorized');
    expect(await call('spacesSaveItem', {})).toBe(
      SPACES_WORDS.refused('save this artifact', 'Not authorized'),
    );
  });

  it('is saved from its tab', async () => {
    await call('spacesOpenItem', { uid: 'doc-1', type: 'document' });
    render(<SpacesPanel conversation="c1" />);
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByText(SPACES_WORDS.saved('Report'))).toBeTruthy();
    expect(state.calls.at(-1)).toEqual({
      path: '/lexicals/doc-1/model',
      method: 'PUT',
      body: { model: JSON.stringify(DOCUMENT_STATE) },
    });
  });
});

describe('a call, in a line', () => {
  it('says what it did', () => {
    expect(spacesCallLine('spacesList', { total: 2 })).toBe('Listed 2 spaces');
    expect(spacesCallLine('spacesListItems', { total: 1 })).toBe(
      'Listed 1 artifact',
    );
    expect(
      spacesCallLine('spacesListItemsOfType', { total: 3, type: 'notebook' }),
    ).toBe('Listed 3 notebooks');
    expect(spacesCallLine('spacesOpenItem', { name: 'Report' })).toBe(
      'Opened Report',
    );
    expect(spacesCallLine('spacesSaveItem', { name: 'Report' })).toBe(
      'Saved Report',
    );
  });
});
