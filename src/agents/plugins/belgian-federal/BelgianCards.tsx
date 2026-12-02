/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * What the Belgian Federal Assistant's tools draw in the conversation.
 *
 * The look is an official letter's: the tricolour ribbon down the card's
 * edge (the flag's own black, yellow and red — the one colour not taken from
 * the theme), a small-caps line naming the service, and the enterprise
 * number set as a register prints it, in tabular figures on an inset
 * ground. Everything else is the theme's: primer-addons' `Card` and `Box`,
 * its tokens, its tones for the number's state.
 *
 * - `OrganizationsCard` — the person's organizations with their enterprise
 *   number and its state; as a picker (`pickOrganization`), a radio group
 *   with the valid number proposed and one primary action, **Act for …**,
 *   which sends the choice as the person's next turn; with none valid, where
 *   an owner adds it.
 * - `ServicesCard` — what the Belgian tools do, by task, which need the
 *   company's enterprise number, and **Try** to send a first prompt.
 * - `CompanyChip` — the company chosen, in the chat's title bar.
 *
 * @module agents/plugins/belgian-federal/BelgianCards
 */

import type { JSX, ReactNode } from 'react';
import {
  useEffect,
  useId,
  useRef,
  useState,
  useSyncExternalStore,
} from 'react';
import { Button, Heading, Label, Link, Text } from '@primer/react';
import {
  ArrowRightIcon,
  CheckCircleFillIcon,
  LawIcon,
  OrganizationIcon,
  PulseIcon,
  DatabaseIcon,
  FileIcon,
  MailIcon,
} from '@primer/octicons-react';
import { Box, Card } from '@datalayer/primer-addons';
import { submitCard, type ToolCardSend } from '../../toolCards/kit';
import {
  BUSINESS_ID_WORDS,
  CONNECT_YOUR_COMPANY_URL,
  NEW_ORGANIZATION_URL,
  cbeRecordUrl,
  type BelgianOrganization,
  type BusinessIdState,
  type OrganizationsAnswer,
} from './organizations';
import {
  type BelgianServiceGroup,
  type BelgianService,
  type ServiceGroupId,
} from './services';
import {
  CHOSEN_COMPANY,
  type ChosenCompany,
  type ChosenCompanyStore,
} from './chosenCompany';

/** The flag's colours: the national emblem, the same in every theme. */
export const BELGIAN_FLAG = ['#000000', '#FDDA24', '#EF3340'] as const;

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

const STATE_VARIANT: Record<
  BusinessIdState,
  'success' | 'danger' | 'secondary' | 'attention'
> = {
  valid: 'success',
  invalid: 'danger',
  'not-set': 'secondary',
  unreadable: 'attention',
};

const GROUP_ICON: Record<ServiceGroupId, typeof LawIcon> = {
  company: OrganizationIcon,
  tax: FileIcon,
  data: DatabaseIcon,
  transport: PulseIcon,
  state: MailIcon,
};

/** Rows that come in one after another, unless the reader asked for less motion. */
const ENTER = {
  '@keyframes belgianEnter': {
    from: { opacity: 0, transform: 'translateY(4px)' },
    to: { opacity: 1, transform: 'none' },
  },
  animation: 'belgianEnter 260ms cubic-bezier(0.2, 0.7, 0.2, 1) both',
  '@media (prefers-reduced-motion: reduce)': { animation: 'none' },
} as const;

// ---- The pieces -------------------------------------------------------------

/** The tricolour, vertical as the flag stands: a ribbon or a small mark. */
export function FlagMark({
  width = 12,
  height = 9,
}: {
  width?: number;
  height?: number;
}): JSX.Element {
  return (
    <Box
      as="span"
      aria-hidden="true"
      data-belgian-flag=""
      sx={{
        display: 'inline-flex',
        flexShrink: 0,
        width,
        height,
        borderRadius: 1,
        overflow: 'hidden',
        boxShadow: '0 0 0 1px var(--borderColor-default, rgba(0,0,0,0.15))',
      }}
    >
      {BELGIAN_FLAG.map(color => (
        <Box as="span" key={color} sx={{ flex: 1, bg: color }} />
      ))}
    </Box>
  );
}

