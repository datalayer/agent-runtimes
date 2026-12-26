/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * `@datalayer/agent-plugin-open-invoices` — *Open invoices* in the chat's
 * title bar: one button that asks the agent, as the person's next turn, for
 * the invoices still open: the drafts to approve and the posted ones not
 * fully paid. The answer is the agent's, drawn in the conversation by
 * `invoice-approval`. The button calls no tool and opens no connection; it
 * takes no press while the agent answers, and is an icon alone on a narrow
 * chat, where it stays on the bar.
 *
 * In French or English, as the chat speaks.
 *
 * @module agents/plugins/open-invoices
 */

import type { JSX } from 'react';
import { Button, Text, Tooltip } from '@primer/react';
import { FileIcon } from '@primer/octicons-react';
import { useChatLanguage } from '../../../chat/ChatLanguage';
import { pickLanguage } from '../../agents/language';
import { AgentSlots } from '../../core';
import { defineChromePlugin } from '../../toolCards/chrome';
import { useToolCardBusy, useToolCardSend } from '../../toolCards/kit';

export const OPEN_INVOICES_WORDS = {
  en: {
    label: 'Open invoices',
    tooltip: 'Ask for the drafts to approve and the invoices not fully paid',
    prompt:
      'Show me the open invoices of my company, supplier bills and customer invoices: the drafts waiting for my approval, and those posted but not paid or only partly paid. Give the amount still due on each, the overdue ones first. Post none of them: I approve each draft myself.',
  },
  fr: {
    label: 'Factures ouvertes',
    tooltip:
      'Demander les brouillons à approuver et les factures pas entièrement payées',
    prompt:
      'Montrez-moi les factures ouvertes de ma société, factures fournisseurs et factures clients : les brouillons qui attendent mon approbation, et celles comptabilisées mais non payées ou payées en partie seulement. Donnez le montant restant dû de chacune, celles en retard en premier. N’en comptabilisez aucune : j’approuve moi-même chaque brouillon.',
  },
} as const;

/** Under this width of the title bar, the button is its icon alone. */
const NARROW = '@container (max-width: 560px)';

/** The button; nothing where no chat takes a turn. */
export function OpenInvoicesButton(): JSX.Element | null {
  const send = useToolCardSend();
  const busy = useToolCardBusy();
  const language = pickLanguage(['en', 'fr'], [useChatLanguage()]) ?? 'en';
  const words = OPEN_INVOICES_WORDS[language as 'en' | 'fr'];
  if (!send) {
    return null;
  }
  return (
    <Tooltip text={words.tooltip} direction="s">
      <Button
        size="small"
        leadingVisual={FileIcon}
        aria-label={words.label}
        // Not `disabled`, which would drop the keyboard's focus at each press.
        aria-disabled={busy || undefined}
        data-open-invoices=""
        onClick={() => {
          if (!busy) {
            send(words.prompt);
          }
        }}
        sx={{
          whiteSpace: 'nowrap',
          '&[aria-disabled="true"]': { opacity: 0.5, cursor: 'default' },
          [NARROW]: { '& [data-component="leadingVisual"]': { mr: 0 } },
        }}
      >
        <Text sx={{ [NARROW]: { display: 'none' } }}>{words.label}</Text>
      </Button>
    </Tooltip>
  );
}

export const openInvoicesPlugin = defineChromePlugin({
  id: 'open-invoices',
  displayName: 'Open invoices',
  description:
    'A button in the chat’s title bar that asks for the open invoices as the person’s turn.',
  octicon: 'file',
  emoji: '\u{1F4C2}',
  slots: { header: AgentSlots.chatHeaderAction },
  Component: OpenInvoicesButton,
});

export const OpenInvoicesPlugin = openInvoicesPlugin('header');
export default OpenInvoicesPlugin;
