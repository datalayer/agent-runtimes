/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The words of the Belgian federal services' cards, apart from the cards
 * (`BelgianCards`), which load when a call is first drawn.
 *
 * @module agents/plugins/belgian-federal/words
 */

import type { BusinessIdState } from './organizations';

export const BELGIAN_WORDS = {
  eyebrow: 'Belgian federal services',
  pickTitle: 'Which company do I act for?',
  pickSubtitle:
    'I act for one company: the organization whose enterprise number you choose here.',
  listTitle: 'Your organizations',
  listSubtitle:
    'Each with its enterprise number (KBO/BCE) as Datalayer keeps it.',
  legend: 'Your organizations',
  recommended: 'Proposed',
  act: (name: string) => `Act for ${name}`,
  chooseOne: 'Choose an organization',
  chosen: (name: string, formatted: string) =>
    `Acting for ${name} · ${formatted}`,
  chosenNote: 'Sent to the agent. Ask it to change company at any time.',
  submission: 'Company chosen',
  noSend: 'Tell the agent which one in the chat.',
  states: {
    valid: 'Valid',
    invalid: 'Fails the check',
    'not-set': 'Not set',
    unreadable: 'Not readable',
  } satisfies Record<BusinessIdState, string>,
  add: 'Add it',
  fix: 'Fix it',
  askOwner: 'An owner adds it',
  cbe: 'See it at the CBE',
  noneValidTitle: 'No enterprise number yet',
  noneValid:
    'None of your organizations has a valid Belgian enterprise number. An owner adds it once, in the organization’s settings; everything that needs no company works meanwhile.',
  noOrganizationsTitle: 'No organization yet',
  noOrganizations:
    'Create an organization for your company, then add its enterprise number. Everything that needs no company works meanwhile.',
  addNumber: 'Add your enterprise number',
  createOrganization: 'Create an organization',
  howItWorks: 'How it works',
  signedOutTitle: 'Sign in to choose your company',
  signedOut:
    'Your organizations are read with your own Datalayer session. Signed out, I still check VAT numbers, addresses, statistics, open data, transport and tax files.',
  loading: 'Reading your organizations…',
  servicesTitle: 'What I can do in Belgium',
  servicesSubtitle: 'By task. Most need no company at all.',
  needsNone: 'No company needed',
  needsId: 'Needs your enterprise number',
  ready: 'Ready for your company',
  coming: 'Coming',
  try: 'Try',
  tryLabel: (title: string) => `Try: ${title}`,
  noCompany: 'No company chosen',
  choose: 'Choose my company',
  chooseAsk:
    'Which of my organizations has a Belgian enterprise number? Help me pick the company you act for.',
  chip: (name: string, formatted: string) =>
    `Acting for ${name}, enterprise number ${formatted}`,
} as const;
