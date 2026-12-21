/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * `@datalayer/agent-plugin-custom-ui-<id>` — the UI plugins a builder
 * defines in the Studio, without code (`customUi` of the agent's spec),
 * each drawn by the generic plugin of its kind:
 *
 * - `message`: a card in the conversation for each call of its tool, its
 *   fields read from the tool's result, its actions sending a turn;
 * - `button`: a button in the chat's header, toolbar or footer, sending
 *   its turn;
 * - `indicator`: a chip there, the value at its path of the tool's latest
 *   result (`ToolResultsStore`); nothing until the tool has answered.
 *
 * Data only: a definition the rules refuse (`validateCustomUi`) is not
 * drawn, and the agent with it is refused with the sentences that say why.
 *
 * @module agents/plugins/custom-ui
 */

import type { JSX } from 'react';
import type { PluginRef } from '@datalayer/reactor';
import type { ToolCallRenderContext } from '../../../types/chat';
import { defineChromePlugin } from '../../toolCards/chrome';
import {
  CardSkeleton,
  defineToolCardPlugin,
  record,
} from '../../toolCards/kit';
import { useLatestToolCall } from '../../toolCards/toolResults';
import {
  checkedCustomUi,
  customUiPlacementOf,
  type CustomUi,
} from './customUi';
import {
  CustomUiButton,
  CustomUiIndicator,
  CustomUiMessageCard,
} from './CustomUiViews';

export * from './customUi';
export * from './CustomUiViews';

/** The plugin id of a custom UI: apart from the catalogue's. */
export const customUiPluginId = (definition: Pick<CustomUi, 'id'>): string =>
  `custom-ui-${definition.id}`;

/** What a card says while its tool is still answering. */
const READING = (name: string) => `${name}: waiting for the result…`;

/** A message card's plugin: drawn for each call of its tool. */
function messagePlugin(definition: CustomUi): PluginRef {
  const tool = definition.tool as string;
  function Card({ context }: { context: ToolCallRenderContext }): JSX.Element {
    if (context.status === 'error') {
      return <>{context.defaultUI}</>;
    }
    if (context.status !== 'complete') {
      return <CardSkeleton label={READING(definition.name)} />;
    }
    const { result } = context;
    // A sentence: the tool answered no data (it refused what it was given).
    if (
      typeof result === 'string' &&
      record(result) === null &&
      !result.trim().startsWith('[')
    ) {
      return <>{context.defaultUI}</>;
    }
    return <CustomUiMessageCard definition={definition} result={result} />;
  }
  return defineToolCardPlugin({
    id: customUiPluginId(definition),
    displayName: definition.name,
    description: `A card its builder defined, drawn with each result of ${tool}.`,
    octicon: 'note',
    emoji: '\u{1F5C2}',
    tools: [tool],
    Card,
  });
}

/** A button's or an indicator's plugin, at its placement. */
function chromePlugin(definition: CustomUi): PluginRef {
  const placement = customUiPlacementOf(definition);
  if (definition.kind === 'button') {
    return defineChromePlugin({
      id: customUiPluginId(definition),
      displayName: definition.name,
      description:
        'A button its builder defined, sending its turn in the person’s name.',
      octicon: definition.icon ?? 'paper-airplane',
      emoji: '\u{1F518}',
      Component: () => <CustomUiButton definition={definition} />,
    })(placement);
  }
  const tool = definition.tool as string;
  function Indicator(): JSX.Element | null {
    const call = useLatestToolCall([tool]);
    return <CustomUiIndicator definition={definition} result={call?.result} />;
  }
  return defineChromePlugin({
    id: customUiPluginId(definition),
    displayName: definition.name,
    description: `A value its builder chose of the latest result of ${tool}.`,
    octicon: definition.icon ?? 'info',
    emoji: '\u{1F3F7}',
    Component: Indicator,
  })(placement);
}

/**
 * The Reactor plugins of an agent's custom UIs, one each, in the order
 * defined. A list the rules refuse is refused whole, with the sentences
 * that say why (`validateCustomUi`): nothing of it is drawn.
 */
export function customUiPluginsFor(list: unknown): PluginRef[] {
  return checkedCustomUi(list).map(definition =>
    definition.kind === 'message'
      ? messagePlugin(definition)
      : chromePlugin(definition),
  );
}
