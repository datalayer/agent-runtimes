/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The Belgian Federal Assistant's frontend tools and cards: the person's
 * organizations read from IAM with their enterprise number checked, the one
 * with a valid number proposed, the choice sent back as the person's turn,
 * where to add a number when none holds, and the services by task.
 */

// @vitest-environment jsdom
import * as React from 'react';
import { act, cleanup, fireEvent, render } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { coreStore, iamStore } from '@datalayer/core/lib/state';
import type { ToolCallRenderContext } from '../../types/chat';
import { ToolCardSendContext } from '../toolCards/kit';
import { parseFormSubmission } from '../../chat/messages/formSubmission';
import { frontendToolName } from '../../tools/frontendToolNames';
import {
  BELGIAN_FEDERAL_TOOL_NAMES,
  BelgianFederalCard,
  ChosenCompanyStore,
  CompanyChip,
  OrganizationsCard,
  ServicesCard,
  belgianFederalTools,
  belgianToolOf,
  businessIdSettingsUrl,
  enterpriseDigits,
  enterpriseNumberOk,
  formatEnterpriseNumber,
  readBusinessId,
  readOrganizations,
  servicesShown,
  type OrganizationsAnswer,
} from '../plugins/belgian-federal';

const originalConfiguration = coreStore.getState().configuration;

const response = (body: unknown, ok = true, status = ok ? 200 : 403) =>
  ({ ok, status, json: async () => body }) as Response;

const ME = 'user-1';

/** IAM: three organizations, one valid number, one failing its check, one unset; the fourth unreadable. */
function stubIam() {
  const fetcher = vi.fn(async (url: string) => {
    if (url.endsWith('/api/iam/v1/organizations')) {
      return response({
        success: true,
        organizations: [
          {
            uid: 'org-empty',
            handle_s: 'atelier',
            name_t: 'Atelier',
            members: [{ user_uid: ME, roles_ss: ['organization_owner'] }],
          },
          {
            uid: 'org-valid',
            handle_s: 'acme',
            name_t: 'Acme SA',
            members: [{ user_uid: ME, roles_ss: ['organization_member'] }],
          },
          {
            uid: 'org-wrong',
            handle_s: 'typo',
            name_t: 'Typo BV',
            members: [{ user_uid: ME, roles_ss: ['organization_owner'] }],
          },
          {
            uid: 'org-locked',
            handle_s: 'locked',
            name_t: 'Locked',
            members: [],
          },
        ],
      });
    }
    if (url.includes('/organizations/org-valid/business-id')) {
      return response({
        business_id: {
          country: 'BE',
          number: '0403170701',
          formatted: '0403.170.701',
        },
      });
    }
    if (url.includes('/organizations/org-wrong/business-id')) {
      return response({
        business_id: { country: 'BE', number: '0403170702' },
      });
    }
    if (url.includes('/organizations/org-empty/business-id')) {
      return response({ business_id: null });
    }
    return response({ detail: 'no' }, false);
  });
  vi.stubGlobal('fetch', fetcher);
  return fetcher;
}

beforeEach(() => {
  coreStore.setState({
    configuration: { ...originalConfiguration, iamUrl: 'https://iam.example/' },
  } as never);
  iamStore.setState({
    token: 'member-token',
    user: { id: ME, uid: ME, handle: 'eric' },
  } as never);
});

