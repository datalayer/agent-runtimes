/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * `<datalayer-agent>`'s attributes, read without a DOM:
 * the four modes and the chat each floats in, what the host may
 * override and in what order, the snippet the *Deploy* tab copies, and the
 * theme the element carries inside.
 */

import { describe, expect, it } from 'vitest';
import { adoptPropertiesSetEarly } from '@datalayer/reactor/embed';
import {
  getThemeConfig,
  themeAccentVars,
  agentControlsCss,
  agentFontFamily,
  agentThemeStyles,
} from '@datalayer/primer-addons';
import { DEFAULT_VOICE, emptyAgentspec } from '../agents/agentspec';
import type { AgentVoiceSpec } from '../../types/agentspecs';
import {
  EMBED_MICROPHONE_NOTE,
  EMBED_OBSERVED_ATTRIBUTES,
  EmbedAttributeError,
  checkedFont,
  embedListens,
  embedLookOf,
  embedSnippetOf,
  floatingViewOf,
  inlineHeightOf,
  languageOf,
  EMBED_PROPERTIES,
} from '../embed/embedConfig';
import {
  embedShadowCss,
  embedThemeOverrides,
  embedThemeStyles,
} from '../embed/embedTheme';

const app = (() => {
  const spec = emptyAgentspec('chat');
  spec.interface.accent = 'sky';
  spec.deployment = { embedded: { mode: 'assistant', origins: [] } };
  return spec;
})();

describe('the four modes', () => {
  it('float the chat as a popup, a panel or the assistant; inline floats nothing', () => {
    expect(floatingViewOf('bubble')).toBe('floating-small');
    expect(floatingViewOf('panel')).toBe('panel');
    expect(floatingViewOf('assistant')).toBe('assistant');
    expect(floatingViewOf('inline')).toBeUndefined();
  });

  it('are the Agentspec’s unless the host says otherwise, then inline', () => {
    expect(embedLookOf({ attributes: {} }, app).mode).toBe('assistant');
    expect(embedLookOf({ attributes: { mode: 'panel' } }, app).mode).toBe(
      'panel',
    );
    expect(embedLookOf({ attributes: {} }, emptyAgentspec()).mode).toBe(
      'inline',
    );
  });

  it('refuse a mode that is not one, in a sentence', () => {
    expect(() => embedLookOf({ attributes: { mode: 'popup' } }, app)).toThrow(
      new EmbedAttributeError(
        'datalayer-agent: "popup" is not a mode; it is inline, bubble, panel or assistant.',
      ),
    );
  });
});

