/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * What the Belgian tools of the Datalayer MCP server do, by task — the
 * Belgian Federal Assistant's services panel (`showBelgianServices`) and
 * the words it answers the model.
 *
 * Each service says the tools behind it, whether it needs the company's
 * Business ID (its enterprise number, KBO/BCE) or none, whether it is there
 * now or coming, and a first prompt to try it. Most need no company: a
 * VAT number check, addresses, statistics, open data, transport and the tax
 * files' checks. The company's own mail, documents and filings will need
 * its enterprise number and the mandates its owner signs.
 *
 * @module agents/plugins/belgian-federal/services
 */

export type ServiceNeed = 'none' | 'business-id';

export type BelgianService = {
  id: string;
  title: string;
  /** One line: what the person gets. */
  line: string;
  /** The MCP tools behind it. */
  tools: readonly string[];
  needs: ServiceNeed;
  /** There now, or coming once Datalayer's registrations are granted. */
  status: 'ready' | 'coming';
  /** A first prompt, sent as the person's turn by **Try**. */
  prompt?: string;
};

export type ServiceGroupId = 'company' | 'tax' | 'data' | 'transport' | 'state';

export type BelgianServiceGroup = {
  id: ServiceGroupId;
  title: string;
  services: readonly BelgianService[];
};

export const SERVICE_GROUP_IDS: readonly ServiceGroupId[] = [
  'company',
  'tax',
  'data',
  'transport',
  'state',
];

