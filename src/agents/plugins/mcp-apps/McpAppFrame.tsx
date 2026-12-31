/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * An MCP App, drawn where its tool call is: the sandbox proxy in a frame,
 * the app's page inside it, and the bridge between the app and the host.
 *
 * The sequence is the MCP Apps specification's, as its reference host does
 * it: the outer frame loads the host's sandbox proxy from another origin
 * (with the page's content security policy in its address, which the proxy's
 * server turns into a header), the proxy says it is ready, the bridge
 * connects to that frame's window and to no other, the page's markup is
 * handed to the proxy, and once the app has initialized it is sent the
 * tool's input, then its result.
 *
 * @module agents/plugins/mcp-apps/McpAppFrame
 */

import { useEffect, useRef, useState, type JSX, type ReactNode } from 'react';
import { Text, useTheme } from '@primer/react';
import { Box } from '@datalayer/primer-addons';
import {
  buildAllowAttribute,
  PostMessageTransport,
} from '@modelcontextprotocol/ext-apps/app-bridge';
import {
  appBridgeOf,
  hostContextOf,
  MAX_APP_HEIGHT,
  toolResultOf,
  type AppHostActions,
} from './bridge';
import type { AppPushes, DrawnAppHandle } from './push';
import type { McpAppPage, McpAppRelay } from './relay';
import {
  APP_INITIALIZED_TIMEOUT_MS,
  APP_NOT_STARTED,
  mcpAppsSandboxUrl,
  SANDBOX_NOT_READY,
  SANDBOX_READY_TIMEOUT_MS,
  within,
} from './sandbox';

/** What the frame's sandbox attribute allows the proxy: the specification's. */
export const SANDBOX_ATTRIBUTE = 'allow-scripts allow-same-origin allow-forms';

/** What the proxy says once it can be handed a page. */
export const SANDBOX_PROXY_READY = 'ui/notifications/sandbox-proxy-ready';

/** The sandbox proxy's address for a page: its content security policy rides along. */
export function sandboxSrcOf(sandboxUrl: string, page: McpAppPage): string {
  const url = new URL(sandboxUrl);
  if (page.csp) {
    url.searchParams.set('csp', JSON.stringify(page.csp));
  }
  return url.href;
}

/** The app of a tool call, as the runtime handed it to the page. */
export type McpAppData = {
  serverId: string;
  resourceUri: string;
  toolName: string;
  toolInput: Record<string, unknown>;
  result: unknown;
};

export type McpAppFrameProps = {
  app: McpAppData;
  /** The relay of the server the app came from. */
  relay: McpAppRelay;
  actions: Pick<AppHostActions, 'say' | 'openLink'>;
  /** What is drawn when the app cannot be: the tool's result as the chat draws it. */
  fallback: ReactNode;
  /**
   * Where the frame says its app is drawn, and seen, once it has its
   * result: the host then hands it a new one when the session changed what
   * it shows (`./push`). Unsaid, the app keeps the result it was drawn with.
   */
  pushes?: AppPushes;
};

/** Whether the page itself is in front of its person. */
const pageSeen = (): boolean =>
  typeof document === 'undefined' || document.visibilityState !== 'hidden';

