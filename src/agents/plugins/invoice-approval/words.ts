/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The invoice card's words, in English and in French: its labels, and the
 * requests its buttons send as the person's turn. Pure.
 *
 * @module agents/plugins/invoice-approval/words
 */

import { pickLanguage } from '../../agents/language';
import { money } from '../../toolCards/kit';
import type { InvoiceGroupId, InvoiceKind, PaymentState } from './read';

/** The form an approval is sent as: the agent's instructions name it, so it is said in no other language. */
export const APPROVAL_FORM = 'Invoice approval';

export type InvoiceLanguage = 'en' | 'fr';

const plural = (count: number, one: string, many: string): string =>
  `${count} ${count === 1 ? one : many}`;

/** French counts 0 and 1 as one. */
const pluriel = (count: number, one: string, many: string): string =>
  `${count} ${count < 2 ? one : many}`;

const ENGLISH = {
  title: {
    supplier: 'Supplier bills',
    customer: 'Customer invoices',
    mixed: 'Invoices',
  } as Record<InvoiceKind, string>,
  region: (title: string, company: string) =>
    company ? `${title} of ${company}` : title,
  subtitle:
    'Approve a draft to have the agent post it in Odoo. Nothing is posted before you do.',
  writing: 'Reading the invoices…',
  empty: 'No invoices to show',
  emptyHint: 'The agent found none in Odoo for this request.',
  caption: (count: number, drafts: number) =>
    `${plural(count, 'invoice', 'invoices')}, ${drafts} to approve`,
  toApprove: (count: number) => `${count} to approve`,
  overdue: (count: number) => `${count} overdue`,
  stillDue: 'Still due',
  ofWhichOverdue: 'of which overdue',
  someUnknown:
    'Not counting partly paid invoices whose remaining amount was not given.',
  groups: {
    overdue: 'Overdue',
    unpaid: 'Not due yet',
    drafts: 'Drafts to approve',
    other: 'Paid and other',
  } as Record<InvoiceGroupId, string>,
  columns: {
    invoice: 'Invoice',
    due: 'Due',
    amount: 'Amount',
    state: 'State',
    action: 'Action',
  },
  draftNumber: 'Draft',
  daysOverdue: (days: number) => `${plural(days, 'day', 'days')} overdue`,
  ofTotal: (total: string) => `of ${total}`,
  creditNote: 'Credit note',
  states: {
    draft: 'Draft',
    posted: 'Approved',
    cancel: 'Cancelled',
  },
  payments: {
    not_paid: 'Not paid',
    partial: 'Partly paid',
    in_payment: 'In payment',
    paid: 'Paid',
    reversed: 'Reversed',
    invoicing_legacy: 'Legacy',
  } as Record<Exclude<PaymentState, ''>, string>,
  approve: 'Approve',
  approveLabel: (invoice: string) => `Approve ${invoice}`,
  details: 'Details',
  detailsLabel: (invoice: string) => `Details of ${invoice}`,
  sent: 'Sent to the agent',
  posted: 'Posted',
  waitingRow: 'Waiting for confirmation',
  declinedRow: 'Declined',
  refusedRow: 'Refused',
  failedRow: 'Not posted',
  sides: { supplier: 'Supplier bill', customer: 'Customer invoice' },
  detailsPrompt: (invoice: string, id: string) =>
    `Show me the details of ${invoice} (Odoo id ${id}): its lines, its taxes, its due date and what is still due on it.`,
  followUps: 'What next?',
  onlyOverdue: 'Only overdue',
  onlyOverduePrompt: (kind: InvoiceKind) =>
    `From these, show me only the overdue ${
      kind === 'customer' ? 'customer invoices' : 'bills'
    }, the oldest due date first.`,
  byPartner: {
    supplier: 'By supplier',
    customer: 'By customer',
    mixed: 'By partner',
  } as Record<InvoiceKind, string>,
  byPartnerPrompt: (kind: InvoiceKind) =>
    `Add these up by ${
      kind === 'mixed' ? 'partner' : kind
    }: what is still due for each, in each currency, the largest first.`,
  post: {
    posting: 'Posting the invoice in Odoo…',
    waiting: 'Waiting for an approval. Nothing is posted yet.',
    posted: (invoice: string) =>
      invoice ? `${invoice} is posted in Odoo.` : 'The invoice is posted.',
    declined: 'The invoice was not posted: the confirmation was declined.',
    refused: 'The invoice was not posted: you are not allowed to do this.',
    failed:
      'Posting did not finish. Check the invoice before you approve it again.',
  },
  refused: 'You are not allowed to do this, so the agent did not do it.',
  declined: 'This was declined, so the agent did not do it.',
  failed: 'The invoices could not be read in Odoo. Ask again in a moment.',
  ask: 'Ask the person who shared this agent if you need it.',
};

export type InvoiceWords = typeof ENGLISH;

