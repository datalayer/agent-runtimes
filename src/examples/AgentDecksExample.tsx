/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A deck beside the chat, written by an agent.
 *
 * What this shows is a *plugin* joining an Agent: `@datalayer/decks` is a
 * Reactor plugin with a Python half of its own, and here it is mounted into
 * an agent workspace — its list in the sidebar, its view as an editor beside
 * the conversation, its commands in the palette and in a menu on the
 * composer, and its tools in the agent's hands. `deck-writer` writes a deck
 * as data, saves it, opens it, and steps through it while you talk.
 *
 * Everything runs in the browser: the agent on the Vercel AI harness, the
 * decks in the page's catalog. Point the plugin at a `datalayer-decks`
 * server (`backendUrl`) and the same decks are saved there.
 *
 * The sidebar is the plugins panel — switch the decks plugin off and the
 * Deck view, the menu and the tools all leave together — with the plugin
 * graph a click away, as in the reactor's music example.
 */

import React from 'react';
import { Box } from '@datalayer/primer-addons';
import { ThemedProvider } from './utils/themedProvider';
import { registerDeckComponents, registerDecks } from '@datalayer/decks';
import { exampleDeckComponents, exampleDecks } from '@datalayer/decks/examples';
import { AgentEmbed } from '../agents';
import { DeckViewPlugin, AgentDecksPlugin } from '../agents/plugins/decks';
import { GraphViewPlugin } from '../agents/plugins/graph';

// The package's example decks, so the catalog has something to open and the
// agent's suggestions point at decks that exist. Once, at module load.
registerDecks(exampleDecks);
// And the components their slides name (AgentsHero, LiveAppearance…).
registerDeckComponents(exampleDeckComponents);

// Module-level, so the embed builds its reactor once rather than on every
// render of this component.
const DECK_PLUGINS = [AgentDecksPlugin, DeckViewPlugin, GraphViewPlugin];

const AgentDecksExample: React.FC = () => (
  <ThemedProvider>
    <Box height="100%" minHeight={0}>
      <AgentEmbed
        target="browser"
        agentId="deck-writer"
        /* The deck open beside the chat from the first frame. */
        defaultEditor="deck"
        /* The header carries the editor choice — deck, notebook, document, or
           the conversation alone. */
        showHeader
        editorSelector
        commandPalette
        /* The plugins panel in the sidebar, and the plugin graph behind its
           button (GraphViewPlugin, among the plugins below). */
        pluginsPanel
        agentSummary={false}
        plugins={DECK_PLUGINS}
      />
    </Box>
  </ThemedProvider>
);

export default AgentDecksExample;
