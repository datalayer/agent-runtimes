/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A stage's document in the Datalayer docs editor (`@datalayer/docs`'s
 * `Editor`, the one its `DocEditor` embeds): the agent's markdown read in by
 * the docs' own converter, then the reader's to edit, in this browser only.
 * Reached only through the stage panel's lazy import, so Lexical and its
 * Jupyter nodes load when a document tab is first opened.
 *
 * @module components/teams/live/StageDocumentEditor
 */

/*
 * First, before anything lexical: `@lexical/code`'s Prism languages read
 * the global `Prism` this module defines (see `EphemeralDocument`).
 */
import '@datalayer/jupyter-react/lib/css/PrismCss';

import type { JSX } from 'react';
import { useMemo } from 'react';
import { configExtension } from 'lexical';
import { AutoFocusExtension } from '@lexical/extension';
import { Box } from '@datalayer/primer-addons';
import { Editor, LexicalProvider } from '@datalayer/docs';
import { $convertFromMarkdownString } from '@datalayer/docs/lib/convert/markdown';
import { PLAYGROUND_TRANSFORMERS } from '@datalayer/docs/lib/convert/transformers/MarkdownTransformers';

import '@datalayer/docs/style/index.css';

/** The editor does not take the caret when a tab opens: the page does not jump to it. */
const NO_AUTOFOCUS = [configExtension(AutoFocusExtension, { disabled: true })];

export default function StageDocumentEditor({
  markdown,
  height,
}: {
  /** The document as the agent wrote it. Read once: the editor is keyed by its version. */
  markdown: string;
  /** The height of its scrolling area, in pixels. */
  height: number;
}): JSX.Element {
  // Read once per mount: a new version of the item mounts a new editor.
  const initial = useMemo(
    () => () => $convertFromMarkdownString(markdown, PLAYGROUND_TRANSFORMERS),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [],
  );
  return (
    <Box
      data-stage-document-editor=""
      sx={{ '& .editor-scroller': { height, overflowY: 'auto' } }}
    >
      <LexicalProvider>
        <Editor initialEditorState={initial} extensions={NO_AUTOFOCUS} />
      </LexicalProvider>
    </Box>
  );
}