/** The enterprise number as the register prints it. */
export function EnterpriseNumber({
  formatted,
  muted = false,
}: {
  formatted: string;
  muted?: boolean;
}): JSX.Element {
  return (
    <Box
      as="span"
      data-enterprise-number=""
      sx={{
        fontFamily: 'mono',
        fontVariantNumeric: 'tabular-nums',
        fontSize: 1,
        letterSpacing: '0.04em',
        px: 2,
        py: '1px',
        borderRadius: 2,
        bg: 'canvas.inset',
        border: '1px solid',
        borderColor: 'border.muted',
        color: muted ? 'fg.muted' : 'fg.default',
        whiteSpace: 'nowrap',
      }}
    >
      {formatted}
    </Box>
  );
}

/** The frame of every card: the ribbon down the edge, the small-caps line, the title. */
export function OfficialCard({
  title,
  subtitle,
  children,
  maxWidth = 640,
  data,
}: {
  title: string;
  subtitle?: string;
  children?: ReactNode;
  maxWidth?: number;
  data: string;
}): JSX.Element {
  const headingId = useId();
  return (
    <Card
      as="section"
      border
      shadow="none"
      variant="default"
      aria-labelledby={headingId}
      data-belgian-card={data}
      my={2}
      width="100%"
      maxWidth={maxWidth}
      sx={{ flexDirection: 'row', overflow: 'hidden', p: 0 }}
    >
      <Box
        aria-hidden="true"
        sx={{
          width: 6,
          flexShrink: 0,
          display: 'flex',
          flexDirection: 'column',
        }}
      >
        {BELGIAN_FLAG.map(color => (
          <Box key={color} sx={{ flex: 1, bg: color }} />
        ))}
      </Box>
      <Box sx={{ flex: 1, minWidth: 0, p: 3 }}>
        <Text
          as="p"
          sx={{
            m: 0,
            mb: 1,
            fontSize: 0,
            fontWeight: 'semibold',
            letterSpacing: '0.12em',
            textTransform: 'uppercase',
            color: 'fg.muted',
          }}
        >
          {BELGIAN_WORDS.eyebrow}
        </Text>
        <Heading
          as="h4"
          id={headingId}
          sx={{ fontSize: 3, lineHeight: 1.25, m: 0 }}
        >
          {title}
        </Heading>
        {subtitle ? (
          <Text as="p" sx={{ mt: 1, mb: 0, color: 'fg.muted', fontSize: 1 }}>
            {subtitle}
          </Text>
        ) : null}
        <Box mt={3}>{children}</Box>
      </Box>
    </Card>
  );
}

const external = { target: '_blank', rel: 'noreferrer noopener' } as const;

/** What a row offers for a number that is not valid: add or fix it, or who can. */
function FixLink({
  organization,
}: {
  organization: BelgianOrganization;
}): JSX.Element | null {
  const { state } = organization.business_id;
  if (state === 'valid' || state === 'unreadable') {
    return null;
  }
  if (organization.role !== 'owner') {
    return (
      <Text sx={{ fontSize: 0, color: 'fg.muted' }}>
        {BELGIAN_WORDS.askOwner}
      </Text>
    );
  }
  return (
    <Link
      href={organization.settings_url}
      {...external}
      sx={{ fontSize: 0 }}
      aria-label={`${state === 'invalid' ? BELGIAN_WORDS.fix : BELGIAN_WORDS.add}: ${organization.name || organization.handle}`}
    >
      {state === 'invalid' ? BELGIAN_WORDS.fix : BELGIAN_WORDS.add}
    </Link>
  );
}

