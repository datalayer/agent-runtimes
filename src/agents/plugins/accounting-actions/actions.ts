/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The accounting buttons: what each says and the request it sends as the
 * person's turn, in French and in English, and what the plugin's settings
 * change of them. Pure.
 *
 * @module agents/plugins/accounting-actions/actions
 */

import { pickLanguage } from '../../agents/language';

/** The languages the buttons are written in; another reads English. */
export type ActionsLanguage = 'en' | 'fr';

/** The icons a button may have, by octicon name. */
export const ACTION_ICONS = [
  'alert',
  'calendar',
  'checklist',
  'clock',
  'credit-card',
  'file',
  'organization',
  'people',
  'question',
  'search',
] as const;

export type ActionIconName = (typeof ACTION_ICONS)[number];

/** One button. */
export type AccountingAction = {
  id: string;
  /** Its words on the button. */
  label: string;
  /** What it shows, in a line, on the empty conversation. */
  description: string;
  /** What is sent as the person's turn, its dates filled in (`fillDates`). */
  prompt: string;
  icon: ActionIconName;
  /** The heading it stands under on the empty conversation. */
  group: string;
};

/** A button as the settings say it: over the plugin's own of the same `id`, or a new one. */
export type ActionSetting = Partial<AccountingAction>;

export type AccountingActionsSettings = {
  /** The buttons, in order, in place of the plugin's own; empty, the plugin's own. */
  actions: ActionSetting[];
  /** `fr` or `en`; empty, the language the chat speaks. */
  language: '' | ActionsLanguage;
};

export const DEFAULT_SETTINGS: AccountingActionsSettings = {
  actions: [],
  language: '',
};

const ICONS: Record<string, ActionIconName> = {
  'unpaid-bills': 'credit-card',
  'overdue-bills': 'alert',
  drafts: 'checklist',
  'unpaid-customer-invoices': 'people',
  'this-month': 'calendar',
  company: 'organization',
};

type Words = Pick<
  AccountingAction,
  'label' | 'description' | 'prompt' | 'group'
>;

const WORDS: Record<ActionsLanguage, Record<string, Words>> = {
  en: {
    'unpaid-bills': {
      label: 'Unpaid bills',
      description: 'What is still due to suppliers',
      prompt:
        'Show me the unpaid supplier bills of my company: posted, and not paid or only partly paid. Put the overdue ones first and give the amount still due on each.',
      group: 'Supplier bills',
    },
    'overdue-bills': {
      label: 'Overdue bills',
      description: 'Past their due date, oldest first',
      prompt:
        'Show me the overdue supplier bills of my company: posted, not fully paid, and due before {today}. Put the oldest due date first and give the amount still due on each.',
      group: 'Supplier bills',
    },
    drafts: {
      label: 'Drafts to approve',
      description: 'Read each one, then approve it',
      prompt:
        'Show me the drafts of my company waiting for my approval, supplier bills and customer invoices. Post none of them: I approve each one myself.',
      group: 'Supplier bills',
    },
    'unpaid-customer-invoices': {
      label: 'Unpaid customer invoices',
      description: 'What customers still owe',
      prompt:
        'Show me the unpaid customer invoices of my company: posted, and not paid or only partly paid. Put the overdue ones first and give the amount still due on each.',
      group: 'Customers and company',
    },
    'this-month': {
      label: 'This month',
      description: 'Bills and invoices since the 1st',
      prompt:
        'Show me the supplier bills and the customer invoices of my company dated from {month_start} to {month_end}.',
      group: 'Customers and company',
    },
    company: {
      label: 'Which company am I in?',
      description: 'The company this conversation reads',
      prompt: 'Which company am I working in? Check it in Odoo.',
      group: 'Customers and company',
    },
  },
  fr: {
    'unpaid-bills': {
      label: 'Factures à payer',
      description: 'Ce qui reste dû aux fournisseurs',
      prompt:
        'Montrez-moi les factures fournisseurs impayées de ma société : comptabilisées, et non payées ou payées en partie seulement. Mettez celles en retard en premier et donnez le montant restant dû de chacune.',
      group: 'Factures fournisseurs',
    },
    'overdue-bills': {
      label: 'Factures en retard',
      description: 'Échéance dépassée, la plus ancienne d’abord',
      prompt:
        'Montrez-moi les factures fournisseurs en retard de ma société : comptabilisées, pas entièrement payées, et dont l’échéance est avant le {today}. Mettez l’échéance la plus ancienne en premier et donnez le montant restant dû de chacune.',
      group: 'Factures fournisseurs',
    },
    drafts: {
      label: 'Brouillons à approuver',
      description: 'Lisez chacun, puis approuvez-le',
      prompt:
        'Montrez-moi les brouillons de ma société qui attendent mon approbation, factures fournisseurs et factures clients. N’en comptabilisez aucun : je les approuve moi-même, un par un.',
      group: 'Factures fournisseurs',
    },
    'unpaid-customer-invoices': {
      label: 'Factures clients impayées',
      description: 'Ce que les clients doivent encore',
      prompt:
        'Montrez-moi les factures clients impayées de ma société : comptabilisées, et non payées ou payées en partie seulement. Mettez celles en retard en premier et donnez le montant restant dû de chacune.',
      group: 'Clients et société',
    },
    'this-month': {
      label: 'Ce mois-ci',
      description: 'Toutes les factures depuis le 1er',
      prompt:
        'Montrez-moi les factures fournisseurs et les factures clients de ma société datées du {month_start} au {month_end}.',
      group: 'Clients et société',
    },
    company: {
      label: 'Dans quelle société suis-je ?',
      description: 'La société lue dans cette conversation',
      prompt:
        'Dans quelle société est-ce que je travaille ? Vérifiez dans Odoo.',
      group: 'Clients et société',
    },
  },
};

