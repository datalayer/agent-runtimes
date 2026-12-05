/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The Agent Inspector dialog's views: Activity alone without a scene; with
 * the scene's agents, Scene (a card each, or the page's drawing) and Specs
 * (each agent's spec as YAML, one at a time).
 */

import * as React from 'react';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { ThemeProvider } from '@primer/react';
import {
  AgentInspectorDialog,
  modelOfSpec,
  toolCountOfSpec,
  type AgentInspectorMember,
} from '../AgentInspectorDialog';

afterEach(cleanup);
// Primer's Dialog observes its size; jsdom has no ResizeObserver.
beforeAll(() => {
  vi.stubGlobal(
    'ResizeObserver',
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  );
});

const MEMBERS: AgentInspectorMember[] = [
  {
    id: 'sales',
    name: 'Sales',
    emoji: '💼',
    line: 'in your browser',
    spec: {
      name: 'Sales',
      model: 'bedrock:us.amazon.ergo-1.0',
      mcp_servers: [{ id: 'odoo' }],
      skills: ['crm'],
    },
  },
  {
    id: 'accounting',
    name: 'Accounting',
    spec: {
      name: 'Accounting',
      model: 'bedrock:us.anthropic.claude-haiku-5-5',
    },
  },
];

const open = (
  props: Partial<React.ComponentProps<typeof AgentInspectorDialog>> = {},
) =>
  render(
    <ThemeProvider>
      <AgentInspectorDialog
        tracer={null}
        onClose={() => undefined}
        {...props}
      />
    </ThemeProvider>,
  );

const views = () =>
  Array.from(document.querySelectorAll('[data-agent-inspector-view]')).map(el =>
    el.getAttribute('data-agent-inspector-view'),
  );

describe('the Agent Inspector dialog', () => {
  it('has no switch without a scene: the activity only', () => {
    open();
    expect(views()).toEqual([]);
  });

  it('shows the scene and the specs beside the activity', () => {
    open({ members: MEMBERS });
    expect(views()).toEqual(['activity', 'scene', 'specs']);
  });

  it("draws the scene's agents a card each: face, name, line, model, tools", () => {
    open({ members: MEMBERS, defaultView: 'scene' });
    const sales = document.querySelector(
      '[data-agent-inspector-member="sales"]',
    )!;
    expect(sales.textContent).toContain('Sales');
    expect(sales.textContent).toContain('in your browser');
    expect(sales.textContent).toContain('bedrock:us.amazon.ergo-1.0');
    expect(sales.textContent).toContain('2 tools');
  });

  it("draws the page's own scene in place of the cards", () => {
    open({
      members: MEMBERS,
      scene: <div data-testid="graph">graph</div>,
      defaultView: 'scene',
    });
    expect(screen.getByTestId('graph')).toBeTruthy();
    expect(
      document.querySelector('[data-agent-inspector-scene-members]'),
    ).toBeNull();
  });

  it('shows each spec as YAML, one at a time', () => {
    open({ members: MEMBERS, defaultView: 'specs' });
    const spec = () => document.querySelector('[data-agent-inspector-spec]')!;
    expect(spec().getAttribute('data-agent-inspector-spec')).toBe('sales');
    expect(spec().textContent).toContain('model: "bedrock:us.amazon.ergo-1.0"');
    fireEvent.click(
      document.querySelector(
        '[data-agent-inspector-spec-choice="accounting"]',
      )!,
    );
    expect(spec().getAttribute('data-agent-inspector-spec')).toBe('accounting');
    expect(spec().textContent).toContain(
      'model: "bedrock:us.anthropic.claude-haiku-5-5"',
    );
  });

  it('offers no Specs view when no agent has a spec', () => {
    open({ members: [{ id: 'a', name: 'A' }] });
    expect(views()).toEqual(['activity', 'scene']);
  });

  it("reads a spec's model and counts its tools", () => {
    expect(modelOfSpec(MEMBERS[0].spec)).toBe('bedrock:us.amazon.ergo-1.0');
    expect(modelOfSpec({})).toBeUndefined();
    expect(toolCountOfSpec(MEMBERS[0].spec)).toBe(2);
    expect(toolCountOfSpec(undefined)).toBe(0);
  });
});
