/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * EphemeralDocument — an in-memory Lexical rich-text document rendered next to
 * the chat.
 *
 * This is the document analogue of {@link EphemeralNotebook}. The Lexical
 * editor state lives purely in memory and is mirrored into the agent-runtime
 * Zustand store (`ephemeralDocumentModels`) so the document survives navigating
 * away from and back to the same runtime page. While mounted, its lexical
 * frontend tools are reported upward via `onToolsReady` so the agent can drive
 * the document blocks (insert / update / delete / read).
 *
 * IMPORTANT: this module statically imports `@datalayer/docs`, which
 * initialises Lumino-backed nodes on load. It is therefore lazy-loaded by
 * `ChatBase` (via `React.lazy`) so notebook-only chats never pull in lexical.
 *
 * @module chat/document/EphemeralDocument
 */

/*
 * First, before anything lexical: `@lexical/code` pulls Prism *language
 * components*, plain scripts that read the bare global `Prism` the moment
 * they evaluate — and this module is what defines it. Imported lower down,
 * the languages ran first and the whole editor died on "Prism is not
 * defined" before it could draw anything.
 */
import '@datalayer/jupyter-react/lib/css/PrismCss';

import type { JSX } from 'react';
import {
  Suspense,
  lazy,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type Dispatch,
  type SetStateAction,
} from 'react';
import {
  $getRoot,
  $createParagraphNode,
  EditorState,
  type LexicalEditor,
  defineExtension,
} from 'lexical';
import { LexicalExtensionComposer } from '@lexical/react/LexicalExtensionComposer';
import { ContentEditable } from '@lexical/react/LexicalContentEditable';
import { OnChangePlugin } from '@lexical/react/LexicalOnChangePlugin';
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext';
import {
  AutoFocusExtension,
  getExtensionDependencyFromEditor,
} from '@lexical/extension';
import { HistoryExtension } from '@lexical/history';
import { ServerConnection, ServiceManager } from '@jupyterlab/services';
import type { IKernelConnection } from '@jupyterlab/services/lib/kernel/kernel';
import {
  Box,
  DatalayerThemeProvider,
  getThemeConfig,
  useSystemColorMode,
  useThemeStore,
  type ToolbarItem,
} from '@datalayer/primer-addons';
import {
  JupyterReactTheme,
  Kernel,
  disposeServiceManager,
} from '@datalayer/jupyter-react';
import {
  ComponentPickerMenuPlugin,
  JupyterLexicalExtension,
  JupyterInputOutputPlugin,
  DraggableBlockPlugin,
  TableCellResizerPlugin,
  TableActionMenuPlugin,
  TableHoverActionsV2Plugin,
  LexicalConfigProvider,
  LexicalStatePlugin,
  FloatingTextFormatToolbarPlugin,
  CodeActionMenuPlugin,
  ToolbarPlugin,
  ToolbarContext,
  CommentsProvider,
  DocumentSkeleton,
  commentTheme,
  collaborationKey,
  EditorCollaborationContext,
  NO_COLLABORATION,
  type DocCollaboration,
  type EditorCollaborationState,
} from '@datalayer/docs';
import type { EditorCollaborationReport } from '@datalayer/docs/lib/collaboration/EditorCollaboration';
import { Flash } from '@primer/react';
import { useLexicalTools } from '../../tools/adapters/agent-runtimes/lexicalHooks';
import { DocumentKernelPlugin } from './DocumentKernelPlugin';
import { useAgentsRuntimes } from '../../hooks/useAgentRuntimes';
import { registerSandboxServiceManager } from '../../services/sandboxServiceManagers';
import { useProgressTask } from '../../hooks/useProgressTask';
import type { FrontendToolDefinition } from '../../types/tools';
import type { EphemeralRuntimeOverride } from '../notebook/EphemeralNotebook';

import '@datalayer/docs/style/index.css';

/*
 * The room, its Lexical binding and the people in it are the ones of
 * `@datalayer/docs`: the module its own editor loads. It is the only one
 * that loads the CRDT, so it is loaded when a document first has a room.
 */
