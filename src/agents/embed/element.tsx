/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * `<datalayer-agent>`: an agent in another product's page, as one
 * script tag and one element, in the mode its Agentspec says,
 * its theme isolated from the host's and overridable in the three
 * ways that matter.
 *
 *   <script src="https://datalayer.app/embed/datalayer-agent.js" async></script>
 *   <datalayer-agent agent="01M…" origin="https://datalayer.app"></datalayer-agent>
 *
 * What it shows comes from one of three places, first found first:
 *
 * 1. an Agentspec written in the element, as YAML or JSON
 *    (`<script type="application/yaml">…</script>`);
 * 2. an Agentspec at an address (`spec="https://…/support-desk.yaml"`);
 * 3. an agent on Datalayer (`app`), read with its embed token
 *    (`token`), or — with no token — a public one read as a visitor
 *    without an account reads it (`visitorAgent`): an
 *    example Datalayer keeps warm for visitors, or an agent at its
 *    address that its owner lets anybody talk to. The conversation then
 *    runs on the Anonymous Shared Runtime with a visitor's token the chat mints
 *    from ai-inference itself (`api`), in every mode; one a visitor may not
 *    talk to says so in a sentence, with the embed token as what it takes.
 *    A decision is framed as before: Datalayer's run page in an iframe,
 *    sized to it, its `decision` and `token-expired` events raised on the
 *    element.
 *
 * Every other agent is drawn here, in the element's shadow root, by
 * `Agent` — the same React component a React host mounts in its own
 * page (the user, 16 November 2026), here in its own theme — inline, or
 * floating over the page as a bubble, a panel or the assistant. A name with
 * no token is read as `Agent` reads one (`resolveAgent`). The bundle's stylesheet is linked inside that root, the
 * styled-components rules are written into it, and Primer's overlays are
 * drawn in it, so nothing of the agent's styles reaches the page and
 * nothing of the page's reaches the agent.
 *
 * The page and the agent talk, for the names its Agentspec
 * gives under `deployment.embedded.host`: the page sets `element.context`
 * (`{ user, page, …its own }`), which its agent reads with `host_context`,
 * and `element.functions` (`{ open_ticket: async args => … }`), which its
 * agent calls as `host_open_ticket`, each as the rule naming it decides; the
 * element raises `message` when the agent has answered and `action`
 * when it called a function of the page, beside `decision` and
 * `token-expired`. Who its user is, when it matters: the page
 * sets `user-token` (or `element.userToken`) to the token its server signed
 * naming the user, sent with every run of an agent that says
 * `user: signed`.
 *
 * Window messages, on the host's own server: the element raises
 * `window-message` (`detail.data`) when the agent's code tells the page
 * something outside the conversation (`session.send_window_message`), and
 * `element.postWindowMessage(data)` hands the page's to its `@agent.window`.
 *
 * On the host's server (`server`) with the visit's embed token, the
 * session the agent opens is kept in the page's `localStorage`, under
 * the agent and the visit its token names, and picked up again after
 * the page reloads — its conversation drawn again; a token
 * renewed for the visit redraws the agent on the same session.
 * `resume="false"` keeps nothing in the page's storage.
 *
 * @module agents/embed/element
 */