describe('what the host overrides', () => {
  it('is the accent, the face and the mode: attribute, then CSS variable, then the agent', () => {
    expect(embedLookOf({ attributes: {} }, app)).toEqual({
      mode: 'assistant',
      accent: 'sky',
      colorMode: 'auto',
      font: '',
      variant: 'agent',
    });
    expect(
      embedLookOf(
        {
          attributes: {},
          variables: { accent: 'rose', theme: 'dark', font: 'Georgia, serif' },
        },
        app,
      ),
    ).toMatchObject({
      accent: 'rose',
      colorMode: 'dark',
      font: 'Georgia, serif',
    });
    expect(
      embedLookOf(
        {
          attributes: { accent: 'violet', theme: 'light', font: 'Inter' },
          variables: { accent: 'rose', theme: 'dark', font: 'Georgia, serif' },
        },
        app,
      ),
    ).toMatchObject({ accent: 'violet', colorMode: 'light', font: 'Inter' });
  });

  it('is the theme the agent names, its mode below the host’s', () => {
    const themed = {
      ...app,
      interface: {
        ...app.interface,
        theme: { variant: 'earth', mode: 'dark' },
      },
    } as typeof app;
    expect(embedLookOf({ attributes: {} }, themed)).toMatchObject({
      variant: 'earth',
      colorMode: 'dark',
    });
    expect(
      embedLookOf({ attributes: { theme: 'light' } }, themed),
    ).toMatchObject({ variant: 'earth', colorMode: 'light' });
  });

  it('names no accent when neither the host nor the agent does: the theme’s own colours', () => {
    const plain = {
      ...app,
      interface: { ...app.interface, accent: undefined },
    } as typeof app;
    expect(embedLookOf({ attributes: {} }, plain).accent).toBeUndefined();
    const earth = getThemeConfig('earth').themeStyles;
    expect(
      embedThemeStyles({ accent: undefined, variant: 'earth' }).light,
    ).toEqual(earth.light);
    expect(
      embedThemeOverrides({ accent: undefined, variant: 'earth' }),
    ).toEqual({ light: {}, dark: {} });
  });

  it('refuses an accent that is not one of the six, and a font that is not a family', () => {
    expect(() => embedLookOf({ attributes: { accent: 'red' } }, app)).toThrow(
      /"red" is not an accent; it is green, rose, sky, lime, sun or violet/,
    );
    expect(() => checkedFont('x; } body { display: none')).toThrow(
      EmbedAttributeError,
    );
    expect(() => checkedFont('url(https://evil)')).toThrow(EmbedAttributeError);
    expect(checkedFont(' "Helvetica Neue", Arial, sans-serif ')).toBe(
      '"Helvetica Neue", Arial, sans-serif',
    );
  });

  it('gives an inline agent a height, never less than a usable one', () => {
    expect(inlineHeightOf(null)).toBe(640);
    expect(inlineHeightOf('900')).toBe(900);
    expect(inlineHeightOf('20')).toBe(640);
  });

  it('watches every attribute it reads', () => {
    expect(EMBED_OBSERVED_ATTRIBUTES).toEqual(
      expect.arrayContaining([
        'agent',
        'origin',
        'token',
        'spec',
        'mode',
        'accent',
        'theme',
        'font',
        'server',
        'api',
        'height',
        'language',
        'user-token',
      ]),
    );
  });

  it('takes the visitor’s language as BCP 47 tags it, and refuses another', () => {
    expect(languageOf(null)).toBeUndefined();
    expect(languageOf(' ')).toBeUndefined();
    expect(languageOf('fr')).toBe('fr');
    expect(languageOf('pt-BR')).toBe('pt-BR');
    expect(() => languageOf('French')).toThrow(EmbedAttributeError);
    expect(() => languageOf('fr_FR')).toThrow(/BCP 47/);
  });
});

describe('the snippet', () => {
  it('is one script tag and one element', () => {
    expect(
      embedSnippetOf({
        origin: 'https://datalayer.app/',
        agent: '01M',
        mode: 'assistant',
      }),
    ).toBe(
      '<script src="https://datalayer.app/embed/datalayer-agent.js" async></script>\n' +
        '<datalayer-agent agent="01M" origin="https://datalayer.app" mode="assistant"></datalayer-agent>',
    );
  });

  it('carries a private agent’s token, and the host’s look, escaped', () => {
    const snippet = embedSnippetOf({
      origin: 'https://datalayer.app',
      agent: '01M',
      token: 'eyJ"<x>',
      accent: 'sun',
      theme: 'dark',
      font: '"Helvetica Neue", sans-serif',
    });
    expect(snippet).toContain(' accent="sun" theme="dark"');
    expect(snippet).toContain(' font="&quot;Helvetica Neue&quot;, sans-serif"');
    expect(snippet).toContain(' token="eyJ&quot;&lt;x&gt;"');
  });
});

describe('an agent that listens, embedded', () => {
  it('says in its snippet that the page must allow the microphone', () => {
    const snippet = embedSnippetOf({
      origin: 'https://datalayer.app',
      agent: '01M',
      listens: true,
    });
    expect(snippet.split('\n')[0]).toBe(EMBED_MICROPHONE_NOTE);
    expect(EMBED_MICROPHONE_NOTE).toContain('microphone=(self)');
    expect(
      embedSnippetOf({ origin: 'https://datalayer.app', agent: '01M' }),
    ).not.toContain('Permissions-Policy');
  });

  it('listens when its voice is on and its input is not off', () => {
    const spec = emptyAgentspec('chat');
    const voiced = (voice: Partial<AgentVoiceSpec>) => ({
      voice: { ...DEFAULT_VOICE, ...voice },
    });
    expect(embedListens(spec)).toBe(false);
    expect(embedListens(voiced({ enabled: true }))).toBe(true);
    expect(embedListens(voiced({ enabled: true, input: 'off' }))).toBe(false);
  });
});