/** One organization: its name, handle, number and state. */
function OrganizationLine({
  organization,
  recommended,
}: {
  organization: BelgianOrganization;
  recommended: boolean;
}): JSX.Element {
  const { business_id: id } = organization;
  return (
    <Box sx={{ flex: 1, minWidth: 0 }}>
      <Box
        sx={{ display: 'flex', alignItems: 'center', gap: 2, flexWrap: 'wrap' }}
      >
        <Text sx={{ fontWeight: 'semibold', fontSize: 2 }}>
          {organization.name || organization.handle}
        </Text>
        {recommended ? (
          <Label variant="accent" data-recommended="">
            {BELGIAN_WORDS.recommended}
          </Label>
        ) : null}
      </Box>
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          gap: 2,
          flexWrap: 'wrap',
          mt: 1,
        }}
      >
        <Text sx={{ fontSize: 0, color: 'fg.muted' }}>
          @{organization.handle}
          {organization.role === 'owner' ? ' · owner' : ''}
        </Text>
        {id.formatted ? (
          <EnterpriseNumber
            formatted={id.formatted}
            muted={id.state !== 'valid'}
          />
        ) : null}
        <Label
          variant={STATE_VARIANT[id.state]}
          data-business-id-state={id.state}
          title={`Enterprise number ${BUSINESS_ID_WORDS[id.state]}`}
        >
          {BELGIAN_WORDS.states[id.state]}
        </Label>
        {id.state === 'valid' ? (
          <Link
            href={cbeRecordUrl(id.number)}
            {...external}
            sx={{ fontSize: 0 }}
          >
            {BELGIAN_WORDS.cbe}
          </Link>
        ) : (
          <FixLink organization={organization} />
        )}
      </Box>
    </Box>
  );
}

// ---- The organizations ------------------------------------------------------

/** No organization to choose: signed out, none at all, or none valid. */
function NothingToChoose({
  answer,
}: {
  answer: OrganizationsAnswer;
}): JSX.Element {
  const none = answer.organizations.length === 0;
  const title = !answer.signed_in
    ? BELGIAN_WORDS.signedOutTitle
    : none
      ? BELGIAN_WORDS.noOrganizationsTitle
      : BELGIAN_WORDS.noneValidTitle;
  const text = !answer.signed_in
    ? BELGIAN_WORDS.signedOut
    : none
      ? BELGIAN_WORDS.noOrganizations
      : BELGIAN_WORDS.noneValid;
  return (
    <Card
      variant="attention"
      border
      shadow="none"
      p={3}
      role="note"
      data-nothing-to-choose={
        !answer.signed_in ? 'signed-out' : none ? 'none' : 'none-valid'
      }
    >
      <Text as="p" sx={{ m: 0, fontWeight: 'semibold' }}>
        {title}
      </Text>
      <Text as="p" sx={{ mt: 1, mb: 0, fontSize: 1 }}>
        {text}
      </Text>
      <Box
        sx={{
          display: 'flex',
          gap: 3,
          alignItems: 'center',
          mt: 3,
          flexWrap: 'wrap',
        }}
      >
        {answer.signed_in ? (
          <Button
            as="a"
            href={none ? NEW_ORGANIZATION_URL : answer.fix_url}
            {...external}
            variant="primary"
            trailingVisual={ArrowRightIcon}
          >
            {none ? BELGIAN_WORDS.createOrganization : BELGIAN_WORDS.addNumber}
          </Button>
        ) : null}
        <Link href={answer.docs_url || CONNECT_YOUR_COMPANY_URL} {...external}>
          {BELGIAN_WORDS.howItWorks}
        </Link>
      </Box>
    </Card>
  );
}

/** The organizations, read only (`listOrganizations`). */
function OrganizationList({
  answer,
}: {
  answer: OrganizationsAnswer;
}): JSX.Element {
  return (
    <Box
      as="ul"
      sx={{ listStyle: 'none', p: 0, m: 0, display: 'grid', gap: 2 }}
    >
      {answer.organizations.map((organization, index) => (
        <Card
          as="li"
          key={organization.uid}
          border
          shadow="none"
          variant="subtle"
          p={2}
          sx={{ ...ENTER, animationDelay: `${index * 40}ms` }}
        >
          <OrganizationLine
            organization={organization}
            recommended={organization.uid === answer.recommended}
          />
        </Card>
      ))}
    </Box>
  );
}

/** The company chosen, as the picker and the chip say it. */
export function chosenOf(organization: BelgianOrganization): ChosenCompany {
  return {
    uid: organization.uid,
    handle: organization.handle,
    name: organization.name || organization.handle,
    enterprise_number: organization.business_id.number,
    formatted: organization.business_id.formatted,
    vat_number: organization.business_id.vat_number,
  };
}

