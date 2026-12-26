/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The UI plugins an agent is drawn with (R8), one mapping
 * in two languages: `uiFor` and agentspecs' `ui_for` are held to the same
 * cases, the fixture `agent_runtimes/tests/fixtures/app_ui.json`, which the
 * Python test (`agent_runtimes/tests/test_app_ui.py`) reads too. A new blank
 * agent starts with its kind's, and each agent of the catalogue
 * lists what `uiOf` says of its spec.
 */

import { readFileSync } from 'fs';
import { join } from 'path';
import { describe, expect, it } from 'vitest';
import {
  AGENT_KINDS,
  emptyAgentspec,
  uiFor,
  uiOf,
  uiProblems,
} from '../agents/agentspec';
import { AGENT_CATALOGUE } from '../../specs/agentCatalogue';
import { AGENT_SOURCES } from '../../specs/agentSources';
import { parseAgentspec } from '../agents/agentspec';
import { UI_CATALOGUE } from '../../specs/ui';
import { getFrontendToolSpec } from '../../specs/frontendTools';
import type { AgentKind, AgentLayout, UiChoice } from '../../types/agentspecs';

interface UiCase {
  name: string;
  kind: AgentKind;
  layout?: AgentLayout;
  outputs: string[];
  signs_in: boolean;
  own_components: boolean;
  ui: UiChoice[];
}

const CASES = (
  JSON.parse(
    readFileSync(
      join(__dirname, '../../../agent_runtimes/tests/fixtures/app_ui.json'),
      'utf8',
    ),
  ) as { cases: UiCase[] }
).cases;

describe('the UI plugins an agent is drawn with (R8)', () => {
  it.each(CASES.map(c => [c.name, c] as const))('%s', (_name, c) => {
    expect(
      uiFor(c.kind, {
        layout: c.layout,
        outputs: c.outputs,
        signsIn: c.signs_in,
        ownComponents: c.own_components,
      }),
    ).toEqual(c.ui);
  });

  it.each(AGENT_KINDS)('a blank %s starts with its kind’s', kind => {
    const app = emptyAgentspec(kind);
    expect(app.ui).toEqual(uiFor(kind));
    expect(uiProblems(app)).toEqual([]);
  });

  // The agents that say their kind: drawn with what their kind is drawn with.
  it.each(
    Object.keys(AGENT_CATALOGUE).filter(id => 'kind' in AGENT_SOURCES[id]),
  )('%s lists what its spec says it is drawn with', id => {
    // A header UI is the agent's own addition (its agent's title
    // bar), beside what its kind is drawn with; so is a page UI, which
    // hands its agent the frontend tool set of its own id (a deck, a sheet),
    // and the Composer's button, which a demo adds to show how it is built.
    // As its file says it: the catalogue's is resolved over what it extends.
    const own = parseAgentspec(AGENT_SOURCES[id]).app;
    expect(
      own.ui.filter(
        choice =>
          !UI_CATALOGUE[choice.plugin]?.header &&
          !getFrontendToolSpec(choice.plugin) &&
          // The notebook in the page is a page UI too: it binds the notebook tool sets to its tab.
          choice.plugin !== 'page-notebook' &&
          choice.plugin !== 'composer-portal' &&
          // The company and the open invoices button of an accounting agent's title bar.
          choice.plugin !== 'odoo-context' &&
          choice.plugin !== 'open-invoices',
      ),
    ).toEqual(uiOf(own));
  });
});
