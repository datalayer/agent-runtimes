/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The person's organizations and their Business ID — the Belgian enterprise
 * number (KBO/BCE) of the company each one is — read from IAM with the
 * page's own session, for the Belgian Federal Assistant's frontend tools.
 *
 * IAM lists the organizations (`GET /api/iam/v1/organizations`) and answers
 * each one's Business ID to its members
 * (`GET /api/iam/v1/organizations/{uid}/business-id`). The number is checked
 * again here as IAM checks it — ten digits starting with 0 or 1, the last two
 * 97 minus the first eight modulo 97 — so a number that does not hold is said
 * as such rather than proposed. The organization with a valid number is
 * proposed first, an owner's before a member's.
 *
 * Pure but for `readOrganizations`, which fetches: what the tools answer the
 * model (`message`) is written here, beside what the cards draw.
 *
 * @module agents/plugins/belgian-federal/organizations
 */

import { coreStore, iamStore } from '@datalayer/core/lib/state';

/** Where an owner sets the organizations' Business ID (the MCP server links the same). */
export const ORGANIZATION_SETTINGS_URL =
  'https://datalayer.ai/settings/organizations';

/** Where an organization is created. */
export const NEW_ORGANIZATION_URL = `${ORGANIZATION_SETTINGS_URL}/new`;

/** The page that explains the whole flow. */
export const CONNECT_YOUR_COMPANY_URL =
  'https://datalayer.ai/docs/mcp/connect-your-company';

/** The CBE's public page for one enterprise number. */
export const cbeRecordUrl = (digits: string): string =>
  `https://kbopub.economie.fgov.be/kbopub/toonondernemingps.html?ondernemingsnummer=${digits}`;

/** An organization's settings, at its Business ID card. */
export const businessIdSettingsUrl = (handle: string): string =>
  handle
    ? `${ORGANIZATION_SETTINGS_URL}/${encodeURIComponent(handle)}#business-id`
    : ORGANIZATION_SETTINGS_URL;

/** The role that may set an organization's Business ID. */
export const ORGANIZATION_OWNER_ROLE = 'organization_owner';

/** Where an organization's Business ID stands. */
export type BusinessIdState =
  /** A Belgian enterprise number that holds. */
  | 'valid'
  /** A number is kept but does not hold (another country's, or a checksum that fails). */
  | 'invalid'
  /** None is set. */
  | 'not-set'
  /** IAM did not answer it. */
  | 'unreadable';

export type OrganizationBusinessId = {
  state: BusinessIdState;
  /** The digits, `0403170701`; empty when none is set. */
  number: string;
  /** As written, `0403.170.701`. */
  formatted: string;
  /** The VAT number, `BE0403170701`, for a valid Belgian number. */
  vat_number: string;
  country: string;
};

export type BelgianOrganization = {
  uid: string;
  handle: string;
  name: string;
  /** The person's role in it: an owner sets its Business ID. */
  role: 'owner' | 'member';
  business_id: OrganizationBusinessId;
  /** Its settings, at the Business ID card. */
  settings_url: string;
};

/** What `listOrganizations` and `pickOrganization` answer. */
export type OrganizationsAnswer = {
  action: 'list' | 'pick';
  signed_in: boolean;
  organizations: BelgianOrganization[];
  /** The uid of the organization proposed: the first with a valid number. */
  recommended: string | null;
  valid_count: number;
  /** For the model: what the person is shown, and what to do next. */
  message: string;
  docs_url: string;
  /** Where to add a number when none holds: the first owned organization's card, or a new organization. */
  fix_url: string;
};

// ---- The enterprise number ------------------------------------------------

/** Ten digits starting with 0 or 1, the last two 97 minus the first eight modulo 97. */
export function enterpriseNumberOk(digits: string): boolean {
  if (!/^[01]\d{9}$/.test(digits)) {
    return false;
  }
  return 97 - (Number(digits.slice(0, 8)) % 97) === Number(digits.slice(8));
}

/**
 * The digits of a Belgian enterprise number however it is written —
 * `0403.170.701`, `BE 0403 170 701`, the older nine-digit `403.170.701` —
 * or empty for anything else.
 */
export function enterpriseDigits(value: unknown): string {
  if (typeof value !== 'string') {
    return '';
  }
  const text = value
    .trim()
    .toUpperCase()
    .replace(/^BE/, '')
    .replace(/[\s.\-/]/g, '');
  if (/^\d{9}$/.test(text)) {
    return `0${text}`;
  }
  return /^\d{10}$/.test(text) ? text : '';
}

/** `0403170701` as it is written: `0403.170.701`. */
export function formatEnterpriseNumber(digits: string): string {
  return /^\d{10}$/.test(digits)
    ? `${digits.slice(0, 4)}.${digits.slice(4, 7)}.${digits.slice(7)}`
    : digits;
}