const EditorCollaboration = lazy(
  () => import('@datalayer/docs/lib/collaboration/EditorCollaboration'),
);

/** A room that has not sent its document yet. */
const WAITING_FOR_THE_ROOM: EditorCollaborationState = {
  active: true,
  initialized: false,
  readOnly: false,
};

/**
 * A document shared with others: the `document` room it is edited in.
 *
 * The room is the one `@datalayer/docs` gives its own editor: a room the
 * host joined, or the options of one this document joins when it mounts and
 * leaves when it unmounts. A host gets the options from the document's door
 * (`useDocumentRoom` here, or its own door construct), which is asked once
 * per open and by the room when a token has to be renewed; nothing is asked
 * on a render or an edit.
 *
 * With a room the document is what the room holds: nothing is restored
 * from `content`, `onContentChange` is not called and undo is the room's.
 * A room the door opened to view only is read, not typed in.
 */
export interface EphemeralDocumentCollaboration {
  /**
   * The shared document's id: the room's id, and the id the agent's document
   * tools work on.
   */
  id: string;
  /**
   * The room, or what to join. Absent while the door is asked: the document
   * shows its skeleton, not an empty page.
   */
  room?: DocCollaboration;
  /** What the door said when it refused: shown in place of the document. */
  error?: string;
}

export interface EphemeralDocumentProps {
  /**
   * Draw the editor before, or without, a runtime: its text, headings and
   * lists need no kernel, only its Jupyter cells do (they wait for one). Off,
   * the editor appears once services are there; a document the agent writes
   * in a side panel with no runtime stayed blank.
   */
  withoutRuntime?: boolean;
  /**
   * A kernel is on its way (Python starting in this browser, a runtime being
   * assigned): a cell run before it arrives says it waits and runs once the
   * kernel is ready, instead of "No runtime connected".
   */
  awaitingKernel?: boolean;
  /**
   * Document identifier. Must match the id passed to `useLexicalTools` so the
   * agent's lexical frontend tools operate on this document instance.
   */
  documentId: string;
  /** Preferred runtime pod name to bind the document kernel to. */
  runtimeName?: string;
  /** Optional explicit runtime endpoint (agent-node tunnel proxy path). */
  runtimeOverride?: EphemeralRuntimeOverride;
  /**
   * Services the host already has, used instead of building some from a URL.
   *
   * An in-page sandbox — JupyterLite over Pyodide — has no address to connect
   * to: it *is* the services. Without this the document had no way to reach
   * such a kernel and rendered an empty editor with nothing in the console,
   * because "no base url" was a silent early return rather than a failure.
   *
   * The host keeps ownership: a manager passed in is never disposed here.
   */
  serviceManager?: ServiceManager.IManager;
  /**
   * Kernel to join on that manager, rather than starting another.
   *
   * The agent and the reader should be looking at one kernel; starting a
   * second one beside it is how they end up with different variables.
   */
  kernelId?: string;
  /** Optional theme variant override from host chat context. */
  themeVariant?: string;
  /** Optional color mode override from host chat context. */
  colorMode?: 'light' | 'dark' | 'auto';
  /** Optional persisted Lexical editor state (JSON string) to restore. */
  content?: string;
  /** Callback fired when the document's editor state changes. */
  onContentChange?: (content: string) => void;
  /** Reports the lexical frontend tools so the parent can pass them to the agent. */
  onToolsReady?: (tools: FrontendToolDefinition[]) => void;
  /**
   * Reports the document's live sandbox kernel connection upward so the chat
   * header can render the same rich kernel indicator (kernel id, client id,
   * status) as the notebook surface. Emits `null` while the kernel is absent.
   */
  onKernelChange?: (kernel: IKernelConnection | null) => void;
  /**
   * The room the document is edited in with others (an Agent Node and the
   * platform's page share one). Without it the document lives in memory.
   */
  collaboration?: EphemeralDocumentCollaboration;
  /**
   * Items added to the toolbar of the document.
   *
   * The Lexical toolbar merges them with its own and orders the whole by the
   * `order` of each item, so a host adds what the document itself knows
   * nothing about — the status of the sandbox it runs on, a selector to
   * change it — the same way the notebook surface does through the
   * `extraItems` of its toolbar.
   */
  /**
   * Render without wrapping the content in a theme provider.
   *
   * For a host that already owns one — the Agent workspace, where the entry
   * point provides the theme and the views inherit it. Nested providers fight
   * over `BaseStyles` and font tokens, and the inner one wins for the wrong
   * reasons.
   */
  inheritTheme?: boolean;

