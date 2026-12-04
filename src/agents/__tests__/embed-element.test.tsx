/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * `<datalayer-agent>` and `EmbeddedAgent` in the DOM:
 * the agent drawn in the element's shadow root, in its mode, in
 * its theme; the floating modes as `ChatFloating`'s chrome holding the
 * agent as `AgentRenderer` draws it, the assistant with the
 * agent's character; a decision framed as before; a public chat or
 * widget named without a token run as a visitor without an account on its
 * own runtime while it runs, in every mode, one a visitor may not talk to
 * said in place.
 *
 * `ChatFloating`, `AgentRenderer` and the runtime hook are stood in for: what
 * is tested is what the embed hands them.
 */

import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { coreStore } from '@datalayer/core/lib/state/substates/CoreState';
import { iamStore } from '@datalayer/core/lib/state/substates/IAMState';
import { contribution, definePlugin } from '@datalayer/reactor';
import { themeAccentVars } from '@datalayer/primer-addons';
import { emptyAgentspec, dumpAgentspec } from '../agents/agentspec';
import { AgentAssistantCharacter } from '../core';
import { ASSISTANT_CHARACTERS } from '../../chat/assistant/characters';
import type { AgentSpec } from '../../types/agentspecs';

/** A decision's id on Datalayer. */
const ULID = '01M4DF584YAF36ACJRTYG341E5';

const seen = vi.hoisted(() => ({
  floating: [] as Array<Record<string, any>>,
  renderer: [] as Array<Record<string, any>>,
  runtimes: [] as Array<Record<string, any>>,
}));

vi.mock('../../chat/ChatFloating', () => ({
  ChatFloating: (props: Record<string, any>) => {
    seen.floating.push(props);
    return <div data-testid="floating" data-view={props.defaultViewMode} />;
  },
}));

vi.mock('../agents/AgentRenderer', async importOriginal => ({
  ...(await importOriginal<Record<string, unknown>>()),
  AgentRenderer: (props: Record<string, any>) => {
    seen.renderer.push(props);
    return <div data-testid="renderer" />;
  },
}));

vi.mock('../../hooks/useAgentRuntimes', () => ({
  useAgentRuntimes: (options: Record<string, any>) => {
    seen.runtimes.push(options);
    return {
      runtime: options.autoStart
        ? { agentBaseUrl: 'https://run1.example/agent-runtimes/pod' }
        : null,
      error: null,
    };
  },
}));

import { EmbeddedAgent, AgentFloating } from '../embed/EmbeddedAgent';
import {
  EMBED_ATTRIBUTES,
  EMBED_TOKEN_NAMES_NO_DEPLOYMENT,
  embedTokenDeployment,
} from '../embed/embedConfig';
import {
  agentspecOfText,
  defineDatalayerAgentElement,
  frameInLanguage,
  frameSrcOf,
  readEmbeddedAgent,
} from '../embed/element';

function chatAgent(
  change: (app: AgentSpec) => void = () => undefined,
): AgentSpec {
  const app = emptyAgentspec('chat');
  app.id = 'support-desk';
  app.name = 'Support Desk';
  app.extends = 'support-agent';
  app.emoji = '🦊';
  app.welcomeMessage = 'Ask me about your order.';
  app.suggestions = [{ label: 'Where is it?', message: 'Where is my order?' }];
  change(app);
  return app;
}

const settle = async () => {
  for (let i = 0; i < 5; i += 1) {
    await act(async () => {
      await Promise.resolve();
    });
  }
};

beforeEach(() => {
  seen.floating.length = 0;
  seen.renderer.length = 0;
  seen.runtimes.length = 0;
});

afterEach(() => {
  iamStore.setState({ token: undefined } as never);
  // Nothing of an embed's theme is ever written on the host's page.
  expect(document.body.style.getPropertyValue('--theme-accent')).toBe('');
  expect(document.body.getAttribute('data-color-mode')).toBeNull();
  vi.unstubAllGlobals();
  document.body.replaceChildren();
});

/**
 * What the floating window holds: the renderer's element, and its props —
 * beside what the session says when it resumes, in one fragment.
 */
const held = (): Record<string, any> => {
  const body = seen.floating.at(-1)!.conversation.body;
  const children = [body.props.children].flat();
  const renderer = children.find(
    (child: any) => child?.props && 'app' in child.props,
  );
  return (renderer ?? body).props;
};