export function McpAppFrame({
  app,
  relay,
  actions,
  fallback,
  pushes,
}: McpAppFrameProps): JSX.Element {
  const frame = useRef<HTMLIFrameElement>(null);
  const { resolvedColorMode } = useTheme();
  const theme: 'light' | 'dark' =
    resolvedColorMode === 'night' ? 'dark' : 'light';
  const themeRef = useRef(theme);
  themeRef.current = theme;
  const bridgeRef = useRef<ReturnType<typeof appBridgeOf> | undefined>(
    undefined,
  );
  const [height, setHeight] = useState(0);
  const [border, setBorder] = useState(false);
  const [failed, setFailed] = useState<string>();
  const actionsRef = useRef(actions);
  actionsRef.current = actions;
  const pushesRef = useRef(pushes);
  pushesRef.current = pushes;

  useEffect(() => {
    const iframe = frame.current;
    if (!iframe) {
      return;
    }
    let current = true;
    let connected = false;
    let onReady: ((event: MessageEvent) => void) | undefined;
    let drawn: DrawnAppHandle | undefined;
    let unwatch: (() => void) | undefined;
    const bridge = appBridgeOf(
      relay,
      {
        say: text => actionsRef.current.say(text),
        openLink: url => actionsRef.current.openLink(url),
        resized: size => {
          if (current && typeof size.height === 'number') {
            setHeight(Math.min(Math.ceil(size.height), MAX_APP_HEIGHT));
          }
        },
      },
      hostContextOf({
        theme: themeRef.current,
        maxWidth: iframe.parentElement?.clientWidth || undefined,
      }),
    );
    bridgeRef.current = bridge;

    const draw = async (): Promise<void> => {
      // Fails at once on a host that named no sandbox: nothing is drawn on
      // the page's own origin instead.
      const sandboxUrl = mcpAppsSandboxUrl();
      const page = await relay.readPage(app.resourceUri);
      if (!current) {
        return;
      }
      setBorder(page.prefersBorder === true);
      iframe.setAttribute('sandbox', SANDBOX_ATTRIBUTE);
      const allow = buildAllowAttribute(page.permissions);
      if (allow) {
        iframe.setAttribute('allow', allow);
      }
      const ready = new Promise<void>(resolve => {
        onReady = (event: MessageEvent): void => {
          if (
            event.source === iframe.contentWindow &&
            (event.data as { method?: string } | null)?.method ===
              SANDBOX_PROXY_READY
          ) {
            resolve();
          }
        };
        window.addEventListener('message', onReady);
      });
      iframe.src = sandboxSrcOf(sandboxUrl, page);
      await within(ready, SANDBOX_READY_TIMEOUT_MS, SANDBOX_NOT_READY);
      if (!current || !iframe.contentWindow) {
        return;
      }
      const initialized = new Promise<void>(resolve => {
        bridge.oninitialized = () => resolve();
      });
      // The frame's own window as target and as source: no other frame of
      // the page is heard.
      await bridge.connect(
        new PostMessageTransport(iframe.contentWindow, iframe.contentWindow),
      );
      connected = true;
      await bridge.sendSandboxResourceReady({
        html: page.html,
        csp: page.csp,
        permissions: page.permissions,
      });
      await within(initialized, APP_INITIALIZED_TIMEOUT_MS, APP_NOT_STARTED);
      if (!current) {
        return;
      }
      await bridge.sendToolInput({ arguments: app.toolInput });
      await bridge.sendToolResult(toolResultOf(app.result));
      if (!current || !pushesRef.current) {
        return;
      }
      // Told from here on: in view or not is said as it changes, by the
      // browser's own observers, with no timer.
      let inView = true;
      const handle = pushesRef.current.drawn({
        app,
        relay,
        visible: pageSeen(),
        send: result => (current ? bridge.sendToolResult(result) : undefined),
      });
      drawn = handle;
      const say = (): void => handle.setVisible(inView && pageSeen());
      const observer =
        typeof IntersectionObserver === 'undefined'
          ? undefined
          : new IntersectionObserver(entries => {
              inView = entries.some(entry => entry.isIntersecting);
              say();
            });
      observer?.observe(iframe);
      document.addEventListener('visibilitychange', say);
      unwatch = () => {
        observer?.disconnect();
        document.removeEventListener('visibilitychange', say);
      };
    };
    /** Nothing of the frame is left listening: its proxy's listener, its bridge. */
    const release = (): void => {
      if (onReady) {
        window.removeEventListener('message', onReady);
        onReady = undefined;
      }
      unwatch?.();
      unwatch = undefined;
      drawn?.remove();
      drawn = undefined;
      bridgeRef.current = undefined;
      // The app is told its frame goes, and not waited for.
      if (connected) {
        connected = false;
        bridge
          .teardownResource({}, { timeout: 500 })
          .catch(() => undefined)
          .finally(() => void bridge.close().catch(() => undefined));
      }
    };
    draw().catch((error: unknown) => {
      if (current) {
        console.error(`The MCP App ${app.resourceUri} was not drawn:`, error);
        release();
        setFailed(error instanceof Error ? error.message : String(error));
      }
    });
    return () => {
      current = false;
      release();
    };
    // One frame for one call's app: what it shows after its own result is
    // handed to it by the host (`pushes`), on the same bridge.
  }, [relay, app.resourceUri, app.toolName]);

  // The page's theme, as it changes.
  useEffect(() => {
    bridgeRef.current?.setHostContext({
      ...hostContextOf({
        theme,
        maxWidth: frame.current?.parentElement?.clientWidth || undefined,
      }),
    });
  }, [theme]);

  if (failed) {
    return (
      <Box data-testid="mcp-app-fallback">
        {fallback}
        <Text as="p" sx={{ fontSize: 0, color: 'fg.muted', m: 0, mt: 1 }}>
          {failed}
        </Text>
      </Box>
    );
  }
  return (
    <Box
      data-testid="mcp-app"
      sx={{
        width: '100%',
        my: 1,
        ...(border
          ? {
              border: '1px solid',
              borderColor: 'border.default',
              borderRadius: 2,
              overflow: 'hidden',
            }
          : {}),
      }}
    >
      <iframe
        ref={frame}
        title={`${app.toolName} (${app.serverId})`}
        style={{
          display: 'block',
          width: '100%',
          height,
          border: 0,
          colorScheme: 'normal',
        }}
      />
    </Box>
  );
}

export default McpAppFrame;
