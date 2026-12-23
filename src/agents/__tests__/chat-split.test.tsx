/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The chat, in three plugins: the view, the composer, the title bar.
 *
 * What is pinned: the chat view *assembles* the composer's and header's
 * props and renders whatever was contributed to `AgentChatComposer` and
 * `AgentChatHeader` — it draws neither surface itself — and the
 * preset mounts the two standard takers for a stock workspace. Untick the input-prompt plugin and the box goes; untick the
 * chat-header plugin and the title bar goes; the transcript stays.
 */

import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { agentPlugins } from '../presets';
import {
  InputPromptPlugin,
  INPUT_PROMPT_PLUGIN_NAME,
} from '../plugins/input-prompt';
import {
  ChatHeaderPlugin,
  CHAT_HEADER_PLUGIN_NAME,
} from '../plugins/chat-header';
import { AgentChatComposer, AgentChatHeader } from '../core';
import { createTurnFeed } from '../plugins/chat/turnState';
import { ChatViewPlugin } from '../plugins/chat-view';
import { NotebookViewPlugin } from '../plugins/notebook-view';
import { DocumentViewPlugin } from '../plugins/document-view';
import { INPUT_PROMPT_PLUGIN_NAME as COMPOSER_NAME } from '../plugins/input-prompt';

const chatViewSource = () =>
  readFileSync(join(__dirname, '../plugins/chat/ChatView.tsx'), 'utf8');

describe('the chat split', () => {
  it('mounts the composer and header plugins in the standard preset', () => {
    const names = agentPlugins({})
      .map(entry =>
        typeof entry === 'object' && entry !== null && 'plugin' in entry
          ? (entry as { plugin: { name: string } }).plugin.name
          : (entry as { name: string }).name,
      )
      .filter(Boolean);
    expect(names).toContain(INPUT_PROMPT_PLUGIN_NAME);
    expect(names).toContain(CHAT_HEADER_PLUGIN_NAME);
  });

  it('has each plugin contribute a component to its point', () => {
    const composer = InputPromptPlugin.contributes?.find(
      entry => entry.point === AgentChatComposer,
    );
    expect(composer).toBeDefined();
    expect((composer?.value as { Component?: unknown })?.Component).toBeTypeOf(
      'function',
    );

    const header = ChatHeaderPlugin.contributes?.find(
      entry => entry.point === AgentChatHeader,
    );
    expect(header).toBeDefined();
    expect((header?.value as { Component?: unknown })?.Component).toBeTypeOf(
      'function',
    );
  });

  it('leaves the rendering to the contributions', () => {
    const source = chatViewSource();
    // The view assembles props and asks the points; it draws neither surface
    // itself.
    expect(source).toContain('useContributions(AgentChatComposer)');
    expect(source).toContain('useContributions(AgentChatHeader)');
    expect(source).not.toMatch(/<InputPrompt\b/);
    expect(source).toContain('const prompt = ComposerComponent ? (');
    // The header only shows when a plugin took the point (and the host did
    // not hide it).
    expect(source).toContain(
      'const headerShown = !config?.hideHeader && !!HeaderComponent;',
    );
    expect(source).toContain('showHeader={headerShown}');
  });
});

describe('the composer lent to the floating assistant’s balloon', () => {
  it('is the chat view’s own, mounted in the balloon’s element: no second composer, draft or attachments', () => {
    const source = chatViewSource();
    // Where the borrower asked for it, read from the chat's own feed.
    expect(source).toContain('turnFeed?.composer.host ?? NO_COMPOSER_HOST');
    // The same props, standing elsewhere: in the flow there, whatever its
    // stance on the page.
    expect(source).toContain('container: composerLentTo,');
    expect(source).toContain("placement: 'docked' as const,");
    // One attachments state for the chat, wherever its composer stands.
    expect(source.match(/usePromptAttachments\(/g)).toHaveLength(1);
    // Offered while there is a composer; a hidden prompt is mounted only
    // while borrowed.
    expect(source).toContain('turnFeed?.offerComposer(composerOffered);');
    expect(source).toContain(
      '{promptHidden && composerLentTo ? prompt : null}',
    );
    // The chat can ask for it back, the caret with it.
    expect(source).toMatch(
      /onBack: \(\) => \{\s+turnFeed\?\.composer\.recall\(\);\s+setFocusAsked\(nonce => nonce \+ 1\);\s+\},/,
    );
  });

  it('is lent by the chat’s feed: offered by the view, hosted by the borrower, recalled by the chat', () => {
    const feed = createTurnFeed();
    expect(feed.composer.offered.value).toBe(false);
    feed.offerComposer(true);
    expect(feed.composer.offered.value).toBe(true);
    const host = document.createElement('div');
    feed.composer.lend(host);
    expect(feed.composer.host.value).toBe(host);
    feed.composer.recall();
    expect(feed.composer.recalled.value).toBe(1);
    feed.composer.lend(null);
    expect(feed.composer.host.value).toBeNull();
  });
});

describe('the view plugins', () => {
  it.each([
    ['chat', ChatViewPlugin],
    ['notebook', NotebookViewPlugin],
    ['document', DocumentViewPlugin],
  ])('%s view requires the input-prompt plugin', (_name, plugin) => {
    const dependencyNames = (plugin.dependencies ?? []).map(entry =>
      typeof entry === 'object' && entry !== null && 'plugin' in entry
        ? (entry as { plugin: { name: string } }).plugin.name
        : (entry as { name: string }).name,
    );
    expect(dependencyNames).toContain(COMPOSER_NAME);
  });

  it('each puts one action in the composer footer slot', () => {
    for (const plugin of [
      ChatViewPlugin,
      NotebookViewPlugin,
      DocumentViewPlugin,
    ]) {
      const output = plugin.build?.({
        config: {},
        reactor: {} as never,
        contribute: (() => {}) as never,
        state: {} as never,
      } as never) as { components?: { slot: string }[] };
      expect(output?.components?.[0]?.slot).toBe('agent.promptAction');
    }
  });
});