export const BELGIAN_SERVICES: readonly BelgianServiceGroup[] = [
  {
    id: 'company',
    title: 'Companies',
    services: [
      {
        id: 'vat-number',
        title: 'Check a VAT number',
        line: 'Valid now in the EU’s VIES, with the registered name and address.',
        tools: ['vies_check_vat'],
        needs: 'none',
        status: 'ready',
        prompt:
          'Check the Belgian VAT number BE0403170701: is it valid, and what are the registered name and address?',
      },
      {
        id: 'own-company',
        title: 'Your company’s record',
        line: 'Your own enterprise number checked in VIES, as your organization names it.',
        tools: ['vies_check_vat'],
        needs: 'business-id',
        status: 'ready',
        prompt:
          'Check my company’s VAT number in VIES and show its registered name and address.',
      },
    ],
  },
  {
    id: 'tax',
    title: 'Tax checks before you file',
    services: [
      {
        id: 'vat-return',
        title: 'VAT return',
        line: 'Your Intervat XML against FPS Finance’s schemas and grids; the declarant compared with your company.',
        tools: ['intervat_validate_return'],
        needs: 'none',
        status: 'ready',
        prompt:
          'I will paste my quarterly VAT return (Intervat XML): check it and tell me what Intervat would refuse.',
      },
      {
        id: 'listing',
        title: 'Customer listing',
        line: 'The annual customer listing or the intra-Community statement, counts and totals included.',
        tools: ['intervat_validate_listing'],
        needs: 'none',
        status: 'ready',
        prompt:
          'Check my annual customer listing before I file it: do its counts and totals add up?',
      },
      {
        id: 'declaration',
        title: 'Other declarations',
        line: 'The special declaration, an EU VAT refund, a prorata adjustment or new vehicles.',
        tools: ['intervat_validate_declaration'],
        needs: 'none',
        status: 'ready',
        prompt:
          'I will paste a special VAT declaration (629): check it against FPS Finance’s schema.',
      },
      {
        id: 'ac4',
        title: 'AC4 excise declaration',
        line: 'Checked against the published B2B schema and rules before you send it.',
        tools: ['ac4_validate_declaration'],
        needs: 'none',
        status: 'ready',
        prompt:
          'I will paste my AC4 excise declaration: check it before I send it.',
      },
    ],
  },
  {
    id: 'data',
    title: 'Open data and statistics',
    services: [
      {
        id: 'addresses',
        title: 'Official addresses',
        line: 'Belgium’s address registers (BeST): an address found, checked, or those nearby.',
        tools: [
          'best_search_addresses',
          'best_addresses_near',
          'best_get_address',
        ],
        needs: 'none',
        status: 'ready',
        prompt:
          'Find the official address of Rue de la Loi 16 in Brussels, with its postcode.',
      },
      {
        id: 'statbel',
        title: 'Statbel figures',
        line: 'The national statistics office’s tables, with their source.',
        tools: ['statbel_find_views', 'statbel_get_view'],
        needs: 'none',
        status: 'ready',
        prompt:
          'What are the latest population figures from Statbel for Ghent, Liège and Leuven?',
      },
      {
        id: 'datasets',
        title: 'Datasets, previewed',
        line: 'data.gov.be and transportdata.be searched, a file previewed and summarised.',
        tools: [
          'open_data_search',
          'open_data_get',
          'open_data_preview',
          'open_data_stats',
        ],
        needs: 'none',
        status: 'ready',
        prompt:
          'Find open datasets on bicycle counts in Brussels and preview the most recent one.',
      },
      {
        id: 'regional',
        title: 'Regional portals',
        line: 'Wallonia and Brussels (ODWB), Infrabel and the City of Brussels, queried on the portal.',
        tools: ['regional_data_search', 'regional_data_query'],
        needs: 'none',
        status: 'ready',
        prompt:
          'Search the Walloon and Brussels portal for air quality datasets and show the latest rows.',
      },
    ],
  },
  {
    id: 'transport',
    title: 'Transport now',
    services: [
      {
        id: 'disruptions',
        title: 'Disruptions',
        line: 'SNCB, De Lijn and TEC disruptions, and road events in Brussels and Flanders.',
        tools: ['transit_disruptions', 'traffic_events'],
        needs: 'none',
        status: 'ready',
        prompt:
          'Are there train disruptions between Brussels and Antwerp right now?',
      },
      {
        id: 'mobility',
        title: 'Shared bikes and scooters',
        line: 'Blue-bike stations and shared vehicles near a place.',
        tools: ['shared_bikes_near', 'shared_mobility_near'],
        needs: 'none',
        status: 'ready',
        prompt: 'Where are the nearest Blue-bikes to Gent-Sint-Pieters?',
      },
      {
        id: 'parking',
        title: 'Car parks',
        line: 'Free places now, Ghent’s included.',
        tools: ['parking_availability'],
        needs: 'none',
        status: 'ready',
        prompt:
          'How many free places are there in Ghent’s car parks right now?',
      },
    ],
  },
  {
    id: 'state',
    title: 'With the State',
    services: [
      {
        id: 'ebox',
        title: 'Official mail (e-Box)',
        line: 'Your company’s e-Box read, with the mandate its owner signs.',
        tools: [],
        needs: 'business-id',
        status: 'coming',
      },
      {
        id: 'myminfin',
        title: 'MyMinfin documents',
        line: 'Your company’s tax documents, with its VAT mandate.',
        tools: [],
        needs: 'business-id',
        status: 'coming',
      },
      {
        id: 'file-vat',
        title: 'File a VAT return',
        line: 'Filed in Intervat for your company, after your approval.',
        tools: [],
        needs: 'business-id',
        status: 'coming',
      },
    ],
  },
];

/** The groups shown: one when the agent names it, every one otherwise. */
export function servicesShown(focus: unknown): readonly BelgianServiceGroup[] {
  const group = BELGIAN_SERVICES.find(each => each.id === focus);
  return group ? [group] : BELGIAN_SERVICES;
}

/** What `showBelgianServices` answers the model. */
export function servicesMessage(
  groups: readonly BelgianServiceGroup[],
  company: { name: string; formatted: string } | null,
): string {
  const lines = groups.flatMap(group => [
    `${group.title}:`,
    ...group.services.map(
      service =>
        `- ${service.title}${service.status === 'coming' ? ' (coming)' : ''}${service.needs === 'business-id' ? ' [needs the enterprise number]' : ''}${service.tools.length ? `: ${service.tools.join(', ')}` : ''}`,
    ),
  ]);
  return [
    'The person is shown the Belgian services by task, each with a Try button that sends its first prompt as their turn. Do not repeat the list; say in one or two lines where to start.',
    company
      ? `The company chosen: ${company.name} (${company.formatted}).`
      : 'No company is chosen yet: pickOrganization proposes one.',
    ...lines,
  ].join('\n');
}
