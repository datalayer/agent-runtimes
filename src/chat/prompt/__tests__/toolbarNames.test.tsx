/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The composer's toolbar, as a screen reader meets it: every
 * control named by what it is, none named for having nothing to offer — the
 * MCP and skills dots are not drawn when the agent has neither — and the
 * dots that pulse stand still under reduced motion.
 */

// @vitest-environment jsdom
import React from 'react';
import { cleanup, render, screen } from '@testing-library/react';
import { computeAccessibleName } from 'dom-accessibility-api';
import { afterEach, describe, expect, it } from 'vitest';
import { BaseStyles, ThemeProvider } from '@primer/react';
import { InputPrompt, type InputPromptProps } from '../InputPrompt';
import { defineAgentComposerPlugin } from '../../../agents/agents/AgentComposer';
import { parseAgentspec } from '../../../agents/agents/agentspec';
import type { McpToolsetsStatusResponse } from '../../../types/mcp';

afterEach(cleanup);

/** A composer as an agent's conversation draws it: no session menus. */
const AGENT_COMPOSER: InputPromptProps = {
  input: '',
  setInput: () => undefined,
  isLoading: false,
  connectionConfirmed: true,
  autoFocus: false,
  padding: 2,
  onSend: () => undefined,
  onStop: () => undefined,
  showTokenUsage: false,
  showModelSelector: false,
  showToolsMenu: false,
  showSkillsMenu: false,
  codemodeEnabled: false,
  hasConfigData: true,
  hasSkillsData: true,
};

function draw(element: React.ReactElement) {
  return render(
    <ThemeProvider>
      <BaseStyles>{element}</BaseStyles>
    </ThemeProvider>,
  );
}

/** The name of every button, as assistive technology computes it. */
function buttonNames(): string[] {
  return screen
    .getAllByRole('button')
    .map(button => computeAccessibleName(button));
}

function expectEveryButtonNamed(): void {
  const names = buttonNames();
  expect(names.length).toBeGreaterThan(0);
  for (const name of names) {
    expect(name.trim()).not.toBe('');
    expect(name).not.toMatch(/^No .* defined$/);
  }
}

/** The CSS styled-components wrote, where the media queries end up. */
/** Every style of the page: the text of its style elements, and the rules
 * primer-addons' Box inserts into its stylesheet (`insertRule`, no text). */
function styles(): string {
  return [...document.querySelectorAll('style')]
    .flatMap(style => [
      style.textContent ?? '',
      ...[...(style.sheet?.cssRules ?? [])].map(rule => rule.cssText),
    ])
    .join('\n');
}

const STARTING: McpToolsetsStatusResponse = {
  initialized: false,
  ready_count: 0,
  failed_count: 0,
  ready_servers: [],
  failed_servers: {},
  servers: [{ id: 'github', status: 'starting' }],
};

