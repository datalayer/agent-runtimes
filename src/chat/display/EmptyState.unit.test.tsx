/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The empty state's openers, in blocks: the ungrouped first, then each group
 * under its heading — a team's openers and, beneath them, the addressed
 * member's own.
 */

import * as React from 'react';
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render } from '@testing-library/react';
import { ChatEmptyState, groupSuggestions } from './EmptyState';

const openers = [
  { title: 'Analyze the dataset', message: 'Analyze the dataset' },
  { title: 'Find what is wrong', message: 'Find what is wrong' },
  {
    title: 'Plot revenue',
    message: 'Plot revenue by region',
    group: 'Analyst',
  },
  {
    title: 'Summarise so far',
    message: 'Summarise the notebook',
    group: 'Analyst',
  },
];

describe('groupSuggestions', () => {
  it('puts the ungrouped first and keeps each group in the order it appears', () => {
    const blocks = groupSuggestions([
      { title: 'b', message: 'b', group: 'Later' },
      { title: 'a', message: 'a' },
      { title: 'c', message: 'c', group: 'Later' },
      { title: 'd', message: 'd', group: 'Last' },
    ]);
    expect(
      blocks.map(block => [block.group, block.items.map(i => i.title)]),
    ).toEqual([
      [undefined, ['a']],
      ['Later', ['b', 'c']],
      ['Last', ['d']],
    ]);
  });
});

describe('ChatEmptyState', () => {
  it('offers an opener that says what it does as a button, its words in full', () => {
    const submit = vi.fn();
    const { container, getByRole } = render(
      <ChatEmptyState
        description="d"
        suggestions={[
          {
            title: 'Overdue bills',
            message: 'Show the overdue bills',
            description: 'Oldest first',
            group: 'Bills',
            Icon: () => <svg data-testid="icon" />,
          },
        ]}
        onSuggestionSubmit={submit}
      />,
    );
    const choice = getByRole('button', {
      name: /Overdue bills\s*Oldest first/,
    });
    expect(choice.tagName).toBe('BUTTON');
    expect(container.querySelector('[data-chat-choices]')).toBeTruthy();
    fireEvent.click(choice);
    expect(submit).toHaveBeenCalledWith(
      expect.objectContaining({ message: 'Show the overdue bills' }),
    );
  });

  it('draws the team’s openers, then the member’s own under its name', () => {
    const submit = vi.fn();
    const { container, getByText } = render(
      <ChatEmptyState
        description="d"
        suggestions={openers}
        onSuggestionSubmit={submit}
      />,
    );
    const text = container.textContent ?? '';
    // The heading sits after the team's row and before the member's own.
    expect(text.indexOf('Find what is wrong')).toBeLessThan(
      text.indexOf('Analyst'),
    );
    expect(text.indexOf('Analyst')).toBeLessThan(text.indexOf('Plot revenue'));
    // The one heading, for the one group.
    expect(text.match(/Analyst/g)).toHaveLength(1);
    fireEvent.click(getByText('Plot revenue'));
    expect(submit).toHaveBeenCalledWith(
      expect.objectContaining({ message: 'Plot revenue by region' }),
    );
  });

  it('shows the summary on the chip and the whole request in its tooltip', () => {
    const { container } = render(
      <ChatEmptyState
        description="d"
        suggestions={[
          { title: 'Plot revenue', message: 'Plot revenue by region' },
        ]}
        onSuggestionSubmit={vi.fn()}
      />,
    );
    // Hovering the chip says what will actually be sent; the chip itself
    // shows the summary. Scoped to this render: the file's earlier renders
    // are still in the document.
    const chip = container.querySelector('[title="Plot revenue by region"]');
    expect(chip).not.toBeNull();
    expect(chip?.textContent).toContain('Plot revenue');
    expect(chip?.textContent).not.toContain('by region');
  });

  it('centres a short opener in its chip, and ends a long one in an ellipsis', () => {
    const { container } = render(
      <ChatEmptyState
        description="d"
        suggestions={[{ title: 'Hi', message: 'Say hi to the agent' }]}
        onSuggestionSubmit={vi.fn()}
      />,
    );
    // The chip and its text both carry the whole request as their title.
    const [chip, text] = Array.from(
      container.querySelectorAll('[title="Say hi to the agent"]'),
    ) as HTMLElement[];
    expect(chip).toBeDefined();
    expect(text).toBeDefined();
    // Every chip is one fixed width; a short title sits in its middle.
    expect(getComputedStyle(chip).justifyContent).toBe('center');
    // Truncate's `inline` makes the text a block box. Without it the text
    // inherits the chip's inline-flex, and text-overflow does not apply to a
    // flex container: a long title was cut mid-letter, with no ellipsis.
    expect(text.hasAttribute('data-inline')).toBe(true);
  });

  it('draws no heading when nothing is grouped', () => {
    const { container } = render(
      <ChatEmptyState description="d" suggestions={openers.slice(0, 2)} />,
    );
    expect(container.textContent).not.toContain('Analyst');
  });
});

