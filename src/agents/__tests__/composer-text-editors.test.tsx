/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The Composer's text editors (`agents/composer`): the YAML editor reads its
 * text as an Agentspec with the instant checks under it, hands a change with
 * what it reads as, and is read only without a change handler or with a
 * host's own reader; the Python editor draws an `app.py`, marks the line
 * asked for, and draws the host's controls and words around it.
 */

// @vitest-environment jsdom
import React from 'react';
import { act, cleanup, render } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { BaseStyles, ThemeProvider } from '@primer/react';
import { EditorView } from '@codemirror/view';
import { emptyAgentspec } from '../agents/agentspec';
import { writeAgentspecYaml } from '../agents/yaml';
import { NOT_READY, PASSES } from '../agents/checks';
import { AgentYamlEditor, readAgentYaml } from '../composer/AgentYamlEditor';
import { AgentPythonEditor } from '../composer/AgentPythonEditor';
import { draftOfAgentspec } from '../composer/draft';
import { getCatalogueAgent } from '../../specs/agentCatalogue';

afterEach(() => cleanup());

const themed = (node: React.ReactElement) => (
  <ThemeProvider>
    <BaseStyles>{node}</BaseStyles>
  </ThemeProvider>
);

/** The editor's view, to type into it as a person does. */
const viewIn = (container: HTMLElement): EditorView => {
  const dom = container.querySelector('.cm-editor') as HTMLElement;
  const view = EditorView.findFromDOM(dom);
  if (!view) {
    throw new Error('No editor drawn.');
  }
  return view;
};

const APP = writeAgentspecYaml({
  ...emptyAgentspec('chat'),
  id: 'desk',
  name: 'Desk',
  extends: 'datalayer-ai',
  instructions: 'Answer from the docs.',
});

describe('readAgentYaml', () => {
  it('reads a text as its Agentspec, with its instant checks', () => {
    const read = readAgentYaml(APP);
    expect(read.app?.id).toBe('desk');
    expect(read.check.problems).toEqual(
      expect.not.arrayContaining([expect.stringMatching(/^Line \d+:/)]),
    );
  });

  it('gives no Agentspec for a text YAML cannot read, and says where', () => {
    const read = readAgentYaml('name: [unclosed\n');
    expect(read.app).toBeNull();
    expect(read.check.verdict).toBe(NOT_READY);
    expect(read.check.problems[0]).toMatch(/^Line \d+:/);
  });
});

describe('AgentYamlEditor', () => {
  it('draws its text and the checks under it', () => {
    const { container } = render(themed(<AgentYamlEditor value={APP} />));
    expect(container.textContent).toContain('id: desk');
    expect(container.querySelector('[role="status"]')?.textContent).toContain(
      readAgentYaml(APP).check.verdict,
    );
  });

  it('hands a change of the person’s with what it reads as', () => {
    const onChange = vi.fn();
    const { container } = render(
      themed(<AgentYamlEditor value={APP} onChange={onChange} />),
    );
    const view = viewIn(container);
    act(() => {
      view.dispatch({
        changes: { from: 0, to: view.state.doc.length, insert: 'name: [' },
      });
    });
    expect(onChange).toHaveBeenCalledTimes(1);
    const [text, read] = onChange.mock.calls[0];
    expect(text).toBe('name: [');
    expect(read.app).toBeNull();
  });

  it('says nothing back of what its host put in it', () => {
    const onChange = vi.fn();
    const { rerender, container } = render(
      themed(<AgentYamlEditor value={APP} onChange={onChange} />),
    );
    rerender(
      themed(
        <AgentYamlEditor
          value={APP.replace('name: Desk', 'name: Help')}
          onChange={onChange}
        />,
      ),
    );
    expect(container.textContent).toContain('name: Help');
    expect(onChange).not.toHaveBeenCalled();
  });

  it('checks with its host’s reader, and draws no checks when asked not to', () => {
    const read = vi.fn(() => ({
      app: null,
      check: {
        verdict: PASSES,
        problems: [],
        attention: [],
        setup: ['Connect it.'],
      },
    }));
    const { container, rerender } = render(
      themed(<AgentYamlEditor value={APP} read={read as never} />),
    );
    expect(read).toHaveBeenCalledWith(APP);
    expect(container.textContent).toContain('To set up: Connect it.');
    rerender(themed(<AgentYamlEditor value={APP} checks={false} />));
    expect(container.querySelector('[role="status"]')).toBeNull();
  });
});

describe('AgentPythonEditor', () => {
  const code = {
    file: 'app.py',
    text: 'from agent import App\n\napp = App()\n',
  };

  it('draws the file, what its host says and its host’s controls', () => {
    const { container } = render(
      themed(
        <AgentPythonEditor
          code={code}
          says="As it was last saved."
          toolbar={<span data-toolbar="" />}
          actions={<button type="button">Run it</button>}
        >
          <p data-said="">Built.</p>
        </AgentPythonEditor>,
      ),
    );
    expect(
      container.querySelector('[data-agent-python-editor="app.py"]'),
    ).toBeTruthy();
    expect(container.textContent).toContain('app = App()');
    expect(container.textContent).toContain('As it was last saved.');
    expect(container.querySelector('[data-toolbar]')).toBeTruthy();
    expect(container.querySelector('button')?.textContent).toBe('Run it');
    expect(container.querySelector('[data-said]')).toBeTruthy();
  });

  it('marks the line asked for, and none it does not have', () => {
    const { container, rerender } = render(
      themed(<AgentPythonEditor code={code} line="3" />),
    );
    expect(container.querySelector('[data-marked-line="3"]')?.textContent).toBe(
      'app = App()',
    );
    rerender(themed(<AgentPythonEditor code={code} line={40} />));
    expect(container.querySelector('[data-marked-line]')).toBeNull();
  });

  it('hands the text a person changes', () => {
    const onChange = vi.fn();
    const { container } = render(
      themed(<AgentPythonEditor code={code} onChange={onChange} />),
    );
    const view = viewIn(container);
    act(() => {
      view.dispatch({ changes: { from: 0, insert: '# mine\n' } });
    });
    expect(onChange).toHaveBeenCalledWith(`# mine\n${code.text}`);
  });
});

describe('draftOfAgentspec', () => {
  it('reads an Agentspec as the editors read it: its spec, its page and its components', () => {
    const app = getCatalogueAgent('support-desk')!;
    const draft = draftOfAgentspec(app);
    expect(draft.spec?.id).toBe('support-desk');
    expect(draft.interface?.components).toEqual(
      app.interface.surface?.components,
    );
    expect(draft.components).toEqual(app.interface.components);
  });
});
