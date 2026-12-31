/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * AgentOutputsExample
 *
 * Demonstrates rich output rendering for agent responses. The agent (spec
 * `output-formatter`) is prompted to return exactly one of four output types per
 * response:
 *   - TABLE  → GitHub-flavored Markdown table
 *   - JSON   → ```json fenced block
 *   - CHART  → ```json fenced block whose first line is `// chart` (ECharts)
 *   - FILE   → fenced block whose info string is a file extension and
 *              whose first line is `# filename: <name.ext>`
 *
 * The Agent workspace creates the agent from the plugin's blueprint when it connects.
 * We subscribe to the chat store, detect the output type of the latest
 * assistant message, auto-switch the sidebar tab, and render the payload
 * inline in the sidebar.
 *
 * A spreadsheet (a ```csv block) is also drawn in the chat message itself, by
 * the `AgentOutputsSheetsPlugin` renderer the chat reads from its
 * `ChatCodeBlock` point; the message's grid and the Sheet tab's are one
 * workbook. An XLSX (a ```xlsx block, or a `# filename:` ending in .xlsx, of
 * base64) is drawn read-only in Cells, in the message and in the Files tab.
 * The Cells agent tools (`AgentOutputsSheetToolsPlugin`, the
 * `cells` bundle the spec's `frontend_tools` names) act on the last one, so
 * "Chart the spreadsheet" inserts a chart that appears on both grids.
 */

/// <reference types="vite/client" />

import React, { useEffect, useState, useRef, useMemo } from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Text, Button, Heading, Label } from '@primer/react';
import {
  TableIcon,
  FileIcon,
  CodeIcon,
  GraphIcon,
  DownloadIcon,
} from '@primer/octicons-react';
import { Box } from '@datalayer/primer-addons';
import { CellsProvider, Spreadsheet } from '@datalayer/cells';
import { AuthRequiredView } from './components';
import { useSimpleAuthStore } from '@datalayer/core/lib/views/otel';
import { ThemedProvider } from './utils/themedProvider';
import { uniqueAgentId } from './utils/agentId';
import { AgentEmbed } from '../agents';
import {
  downloadSheet,
  parseSheetBlock,
  type SheetBlock,
  useFitHeight,
  useSheetModel,
} from '../agents/plugins/agent-outputs/sheets';
import { AGENT_OUTPUTS_AGENT_PLUGINS } from './utils/agentOutputsPlugins';
import { SpreadsheetPreview } from '../components/outputs/SpreadsheetPreview';
import { useChatStore } from '../stores/chatStore';
import type { ChatMessage } from '../types';
import { useExampleAgentRuntimesUrl } from './utils/useExampleAgentRuntimesUrl';

const queryClient = new QueryClient();

// ─── Constants ─────────────────────────────────────────────────────────────

const AGENT_NAME = 'outputs-example-agent';

// ─── Types ─────────────────────────────────────────────────────────────────

type OutputTab = 'table' | 'json' | 'chart' | 'sheet' | 'files';

interface DetectedOutput {
  tab: OutputTab;
  payload: string;
  filename?: string;
  extension?: string;
  /** A spreadsheet's block, for the Sheet tab. */
  sheet?: SheetBlock;
  messageId: string;
}

// ─── Output detection ──────────────────────────────────────────────────────

const FENCE_RE = /```([a-zA-Z0-9_+-]*)\n([\s\S]*?)```/g;
const MD_TABLE_RE =
  /(^|\n)\s*\|[^\n]+\|\s*\n\s*\|[\s:|-]+\|\s*\n(\s*\|[^\n]+\|\s*\n?)+/;

/**
 * Some agents emit a markdown table compressed onto a single logical line by
 * joining row separators with `||`. Expand that form back to one row per line
 * so the markdown table renderer can parse it. Idempotent: any pre-existing
 * `|\n|` boundaries are unaffected.
 */
const expandCompactMarkdownTable = (text: string): string => {
  if (!text) return text;
  if (!/\|\s*[-:| ]{3,}\|/.test(text)) return text;
  if (!text.includes('||')) return text;
  return text.replace(/\|\|/g, '|\n|');
};

const EXT_LIKE_INFOS = new Set([
  'txt',
  'md',
  'markdown',
  'yaml',
  'yml',
  'xml',
  'html',
  'log',
  'ini',
  'toml',
  'xlsx',
]);

const messageText = (m: ChatMessage): string => {
  if (typeof m.content === 'string') return m.content;
  return m.content
    .filter(p => p.type === 'text')
    .map(p => (p as { type: 'text'; text: string }).text)
    .join('\n');
};