describe('the theme inside the element', () => {
  it('is the agent theme with the agent’s accent, in both modes', () => {
    const styles = embedThemeStyles({ accent: 'violet' }) as {
      light: Record<string, string>;
      dark: Record<string, string>;
      css?: string;
    };
    expect(styles.light).toMatchObject(themeAccentVars('violet', 'light'));
    expect(styles.dark).toMatchObject(themeAccentVars('violet', 'dark'));
    expect(styles.css).toBe(agentThemeStyles.css);
  });

  it('is the theme the agent names, with its accent over it', () => {
    const styles = embedThemeStyles({ accent: 'violet', variant: 'earth' }) as {
      light: Record<string, string>;
      css?: string;
    };
    const earth = getThemeConfig('earth').themeStyles;
    expect(styles.light).toEqual({
      ...(earth.light as Record<string, string>),
      ...themeAccentVars('violet', 'light'),
    });
    expect(styles.css).toBe(earth.css);
    expect(embedThemeOverrides({ accent: 'violet', variant: 'earth' })).toEqual(
      {
        light: themeAccentVars('violet', 'light'),
        dark: themeAccentVars('violet', 'dark'),
      },
    );
  });

  it('takes the host’s face wherever the theme names its own', () => {
    const styles = embedThemeStyles({
      accent: 'green',
      font: 'Georgia, serif',
    }) as { light: Record<string, string> };
    const values = Object.values(styles.light).filter(
      value => typeof value === 'string',
    );
    expect(values.some(value => value.includes(agentFontFamily))).toBe(false);
    expect(styles.light['--fontStack-sansSerif']).toBe('Georgia, serif');
    expect(styles.light['--text-title-shorthand-medium']).toContain(
      'Georgia, serif',
    );
  });

  it('resets what the host page would pass down, and scopes the theme’s controls to its element', () => {
    const css = embedShadowCss(agentThemeStyles.css);
    expect(css).toContain(':host {\n  all: initial;');
    expect(css).toContain(
      '@scope ([data-datalayer-theme-scope]) to ([data-datalayer-theme-scope]:not([data-datalayer-theme-scope]))',
    );
    expect(css).toContain(agentControlsCss.trim().split('\n')[0]);
    // A floating mode takes no room in the page.
    expect(css).toContain(':host(:not([data-embed-mode="inline"]))');
  });
});

describe('properties a page sets before the element is defined', () => {
  it('hands them to the class setters, which an own property shadowed', () => {
    const offered: Record<string, unknown> = {};
    let passed: unknown = undefined;
    class Element {
      get functions() {
        return offered;
      }
      set functions(value: Record<string, unknown>) {
        Object.assign(offered, value);
      }
      get context() {
        return passed;
      }
      set context(value: unknown) {
        passed = value;
      }
    }
    // What a page does before the module defines the element: plain
    // properties on the object, which hide the accessors of its class.
    const element = Object.create(Element.prototype) as Record<string, unknown>;
    const openTicket = () => ({ ticket: 1 });
    Object.defineProperty(element, 'functions', {
      value: { open_ticket: openTicket },
      writable: true,
      configurable: true,
      enumerable: true,
    });
    Object.defineProperty(element, 'context', {
      value: { user: { name: 'Ada' } },
      writable: true,
      configurable: true,
      enumerable: true,
    });
    expect(Object.keys(offered)).toEqual([]);

    expect(adoptPropertiesSetEarly(element, EMBED_PROPERTIES)).toEqual([
      'context',
      'functions',
    ]);

    expect(Object.getOwnPropertyNames(element)).toEqual([]);
    expect(offered).toEqual({ open_ticket: openTicket });
    expect(passed).toEqual({ user: { name: 'Ada' } });
  });

  it('leaves an element nothing was set on as it is', () => {
    expect(adoptPropertiesSetEarly({}, EMBED_PROPERTIES)).toEqual([]);
  });
});