afterEach(() => {
  cleanup();
  coreStore.setState({ configuration: originalConfiguration } as never);
  iamStore.setState({ token: undefined } as never);
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('the enterprise number', () => {
  it('holds as IAM checks it: ten digits from 0 or 1, 97 minus the first eight modulo 97', () => {
    expect(enterpriseNumberOk('0403170701')).toBe(true);
    expect(enterpriseNumberOk('0403170702')).toBe(false);
    expect(enterpriseNumberOk('2403170701')).toBe(false);
    expect(enterpriseDigits('BE 0403.170.701')).toBe('0403170701');
    expect(enterpriseDigits('403.170.701')).toBe('0403170701');
    expect(enterpriseDigits('not a number')).toBe('');
    expect(formatEnterpriseNumber('0403170701')).toBe('0403.170.701');
  });

  it('reads IAM’s Business ID as valid, failing its check, or not set', () => {
    expect(readBusinessId({ country: 'BE', number: '0403170701' })).toEqual({
      state: 'valid',
      number: '0403170701',
      formatted: '0403.170.701',
      vat_number: 'BE0403170701',
      country: 'BE',
    });
    expect(readBusinessId({ country: 'BE', number: '0403170702' }).state).toBe(
      'invalid',
    );
    expect(readBusinessId(null).state).toBe('not-set');
  });
});

describe('the frontend tools', () => {
  it('are handed to the model as the frontend tool set names them', () => {
    expect(
      BELGIAN_FEDERAL_TOOL_NAMES.map(name => frontendToolName(name)),
    ).toEqual(['listOrganizations', 'pickOrganization', 'showBelgianServices']);
    expect(belgianToolOf('pickOrganization')).toBe('pick_organization');
    expect(belgianToolOf('belgian_list_organizations')).toBe(
      'list_organizations',
    );
    expect(belgianToolOf('show_notice')).toBeNull();
  });

  it('read the organizations from IAM with the person’s token, the valid number proposed first', async () => {
    const fetcher = stubIam();
    const pick = belgianFederalTools().find(
      tool => tool.name === 'pick_organization',
    );
    const answer = (await pick!.handler!({})) as OrganizationsAnswer;

    expect(fetcher).toHaveBeenCalledWith(
      'https://iam.example/api/iam/v1/organizations',
      expect.objectContaining({
        headers: expect.objectContaining({
          Authorization: 'Bearer member-token',
        }),
      }),
    );
    expect(answer.organizations.map(each => each.uid)).toEqual([
      'org-valid',
      'org-wrong',
      'org-empty',
      'org-locked',
    ]);
    expect(answer.organizations.map(each => each.business_id.state)).toEqual([
      'valid',
      'invalid',
      'not-set',
      'unreadable',
    ]);
    expect(answer.recommended).toBe('org-valid');
    expect(answer.valid_count).toBe(1);
    expect(answer.organizations[1].role).toBe('owner');
    expect(answer.fix_url).toBe(businessIdSettingsUrl('typo'));
    expect(answer.message).toContain('Acme SA (0403.170.701) proposed');
    expect(answer.message).toContain('Company chosen');
  });

  it('say where an owner adds a number when none holds', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string) =>
        url.endsWith('/organizations')
          ? response({
              organizations: [
                {
                  uid: 'org-empty',
                  handle_s: 'atelier',
                  name_t: 'Atelier',
                  members: [{ user_uid: ME, roles_ss: ['organization_owner'] }],
                },
              ],
            })
          : response({ business_id: null }),
      ),
    );
    const answer = await readOrganizations('pick');
    expect(answer.recommended).toBeNull();
    expect(answer.fix_url).toBe(
      'https://datalayer.ai/settings/organizations/atelier#business-id',
    );
    expect(answer.message).toContain(
      'none has a valid Belgian enterprise number',
    );
  });

  it('read nothing for a person who is not signed in, and say so', async () => {
    iamStore.setState({ token: undefined } as never);
    const fetcher = vi.fn();
    vi.stubGlobal('fetch', fetcher);
    const answer = await readOrganizations('list');
    expect(fetcher).not.toHaveBeenCalled();
    expect(answer.signed_in).toBe(false);
    expect(answer.message).toContain('not signed in');
  });

  it('show the services by task, one task when the agent names it', async () => {
    const store = new ChosenCompanyStore();
    const show = belgianFederalTools(store).find(
      tool => tool.name === 'show_belgian_services',
    );
    const all = (await show!.handler!({})) as Record<string, unknown>;
    expect(all.focus).toBeNull();
    expect(String(all.message)).toContain('No company is chosen yet');
    expect(String(all.message)).toContain('intervat_validate_return');
    const tax = (await show!.handler!({ focus: 'tax' })) as Record<
      string,
      unknown
    >;
    expect(tax.focus).toBe('tax');
    expect(servicesShown('tax')).toHaveLength(1);
  });
});

const contextOf = (
  toolName: string,
  status: ToolCallRenderContext['status'],
  result?: unknown,
  args: Record<string, unknown> = {},
): ToolCallRenderContext =>
  ({
    toolCallId: 'call-1',
    toolName,
    name: toolName,
    args,
    status,
    result,
    defaultUI: <span data-testid="row">the chat's row</span>,
  }) as ToolCallRenderContext;

