/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The agents that present themselves: each one's name, emoji, description,
 * one-line tagline and presentation (a Markdown document), by its id —
 * without the catalogue of every agent, for a page that only names them.
 *
 * This file is AUTO-GENERATED from YAML specifications.
 * DO NOT EDIT MANUALLY - run 'make specs' to regenerate.
 *
 * @module specs/agentPresentations
 */

/** How an agent presents itself. */
export type AgentPresentation = {
  /** Its id in the catalogue. */
  id: string;
  version: string;
  name: string;
  emoji: string;
  description: string;
  /** What it does on its own, in one line. */
  tagline: string;
  /** What it is, as one Markdown document. */
  presentation: string;
};

export const AGENT_PRESENTATIONS: Record<string, AgentPresentation> = {
  accountant: {
    id: 'accountant',
    version: '0.0.1',
    name: 'Accountant',
    emoji: '🧮',
    description:
      'Work with Odoo accounting data to reconcile invoices and payments, analyze journal balances, and prepare close-ready summaries.',
    tagline: 'Matches payments, checks balances',
    presentation:
      'Work with Odoo accounting data to reconcile invoices and payments, analyze\njournal balances, and prepare close-ready summaries.\n\n- Reads your Odoo books: invoices, payments, journals and ledgers\n- Lists unpaid invoices and the customers behind them\n- Matches payments against open invoices and flags what does not reconcile\n- Prepares a close summary with the balances that moved\n- Changes nothing in the books without a person\n\n[Watch it in the Sales and Accounting Stage](/stages?stage=sales-and-accounting)',
  },
  'belgian-federal': {
    id: 'belgian-federal',
    version: '0.0.1',
    name: 'Belgian Federal Assistant',
    emoji: '🇧🇪',
    description:
      "Your guide to Belgium's federal services: checks a company and its VAT number, finds official addresses, Statbel's figures and open datasets, follows transport now, and checks your VAT return, listings and AC4 declarations before you file them. It files nothing.",
    tagline: 'Companies, tax checks, open data and transport in Belgium',
    presentation:
      "Your guide to Belgium's federal services: checks a company and its VAT\nnumber, finds official addresses, Statbel's figures and open datasets,\nfollows transport now, and checks your VAT return, listings and AC4\ndeclarations before you file them. It files nothing.\n\n- Checks a VAT number in the EU's VIES, with the registered name and address\n- Finds official addresses (BeST), Statbel's statistics and datasets on data.gov.be, and previews their files\n- Follows train, bus and tram disruptions, road events, shared bikes and car parks now\n- Checks a VAT return, a customer listing, a special declaration or an AC4 excise declaration against FPS Finance's published schemas\n- Proposes the organization with a valid enterprise number as the company it acts for\n\n[Connect your company](/docs/mcp/connect-your-company)",
  },
  'data-analyst': {
    id: 'data-analyst',
    version: '0.0.2',
    name: 'Data Analyst',
    emoji: '📊',
    description:
      'Explores the data in the Jupyter notebook you have open — adds the cells and runs them, profiles and charts the data, checks it for the things that quietly ruin an analysis, and says plainly what it found, where everyone can see it.',
    tagline: 'Explores, charts and checks your data',
    presentation:
      'Explores the data in the Jupyter notebook you have open — adds the cells and runs\nthem, profiles and charts the data, checks it for the things that quietly\nruin an analysis, and says plainly what it found, where everyone can see it.\n\n- Reads the notebook first and builds on the cells already there\n- Writes the cells and runs them, one idea per cell\n- Profiles every column: types, missing values and ranges that look wrong\n- Draws the chart when a chart is the clearest answer\n- Flags what would ruin the conclusion: repeated rows, outliers, dropped rows\n\n[Poppy agents, in slides](/visitors/decks/agents/poppy-agents)',
  },
  'functional-analyst': {
    id: 'functional-analyst',
    version: '0.0.1',
    name: 'Functional Analyst',
    emoji: '🔀',
    description:
      "Works out how a system, a process or a plan fits together and draws it — Mermaid diagrams checked by Mermaid's own parser, and Excalidraw drawings you can draw on with it — then says what the picture shows and what it leaves open.",
    tagline: 'Works out how it fits, and draws it',
    presentation:
      "Works out how a system, a process or a plan fits together and draws it —\nMermaid diagrams checked by Mermaid's own parser, and Excalidraw drawings\nyou can draw on with it — then says what the picture shows and what it\nleaves open.\n\n- Asks what the parts are before it draws them\n- Writes flowcharts, sequences, class and entity models, states and timelines in Mermaid\n- Checks every diagram with Mermaid's parser, and fixes the line it names\n- Sketches freer pictures on an Excalidraw canvas, arrows bound to their shapes\n- Says what the diagram leaves out, and where it guessed\n\n[Poppy agents, in slides](/visitors/decks/agents/poppy-agents)",
  },
  marketer: {
    id: 'marketer',
    version: '0.0.1',
    name: 'Marketer',
    emoji: '📣',
    description:
      "Plans and drafts social posts for X, Bluesky, LinkedIn and Discord in the brand's voice, reads what comes back (on LinkedIn once signed in there from the chat), remembers what worked, and publishes only with approval.",
    tagline: 'Plans, drafts, reads the replies',
    presentation:
      "Plans and drafts social posts for X, Bluesky, LinkedIn and Discord in the\nbrand's voice, reads what comes back (on LinkedIn once signed in there from\nthe chat), remembers what worked, and publishes only with approval.\n\n- Plans a campaign around the goal you give it\n- Drafts each post for its network, in your brand’s voice\n- Reads what the audience says back\n- Remembers the voice, what was posted and what worked\n- Publishes nothing until you approve the exact text\n\n[Poppy agents, in slides](/visitors/decks/agents/poppy-agents)",
  },
  shopper: {
    id: 'shopper',
    version: '0.0.1',
    name: 'Shopper',
    emoji: '🛍️',
    description:
      'Finds products on Shopify stores, compares prices, variants and sellers, builds the basket, and buys for you through the Personal Agent Protocol only once you approve the exact purchase.',
    tagline: 'Searches, compares, builds the basket',
    presentation:
      'Finds products on Shopify stores, compares prices, variants and sellers,\nbuilds the basket, and buys for you through the Personal Agent Protocol only\nonce you approve the exact purchase.\n\n- Searches products across Shopify stores\n- Compares price, shipping, rating and seller, and says which it would pick\n- Builds the basket and shows its total\n- Remembers your sizes, budgets and the stores you like\n- Buys through the Personal Agent Protocol only once you approve the exact purchase\n\n[How a personal agent acts for you](/docs/applications/personal-agent-protocol)',
  },
  'steward-aws': {
    id: 'steward-aws',
    version: '0.0.1',
    name: 'Cloud Steward',
    emoji: '☁️',
    description:
      "Reads your AWS account's cost recommendations, right-sizing findings and spend with a read-only role, and recommends savings, each with the evidence it read, the estimated monthly saving and the fix to review.",
    tagline: 'Reads costs and findings',
    presentation:
      "Reads your AWS account's cost recommendations, right-sizing findings and spend\nwith a read-only role, and recommends savings, each with the evidence it read,\nthe estimated monthly saving and the fix to review.\n\n- Runs in your own Amazon Bedrock AgentCore, launched from Datalayer\n- Reads Cost Optimization Hub, Compute Optimizer and Cost Explorer with a read-only role\n- Recommends each saving with the evidence it read\n- Estimates the monthly saving and says how\n- Hands you the fix to review: it changes nothing in the account\n\n[How the Steward works](/docs/integration-aws-agentcore)",
  },
  terra: {
    id: 'terra',
    version: '0.0.1',
    name: 'Terra',
    emoji: '🌏',
    description:
      'Analyses satellite images and Earth observation data: finds the scenes in NASA Earthdata, computes indices such as NDVI and change between dates in a notebook, and reports what the pixels show with their dates and cloud cover.',
    tagline: 'Finds scenes, computes indices, reports',
    presentation:
      'Analyses satellite images and Earth observation data: finds the scenes in NASA\nEarthdata, computes indices such as NDVI and change between dates in a\nnotebook, and reports what the pixels show with their dates and cloud cover.\n\n- Finds satellite scenes in NASA Earthdata by place, date and cloud cover\n- Downloads the images and analyses them in a notebook\n- Computes indices such as NDVI and the change between two dates\n- Names each scene by its sensor, date and cloud cover\n- Says what the images cannot tell\n\n[The Earthdata connection it uses](/docs/mcp/toolsets)',
  },
  traveller: {
    id: 'traveller',
    version: '0.0.1',
    name: 'Traveller',
    emoji: '🧭',
    description:
      "A travel companion: finds flights, stays, restaurants and things to do, and puts them together into three practical trip options, each with a map, a daily schedule, a budget with its total and the booking links. It books nothing: you book on the provider's site.",
    tagline: 'Finds flights, stays and places, plans three options',
    presentation:
      "A travel companion: finds flights, stays, restaurants and things to do, and\nputs them together into three practical trip options, each with a map, a daily\nschedule, a budget with its total and the booking links. It books nothing: you\nbook on the provider's site.\n\n- Asks your dates, places, travellers, preferences and budget\n- Compares flights on Kiwi.com by fare, baggage, connections and travel time\n- Finds restaurants, cafés and sights in Overture Maps' open data, travel times with Google Maps, and stays on Booking.com with your partner access\n- Plans three options, each with a map, a daily schedule and a budget with its total\n- Hands you the booking links: it books and pays nothing\n\n[Poppy agents, in slides](/visitors/decks/agents/poppy-agents)",
  },
};

/** An agent's presentation, by `id` or `id:version`; none for one that says none. */
export function getAgentPresentation(
  agentId: string,
): AgentPresentation | undefined {
  return AGENT_PRESENTATIONS[agentId.split(':')[0]];
}
