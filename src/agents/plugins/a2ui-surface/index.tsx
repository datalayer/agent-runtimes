/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * `@datalayer/agent-plugin-a2ui-surface` — an agent's generated surfaces,
 * drawn in the transcript and submitted back to it.
 *
 * An agentspec binds a tool's result to a renderer by name:
 *
 * ```yaml
 * frontend_render_tools:
 *   - tool: render_a2ui_surface
 *     renderer: a2ui-surface
 * ```
 *
 * The spec can say that and nothing more — what the renderer does is
 * frontend behaviour. This plugin is that behaviour, out of the box: every
 * tool any spec binds to `a2ui-surface` is drawn as a live A2UI surface
 * where the tool result lands, its submissions are checked against the
 * rules the tool shipped, and a submission that passes goes back to the
 * agent as the reader's next turn (see `chat/messages/formSubmission`).
 *
 * In the preset, one instance per workspace, so an agent whose spec names
 * the renderer needs no example code at all; a host that wants to know what
 * was drawn or submitted asks for its own instance with callbacks.
 *
 * @module agents/plugins/a2ui-surface
 */

import type { JSX } from 'react';
import { useEffect } from 'react';
import { contribution, definePlugin } from '@datalayer/reactor';
import type { ReactorPlugin } from '@datalayer/reactor';
import { Renderers, ToolBindings } from '@datalayer/reactor/ui';
import {
  defineRenderer,
  type RendererProps,
} from '@datalayer/reactor/ui/react';
import type { ToolCallRenderContext } from '../../../types/chat';
import { AGENTSPECS } from '../../../specs/agents';
import { AgentSlots, type AgentWorkspaceContext } from '../../core';
import { ANSWER_DISPLAY_TYPE } from './toolResult';
import type { SurfaceRendered, SurfaceSubmitted } from './SurfaceToolResult';
import { AnswerShowsView, SurfaceToolResult } from './lazy';
import { uiManifestOf } from '../../uiManifest';

export const A2UI_SURFACE_PLUGIN_NAME = '@datalayer/agent-plugin-a2ui-surface';

/** The renderer name a spec binds a tool to. */
export const A2UI_SURFACE_RENDERER = 'a2ui-surface';

/** The display type this plugin draws: a tool result that is an A2UI surface. */
export const A2UI_SURFACE_TYPE = 'application/vnd.datalayer.a2ui.surface+json';

/**
 * Every tool some spec binds to this renderer.
 *
 * Read from the specs rather than from the workspace's current agent: a
 * tool result arrives named by its tool, and a name bound in any spec is a
 * surface wherever it turns up.
 */
export function surfaceToolNames(): Set<string> {
  const names = new Set<string>();
  for (const spec of Object.values(AGENTSPECS)) {
    for (const binding of spec.frontendRenderTools ?? []) {
      if (binding.renderer === A2UI_SURFACE_RENDERER) {
        names.add(binding.tool);
      }
    }
  }
  return names;
}

export type A2uiSurfacePluginOptions = {
  /** Told when a surface has been drawn from a tool result. */
  onRendered?: (rendered: SurfaceRendered) => void;
  /** Told when a submission passed its checks and went to the agent. */
  onSubmitted?: (submitted: SurfaceSubmitted) => void;
};

let counter = 0;

/**
 * An instance of the plugin, with a host's callbacks.
 *
 * The chat reaches a workspace's `send` only through slot props, so the
 * plugin keeps a silent component in the chat's title-bar slot — it draws
 * nothing and holds the `send` of the workspace it is in. The slot is asked
 * whether anyone contributed before it is drawn, so this costs the header
 * no space.
 */
export function createA2uiSurfacePlugin(
  options: A2uiSurfacePluginOptions = {},
): ReactorPlugin<Record<string, never>, unknown, unknown> {
  const id = `a2ui-surface-${(counter += 1)}`;
  let currentSend:
    | ((
        message: string,
        forwardedProps?: Record<string, unknown>,
      ) => string | void)
    | undefined;
  const send = (
    message: string,
    forwardedProps?: Record<string, unknown>,
  ): boolean => {
    if (!currentSend) {
      return false;
    }
    // The chat answers why it could not send, when it could not.
    return !currentSend(message, forwardedProps);
  };

  function Capture({
    workspace,
  }: {
    workspace?: AgentWorkspaceContext;
  }): JSX.Element | null {
    const workspaceSend = workspace?.viewControls.send;
    useEffect(() => {
      currentSend = workspaceSend;
      return () => {
        if (currentSend === workspaceSend) {
          currentSend = undefined;
        }
      };
    }, [workspaceSend]);
    return null;
  }

  // A failed call is the chat's to draw: its default card says what went
  // wrong, and a spinner that never ends would say nothing at all. Every
  // other tool is another plugin's, or the chat's own row: this plugin binds
  // only the tools some spec bound to it.
  function Surface({
    context,
  }: RendererProps<ToolCallRenderContext>): JSX.Element | null {
    if (!context) {
      return null;
    }
    if (context.status === 'error') {
      return <>{context.defaultUI}</>;
    }
    return (
      <SurfaceToolResult
        key={context.toolCallId}
        context={context}
        send={send}
        onRendered={options.onRendered}
        onSubmitted={options.onSubmitted}
      />
    );
  }

  // What an agent's answer shows: its buttons press
  // what the display offered, through the workspace's chat.
  function Answer({ display }: RendererProps): JSX.Element {
    return <AnswerShowsView display={display} send={send} />;
  }

  const plugin = definePlugin({
    // The plugin of a reactor by its own name; one a host adds beside it,
    // with its callbacks, by a name of its own.
    name:
      options.onRendered || options.onSubmitted
        ? `${A2UI_SURFACE_PLUGIN_NAME}-${id}`
        : A2UI_SURFACE_PLUGIN_NAME,
    ...uiManifestOf('a2ui-surface'),
    contributes: [
      contribution(
        Renderers,
        defineRenderer({
          type: A2UI_SURFACE_TYPE,
          component: Surface,
          // A host's own instance, with its callbacks, over the preset's.
          rank: options.onRendered || options.onSubmitted ? 1 : 0,
        }),
        { id },
      ),
      contribution(
        Renderers,
        defineRenderer({ type: ANSWER_DISPLAY_TYPE, component: Answer }),
        { id: `${id}:answer` },
      ),
      ...[...surfaceToolNames()].map(tool =>
        contribution(
          ToolBindings,
          { tool, type: A2UI_SURFACE_TYPE },
          { id: `${id}:${tool}` },
        ),
      ),
    ],
    build() {
      return {
        components: [
          { slot: AgentSlots.chatHeader, id, Component: Capture as never },
        ],
      };
    },
  });
  return plugin as unknown as ReactorPlugin<
    Record<string, never>,
    unknown,
    unknown
  >;
}

/**
 * An instance, for a page with one workspace. The preset makes one per
 * workspace (`createA2uiSurfacePlugin()`): an instance holds its
 * workspace's `send`, which two chats on a page must not share (a form
 * submitted in one would be said in the other).
 */
export const A2uiSurfacePlugin = createA2uiSurfacePlugin();

export type { SurfaceRendered, SurfaceSubmitted } from './SurfaceToolResult';
export { AnswerShowsView } from './AnswerShows';
export {
  ANSWER_DISPLAY_TYPE,
  answerPress,
  answerSurface,
  readA2uiToolResult,
  validateA2uiField,
  validateA2uiSubmission,
  type A2uiFieldRule,
  type A2uiToolResult,
  type AnswerPress,
} from './toolResult';
export default A2uiSurfacePlugin;
