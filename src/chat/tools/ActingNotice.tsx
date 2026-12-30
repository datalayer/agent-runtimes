/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A turn that went without what its agent reaches in the person's name.
 *
 * A deployed agent reaches some servers in the name of whoever talks to it,
 * only once that person lets it, for 90 days. A turn of a signed-in person
 * who has not goes without them, and the runtime says so on its stream
 * (`acting.grant_required`, an AG-UI custom event): the deployment, its
 * agent's principal, whose turn it was and the servers. The notice is drawn
 * for that person alone — never for another participant of a shared session
 * — with *Let it act in my name*, which gives their yes at IAM with their
 * own token (what the agent's page and `--in-my-name` do) and says so; the
 * next turn has the servers. Given or dismissed, it is not drawn again in
 * that conversation. A turn that has the person's yes carries no event, and
 * nothing here asks anything for it.
 *
 * @module chat/tools/ActingNotice
 */

import { useState } from 'react';
import { Box } from '@datalayer/primer-addons';
import { Button, Text } from '@primer/react';
import { PersonIcon, XIcon } from '@primer/octicons-react';
import { useChatWords } from '../ChatLanguage';

/** The custom event's name the runtime emits. */
export const ACTING_GRANT_REQUIRED = 'acting.grant_required';

/** Where IAM keeps what a person lets act in their name. */
export const ACTING_PATH = '/api/iam/v1/oauth/task-grants/acting';

/** What a turn went without, for want of the person's yes. */
export interface ActingNotice {
  /** The deployment the session is of. */
  deploymentUid: string;
  /** Its agent's principal: who would act in the person's name. */
  principalUid: string;
  /** The servers the turn went without. */
  servers: string[];
}

/**
 * The notice a custom event's value carries for the person signed in, or
 * `null`: an event of somebody else's turn, of an agent that is not
 * deployed, one that names no server, or one already given or dismissed in
 * this conversation (`settled`, by deployment).
 */
export function actingNoticeOf(
  value: unknown,
  viewerUid: string,
  settled?: ReadonlySet<string>,
): ActingNotice | null {
  if (!value || typeof value !== 'object' || !viewerUid) {
    return null;
  }
  const v = value as Record<string, unknown>;
  const deploymentUid =
    typeof v.deployment_uid === 'string' ? v.deployment_uid : '';
  const principalUid =
    typeof v.principal_uid === 'string' ? v.principal_uid : '';
  const servers = Array.isArray(v.servers)
    ? v.servers.filter((s): s is string => typeof s === 'string' && !!s)
    : [];
  if (
    v.person_uid !== viewerUid ||
    !deploymentUid ||
    !principalUid ||
    servers.length === 0 ||
    settled?.has(deploymentUid)
  ) {
    return null;
  }
  return { deploymentUid, principalUid, servers };
}

/**
 * Give the person's yes: the agent of this deployment may act in their
 * name for 90 days, on its connections in the name of who uses it. One
 * request to IAM, with the person's own token.
 */
export async function letActInMyName(
  iamUrl: string,
  token: string,
  notice: Pick<ActingNotice, 'deploymentUid' | 'principalUid'>,
  fetcher: typeof fetch = fetch,
): Promise<{ until: string }> {
  const response = await fetcher(
    `${iamUrl.replace(/\/+$/, '')}${ACTING_PATH}`,
    {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        principal_uid: notice.principalUid,
        deployment_uid: notice.deploymentUid,
      }),
    },
  );
  const body = (await response.json().catch(() => ({}))) as Record<
    string,
    unknown
  >;
  if (!response.ok || body.success === false) {
    throw new Error(
      `It was not let act in your name: ${String(body.detail ?? body.message ?? response.status)}`,
    );
  }
  const acting = (body.acting ?? {}) as Record<string, unknown>;
  return { until: typeof acting.until === 'string' ? acting.until : '' };
}

/** Props of {@link ActingNoticePanel}. */
export interface ActingNoticePanelProps {
  /** What the turn went without; `null` draws nothing. */
  notice: ActingNotice | null;
  /** The agent's name. */
  agentName?: string;
  /** Gives the person's yes (`letActInMyName`); its refusal is said. */
  give: (notice: ActingNotice) => Promise<{ until: string }>;
  /** Called once it is given or dismissed: not drawn again in this conversation. */
  onSettled: (notice: ActingNotice) => void;
  /** Called when the person closes it. */
  onClose: () => void;
}

const day = (until: string): string => {
  const date = new Date(until);
  return Number.isNaN(date.getTime())
    ? until
    : date.toLocaleDateString(undefined, {
        day: 'numeric',
        month: 'long',
        year: 'numeric',
      });
};

/**
 * What the turn went without and why, with *Let it act in my name*; once
 * given, the sentence that says so.
 */
export function ActingNoticePanel({
  notice,
  agentName,
  give,
  onSettled,
  onClose,
}: ActingNoticePanelProps) {
  const words = useChatWords();
  const [busy, setBusy] = useState(false);
  const [given, setGiven] = useState<string | null>(null);
  const [refused, setRefused] = useState('');
  if (!notice) {
    return null;
  }
  const agent = agentName || 'The agent';
  const title =
    given === null
      ? words.actingGoesWithout(agent, notice.servers.join(', '))
      : words.actingGiven(agent, day(given));
  return (
    <Box
      role="status"
      aria-label={title}
      borderBottom="1px solid"
      borderColor="attention.muted"
      bg={given === null ? 'attention.subtle' : 'success.subtle'}
      px={3}
      py={2}
      display="flex"
      alignItems="center"
      justifyContent="space-between"
      gap={2}
    >
      <Box display="flex" alignItems="flex-start" gap={2}>
        <PersonIcon size={16} />
        <Box>
          <Text as="p" sx={{ fontWeight: 'semibold', fontSize: 1, m: 0 }}>
            {title}
          </Text>
          {given === null && (
            <Text as="p" sx={{ color: 'fg.muted', fontSize: 0, m: 0 }}>
              {words.actingWhy(agent)}
            </Text>
          )}
          {refused && (
            <Text as="p" sx={{ color: 'danger.fg', fontSize: 0, m: 0 }}>
              {refused}
            </Text>
          )}
        </Box>
      </Box>
      <Box display="flex" gap={1} flexShrink={0}>
        {given === null && (
          <Button
            size="small"
            variant="primary"
            disabled={busy}
            onClick={() => {
              setBusy(true);
              setRefused('');
              give(notice)
                .then(({ until }) => {
                  setGiven(until);
                  onSettled(notice);
                })
                .catch((error: unknown) =>
                  setRefused(
                    error instanceof Error ? error.message : String(error),
                  ),
                )
                .finally(() => setBusy(false));
            }}
          >
            {words.actingLet}
          </Button>
        )}
        <Button
          size="small"
          variant="default"
          leadingVisual={XIcon}
          onClick={() => {
            if (given === null) {
              onSettled(notice);
            }
            setGiven(null);
            setRefused('');
            onClose();
          }}
        >
          {words.dismiss}
        </Button>
      </Box>
    </Box>
  );
}
