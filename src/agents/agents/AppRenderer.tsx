/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * An application, rendered: the Agent workspace configured from an Appspec.
 *
 * One renderer for every place an application appears — the Studio's
 * Preview, its hosted page, an embed, the home page — so that what a builder
 * sees while building is what its users get. It is not a second shell: it is
 * `AgentEmbed`, given
 *
 * - an **application plugin** (`defineAppPlugin`): the agent that answers,
 *   created with the application in its payload — so the runtime reaches only
 *   what the application connects to and enforces its rules before every tool
 *   call — and the application's starters as the openers of the empty chat;
 * - its **layout**, as `interface.layout` says (`appLayoutOptions`),
 * on the workspace's own `page-layout` plugin: `chat` is the
 *   conversation alone, with the A2UI surfaces its answers draw; `page` is
 *   the page on a sheet with the composer over it and the conversation in a
 *   panel the composer's display modes open; `split` is the conversation and
 *   the page side by side, a hairline between them to drag;
 * - its **page**, when it has one (`hasAppPage`: a chat, a widget or a worker
 *   with a `page` or `split` layout): its A2UI surface drawn by the
 *   `app-page` plugin, in place of the notebook and the document, fed from
 *   the conversation and answered through it (`APP_KIND_PATHS`), with the
 *   Canvas's block plugins (`CANVAS_BLOCK_PLUGINS`), whose blocks are what
 *   the page draws;
 * - a **decision**: a workspace without a conversation whose one view is the
 *   page its host draws (`page`) — the Studio's run page, at its
 *   address and embedded;
 * - its **frame**, when the host asks (`frame`): the `window-frame` plugin's
 *   window, its title the application's face and name;
 * - its **language**: what a person reads of it — its name,
 *   welcome, starters, settings, commands, modes and profiles — in the first
 *   language they prefer that its Appspec is translated into (`language`,
 *   else the browser's), its own words otherwise (`translatedAppspec`);
 *   what it does is the same in every language;
 * - its **sidebar**, when the host asks (`sidebar`): its rules and
 *   the approvals waiting for the person (`app-rules`), what it did
 *   (`app-activity`), and its computer, live (`app-computer`), beside
 *   its page — what its builder reads in the Studio's Preview.
 *
 * Which plugins a kind needs, and how its workspace is laid out, is one
 * function: `appPreset`, the preset per kind, as `agentPlugins` is for the
 * examples.
 *
 * @module apps/apps/AppRenderer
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
import type { AppSpec } from '../../types/agentspecs';
import type { ThemeOverrides } from '../../types/chat';
import { defineAgentCapacityPlugin } from '../plugins/agent-capacity';
import {
  APP_PAGE_SURFACE,
  defineAppHostPagePlugin,
  defineAppPagePlugin,
  hasAppPage,
  type AppHostPageProps,
} from '../plugins/app-page';
import {
  CANVAS_BLOCK_PLUGINS,
  canvasBlocksPluginName,
} from '../plugins/canvas-blocks';
import { AgentApplication } from '../core';
import { AgentEmbed, type AgentEmbedProps } from '../embed/AgentEmbed';
import type { AgentPresetOptions } from '../presets';
import {
  agentUiChoicesOf,
  agentUiPluginsFor,
  effectiveAppOf,
  effectiveUiOf,
  lockedUiPluginsFor,
} from '../agentUiPlugins';
import { drawnUiOf, dumpAppspec } from './appspec';
import { defineAppActivityPlugin } from '../plugins/app-activity';
import { AppElementsPlugin } from '../plugins/app-elements';
import {
  defineAppComponentsPlugin,
  hasCustomComponents,
} from '../plugins/app-components';
import { defineAppComputerPlugin } from '../plugins/app-computer';
import { defineAppRulesPlugin } from '../plugins/app-rules';
import type { ChatSaid } from '../plugins/chat';
import {
  defineAppComposerPlugin,
  needsAppComposer,
  startersAsOpeners,
} from './AppComposer';
import { modeEffect } from './composer';
import { preferredLanguages, translatedAppspec } from './language';
import { defineAppFeedbackPlugin } from './AppFeedback';
import { defineAppKeptPlugin } from './AppKept';
import { keepsFeedback } from './feedback';
import { keptBeforeFirstMessage } from './kept';
import type { PresenceState } from '../../chat/presence/presenceStatus';
import { ChatLanguage } from '../../chat/ChatLanguage';
import { chatVoiceOf, type ChatVoicePlace } from '../../voice/chatVoice';
import { keptAudioDays } from '../../voice/keptSound';
import { defineAppRuntimePlugin } from './AppRuntimePlugins';
import { hasFolderModules } from './customComponents';
import { appPluginPair } from './pluginPair';
import { visitorAgentOf } from './visitorToken';
import { defineAppBrowserSandboxPlugin } from './AppBrowserSandbox';
import { browserSandboxNote, runsCodeInSandbox } from './browserSandbox';
import type { RuntimeEngine } from '../../specs/runtimeEngines';

/** The id of an agent or a Cog, without its version. */
export const agentIdOf = (app: Pick<AppSpec, 'agent' | 'team'>): string => {
  const reference = app.agent || app.team;
  const at = reference.lastIndexOf(':');
  return at > 0 && reference.slice(at + 1).includes('.')
    ? reference.slice(0, at)
    : reference;
};

/**
 * The plugin that makes an Agent workspace run an application.
 *
 * Its page plugin of the pair: named `agent-app-<id>`, as its
 * runtime's plugin is, and requiring it — so that it stands down while its
 * runtime does not hold the application, and comes back when it does
 * (`AppRuntimePlugins` follows the runtime).
 *
 * The agent is created with the application's own document (`app_spec`) in
 * its payload; a runtime that knows applications configures the agent from
 * it, and one that does not creates the agent alone — the application is
 * then shown and not enforced, which is why a hosted application only runs
 * on a runtime that does.
 *
 * An application run by a team is not supported in the workspace yet: a team
 * is not an agent spec, and is refused here rather than launched as one.
 */
export function defineAppPlugin(
  app: AppSpec,
  shown: AppSpec = app,
  {
    agentOnRuntime = false,
  }: {
    /**
     * Its agent is one already on a runtime, made there from its agentspec
     * and not from the application (a person's own agent, `AIApplication`'s
     * runtime mode): the runtime holds no plugin of the application, so the
     * page's requires none.
     */
    agentOnRuntime?: boolean;
  } = {},
): ReactorPlugin<Record<string, never>, unknown, unknown> {
  if (!app.agent) {
    throw new Error(
      `“${app.name}” is run by a team, which the workspace does not run as an application yet.`,
    );
  }
  const pair = appPluginPair(app.id);
  return defineAgentCapacityPlugin({
    key: `app-${app.id}`,
    name: pair.page.name,
    ...(agentOnRuntime
      ? {}
      : { requiredBackendPlugins: pair.page.requiredBackendPlugins }),
    // What a person reads is in their language; what it is created
    // with is its own Appspec.
    displayName: shown.name,
    description: shown.description || `The ${shown.name} application`,
    specId: agentIdOf(app),
    emoji: app.emoji,
    createPayload: {
      name: app.id,
      app_spec: dumpAppspec(app),
      // Its shell is its code: Codemode's `execute_code`, only when it is on,
      // as on Datalayer (`appDatalayerCreatePayload`).
      enable_codemode: Boolean(app.permissions?.computer?.shell),
      ...(app.model ? { model: app.model } : {}),
    },
    // Its starters, each under its category; with profiles, the
    // composer offers the profile's in their place.
    suggestions: startersAsOpeners(shown.interface.starters),
    // In the page, the agent is told what a runtime tells it: its own
    // spec's prompt, then the application's instructions; on the
    // application's model when it names one (`apps/apps/agent`). An agent
    // that computes in code is told where its code runs there, and where its
    // documents are (`browserSandbox`).
    instructions: runsCodeInSandbox(app)
      ? [app.instructions, browserSandboxNote(app)].filter(Boolean).join('\n\n')
      : app.instructions,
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
 * The application on the page: its plugins delivered as one extension named
 * as its plugin pair is, `agent-app-<id>` — the extension its runtime's plugin
 * says too, so that Reactor's manager ("Delivered by") and graph show the
 * page's plugins and the runtime's as one application.
 */
export function appExtension(
  app: AppSpec,
  shown: AppSpec,
  plugins: PluginRef[],
): ReactorExtension {
  return defineExtension({
    name: appPluginPair(app.id).extension,
    displayName: shown.name,
    description: shown.description || `The ${shown.name} application`,
    emoji: app.emoji,
    version: app.version,
    plugins: [applicationPlugin(app, shown), ...plugins],
  });
}

/**
 * The application itself, said to the workspace (`AgentApplication`): what a
 * host's plugin reads of the application it was added to — the left panel's
 * presentation reads its `presentation`, its name and its face — in the
 * words the person reads.
 */
export function applicationPlugin(app: AppSpec, shown: AppSpec): PluginRef {
  return definePlugin({
    name: `agent-app-${app.id}-application`,
    displayName: `${shown.name}: the application`,
    description: `The Appspec of ${shown.name}, for the plugins its host adds to it.`,
    octicon: 'apps',
    emoji: app.emoji,
    contributes: [
      contribution(
        AgentApplication,
        // Its presentation its agent's where it says none (`effectiveAppOf`).
        { app: effectiveAppOf(shown) },
        { id: 'application' },
      ),
    ],
  }) as PluginRef;
}

/** Which instance of an application runs, as the platform knows it. */
export type AppInstance = {
  /** Its `app` item. */
  appUid?: string;
  /** The deployment it runs as, when it is one. */
  deploymentUid?: string;
  /** The version that runs. */
  version?: number;
  /**
   * The organization it belongs to: its agent keeps to that organization's
   * contexts, read by the runtime from IAM; unsaid for an
   * application of nobody's organization.
   */
  organizationUid?: string;
  /**
   * What runs and hosts its agent, as its deployment says (`runtime_engine`):
   * a Kagent deployment's runtime is launched on Kagent. Unsaid, its agent
   * spec's engine applies.
   */
  runtimeEngine?: Exclude<RuntimeEngine, 'agentcore'>;
};

export type AppRendererProps = Omit<AgentEmbedProps, 'agentId'> & {
  /** The application to render. */
  app: AppSpec;
  /** What its record is kept under, on Datalayer: the application, its deployment. */
  instance?: AppInstance;
  /**
   * Told what the application is doing — idle, thinking, working, waiting for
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
   * Told what the application last said, and whether its newest words are
   * an answer — for a host that says them outside the conversation: the
   * embed's floating chrome, its balloon and its blink. A stable
   * function, such as a state setter.
   */
  onSaying?: (said: ChatSaid) => void;
  /**
   * Draw its rules and the approvals waiting for the person, and its
   * activity, beside its page: what its builder reads in the
   * Studio's Preview. The activity is read from its record, kept under
   * `instance.appUid`.
   */
  sidebar?: boolean;
  /**
   * Draw its computer alone beside its page: what a deployment's
   * owner and the editors of its application see of it at its address — its
   * runtime shows it to them only (decided 2026-10-06). Implied by `sidebar`.
   */
  computer?: boolean;
  /**
   * Draw the application in a window (the `window-frame` plugin), its title
   * the application's face and name. A host's own `frameTitle` wins.
   */
  frame?: boolean;
  /**
   * The page a host draws for a kind the workspace has no page for: a
   * decision's. The workspace's one view. A component defined once,
   * outside the host's render: a new one would be a new plugin, and restart
   * the workspace.
   */
  page?: ComponentType<AppHostPageProps>;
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
   * models (Datalayer's CDN when unsaid). Given, an application whose
   * `interface.voice` is on has the microphone in its composer and its
   * answers heard; a host that gives none draws it without a voice.
   */
  speech?: Omit<ChatVoicePlace, 'consentKey' | 'language'>;
  /**
   * The agent that answers, by its name on the runtime it already runs on
   * (`datalayerKept`): a person's own agent, launched from its agentspec
   * (`AIApplication`'s runtime mode). Its page plugin then requires nothing of
   * that runtime, which holds no plugin of the application. Unsaid, the
   * application's own agent, made under its id.
   */
  agentId?: string;
};

/** What `interface.layout` sets on the workspace. */
export type AppLayoutOptions = Pick<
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
 * The workspace an application's layout asks for.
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
export function appLayoutOptions(
  app: Pick<AppSpec, 'kind' | 'interface' | 'agent'>,
): AppLayoutOptions {
  const layout = app.interface.layout;
  if (layout === 'chat') {
    return { editors: false, showViewSelector: false };
  }
  const withPage = hasAppPage(app);
  return {
    editors: !withPage,
    showViewSelector: !withPage,
    ...(withPage ? { defaultEditor: APP_PAGE_SURFACE } : {}),
    pageLayout: true,
    pageLayoutArrangement: layout === 'split' ? 'split' : 'page',
    pageLayoutPrompt: 'floating',
    pageLayoutPromptAnchor: 'bottom',
    pageLayoutTurnPanelFooter: 'actions',
  };
}

/** What a kind of application is drawn with: its plugins, and its workspace. */
export type AppPreset = {
  plugins: PluginRef[];
  workspace: AppLayoutOptions &
    Pick<AgentPresetOptions, 'conversation' | 'disabledUi'>;
};

/**
 * The plugins an application's kind needs, and how its workspace is laid
 * out: the preset per kind, as `agentPlugins` is for the examples.
 *
 * - a **chat**, a **widget**, a **worker**: its agent (`defineAppPlugin`);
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
 *   address, for its owner and the editors of its application;
 *   laid out as `interface.layout` says;
 * - a **decision**: the page its host draws (`page`), as the one view of a
 *   workspace without a conversation.
 *
 * An application that cannot be drawn is refused with a sentence: a
 * decision without its host's page, an application run by a team.
 */
export function appPreset(
  app: AppSpec,
  options: {
    page?: ComponentType<AppHostPageProps>;
    pluginsOff?: readonly string[];
    /** Its rules and approvals, its activity and its computer, beside its page. */
    sidebar?: boolean;
    /** Its computer alone beside its page: for its owner and editors at its address. */
    computer?: boolean;
    /** What its record is kept under: its activity's. */
    appUid?: string;
    /**
     * The application as the person reads it: its words in their
     * language. Its own when unsaid.
     */
    shown?: AppSpec;
    /**
     * Say what it keeps before the first message: at its address and
     * embedded, not in its builder's Preview — to a `visitor` not signed
     * in, that nothing is kept.
     */
    kept?: { visitor: boolean };
    /**
     * Run for an anonymous visitor (`datalayerVisitors`), deployed or not:
     * its UI that needs no connection, and what needs one locked in the
     * title bar. Unsaid, `kept.visitor`.
     */
    visitor?: boolean;
    /**
     * Its agent is already on a runtime, made from its agentspec (a
     * person's own agent): its page plugin requires nothing of that runtime,
     * which holds no plugin of the application, and nothing follows it.
     */
    agentOnRuntime?: boolean;
  } = {},
): AppPreset {
  if (app.kind === 'decision') {
    if (!options.page) {
      throw new Error(
        `“${app.name}” is a decision, whose page is drawn by where it runs: none was given here.`,
      );
    }
    return {
      plugins: [defineAppHostPagePlugin(app, options.page)],
      workspace: {
        conversation: false,
        editors: false,
        showViewSelector: false,
      },
    };
  }
  const withPage = hasAppPage(app);
  // Its words said over its agent's: its agent's description and
  // presentation where it says none (`effectiveAppOf`).
  const shown = effectiveAppOf(options.shown ?? app);
  // The blocks its Canvas offers: those of the UI plugins not turned off.
  const off = new Set((options.pluginsOff ?? []).map(canvasBlocksPluginName));
  const blocks = CANVAS_BLOCK_PLUGINS.filter(plugin => !off.has(plugin.name));
  const visitor = options.visitor ?? options.kept?.visitor ?? false;
  /*
   * What its agent would bring that needs a visitor's own connection — its
   * spec's `ui` and every MCP server's and skill's, optional ones too,
   * whatever it runs. The workspace allocates a bootstrap spec, not this
   * one: the application's agent is named here.
   */
  const keptFromVisitor = visitor
    ? [
        ...(app.ui ?? []),
        ...(app.agent ? agentUiChoicesOf(agentIdOf(app)) : []),
      ]
    : [];
  return {
    plugins: [
      defineAppPlugin(app, shown, { agentOnRuntime: options.agentOnRuntime }),
      // What its runtime holds, told to the page, and its packaged
      // page side read from it when its components are files of its folder
      // — not for an agent that is not the application's own.
      ...(options.agentOnRuntime
        ? []
        : [
            defineAppRuntimePlugin(app.id, { pageSide: hasFolderModules(app) }),
          ]),
      // Its code in the browser's sandbox, when it turns in the page and
      // computes in code: `execute_code`, its documents there.
      ...(runsCodeInSandbox(app) ? [defineAppBrowserSandboxPlugin(app)] : []),
      ...(withPage ? [defineAppPagePlugin(shown), ...blocks] : []),
      // The components its developer wrote: blocks of its page
      // and renderers of its page, its elements and its answers — its own.
      ...(hasCustomComponents(app) ? [defineAppComponentsPlugin(app)] : []),
      // Its commands in the composer's `/` menu, its modes and its profiles
      // beside the composer and what a person may attach
      // there: only for an application that has some.
      ...(needsAppComposer(app) ? [defineAppComposerPlugin(shown)] : []),
      // A thumb and a comment on each answer, kept in its record: only for an application whose record keeps feedback.
      ...(keepsFeedback(app) ? [defineAppFeedbackPlugin(app)] : []),
      // What it keeps, and for how long, before anything is said.
      ...(options.kept
        ? [defineAppKeptPlugin(app, keptBeforeFirstMessage(app, options.kept))]
        : []),
      // What its builder reads beside its page: its rules and the
      // approvals waiting, and what it did.
      ...(options.sidebar
        ? [
            defineAppRulesPlugin(app),
            defineAppActivityPlugin(app, options.appUid),
            // Its computer, live.
            defineAppComputerPlugin(app),
          ]
        : options.computer
          ? [defineAppComputerPlugin(app)]
          : []),
      // What its code opens beside the conversation: a side
      // panel, a page of its own; nothing drawn while nothing is open.
      AppElementsPlugin,
      // Its UI plugins, said over its agent's (`effectiveUiOf`, the user,
      // 29 November 2026): its agent's `ui` first (the Marketer's post
      // previews, the Shopper's basket…), then its own, each once — to a
      // visitor, only those that need no connection of theirs.
      // The Composer button besides, every chat's unless it leaves it out
      // (`drawnUiOf`, the user, 21 November 2026).
      ...agentUiPluginsFor(drawnUiOf({ ...app, ui: effectiveUiOf(app) }), {
        anonymous: visitor,
      }),
      // To a visitor, what of it needs their own connection, locked in the
      // title bar, each signing them in (the user, 15 November 2026: the
      // Marketer's *Sign in to LinkedIn*).
      ...(visitor ? lockedUiPluginsFor(keptFromVisitor) : []),
    ],
    workspace: {
      ...appLayoutOptions(app),
      // And named by the limited-preview indicator as disabled (the user,
      // 20 November 2026): the application's own, not the bootstrap spec's.
      ...(visitor ? { disabledUi: keptFromVisitor } : {}),
    },
  };
}

/**
 * What an application's agent is created with on a Datalayer runtime: under
 * the application's id, over AG-UI, with the application's own document —
 * so that the runtime registers it and decides every tool call by its rules,
 * as `agent apps run --cloud` does. One payload for every
 * place it runs, all of them the workspace (`AppRenderer`): the Studio's
 * Preview, the hosted page, and the embed inline and floating.
 */
export function appDatalayerCreatePayload(
  app: AppSpec,
  instance?: AppInstance,
): Record<string, unknown> {
  return {
    // Under the application's id, over AG-UI: what the workspace's
    // chat addresses (`AppRenderer` gives it as `agentId`).
    name: app.id,
    transport: 'ag-ui',
    agent_spec_id: agentIdOf(app),
    app_spec: dumpAppspec(app),
    // Codemode calls every tool through `execute_code`, which an
    // application without a shell is refused: its tools are called
    // one by one instead, each decided by its rules.
    enable_codemode: Boolean(app.permissions?.computer?.shell),
    ...(instance
      ? {
          app_instance: {
            app_uid: instance.appUid ?? '',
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
 * An application in an Agent workspace: its agent, its starters, its layout.
 *
 * Every other prop is `AgentEmbed`'s, and wins over what the application
 * implies — a host that wants the editors beside a chat still says so.
 */
/** No host plugins: one array, so that it never reads as a change. */
/** The agentspec a runtime is allocated with before an application's agent is created on it. */
export const DATALAYER_BOOTSTRAP_AGENTSPEC = 'chat-agent';

const NO_PLUGINS: PluginRef[] = [];

/**
 * The application's accent over the theme its conversation wears, in both
 * modes: its bubbles and its one button in its own colour, and
 * not in the theme's default — the chat sets its theme again inside it, so
 * what the page around it set does not reach in. The accents are the theme
 * system's: laid over whatever theme it wears (decided 2026-10-07).
 * Naming none, it wears the theme's own colours: nothing is laid.
 */
export function appThemeOverrides(app: AppSpec): ThemeOverrides | undefined {
  const accent = app.interface?.accent;
  return accent
    ? {
        light: themeAccentVars(accent, 'light'),
        dark: themeAccentVars(accent, 'dark'),
      }
    : undefined;
}

/**
 * The agent an application's chat speaks to: its own, made
 * under its id — or, for a visitor without an account, the one of the
 * Anonymous Shared Runtime their token reaches (`visitorAgentOf`): an example's by
 * its id, an application at its address by `at-<slug>`. A token for another
 * example than the one drawn is a problem said in place, never spoken with.
 */
export function appAgentOf(
  app: Pick<AppSpec, 'id'>,
  visitorsApp?: string,
): { agentId: string } | { problem: string } {
  if (!visitorsApp) {
    return { agentId: app.id };
  }
  try {
    const agentId = visitorAgentOf(visitorsApp);
    if (!visitorsApp.startsWith('at:') && agentId !== app.id) {
      return {
        problem: `This visitor’s token is for ${visitorsApp}, not for ${app.id}.`,
      };
    }
    return { agentId };
  } catch (error) {
    return { problem: error instanceof Error ? error.message : String(error) };
  }
}

export function AppRenderer({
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
}: AppRendererProps): React.JSX.Element {
  /*
   * The kind's plugins, made once per application. `AgentEmbed` rebuilds its
   * whole reactor when its plugins change, so a new plugin on every render
   * of the host would restart the running workspace. The key is the
   * application as its file holds it: a change to it is a new application.
   */
  const source = JSON.stringify(dumpAppspec(app));
  const off = [...(pluginsOff ?? [])].sort().join(',');
  /*
   * What the person reads, in their language: the host's, else the
   * browser's. Read once per language: a new one is a new workspace.
   */
  const preferred = (language ? [language] : preferredLanguages()).join(',');
  const shown = useMemo(
    () => translatedAppspec(app, preferred.split(',').filter(Boolean)),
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
  // A person's own agent on its runtime: not the application's, nor a visitor's.
  const agentOnRuntime = Boolean(agentId && embed.datalayerKept && !visitor);
  const preset = useMemo(
    (): AppPreset | { problem: string } => {
      try {
        return appPreset(app, {
          visitor,
          agentOnRuntime,
          page,
          pluginsOff,
          sidebar,
          computer,
          appUid: instance?.appUid,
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
      instance?.appUid,
      deployed,
      visitor,
      agentOnRuntime,
    ],
  );
  const allPlugins = useMemo(
    (): PlatformInput[] =>
      'problem' in preset
        ? plugins
        : [appExtension(app, shown, preset.plugins), ...plugins],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [preset, plugins],
  );
  /*
   * On Datalayer, the application runs on a runtime: allocated with a plain
   * agentspec, its agent created there with the application's spec — so that
   * the runtime registers it and decides every tool call by its rules, as `agent apps run --cloud` does.
   */
  const conversation =
    !('problem' in preset) && preset.workspace.conversation !== false;
  const datalayerCreatePayload = useMemo(
    () => (conversation ? appDatalayerCreatePayload(app, instance) : undefined),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [
      source,
      conversation,
      instance?.appUid,
      instance?.deploymentUid,
      instance?.version,
    ],
  );
  /*
   * The theme it runs in: the one its host says, else the one its
   * Appspec names, else the page's — the person's own. Its mode likewise;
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
    () => appThemeOverrides(app),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [accent],
  );
  const agent = agentOnRuntime
    ? { agentId: agentId as string }
    : appAgentOf(app, embed.datalayerVisitors?.app);
  /*
   * Its voice, as its Appspec says, where its host says the
   * speech runs: remembered consent is the application's own.
   */
  const voice = useMemo(():
    { voice?: ReturnType<typeof chatVoiceOf> } | { problem: string } => {
    if (!speech) {
      return {};
    }
    try {
      return {
        voice: chatVoiceOf(
          app.interface?.voice,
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
    JSON.stringify(app.interface?.voice ?? null),
    JSON.stringify(app.record?.include ?? null),
    visitor,
    app.id,
    language,
    speech?.speechUrl,
    speech?.token,
    speech?.modelsUrl,
  ]);
  /*
   * Run as an anonymous visitor (the user, 15 November 2026): on the
   * Anonymous Shared Runtime, where the chat mints the temporary key itself — a host
   * that says anonymous and names no Anonymous Shared Runtime is told, not run.
   */
  const anonymousProblem =
    embed.runAsAnonymous && !embed.datalayerVisitors
      ? 'Run as an anonymous visitor, an application runs on the Anonymous Shared Runtime: its host names none (datalayerVisitors).'
      : agentId && !agentOnRuntime
        ? 'An agent named on its runtime (agentId) answers there: its host names no runtime of a person’s (datalayerKept).'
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
        // The application's own agent: created under its id, so that its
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
        // Where an application runs is decided by its host — the Studio's
        // Preview, the hosted page — not offered to its user.
        targetFixed
        // The theme its Appspec names, else the page's, the person's
        // own; a host may say otherwise.
        {...(named ? { themeVariant: named.variant } : {})}
        {...(namedMode ? { colorMode: namedMode } : {})}
        themeOverrides={themeOverrides}
        // Its own face, name and welcome in the chat; no counters: a
        // person using an application is not asking about tokens.
        presence={{
          name: shown.name,
          face: app.emoji,
          welcome: shown.interface.welcome || shown.description,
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

export default AppRenderer;