describe('the composer’s toolbar, read by name', () => {
  it('names every control, and draws no MCP or skills dot for an agent with neither', () => {
    draw(<InputPrompt {...AGENT_COMPOSER} />);
    expectEveryButtonNamed();
    expect(buttonNames()).toEqual(['Send']);
    expect(screen.queryByRole('button', { name: /MCP/ })).toBeNull();
    expect(screen.queryByRole('button', { name: /Skills/ })).toBeNull();
  });

  it('names the send button once there are words, and the stop button while it works', () => {
    const { rerender } = draw(<InputPrompt {...AGENT_COMPOSER} input="hi" />);
    expect(screen.getByRole('button', { name: 'Send' })).toBeEnabled();
    rerender(
      <ThemeProvider>
        <BaseStyles>
          <InputPrompt {...AGENT_COMPOSER} input="hi" isLoading />
        </BaseStyles>
      </ThemeProvider>,
    );
    expect(screen.getByRole('button', { name: 'Stop' })).toBeInTheDocument();
    expectEveryButtonNamed();
  });

  it('names the MCP and skills dots by their state when there is something to report', () => {
    draw(
      <InputPrompt
        {...AGENT_COMPOSER}
        showMcpMenu
        showSkillsMenu
        // The dots, asked for: off by default since 27 November 2026.
        showInlineEquipmentMenus
        mcpStatusData={STARTING}
        skills={[{ id: 'pdf', name: 'PDF' }] as never}
        enabledSkills={new Set(['pdf'])}
      />,
    );
    expectEveryButtonNamed();
    // By the same summary as the footer's menus: what is on, of all.
    const [mcp] = screen.getAllByRole('button', {
      name: 'MCP servers — 0 of 1 on',
    });
    expect(mcp.getAttribute('data-equipment-status')).toBe('starting');
    expect(
      screen.getAllByRole('button', { name: 'Skills — 1 of 1 on' }),
    ).toHaveLength(2);
  });

  it('keeps anonymous agent equipment in the footer, outside the input', () => {
    draw(
      <InputPrompt
        {...AGENT_COMPOSER}
        showToolsMenu
        showMcpMenu
        showSkillsMenu
        showInlineEquipmentMenus={false}
        availableFrontendTools={
          [{ id: 'draw_diagram', name: 'draw_diagram' }] as never
        }
        mcpStatusData={STARTING}
        skills={[{ id: 'pdf', name: 'PDF' }] as never}
        enabledSkills={new Set(['pdf'])}
      />,
    );

    // One button for each capability menu: the footer's. The two prompt-dot
    // duplicates are deliberately absent.
    expect(screen.getAllByRole('button', { name: /^Tools —/ })).toHaveLength(1);
    expect(
      screen.getAllByRole('button', { name: /^MCP servers —/ }),
    ).toHaveLength(1);
    expect(screen.getAllByRole('button', { name: /^Skills —/ })).toHaveLength(
      1,
    );
    expect(
      screen.getByRole('button', { name: /1 frontend tool/ }),
    ).toBeInTheDocument();
  });

  it('names an agent chat’s menus by what they hold', () => {
    draw(
      <InputPrompt
        {...AGENT_COMPOSER}
        showModelSelector
        showToolsMenu
        showSkillsMenu
        suggestions={[{ title: 'Plan a trip', message: 'Plan a trip' }]}
        showSuggestionsMenu
      />,
    );
    expectEveryButtonNamed();
    for (const name of [
      /^Tools — /,
      /^MCP servers — /,
      /^Skills — /,
      /^Model — /,
    ]) {
      expect(screen.getByRole('button', { name })).toBeInTheDocument();
    }
    expect(
      screen.getByRole('button', { name: 'Suggestions — 1 to choose from' }),
    ).toBeInTheDocument();
  });

  it('names an agent’s mode switch by its mode and the option it is on', () => {
    const app = parseAgentspec({
      schema: 'agent.app/v1',
      id: 'desk',
      name: 'Desk',
      kind: 'chat',
      agent: 'cog-crawler:0.0.1',
      interface: {
        modes: [
          {
            id: 'depth',
            label: 'Depth',
            options: [
              { id: 'quick', label: 'Quick' },
              { id: 'thorough', label: 'Thorough' },
            ],
          },
        ],
      },
    }).app;
    const plugin = defineAgentComposerPlugin(app);
    const built = (
      plugin.build as unknown as () => {
        components: Array<{ Component: React.ComponentType }>;
      }
    )();
    const [{ Component: ModeSwitches }] = built.components;
    draw(<InputPrompt {...AGENT_COMPOSER} footerExtras={<ModeSwitches />} />);
    expectEveryButtonNamed();
    expect(
      screen.getByRole('button', { name: 'Depth: Quick' }),
    ).toBeInTheDocument();
  });

  it('stands its pulsing dot still under reduced motion', () => {
    draw(
      <InputPrompt
        {...AGENT_COMPOSER}
        showInlineEquipmentMenus
        mcpStatusData={STARTING}
      />,
    );
    const css = styles();
    expect(css).toMatch(/equipment-pulse/);
    // styled-components 5 writes the prefixed property first, 6 writes it
    // alone; a Box's rule reads back from the stylesheet with spaces.
    const reduced = css.match(
      /@media \(prefers-reduced-motion: ?reduce\) ?\{[^}]*\{ ?(-webkit-animation: ?none; ?)?animation: ?none;? ?\}/g,
    );
    expect(reduced?.length ?? 0).toBeGreaterThanOrEqual(1);
  });
});
