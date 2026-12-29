/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * An agent, rendered: the Agent workspace configured from an Agentspec.
 *
 * One renderer for every place an agent appears — the Studio's
 * Preview, its hosted page, an embed, the home page — so that what a builder
 * sees while building is what its users get. It is not a second shell: it is
 * `AgentEmbed`, given
 *
 * - an **agent plugin** (`defineAgentPlugin`): the agent that answers,
 *   created with the agent in its payload — so the runtime reaches only
 *   what the agent connects to and enforces its rules before every tool
 *   call — and the agent's starters as the openers of the empty chat;
 * - its **layout**, as `interface.layout` says (`agentLayoutOptions`),
 * on the workspace's own `page-layout` plugin: `chat` is the
 *   conversation alone, with the A2UI surfaces its answers draw; `page` is
 *   the page on a sheet with the composer over it and the conversation in a
 *   panel the composer's display modes open; `split` is the conversation and
 *   the page side by side, a hairline between them to drag;
 * - its **page**, when it has one (`hasAgentPage`: a chat, a widget or a worker
 *   with a `page` or `split` layout): its A2UI surface drawn by the
 *   `app-page` plugin, in place of the notebook and the document, fed from
 *   the conversation and answered through it (`AGENT_KIND_PATHS`), with the
 *   Canvas's block plugins (`CANVAS_BLOCK_PLUGINS`), whose blocks are what
 *   the page draws;
 * - a **decision**: a workspace without a conversation whose one view is the
 *   page its host draws (`page`) — the Studio's run page, at its
 *   address and embedded;
 * - its **frame**, when the host asks (`frame`): the `window-frame` plugin's
 *   window, its title the agent's face and name;
 * - its **language**: what a person reads of it — its name,
 *   welcome, starters, settings, commands, modes and profiles — in the first
 *   language they prefer that its Agentspec is translated into (`language`,
 *   else the browser's), its own words otherwise (`translatedAgentspec`);
 *   what it does is the same in every language;
 * - its **sidebar**, when the host asks (`sidebar`): its rules and
 *   the approvals waiting for the person (`app-rules`), what it did
 *   (`app-activity`), and its computer, live (`app-computer`), beside
 *   its page — what its builder reads in the Studio's Preview.
 *
 * Which plugins a kind needs, and how its workspace is laid out, is one
 * function: `agentPreset`, the preset per kind, as `agentPlugins` is for the
 * examples.
 *
 * @module agents/agents/AgentRenderer
 */

import { useMemo, type ComponentType } from 'react';
import {
  contribution,
  defineExtension,
  definePlugin,
  type PlatformInput,
  type PluginRef,
  type ReactorExtension,
  type ReactorPlugin,
} from '@datalayer/reactor';
import { themeAccentVars, useSystemColorMode } from '@datalayer/primer-addons';
import type { AgentSpec } from '../../types/agentspecs';
import type { ThemeOverrides } from '../../types/chat';
import { defineAgentCapacityPlugin } from '../plugins/agent-capacity';
import {
  AGENT_PAGE_SURFACE,
  defineAgentHostPagePlugin,
  defineAgentPagePlugin,
  hasAgentPage,
  type AgentHostPageProps,
} from '../plugins/app-page';
import {
  CANVAS_BLOCK_PLUGINS,
  canvasBlocksPluginName,
} from '../plugins/canvas-blocks';
import { WorkspaceAgent } from '../core';
import { AgentEmbed, type AgentEmbedProps } from '../embed/AgentEmbed';
import type { AgentPresetOptions } from '../presets';
import {
  agentUiChoicesOf,
  agentUiPluginsFor,
  resolveAgentOf,
  effectiveUiOf,
  lockedUiPluginsFor,
} from '../agentUiPlugins';
import { customUiPluginsFor } from '../plugins/custom-ui';
import { drawnUiOf, dumpAgentspec } from './agentspec';
import { defineAgentActivityPlugin } from '../plugins/app-activity';
import { AgentElementsPlugin } from '../plugins/app-elements';
import {
  defineAgentComponentsPlugin,
  hasCustomComponents,
} from '../plugins/app-components';
import { defineAgentComputerPlugin } from '../plugins/app-computer';
import { defineAgentRulesPlugin } from '../plugins/app-rules';
import type { ChatSaid } from '../plugins/chat';
import {
  defineAgentComposerPlugin,
  needsAgentComposer,
  startersAsOpeners,
} from './AgentComposer';
import { modeEffect } from './composer';
import { preferredLanguages, translatedAgentspec } from './language';
import { defineAgentFeedbackPlugin } from './AgentFeedback';
import { defineAgentKeptPlugin } from './AgentKept';
import { keepsFeedback } from './feedback';
import { keptBeforeFirstMessage } from './kept';
import type { PresenceState } from '../../chat/presence/presenceStatus';
import { ChatLanguage } from '../../chat/ChatLanguage';
import { chatVoiceOf, type ChatVoicePlace } from '../../voice/chatVoice';
import { keptAudioDays } from '../../voice/keptSound';
import { defineAgentRuntimePlugin } from './AgentRuntimePlugins';
import { hasFolderModules } from './customComponents';
import { agentPluginPair } from './pluginPair';
import { visitorAgentOf } from './visitorToken';
import { defineAgentBrowserSandboxPlugin } from './AgentBrowserSandbox';
import { browserSandboxNote, runsCodeInSandbox } from './browserSandbox';
import { ownPromptOf, runsAsExtended } from './agent';
import type { RuntimeEngine } from '../../specs/runtimeEngines';

/**
 * The id of the agent it runs as, without its version: the one it extends
 * (`runsAsExtended`), else itself.
 */
export const agentIdOf = (
  app: Pick<AgentSpec, 'id' | 'extends'> &
    Partial<Pick<AgentSpec, 'systemPromptAppend'>>,
): string => {
  const reference = runsAsExtended({
    ...app,
    systemPromptAppend: app.systemPromptAppend ?? '',
  })
    ? app.extends
    : app.id;
  const at = reference.lastIndexOf(':');
  return at > 0 && reference.slice(at + 1).includes('.')
    ? reference.slice(0, at)
    : reference;
};

/**
 * The plugin that makes an Agent workspace run an agent.
 *
 * Its page plugin of the pair: named `agent-app-<id>`, as its
 * runtime's plugin is, and requiring it — so that it stands down while its
 * runtime does not hold the agent, and comes back when it does
 * (`AgentRuntimePlugins` follows the runtime).
 *
 * The agent is created with the agent's own document (`agentspec`) in
 * its payload; a runtime that knows agents configures the agent from
 * it, and one that does not creates the agent alone — the agent is
 * then shown and not enforced, which is why a hosted agent only runs
 * on a runtime that does.
 *
 * An agent run by a team is not supported in the workspace yet: a team
 * is not an agent spec, and is refused here rather than launched as one.
 */
export function defineAgentPlugin(
  app: AgentSpec,
  shown: AgentSpec = app,
  {
    agentOnRuntime = false,
  }: {
    /**
     * Its agent is one already on a runtime, made there from its agentspec
     * and not from the agent (a person's own agent, `Agent`'s
     * runtime mode): the runtime holds no plugin of the agent, so the
     * page's requires none.
     */
    agentOnRuntime?: boolean;
  } = {},
): ReactorPlugin<Record<string, never>, unknown, unknown> {
  const pair = agentPluginPair(app.id);
  return defineAgentCapacityPlugin({
    key: `app-${app.id}`,
    name: pair.page.name,
    ...(agentOnRuntime
      ? {}
      : { requiredBackendPlugins: pair.page.requiredBackendPlugins }),
    // What a person reads is in their language; what it is created
    // with is its own Agentspec.
    displayName: shown.name,
    description: shown.description || `The ${shown.name} agent`,
    specId: agentIdOf(app),
    emoji: app.emoji,
    createPayload: {
      name: app.id,
      agentspec: dumpAgentspec(app),
      // Its shell is its code: Codemode's `execute_code`, only when it is on,
      // as on Datalayer (`agentDatalayerCreatePayload`).
      enable_codemode: Boolean(app.permissions?.computer?.shell),
      ...(app.model ? { model: app.model } : {}),
    },
    // Its starters, each under its category; with profiles, the
    // composer offers the profile's in their place.
    suggestions: startersAsOpeners(shown.suggestions),
    // In the page, the agent is told what a runtime tells it: its own
    // spec's prompt, then the agent's instructions; on the
    // agent's model when it names one (`agents/agents/agent`). An agent
    // that computes in code is told where its code runs there, and where its
    // documents are (`browserSandbox`).
    instructions: runsCodeInSandbox(app)
      ? [ownPromptOf(app), browserSandboxNote(app)].filter(Boolean).join('\n\n')
      : ownPromptOf(app),
    model: app.model,
    // Its modes and its profiles, as the session API
    // applies them: the profile's instructions and those of the options
    // chosen, and the model one names, for the run they are sent with.
    ...((app.interface.modes ?? []).length > 0 ||
    (app.interface.profiles ?? []).length > 0
      ? {
          modeEffect: (chosen: Record<string, string>, profile?: string) =>
            modeEffect(app, chosen, profile),
        }
      : {}),
  });
}

/**
 * The agent on the page: its plugins delivered as one extension named
 * as its plugin pair is, `agent-app-<id>` — the extension its runtime's plugin
 * says too, so that Reactor's manager ("Delivered by") and graph show the
 * page's plugins and the runtime's as one agent.
 */
export function agentExtension(
  app: AgentSpec,
  shown: AgentSpec,
  plugins: PluginRef[],
): ReactorExtension {
  return defineExtension({
    name: agentPluginPair(app.id).extension,
    displayName: shown.name,
    description: shown.description || `The ${shown.name} agent`,
    emoji: app.emoji,
    version: app.version,
    plugins: [workspaceAgentPlugin(app, shown), ...plugins],
  });
}

/**
 * The agent itself, said to the workspace (`WorkspaceAgent`): what a
 * host's plugin reads of the agent it was added to — the left panel's
 * presentation reads its `presentation`, its name and its face — in the
 * words the person reads.
 */
export function workspaceAgentPlugin(
  app: AgentSpec,
  shown: AgentSpec,
): PluginRef {
  return definePlugin({
    name: `agent-app-${app.id}-application`,
    displayName: `${shown.name}: the agent`,
    description: `The Agentspec of ${shown.name}, for the plugins its host adds to it.`,
    octicon: 'apps',
    emoji: app.emoji,
    contributes: [
      contribution(
        WorkspaceAgent,
        // Its presentation its agent's where it says none (`resolveAgentOf`).
        { app: resolveAgentOf(shown) },
        { id: 'application' },
      ),
    ],
  }) as PluginRef;
}

/** Which instance of an agent runs, as the platform knows it. */
export type AgentInstance = {
  /** Its `app` item. */
  agentspecUid?: string;
  /** The deployment it runs as, when it is one. */
  deploymentUid?: string;
  /** The version that runs. */
  version?: number;
  /**
   * The organization it belongs to: its agent keeps to that organization's
   * contexts, read by the runtime from IAM; unsaid for an
   * agent of nobody's organization.
   */
  organizationUid?: string;
  /**
   * What runs and hosts its agent, as its deployment says (`runtime_engine`):
   * a Kagent deployment's runtime is launched on Kagent. Unsaid, its agent
   * spec's engine applies.
   */
  runtimeEngine?: Exclude<RuntimeEngine, 'agentcore'>;
};

export type AgentRendererProps = Omit<AgentEmbedProps, 'agentId'> & {
  /** The agent to render. */
  app: AgentSpec;
  /** What its record is kept under, on Datalayer: the agent, its deployment. */
  instance?: AgentInstance;
  /**
   * Told what the agent is doing — idle, thinking, working, waiting for
   * you — for a host that draws its face in a frame of its own. A
   * stable function, such as a state setter.
   */
  onPresence?: (state: PresenceState) => void;
  /**
   * Its deployment is paused, as its host knows it: its chat
   * says *Paused* beside its face and its assistant dozes.
   */
  paused?: boolean;
  /**
   * Told what the agent last said, and whether its newest words are
   * an answer — for a host that says them outside the conversation: the
   * embed's floating chrome, its balloon and its blink. A stable
   * function, such as a state setter.
   */
  onSaying?: (said: ChatSaid) => void;
  /**
   * Draw its rules and the approvals waiting for the person, and its
   * activity, beside its page: what its builder reads in the
   * Studio's Preview. The activity is read from its record, kept under
   * `instance.agentspecUid`.
   */
  sidebar?: boolean;
  /**
   * Draw its computer alone beside its page: what a deployment's
   * owner and the editors of its agent see of it at its address — its
   * runtime shows it to them only. Implied by `sidebar`.
   */
  computer?: boolean;
  /**
   * Draw the agent in a window (the `window-frame` plugin), its title
   * the agent's face and name. A host's own `frameTitle` wins.
   */
  frame?: boolean;
  /**
   * The page a host draws for a kind the workspace has no page for: a
   * decision's. The workspace's one view. A component defined once,
   * outside the host's render: a new one would be a new plugin, and restart
   * the workspace.
   */
  page?: ComponentType<AgentHostPageProps>;
  /**
   * The UI plugins its organization has turned off (`plugins_off`, catalogue
   * ids such as 'a2ui'): their blocks are off its page as they are off its
   * Canvas's palette. Compared by content.
   */
  pluginsOff?: readonly string[];
  /**
   * The language the person reads it in, as BCP 47 tags it (`fr`, `pt-BR`):
   * the platform's setting when the host knows it. The browser's languages
   * when unsaid.
   */
  language?: string;
  /**
   * Where its voice runs, as its host knows it: the speech
   * service's origin and the token it is asked with, and the browser's
   * models (Datalayer's CDN when unsaid). Given, an agent whose
   * `voice` is on has the microphone in its composer and its
   * answers heard; a host that gives none draws it without a voice.
   */
  speech?: Omit<ChatVoicePlace, 'consentKey' | 'language'>;
  /**
   * The agent that answers, by its name on the runtime it already runs on
   * (`datalayerOnRuntime`): a person's own agent, launched from its agentspec
   * (`Agent`'s runtime mode). Its page plugin then requires nothing of
   * that runtime, which holds no plugin of the agent. Unsaid, the
   * agent's own agent, made under its id.
   */
  agentId?: string;
};

/** What `interface.layout` sets on the workspace. */
export type AgentLayoutOptions = Pick<
  AgentPresetOptions,
  | 'editors'
  | 'showViewSelector'
  | 'defaultEditor'
  | 'pageLayout'
  | 'pageLayoutArrangement'
  | 'pageLayoutPrompt'
  | 'pageLayoutPromptAnchor'
  | 'pageLayoutTurnPanelFooter'
>;

/**
 * The workspace an agent's layout asks for.
 *
 * - `chat`: the conversation alone — no editor, no page, no strip.
 * - `page`: the page layout — its page (or, without one, the editors) on the
 *   sheet; the composer a card over it, starting at the bottom, whose display
 *   modes put it in the conversation panel beside, over or in the corner of
 *   the page; the current turn under the composer, its copy and dismiss only.
 * - `split`: the page layout's split — the conversation on the left with its
 *   composer, the page on the right, a hairline between them to drag.
 *
 * With a page, the page is the one editor, opened, without a strip to swap
 * it; without one (a decision, whose page is the Studio's), the editors stay.
 */
export function agentLayoutOptions(
  app: Pick<AgentSpec, 'kind' | 'interface' | 'extends'>,
): AgentLayoutOptions {
  const layout = app.interface.layout;
  if (layout === 'chat') {
    return { editors: false, showViewSelector: false };
  }
  const withPage = hasAgentPage(app);
  return {
    editors: !withPage,
    showViewSelector: !withPage,
    ...(withPage ? { defaultEditor: AGENT_PAGE_SURFACE } : {}),
    pageLayout: true,
    pageLayoutArrangement: layout === 'split' ? 'split' : 'page',
    pageLayoutPrompt: 'floating',
    pageLayoutPromptAnchor: 'bottom',
    pageLayoutTurnPanelFooter: 'actions',
  };
}

/** What a kind of agent is drawn with: its plugins, and its workspace. */
export type AgentPreset = {
  plugins: PluginRef[];
  workspace: AgentLayoutOptions &
    Pick<AgentPresetOptions, 'conversation' | 'disabledUi'>;
};

/**
 * The plugins an agent's kind needs, and how its workspace is laid
 * out: the preset per kind, as `agentPlugins` is for the examples.
 *
 * - a **chat**, a **widget**, a **worker**: its agent (`defineAgentPlugin`);
 *   its page (`app-page`) when it has one, with the Canvas's block plugins
 *   but those of the UI plugins its organization turned off (`pluginsOff`),
 *   whose contributions are the blocks it may draw; a thumb and a
 *   comment on each answer when its record keeps feedback; its
 *   commands in the composer's `/` menu and its modes beside it; the
 *   side panel and the pages its code opens (`app-elements`); the
 *   components its developer wrote (`app-components`); what it
 *   keeps and for how long, under its prompt before the first message, when
 *   `kept` says it; with
 *   `sidebar`, its rules and approvals card, its activity feed and its
 *   computer; with `computer`, its computer alone — at its
 *   address, for its owner and the editors of its agent;
 *   laid out as `interface.layout` says;
 * - a **decision**: the page its host draws (`page`), as the one view of a
 *   workspace without a conversation.
 *
 * An agent that cannot be drawn is refused with a sentence: a
 * decision without its host's page, an agent run by a team.
 */
export function agentPreset(
  app: AgentSpec,
  options: {
    page?: ComponentType<AgentHostPageProps>;
    pluginsOff?: readonly string[];
    /** Its rules and approvals, its activity and its computer, beside its page. */
    sidebar?: boolean;
    /** Its computer alone beside its page: for its owner and editors at its address. */
    computer?: boolean;
    /** What its record is kept under: its activity's. */
    agentspecUid?: string;
    /**
     * The agent as the person reads it: its words in their
     * language. Its own when unsaid.
     */
    shown?: AgentSpec;
    /**
     * Say what it keeps before the first message: at its address and
     * embedded, not in its builder's Preview — to a `visitor` not signed
     * in, that nothing is kept.
     */
    kept?: { visitor: boolean };
    /**
     * Run on behalf of an anonymous visitor (`datalayerVisitors`), deployed or not:
     * its UI that needs no connection, and what needs one locked in the
     * title bar. Unsaid, `kept.visitor`.
     */
    visitor?: boolean;
    /**
     * Its agent is already on a runtime, made from its agentspec (a
     * person's own agent): its page plugin requires nothing of that runtime,
     * which holds no plugin of the agent, and nothing follows it.
     */
    agentOnRuntime?: boolean;
  } = {},
): AgentPreset {
  if (app.kind === 'decision') {
    if (!options.page) {
      throw new Error(
        `“${app.name}” is a decision, whose page is drawn by where it runs: none was given here.`,
      );
    }
    return {
      plugins: [defineAgentHostPagePlugin(app, options.page)],
      workspace: {
        conversation: false,
        editors: false,
        showViewSelector: false,
      },
    };
  }
  const withPage = hasAgentPage(app);
  // Its words said over its agent's: its agent's description and
  // presentation where it says none (`resolveAgentOf`).
  const shown = resolveAgentOf(options.shown ?? app);
  // The blocks its Canvas offers: those of the UI plugins not turned off.
  const off = new Set((options.pluginsOff ?? []).map(canvasBlocksPluginName));
  const blocks = CANVAS_BLOCK_PLUGINS.filter(plugin => !off.has(plugin.name));
  const visitor = options.visitor ?? options.kept?.visitor ?? false;
  /*
   * What its agent would bring that needs a visitor's own connection — its
   * spec's `ui` and every MCP server's and skill's, optional ones too,
   * whatever it runs. The workspace allocates a bootstrap spec, not this
   * one: the agent's base agent is named here.
   */
  const keptFromVisitor = visitor
    ? [
        ...(app.ui ?? []),
        ...(app.extends
          ? agentUiChoicesOf(agentIdOf({ id: app.extends, extends: '' }))
          : []),
      ]
    : [];
  return {
    plugins: [
      defineAgentPlugin(app, shown, { agentOnRuntime: options.agentOnRuntime }),
      // What its runtime holds, told to the page, and its packaged
      // page side read from it when its components are files of its folder
      // — not for an agent that is not the agent's own.
      ...(options.agentOnRuntime
        ? []
        : [
            defineAgentRuntimePlugin(app.id, {
              pageSide: hasFolderModules(app),
            }),
          ]),
      // Its code in the browser's sandbox, when it turns in the page and
      // computes in code: `execute_code`, its documents there.
      ...(runsCodeInSandbox(app) ? [defineAgentBrowserSandboxPlugin(app)] : []),
      ...(withPage ? [defineAgentPagePlugin(shown), ...blocks] : []),
      // The components its developer wrote: blocks of its page
      // and renderers of its page, its elements and its answers — its own.
      ...(hasCustomComponents(app) ? [defineAgentComponentsPlugin(app)] : []),
      // Its commands in the composer's `/` menu, its modes and its profiles
      // beside the composer and what a person may attach
      // there: only for an agent that has some.
      ...(needsAgentComposer(app) ? [defineAgentComposerPlugin(shown)] : []),
      // A thumb and a comment on each answer, kept in its record: only for an agent whose record keeps feedback.
      ...(keepsFeedback(app) ? [defineAgentFeedbackPlugin(app)] : []),
      // What it keeps, and for how long, before anything is said.
      ...(options.kept
        ? [
            defineAgentKeptPlugin(
              app,
              keptBeforeFirstMessage(app, options.kept),
            ),
          ]
        : []),
      // What its builder reads beside its page: its rules and the
      // approvals waiting, and what it did.
      ...(options.sidebar
        ? [
            defineAgentRulesPlugin(app),
            defineAgentActivityPlugin(app, options.agentspecUid),
            // Its computer, live.
            defineAgentComputerPlugin(app),
          ]
        : options.computer
          ? [defineAgentComputerPlugin(app)]
          : []),
      // What its code opens beside the conversation: a side
      // panel, a page of its own; nothing drawn while nothing is open.
      AgentElementsPlugin,
      // Its UI plugins, said over its agent's (`effectiveUiOf`): its agent's `ui` first (the Marketer's post
      // previews, the Shopper's basket…), then its own, each once — to a
      // visitor, only those that need no connection of theirs.
      // The Composer button besides, every chat's unless it leaves it out
      // (`drawnUiOf`).
      ...agentUiPluginsFor(drawnUiOf({ ...app, ui: effectiveUiOf(app) }), {
        anonymous: visitor,
      }),
      // The UI its builder defined in the Studio, without code
      // (`customUi`): cards, buttons and indicators that only show what its
      // tools answered and send turns in the person's name — a visitor's
      // too. A definition the rules refuse refuses the agent, with why.
      ...customUiPluginsFor(app.customUi),
      // To a visitor, what of it needs their own connection, locked in the
      // title bar, each signing them in.
      ...(visitor ? lockedUiPluginsFor(keptFromVisitor) : []),
    ],
    workspace: {
      ...agentLayoutOptions(app),
      // And named by the limited-preview indicator as disabled: the agent's own, not the bootstrap spec's.
      ...(visitor ? { disabledUi: keptFromVisitor } : {}),
    },
  };
}

/**
 * What an agent's base agent is created with on a Datalayer runtime: under
 * the agent's id, over AG-UI, with the agent's own document —
 * so that the runtime registers it and decides every tool call by its rules,
 * as `agent specs run --cloud` does. One payload for every
 * place it runs, all of them the workspace (`AgentRenderer`): the Studio's
 * Preview, the hosted page, and the embed inline and floating.
 */
export function agentDatalayerCreatePayload(
  app: AgentSpec,
  instance?: AgentInstance,
): Record<string, unknown> {
  return {
    // Under the agent's id, over AG-UI: what the workspace's
    // chat addresses (`AgentRenderer` gives it as `agentId`).
    name: app.id,
    transport: 'ag-ui',
    agent_spec_id: agentIdOf(app),
    agentspec: dumpAgentspec(app),
    // Codemode calls every tool through `execute_code`, which an
    // agent without a shell is refused: its tools are called
    // one by one instead, each decided by its rules.
    enable_codemode: Boolean(app.permissions?.computer?.shell),
    ...(instance
      ? {
          agentspec_instance: {
            agentspec_uid: instance.agentspecUid ?? '',
            deployment_uid: instance.deploymentUid ?? '',
            version: instance.version ?? 0,
            ...(instance.organizationUid
              ? { organization_uid: instance.organizationUid }
              : {}),
            ...(instance.runtimeEngine
              ? { runtime_engine: instance.runtimeEngine }
              : {}),
          },
        }
      : {}),
  };
}

/**
 * An agent in an Agent workspace: its agent, its starters, its layout.
 *
 * Every other prop is `AgentEmbed`'s, and wins over what the agent
 * implies — a host that wants the editors beside a chat still says so.
 */
/** No host plugins: one array, so that it never reads as a change. */
/** The agentspec a runtime is allocated with before an agent's base agent is created on it. */
export const DATALAYER_BOOTSTRAP_AGENTSPEC = 'assistant';

const NO_PLUGINS: PluginRef[] = [];

/**
 * The agent's accent over the theme its conversation wears, in both
 * modes: its bubbles and its one button in its own colour, and
 * not in the theme's default — the chat sets its theme again inside it, so
 * what the page around it set does not reach in. The accents are the theme
 * system's: laid over whatever theme it wears.
 * Naming none, it wears the theme's own colours: nothing is laid.
 */
export function agentThemeOverrides(
  app: AgentSpec,
): ThemeOverrides | undefined {
  const accent = app.interface?.accent;
  return accent
    ? {
        light: themeAccentVars(accent, 'light'),
        dark: themeAccentVars(accent, 'dark'),
      }
    : undefined;
}

/**
 * The agent an agent's chat speaks to: its own, made
 * under its id — or, for a visitor without an account, the one of the
 * agent's own runtime their token reaches (`visitorAgentOf`): an agent at
 * its address, `at-<slug>`. A token for another
 * agent than the one drawn is a problem said in place, never spoken with.
 */
export function agentToSpeakToOf(
  app: Pick<AgentSpec, 'id'>,
  visitorsAgent?: string,
): { agentId: string } | { problem: string } {
  if (!visitorsAgent) {
    return { agentId: app.id };
  }
  try {
    const agentId = visitorAgentOf(visitorsAgent);
    if (!visitorsAgent.startsWith('at:') && agentId !== app.id) {
      return {
        problem: `This visitor’s token is for ${visitorsAgent}, not for ${app.id}.`,
      };
    }
    return { agentId };
  } catch (error) {
    return { problem: error instanceof Error ? error.message : String(error) };
  }
}

export function AgentRenderer({
  app,
  plugins = NO_PLUGINS,
  instance,
  onPresence,
  onSaying,
  paused = false,
  sidebar = false,
  computer = false,
  frame = false,
  page,
  pluginsOff,
  language,
  speech,
  agentId,
  ...embed
}: AgentRendererProps): React.JSX.Element {
  /*
   * The kind's plugins, made once per agent. `AgentEmbed` rebuilds its
   * whole reactor when its plugins change, so a new plugin on every render
   * of the host would restart the running workspace. The key is the
   * agent as its file holds it: a change to it is a new agent.
   */
  const source = JSON.stringify(dumpAgentspec(app));
  const off = [...(pluginsOff ?? [])].sort().join(',');
  /*
   * What the person reads, in their language: the host's, else the
   * browser's. Read once per language: a new one is a new workspace.
   */
  const preferred = (language ? [language] : preferredLanguages()).join(',');
  const shown = useMemo(
    () => translatedAgentspec(app, preferred.split(',').filter(Boolean)),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [source, preferred],
  );
  /*
   * What it keeps, said before the first message: run as a
   * deployment — at its address, embedded — and not in its builder's
   * Preview; to a visitor not signed in, that nothing is kept.
   */
  const deployed = Boolean(instance?.deploymentUid);
  const visitor = Boolean(embed.datalayerVisitors);
  // A person's own agent on its runtime: not the agent's, nor a visitor's.
  const agentOnRuntime = Boolean(
    agentId && embed.datalayerOnRuntime && !visitor,
  );
  const preset = useMemo(
    (): AgentPreset | { problem: string } => {
      try {
        return agentPreset(app, {
          visitor,
          agentOnRuntime,
          page,
          pluginsOff,
          sidebar,
          computer,
          agentspecUid: instance?.agentspecUid,
          shown,
          ...(deployed ? { kept: { visitor } } : {}),
        });
      } catch (error) {
        return {
          problem: error instanceof Error ? error.message : String(error),
        };
      }
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [
      source,
      shown,
      page,
      off,
      sidebar,
      computer,
      instance?.agentspecUid,
      deployed,
      visitor,
      agentOnRuntime,
    ],
  );
  const allPlugins = useMemo(
    (): PlatformInput[] =>
      'problem' in preset
        ? plugins
        : [agentExtension(app, shown, preset.plugins), ...plugins],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [preset, plugins],
  );
  /*
   * On Datalayer, the agent runs on a runtime: allocated with a plain
   * agentspec, its agent created there with the agent's spec — so that
   * the runtime registers it and decides every tool call by its rules, as `agent specs run --cloud` does.
   */
  const conversation =
    !('problem' in preset) && preset.workspace.conversation !== false;
  const datalayerCreatePayload = useMemo(
    () =>
      conversation ? agentDatalayerCreatePayload(app, instance) : undefined,
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [
      source,
      conversation,
      instance?.agentspecUid,
      instance?.deploymentUid,
      instance?.version,
    ],
  );
  /*
   * The theme it runs in: the one its host says, else the one its
   * Agentspec names, else the page's — the person's own. Its mode likewise;
   * `auto` is the device's. Its accent is laid over whichever it is.
   */
  const system = useSystemColorMode();
  const named = app.interface?.theme;
  const namedMode: 'light' | 'dark' | undefined =
    named?.mode === 'auto'
      ? system
      : named?.mode === 'light' || named?.mode === 'dark'
        ? named.mode
        : undefined;
  const accent = app.interface?.accent;
  const themeOverrides = useMemo(
    () => agentThemeOverrides(app),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [accent],
  );
  const agent = agentOnRuntime
    ? { agentId: agentId as string }
    : agentToSpeakToOf(app, embed.datalayerVisitors?.app);
  /*
   * Its voice, as its Agentspec says, where its host says the
   * speech runs: remembered consent is the agent's own.
   */
  const voice = useMemo(():
    { voice?: ReturnType<typeof chatVoiceOf> } | { problem: string } => {
    if (!speech) {
      return {};
    }
    try {
      return {
        voice: chatVoiceOf(
          app.voice,
          {
            ...speech,
            consentKey: app.id,
            language,
          },
          // What is said kept as sound, as its record says: only for
          // a person signed in (the host gave their token), never a visitor
          // nor an embed's.
          visitor || !speech.token ? undefined : keptAudioDays(app.record),
        ),
      };
    } catch (error) {
      return {
        problem: error instanceof Error ? error.message : String(error),
      };
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    JSON.stringify(app.voice ?? null),
    JSON.stringify(app.record?.include ?? null),
    visitor,
    app.id,
    language,
    speech?.speechUrl,
    speech?.token,
    speech?.modelsUrl,
  ]);
  /*
   * Run as an anonymous visitor: on the agent's own
   * runtime, where the chat mints the temporary key itself — a host
   * that says anonymous and names no runtime is told, not run.
   */
  const anonymousProblem =
    embed.runAsAnonymous && !embed.datalayerVisitors
      ? 'Run as an anonymous visitor, an agent is talked to on its own runtime: its host names none (datalayerVisitors).'
      : agentId && !agentOnRuntime
        ? 'An agent named on its runtime (agentId) answers there: its host names no runtime of a person’s (datalayerOnRuntime).'
        : undefined;
  const problem =
    anonymousProblem ??
    ('problem' in preset
      ? preset.problem
      : 'problem' in agent
        ? agent.problem
        : 'problem' in voice
          ? voice.problem
          : undefined);
  if (
    anonymousProblem ||
    'problem' in preset ||
    'problem' in agent ||
    'problem' in voice
  ) {
    return (
      <div role="status" style={{ padding: 16 }}>
        {problem}
      </div>
    );
  }
  return (
    // The chat's own words in the person's language too: the host's,
    // else the browser's.
    <ChatLanguage language={language}>
      <AgentEmbed
        // The agent's own agent: created under its id, so that its
        // spec is applied to an agent of its own, never to the one it extends
        // — or, for a visitor, the one their token reaches.
        agentId={agent.agentId}
        // Drawn as its kind and its layout say: the conversation alone, the
        // page with the conversation over it, the two side by side, or — a
        // decision — its host's page alone.
        {...preset.workspace}
        {...(frame
          ? {
              frameTitle: [app.emoji, shown.name].filter(Boolean).join(' '),
            }
          : {})}
        // Its rules, activity and computer on a rail, one at a time.
        sidebarRail={sidebar || computer}
        teamPicker={false}
        showAgentVariants={false}
        pluginsPanel={false}
        datalayerAgentSpecId={DATALAYER_BOOTSTRAP_AGENTSPEC}
        // Where an agent runs is decided by its host — the Studio's
        // Preview, the hosted page — not offered to its user.
        targetFixed
        // The theme its Agentspec names, else the page's, the person's
        // own; a host may say otherwise.
        {...(named ? { themeVariant: named.variant } : {})}
        {...(namedMode ? { colorMode: namedMode } : {})}
        themeOverrides={themeOverrides}
        // Its own face, name and welcome in the chat; no counters: a
        // person using an agent is not asking about tokens.
        presence={{
          name: shown.name,
          face: app.emoji,
          welcome: shown.welcomeMessage || shown.description,
          paused,
          onPresence,
          onSaying,
        }}
        showTokenUsage={false}
        voice={voice.voice}
        datalayerCreatePayload={datalayerCreatePayload}
        {...embed}
        plugins={allPlugins}
      />
    </ChatLanguage>
  );
}

export default AgentRenderer;
