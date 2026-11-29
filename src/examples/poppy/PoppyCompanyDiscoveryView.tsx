/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

import React, { useState } from 'react';
import { Box } from '@datalayer/primer-addons';
import { Button, Text, TextInput } from '@primer/react';
import {
  parseDiscoveryDocument,
  parseOAuthServerMetadata,
  type DiscoveredCompany,
} from '@datalayer/personal-agent-protocol';
import {
  PoppyPersonalAgentCapability,
  type PoppyCompanySummary,
} from '../../poppy';
import { PoppyExamplePage, PoppyResult } from './PoppyExamplePage';

const SAMPLE_DOMAIN = 'shop.example';

const sampleCompany = (domain: string): DiscoveredCompany => ({
  discoveryUrl: `https://${domain}/.well-known/poppy.json`,
  document: parseDiscoveryDocument({
    protocol_version: '1.0',
    organization: { name: 'Example Shop', domain },
    auth: {
      issuer: `https://auth.${domain}`,
      // The company's own scopes, each with what it allows and its hints (§4.4).
      scopes: {
        'orders:read': 'Read your orders',
        'orders:write': 'Exchange an order you approved',
      },
      scope_hints: {
        'orders:read': { changes: 'none', personal_data: true },
        'orders:write': { changes: 'reversible', personal_data: true },
      },
    },
    agent: {
      protocols: [
        {
          type: 'a2a',
          endpoint: `https://${domain}/agent`,
          // What its agent can help with (1.0 §3.1, required).
          description: 'Orders, exchanges and the catalogue',
        },
      ],
    },
    apis: [
      {
        type: 'openapi',
        url: `https://${domain}/openapi.json`,
        description: 'Read the catalogue',
      },
    ],
    // Draft 1.0 §3.3: an entry per version it supports; a Session declares the one it implements.
    extensions: { operations: [{ version: '1' }, { version: '2' }] },
  }),
  // Direct and Device are what the issuer's grants say (draft 1.0 §3.2).
  oauthMetadata: parseOAuthServerMetadata({
    issuer: `https://auth.${domain}`,
    token_endpoint: `https://auth.${domain}/token`,
    revocation_endpoint: `https://auth.${domain}/revoke`,
    authorization_endpoint: `https://auth.${domain}/authorize`,
    device_authorization_endpoint: `https://auth.${domain}/device`,
    grant_types_supported: [
      'urn:ietf:params:oauth:grant-type:jwt-bearer',
      'refresh_token',
      'authorization_code',
      'urn:ietf:params:oauth:grant-type:device_code',
    ],
    protected_resources: [`https://${domain}`],
    scopes_supported: ['orders:read', 'orders:write'],
  }),
});

/** Verify a company fixture through the same safe capability used by agents. */
const PoppyCompanyDiscoveryView: React.FC = () => {
  const [domain, setDomain] = useState(SAMPLE_DOMAIN);
  const [summary, setSummary] = useState<PoppyCompanySummary | null>(null);
  const [error, setError] = useState<string | null>(null);

  const inspect = async () => {
    setError(null);
    try {
      const normalized = domain.trim().toLowerCase();
      const capability = new PoppyPersonalAgentCapability({
        discover: async requested => {
          if (requested !== normalized) {
            throw new Error('The requested domain changed during discovery.');
          }
          return sampleCompany(normalized);
        },
      });
      setSummary(await capability.discoverCompany(normalized));
    } catch (cause) {
      setSummary(null);
      setError(cause instanceof Error ? cause.message : String(cause));
    }
  };

  return (
    <PoppyExamplePage
      eyebrow="PAP · Company discovery"
      title="Discover capabilities, not credentials"
      description="The PAP parser validates the discovery document and the issuer's metadata (draft 1.0); Agent Runtimes then projects them into a model-safe summary: the sign-ins the issuer's grants offer, the company's own scopes with their hints, and the domains its issuer protects. Change the sample domain to see issuer and discovery binding move together."
    >
      <Box
        display="flex"
        flexDirection="column"
        gap={3}
        p={3}
        border="1px solid"
        borderColor="border.default"
        borderRadius={2}
        bg="canvas.default"
      >
        <Text as="label" sx={{ fontWeight: 600 }}>
          Company DNS domain
        </Text>
        <Box display="flex" gap={2}>
          <TextInput
            block
            value={domain}
            aria-label="Company DNS domain"
            onChange={event => setDomain(event.target.value)}
          />
          <Button variant="primary" onClick={() => void inspect()}>
            Validate sample
          </Button>
        </Box>
        <Text sx={{ color: 'fg.muted', fontSize: 1 }}>
          The sample uses an injected Reactor-compatible transport. Production
          replaces it with DNS-pinned HTTPS discovery.
        </Text>
        {error ? <Text sx={{ color: 'danger.fg' }}>{error}</Text> : null}
      </Box>
      {summary ? (
        <PoppyResult title="Safe company summary" value={summary} />
      ) : null}
    </PoppyExamplePage>
  );
};

export default PoppyCompanyDiscoveryView;
