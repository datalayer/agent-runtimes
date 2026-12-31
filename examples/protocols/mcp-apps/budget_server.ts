/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/*
 * Adapted from the `budget-allocator-server` example of MCP Apps
 * (https://github.com/modelcontextprotocol/ext-apps, Apache-2.0 / MIT): the
 * tool, its categories, its benchmarks and its generated history are
 * upstream's; the server is reduced to one file over stdio and its page is
 * written anew, without a charting library or a build.
 */

/**
 * An MCP server in TypeScript whose tool returns a budget's categories, their
 * history and the benchmarks of companies at each stage, for an app in which
 * the budget is allocated with sliders.
 *
 * Run over stdio, as an agent's runtime starts it:
 *
 *     npx tsx examples/protocols/mcp-apps/budget_server.ts
 */

import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  registerAppResource,
  registerAppTool,
  RESOURCE_MIME_TYPE,
} from '@modelcontextprotocol/ext-apps/server';
import {
  McpServer,
  type CallToolResult,
  type ReadResourceResult,
} from '@modelcontextprotocol/server';
import { StdioServerTransport } from '@modelcontextprotocol/server/stdio';
import { z } from 'zod';

/** The page of the app, by its address. */
export const PAGE = 'ui://budget-allocator/app.html';

/** Where the page loads the MCP Apps SDK from: declared, else its frame blocks it. */
export const SDK_ORIGIN = 'https://unpkg.com';

const PAGE_FILE = path.join(
  path.dirname(fileURLToPath(import.meta.url)),
  'budget_app.html',
);

const BudgetCategorySchema = z.object({
  id: z.string(),
  name: z.string(),
  color: z.string(),
  defaultPercent: z.number(),
});

const BenchmarkPercentilesSchema = z.object({
  p25: z.number(),
  p50: z.number(),
  p75: z.number(),
});

const BudgetDataSchema = z.object({
  config: z.object({
    categories: z.array(BudgetCategorySchema),
    presetBudgets: z.array(z.number()),
    defaultBudget: z.number(),
    currency: z.string(),
    currencySymbol: z.string(),
  }),
  analytics: z.object({
    history: z.array(
      z.object({
        month: z.string(),
        allocations: z.record(z.string(), z.number()),
      }),
    ),
    benchmarks: z.array(
      z.object({
        stage: z.string(),
        categoryBenchmarks: z.record(z.string(), BenchmarkPercentilesSchema),
      }),
    ),
    stages: z.array(z.string()),
    defaultStage: z.string(),
  }),
});

type BudgetData = z.infer<typeof BudgetDataSchema>;
type Category = z.infer<typeof BudgetCategorySchema> & {
  /** How its share moves each month, in points: for the generated history. */
  trendPerMonth: number;
};

const CATEGORIES: Category[] = [
  {
    id: 'marketing',
    name: 'Marketing',
    color: '#3b82f6',
    defaultPercent: 25,
    trendPerMonth: 0.15,
  },
  {
    id: 'engineering',
    name: 'Engineering',
    color: '#10b981',
    defaultPercent: 35,
    trendPerMonth: -0.1,
  },
  {
    id: 'operations',
    name: 'Operations',
    color: '#f59e0b',
    defaultPercent: 15,
    trendPerMonth: 0.05,
  },
  {
    id: 'sales',
    name: 'Sales',
    color: '#ef4444',
    defaultPercent: 15,
    trendPerMonth: 0.08,
  },
  {
    id: 'rd',
    name: 'R&D',
    color: '#8b5cf6',
    defaultPercent: 10,
    trendPerMonth: -0.18,
  },
];

const BENCHMARKS: BudgetData['analytics']['benchmarks'] = [
  {
    stage: 'Seed',
    categoryBenchmarks: {
      marketing: { p25: 15, p50: 20, p75: 25 },
      engineering: { p25: 40, p50: 47, p75: 55 },
      operations: { p25: 8, p50: 12, p75: 15 },
      sales: { p25: 10, p50: 15, p75: 20 },
      rd: { p25: 5, p50: 10, p75: 15 },
    },
  },
  {
    stage: 'Series A',
    categoryBenchmarks: {
      marketing: { p25: 20, p50: 25, p75: 30 },
      engineering: { p25: 35, p50: 40, p75: 45 },
      operations: { p25: 10, p50: 14, p75: 18 },
      sales: { p25: 15, p50: 20, p75: 25 },
      rd: { p25: 8, p50: 12, p75: 15 },
    },
  },
  {
    stage: 'Series B',
    categoryBenchmarks: {
      marketing: { p25: 22, p50: 27, p75: 32 },
      engineering: { p25: 30, p50: 35, p75: 40 },
      operations: { p25: 12, p50: 16, p75: 20 },
      sales: { p25: 18, p50: 23, p75: 28 },
      rd: { p25: 8, p50: 12, p75: 15 },
    },
  },
  {
    stage: 'Growth',
    categoryBenchmarks: {
      marketing: { p25: 25, p50: 30, p75: 35 },
      engineering: { p25: 25, p50: 30, p75: 35 },
      operations: { p25: 15, p50: 18, p75: 22 },
      sales: { p25: 20, p50: 25, p75: 30 },
      rd: { p25: 5, p50: 8, p75: 12 },
    },
  },
];