import { createRoot, type Root } from 'react-dom/client';
import { StyleSheetManager } from 'styled-components';
import { getThemeConfig } from '@datalayer/primer-addons';
import { coreStore } from '@datalayer/core/lib/state/substates/CoreState';
import type { AgentSpec } from '../../types/agentspecs';
import { parseAgentspec, type ParsedAgentspec } from '../agents/agentspec';
import type { DatalayerVisitors } from '../agents/visitorToken';
import { readAgentspecYaml } from '../agents/yaml';
import { embedAssistantCharacter } from './EmbeddedAgent';
import {
  Agent,
  resolveAgent,
  visitorApiOf,
  visitorInferenceOf,
  type AgentRunsOn,
} from '../Agent';
import type { AgentEmbedHost, HostFunction, WindowPost } from './hostBridge';
import { WINDOW_NOT_YET } from './embedSession';
import { MISSING_SENTENCE } from './visitorAgent';
import {
  EMBED_HOST_VARIABLES,
  EMBED_OBSERVED_ATTRIBUTES,
  EMBED_TAG,
  EMBED_TOKEN_NAMES_NO_DEPLOYMENT,
  EmbedAttributeError,
  adoptPropertiesSetEarly,
  embedLookOf,
  embedTokenDeployment,
  frameInLanguage,
  frameSrcOf,
  inlineHeightOf,
  anonymousOf,
  languageOf,
  maxTurnsAttributeOf,
  resumeOf,
  signInOf,
  runnable,
  type EmbedAttribute,
  type EmbedInputs,
  type EmbedLook,
} from './embedConfig';
import { embedShadowCss } from './embedTheme';

export { frameInLanguage, frameSrcOf, runnable };

/** What the framed run page and the element say to each other. */
export const EMBED_MESSAGES = {
  size: 'datalayer-agent:size',
  decision: 'datalayer-agent:decision',
  /** To the frame: an embed token, the first or a new one. */
  token: 'datalayer-agent:token',
  /** From the frame: the token lapsed; a new one is needed. */
  tokenExpired: 'datalayer-agent:token-expired',
} as const;

/** Where an agent comes from, once read. */
export type EmbedSource =
  /** An Agentspec to draw; with `visitors`, run as a visitor without an account on the Anonymous Shared Runtime. */
  | { kind: 'spec'; app: AgentSpec; visitors?: DatalayerVisitors }
  | { kind: 'frame'; src: string }
  | { kind: 'said'; text: string; expired?: boolean }
  /** Nothing at the address: one sentence on screen, the detail in the console. */
  | { kind: 'missing'; detail: string };

/** An Agentspec from its text, YAML or JSON; refused in a sentence when it is neither. */
export function agentspecOfText(text: string): AgentSpec {
  // Written in a page, a document is indented with its markup: the
  // indentation every line shares is the page's, not the document's.
  const lines = text.replace(/\t/g, '  ').split('\n');
  const indent = Math.min(
    ...lines
      .filter(line => line.trim())
      .map(line => line.length - line.trimStart().length),
  );
  const trimmed = lines
    .map(line => line.slice(Number.isFinite(indent) ? indent : 0))
    .join('\n')
    .trim();
  if (!trimmed) {
    throw new EmbedAttributeError('datalayer-agent: the Agentspec is empty.');
  }
  let parsed: ParsedAgentspec;
  if (trimmed.startsWith('{')) {
    let document: unknown;
    try {
      document = JSON.parse(trimmed);
    } catch (error) {
      throw new EmbedAttributeError(
        `datalayer-agent: the Agentspec is not JSON (${(error as Error).message}).`,
      );
    }
    parsed = parseAgentspec(document);
  } else {
    parsed = readAgentspecYaml(trimmed);
  }
  return runnable(parsed);
}

/**
 * An agent on Datalayer, read with its embed token: what the space
 * keeps of it (`model_s`, the stored definition), whose `spec` is the
 * Agentspec. A decision is framed; so is an agent that has no spec.
 */
