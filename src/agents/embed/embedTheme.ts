/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The `agent` theme, carried inside the embed.
 *
 * The element draws the agent in a shadow root: the host's styles do
 * not reach in, and the agent's do not reach out. The theme travels
 * with it as CSS custom properties, set on the theme provider's own element
 * inside that root — the `agent` theme's, with the agent's accent over
 * it — and the theme's own stylesheet (its controls as pills) is
 * written into the root, scoped to that element, since a stylesheet in the
 * host's `<head>` does not cross into a shadow tree.
 *
 * What a host may change is three things, and nothing else needs changing
 * for it to look at home: the accent, the face and the mode. The face is
 * swapped wherever the theme names its own (`agentFontFamily`): the body, the
 * font stacks and every font shorthand.
 *
 * @module agents/embed/embedTheme
 */

import type { CSSProperties } from 'react';
import {
  getThemeConfig,
  agentFontFamily,
  scopeThemeCss,
  THEME_SCOPE_ATTRIBUTE,
  themeAccentVars,
  type ThemeStyles,
} from '@datalayer/primer-addons';
import type { AgentAccent, AgentThemeVariant } from '../../types/agentspecs';
import type { ThemeOverrides } from '../../types/chat';

/** One mode's properties, with the theme's face replaced by the host's. */
function withFace(
  styles: Record<string, unknown>,
  font: string,
  own: string,
): Record<string, unknown> {
  if (!font || !own) {
    return styles;
  }
  return Object.fromEntries(
    Object.entries(styles).map(([name, value]) => [
      name,
      typeof value === 'string' ? value.split(own).join(font) : value,
    ]),
  );
}

/** The face a theme names in a mode: `agent`'s own, or the theme's `fontFamily`. */
function faceOf(
  variant: AgentThemeVariant,
  styles: Record<string, unknown>,
): string {
  if (variant === 'agent') {
    return agentFontFamily;
  }
  return typeof styles.fontFamily === 'string' ? styles.fontFamily : '';
}

/**
 * The accent over a theme, whichever theme (every theme since
 * 2026-10-07); none when neither the agent nor the host names one —
 * the theme's own colours.
 */
const accentOver = (
  accent: AgentAccent | undefined,
  which: 'light' | 'dark',
): Record<string, string> => (accent ? themeAccentVars(accent, which) : {});

/**
 * The theme as the embed wears it — `agent`, or the one the agent
 * names — with the agent's accent over it in both modes,
 * and the host's face when it named one.
 */
export function embedThemeStyles({
  accent,
  font = '',
  variant = 'agent',
}: {
  accent?: AgentAccent;
  font?: string;
  variant?: AgentThemeVariant;
}): ThemeStyles {
  const base = getThemeConfig(variant).themeStyles;
  const mode = (which: 'light' | 'dark') => {
    const theme = base[which] as Record<string, unknown>;
    return withFace(
      { ...theme, ...accentOver(accent, which) },
      font,
      faceOf(variant, theme),
    ) as CSSProperties;
  };
  return {
    ...base,
    light: mode('light'),
    dark: mode('dark'),
  };
}

/**
 * The same accent and face laid over the conversation's own theme:
 * the chat sets its theme again inside it, which would put the
 * theme's colours and face back over what the embed set around it. The
 * accent's properties in each mode (over any theme), and, when the host
 * named a face, every property of the theme that names its own.
 */
export function embedThemeOverrides({
  accent,
  font = '',
  variant = 'agent',
}: {
  accent?: AgentAccent;
  font?: string;
  variant?: AgentThemeVariant;
}): ThemeOverrides {
  const base = getThemeConfig(variant).themeStyles;
  const mode = (which: 'light' | 'dark'): Record<string, string> => {
    const theme = base[which] as Record<string, unknown>;
    const faced = Object.fromEntries(
      Object.entries(withFace(theme, font, faceOf(variant, theme))).filter(
        ([name, value]) => typeof value === 'string' && value !== theme[name],
      ),
    ) as Record<string, string>;
    return { ...faced, ...accentOver(accent, which) };
  };
  return { light: mode('light'), dark: mode('dark') };
}

/**
 * The element's own stylesheet, written into its shadow root.
 *
 * `all: initial` on the host: nothing the host page sets — a font, a colour,
 * a line height, a text alignment — is inherited by the agent. The
 * theme's custom properties are set again inside, on the provider's element,
 * so a host's variable of the same name never reaches what the agent
 * draws. A floating mode takes no room in the page: what it draws is fixed to
 * the viewport.
 *
 * With the theme's own stylesheet, scoped to the provider's element in this
 * root.
 */
export function embedShadowCss(themeCss?: string): string {
  const own = `
:host {
  all: initial;
  display: block;
  position: relative;
  width: 100%;
}
:host([hidden]) {
  display: none;
}
:host(:not([data-embed-mode="inline"])) {
  width: 0;
  height: 0;
}
.datalayer-agent-root,
.datalayer-agent-portal {
  font-family: var(--fontStack-sansSerif, system-ui, sans-serif);
}
.datalayer-agent-said {
  font: 14px/1.5 system-ui, sans-serif;
  padding: 12px 16px;
  border: 1px solid #d0d7de;
  border-radius: 12px;
  color: #1f2328;
  background: #ffffff;
}
.datalayer-agent-missing {
  box-sizing: border-box;
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 160px;
  height: 100%;
  margin: 0;
  padding: 16px;
  text-align: center;
  font-family: var(--fontStack-sansSerif, system-ui, sans-serif);
  font-size: 14px;
  line-height: 1.5;
  color: var(--fgColor-muted);
}
.datalayer-agent-waiting {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 16px;
  border: 1px solid #d0d7de;
  border-radius: 12px;
  background: #ffffff;
}
.datalayer-agent-waiting > span {
  display: block;
  height: 14px;
  border-radius: 6px;
  background: #eaeef2;
  animation: datalayer-agent-pulse 1.4s ease-in-out infinite;
}
@keyframes datalayer-agent-pulse {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.45; }
}
@media (prefers-reduced-motion: reduce) {
  .datalayer-agent-waiting > span { animation: none; }
}
iframe.datalayer-agent-frame {
  display: block;
  width: 100%;
  border: 0;
  min-height: 240px;
}
`;
  return themeCss
    ? `${own}\n${scopeThemeCss(themeCss, [`[${THEME_SCOPE_ATTRIBUTE}]`])}`
    : own;
}
