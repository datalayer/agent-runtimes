/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The agents' UI in the chat's own chrome. A UI spec says its `placements`; a chrome UI is one
 * component, mounted where its declaration places it:
 *
 * | Placement | An Agent workspace          | `Chat`                               |
 * |-----------|---------------------------|--------------------------------------|
 * | `header`  | `agent.chatHeader`         | items of its header toolbar ("…" when narrow) |
 * | `toolbar` | `agent.promptAction`       | the input toolbar (`toolbarExtras`)  |
 * | `footer`  | `agent.status`             | the band over the prompt (`footerContent`) |
 * | `banner`  | `agent.chatBanner`         | under the title (`headerContent`)    |
 * | `left`    | `agent.leftPanel`          | none (no side panels)                |
 * | `right`   | `agent.rightPanel`         | none (no side panels)                |
 *
 * A header button that must stay on a narrow bar takes `agent.chatHeader.action`
 * instead (`slots`), and `pinned` where the chat registers it
 * (`agents/agentUiPlugins`).
 *
 * A `message` UI is a card in the conversation (`defineToolCardPlugin`).
 *
 * @module agents/toolCards/chrome
 */

import type { ComponentType, JSX, ReactNode } from 'react';
import { Label } from '@primer/react';
import { definePlugin } from '@datalayer/reactor';
import type { ReactorPlugin } from '@datalayer/reactor';
import { AgentSlots } from '../core';
import { uiManifestOf } from '../uiManifest';

export type UiPlacement =
  'header' | 'toolbar' | 'footer' | 'banner' | 'left' | 'right' | 'message';

export type ChromePlacement = Exclude<UiPlacement, 'message'>;

export const CHROME_PLACEMENTS: readonly ChromePlacement[] = [
  'header',
  'toolbar',
  'footer',
  'banner',
  'left',
  'right',
];

/** The Agent slot of each chrome placement. */
export const CHROME_SLOTS: Record<ChromePlacement, string | undefined> = {
  header: AgentSlots.chatHeader,
  toolbar: AgentSlots.promptAction,
  footer: AgentSlots.status,
  banner: AgentSlots.chatBanner,
  left: AgentSlots.leftPanel,
  right: AgentSlots.rightPanel,
};

/** The two side panels' placements. */
export type SidePlacement = 'left' | 'right';

export const isSidePlacement = (
  placement: string | undefined,
): placement is SidePlacement => placement === 'left' || placement === 'right';

/**
 * Where an agent's UI sits in a side panel: after the host's own (a
 * presentation of the agent, order 0), in the order placed.
 */
export const SIDE_PANEL_ORDER = 10;

export const isChromePlacement = (
  placement: string | undefined,
): placement is ChromePlacement =>
  CHROME_PLACEMENTS.includes(placement as ChromePlacement);

export type ChromeComponentProps = {
  placement: ChromePlacement;
  /**
   * The agent spec of the chat, where no workspace says its agent
   * (`Chat`'s `uiAgentSpecId`): what a chrome UI reads of the agent then.
   */
  agentSpecId?: string;
  /** The settings its agent gives it, over its own defaults. */
  settings?: Record<string, unknown>;
};

export type ChromePluginOptions = {
  id: string;
  displayName: string;
  description: string;
  octicon: string;
  emoji: string;
  /** What it draws; nothing when it has nothing true to say. */
  Component: ComponentType<ChromeComponentProps>;
  /**
   * A slot of its own for a placement, in place of `CHROME_SLOTS`' (the
   * plugins manager's footer is the row under the prompt, `promptStatus`).
   */
  slots?: Partial<Record<ChromePlacement, string>>;
};

/**
 * A chrome UI's plugin, for a placement: its component in that placement's
 * slot, under the plugin's one name (`@datalayer/agent-plugin-<id>`).
 */
export function defineChromePlugin(
  options: ChromePluginOptions,
): (
  placement: ChromePlacement,
  tab?: string,
) => ReactorPlugin<Record<string, never>, unknown, unknown> {
  const { Component } = options;
  return (placement, tab) => {
    const slot = options.slots?.[placement] ?? CHROME_SLOTS[placement];
    function Slotted(): JSX.Element {
      return <Component placement={placement} />;
    }
    return definePlugin({
      name: `@datalayer/agent-plugin-${options.id}`,
      displayName: options.displayName,
      description: options.description,
      octicon: options.octicon,
      emoji: options.emoji,
      // What its UI spec says, when it is one: the catalogue's facts on its manifest.
      ...uiManifestOf(options.id),
      build() {
        return {
          components: slot
            ? [
                {
                  slot,
                  id: `${options.id}-${placement}`,
                  Component: Slotted as never,
                  // In a side panel: after the host's own, named for itself.
                  ...(isSidePlacement(placement)
                    ? {
                        order: SIDE_PANEL_ORDER,
                        panel: { label: tab ?? options.displayName },
                      }
                    : {}),
                },
              ]
            : [],
        };
      },
    }) as unknown as ReactorPlugin<Record<string, never>, unknown, unknown>;
  };
}

/** A chip: a few words, the whole sentence as its title. */
export function Chip({
  children,
  title,
  attention = false,
  data,
}: {
  children: ReactNode;
  title: string;
  attention?: boolean;
  data?: string;
}): JSX.Element {
  return (
    <Label
      variant={attention ? 'attention' : 'secondary'}
      title={title}
      aria-label={title}
      data-chrome-chip={data}
    >
      {children}
    </Label>
  );
}
