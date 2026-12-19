/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The element's module: it defines `<datalayer-agent>` and nothing
 * else. Built on its own by `npm run build:embed` (`vite.embed.config.ts`)
 * into `dist-embed/datalayer-agent-main.js`, with the chunks it imports under
 * `dist-embed/chunks/` and the stylesheet the element links into its shadow
 * root (`dist-embed/datalayer-agent.css`); served from a Datalayer origin at
 * `/embed/`.
 *
 * A host does not load it: it loads `datalayer-agent.js`, the classic script
 * beside it (Reactor's embed loader, `@datalayer/reactor/embed`, written by
 * `vite.embed.config.ts`), which imports this. A module has no
 * `document.currentScript`, so where that script is — the default origin, and
 * the stylesheet beside it — is told from this module's own address.
 *
 * @module agents/embed/datalayer-agent
 */

import { defineDatalayerAgentElement } from './element';

/** The script a host writes, beside this module. */
const SCRIPT_FILE = 'datalayer-agent.js';

defineDatalayerAgentElement({
  scriptUrl: new URL(SCRIPT_FILE, import.meta.url).href,
});