/** IAM's `business_id` (or none), checked. */
export function readBusinessId(value: unknown): OrganizationBusinessId {
  const record =
    value && typeof value === 'object'
      ? (value as Record<string, unknown>)
      : null;
  const raw = typeof record?.number === 'string' ? record.number.trim() : '';
  if (!record || !raw) {
    return {
      state: 'not-set',
      number: '',
      formatted: '',
      vat_number: '',
      country: '',
    };
  }
  const country = String(record.country ?? 'BE').toUpperCase();
  const digits = country === 'BE' ? enterpriseDigits(raw) : '';
  const valid = digits !== '' && enterpriseNumberOk(digits);
  return {
    state: valid ? 'valid' : 'invalid',
    number: digits || raw,
    formatted: valid
      ? formatEnterpriseNumber(digits)
      : String(record.formatted ?? raw),
    vat_number: valid ? `BE${digits}` : '',
    country,
  };
}

const UNREADABLE: OrganizationBusinessId = {
  state: 'unreadable',
  number: '',
  formatted: '',
  vat_number: '',
  country: '',
};

// ---- Ranking and words ----------------------------------------------------

const STATE_ORDER: Record<BusinessIdState, number> = {
  valid: 0,
  invalid: 1,
  'not-set': 2,
  unreadable: 3,
};

/** Valid numbers first, an owner's before a member's, then by name. */
export function rankOrganizations(
  organizations: BelgianOrganization[],
): BelgianOrganization[] {
  return [...organizations].sort(
    (a, b) =>
      STATE_ORDER[a.business_id.state] - STATE_ORDER[b.business_id.state] ||
      (a.role === b.role ? 0 : a.role === 'owner' ? -1 : 1) ||
      a.name.localeCompare(b.name),
  );
}

export const BUSINESS_ID_WORDS: Record<BusinessIdState, string> = {
  valid: 'valid',
  invalid: 'fails the check',
  'not-set': 'not set',
  unreadable: 'could not be read',
};

const lineOf = (organization: BelgianOrganization): string =>
  `${organization.name || organization.handle} (@${organization.handle}, uid ${organization.uid}, ${organization.role}): ` +
  (organization.business_id.formatted
    ? `enterprise number ${organization.business_id.formatted}, ${BUSINESS_ID_WORDS[organization.business_id.state]}`
    : `enterprise number ${BUSINESS_ID_WORDS[organization.business_id.state]}`);

/** What the tools answer the model, from what the person is shown. */
export function organizationsMessage(
  action: 'list' | 'pick',
  answer: Pick<
    OrganizationsAnswer,
    'signed_in' | 'organizations' | 'recommended' | 'fix_url'
  >,
): string {
  if (!answer.signed_in) {
    return 'The person is not signed in to Datalayer, so their organizations cannot be read. They are shown how to sign in; go on with what needs no company (VAT number checks, addresses, statistics, open data, transport, tax file checks).';
  }
  const { organizations } = answer;
  if (organizations.length === 0) {
    return `The person belongs to no organization on Datalayer. They are shown how to create one for their company and add its enterprise number (${answer.fix_url}). Go on with what needs no company.`;
  }
  const lines = organizations.map(organization => `- ${lineOf(organization)}`);
  const recommended = organizations.find(
    organization => organization.uid === answer.recommended,
  );
  if (action === 'list') {
    return [
      `The person's organizations, shown to them (${organizations.length}):`,
      ...lines,
      recommended
        ? `Call pickOrganization when they want to choose the company you act for; ${recommended.name || recommended.handle} would be proposed.`
        : `None has a valid Belgian enterprise number: an owner adds it at ${answer.fix_url}.`,
    ].join('\n');
  }
  if (!recommended) {
    return [
      `The person is shown their ${organizations.length} organization(s); none has a valid Belgian enterprise number, so there is no company to choose:`,
      ...lines,
      `They are shown where an owner adds it (${answer.fix_url}). Say it in one line and go on with what needs no company.`,
    ].join('\n');
  }
  return [
    `The person is shown a picker of their ${organizations.length} organization(s), ${recommended.name || recommended.handle} (${recommended.business_id.formatted}) proposed:`,
    ...lines,
    'Wait for their choice: it comes as their next turn, titled "Company chosen", with the organization\'s uid, handle, name and enterprise number. Do not assume it before.',
  ].join('\n');
}

// ---- Reading IAM ------------------------------------------------------------

const words = (value: unknown): string =>
  typeof value === 'string' ? value.trim() : '';