/** The bar's own name, for a screen reader. */
export const BAR_WORDS: Record<ActionsLanguage, { bar: string }> = {
  en: { bar: 'Accounting actions' },
  fr: { bar: 'Actions comptables' },
};

/** The language the buttons speak: the settings', else the chat's, else English. */
export function actionsLanguage(
  settings: Partial<AccountingActionsSettings> | undefined,
  chatLanguage: string,
): ActionsLanguage {
  return (pickLanguage(
    ['en', 'fr'],
    [String(settings?.language ?? ''), chatLanguage],
  ) ?? 'en') as ActionsLanguage;
}

const said = (value: unknown): string =>
  typeof value === 'string' ? value.trim() : '';

/**
 * The buttons, in order: the plugin's own, or those of the settings — each
 * over the plugin's own of its `id`, so that a spec may keep one and change
 * its words alone. One with no words or no request is left out, and so is a
 * second one of the same `id`.
 */
export function accountingActions(
  settings: Partial<AccountingActionsSettings> | undefined,
  chatLanguage: string,
): AccountingAction[] {
  const words = WORDS[actionsLanguage(settings, chatLanguage)];
  const asked = Array.isArray(settings?.actions) ? settings.actions : [];
  const given: ActionSetting[] =
    asked.length > 0 ? asked : Object.keys(words).map(id => ({ id }));
  const seen = new Set<string>();
  return given.flatMap((each, index) => {
    if (!each || typeof each !== 'object') {
      return [];
    }
    const id = said(each.id) || `action-${index + 1}`;
    const own = words[id];
    const label = said(each.label) || own?.label || '';
    const prompt = said(each.prompt) || own?.prompt || '';
    if (!label || !prompt || seen.has(id)) {
      return [];
    }
    seen.add(id);
    const icon = said(each.icon) as ActionIconName;
    return [
      {
        id,
        label,
        prompt,
        description: said(each.description) || own?.description || '',
        icon: ACTION_ICONS.includes(icon) ? icon : (ICONS[id] ?? 'question'),
        group: said(each.group) || own?.group || '',
      },
    ];
  });
}

const two = (value: number): string => String(value).padStart(2, '0');

const iso = (date: Date): string =>
  `${date.getFullYear()}-${two(date.getMonth() + 1)}-${two(date.getDate())}`;

/**
 * A request with its dates, as Odoo writes them: `{today}`, `{month_start}`
 * and `{month_end}`, of the person's own day. The agent is told the dates
 * rather than left to guess which month it is.
 */
export function fillDates(prompt: string, now: Date = new Date()): string {
  const dates: Record<string, string> = {
    today: iso(now),
    month_start: iso(new Date(now.getFullYear(), now.getMonth(), 1)),
    month_end: iso(new Date(now.getFullYear(), now.getMonth() + 1, 0)),
  };
  return prompt.replace(
    /\{(today|month_start|month_end)\}/g,
    (_, name: string) => dates[name],
  );
}
