/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * How an agent is laid out, as the Canvas sees it: a page
 * composed for a `chat` layout — the conversation alone — is not drawn, which
 * agent-runtimes says in a sentence (`surfaceUnshown`), and the fix is one
 * edit of the spec, to `page` or `split`, chosen on the Canvas's Configuration
 * (`AgentLayoutChooser`). A refusal that says that sentence, wherever it is
 * read (Save, Deploy, a runtime that cannot start), is explained in plain words
 * with the way to the chooser (`layoutFixOf`).
 *
 * @module agents/composer/agentLayout
 */

import { surfaceUnshown } from '../plugins/app-page/agentPageModel';
import type { AgentLayout } from '../../types/agentspecs';
import { DEFAULT_LAYOUTS } from '../agents/agentspec';
import type { AgentDraft } from './draft';

/** Why the page composed for the agent is not shown, or `null` when it is. */
export const layoutUnshown = (definition: AgentDraft): string | null =>
  definition.spec ? surfaceUnshown(definition.spec) : null;

/** The definition laid out another way; the rest of its spec untouched. */
export function withLayout<D extends AgentDraft>(
  definition: D,
  layout: AgentLayout,
): D {
  if (!definition.spec) {
    return definition;
  }
  return {
    ...definition,
    spec: {
      ...definition.spec,
      interface: { ...definition.spec.interface, layout },
    },
  };
}

/** The id of the layout chooser on the Canvas: where a fix button leads. */
export const AGENT_LAYOUT_ID = 'app-layout';

/** The three layouts, in the order the chooser shows them, in a Maker's words. */
export const LAYOUT_CHOICES: ReadonlyArray<{
  layout: AgentLayout;
  label: string;
  shows: string;
}> = [
  {
    layout: 'chat',
    label: 'Chat',
    shows: 'The conversation alone. A page composed here is not shown.',
  },
  {
    layout: 'page',
    label: 'Page',
    shows:
      'The page you compose fills the screen, the conversation opens over it.',
  },
  {
    layout: 'split',
    label: 'Split',
    shows: 'The conversation and the page you compose, side by side.',
  },
];

/** The layout it is drawn with: the one its spec says, else its kind's. */
export function layoutOf(definition: AgentDraft): AgentLayout {
  const spec = definition.spec;
  if (!spec) {
    return 'page';
  }
  return spec.interface.layout ?? DEFAULT_LAYOUTS[spec.kind];
}

/** Whether `layout` is the one its kind starts with. */
export const isKindDefault = (
  definition: AgentDraft,
  layout: AgentLayout,
): boolean =>
  Boolean(definition.spec) && DEFAULT_LAYOUTS[definition.spec!.kind] === layout;

/** The blocks its page shows, in words, containers left out: what a layout's picture draws. */
export function pageBlocks(definition: AgentDraft): string[] {
  const components = definition.spec?.interface.surface?.components ?? [];
  const containers = new Set([
    'Column',
    'Row',
    'List',
    'Card',
    'Tabs',
    'Modal',
  ]);
  return components
    .filter(component => !containers.has(String(component.component)))
    .map(component =>
      String(
        (component as { label?: unknown }).label ||
          String(component.component).replace(/([a-z])([A-Z])/g, '$1 $2'),
      ),
    );
}

/**
 * A sentence that says a page is composed under a `chat` layout (agentspecs',
 * agent-runtimes' and ai-agents' words), explained, with what fixes it; `null`
 * for any other sentence.
 */
export function layoutFixOf(sentence: string): {
  title: string;
  explain: string;
  fix: string;
} | null {
  if (!/layout is chat/i.test(sentence)) {
    return null;
  }
  return {
    title: 'Its page is hidden by its layout',
    explain:
      'You composed blocks for its page on the Canvas, but its layout is Chat, which shows the conversation alone: nobody would see them. Choose Page or Split to show them, or remove the blocks to keep the conversation alone.',
    fix: 'Choose a layout',
  };
}