/** The organizations IAM lists, as the tools name them (no Business ID yet). */
export function readOrganizationList(
  body: unknown,
  me: string,
): Omit<BelgianOrganization, 'business_id'>[] {
  const list =
    body && typeof body === 'object'
      ? (body as Record<string, unknown>).organizations
      : undefined;
  if (!Array.isArray(list)) {
    return [];
  }
  return list
    .filter(
      (item): item is Record<string, unknown> =>
        item !== null && typeof item === 'object',
    )
    .map(item => {
      const handle = words(item.handle_s ?? item.handle);
      const members = Array.isArray(item.members) ? item.members : [];
      const mine = members.find(
        (member: unknown) =>
          member !== null &&
          typeof member === 'object' &&
          words((member as Record<string, unknown>).uid) === me,
      ) as Record<string, unknown> | undefined;
      const roles: unknown[] = Array.isArray(mine?.roles_ss)
        ? (mine?.roles_ss as unknown[])
        : [];
      return {
        uid: words(item.uid),
        handle,
        name: words(item.name_t ?? item.name),
        role: roles.includes(ORGANIZATION_OWNER_ROLE)
          ? ('owner' as const)
          : ('member' as const),
        settings_url: businessIdSettingsUrl(handle),
      };
    })
    .filter(organization => organization.uid !== '');
}

/** The page's IAM, and the person's session; empty when not signed in. */
export function iamConnection(): { base: string; token: string; me: string } {
  const base = String(coreStore.getState().configuration?.iamUrl ?? '')
    .trim()
    .replace(/\/+$/, '');
  const state = iamStore.getState() as {
    token?: string;
    user?: { uid?: string; id?: string; handle?: string };
  };
  const token = String(state.token ?? '').trim();
  const me = String(state.user?.uid ?? state.user?.id ?? '').trim();
  return { base, token, me };
}

async function iamGet(
  base: string,
  token: string,
  path: string,
  signal?: AbortSignal,
): Promise<unknown> {
  const response = await fetch(`${base}/api/iam/v1${path}`, {
    method: 'GET',
    credentials: 'include',
    signal,
    headers: {
      Accept: 'application/json',
      Authorization: `Bearer ${token}`,
    },
  });
  if (!response.ok) {
    throw new Error(`IAM answered ${response.status} for ${path}.`);
  }
  return response.json();
}

/**
 * The person's organizations with their Business ID, ranked, and the one
 * proposed. Not signed in: none, and `signed_in: false`.
 */
export async function readOrganizations(
  action: 'list' | 'pick',
  signal?: AbortSignal,
): Promise<OrganizationsAnswer> {
  const { base, token, me } = iamConnection();
  const unsigned = (): OrganizationsAnswer => {
    const answer = {
      signed_in: false,
      organizations: [],
      recommended: null,
      fix_url: NEW_ORGANIZATION_URL,
    };
    return {
      action,
      ...answer,
      valid_count: 0,
      message: organizationsMessage(action, answer),
      docs_url: CONNECT_YOUR_COMPANY_URL,
    };
  };
  if (!token) {
    return unsigned();
  }
  if (!base) {
    throw new Error('This page does not know where Datalayer IAM is.');
  }
  const listed = readOrganizationList(
    await iamGet(base, token, '/organizations', signal),
    me,
  );
  const organizations = rankOrganizations(
    await Promise.all(
      listed.map(async organization => {
        try {
          const answer = await iamGet(
            base,
            token,
            `/organizations/${encodeURIComponent(organization.uid)}/business-id`,
            signal,
          );
          return {
            ...organization,
            business_id: readBusinessId(
              (answer as Record<string, unknown>)?.business_id,
            ),
          };
        } catch {
          return { ...organization, business_id: UNREADABLE };
        }
      }),
    ),
  );
  const valid = organizations.filter(
    organization => organization.business_id.state === 'valid',
  );
  const owned = organizations.find(
    organization => organization.role === 'owner',
  );
  const answer = {
    signed_in: true,
    organizations,
    recommended: valid[0]?.uid ?? null,
    fix_url:
      organizations.length === 0
        ? NEW_ORGANIZATION_URL
        : (owned ?? organizations[0]).settings_url,
  };
  return {
    action,
    ...answer,
    valid_count: valid.length,
    message: organizationsMessage(action, answer),
    docs_url: CONNECT_YOUR_COMPANY_URL,
  };
}

/** A tool's answer, read back by its card; null for anything else. */
export function readOrganizationsAnswer(
  value: unknown,
): OrganizationsAnswer | null {
  let data = value;
  if (typeof data === 'string') {
    try {
      data = JSON.parse(data);
    } catch {
      return null;
    }
  }
  if (!data || typeof data !== 'object') {
    return null;
  }
  const record = data as Record<string, unknown>;
  if (
    !Array.isArray(record.organizations) ||
    typeof record.signed_in !== 'boolean'
  ) {
    return null;
  }
  return record as unknown as OrganizationsAnswer;
}
