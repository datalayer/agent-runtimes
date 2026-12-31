/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * An example nobody can reach is not an example.
 *
 * The header menu, the home cards and the `EXAMPLES` loader map all read one
 * registry, so an entry missing from it is invisible everywhere at once — and
 * nothing else fails when it is. That is what these check.
 */

import { describe, expect, it } from 'vitest';

import { EXAMPLES, getExampleEntries } from '../example-selector';
import { EXAMPLE_GROUP_ORDER, getExampleGroup } from '../exampleGroups';

describe('the example registry', () => {
  it('lists every example exactly once', () => {
    const ids = getExampleEntries().map(entry => entry.id);
    expect(new Set(ids).size).toBe(ids.length);
  });

  it('gives the loader map an entry per example', () => {
    for (const entry of getExampleEntries()) {
      expect(EXAMPLES[entry.id], entry.id).toBeTypeOf('function');
    }
  });

  it('describes every example, since the home cards show it', () => {
    for (const entry of getExampleEntries()) {
      expect(entry.description, entry.id).toBeTruthy();
    }
  });
});

describe('the A2UI Jupyter output example', () => {
  const entry = () =>
    getExampleEntries().find(e => e.id === 'A2UiJupyterOutputExample');

  it('is registered', () => {
    expect(entry()).toBeDefined();
  });

  it('is titled for a reader rather than for the file system', () => {
    expect(entry()?.title).toBe('A2UI Jupyter Output');
  });

  it('is loadable', () => {
    expect(EXAMPLES.A2UiJupyterOutputExample).toBeTypeOf('function');
  });

  it('lands in the A2UI group, by the id the grouping reads', () => {
    // `getExampleGroup` in the shell keys off this prefix.
    expect(entry()?.id.startsWith('A2Ui')).toBe(true);
  });
});

describe('the Avatar group', () => {
  it('holds the avatar and its gallery, under their own names', () => {
    const ids = getExampleEntries().map(entry => entry.id);
    expect(ids).toContain('AvatarExample');
    expect(ids).toContain('AvatarGalleryExample');
    expect(ids.some(id => id.startsWith('ChatAssistant'))).toBe(false);
    expect(ids.some(id => id.startsWith('Assistant'))).toBe(false);
    expect(getExampleGroup('AvatarExample')).toBe('Avatar');
    expect(getExampleGroup('AvatarGalleryExample')).toBe('Avatar');
    expect(getExampleEntries().find(e => e.id === 'AvatarExample')?.title).toBe(
      'Avatar',
    );
  });

  it('comes right before MCP Apps', () => {
    const at = EXAMPLE_GROUP_ORDER.indexOf('Avatar');
    expect(at).toBeGreaterThan(-1);
    expect(EXAMPLE_GROUP_ORDER[at + 1]).toBe('MCP Apps');
    expect(getExampleGroup('ChatExample')).toBe('Chat');
  });
});

describe('the Personal Agent Protocol group', () => {
  it('contains the PAP examples beside the protocol groups', () => {
    const poppyIds = getExampleEntries()
      .map(entry => entry.id)
      .filter(id => id.startsWith('Poppy'));

    expect(poppyIds).toEqual([
      'PoppyCompanyDiscoveryExample',
      'PoppyAgentIdentityExample',
      'PoppyAuthorizationBoundaryExample',
      'PoppySessionJwtExample',
      'PoppySessionLifecycleExample',
      'PoppyGuidedJourneyExample',
      'PoppyUserWithACompanyExample',
      'PoppyTwoCompaniesExample',
      'PoppyAccountTokensExample',
      'PoppyMediatedSignInExample',
      'PoppyConversationStreamingExample',
      'PoppyConversationControlExample',
      'PoppyOperationsExample',
      'PoppySignInDisplayExample',
    ]);
    for (const id of poppyIds) {
      expect(getExampleGroup(id)).toBe('Personal Agent Protocol');
    }
    const a2a = EXAMPLE_GROUP_ORDER.indexOf('A2A');
    expect(EXAMPLE_GROUP_ORDER[a2a + 1]).toBe('Personal Agent Protocol');
  });
});

describe('the MCP Apps group', () => {
  it('holds the host and a chat per example server, after UCP', () => {
    const entries = getExampleEntries().filter(entry =>
      entry.id.startsWith('McpApps'),
    );
    expect(entries.map(entry => entry.id)).toEqual([
      'McpAppsHostExample',
      'McpAppsBasicExample',
      'McpAppsQrExample',
      'McpAppsSystemMonitorExample',
      'McpAppsMapExample',
      'McpAppsBudgetExample',
    ]);
    for (const entry of entries) {
      expect(getExampleGroup(entry.id), entry.id).toBe('MCP Apps');
      expect(EXAMPLES[entry.id], entry.id).toBeTypeOf('function');
      expect(entry.tags, entry.id).toContain('mcp');
    }
    const at = EXAMPLE_GROUP_ORDER.indexOf('MCP Apps');
    expect(EXAMPLE_GROUP_ORDER[at - 1]).toBe('Avatar');
    expect(EXAMPLE_GROUP_ORDER[at + 1]).toBe('A2UI');
  });

  it('says MCP and QR in capitals', () => {
    const titles = Object.fromEntries(
      getExampleEntries().map(entry => [entry.id, entry.title]),
    );
    expect(titles.McpAppsHostExample).toBe('MCP Apps Host');
    expect(titles.McpAppsQrExample).toBe('MCP Apps QR');
    expect(titles.McpAppsSystemMonitorExample).toBe('MCP Apps System Monitor');
  });
});

describe('the examples merged from the second examples folder, and the Agent one', () => {
  it('are registered once, each in its group', () => {
    const ids = getExampleEntries().map(entry => entry.id);
    for (const [id, group] of [
      ['AgentUiExample', 'Agent'],
      ['DatalayerNotebookExample', 'Notebook'],
      ['NotebookMutationsKernel', 'Notebook'],
      ['NotebookMutationsServiceManager', 'Notebook'],
      ['ReactRouterExample', 'Navigation'],
      ['NativeNavigationExample', 'Navigation'],
    ] as const) {
      expect(
        ids.filter(each => each === id),
        id,
      ).toHaveLength(1);
      expect(getExampleGroup(id), id).toBe(group);
      expect(EXAMPLE_GROUP_ORDER, id).toContain(group);
    }
  });
});