async function render(element: React.ReactElement) {
  const container = document.createElement('div');
  document.body.appendChild(container);
  const root = createRoot(container);
  await act(async () => root.render(element));
  await settle();
  return { container, root };
}

describe('EmbeddedAgent, the React component', () => {
  it('draws the assistant with the agent’s character, name, welcome and starters', async () => {
    iamStore.setState({ token: 'jwt' } as never);
    const app = chatAgent(a => {
      a.interface.avatar = 'wizard';
      a.deployment = { embedded: { mode: 'assistant', origins: [] } };
    });
    const { root } = await render(<EmbeddedAgent app={app} />);
    const props = seen.floating.at(-1)!;
    expect(props.defaultViewMode).toBe('assistant');
    expect(props.assistantCharacter.id).toBe('wizard');
    expect(props.title).toBe('Support Desk');
    expect(props.description).toBe('Ask me about your order.');
    // The agent itself, drawn by the renderer in the window: its
    // starters, its theme and its preset are the renderer's.
    expect(held().app).toBe(app);
    expect(held().hideChatHeader).toBe(true);
    expect(held().autoFocusPrompt).toBe(false);
    await act(async () => root.unmount());
  });

  it('draws a character the host’s plugins contribute, and says one nothing contributes', async () => {
    iamStore.setState({ token: 'jwt' } as never);
    const owl = { ...ASSISTANT_CHARACTERS[0], id: 'owl', name: 'Owl' };
    const OwlPlugin = definePlugin({
      name: 'test-owl',
      contributes: [
        contribution(
          AgentAssistantCharacter,
          { id: 'owl', character: owl },
          { id: 'owl' },
        ),
      ],
    });
    const app = chatAgent(a => {
      a.interface.avatar = 'owl';
    });
    const plugins = [OwlPlugin];
    const one = await render(
      <EmbeddedAgent app={app} mode="assistant" plugins={plugins} />,
    );
    expect(seen.floating.at(-1)!.assistantCharacter).toBe(owl);
    await act(async () => one.root.unmount());
    seen.floating.length = 0;
    const two = await render(<EmbeddedAgent app={app} mode="assistant" />);
    expect(seen.floating).toHaveLength(0);
    expect(two.container.textContent).toBe(
      'This agent names the avatar “owl”, which nothing enabled here draws; the avatars are paperclip, wizard, cat, eyes, orb, clippy-js-clippy, clippy-js-merlin, clippy-js-links, clippy-js-rover, clippy-js-genie, clippy-js-genius, clippy-js-f1, clippy-js-peedy, clippy-js-rocky, clippy-js-bonzi.',
    );
    await act(async () => two.root.unmount());
  });

  it('draws the paper clip when the agent names no character', async () => {
    iamStore.setState({ token: 'jwt' } as never);
    const { root } = await render(
      <EmbeddedAgent app={chatAgent()} mode="assistant" />,
    );
    expect(seen.floating.at(-1)!.assistantCharacter.id).toBe('paperclip');
    await act(async () => root.unmount());
  });

  it('carries the accent and the face into the conversation, the host’s over the agent’s', async () => {
    iamStore.setState({ token: 'jwt' } as never);
    const app = chatAgent(a => {
      a.interface.accent = 'rose';
    });
    const one = await render(<EmbeddedAgent app={app} mode="bubble" />);
    const floating = held().themeOverrides;
    expect(floating.light).toEqual(themeAccentVars('rose', 'light'));
    expect(floating.dark).toEqual(themeAccentVars('rose', 'dark'));
    await act(async () => one.root.unmount());
    const two = await render(
      <EmbeddedAgent
        app={app}
        mode="inline"
        accent="violet"
        font="Georgia, serif"
      />,
    );
    const inline = seen.renderer.at(-1)!.themeOverrides;
    expect(inline.light).toMatchObject(themeAccentVars('violet', 'light'));
    expect(inline.light['--fontStack-sansSerif']).toBe('Georgia, serif');
    await act(async () => two.root.unmount());
  });

  it('draws the conversation in the embed’s mode, not a Datalayer setting', async () => {
    iamStore.setState({ token: 'jwt' } as never);
    const one = await render(
      <EmbeddedAgent app={chatAgent()} mode="bubble" colorMode="light" />,
    );
    expect(held().colorMode).toBe('light');
    await act(async () => one.root.unmount());
    const two = await render(
      <EmbeddedAgent app={chatAgent()} mode="inline" colorMode="dark" />,
    );
    expect(seen.renderer.at(-1)!.colorMode).toBe('dark');
    await act(async () => two.root.unmount());
  });

  it('floats a bubble as the popup and a panel at the edge', async () => {
    iamStore.setState({ token: 'jwt' } as never);
    const one = await render(<EmbeddedAgent app={chatAgent()} mode="bubble" />);
    expect(seen.floating.at(-1)!.defaultViewMode).toBe('floating-small');
    await act(async () => one.root.unmount());
    const two = await render(<EmbeddedAgent app={chatAgent()} mode="panel" />);
    expect(seen.floating.at(-1)!.defaultViewMode).toBe('panel');
    await act(async () => two.root.unmount());
  });

  it('runs the agent on Datalayer through the renderer, the workspace told to report what it does and says', async () => {
    iamStore.setState({ token: 'jwt' } as never);
    const app = chatAgent();
    const instance = {
      agentspecUid: 'app-1',
      deploymentUid: 'dep-1',
      version: 2,
    };
    const { root } = await render(
      <EmbeddedAgent app={app} mode="bubble" instance={instance} />,
    );
    expect(held()).toMatchObject({ app, target: 'datalayer', instance });
    // Its agent is the renderer's to launch and address (its session
    // endpoint): the floating chrome launches nothing of its own.
    expect(seen.runtimes).toHaveLength(0);
    // What the workspace reports reaches the chrome: its balloon and blink.
    const conversation = () => seen.floating.at(-1)!.conversation;
    expect(conversation()).toMatchObject({
      presence: 'idle',
      answering: false,
    });
    await act(async () => {
      held().onPresence('working');
      held().onSaying({
        saying: { id: 'm1', text: 'Your order left today.', more: false },
        answering: true,
      });
    });
    expect(conversation()).toMatchObject({
      presence: 'working',
      saying: { id: 'm1', text: 'Your order left today.' },
      answering: true,
    });
    await act(async () => root.unmount());
  });

  it('says why it cannot run on Datalayer for a visitor who is not signed in, and launches nothing', async () => {
    const { root } = await render(
      <EmbeddedAgent app={chatAgent()} mode="assistant" />,
    );
    const body = seen.floating.at(-1)!.conversation.body;
    const host = document.createElement('div');
    const shown = createRoot(host);
    await act(async () => shown.render(body));
    expect(host.textContent).toMatch(/embed token \(D-14\)/);
    expect(seen.renderer).toHaveLength(0);
    expect(seen.runtimes).toHaveLength(0);
    await act(async () => shown.unmount());
    await act(async () => root.unmount());
  });

  it('floats as the character alone for an agent’s address, as a visitor on its own runtime too', async () => {
    const app = chatAgent();
    const visitors = { url: 'https://run1.example/visitors', token: 'v' };
    const { root } = await render(
      <AgentFloating
        app={app}
        view="assistant"
        colorMode="light"
        themeOverrides={{}}
        instance={{ agentspecUid: 'app-1', deploymentUid: 'dep-1', version: 2 }}
        renderer={{
          pluginsOff: ['canvas'],
          datalayerVisitors: visitors as never,
        }}
      />,
    );
    expect(seen.floating.at(-1)!.defaultViewMode).toBe('assistant');
    // Signed out, a visitor talks to it on its own runtime: not refused.
    expect(held()).toMatchObject({
      app,
      target: 'datalayer',
      pluginsOff: ['canvas'],
      datalayerVisitors: visitors,
      hideChatHeader: true,
    });
    await act(async () => root.unmount());
  });

  it('runs on the host’s own agent-runtimes server, when it names one', async () => {
    const app = chatAgent();
    const { root } = await render(
      <EmbeddedAgent
        app={app}
        mode="panel"
        serverUrl="http://localhost:8765/"
      />,
    );
    expect(seen.floating.at(-1)!.defaultViewMode).toBe('panel');
    expect(held()).toMatchObject({
      app,
      target: 'local',
      serverUrl: 'http://localhost:8765/',
    });
    await act(async () => root.unmount());
  });

  it('draws an inline agent with the renderer, on the host’s server when it names one', async () => {
    const one = await render(<EmbeddedAgent app={chatAgent()} mode="inline" />);
    expect(seen.renderer.at(-1)!.target).toBe('datalayer');
    await act(async () => one.root.unmount());
    const two = await render(
      <EmbeddedAgent
        app={chatAgent()}
        mode="inline"
        serverUrl="http://localhost:8765"
      />,
    );
    expect(seen.renderer.at(-1)).toMatchObject({
      target: 'local',
      serverUrl: 'http://localhost:8765',
    });
    await act(async () => two.root.unmount());
  });

  it('speaks to the host’s server with the visit’s embed token, and never hands it to a Datalayer runtime', async () => {
    const hosted = await render(
      <EmbeddedAgent
        app={chatAgent()}
        mode="inline"
        serverUrl="http://localhost:8765"
        embedToken="embed-token-of-the-visit"
      />,
    );
    expect(seen.renderer.at(-1)).toMatchObject({
      target: 'local',
      embedToken: 'embed-token-of-the-visit',
    });
    await act(async () => hosted.root.unmount());
    const datalayer = await render(
      <EmbeddedAgent
        app={chatAgent()}
        mode="inline"
        embedToken="embed-token-of-the-visit"
      />,
    );
    expect(seen.renderer.at(-1)!.target).toBe('datalayer');
    expect(seen.renderer.at(-1)!.embedToken).toBeUndefined();
    await act(async () => datalayer.root.unmount());
  });

  it('wears the agent’s accent, or the host’s, and the host’s face', async () => {
    const { container, root } = await render(
      <EmbeddedAgent
        app={chatAgent(a => {
          a.interface.accent = 'rose';
        })}
        mode="inline"
        colorMode="light"
        font="Georgia, serif"
      />,
    );
    const themed = container.querySelector(
      '[data-datalayer-theme-scope]',
    ) as HTMLElement;
    expect(themed.style.getPropertyValue('--theme-accent')).toBeTruthy();
    const rose = themed.style.getPropertyValue('--theme-accent');
    expect(themed.style.getPropertyValue('--fontStack-sansSerif')).toBe(
      'Georgia, serif',
    );
    await act(async () => root.unmount());
    const other = await render(
      <EmbeddedAgent
        app={chatAgent()}
        mode="inline"
        accent="violet"
        colorMode="light"
      />,
    );
    const violet = (
      other.container.querySelector(
        '[data-datalayer-theme-scope]',
      ) as HTMLElement
    ).style.getPropertyValue('--theme-accent');
    expect(violet).not.toBe(rose);
    await act(async () => other.root.unmount());
  });
});

