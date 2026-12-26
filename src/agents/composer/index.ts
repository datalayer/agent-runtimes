/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The Composer: the editors an agent is built with, one Agentspec under
 * all of them — its **Canvas** (`AgentCanvasEditor`: the agent and its parts
 * on a graph, dragged from a toolbox and dropped on it, with their
 * properties drawn from the Agentspec's schema), its **layout**
 * (`AgentLayoutEditor`: the page a person meets, block by block, dragged into
 * place), its **YAML** (`AgentYamlEditor`, with the instant checks) and its
 * **Python** (`AgentPythonEditor`, its `app.py`).
 *
 * Each is handed the agent (`AgentDraft`) and hands back a change; a
 * host keeps it, saves it and versions it. Read only, each draws without a
 * change handler (or, for the Canvas, as a picture: `mock`).
 *
 * @module agents/composer
 */

export { AgentCanvasEditor } from './AgentCanvasEditor';
export type {
  AgentCanvasEditorProps,
  AgentCanvasEditorEditProps,
  AgentCanvasEditorMockProps,
} from './AgentCanvasEditor';
export {
  AgentLayoutEditor,
  type AgentLayoutEditorProps,
} from './AgentLayoutEditor';
export {
  AgentYamlEditor,
  readAgentYaml,
  type AgentYamlEditorProps,
  type AgentYamlRead,
} from './AgentYamlEditor';
export {
  AgentPythonEditor,
  markedLine,
  type AgentPythonEditorProps,
} from './AgentPythonEditor';
export { AgentEditorWithPreview } from './AgentEditorWithPreview';
export {
  CustomUiEditor,
  CustomUiSection,
  type CustomUiEditorProps,
} from './CustomUiEditor';
export { CodeEditor, type CodeEditorProps } from './CodeEditor';
export { KeptWhileHidden } from './KeptWhileHidden';
export { draftOfAgentspec, type AgentDraft } from './draft';
export type { AgentCode, AgentCodeFile, CodeMark } from './agentCode';
export type { AgentInterface, InterfaceComponent } from './agentInterface';
export type { AskModel, ChatMessage } from './canvasAskModel';