  toolbarExtraItems?: ToolbarItem[];
  /**
   * Whether to draw a toolbar at all. Defaults to true.
   *
   * For a host where the toolbar is somebody's to provide — the Agent
   * workspace, where a plugin owns it and can be switched off. `false` draws
   * no bar rather than an empty one: an empty bar still costs a row and a
   * border, and reads as broken rather than as absent.
   */
  showToolbar?: boolean;
  /**
   * Whether the document takes the caret once its editor mounts. Defaults to
   * `true`.
   *
   * `false` for a host whose composer already asked for the caret on mount:
   * this editor only exists once a sandbox — and, for the ephemeral case, a
   * kernel — has finished starting, well after a chat composer's own
   * `autoFocus` effect has already run and stopped watching, so the
   * document's unconditional autofocus otherwise steals the caret back a
   * moment later purely by mounting second.
   */
  autoFocus?: boolean;
}

/**
 * Lexical plugin that loads the initial (restored) editor state exactly once.
 */
function LoadContentPlugin({ content }: { content?: string }) {
  const [editor] = useLexicalComposerContext();
  const isFirstRender = useRef(true);

  useEffect(() => {
    if (!isFirstRender.current) {
      return;
    }
    isFirstRender.current = false;
    if (!content) {
      editor.update(
        () => {
          const root = $getRoot();
          if (root.getChildrenSize() === 0) {
            root.append($createParagraphNode());
          }
        },
        { tag: 'history-merge' },
      );
      return;
    }
    try {
      const parsed = JSON.parse(content);
      if (parsed && typeof parsed === 'object' && parsed.root) {
        const editorState = editor.parseEditorState(content);
        editor.setEditorState(editorState, { tag: 'history-merge' });
      } else {
        throw new Error('Invalid Lexical editor state format');
      }
    } catch {
      editor.update(
        () => {
          const root = $getRoot();
          root.clear();
          root.append($createParagraphNode());
        },
        { tag: 'history-merge' },
      );
    }
  }, [content, editor]);

  return null;
}

/**
 * Undo history follows the collaboration mode.
 *
 * The history is the bundled `HistoryExtension`'s. Its `disabled` signal is
 * flipped here rather than set in the root extension, so that a change of
 * mode does not rebuild the editor and lose the document with it.
 */
function HistoryTogglePlugin({ disabled }: { disabled: boolean }) {
  const [editor] = useLexicalComposerContext();
  useEffect(() => {
    getExtensionDependencyFromEditor(
      editor,
      HistoryExtension,
    ).output.disabled.value = disabled;
  }, [editor, disabled]);
  return null;
}

/**
 * Top document toolbar mirroring the notebook/document editor toolbar. Reads
 * the active editor from the Lexical composer context and drives the shared
 * {@link ToolbarPlugin} (block type, formatting, insert menu, …).
 */
function DocumentToolbar({
  setIsLinkEditMode,
  extraItems,
}: {
  setIsLinkEditMode: Dispatch<SetStateAction<boolean>>;
  extraItems?: ToolbarItem[];
}) {
  const [editor] = useLexicalComposerContext();
  const [activeEditor, setActiveEditor] = useState<LexicalEditor>(editor);
  return (
    <ToolbarPlugin
      editor={editor}
      activeEditor={activeEditor}
      setActiveEditor={setActiveEditor}
      setIsLinkEditMode={setIsLinkEditMode}
      extraItems={extraItems}
    />
  );
}