describe('the element', () => {
  const Element = defineDatalayerAgentElement({
    scriptUrl: 'https://datalayer.app/embed/datalayer-agent.js',
  });

  it('is defined once, as datalayer-agent', () => {
    expect(customElements.get('datalayer-agent')).toBe(Element);
    expect(defineDatalayerAgentElement()).toBe(Element);
  });

  it('takes what the page passes and offers, and tells it what the agent said', async () => {
    iamStore.setState({ token: 'jwt' } as never);
    const element = document.createElement('datalayer-agent') as HTMLElement & {
      context: Record<string, unknown>;
      functions: Record<string, unknown>;
    };
    element.innerHTML = `<script type="application/yaml">
schema: agent/v1
id: shop-help
name: Shop help
kind: chat
extends: support-agent
rules:
  - action: Read what the page says
    applies_to: host_context
    behaviour: do_it
deployment:
  embedded:
    host:
      context: [user]
</script>`;
    element.context = { user: 'Ana' };
    const messages: unknown[] = [];
    element.addEventListener('message', event =>
      messages.push((event as CustomEvent).detail),
    );
    await act(async () => {
      document.body.appendChild(element);
    });
    await settle();
    const renderer = seen.renderer.at(-1)!;
    // The host's tools reach its agent through a plugin of the renderer's.
    expect(renderer.plugins).toHaveLength(1);
    expect(element.context).toEqual({ user: 'Ana' });
    await act(async () => {
      renderer.onSaying({
        saying: {
          id: 'm1',
          text: 'Hello Ana',
          markdown: 'Hello **Ana**',
          more: false,
        },
        answering: true,
      });
      renderer.onPresence('thinking');
      renderer.onPresence('idle');
      // Said once.
      renderer.onPresence('idle');
    });
    expect(messages).toEqual([{ id: 'm1', text: 'Hello **Ana**' }]);
    element.remove();
  });

  it('sends the token the host signed naming its user with every run, when the agent takes only that', async () => {
    iamStore.setState({ token: 'jwt' } as never);
    const element = document.createElement('datalayer-agent') as HTMLElement & {
      userToken: string;
    };
    element.innerHTML = `<script type="application/yaml">
schema: agent/v1
id: shop-orders
name: Shop orders
kind: chat
extends: support-agent
rules:
  - action: Read what the page says
    applies_to: host_context
    behaviour: do_it
deployment:
  embedded:
    host:
      context: [user]
      user: signed
</script>`;
    element.setAttribute('user-token', 'signed.by.host');
    await act(async () => {
      document.body.appendChild(element);
    });
    await settle();
    const drawn = seen.renderer.length;
    const renderer = seen.renderer.at(-1)!;
    // The host's tools, and who its user is.
    expect(renderer.plugins).toHaveLength(2);
    const plugin = renderer.plugins[1] as unknown as {
      contributes: Array<{ value: { props: () => unknown } }>;
    };
    const props = () => plugin.contributes[0].value.props();
    expect(props()).toEqual({ agent: { user_token: 'signed.by.host' } });
    // A new one goes with the next run, and nothing is drawn again for it.
    element.userToken = 'renewed.by.host';
    await settle();
    expect(seen.renderer.length).toBe(drawn);
    expect(props()).toEqual({ agent: { user_token: 'renewed.by.host' } });
    expect(element.getAttribute('user-token')).toBe('renewed.by.host');
    element.userToken = '';
    expect(props()).toEqual({});
    element.remove();
  });

  it('draws an Agentspec written in it, in its shadow root, in the mode its spec says', async () => {
    iamStore.setState({ token: 'jwt' } as never);
    const element = document.createElement('datalayer-agent');
    element.innerHTML = `<script type="application/yaml">
schema: agent/v1
id: support-desk
name: Support Desk
kind: chat
extends: support-agent
interface:
  accent: sun
  avatar: cat
deployment:
  embedded:
    mode: assistant
</script>`;
    await act(async () => {
      document.body.appendChild(element);
    });
    await settle();
    const shadow = element.shadowRoot!;
    expect(element.getAttribute('data-embed-mode')).toBe('assistant');
    expect(shadow.querySelector('link')?.getAttribute('href')).toBe(
      'https://datalayer.app/embed/datalayer-agent.css',
    );
    expect(shadow.querySelector('style')?.textContent).toContain(
      'all: initial',
    );
    expect(shadow.querySelector('.datalayer-agent-portal')).not.toBeNull();
    expect(seen.floating.at(-1)).toMatchObject({
      defaultViewMode: 'assistant',
      assistantCharacter: { id: 'cat' },
    });
    // The spec's accent inside the conversation, where the chat sets its
    // theme again.
    expect(held().themeOverrides.light).toEqual(
      themeAccentVars('sun', 'light'),
    );
    // Nothing of it in the page's own tree, and nothing of its theme on the
    // page: no tokens on the host's <body>, no portal root of its own there.
    expect(document.body.querySelector('[data-testid="floating"]')).toBeNull();
    expect(document.body.style.getPropertyValue('--theme-accent')).toBe('');
    expect(document.body.getAttribute('data-color-mode')).toBeNull();
    expect(document.getElementById('__primerPortalRoot__')).toBeNull();
    expect(
      (
        shadow.querySelector('[data-datalayer-theme-scope]') as HTMLElement
      ).style.getPropertyValue('--theme-accent'),
    ).toBeTruthy();
    // The host's attribute wins over the spec's mode.
    await act(async () => element.setAttribute('mode', 'bubble'));
    await settle();
    expect(seen.floating.at(-1)!.defaultViewMode).toBe('floating-small');
    await act(async () => element.remove());
  });

  it('says an avatar nothing contributes, in place', async () => {
    const element = document.createElement('datalayer-agent');
    element.innerHTML =
      '<script type="application/json">{"id":"a","name":"A","kind":"chat","extends":"x","interface":{"avatar":"owl"},"deployment":{"embedded":{"mode":"assistant"}}}</script>';
    await act(async () => {
      document.body.appendChild(element);
    });
    await settle();
    expect(element.getAttribute('data-embed-mode')).toBe('inline');
    expect(element.shadowRoot!.textContent).toContain(
      'This agent names the avatar “owl”, which nothing enabled here draws',
    );
    expect(seen.floating).toHaveLength(0);
    await act(async () => element.remove());
  });

  it('says what is wrong with an attribute, in place', async () => {
    const element = document.createElement('datalayer-agent');
    element.setAttribute('mode', 'popup');
    element.innerHTML =
      '<script type="application/json">{"id":"a","name":"A","kind":"chat","extends":"x"}</script>';
    await act(async () => {
      document.body.appendChild(element);
    });
    await settle();
    expect(element.shadowRoot!.textContent).toContain(
      '"popup" is not a mode; it is inline, bubble, panel or assistant.',
    );
    await act(async () => element.remove());
  });

  it('reads the agent in the language its host says, and refuses one that is none', async () => {
    iamStore.setState({ token: 'jwt' } as never);
    const element = document.createElement('datalayer-agent');
    element.setAttribute('mode', 'inline');
    element.setAttribute('language', 'fr');
    element.innerHTML =
      '<script type="application/json">{"id":"a","name":"Support Desk","kind":"chat","extends":"x"}</script>';
    await act(async () => {
      document.body.appendChild(element);
    });
    await settle();
    expect(seen.renderer.at(-1)!.language).toBe('fr');
    // Floating, its button says so in the language too.
    await act(async () => element.setAttribute('mode', 'bubble'));
    await settle();
    expect(seen.floating.at(-1)!.buttonTooltip).toBe('Parler à Support Desk');
    await act(async () => element.setAttribute('language', 'French'));
    await settle();
    expect(element.shadowRoot!.textContent).toContain(
      '"French" is not a language as BCP 47 tags it, such as fr or pt-BR.',
    );
    await act(async () => element.remove());
  });

  it('frames a decision named by its id, as before', async () => {
    const element = document.createElement('datalayer-agent');
    element.setAttribute('agent', ULID);
    await act(async () => {
      document.body.appendChild(element);
    });
    await settle();
    const frame = element.shadowRoot!.querySelector('iframe')!;
    expect(frame.getAttribute('src')).toBe(
      `https://datalayer.app/public/agents/${ULID}/run?embed=1`,
    );
    // The visitor's language, told to the framed page.
    await act(async () => element.setAttribute('language', 'pt-BR'));
    await settle();
    expect(
      element.shadowRoot!.querySelector('iframe')!.getAttribute('src'),
    ).toBe(
      `https://datalayer.app/public/agents/${ULID}/run?embed=1&language=pt-BR`,
    );
    await act(async () => element.remove());
  });

  /** ai-agents' answer for a public address that runs now, whoever's ai-agents is asked. */
  const KEPT = 'https://run1.datalayer.run/jupyter/server/pool/kept-1';
  const runningAt = () =>
    vi.fn(async (url: string) => {
      expect(url).toMatch(
        /\/api\/ai-agents\/v1\/agents\/deployments\/at\/marketer-demo$/,
      );
      return new Response(
        JSON.stringify({
          success: true,
          spec: {},
          deployment: { agentspec_name: 'Marketer' },
          session: { opens: true },
          running: true,
          always_on_runtime: { url: `${KEPT}/`, agent_id: 'marketer-demo' },
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      );
    });

  it('talks to a public agent without a token as a visitor, on its own runtime, in every mode', async () => {
    // Nobody signed in: the visitor's token is the chat's to mint.
    for (const mode of ['inline', 'bubble', 'panel', 'assistant'] as const) {
      seen.renderer.length = 0;
      seen.floating.length = 0;
      const asked = runningAt();
      vi.stubGlobal('fetch', asked);
      const element = document.createElement('datalayer-agent');
      element.setAttribute('agent', 'marketer-demo');
      element.setAttribute('api', 'https://run1.datalayer.run');
      element.setAttribute('mode', mode);
      await act(async () => {
        document.body.appendChild(element);
      });
      await settle();
      expect(element.getAttribute('data-embed-mode')).toBe(mode);
      expect(element.shadowRoot!.querySelector('iframe')).toBeNull();
      const props = mode === 'inline' ? seen.renderer.at(-1)! : held();
      expect(props).toMatchObject({
        target: 'datalayer',
        datalayerVisitors: {
          url: KEPT,
          app: 'at:marketer-demo',
          inferenceUrl: 'https://run1.datalayer.run',
        },
      });
      expect(props.app.id).toBe('marketer-demo');
      // Nothing launched: no runtime asked of anybody.
      expect(seen.runtimes).toHaveLength(0);
      await act(async () => element.remove());
    }
  });

  it('does not draw, and starts nothing for, a public agent that is not running: its sentence is said', async () => {
    const asked = vi.fn(
      async () =>
        new Response(
          JSON.stringify({
            success: true,
            spec: {},
            running: false,
            session: {
              opens: false,
              reason: 'Marketer is not running: only its owner starts it.',
            },
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        ),
    );
    vi.stubGlobal('fetch', asked);
    seen.renderer.length = 0;
    const element = document.createElement('datalayer-agent');
    element.setAttribute('agent', 'marketer-demo');
    await act(async () => {
      document.body.appendChild(element);
    });
    await settle();
    expect(element.shadowRoot!.textContent).toContain(
      'Marketer is not running: only its owner starts it.',
    );
    expect(seen.renderer).toHaveLength(0);
    expect(seen.runtimes).toHaveLength(0);
    expect(asked).toHaveBeenCalledTimes(1);
    await act(async () => element.remove());
  });

  it('asks the AI plane for a visitor’s address and token when the snippet names no api, the platform’s configuration over it, api over both', async () => {
    // A bare <datalayer-agent agent="…">: ai-agents and ai-inference are on the
    // AI plane (run1); a bundle that asked prod1 for the visitor's token got
    // "Failed to fetch".
    const configuration = coreStore.getState().configuration;
    const visitorsOf = async (attributes: Record<string, string>) => {
      seen.renderer.length = 0;
      const asked = runningAt();
      vi.stubGlobal('fetch', asked);
      const element = document.createElement('datalayer-agent');
      element.setAttribute('agent', 'marketer-demo');
      for (const [name, value] of Object.entries(attributes)) {
        element.setAttribute(name, value);
      }
      await act(async () => {
        document.body.appendChild(element);
      });
      await settle();
      const props = seen.renderer.at(-1)!;
      await act(async () => element.remove());
      return {
        asked: String(asked.mock.calls[0][0]).split('/api/ai-agents')[0],
        ...props.datalayerVisitors,
      };
    };
    try {
      expect(await visitorsOf({})).toEqual({
        asked: 'https://run1.datalayer.run',
        url: KEPT,
        app: 'at:marketer-demo',
        inferenceUrl: 'https://run1.datalayer.run',
      });
      // The platform's configuration, when the page says it.
      coreStore.setState({
        configuration: {
          ...configuration,
          aiAgentsUrl: 'https://agents.example/',
          aiInferenceUrl: 'https://inference.example/',
        },
      } as never);
      expect(await visitorsOf({})).toEqual({
        asked: 'https://agents.example',
        url: KEPT,
        app: 'at:marketer-demo',
        inferenceUrl: 'https://inference.example',
      });
      // `api` over both.
      expect(await visitorsOf({ api: 'https://own.example/' })).toEqual({
        asked: 'https://own.example',
        url: KEPT,
        app: 'at:marketer-demo',
        inferenceUrl: 'https://own.example',
      });
    } finally {
      coreStore.setState({ configuration } as never);
    }
  });

  it('says, before anything is drawn, that no agent is at an address a visitor may not reach, the token it takes in the console', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined);
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string) => {
        expect(url).toBe(
          'https://run1.datalayer.run/api/ai-agents/v1/agents/deployments/at/private-desk',
        );
        return new Response(
          JSON.stringify({ detail: 'No agent is at this address.' }),
          { status: 404, headers: { 'Content-Type': 'application/json' } },
        );
      }),
    );
    const element = document.createElement('datalayer-agent');
    element.setAttribute('agent', 'private-desk');
    element.setAttribute('api', 'https://run1.datalayer.run/');
    element.setAttribute('mode', 'bubble');
    await act(async () => {
      document.body.appendChild(element);
    });
    await settle();
    // The sentence said, not the shadow root's text: its stylesheet is in it too.
    expect(
      element.shadowRoot!.querySelector('.datalayer-agent-missing')
        ?.textContent,
    ).toBe('No agent is at this address.');
    expect(
      element.shadowRoot!.querySelector('.datalayer-agent-said'),
    ).toBeNull();
    // The detail is the developer's.
    expect(warn).toHaveBeenCalledWith(
      'datalayer-agent: No agent is at this address. Embedded for a visitor it refuses, it takes its embed token (the "token" attribute).',
    );
    warn.mockRestore();
    expect(seen.renderer).toHaveLength(0);
    expect(seen.floating).toHaveLength(0);
    await act(async () => element.remove());
  });

  it('asks for the app, or a spec, when given neither', async () => {
    const element = document.createElement('datalayer-agent');
    await act(async () => {
      document.body.appendChild(element);
    });
    await settle();
    expect(element.shadowRoot!.textContent).toContain(
      'the "agent" attribute names the agent to show',
    );
    await act(async () => element.remove());
  });
});