/** A random number generator with a seed: the same history at every call. */
function seededRandom(seed: number): () => number {
  let state = seed;
  return () => {
    state = (state * 1103515245 + 12345) & 0x7fffffff;
    return state / 0x7fffffff;
  };
}

/** 24 months of allocations: each category's trend, some noise, summing to 100. */
export function generateHistory(
  categories: Category[],
  now: Date = new Date(),
): BudgetData['analytics']['history'] {
  const random = seededRandom(42);
  const months: BudgetData['analytics']['history'] = [];
  for (let back = 23; back >= 0; back -= 1) {
    const date = new Date(now.getFullYear(), now.getMonth() - back, 1);
    const month = `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}`;
    const raw: Record<string, number> = {};
    for (const category of categories) {
      const trend = (23 - back) * category.trendPerMonth;
      const noise = (random() - 0.5) * 3;
      raw[category.id] = Math.max(
        0,
        Math.min(100, category.defaultPercent + trend + noise),
      );
    }
    const total = Object.values(raw).reduce((sum, value) => sum + value, 0);
    const allocations: Record<string, number> = {};
    for (const [id, value] of Object.entries(raw)) {
      allocations[id] = Math.round((value / total) * 1000) / 10;
    }
    months.push({ month, allocations });
  }
  return months;
}

/** What the tool returns. */
export function budgetData(): BudgetData {
  return {
    config: {
      categories: CATEGORIES.map(({ id, name, color, defaultPercent }) => ({
        id,
        name,
        color,
        defaultPercent,
      })),
      presetBudgets: [50000, 100000, 250000, 500000],
      defaultBudget: 100000,
      currency: 'USD',
      currencySymbol: '$',
    },
    analytics: {
      history: generateHistory(CATEGORIES),
      benchmarks: BENCHMARKS,
      stages: BENCHMARKS.map(benchmark => benchmark.stage),
      defaultStage: 'Series A',
    },
  };
}

/** The budget in words: what a host without apps shows, and the model reads. */
export function budgetSummary(data: BudgetData): string {
  const { config, analytics } = data;
  const money = (amount: number): string =>
    `${config.currencySymbol}${amount.toLocaleString('en-US')}`;
  return [
    'Budget Allocator Configuration',
    '==============================',
    '',
    `Default Budget: ${money(config.defaultBudget)}`,
    `Available Presets: ${config.presetBudgets.map(money).join(', ')}`,
    '',
    'Categories:',
    ...config.categories.map(
      category => `  - ${category.name}: ${category.defaultPercent}% default`,
    ),
    '',
    `Historical Data: ${analytics.history.length} months`,
    `Benchmark Stages: ${analytics.stages.join(', ')}`,
    `Default Stage: ${analytics.defaultStage}`,
  ].join('\n');
}

/** The server: one tool with a page. */
export function createServer(): McpServer {
  const server = new McpServer({ name: 'Budget Allocator', version: '1.0.0' });

  registerAppTool(
    server,
    'get_budget_data',
    {
      title: 'Get Budget Data',
      description:
        'Returns a budget configuration with 24 months of historical allocations and industry benchmarks by company stage, in an interactive allocator.',
      inputSchema: z.object({}),
      outputSchema: BudgetDataSchema,
      annotations: { readOnlyHint: true },
      _meta: { ui: { resourceUri: PAGE } },
    },
    async (): Promise<CallToolResult> => {
      const data = budgetData();
      return {
        content: [{ type: 'text', text: budgetSummary(data) }],
        structuredContent: data,
      };
    },
  );

  registerAppResource(
    server,
    'Budget allocator',
    PAGE,
    {
      mimeType: RESOURCE_MIME_TYPE,
      description: 'A budget, allocated with sliders against benchmarks.',
    },
    async (): Promise<ReadResourceResult> => ({
      contents: [
        {
          uri: PAGE,
          mimeType: RESOURCE_MIME_TYPE,
          text: await fs.readFile(PAGE_FILE, 'utf-8'),
          _meta: {
            ui: {
              csp: { resourceDomains: [SDK_ORIGIN] },
              prefersBorder: true,
            },
          },
        },
      ],
    }),
  );

  return server;
}

// Started as a program: served over stdio. Imported, it serves nothing.
if (
  process.argv[1] &&
  path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)
) {
  await createServer().connect(new StdioServerTransport());
}
