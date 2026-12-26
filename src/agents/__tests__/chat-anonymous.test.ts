/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * `runAsAnonymous` and `maxTurns`: the preset
 * hands them to the chat, which closes its prompt while the temporary key
 * is checked and once the turns or the minutes are spent, draws the key's
 * clock in its header, and mounts the limited-preview indicator beside the
 * composer (no box on top, no Anonymous label). Its
 * MCP servers and skills are not said disabled: the runtime's equipment says
 * what a visitor has (equipment-menus.test).
 */

import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { buildReactorFromPlugins } from '@datalayer/reactor';
import { CHAT_PLUGIN_NAME, type ChatPluginConfig } from '../plugins/chat';
import { limitedPreviewDisabled, agentPlugins } from '../presets';
import { agentPreset } from '../agents/AgentRenderer';
import { AGENT_CATALOGUE } from '../../specs/agentCatalogue';
import { agentUiChoicesOf, disabledUiOf } from '../agentUiPlugins';
import { LIMITED_PREVIEW_PLUGIN_NAME } from '../plugins/limited-preview';

const chatConfig = (options = {}) =>
  buildReactorFromPlugins(agentPlugins(options)).getConfig<ChatPluginConfig>(
    CHAT_PLUGIN_NAME,
  );

describe('the preset’s runAsAnonymous', () => {
  it('reaches the chat with its turns and its sign-in', () => {
    const onSignIn = () => undefined;
    expect(
      chatConfig({
        runAsAnonymous: true,
        maxTurns: 10,
        signInUrl: 'https://x.io/signin',
        onSignIn,
      })?.anonymous,
    ).toEqual({ maxTurns: 10, signInUrl: 'https://x.io/signin', onSignIn });
  });

  it('enforces no turns when maxTurns is not a number of turns', () => {
    expect(chatConfig({ runAsAnonymous: true })?.anonymous).toEqual({});
    expect(
      chatConfig({ runAsAnonymous: true, maxTurns: 0 })?.anonymous,
    ).toEqual({});
  });

  it('is off unless asked', () => {
    expect(chatConfig({ maxTurns: 10 })?.anonymous).toBeUndefined();
  });
});

const pluginNames = (options = {}) =>
  buildReactorFromPlugins(agentPlugins(options)).listPlugins();

describe('the limited preview', () => {
  it('is an indicator plugin for a visitor, with its page tools', () => {
    expect(pluginNames({ runAsAnonymous: true, maxTurns: 10 })).toContain(
      LIMITED_PREVIEW_PLUGIN_NAME,
    );
  });

  it('is never mounted for a signed-in person', () => {
    expect(pluginNames({ maxTurns: 10 })).not.toContain(
      LIMITED_PREVIEW_PLUGIN_NAME,
    );
  });

  it('names what a visitor does not get of the agent’s UI', () => {
    expect(disabledUiOf(agentUiChoicesOf('marketer'))).toEqual(
      expect.arrayContaining(['X budget']),
    );
    expect(disabledUiOf(['shopping-basket'])).toEqual([]);
  });

  it('names an app’s own disabled features, passed through the preset', () => {
    const app = AGENT_CATALOGUE['marketer-demo'];
    const { workspace } = agentPreset(app, { visitor: true });
    // What the app's own `ui` and its agent's keep from a visitor…
    expect(workspace.disabledUi).toEqual(
      expect.arrayContaining(agentUiChoicesOf('marketer')),
    );
    // …named by the indicator, though the workspace's spec is the bootstrap one.
    expect(
      limitedPreviewDisabled({
        datalayerAgentSpecId: 'assistant',
        disabledUi: workspace.disabledUi,
      }),
    ).toEqual(expect.arrayContaining(['X budget']));
    expect(
      agentPreset(app, { kept: { visitor: true } }).workspace.disabledUi,
    ).toBeDefined();
  });

  it('passes nothing of an app for a person signed in', () => {
    const app = AGENT_CATALOGUE['marketer-demo'];
    expect(agentPreset(app).workspace.disabledUi).toBeUndefined();
    expect(
      agentPreset(app, { kept: { visitor: false } }).workspace.disabledUi,
    ).toBeUndefined();
  });

  it('names the agent’s, when no app says otherwise', () => {
    expect(
      limitedPreviewDisabled({ datalayerAgentSpecId: 'marketer' }),
    ).toEqual(disabledUiOf(agentUiChoicesOf('marketer')));
  });
});

const CHAT_VIEW = readFileSync(
  join(__dirname, '..', 'plugins', 'chat', 'ChatView.tsx'),
  'utf8',
);

describe('the chat, anonymous', () => {
  it('closes the prompt while the key is checked, and once no turn is left', () => {
    expect(CHAT_VIEW).toMatch(
      /const anonymousValidating = Boolean\(\s+anonymousConfig &&\s+visitors &&\s+!visitor\.error &&/,
    );
    expect(CHAT_VIEW).toContain('? ANONYMOUS_WORDS.validating');
    // The header gives it no line: the key's indicator says it.
    expect(CHAT_VIEW).toContain(
      'disableReason={anonymousValidating ? undefined : disabledReason}',
    );
  });

  it('takes a turn each time the agent sets to work', () => {
    expect(CHAT_VIEW).toContain(
      'if (anonymousConfig && busy && !anonymousWasBusy.current) {',
    );
  });

  it('draws no box on top, the clock and the footer, and no disabled lists', () => {
    expect(CHAT_VIEW).not.toContain('AnonymousPreviewBox');
    expect(CHAT_VIEW).toContain('<AnonymousKeyClock state={anonymousState} />');
    expect(CHAT_VIEW).not.toContain('AnonymousFooterLabel');
    expect(CHAT_VIEW).not.toContain('anonymousDisabled');
    expect(CHAT_VIEW).toContain('...(equipmentShown ? { equipment } : {}),');
    expect(CHAT_VIEW).toContain(
      '<AnonymousChatProvider value={anonymousState}>',
    );
  });
});