/** The picker (`pickOrganization`): a radio group, the valid number proposed, one action. */
function OrganizationPicker({
  answer,
  send,
  store,
}: {
  answer: OrganizationsAnswer;
  send: ToolCardSend | undefined;
  store: ChosenCompanyStore;
}): JSX.Element {
  const name = useId();
  const [selected, setSelected] = useState(answer.recommended ?? '');
  const [chosen, setChosen] = useState<ChosenCompany | null>(null);
  const organization = answer.organizations.find(each => each.uid === selected);
  const act = () => {
    if (!organization || organization.business_id.state !== 'valid') {
      return;
    }
    const company = chosenOf(organization);
    if (
      submitCard(send, {
        title: BELGIAN_WORDS.submission,
        values: {
          organization_uid: company.uid,
          handle: company.handle,
          name: company.name,
          enterprise_number: company.enterprise_number,
          formatted: company.formatted,
          vat_number: company.vat_number,
        },
      })
    ) {
      store.choose(company);
      setChosen(company);
    }
  };
  return (
    <Box as="fieldset" sx={{ border: 0, p: 0, m: 0, minWidth: 0 }}>
      <Box
        as="legend"
        sx={{
          position: 'absolute',
          width: 1,
          height: 1,
          overflow: 'hidden',
          clip: 'rect(0 0 0 0)',
          whiteSpace: 'nowrap',
        }}
      >
        {BELGIAN_WORDS.legend}
      </Box>
      <Box sx={{ display: 'grid', gap: 2 }}>
        {answer.organizations.map((each, index) => {
          const valid = each.business_id.state === 'valid';
          const isSelected = each.uid === selected;
          return (
            <Card
              key={each.uid}
              as="label"
              border
              shadow="none"
              interactive={valid && !chosen}
              selected={isSelected}
              disabled={!valid || Boolean(chosen)}
              p={2}
              data-organization={each.uid}
              sx={{
                ...ENTER,
                animationDelay: `${index * 40}ms`,
                flexDirection: 'row',
                alignItems: 'flex-start',
                gap: 2,
                cursor: valid && !chosen ? 'pointer' : 'default',
              }}
            >
              <Box
                as="input"
                type="radio"
                name={name}
                value={each.uid}
                checked={isSelected}
                disabled={!valid || Boolean(chosen)}
                onChange={() => setSelected(each.uid)}
                sx={{ mt: '5px', accentColor: 'var(--fgColor-accent)' }}
              />
              <OrganizationLine
                organization={each}
                recommended={each.uid === answer.recommended}
              />
            </Card>
          );
        })}
      </Box>
      <Box
        role="status"
        aria-live="polite"
        sx={{
          mt: 3,
          display: 'flex',
          alignItems: 'center',
          gap: 3,
          flexWrap: 'wrap',
        }}
      >
        {chosen ? (
          <Box
            sx={{ display: 'flex', alignItems: 'center', gap: 2 }}
            data-chosen=""
          >
            <Box as="span" sx={{ color: 'success.fg', display: 'inline-flex' }}>
              <CheckCircleFillIcon size={16} />
            </Box>
            <Box>
              <Text as="p" sx={{ m: 0, fontWeight: 'semibold' }}>
                {BELGIAN_WORDS.chosen(chosen.name, chosen.formatted)}
              </Text>
              <Text as="p" sx={{ m: 0, fontSize: 0, color: 'fg.muted' }}>
                {BELGIAN_WORDS.chosenNote}
              </Text>
            </Box>
          </Box>
        ) : send ? (
          <Button
            variant="primary"
            onClick={act}
            disabled={
              !organization || organization.business_id.state !== 'valid'
            }
            leadingVisual={() => <FlagMark />}
          >
            {organization && organization.business_id.state === 'valid'
              ? BELGIAN_WORDS.act(organization.name || organization.handle)
              : BELGIAN_WORDS.chooseOne}
          </Button>
        ) : (
          <Text sx={{ fontSize: 1, color: 'fg.muted' }}>
            {BELGIAN_WORDS.noSend}
          </Text>
        )}
      </Box>
    </Box>
  );
}