describe('the cards', () => {
  it('draw the picker with the valid number proposed, and send the choice as the person’s turn', async () => {
    stubIam();
    const answer = await readOrganizations('pick');
    const store = new ChosenCompanyStore();
    const send = vi.fn(() => true);
    const view = render(
      <OrganizationsCard answer={answer} send={send} store={store} />,
    );

    const radios = view.getAllByRole('radio') as HTMLInputElement[];
    expect(radios).toHaveLength(4);
    expect(radios[0].checked).toBe(true);
    // Only a valid number can be chosen.
    expect(radios.slice(1).every(radio => radio.disabled)).toBe(true);
    expect(view.getByText('Proposed')).toBeTruthy();
    expect(view.getByText('0403.170.701')).toBeTruthy();
    expect(view.getByText('Fails the check')).toBeTruthy();
    expect(view.getByText('Not set')).toBeTruthy();
    // The owner of an organization without a number is shown where to add it.
    expect(
      view.getByRole('link', { name: 'Add it: Atelier' }).getAttribute('href'),
    ).toBe('https://datalayer.ai/settings/organizations/atelier#business-id');

    await act(async () => {
      fireEvent.click(view.getByRole('button', { name: /Act for Acme SA/ }));
    });
    const sent = parseFormSubmission(String(send.mock.calls[0]?.[0]));
    expect(sent).toEqual({
      title: 'Company chosen',
      values: {
        organization_uid: 'org-valid',
        handle: 'acme',
        name: 'Acme SA',
        enterprise_number: '0403170701',
        formatted: '0403.170.701',
        vat_number: 'BE0403170701',
      },
    });
    expect(store.get()?.uid).toBe('org-valid');
    expect(view.getByText('Acting for Acme SA · 0403.170.701')).toBeTruthy();
    expect(view.queryByRole('button', { name: /Act for/ })).toBeNull();
  });

  it('show how to add the number when none holds, with the list below', () => {
    const answer: OrganizationsAnswer = {
      action: 'pick',
      signed_in: true,
      organizations: [
        {
          uid: 'org-empty',
          handle: 'atelier',
          name: 'Atelier',
          role: 'owner',
          settings_url: businessIdSettingsUrl('atelier'),
          business_id: readBusinessId(null),
        },
      ],
      recommended: null,
      valid_count: 0,
      message: '',
      docs_url: 'https://datalayer.ai/docs/mcp/connect-your-company',
      fix_url: businessIdSettingsUrl('atelier'),
    };
    const view = render(<OrganizationsCard answer={answer} send={vi.fn()} />);
    expect(view.getByText('No enterprise number yet')).toBeTruthy();
    expect(
      view
        .getByRole('link', { name: /Add your enterprise number/ })
        .getAttribute('href'),
    ).toBe('https://datalayer.ai/settings/organizations/atelier#business-id');
    expect(view.queryAllByRole('radio')).toHaveLength(0);
  });

  it('keep the chat’s row for a failed call, a skeleton while it runs', () => {
    const failed = render(
      <BelgianFederalCard context={contextOf('pickOrganization', 'error')} />,
    );
    expect(failed.getByTestId('row')).toBeTruthy();
    cleanup();
    const running = render(
      <BelgianFederalCard
        context={contextOf('pickOrganization', 'executing')}
      />,
    );
    expect(running.container.querySelector('[aria-busy="true"]')).toBeTruthy();
  });

  it('draw the services with Try, the company’s services ready once it is chosen', () => {
    const store = new ChosenCompanyStore();
    const send = vi.fn(() => true);
    const view = render(
      <ToolCardSendContext.Provider value={send}>
        <ServicesCard
          groups={servicesShown(undefined)}
          send={send}
          store={store}
        />
      </ToolCardSendContext.Provider>,
    );
    expect(view.getByText('No company chosen')).toBeTruthy();
    expect(
      view.getAllByText('Needs your enterprise number').length,
    ).toBeGreaterThan(0);
    const own = view.getByRole('button', {
      name: 'Try: Your company’s record',
    }) as HTMLButtonElement;
    expect(own.disabled).toBe(true);
    fireEvent.click(
      view.getByRole('button', { name: 'Try: Check a VAT number' }),
    );
    expect(send).toHaveBeenCalledWith(expect.stringContaining('BE0403170701'));

    act(() =>
      store.choose({
        uid: 'org-valid',
        handle: 'acme',
        name: 'Acme SA',
        enterprise_number: '0403170701',
        formatted: '0403.170.701',
        vat_number: 'BE0403170701',
      }),
    );
    expect(view.getByText('Acme SA')).toBeTruthy();
    expect(view.getAllByText('Ready for your company').length).toBeGreaterThan(
      0,
    );
    expect(
      (
        view.getByRole('button', {
          name: 'Try: Your company’s record',
        }) as HTMLButtonElement
      ).disabled,
    ).toBe(false);
    // What is coming offers no Try.
    expect(
      view.queryByRole('button', { name: /Try: File a VAT return/ }),
    ).toBeNull();
  });

  it('show the company chosen in the title bar, and clear it when the conversation starts over', () => {
    const store = new ChosenCompanyStore();
    const view = render(<CompanyChip store={store} generation={0} />);
    expect(view.container.textContent).toBe('');
    act(() =>
      store.choose({
        uid: 'org-valid',
        handle: 'acme',
        name: 'Acme SA',
        enterprise_number: '0403170701',
        formatted: '0403.170.701',
        vat_number: 'BE0403170701',
      }),
    );
    expect(
      view.getByRole('status', {
        name: 'Acting for Acme SA, enterprise number 0403.170.701',
      }),
    ).toBeTruthy();
    view.rerender(<CompanyChip store={store} generation={1} />);
    expect(store.get()).toBeNull();
  });
});