export async function readEmbeddedAgent({
  api,
  origin,
  app,
  token,
  fetcher = fetch,
}: {
  api: string;
  origin: string;
  app: string;
  token: string;
  fetcher?: typeof fetch;
}): Promise<EmbedSource> {
  const response = await fetcher(
    `${api.replace(/\/+$/, '')}/api/spacer/v1/agents/${encodeURIComponent(app)}/embedded`,
    { headers: { Authorization: `Bearer ${token}` } },
  );
  if (response.status === 401) {
    return {
      kind: 'said',
      text: 'datalayer-agent: the embed token expired or is not for this agent.',
      expired: true,
    };
  }
  if (!response.ok) {
    return {
      kind: 'said',
      text: `datalayer-agent: the agent could not be read (${response.status}).`,
    };
  }
  const body = (await response.json()) as { app?: { model_s?: unknown } };
  let definition: { spec?: unknown };
  try {
    definition = JSON.parse(String(body.app?.model_s ?? '{}')) as {
      spec?: unknown;
    };
  } catch {
    definition = {};
  }
  if (!definition.spec) {
    return { kind: 'frame', src: frameSrcOf(origin, app, token) };
  }
  const spec = runnable(parseAgentspec(definition.spec));
  if (spec.kind === 'decision') {
    return { kind: 'frame', src: frameSrcOf(origin, app, token) };
  }
  // The visit runs the deployment its token names, and no other:
  // a token naming none is refused before anything is drawn.
  if (!embedTokenDeployment(token)) {
    return { kind: 'said', text: EMBED_TOKEN_NAMES_NO_DEPLOYMENT };
  }
  return { kind: 'spec', app: spec };
}

export type DatalayerAgentElementOptions = {
  /** The element's name; `datalayer-agent` by default. */
  tag?: string;
  /** Where the script was loaded from: the default origin, and where its stylesheet is. */
  scriptUrl?: string;
};

/** The script that is running, when it is a script tag. */
function currentScriptUrl(): string {
  try {
    const script = document.currentScript as HTMLScriptElement | null;
    return script?.src ? new URL(script.src, location.href).href : '';
  } catch {
    return '';
  }
}

/**
 * Define the element, once. Returns its class, or `undefined` where there is
 * no `customElements` (a server render) — a second call returns the class
 * already defined.
 */