describe('ChatEmptyState in levels', () => {
  const levelled = [
    {
      title: 'Analyze the dataset',
      message: 'Analyze the dataset',
      group: 'Jupyter Notebook',
    },
    {
      title: 'Plot revenue',
      message: 'Plot revenue by region',
      group: 'Jupyter Analyst',
    },
    { title: 'Elsewhere', message: 'Elsewhere', group: 'Nobody' },
  ];

  it('introduces the team, then the member, each with its own openers', () => {
    const { container } = render(
      <ChatEmptyState
        description="ignored"
        suggestions={levelled}
        emptyState={{
          title: 'ignored too',
          sections: [
            {
              group: 'Jupyter Notebook',
              title: 'Jupyter Notebook',
              subtitle: 'Six agents',
            },
            {
              group: 'Jupyter Analyst',
              title: 'Jupyter Analyst',
              subtitle: 'Explores the data',
            },
          ],
        }}
      />,
    );
    const text = container.textContent ?? '';
    const at = (needle: string) => text.indexOf(needle);
    // Level one, its opener, then level two and its opener, then what no
    // level claimed under its own heading.
    expect(at('Jupyter Notebook')).toBeLessThan(at('Analyze the dataset'));
    expect(at('Analyze the dataset')).toBeLessThan(at('Jupyter Analyst'));
    expect(at('Jupyter Analyst')).toBeLessThan(at('Plot revenue'));
    expect(at('Plot revenue')).toBeLessThan(at('Nobody'));
    expect(at('Nobody')).toBeLessThan(at('Elsewhere'));
    // The flat heading is not drawn when levels are.
    expect(text).not.toContain('ignored');
  });
});

describe('ChatEmptyState description', () => {
  it('draws a long welcome on one line, the whole of it in the tooltip', () => {
    const welcome =
      "I'm the Accountant, in a demo on Datalayer's demo Odoo books: ask me for open invoices, aged receivables, payments to match or the trial balance. I read the books and change nothing.";
    const { container } = render(<ChatEmptyState description={welcome} />);
    const line = container.querySelector(
      '[data-empty-state-description]',
    ) as HTMLElement;
    expect(line).not.toBeNull();
    expect(line.getAttribute('title')).toBe(welcome);
    expect(line.textContent).toBe(welcome);
  });
});

describe('ChatEmptyState, each element shown unless left out', () => {
  const draw = (show?: {
    icon?: boolean;
    name?: boolean;
    description?: boolean;
    suggestions?: boolean;
  }) =>
    render(
      <ChatEmptyState
        emptyState={{
          show,
          icon: <span data-testid="face">F</span>,
          title: 'Accountant Demo',
          subtitle: 'I read the books and change nothing.',
        }}
        description="d"
        suggestions={[
          { title: 'Open invoices', message: 'List open invoices' },
        ]}
      />,
    );

  it('draws the icon, the name, the description and the suggestions by default', () => {
    const { container } = draw();
    const text = container.textContent ?? '';
    expect(container.querySelector('[data-testid="face"]')).not.toBeNull();
    expect(text).toContain('Accountant Demo');
    expect(text).toContain('I read the books and change nothing.');
    expect(text).toContain('Open invoices');
  });

  it('leaves the name out alone, when the host says so', () => {
    const { container } = draw({ name: false });
    const text = container.textContent ?? '';
    expect(text).not.toContain('Accountant Demo');
    expect(container.querySelector('[data-testid="face"]')).not.toBeNull();
    expect(text).toContain('I read the books and change nothing.');
    expect(text).toContain('Open invoices');
  });

  it('leaves the icon, the description or the suggestions out, each alone', () => {
    expect(
      draw({ icon: false }).container.querySelector('[data-testid="face"]'),
    ).toBeNull();
    expect(draw({ description: false }).container.textContent).not.toContain(
      'I read the books',
    );
    const bare = draw({ suggestions: false }).container.textContent ?? '';
    expect(bare).not.toContain('Open invoices');
    expect(bare).toContain('Accountant Demo');
  });
});