/** The organizations as `listOrganizations` or `pickOrganization` answered them. */
export function OrganizationsCard({
  answer,
  send,
  store = CHOSEN_COMPANY,
}: {
  answer: OrganizationsAnswer;
  send?: ToolCardSend;
  store?: ChosenCompanyStore;
}): JSX.Element {
  const picking = answer.action === 'pick';
  const nothing =
    !answer.signed_in ||
    answer.organizations.length === 0 ||
    (picking && answer.valid_count === 0);
  return (
    <OfficialCard
      data={picking ? 'picker' : 'organizations'}
      title={picking ? BELGIAN_WORDS.pickTitle : BELGIAN_WORDS.listTitle}
      subtitle={
        picking ? BELGIAN_WORDS.pickSubtitle : BELGIAN_WORDS.listSubtitle
      }
    >
      {nothing ? (
        <>
          <NothingToChoose answer={answer} />
          {answer.organizations.length > 0 ? (
            <Box mt={3}>
              <OrganizationList answer={answer} />
            </Box>
          ) : null}
        </>
      ) : picking ? (
        <OrganizationPicker answer={answer} send={send} store={store} />
      ) : (
        <OrganizationList answer={answer} />
      )}
    </OfficialCard>
  );
}

// ---- The services -----------------------------------------------------------

function NeedLabel({
  service,
  company,
}: {
  service: BelgianService;
  company: ChosenCompany | null;
}): JSX.Element {
  if (service.status === 'coming') {
    return <Label variant="done">{BELGIAN_WORDS.coming}</Label>;
  }
  if (service.needs === 'none') {
    return <Label variant="secondary">{BELGIAN_WORDS.needsNone}</Label>;
  }
  return company ? (
    <Label variant="success">{BELGIAN_WORDS.ready}</Label>
  ) : (
    <Label variant="attention">{BELGIAN_WORDS.needsId}</Label>
  );
}

/** The services by task (`showBelgianServices`). */
export function ServicesCard({
  groups,
  send,
  store = CHOSEN_COMPANY,
}: {
  groups: readonly BelgianServiceGroup[];
  send?: ToolCardSend;
  store?: ChosenCompanyStore;
}): JSX.Element {
  const company = useSyncExternalStore(store.subscribe, store.get, store.get);
  return (
    <OfficialCard
      data="services"
      title={BELGIAN_WORDS.servicesTitle}
      subtitle={BELGIAN_WORDS.servicesSubtitle}
      maxWidth={760}
    >
      <Card
        variant={company ? 'success' : 'inset'}
        border
        shadow="none"
        p={2}
        mb={3}
        data-company-status={company ? 'chosen' : 'none'}
        sx={{
          flexDirection: 'row',
          alignItems: 'center',
          gap: 2,
          flexWrap: 'wrap',
        }}
      >
        <FlagMark width={16} height={12} />
        {company ? (
          <>
            <Text sx={{ fontWeight: 'semibold' }}>{company.name}</Text>
            <EnterpriseNumber formatted={company.formatted} />
          </>
        ) : (
          <>
            <Text sx={{ color: 'fg.muted', flex: 1 }}>
              {BELGIAN_WORDS.noCompany}
            </Text>
            {send ? (
              <Button
                size="small"
                onClick={() => send(BELGIAN_WORDS.chooseAsk)}
              >
                {BELGIAN_WORDS.choose}
              </Button>
            ) : null}
          </>
        )}
      </Card>
      <Box
        sx={{
          display: 'grid',
          gap: 3,
          gridTemplateColumns:
            'repeat(auto-fill, minmax(min(100%, 300px), 1fr))',
        }}
      >
        {groups.map((group, groupIndex) => {
          const Icon = GROUP_ICON[group.id];
          return (
            <Box
              as="section"
              key={group.id}
              aria-label={group.title}
              data-service-group={group.id}
              sx={{
                ...ENTER,
                animationDelay: `${groupIndex * 60}ms`,
                minWidth: 0,
              }}
            >
              <Heading
                as="h5"
                sx={{
                  fontSize: 1,
                  display: 'flex',
                  alignItems: 'center',
                  gap: 2,
                  m: 0,
                  mb: 2,
                  pb: 1,
                  borderBottom: '1px solid',
                  borderColor: 'border.muted',
                }}
              >
                <Box
                  as="span"
                  sx={{ color: 'fg.muted', display: 'inline-flex' }}
                >
                  <Icon size={16} />
                </Box>
                {group.title}
              </Heading>
              <Box
                as="ul"
                sx={{ listStyle: 'none', p: 0, m: 0, display: 'grid', gap: 2 }}
              >
                {group.services.map(service => (
                  <Box
                    as="li"
                    key={service.id}
                    data-service={service.id}
                    sx={{
                      display: 'flex',
                      gap: 2,
                      alignItems: 'flex-start',
                      opacity: service.status === 'coming' ? 0.75 : 1,
                    }}
                  >
                    <Box sx={{ flex: 1, minWidth: 0 }}>
                      <Text
                        as="p"
                        sx={{ m: 0, fontWeight: 'semibold', fontSize: 1 }}
                      >
                        {service.title}
                      </Text>
                      <Text
                        as="p"
                        sx={{ m: 0, fontSize: 0, color: 'fg.muted' }}
                      >
                        {service.line}
                      </Text>
                      <Box
                        sx={{
                          mt: 1,
                          display: 'flex',
                          gap: 1,
                          flexWrap: 'wrap',
                        }}
                      >
                        <NeedLabel service={service} company={company} />
                        {service.tools.length > 0 ? (
                          <Text
                            sx={{
                              fontFamily: 'mono',
                              fontSize: '11px',
                              color: 'fg.subtle',
                            }}
                            title={service.tools.join(', ')}
                          >
                            {service.tools[0]}
                            {service.tools.length > 1
                              ? ` +${service.tools.length - 1}`
                              : ''}
                          </Text>
                        ) : null}
                      </Box>
                    </Box>
                    {send && service.prompt && service.status === 'ready' ? (
                      <Button
                        size="small"
                        variant="invisible"
                        aria-label={BELGIAN_WORDS.tryLabel(service.title)}
                        onClick={() => send(service.prompt as string)}
                        disabled={service.needs === 'business-id' && !company}
                      >
                        {BELGIAN_WORDS.try}
                      </Button>
                    ) : null}
                  </Box>
                ))}
              </Box>
            </Box>
          );
        })}
      </Box>
      <Text as="p" sx={{ mt: 3, mb: 0, fontSize: 0, color: 'fg.muted' }}>
        <Link href={CONNECT_YOUR_COMPANY_URL} {...external}>
          {BELGIAN_WORDS.howItWorks}
        </Link>
        {' — '}the services that act for your company need its enterprise number
        and the mandates its owner signs.
      </Text>
    </OfficialCard>
  );
}