export function defineDatalayerAgentElement(
  options: DatalayerAgentElementOptions = {},
): CustomElementConstructor | undefined {
  if (typeof window === 'undefined' || !('customElements' in window)) {
    return undefined;
  }
  const tag = options.tag ?? EMBED_TAG;
  const existing = customElements.get(tag);
  if (existing) {
    return existing;
  }
  const scriptUrl = options.scriptUrl ?? currentScriptUrl();
  const scriptOrigin = scriptUrl ? new URL(scriptUrl).origin : '';
  // The bundle's stylesheet, beside its script.
  const stylesheetUrl = scriptUrl
    ? scriptUrl.replace(/\.js(\?.*)?$/, '.css')
    : '';

  class DatalayerAgentElement extends HTMLElement {
    static get observedAttributes(): string[] {
      return EMBED_OBSERVED_ATTRIBUTES;
    }

    private root: Root | null = null;
    private frame: HTMLIFrameElement | null = null;
    private source: EmbedSource | null = null;
    private loading = 0;
    private passed: Record<string, unknown> = {};
    /** One object, its functions replaced in place: the host below holds it. */
    private readonly offered: Record<string, HostFunction> = {};
    /** How a window message reaches the agent's session, once it can. */
    private windowPort: WindowPost | null = null;
    /** What the page gives the agent, read at each call. */
    private readonly host: AgentEmbedHost = {
      context: () => this.passed,
      // Read as each run is sent: a renewed one goes with the next.
      userToken: () => this.getAttribute('user-token') || undefined,
      functions: this.offered,
      onWindowPort: post => {
        this.windowPort = post;
      },
      onEvent: event =>
        this.dispatchEvent(
          new CustomEvent(event.type, {
            detail: event.detail,
            bubbles: true,
            composed: true,
          }),
        ),
    };

    /** The values the page passes: `user`, `page`, its own. */
    get context(): Record<string, unknown> {
      return this.passed;
    }

    set context(value: Record<string, unknown>) {
      this.passed = { ...(value ?? {}) };
    }

    /**
     * Post a window message to the agent: its code's
     * `@agent.window` reads it, and what it answers is raised as
     * `window-message` events. Refused, in a sentence, before its
     * conversation has started or off the host's own server.
     */
    postWindowMessage(data: unknown): Promise<void> {
      const post = this.windowPort;
      return post
        ? post(data)
        : Promise.reject(new Error(`datalayer-agent: ${WINDOW_NOT_YET}`));
    }

    /** The page's functions the agent may call, by name. */
    get functions(): Record<string, HostFunction> {
      return this.offered;
    }

    set functions(value: Record<string, HostFunction>) {
      for (const name of Object.keys(this.offered)) {
        delete this.offered[name];
      }
      Object.assign(this.offered, value ?? {});
    }

    constructor() {
      super();
      this.attachShadow({ mode: 'open' });
      this.onMessage = this.onMessage.bind(this);
      // What the page set before the element was defined.
      adoptPropertiesSetEarly(this);
    }

    /** An embed token, the attribute's. Set it to hand a new one over. */
    get token(): string {
      return this.getAttribute('token') ?? '';
    }

    set token(value: string) {
      if (value) {
        this.setAttribute('token', String(value));
      } else {
        this.removeAttribute('token');
      }
    }

    /**
     * The token the host's server signed naming its user, the
     * `user-token` attribute's: what an agent that says `user: signed`
     * opens its session with. Set it to hand a new one over.
     */
    get userToken(): string {
      return this.getAttribute('user-token') ?? '';
    }

    set userToken(value: string) {
      if (value) {
        this.setAttribute('user-token', String(value));
      } else {
        this.removeAttribute('user-token');
      }
    }

    connectedCallback(): void {
      window.addEventListener('message', this.onMessage);
      // The loader's placeholder, drawn before this module arrived, is no
      // longer seen under the shadow root: it goes.
      this.querySelectorAll(':scope > [data-datalayer-skeleton]').forEach(
        node => node.remove(),
      );
      this.waiting();
      void this.load();
    }

    /**
     * A skeleton while the agent is read, never "Loading…" (the user,
     * 15 November 2026): inline only, since a floating mode draws nothing
     * in the page until it opens.
     */
    private waiting(): void {
      const mode = this.getAttribute('mode');
      if (
        (mode && mode !== 'inline') ||
        (this.shadowRoot?.childElementCount ?? 0) > 0
      ) {
        return;
      }
      this.setAttribute('data-embed-mode', 'inline');
      const shadow = this.skeleton();
      const box = document.createElement('div');
      box.className = 'datalayer-agent-waiting';
      box.setAttribute('role', 'status');
      box.setAttribute('aria-busy', 'true');
      box.setAttribute('aria-label', 'Loading the agent');
      box.style.minHeight = `${inlineHeightOf(this.getAttribute('height'))}px`;
      for (const width of ['40%', '72%', '58%', '64%']) {
        const bar = document.createElement('span');
        bar.style.width = width;
        box.appendChild(bar);
      }
      shadow.appendChild(box);
    }

    disconnectedCallback(): void {
      window.removeEventListener('message', this.onMessage);
      this.unmount();
    }

    attributeChangedCallback(
      name: string,
      before: string | null,
      after: string | null,
    ): void {
      if (!this.isConnected || before === after) {
        return;
      }
      // The user's signed token is read as each run is sent: nothing
      // is drawn again for a new one.
      if (name === 'user-token') {
        return;
      }
      // A new token is handed to the framed page that is already there,
      // which keeps what the person entered.
      if (name === 'token' && this.frame?.contentWindow && after) {
        this.frame.contentWindow.postMessage(
          { type: EMBED_MESSAGES.token, token: after },
          this.originUrl(),
        );
        return;
      }
      // How it looks is drawn again; what it is, read again.
      if (
        [
          'mode',
          'accent',
          'theme',
          'font',
          'height',
          'resume',
          'language',
        ].includes(name)
      ) {
        this.draw();
        return;
      }
      void this.load();
    }

    // No member is named after an attribute (agent, origin, token, api…): React 19
    // sets a prop as a property once the element is defined, and a method of
    // that name was overwritten by its string ("this.api is not a function" on
    // a remount, 14 November 2026). token and userToken are accessors that
    // write the attribute, so a property set lands where an attribute would.
    private originUrl(): string {
      return (
        this.getAttribute('origin') ||
        scriptOrigin ||
        location.origin
      ).replace(/\/+$/, '');
    }

    private inputs(): EmbedInputs {
      const attributes: EmbedInputs['attributes'] = {};
      for (const name of EMBED_OBSERVED_ATTRIBUTES) {
        attributes[name as EmbedAttribute] = this.getAttribute(name);
      }
      const computed = getComputedStyle(this);
      const variables: EmbedInputs['variables'] = {};
      for (const [key, property] of Object.entries(EMBED_HOST_VARIABLES)) {
        const value = computed.getPropertyValue(property).trim();
        if (value) {
          variables[key as keyof typeof EMBED_HOST_VARIABLES] = value.replace(
            /^["']|["']$/g,
            '',
          );
        }
      }
      return { attributes, variables };
    }

    /** Where the agent comes from: the element's own Agentspec, an address, or Datalayer. */
    private async read(): Promise<EmbedSource> {
      const inline = this.querySelector(
        'script[type="application/yaml"], script[type="application/json"], script[type="text/yaml"]',
      );
      if (inline?.textContent?.trim()) {
        return { kind: 'spec', app: agentspecOfText(inline.textContent) };
      }
      const spec = this.getAttribute('spec');
      if (spec) {
        const response = await fetch(new URL(spec, location.href).href);
        if (!response.ok) {
          return {
            kind: 'said',
            text: `datalayer-agent: the Agentspec at ${spec} could not be read (${response.status}).`,
          };
        }
        return { kind: 'spec', app: agentspecOfText(await response.text()) };
      }
      const app = this.getAttribute('agent');
      if (!app) {
        return {
          kind: 'said',
          text: 'datalayer-agent: the "agent" attribute names the agent to show, or "spec" the address of its Agentspec.',
        };
      }
      const token = this.token;
      if (!token) {
        // A public agent, as a visitor without an account:
        // an example kept warm or an address open to visitors, run on the
        // Anonymous Shared Runtime; a decision framed; a refusal said.
        // Read as `Agent` reads a name (one way, `resolveAgent`).
        return resolveAgent({
          app,
          runsOn: {
            kind: 'anonymous-shared',
            api: this.agents(),
            inference: this.inference(),
            origin: this.originUrl(),
          },
        });
      }
      return readEmbeddedAgent({
        api: this.spacerUrl(),
        origin: this.originUrl(),
        app,
        token,
      });
    }

    /** Where its voice runs: ai-agents' speech service, as the platform's configuration says it; one object per address. */
    private spoken: { speechUrl: string } | null = null;

    private get speech(): { speechUrl: string } {
      const speechUrl = coreStore.getState().configuration?.aiAgentsUrl ?? '';
      if (this.spoken?.speechUrl !== speechUrl) {
        this.spoken = { speechUrl };
      }
      return this.spoken;
    }

    /**
     * ai-agents, where a visitor's address is read and beside which the
     * Anonymous Shared Runtime answers: the `api` attribute, else the platform's,
     * else the AI plane's (`DEFAULT_API`). Not Spacer's address (`spacerUrl()`),
     * which lives on another plane.
     */
    private agents(): string {
      return visitorApiOf({ api: this.getAttribute('api') || undefined });
    }

    /**
     * ai-inference, which mints a visitor's token: the `api` attribute, else
     * the platform's, else the AI plane's (`DEFAULT_INFERENCE`) — never the
     * control plane, where no ai-inference answers (28 October 2026: a bare
     * `<datalayer-agent agent="…">` asked prod1 and got "Failed to fetch").
     */
    private inference(): string {
      return visitorInferenceOf({ api: this.getAttribute('api') || undefined });
    }

    /** Spacer, where an agent is read with its embed token: the `api` attribute, else the platform's, else core1's. */
    private spacerUrl(): string {
      return (
        this.getAttribute('api') ||
        coreStore.getState().configuration?.spacerUrl ||
        'https://core1.datalayer.run'
      ).replace(/\/+$/, '');
    }

    private async load(): Promise<void> {
      const turn = ++this.loading;
      let source: EmbedSource;
      try {
        source = await this.read();
      } catch (error) {
        source = {
          kind: 'said',
          text:
            error instanceof Error
              ? error.message
              : `datalayer-agent: ${String(error)}`,
        };
      }
      // A later read wins over an earlier one still in flight.
      if (turn !== this.loading || !this.isConnected) {
        return;
      }
      this.source = source;
      this.draw();
      if (source.kind === 'said' && source.expired) {
        this.dispatchEvent(
          new CustomEvent('token-expired', {
            detail: { app: this.getAttribute('agent') ?? '' },
            bubbles: true,
            composed: true,
          }),
        );
      }
    }

    private unmount(): void {
      this.root?.unmount();
      this.root = null;
      this.frame = null;
    }

    /** The shadow root's skeleton: the bundle's stylesheet, the element's own, and what goes in it. */
    private skeleton(themeCss?: string): ShadowRoot {
      const shadow = this.shadowRoot as ShadowRoot;
      this.unmount();
      shadow.replaceChildren();
      if (stylesheetUrl) {
        const link = document.createElement('link');
        link.rel = 'stylesheet';
        link.href = stylesheetUrl;
        shadow.appendChild(link);
      }
      const style = document.createElement('style');
      style.textContent = embedShadowCss(themeCss);
      shadow.appendChild(style);
      return shadow;
    }

    private say(text: string, className = 'datalayer-agent-said'): void {
      this.setAttribute('data-embed-mode', 'inline');
      const shadow = this.skeleton();
      const note = document.createElement('p');
      note.className = className;
      note.setAttribute('role', 'status');
      note.textContent = text;
      shadow.appendChild(note);
    }

    private draw(): void {
      const source = this.source;
      if (!source) {
        return;
      }
      if (source.kind === 'said') {
        this.say(source.text);
        return;
      }
      if (source.kind === 'missing') {
        console.warn(source.detail);
        this.say(MISSING_SENTENCE, 'datalayer-agent-missing');
        return;
      }
      if (source.kind === 'frame') {
        let framedLanguage: string | undefined;
        try {
          framedLanguage = languageOf(this.getAttribute('language'));
        } catch (error) {
          this.say((error as Error).message);
          return;
        }
        this.setAttribute('data-embed-mode', 'inline');
        const shadow = this.skeleton();
        const frame = document.createElement('iframe');
        frame.className = 'datalayer-agent-frame';
        frame.src = frameInLanguage(source.src, framedLanguage);
        frame.title = 'Datalayer app';
        frame.style.height = `${inlineHeightOf(this.getAttribute('height'))}px`;
        frame.setAttribute('allow', 'clipboard-write');
        shadow.appendChild(frame);
        this.frame = frame;
        return;
      }
      let look: EmbedLook;
      let resume: boolean;
      let language: string | undefined;
      // A public agent talked to without an account: the limited
      // preview, the turns it counts and where Sign in goes (the user,
      // 15 November 2026).
      let preview:
        | { runAsAnonymous: true; maxTurns?: number; signInUrl: string }
        | undefined;
      try {
        look = embedLookOf(this.inputs(), source.app);
        resume = resumeOf(this.getAttribute('resume'));
        language = languageOf(this.getAttribute('language'));
        if (source.visitors && anonymousOf(this.getAttribute('anonymous'))) {
          const maxTurns = maxTurnsAttributeOf(this.getAttribute('max-turns'));
          preview = {
            runAsAnonymous: true,
            ...(maxTurns ? { maxTurns } : {}),
            signInUrl: signInOf(
              this.getAttribute('sign-in'),
              this.originUrl(),
              window.location,
            ),
          };
        }
      } catch (error) {
        this.say((error as Error).message);
        return;
      }
      // A character nothing contributes is said in place, as an attribute
      // that is not one is.
      if (look.mode === 'assistant') {
        const chosen = embedAssistantCharacter(source.app);
        if ('problem' in chosen) {
          this.say(chosen.problem);
          return;
        }
      }
      this.setAttribute('data-embed-mode', look.mode);
      // The theme's own stylesheet: `agent`'s, or the one the agent
      // names.
      const shadow = this.skeleton(
        getThemeConfig(look.variant).themeStyles.css,
      );
      const mount = document.createElement('div');
      mount.className = 'datalayer-agent-root';
      shadow.appendChild(mount);
      this.root = createRoot(mount);
      const server = this.getAttribute('server') || undefined;
      // Where it runs: for a visitor without an account, on the anonymous shared
      // runtime with a visitor's token, the limited preview unless the host
      // says not; on the host's server, the visit's embed
      // token going with the conversation; else on Datalayer, with
      // the signed-in person's credentials.
      const runsOn: AgentRunsOn = source.visitors
        ? {
            kind: 'anonymous-shared',
            visitors: source.visitors,
            anonymous: Boolean(preview),
            ...(preview?.maxTurns ? { maxTurns: preview.maxTurns } : {}),
            ...(preview ? { signInUrl: preview.signInUrl } : {}),
          }
        : server
          ? {
              kind: 'server',
              url: server,
              ...(this.token ? { embedToken: this.token } : {}),
            }
          : { kind: 'datalayer' };
      // One implementation: the element is `Agent` in its shadow root,
      // in its own theme, its overlays drawn there too.
      this.root.render(
        <StyleSheetManager target={shadow as unknown as HTMLElement}>
          <Agent
            agent={source.app}
            runsOn={runsOn}
            theme="own"
            mode={look.mode}
            accent={look.accent}
            colorMode={look.colorMode}
            font={look.font}
            // Its voice, when its Agentspec says one: ai-agents'
            // speech service; the microphone needs the page's
            // Permissions-Policy to allow it.
            speech={this.speech}
            height={inlineHeightOf(this.getAttribute('height'))}
            ownPortal
            host={this.host}
            // The visit's session kept in the page's storage, and picked
            // up again after a reload, unless the host says not.
            resume={resume}
            // The visitor's language, when the host says it.
            {...(language ? { language } : {})}
          />
        </StyleSheetManager>,
      );
    }

    private onMessage(event: MessageEvent): void {
      if (!this.frame || event.source !== this.frame.contentWindow) {
        return;
      }
      if (event.origin !== this.originUrl()) {
        return;
      }
      const data = (event.data ?? {}) as {
        type?: string;
        height?: unknown;
        record?: unknown;
      };
      if (
        data.type === EMBED_MESSAGES.size &&
        typeof data.height === 'number' &&
        data.height > 0
      ) {
        this.frame.style.height = `${Math.ceil(data.height)}px`;
      } else if (data.type === EMBED_MESSAGES.decision) {
        this.dispatchEvent(
          new CustomEvent('decision', {
            detail: data.record,
            bubbles: true,
            composed: true,
          }),
        );
      } else if (data.type === EMBED_MESSAGES.tokenExpired) {
        this.dispatchEvent(
          new CustomEvent('token-expired', {
            detail: { app: this.getAttribute('agent') ?? '' },
            bubbles: true,
            composed: true,
          }),
        );
      }
    }
  }

  customElements.define(tag, DatalayerAgentElement);
  return DatalayerAgentElement;
}