describe('reading an agent on Datalayer with its token', () => {
  const answer = (model: unknown, status = 200) =>
    vi.fn(
      async () =>
        new Response(
          JSON.stringify({ app: { model_s: JSON.stringify(model) } }),
          {
            status,
          },
        ),
    ) as unknown as typeof fetch;

  /** A token as Spacer issues one: its claims readable, its signature the services'. */
  const tokenNaming = (claims: Record<string, unknown>) =>
    [
      'eyJhbGciOiJIUzI1NiJ9',
      btoa(JSON.stringify(claims))
        .replace(/=+$/, '')
        .replace(/\+/g, '-')
        .replace(/\//g, '_'),
      'signature',
    ].join('.');

  it('draws a chat from its spec, and frames a decision', async () => {
    const spec = dumpAgentspec(chatAgent());
    const chat = await readEmbeddedAgent({
      api: 'https://core1.datalayer.run/',
      origin: 'https://datalayer.app',
      app: '01M',
      token: tokenNaming({ agentspec_uid: '01M', deployment_uid: '01DEP' }),
      fetcher: answer({ spec }),
    });
    expect(chat.kind).toBe('spec');
    const decision = await readEmbeddedAgent({
      api: 'https://core1.datalayer.run',
      origin: 'https://datalayer.app',
      app: '01M',
      token: 't',
      fetcher: answer({ spec: { ...spec, kind: 'decision' } }),
    });
    expect(decision).toEqual({
      kind: 'frame',
      src: 'https://datalayer.app/public/agents/01M/run?embed=1#token=t',
    });
  });

  it('runs the deployment its token names, and refuses a token naming none', async () => {
    expect(
      embedTokenDeployment(tokenNaming({ deployment_uid: '01K?>_dep' })),
    ).toBe('01K?>_dep');
    expect(embedTokenDeployment(tokenNaming({ agentspec_uid: '01M' }))).toBe(
      undefined,
    );
    expect(embedTokenDeployment('not-a-token')).toBe(undefined);
    expect(embedTokenDeployment('a.%%%.b')).toBe(undefined);
    expect(EMBED_ATTRIBUTES).not.toHaveProperty('deployment');
    const refused = await readEmbeddedAgent({
      api: 'https://core1.datalayer.run',
      origin: 'https://datalayer.app',
      app: '01M',
      token: tokenNaming({ agentspec_uid: '01M' }),
      fetcher: answer({ spec: dumpAgentspec(chatAgent()) }),
    });
    expect(refused).toEqual({
      kind: 'said',
      text: EMBED_TOKEN_NAMES_NO_DEPLOYMENT,
    });
  });

  it('says the token lapsed, so that the host hands over a new one', async () => {
    const lapsed = await readEmbeddedAgent({
      api: 'https://core1.datalayer.run',
      origin: 'https://datalayer.app',
      app: '01M',
      token: 't',
      fetcher: answer({}, 401),
    });
    expect(lapsed).toMatchObject({ kind: 'said', expired: true });
  });

  it('reads an Agentspec as YAML or JSON, indented as a page indents it', () => {
    expect(
      agentspecOfText(
        '\n      id: a\n      name: A\n      kind: chat\n      agent: x\n    ',
      ).name,
    ).toBe('A');
    expect(
      agentspecOfText('{"id":"a","name":"A","kind":"widget","extends":"x"}')
        .kind,
    ).toBe('widget');
    expect(frameSrcOf('https://datalayer.app/', 'a b', 'x')).toBe(
      'https://datalayer.app/public/agents/a%20b/run?embed=1#token=x',
    );
    // The language goes in the query, the token stays in the fragment.
    expect(
      frameInLanguage(frameSrcOf('https://datalayer.app', 'a', 'x'), 'fr'),
    ).toBe(
      'https://datalayer.app/public/agents/a/run?embed=1&language=fr#token=x',
    );
  });

  it('refuses an empty Agentspec, and one without an id', () => {
    expect(() => agentspecOfText('  ')).toThrow('the Agentspec is empty');
    expect(() => agentspecOfText('name: A\nkind: chat\n')).toThrow(
      'the Agentspec names no agent',
    );
    // An agent that extends none answers as itself.
    expect(agentspecOfText('id: a\nname: A\nkind: chat\n').id).toBe('a');
  });
});