// ---- The title bar ----------------------------------------------------------

/** The company chosen, in the chat's title bar; nothing until one is. */
export function CompanyChip({
  store = CHOSEN_COMPANY,
  generation,
}: {
  store?: ChosenCompanyStore;
  /** The conversation's generation: a new one clears the company. */
  generation?: number;
}): JSX.Element | null {
  const company = useSyncExternalStore(store.subscribe, store.get, store.get);
  // Cleared when the conversation starts over, not when the chip mounts.
  const seen = useRef(generation);
  useEffect(() => {
    if (generation !== seen.current) {
      seen.current = generation;
      store.clear();
    }
  }, [store, generation]);
  if (!company) {
    return null;
  }
  return (
    <Box
      as="span"
      role="status"
      aria-label={BELGIAN_WORDS.chip(company.name, company.formatted)}
      title={BELGIAN_WORDS.chip(company.name, company.formatted)}
      data-belgian-company={company.uid}
      sx={{
        display: 'inline-flex',
        alignItems: 'center',
        gap: 2,
        px: 2,
        py: '2px',
        borderRadius: 'full',
        border: '1px solid',
        borderColor: 'border.default',
        bg: 'canvas.subtle',
        fontSize: 0,
        maxWidth: 280,
      }}
    >
      <FlagMark />
      <Text
        sx={{
          fontWeight: 'semibold',
          overflow: 'hidden',
          textOverflow: 'ellipsis',
          whiteSpace: 'nowrap',
        }}
      >
        {company.name}
      </Text>
      <Text
        sx={{
          fontFamily: 'mono',
          fontVariantNumeric: 'tabular-nums',
          color: 'fg.muted',
        }}
      >
        {company.formatted}
      </Text>
    </Box>
  );
}