/**
 * Renders an in-memory Lexical document backed by a sandbox kernel.
 */

/**
 * The theme provider, or nothing.
 *
 * A host that already owns a theme root passes `inherit`; nested providers
 * fight over `BaseStyles` and font tokens, and the inner one wins for the wrong
 * reasons.
 */
function ThemeRoot({
  inherit,
  colorMode,
  themeConfig,
  children,
}: {
  inherit: boolean;
  colorMode: 'light' | 'dark' | 'auto';
  themeConfig: { primerTheme: unknown; themeStyles: unknown };
  children: React.ReactNode;
}): JSX.Element {
  if (inherit) {
    return <>{children}</>;
  }
  return (
    <DatalayerThemeProvider
      colorMode={colorMode}
      theme={themeConfig.primerTheme as never}
      themeStyles={themeConfig.themeStyles as never}
    >
      {children}
    </DatalayerThemeProvider>
  );
}

export function EphemeralDocument({
  documentId,
  runtimeName,
  runtimeOverride,
  serviceManager: providedServiceManager,
  kernelId,
  themeVariant,
  colorMode,
  content,
  onContentChange,
  onToolsReady,
  onKernelChange,
  collaboration,
  toolbarExtraItems,
  showToolbar = true,
  inheritTheme = false,
  autoFocus = true,
  withoutRuntime = false,
  awaitingKernel = false,
}: EphemeralDocumentProps) {
  // With a room, the room is what the document holds: nothing is restored
  // locally and undo is the room's, so the editor never differs from it.
  // True from the moment a room is asked for, before its door answered.
  const isCollaborative = collaboration !== undefined;
  const room = collaboration?.room;
  // Capture the restore seed ONCE per documentId so parent re-renders don't
  // remount the composer (which reads `initialConfig` a single time).
  const initialContentRef = useRef<string | undefined>(content);
  const initialDocumentIdRef = useRef<string>(documentId);
  if (initialDocumentIdRef.current !== documentId) {
    initialDocumentIdRef.current = documentId;
    initialContentRef.current = content;
  }
  const initialContent = initialContentRef.current;

  // Hash of the last content we persisted, so onChange only writes on change.
  const lastSavedHashRef = useRef<string>(initialContent ?? '');

  // Lexical frontend tools scoped to this document. Reported upward so the
  // agent can drive the document while it is visible.
  const lexicalTools = useLexicalTools(documentId);
  useEffect(() => {
    onToolsReady?.(lexicalTools);
  }, [lexicalTools, onToolsReady]);

  // Resolve the runtime sandbox strictly by its assigned pod name. There is
  // deliberately NO local fallback kernel: the ephemeral document executes on
  // exactly the runtime assigned to this agent, or shows a waiting state.
  const { runtimes, refetchRuntimes } = useAgentsRuntimes();
  const selectedRuntime = useMemo(() => {
    const overrideBaseUrl = String(runtimeOverride?.baseUrl || '').trim();
    if (overrideBaseUrl) {
      return {
        url: overrideBaseUrl,
        wsUrl: String(runtimeOverride?.wsUrl || '').trim() || undefined,
        token: String(runtimeOverride?.token || '').trim(),
        runtime_name:
          String(runtimeOverride?.runtimeName || '').trim() ||
          'agent-node-proxy',
      };
    }
    const preferredRuntime = String(runtimeName || '').trim();
    if (!preferredRuntime) {
      return undefined;
    }
    return runtimes.find(
      rt => String(rt?.runtime_name || '') === preferredRuntime,
    );
  }, [runtimeOverride, runtimeName, runtimes]);

  const needsRuntimeLookup = Boolean(
    !runtimeOverride?.baseUrl &&
    String(runtimeName || '').trim() &&
    !selectedRuntime,
  );
  useEffect(() => {
    if (!needsRuntimeLookup) {
      return;
    }
    void refetchRuntimes();
    const intervalId = window.setInterval(() => {
      void refetchRuntimes();
    }, 1000);
    return () => {
      window.clearInterval(intervalId);
    };
  }, [needsRuntimeLookup, refetchRuntimes]);

  const [runtimeServiceManager, setRuntimeServiceManager] =
    useState<ServiceManager.IManager | null>(null);
  // Kernel started inside the agent runtime sandbox and threaded into the
  // Jupyter cell plugins, mirroring how the document editor wires its kernel.
  const [documentKernel, setDocumentKernel] = useState<Kernel | undefined>(
    undefined,
  );

  useEffect(() => {
    let cancelled = false;
    let manager: ServiceManager | null = null;
    let unregisterManager: (() => void) | null = null;

    const connectRuntime = async () => {
      // Services handed over by the host — an in-page JupyterLite sandbox —
      // are used as they are. There is no URL to connect to in that case, and
      // the old code read "no url" as "nothing to do" and returned silently,
      // which is why the editor came up blank with an empty console.
      if (providedServiceManager) {
        try {
          await providedServiceManager.ready;
          const connection = kernelId
            ? providedServiceManager.kernels.connectTo({
                model: { id: kernelId, name: 'python' },
              })
            : await providedServiceManager.kernels.startNew();
          if (!cancelled) {
            setRuntimeServiceManager(providedServiceManager);
            setDocumentKernel(
              new Kernel({
                kernelName: connection.model.name,
                kernelSpecName: connection.model.name,
                kernelModel: connection.model,
                kernelManager: providedServiceManager.kernels,
                kernelspecsManager: providedServiceManager.kernelspecs,
                sessionManager: providedServiceManager.sessions,
              }),
            );
          }
        } catch (reason) {
          // Said out loud. A document that silently shows nothing is the
          // hardest kind of failure to chase.
          console.error(
            '[agent-runtimes] The document could not reach the kernel of the sandbox it was given.',
            reason,
          );
          if (!cancelled) {
            setRuntimeServiceManager(null);
            setDocumentKernel(undefined);
          }
        }
        return;
      }

      const baseUrl = String(selectedRuntime?.url || '').trim();
      if (!baseUrl) {
        if (!cancelled) {
          setRuntimeServiceManager(null);
          setDocumentKernel(undefined);
        }
        return;
      }
      try {
        const token = String(selectedRuntime?.token || '').trim();
        const wsUrl =
          String((selectedRuntime as { wsUrl?: string })?.wsUrl || '').trim() ||
          baseUrl.replace(/^http/, 'ws');
        const serverSettings = ServerConnection.makeSettings({
          baseUrl,
          wsUrl,
          token,
          appendToken: true,
        });
        manager = new ServiceManager({ serverSettings });
        // Central sandbox registry: runtime terminate/pause disposes this
        // manager immediately so its pollers cannot hit the dead pod ingress.
        unregisterManager = registerSandboxServiceManager(
          String(selectedRuntime?.runtime_name || ''),
          manager,
        );
        await manager.ready;
        const kernelConnection = await manager.kernels.startNew();
        if (!cancelled) {
          const kernel = new Kernel({
            kernelName: kernelConnection.model.name,
            kernelSpecName: kernelConnection.model.name,
            kernelModel: kernelConnection.model,
            kernelManager: manager.kernels,
            kernelspecsManager: manager.kernelspecs,
            sessionManager: manager.sessions,
          });
          setRuntimeServiceManager(manager);
          setDocumentKernel(kernel);
        }
      } catch {
        if (!cancelled) {
          setRuntimeServiceManager(null);
          setDocumentKernel(undefined);
        }
      }
    };

    connectRuntime();

    return () => {
      cancelled = true;
      unregisterManager?.();
      // Only what this component built. A manager the host passed in is still
      // theirs, and disposing it would take the sandbox down with the view.
      if (manager) {
        disposeServiceManager(manager);
      }
    };
  }, [
    providedServiceManager,
    kernelId,
    selectedRuntime?.runtime_name,
    selectedRuntime?.url,
    selectedRuntime?.token,
  ]);

  // Surface the document's live kernel connection to the parent so the chat
  // header's kernel indicator reflects the real connected kernel instead of
  // the "disconnected"/"no-kernel" placeholder while the document is active.
  // The connection exists once the kernel's session is up, after `ready`:
  // reported then as well, or the indicator saw `null` for a live kernel.
  useEffect(() => {
    let current = true;
    onKernelChange?.(documentKernel?.connection ?? null);
    void documentKernel?.ready.then(() => {
      if (current) {
        onKernelChange?.(documentKernel.connection ?? null);
      }
    });
    return () => {
      current = false;
      onKernelChange?.(null);
    };
  }, [documentKernel, onKernelChange]);

  const activeServiceManager = runtimeServiceManager;
  // Starting covers the supplied-services path too. Without it the spinner
  // appeared and vanished in the same frame — the only sign that anything was
  // happening — and then the editor sat empty while the kernel connected.
  const isRuntimeStarting = Boolean(
    (String(runtimeName || '').trim() ||
      String(runtimeOverride?.baseUrl || '').trim() ||
      providedServiceManager) &&
    !activeServiceManager,
  );
  useProgressTask(`ephemeral-document-start-${documentId}`, isRuntimeStarting);

  // The root extension, once per documentId: the shared Jupyter Lexical
  // document with the `commentTheme` the @datalayer/docs stylesheet styles,
  // focus on mount unless the host asked otherwise, and no content — the
  // document starts empty and is either restored or filled by the agent
  // (LoadContentPlugin) or by the room.
  const extension = useMemo(
    () =>
      defineExtension({
        name: '@datalayer/agent-runtimes/EphemeralDocument',
        namespace: `ephemeral-document-${documentId}`,
        theme: commentTheme,
        dependencies: [
          JupyterLexicalExtension,
          ...(autoFocus ? [AutoFocusExtension] : []),
        ],
        onError(error: Error) {
          console.error('[EphemeralDocument]', error);
        },
      }),
    [documentId, autoFocus],
  );

  const handleChange = useCallback(
    (editorState: EditorState) => {
      if (!onContentChange) {
        return;
      }
      const json = JSON.stringify(editorState.toJSON());
      if (json === lastSavedHashRef.current) {
        return;
      }
      lastSavedHashRef.current = json;
      onContentChange(json);
    },
    [onContentChange],
  );

  const [floatingAnchorElem, setFloatingAnchorElem] =
    useState<HTMLDivElement | null>(null);
  const [, setIsLinkEditMode] = useState(false);
  // A collaborative document is not here until its room has sent it: an
  // editor drawn before that is an empty page for a document that exists.
  // What the room reports is kept with the room it is about, so another
  // room waits again; without a room the content is local and known at mount.
  const [reported, setReported] = useState<EditorCollaborationReport>();
  const [collaborationHeader, setCollaborationHeader] =
    useState<HTMLDivElement | null>(null);
  const collaborationState: EditorCollaborationState = !isCollaborative
    ? NO_COLLABORATION
    : room && reported && reported.key === collaborationKey(room)
      ? reported
      : WAITING_FOR_THE_ROOM;
  const documentReady = !isCollaborative || collaborationState.initialized;
  // The door refused, or the room stopped for good: said, not retried.
  const collaborationError = collaboration?.error ?? collaborationState.error;
  const onAnchorRef = (elem: HTMLDivElement) => {
    if (elem !== null) {
      setFloatingAnchorElem(elem);
    }
  };

  // Resolve the active theme/color-mode exactly like the notebook editor so
  // the document honours dark / branded themes instead of always rendering
  // light.
  const { colorMode: storeColorMode, theme: storeThemeVariant } =
    useThemeStore();
  const effectiveColorMode = colorMode ?? storeColorMode;
  const effectiveThemeVariant = themeVariant ?? storeThemeVariant;
  const systemMode = useSystemColorMode();
  const themeConfig = getThemeConfig(effectiveThemeVariant as any);
  const resolvedMode =
    effectiveColorMode === 'auto' ? systemMode : effectiveColorMode;
  const modeStyles =
    resolvedMode === 'dark'
      ? themeConfig.themeStyles.dark
      : themeConfig.themeStyles.light;
  const themeBackground =
    (modeStyles as Record<string, string>).backgroundColor ?? '';

  return (
    <Box
      flex={1}
      minHeight={0}
      height="100%"
      position="relative"
      overflow="hidden"
      bg="canvas.default"
    >
      {/*
       * Drawn without a runtime, the editor stays mounted while the kernel
       * arrives: swapping it for the skeleton unmounted the editor the
       * mirror and the person were writing in, and the one drawn after was
       * a new, empty editor nobody mirrored.
       */}
      {activeServiceManager || withoutRuntime ? (
        <ThemeRoot
          inherit={inheritTheme}
          colorMode={effectiveColorMode}
          themeConfig={themeConfig}
        >
          <JupyterReactTheme
            colormode={resolvedMode}
            backgroundColor={themeBackground}
          >
            <Box
              sx={{
                position: 'absolute',
                inset: 0,
                display: 'flex',
                flexDirection: 'column',
                minHeight: 0,
                overflow: 'hidden',
                overscrollBehaviorY: 'contain',
                padding: 2,
                backgroundColor: themeBackground,
                /*
                 * The variable Lexical's own stylesheets paint from.
                 *
                 * `Editor.css`, `Rich.css` and `TableNode.css` all write
                 * `background: var(--bgColor-default, #fff)` — they are theme-
                 * aware by design, and go white only where that variable is
                 * undefined. In the lexical package's own examples it is
                 * defined, because `LexicalPrimerThemeProvider` wraps them in a
                 * `DatalayerThemeProvider`; here the host owns the theme and
                 * this subtree never inherited it.
                 *
                 * Defining it here fixes every one of those rules at once,
                 * rather than class by class: an emotion rule and
                 * `.editor-shell .editor-container` have the same
                 * specificity, so which one wins comes down to stylesheet
                 * order.
                 */
                '--bgColor-default': themeBackground,
                '& .editor-shell': {
                  backgroundColor: themeBackground,
                  borderRadius: 2,
                  display: 'flex',
                  flexDirection: 'column',
                  minHeight: 0,
                  flex: 1,
                  // The shared lexical stylesheet caps `.editor-shell` at
                  // `max-width: 1100px; margin: 20px auto`, which leaves the
                  // ephemeral document narrow and centered. Take the full
                  // wrapping box width instead (matching the ui LiterateEditor,
                  // whose root is `.editor-container` with no such cap).
                  maxWidth: 'none',
                  width: '100%',
                  margin: 0,
                },
                '& .editor-container': {
                  backgroundColor: themeBackground,
                  display: 'flex',
                  flexDirection: 'column',
                  minHeight: 0,
                  flex: 1,
                  width: '100%',
                  maxWidth: 'none',
                  margin: 0,
                },
                '& .editor-inner': {
                  backgroundColor: themeBackground,
                  display: 'flex',
                  flexDirection: 'column',
                  minHeight: 0,
                  flex: 1,
                  width: '100%',
                  maxWidth: 'none',
                },
                '& .editor-scroller': {
                  minHeight: 0,
                  flex: 1,
                  overflow: 'auto',
                  width: '100%',
                  maxWidth: 'none',
                },
                '& .editor': {
                  minHeight: '100%',
                  width: '100%',
                  maxWidth: 'none',
                  margin: 0,
                },
                '& .editor-input': {
                  backgroundColor: themeBackground,
                  width: '100%',
                  maxWidth: 'none',
                  margin: 0,
                },
                '& .ContentEditable__root': {
                  width: '100%',
                  maxWidth: 'none',
                  margin: 0,
                },
                '& [role="toolbar"][aria-label="Editor toolbar"]': {
                  backgroundColor: themeBackground,
                },
              }}
            >
              <LexicalConfigProvider
                lexicalId={documentId}
                serviceManager={activeServiceManager ?? undefined}
              >
                <LexicalExtensionComposer
                  extension={extension}
                  contentEditable={null}
                >
                  <EditorCollaborationContext.Provider
                    value={collaborationState}
                  >
                    <CommentsProvider>
                      <ToolbarContext>
                        <div className="editor-shell">
                          {showToolbar ? (
                            <DocumentToolbar
                              setIsLinkEditMode={setIsLinkEditMode}
                              extraItems={toolbarExtraItems}
                            />
                          ) : null}
                          <div className="editor-container">
                            {isCollaborative ? (
                              // Who else is in the document, and whether it
                              // is view only: drawn here by the room.
                              <div
                                className="editor-collaboration"
                                ref={setCollaborationHeader}
                                style={{
                                  display: 'flex',
                                  alignItems: 'center',
                                  justifyContent: 'flex-end',
                                  minHeight: 28,
                                  padding: '4px 8px',
                                }}
                              />
                            ) : null}
                            <div className="editor-inner">
                              {room ? (
                                <Suspense fallback={null}>
                                  <EditorCollaboration
                                    collaboration={room}
                                    header={collaborationHeader}
                                    onState={setReported}
                                  />
                                </Suspense>
                              ) : null}
                              <LexicalStatePlugin />
                              {collaborationError ? (
                                <Flash variant="danger">
                                  {collaborationError}
                                </Flash>
                              ) : documentReady ? (
                                <div className="editor-scroller">
                                  <div className="editor" ref={onAnchorRef}>
                                    <ContentEditable
                                      className="editor-input"
                                      aria-label="Ephemeral document editor"
                                    />
                                  </div>
                                </div>
                              ) : (
                                <DocumentSkeleton maxWidth="100%" />
                              )}
                              {!isCollaborative && (
                                <OnChangePlugin onChange={handleChange} />
                              )}
                              <HistoryTogglePlugin disabled={isCollaborative} />
                              {!isCollaborative && (
                                <LoadContentPlugin content={initialContent} />
                              )}
                              <TableCellResizerPlugin />
                              <TableActionMenuPlugin />
                              <TableHoverActionsV2Plugin />
                              <ComponentPickerMenuPlugin
                                kernel={documentKernel}
                              />
                              <JupyterInputOutputPlugin
                                kernel={documentKernel}
                              />
                              <DocumentKernelPlugin
                                kernel={documentKernel}
                                awaiting={awaitingKernel || isRuntimeStarting}
                              />
                              {floatingAnchorElem && (
                                <>
                                  <DraggableBlockPlugin
                                    anchorElem={floatingAnchorElem}
                                  />
                                  <FloatingTextFormatToolbarPlugin
                                    anchorElem={floatingAnchorElem}
                                    setIsLinkEditMode={setIsLinkEditMode}
                                  />
                                  <CodeActionMenuPlugin
                                    anchorElem={floatingAnchorElem}
                                  />
                                </>
                              )}
                            </div>
                          </div>
                        </div>
                      </ToolbarContext>
                    </CommentsProvider>
                  </EditorCollaborationContext.Provider>
                </LexicalExtensionComposer>
              </LexicalConfigProvider>
            </Box>
          </JupyterReactTheme>
        </ThemeRoot>
      ) : isRuntimeStarting ? (
        // The document's shape while its runtime starts, where the document
        // will be — not a wheel, which says nothing about what is coming.
        <ThemeRoot
          inherit={inheritTheme}
          colorMode={effectiveColorMode}
          themeConfig={themeConfig}
        >
          <Box
            position="absolute"
            inset={0}
            display="flex"
            flexDirection="column"
            padding={2}
            backgroundColor={themeBackground}
          >
            <DocumentSkeleton label="Starting the document" maxWidth="100%" />
          </Box>
        </ThemeRoot>
      ) : null}
    </Box>
  );
}

export default EphemeralDocument;