const detectOutput = (m: ChatMessage): DetectedOutput | null => {
  const text = messageText(m);
  if (!text) return null;

  // 1) Fenced code blocks (first one wins).
  FENCE_RE.lastIndex = 0;
  const match = FENCE_RE.exec(text);
  if (match) {
    const info = (match[1] || '').toLowerCase();
    const rawBody = match[2] ?? '';
    const body = expandCompactMarkdownTable(rawBody);
    const firstLine = body.split('\n', 1)[0]?.trim() ?? '';

    // Markdown fenced table should render in the table panel, not as a file.
    if ((info === 'markdown' || info === 'md') && MD_TABLE_RE.test(body)) {
      const tableMatch = body.match(MD_TABLE_RE);
      return {
        tab: 'table',
        payload: tableMatch ? tableMatch[0].trim() : body.trim(),
        messageId: m.id,
      };
    }

    // Bare/unlabeled fence around a markdown table — route to Table tab too.
    if (
      (!info || info === 'text' || info === 'plain') &&
      MD_TABLE_RE.test(body)
    ) {
      const tableMatch = body.match(MD_TABLE_RE);
      return {
        tab: 'table',
        payload: tableMatch ? tableMatch[0].trim() : body.trim(),
        messageId: m.id,
      };
    }

    // Chart: ```json with `// chart` marker on first line.
    if (info === 'json' && /^\/\/\s*chart\b/i.test(firstLine)) {
      return {
        tab: 'chart',
        payload: body.replace(/^\/\/\s*chart.*\n?/i, ''),
        messageId: m.id,
      };
    }

    // File: info string is a known extension OR first line declares a filename.
    const filenameMatch = firstLine.match(/^#\s*filename:\s*([\w.-]+)/i);

    // Spreadsheet: a CSV or TSV, by its fence (`csv`, `tsv`, `spreadsheet`,
    // `cells`) or a `# filename:` ending in .csv or .tsv — read as the chat's
    // renderer reads it, so both grids show the same workbook.
    const sheet = parseSheetBlock(info, rawBody);
    if (sheet) {
      return {
        tab: 'sheet',
        payload: sheet.source,
        filename: sheet.name,
        extension: sheet.extension,
        sheet,
        messageId: m.id,
      };
    }
    if (filenameMatch || EXT_LIKE_INFOS.has(info)) {
      const filename =
        filenameMatch?.[1] ?? (info ? `output.${info}` : 'output.txt');
      return {
        tab: 'files',
        payload: filenameMatch
          ? body.replace(/^#\s*filename:.*\n?/i, '')
          : body,
        filename,
        extension: filename.split('.').pop(),
        messageId: m.id,
      };
    }

    // JSON (explicit language tag).
    if (info === 'json' || info === 'json5') {
      return { tab: 'json', payload: body, messageId: m.id };
    }

    // JSON fallback: bare ``` fence whose body parses as JSON.
    if (!info || info === 'text' || info === 'plain') {
      const trimmed = body.trim();
      if (trimmed.startsWith('{') || trimmed.startsWith('[')) {
        try {
          JSON.parse(trimmed);
          return { tab: 'json', payload: trimmed, messageId: m.id };
        } catch {
          /* not JSON — ignore */
        }
      }
    }
  }

  // 1b) No fences — try to detect a bare JSON object/array in the message.
  {
    const stripped = text.trim();
    if (stripped.startsWith('{') || stripped.startsWith('[')) {
      try {
        JSON.parse(stripped);
        return { tab: 'json', payload: stripped, messageId: m.id };
      } catch {
        /* not JSON — ignore */
      }
    }
    // Or: find the first {...} / [...] block and try parsing it.
    const blockMatch = stripped.match(/(\{[\s\S]*\}|\[[\s\S]*\])/);
    if (blockMatch) {
      try {
        JSON.parse(blockMatch[1]);
        return { tab: 'json', payload: blockMatch[1], messageId: m.id };
      } catch {
        /* not JSON — ignore */
      }
    }
  }

  // 2) Markdown table (no fences).
  const expandedText = expandCompactMarkdownTable(text.trim());
  if (MD_TABLE_RE.test(expandedText)) {
    const tableMatch = expandedText.match(MD_TABLE_RE);
    return {
      tab: 'table',
      payload: tableMatch ? tableMatch[0].trim() : expandedText,
      messageId: m.id,
    };
  }

  return null;
};

// ─── Table renderer (parses the Markdown pipe syntax) ──────────────────────

const MarkdownTable: React.FC<{ source: string }> = ({ source }) => {
  const { headers, rows } = useMemo(() => {
    // Some model responses compress table rows into one line using `||`.
    // Normalize that form back to one table row per line.
    const normalized = expandCompactMarkdownTable(source).trim();

    const lines = normalized
      .split('\n')
      .map(l => l.trim())
      .filter(l => l.startsWith('|'));
    if (lines.length < 2) return { headers: [], rows: [] as string[][] };
    const split = (line: string) =>
      line
        .replace(/^\|/, '')
        .replace(/\|$/, '')
        .split('|')
        .map(c => c.trim());
    const headers = split(lines[0]);
    const rows = lines.slice(2).map(split);
    return { headers, rows };
  }, [source]);

  if (headers.length === 0) {
    return (
      <Box as="pre" fontFamily="mono" fontSize={0} whiteSpace="pre-wrap" m={0}>
        {source}
      </Box>
    );
  }

  return (
    <Box overflowX="auto">
      <Box
        as="table"
        width="100%"
        tableLayout="auto"
        borderCollapse="collapse"
        fontSize={0}
        sx={{
          'th, td': {
            border: '1px solid',
            borderColor: 'border.muted',
            px: 2,
            py: 1,
            textAlign: 'left',
            verticalAlign: 'top',
            whiteSpace: 'normal',
            wordBreak: 'break-word',
          },
          th: { bg: 'canvas.default', fontWeight: 'bold' },
        }}
      >
        <thead>
          <tr>
            {headers.map((h, i) => (
              <th key={i}>{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              {r.map((c, j) => (
                <td key={j}>{c}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </Box>
    </Box>
  );
};

// ─── Chart renderer (lazy ECharts) ─────────────────────────────────────────

const ChartView: React.FC<{ source: string }> = ({ source }) => {
  const [ReactECharts, setReactECharts] = useState<React.ComponentType<{
    option: unknown;
    style?: React.CSSProperties;
  }> | null>(null);

  useEffect(() => {
    let cancelled = false;
    import('echarts-for-react')
      .then(m => {
        if (!cancelled) {
          setReactECharts(
            () =>
              m.default as unknown as React.ComponentType<{
                option: unknown;
                style?: React.CSSProperties;
              }>,
          );
        }
      })
      .catch(() => {
        /* echarts-for-react not installed — fall back to raw JSON */
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const option = useMemo(() => {
    try {
      return JSON.parse(source);
    } catch {
      return null;
    }
  }, [source]);

  if (!option) {
    return (
      <Text sx={{ color: 'danger.fg', fontSize: 0 }}>
        Could not parse chart spec as JSON.
      </Text>
    );
  }

  if (!ReactECharts) {
    return (
      <Box
        as="pre"
        fontFamily="mono"
        fontSize={0}
        whiteSpace="pre-wrap"
        bg="canvas.default"
        p={2}
        borderRadius={2}
        m={0}
      >
        {source}
      </Box>
    );
  }

  return (
    <ReactECharts option={option} style={{ height: 280, width: '100%' }} />
  );
};

// ─── Spreadsheet renderer (Datalayer Cells) ───────────────────────────────

/**
 * A CSV or TSV the agent wrote, in a Datalayer Cells grid: the workbook the
 * chat message shows too (read once, on this thread), editable here, and
 * where the agent's chart goes.
 */
const SheetView: React.FC<{ block: SheetBlock }> = ({ block }) => {
  const { model, error } = useSheetModel(block);
  // As tall as its data and charts (up to 640 px), so a chart the agent adds shows.
  const height = useFitHeight(model, 200, 640);
  if (error) {
    return (
      <Text sx={{ color: 'danger.fg', fontSize: 0 }}>
        Could not read the spreadsheet: {error}
      </Text>
    );
  }
  if (!model) {
    return <Text sx={{ color: 'fg.muted', fontSize: 0 }}>Reading…</Text>;
  }
  return (
    <CellsProvider model={model}>
      <Box height={height} border="1px solid" borderColor="border.muted">
        <Spreadsheet model={model} aria-label={block.name} />
      </Box>
    </CellsProvider>
  );
};

// ─── Inner component (rendered after auth) ─────────────────────────────────

const AgentOutputsInner: React.FC = () => {
  // The Agent workspace creates the agent from the plugin's blueprint when it connects;
  // a fresh id per page load keeps each visit on its own agent.
  const agentName = useRef(uniqueAgentId(AGENT_NAME)).current;
  const agentBaseUrl = useExampleAgentRuntimesUrl();
  // The server's routes are its owner's: the workspace asks them with the
  // token of the person signed in on the examples.
  const { token } = useSimpleAuthStore();

  const [activeTab, setActiveTab] = useState<OutputTab>('table');
  const [detected, setDetected] = useState<DetectedOutput[]>([]);
  const lastTextByIdRef = useRef<Map<string, string>>(new Map());

  // Subscribe to chat store messages and detect outputs in assistant replies.
  // We re-detect on every change because messages stream incrementally — the
  // first chunk may only contain a header + one row, and later chunks add the
  // remaining rows; we always want to keep the latest, most complete output.
  useEffect(() => {
    const process = (messages: ChatMessage[]) => {
      const assistants = messages.filter(m => m.role === 'assistant');
      if (assistants.length === 0) return;
      const last = assistants[assistants.length - 1];
      const currentText = messageText(last);
      if (lastTextByIdRef.current.get(last.id) === currentText) return;
      lastTextByIdRef.current.set(last.id, currentText);
      const out = detectOutput(last);
      if (!out) return;
      setDetected(prev => {
        const idx = prev.findIndex(d => d.messageId === out.messageId);
        if (idx === -1) return [out, ...prev].slice(0, 20);
        // Replace the existing detection in place so the panel keeps up with
        // streaming content.
        const next = prev.slice();
        next[idx] = out;
        return next;
      });
      setActiveTab(out.tab);
    };

    process(useChatStore.getState().messages);
    const unsub = useChatStore.subscribe(state => state.messages, process);
    return unsub;
  }, []);

  const filtered = detected.filter(d => d.tab === activeTab);
  const countByTab = (tab: OutputTab) =>
    detected.filter(d => d.tab === tab).length;

  const download = (d: DetectedOutput) => {
    const blob = new Blob([d.payload], { type: 'text/plain;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = d.filename ?? `output.${d.extension ?? 'txt'}`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  };

  return (
    <Box height="100%" display="flex" flexDirection="column">
      {/* Toolbar */}
      <Box
        display="flex"
        alignItems="center"
        gap={2}
        px={3}
        py={2}
        borderBottom="1px solid"
        borderColor="border.default"
        flexShrink={0}
      >
        <TableIcon size={16} />
        <Heading as="h3" sx={{ fontSize: 2, flex: 1 }}>
          Agent Outputs — Local Runtime
        </Heading>
      </Box>

      <Box flex={1} minHeight={0} display="flex">
        {/* Left: Chat */}
        <Box flex={1} minWidth={0}>
          <AgentEmbed
            serverUrl={agentBaseUrl}
            serverToken={token ?? undefined}
            target="local"
            showAgentVariants
            agentId={agentName}
            editors={false}
            showHeader
            plugins={AGENT_OUTPUTS_AGENT_PLUGINS}
          />
        </Box>

        {/* Right: Output panel */}
        <Box
          width={420}
          borderLeft="1px solid"
          borderColor="border.default"
          display="flex"
          flexDirection="column"
          overflow="hidden"
        >
          {/* Output type tabs */}
          <Box
            display="flex"
            borderBottom="1px solid"
            borderColor="border.default"
            flexShrink={0}
          >
            {(
              [
                { key: 'table' as OutputTab, icon: TableIcon, label: 'Table' },
                { key: 'json' as OutputTab, icon: CodeIcon, label: 'JSON' },
                { key: 'chart' as OutputTab, icon: GraphIcon, label: 'Chart' },
                { key: 'sheet' as OutputTab, icon: TableIcon, label: 'Sheet' },
                { key: 'files' as OutputTab, icon: FileIcon, label: 'Files' },
              ] as const
            ).map(t => {
              const n = countByTab(t.key);
              return (
                <Button
                  key={t.key}
                  size="small"
                  variant="invisible"
                  leadingVisual={t.icon}
                  onClick={() => setActiveTab(t.key)}
                  sx={{
                    flex: 1,
                    borderRadius: 0,
                    borderBottom:
                      activeTab === t.key
                        ? '2px solid'
                        : '2px solid transparent',
                    borderColor:
                      activeTab === t.key ? 'accent.fg' : 'transparent',
                    fontWeight: activeTab === t.key ? 'bold' : 'normal',
                  }}
                >
                  {t.label}
                  {n > 0 ? ` (${n})` : ''}
                </Button>
              );
            })}
          </Box>

          {/* Artifact list */}
          <Box p={3} flex={1} overflow="auto">
            <Heading as="h4" sx={{ fontSize: 1, mb: 2 }}>
              {activeTab.charAt(0).toUpperCase() + activeTab.slice(1)} outputs
            </Heading>

            {filtered.length === 0 ? (
              <Text sx={{ color: 'fg.muted', fontSize: 0 }}>
                No {activeTab} outputs yet. Use one of the openers in the chat
                to produce one — the side panel will switch to the matching tab
                automatically.
                {activeTab === 'sheet' &&
                  ' For a spreadsheet, ask for the data as CSV, for example: "Give me twelve months of sales by region as a CSV".'}
              </Text>
            ) : (
              filtered.map((d, idx) => (
                <Box
                  key={d.messageId + ':' + idx}
                  p={2}
                  mb={2}
                  border="1px solid"
                  borderColor="border.default"
                  borderRadius={2}
                >
                  <Box
                    display="flex"
                    justifyContent="space-between"
                    alignItems="center"
                    mb={2}
                    gap={2}
                  >
                    <Text sx={{ fontSize: 1, fontWeight: 'bold' }}>
                      {d.filename ?? `${d.tab} output`}
                    </Text>
                    <Label size="small" variant="secondary">
                      {d.tab}
                    </Label>
                  </Box>

                  {d.tab === 'table' && <MarkdownTable source={d.payload} />}
                  {d.tab === 'json' && (
                    <Box
                      as="pre"
                      bg="canvas.default"
                      p={2}
                      borderRadius={2}
                      fontFamily="mono"
                      fontSize={0}
                      maxHeight={320}
                      overflow="auto"
                      whiteSpace="pre-wrap"
                      m={0}
                    >
                      {(() => {
                        try {
                          return JSON.stringify(JSON.parse(d.payload), null, 2);
                        } catch {
                          return d.payload;
                        }
                      })()}
                    </Box>
                  )}
                  {d.tab === 'chart' && <ChartView source={d.payload} />}
                  {d.tab === 'sheet' && d.sheet && (
                    <>
                      <SheetView block={d.sheet} />
                      <Box mt={2}>
                        <Button
                          size="small"
                          leadingVisual={DownloadIcon}
                          onClick={() => downloadSheet(d.sheet!)}
                        >
                          Download {d.filename ?? 'spreadsheet'}
                        </Button>
                      </Box>
                    </>
                  )}
                  {d.tab === 'files' && d.extension === 'xlsx' && (
                    // An XLSX: the workbook, read-only in Cells (loaded
                    // when one is drawn), with its own download.
                    <SpreadsheetPreview
                      data={d.payload}
                      name={d.filename ?? 'output.xlsx'}
                      maxHeight={360}
                    />
                  )}
                  {d.tab === 'files' && d.extension !== 'xlsx' && (
                    <>
                      <Box
                        as="pre"
                        bg="canvas.default"
                        p={2}
                        borderRadius={2}
                        fontFamily="mono"
                        fontSize={0}
                        maxHeight={200}
                        overflow="auto"
                        whiteSpace="pre-wrap"
                        m={0}
                        mb={2}
                      >
                        {d.payload}
                      </Box>
                      <Button
                        size="small"
                        leadingVisual={DownloadIcon}
                        onClick={() => download(d)}
                      >
                        Download {d.filename ?? 'file'}
                      </Button>
                    </>
                  )}
                </Box>
              ))
            )}
          </Box>
        </Box>
      </Box>
    </Box>
  );
};

// ─── Sync token to core IAM store ──────────────────────────────────────────

const syncTokenToIamStore = (token: string) => {
  import('../state/substates').then(({ iamStore }) => {
    iamStore.setState({ token });
  });
};

// ─── Main component with auth gate ─────────────────────────────────────────

const AgentOutputsExample: React.FC = () => {
  const { token } = useSimpleAuthStore();
  const hasSynced = useRef(false);

  useEffect(() => {
    if (token && !hasSynced.current) {
      hasSynced.current = true;
      syncTokenToIamStore(token);
    }
  }, [token]);

  if (!token) {
    return (
      <ThemedProvider>
        <AuthRequiredView />
      </ThemedProvider>
    );
  }

  return (
    <QueryClientProvider client={queryClient}>
      <ThemedProvider>
        <AgentOutputsInner />
      </ThemedProvider>
    </QueryClientProvider>
  );
};

export default AgentOutputsExample;
