/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * `@datalayer/agent-plugin-accounting-actions` — the accounting requests a
 * person makes every day, as buttons: the unpaid bills, the overdue ones, the
 * drafts to approve, the unpaid customer invoices, this month, the company.
 *
 * On the empty conversation they are its openers (`AgentChatSuggestion`),
 * each a choice with a line saying what it shows; over the composer they stay
 * as one line of small buttons (`AgentPromptPanel` in an Agent workspace, the
 * `footer` band in `Chat`). Pressing one sends its request as the person's
 * next turn. The plugin calls no tool and opens no connection: what the agent
 * may read is decided for the person who asks, as for a turn they type.
 *
 * Its settings change the buttons or their language (`actions`, `language`);
 * unsaid, they speak the chat's language, French or English.
 *
 * @module agents/plugins/accounting-actions
 */

import type { JSX } from 'react';
import { definePlugin } from '@datalayer/reactor';
import type { ReactorPlugin } from '@datalayer/reactor';
import { useChatLanguage } from '../../../chat/ChatLanguage';
import {
  AgentChatSuggestion,
  AgentPromptPanel,
  type AgentWorkspaceContext,
  type ChatSuggestionItem,
} from '../../core';
import type { ChromeComponentProps } from '../../toolCards/chrome';
import { useToolCardBusy, useToolCardSend } from '../../toolCards/kit';
import { uiManifestOf } from '../../uiManifest';
import { ACTION_ICON, ActionBar } from './ActionBar';
import {
  BAR_WORDS,
  DEFAULT_SETTINGS,
  accountingActions,
  actionsLanguage,
  fillDates,
  type AccountingActionsSettings,
} from './actions';

export const ACCOUNTING_ACTIONS_PLUGIN_NAME =
  '@datalayer/agent-plugin-accounting-actions';

type Settings = Partial<AccountingActionsSettings>;

/** The buttons as the openers of an empty conversation. */
export function accountingOpeners(
  language: string,
  settings?: Settings,
): ChatSuggestionItem[] {
  return accountingActions(settings, language).map(action => ({
    text: action.label,
    message: fillDates(action.prompt),
    ...(action.description ? { description: action.description } : {}),
    ...(action.group ? { group: action.group } : {}),
    Icon: ACTION_ICON[action.icon],
  }));
}

/** The bar, its requests handed to whichever chat it stands in. */
function Bar({
  settings,
  busy,
  send,
}: {
  settings?: Settings;
  busy: boolean;
  send: (request: string) => void;
}): JSX.Element {
  const language = useChatLanguage();
  return (
    <ActionBar
      label={BAR_WORDS[actionsLanguage(settings, language)].bar}
      actions={accountingActions(settings, language)}
      busy={busy}
      onAsk={action => send(fillDates(action.prompt))}
    />
  );
}

/** The bar over the composer of a `Chat`; nothing where no chat takes a turn. */
export function AccountingActions({
  settings,
}: Pick<ChromeComponentProps, 'settings'>): JSX.Element | null {
  const send = useToolCardSend();
  const busy = useToolCardBusy();
  return send ? <Bar settings={settings} busy={busy} send={send} /> : null;
}

/** The bar in the composer's card of an Agent workspace. */
export function AccountingActionsPanel({
  workspace,
  settings,
}: {
  workspace: AgentWorkspaceContext;
  settings?: Settings;
}): JSX.Element {
  return (
    <Bar
      settings={settings}
      busy={workspace.viewControls.busy ?? false}
      send={request => void workspace.submit(request)}
    />
  );
}

/** The plugin, for its one placement: over the composer. */
export function accountingActionsPlugin(): ReactorPlugin<
  AccountingActionsSettings,
  unknown,
  unknown
> {
  return definePlugin<AccountingActionsSettings>({
    name: ACCOUNTING_ACTIONS_PLUGIN_NAME,
    ...uiManifestOf('accounting-actions'),
    config: DEFAULT_SETTINGS,
    build: ctx => {
      const settings = ctx.config;
      const Panel = ({
        workspace,
      }: {
        workspace: AgentWorkspaceContext;
      }): JSX.Element => (
        <AccountingActionsPanel workspace={workspace} settings={settings} />
      );
      ctx.contribute(
        AgentChatSuggestion,
        {
          id: 'accounting-actions',
          suggestions: accountingOpeners('en', settings),
          suggestionsIn: language => accountingOpeners(language, settings),
        },
        { id: 'accounting-actions' },
      );
      ctx.contribute(
        AgentPromptPanel,
        {
          id: 'accounting-actions',
          placement: 'above',
          order: 10,
          Component: Panel,
        },
        { id: 'accounting-actions' },
      );
      return {};
    },
  });
}

export {
  accountingActions,
  actionsLanguage,
  fillDates,
  type AccountingAction,
  type AccountingActionsSettings,
  type ActionSetting,
} from './actions';
export default accountingActionsPlugin;