const FRENCH: InvoiceWords = {
  title: {
    supplier: 'Factures fournisseurs',
    customer: 'Factures clients',
    mixed: 'Factures',
  },
  region: (title, company) => (company ? `${title} de ${company}` : title),
  subtitle:
    'Approuvez un brouillon pour que l’agent le comptabilise dans Odoo. Rien n’est comptabilisé avant.',
  writing: 'Lecture des factures…',
  empty: 'Aucune facture à afficher',
  emptyHint: 'L’agent n’en a trouvé aucune dans Odoo pour cette demande.',
  caption: (count, drafts) =>
    `${pluriel(count, 'facture', 'factures')}, ${drafts} à approuver`,
  toApprove: count => `${count} à approuver`,
  overdue: count => `${count} en retard`,
  stillDue: 'Reste dû',
  ofWhichOverdue: 'dont en retard',
  someUnknown:
    'Sans les factures payées en partie dont le reste dû n’a pas été donné.',
  groups: {
    overdue: 'En retard',
    unpaid: 'Pas encore échues',
    drafts: 'Brouillons à approuver',
    other: 'Payées et autres',
  },
  columns: {
    invoice: 'Facture',
    due: 'Échéance',
    amount: 'Montant',
    state: 'État',
    action: 'Action',
  },
  draftNumber: 'Brouillon',
  daysOverdue: days => `${pluriel(days, 'jour', 'jours')} de retard`,
  ofTotal: total => `sur ${total}`,
  creditNote: 'Note de crédit',
  states: {
    draft: 'Brouillon',
    posted: 'Approuvée',
    cancel: 'Annulée',
  },
  payments: {
    not_paid: 'Non payée',
    partial: 'Payée en partie',
    in_payment: 'Paiement en cours',
    paid: 'Payée',
    reversed: 'Extournée',
    invoicing_legacy: 'Ancien système',
  },
  approve: 'Approuver',
  approveLabel: invoice => `Approuver ${invoice}`,
  details: 'Détails',
  detailsLabel: invoice => `Détails de ${invoice}`,
  sent: 'Envoyé à l’agent',
  posted: 'Comptabilisée',
  waitingRow: 'En attente de confirmation',
  declinedRow: 'Non confirmée',
  refusedRow: 'Refusé',
  failedRow: 'Non comptabilisée',
  sides: { supplier: 'Facture fournisseur', customer: 'Facture client' },
  detailsPrompt: (invoice, id) =>
    `Montrez-moi le détail de ${invoice} (identifiant Odoo ${id}) : ses lignes, ses taxes, son échéance et ce qui reste dû.`,
  followUps: 'Et ensuite ?',
  onlyOverdue: 'Seulement en retard',
  onlyOverduePrompt: kind =>
    `Parmi celles-ci, montrez-moi seulement les factures ${
      kind === 'customer' ? 'clients ' : ''
    }en retard, l’échéance la plus ancienne en premier.`,
  byPartner: {
    supplier: 'Par fournisseur',
    customer: 'Par client',
    mixed: 'Par partenaire',
  },
  byPartnerPrompt: kind =>
    `Additionnez-les par ${
      kind === 'supplier'
        ? 'fournisseur'
        : kind === 'customer'
          ? 'client'
          : 'partenaire'
    } : ce qui reste dû pour chacun, dans chaque devise, le plus élevé en premier.`,
  post: {
    posting: 'Comptabilisation de la facture dans Odoo…',
    waiting: 'En attente d’une approbation. Rien n’est encore comptabilisé.',
    posted: invoice =>
      invoice
        ? `${invoice} est comptabilisée dans Odoo.`
        : 'La facture est comptabilisée.',
    declined:
      'La facture n’a pas été comptabilisée : la confirmation a été refusée.',
    refused:
      'La facture n’a pas été comptabilisée : vous n’y êtes pas autorisé.',
    failed:
      'La comptabilisation n’a pas abouti. Vérifiez la facture avant de l’approuver à nouveau.',
  },
  refused: 'Vous n’y êtes pas autorisé : l’agent ne l’a donc pas fait.',
  declined: 'La confirmation a été refusée : l’agent ne l’a donc pas fait.',
  failed:
    'Les factures n’ont pas pu être lues dans Odoo. Redemandez dans un instant.',
  ask: 'Demandez à la personne qui a partagé cet agent si vous en avez besoin.',
};

export const INVOICE_WORDS: Record<InvoiceLanguage, InvoiceWords> = {
  en: ENGLISH,
  fr: FRENCH,
};

/** The language the card speaks for a chat in `language`. */
export function invoiceLanguage(language: string): InvoiceLanguage {
  return (pickLanguage(['en', 'fr'], [language]) ?? 'en') as InvoiceLanguage;
}

/** An amount as the language writes it: `EUR 1,210.00`, `1 210,00 €`. */
export function amountIn(
  language: InvoiceLanguage,
  value: number,
  currency: string,
): string {
  if (language === 'fr') {
    try {
      return value.toLocaleString(
        'fr',
        currency
          ? { style: 'currency', currency }
          : { minimumFractionDigits: 2, maximumFractionDigits: 2 },
      );
    } catch {
      // Not a currency code: as said.
    }
  }
  return money(value, currency);
}

/** A date as the language writes it (`31 Dec 2026`); as given when it is none. */
export function dateIn(language: InvoiceLanguage, value: string): string {
  const day = /^\d{4}-\d{2}-\d{2}/.exec(value)?.[0];
  const date = day ? new Date(`${day}T00:00:00Z`) : undefined;
  return date && !Number.isNaN(date.getTime())
    ? date.toLocaleDateString(language === 'fr' ? 'fr' : 'en-GB', {
        day: 'numeric',
        month: 'short',
        year: 'numeric',
        timeZone: 'UTC',
      })
    : value;
}
