/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 *
 * @vitest-environment node
 */

/**
 * Dead letters, over a Solr collection in memory: metadata and hashes, a
 * replay, a privileged read, and the bin's commands.
 */

import { describe, expect, it, vi } from 'vitest';
import { runDeadLettersCli, SolrDeadLetters } from '../deadLetters';
import { MemorySolr } from '../memorySolr';
import { Logger } from '../observability';
import { SolrWorkQueue } from '../solrQueue';
import { SolrRecords } from '../solrRecords';

/** A queue with one job that failed five times, and its dead letters. */
async function dead() {
  const solr = new MemorySolr();
  const queue = new SolrWorkQueue<unknown>(new SolrRecords(solr), {
    pollMs: 1,
    stopMs: 10,
  });
  await queue.enqueue({ bot_token: 'x', prompt: 'the words' });
  queue.start(async () => {
    throw new Error(`failed with dlhk_${'k'.repeat(12)}`);
  });
  await vi.waitFor(() => {
    solr.makeAvailable();
    expect(solr.jobs()[0]?.state_s).toBe('dead');
  });
  await queue.stop();
  const lines: string[] = [];
  const letters = new SolrDeadLetters(
    queue,
    'discord',
    new Logger(line => lines.push(line)),
  );
  return { id: String(solr.jobs()[0]?.uid), letters, lines, solr };
}

describe('dead letters', () => {
  it('lists metadata and a hash, never the payload or a credential', async () => {
    const { id, letters } = await dead();
    const [one] = await letters.list();
    expect(one).toMatchObject({ attempts: 5, id, kind: 'prompt' });
    expect(one?.lastError).toBe('failed with [redacted]');
    expect(one?.payloadHash).toMatch(/^[0-9a-f]{64}$/);
    expect(JSON.stringify(one)).not.toContain('the words');
  });

  it('keeps a payload read with its reason, credentials still withheld, and a replay, once', async () => {
    const { id, letters, lines, solr } = await dead();
    const kept = (kind: string) =>
      [...solr.docs.values()]
        .filter(doc => doc.type_s === kind)
        .map(doc => JSON.parse(String(doc.record_stored)));
    await expect(letters.payload(id, 'ops', 'short')).rejects.toThrow(
      /ten characters/,
    );
    await expect(
      letters.payload('7', 'ops', 'the user asked why it failed'),
    ).rejects.toThrow('Job 7 is not a dead job');
    expect(kept('payload_access')).toEqual([]);
    expect(
      await letters.payload(id, 'ops', 'the user asked why it failed'),
    ).toEqual({ bot_token: '[redacted]', prompt: 'the words' });
    expect(kept('payload_access')).toEqual([
      { jobUid: id, operator: 'ops', reason: 'the user asked why it failed' },
    ]);
    expect(JSON.parse(lines[0] ?? '{}')).toMatchObject({
      event: 'payload.read',
      installation: expect.stringMatching(/^[0-9a-f]{16}$/),
    });
    expect(await letters.replay(id, 'ops')).toBe(true);
    expect(await letters.replay(id, 'ops')).toBe(false);
    expect(kept('job_replay')).toMatchObject([
      { operator: 'ops', replayed: true },
      { operator: 'ops', replayed: false },
    ]);
  });

  it("runs the bin's commands, and refuses one without an operator or a known command", async () => {
    const { id, letters } = await dead();
    const said: string[] = [];
    const out = {
      error: (line: string) => said.push(`error: ${line}`),
      info: (line: string) => said.push(line),
      table: () => said.push('table'),
    };
    expect(await runDeadLettersCli(letters, ['replay', id], 'ops', out)).toBe(
      0,
    );
    expect(await runDeadLettersCli(letters, ['list'], 'ops', out)).toBe(0);
    expect(await runDeadLettersCli(letters, ['replay', id], ' ', out)).toBe(1);
    expect(await runDeadLettersCli(letters, ['drop'], 'ops', out)).toBe(1);
    expect(said).toEqual([
      `Job ${id} is back to work.`,
      'table',
      'error: DATALAYER_OPERATOR is required: the name kept with every replay and payload read.',
      'error: Usage: dead-letters list | replay <id> | payload <id> <reason>',
    ]);
  });
});
