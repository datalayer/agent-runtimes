/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * `@datalayer/agent-plugin-belgian-federal` — the Belgian Federal
 * Assistant's frontend tools and what they draw.
 *
 * Three tools of the `belgian-federal` set, run in the page with the
 * person's own session:
 *
 * - `list_organizations` (`listOrganizations`) — the person's organizations
 *   with their Business ID, the Belgian enterprise number (KBO/BCE), and
 *   whether it is valid, fails its check or is not set;
 * - `pick_organization` (`pickOrganization`) — the same as a picker, the
 *   organization with a valid number proposed first; **Act for …** sends
 *   the choice as the person's next turn ("Company chosen": uid, handle,
 *   name, enterprise number, VAT number). With none valid, the card says
 *   where an owner adds it (the organization's settings, `#business-id`);
 * - `show_belgian_services` (`showBelgianServices`) — what the Belgian tools
 *   do, by task, which need the enterprise number, and **Try**.
 *
 * Each answers the model a `message` saying what the person is shown and
 * what to do next, and the card draws the same answer. The company chosen
 * shows in the chat's title bar (`CompanyChip`) until the conversation
 * starts over. Nothing is changed anywhere: IAM is read, never written.
 *
 * @module agents/plugins/belgian-federal
 */

import type { JSX } from 'react';
import { lazy, Suspense, useContext, useSyncExternalStore } from 'react';
import type { ToolCallRenderContext } from '../../../types/chat';
import type { FrontendToolDefinition } from '../../../types/tools';
import { AgentSlots } from '../../core';
import {
  CardSkeleton,
  defineToolCardPlugin,
  record,
  toolPattern,
  useToolCardSend,
} from '../../toolCards/kit';
import { ToolResultsContext } from '../../toolCards/toolResults';
import { CHOSEN_COMPANY, type ChosenCompanyStore } from './chosenCompany';
import { readOrganizations, readOrganizationsAnswer } from './organizations';
import { SERVICE_GROUP_IDS, servicesMessage, servicesShown } from './services';
import { BELGIAN_WORDS } from './words';

/*
 * The cards and the title bar's chip, loaded when a call or a chosen company
 * is first drawn: a conversation of another agent does not carry them.
 */
const OrganizationsCard = lazy(() =>
  import('./BelgianCards').then(module => ({
    default: module.OrganizationsCard,
  })),
);
const ServicesCard = lazy(() =>
  import('./BelgianCards').then(module => ({ default: module.ServicesCard })),
);
const CompanyChip = lazy(() =>
  import('./BelgianCards').then(module => ({ default: module.CompanyChip })),
);

export const BELGIAN_FEDERAL_PLUGIN_NAME =
  '@datalayer/agent-plugin-belgian-federal';

export const LIST_ORGANIZATIONS = 'list_organizations';
export const PICK_ORGANIZATION = 'pick_organization';
export const SHOW_BELGIAN_SERVICES = 'show_belgian_services';

export const BELGIAN_FEDERAL_TOOL_NAMES = [
  LIST_ORGANIZATIONS,
  PICK_ORGANIZATION,
  SHOW_BELGIAN_SERVICES,
] as const;

const NO_ARGUMENTS = {
  type: 'object',
  properties: {},
  additionalProperties: false,
} as const;

/** The tools, run in the page. */
export function belgianFederalTools(
  store: ChosenCompanyStore = CHOSEN_COMPANY,
): FrontendToolDefinition[] {
  return [
    {
      name: LIST_ORGANIZATIONS,
      description:
        'Lists the signed-in person’s organizations on Datalayer, each with its Business ID — the Belgian enterprise number (KBO/BCE) of the company it is — and whether that number is valid, fails its check or is not set, and their role (an owner sets it). The person is shown the list. Use it when they ask to see their organizations; to choose the company you act for, use pickOrganization instead. Reads only.',
      parameters: NO_ARGUMENTS,
      handler: async () => readOrganizations('list'),
      summaryOf: () => 'Your organizations',
    },
    {
      name: PICK_ORGANIZATION,
      description:
        'Shows the person a picker of their organizations to choose the company you act for, the one with a valid Belgian enterprise number proposed first. Their choice comes back as their next turn, titled "Company chosen", with the organization’s uid, handle, name, enterprise number and VAT number; wait for it. With no valid number, the person is shown where an owner adds it. Reads only; call it once, and again only when they ask to change.',
      parameters: NO_ARGUMENTS,
      handler: async () => readOrganizations('pick'),
      summaryOf: () => 'Choose the company',
    },
    {
      name: SHOW_BELGIAN_SERVICES,
      description:
        'Shows the person what you can do in Belgium, by task — companies, tax checks before filing, open data and statistics, transport now, and what is coming with the State — with which services need their company’s enterprise number, and a Try button for each. Use it when they ask what you can do. Do not repeat its list in your answer.',
      parameters: {
        type: 'object',
        properties: {
          focus: {
            type: 'string',
            enum: [...SERVICE_GROUP_IDS],
            description:
              'One task to show alone: company, tax, data, transport or state; every task unsaid.',
          },
        },
        additionalProperties: false,
      },
      handler: async args => {
        const focus = typeof args.focus === 'string' ? args.focus : undefined;
        const groups = servicesShown(focus);
        const company = store.get();
        return {
          action: 'services',
          focus: groups.length === 1 ? groups[0].id : null,
          company: company
            ? { name: company.name, formatted: company.formatted }
            : null,
          message: servicesMessage(groups, company),
        };
      },
      summaryOf: () => 'Belgian services',
    },
  ];
}

/** Which of the three tools a call is, by its bare, camel-case or prefixed name. */
export function belgianToolOf(
  name: string,
): (typeof BELGIAN_FEDERAL_TOOL_NAMES)[number] | null {
  return (
    BELGIAN_FEDERAL_TOOL_NAMES.find(tool => toolPattern(tool).test(name)) ??
    null
  );
}

/** A call, drawn where it lands. */
export function BelgianFederalCard({
  context,
}: {
  context: ToolCallRenderContext;
}): JSX.Element {
  const send = useToolCardSend();
  const tool = belgianToolOf(context.toolName || context.name || '');
  if (!tool || context.status === 'error') {
    return <>{context.defaultUI}</>;
  }
  if (tool === SHOW_BELGIAN_SERVICES) {
    const focus = record(context.args)?.focus;
    return (
      <Suspense fallback={<CardSkeleton label={BELGIAN_WORDS.loading} />}>
        <ServicesCard groups={servicesShown(focus)} send={send} />
      </Suspense>
    );
  }
  if (context.status !== 'complete') {
    return <CardSkeleton label={BELGIAN_WORDS.loading} />;
  }
  const answer = readOrganizationsAnswer(context.result);
  if (!answer) {
    // A sentence: the tool could not read IAM; the chat's row says it.
    return <>{context.defaultUI}</>;
  }
  return (
    <Suspense fallback={<CardSkeleton label={BELGIAN_WORDS.loading} />}>
      <OrganizationsCard answer={answer} send={send} />
    </Suspense>
  );
}

/** The company chosen, in the title bar, cleared when the conversation starts over. */
export function BelgianCompanyHeader(): JSX.Element | null {
  const results = useContext(ToolResultsContext);
  const generation = useSyncExternalStore(
    results.subscribe,
    results.getGeneration,
    results.getGeneration,
  );
  const company = useSyncExternalStore(
    CHOSEN_COMPANY.subscribe,
    CHOSEN_COMPANY.get,
    CHOSEN_COMPANY.get,
  );
  if (!company) {
    return null;
  }
  return (
    <Suspense fallback={null}>
      <CompanyChip generation={generation} />
    </Suspense>
  );
}

export const BelgianFederalPlugin = defineToolCardPlugin({
  id: 'belgian-federal',
  displayName: 'Belgian federal services',
  description:
    'Your organizations with their Belgian enterprise number, a picker that proposes the one with a valid number, and what the Belgian tools do by task.',
  octicon: 'organization',
  emoji: '\u{1F1E7}\u{1F1EA}',
  tools: BELGIAN_FEDERAL_TOOL_NAMES,
  Card: BelgianFederalCard,
  frontendTools: belgianFederalTools(),
  components: [
    {
      slot: AgentSlots.chatHeader,
      id: 'belgian-federal-company',
      Component: BelgianCompanyHeader as never,
    },
  ],
});

export { BELGIAN_WORDS } from './words';
export {
  BELGIAN_FLAG,
  CompanyChip,
  EnterpriseNumber,
  FlagMark,
  OrganizationsCard,
  ServicesCard,
} from './BelgianCards';
export { CHOSEN_COMPANY, ChosenCompanyStore } from './chosenCompany';
export * from './organizations';
export * from './services';
export default BelgianFederalPlugin;
