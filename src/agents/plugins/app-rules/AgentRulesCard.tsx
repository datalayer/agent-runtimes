/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * An agent's rules, and the approvals it waits on, beside its page.
 *
 * The rules in words — each action, what it covers, what it does about it —
 * and, under them, what is waiting for the person's yes: the approvals its
 * agent asked for, as the existing tool-approvals path carries them (the
 * ai-agents `/ws` stream, the Tool Approvals page's), answered here with
 * *Approve* or *Reject* over the same socket.
 *
 * @module agents/plugins/app-rules/AgentRulesCard
 */

import type { JSX } from 'react';
import { useAgentUid } from '../../runtimeAgent';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { Button, Heading, Label, Select, Text, TextInput } from '@primer/react';
import { Box } from '@datalayer/primer-addons';
import { useIAMStore } from '@datalayer/core/lib/state/substates/IAMState';
import type { AgentRuleSpec, AgentSpec } from '../../../types/agentspecs';
import { agentServerOf, type AgentWorkspaceContext } from '../../core';
import { BEHAVIOUR_WORDS, coverOf } from '../../agents/rules';
import {
  FILE_AND_SHELL_RULES,
  SESSION_RULES_WORDS,
  SESSION_RULE_CLASSES,
  SESSION_RULE_DECISIONS,
  addSessionRule,
  SessionNotThereYet,
  readSessionRules,
  removeSessionRule,
  sessionRuleInWords,
  sessionRuleOf,
  type RulesInForce,
} from '../../agents/sessionRules';
import { SAVE_WORDS, draftOfApproval, type Draft } from '../../agents/saved';
import {
  useApproveToolRequest,
  useRejectToolRequest,
  useToolApprovalsQuery,
  type ApprovalRecord,
} from '../../../hooks/useToolApprovals';

/** What the card says. */
export const AGENT_RULES_WORDS = {
  title: 'Rules and approvals',
  byDefault:
    'With no rule of its own: reading is done, anything else waits for you.',
  none: 'It has no rule of its own.',
  waiting: 'Waiting for you',
  nothingWaiting: 'Nothing is waiting for your yes.',
  signedOut:
    'Its approvals reach you here once you are signed in to Datalayer.',
  offline:
    'Approvals are not connected yet: what you approve or reject is not sent until they are.',
  approve: 'Approve',
  reject: 'Reject',
} as const;

/** One rule, in words: its action, what it covers, and what it does about it. */
export function ruleInWords(rule: AgentRuleSpec): {
  action: string;
  covers: string;
  says: string;
  means: string;
} {
  const words = BEHAVIOUR_WORDS[rule.behaviour];
  return {
    action: rule.action,
    covers: rule.appliesTo.map(coverOf).join(', '),
    says: words.says,
    means: words.means,
  };
}

/**
 * The rule or Gate an approval was asked under, as the runtime wrote it in
 * its arguments: `_rule` for a rule, `_check` for a Gate.
 */
export const ruleOfApproval = (approval: ApprovalRecord): string => {
  const said = approval.tool_args?._rule ?? approval.tool_args?._check;
  return typeof said === 'string' ? said : '';
};

/**
 * The approvals of one agent: those its agent asked under its id, and
 * those the runtime marked as its own (`_app`) — a deployment's agent, a
 * Gate's, or a review its drift asked. Answered anywhere, an
 * approval leaves every list at once: each decision is broadcast to all the
 * person's pages over the same `/ws`.
 */
export function approvalsOfAgent(
  approvals: ApprovalRecord[],
  appId: string,
): ApprovalRecord[] {
  return approvals.filter(
    approval =>
      approval.agent_id === appId || approval.tool_args?._app === appId,
  );
}

const PENDING = { status: 'pending' as const };

/** A result it wants to keep, shown whole before it is. */
export function DraftShown({ draft }: { draft: Draft }): JSX.Element {
  return (
    <Box data-testid="app-draft" mt={1}>
      <Text as="p" sx={{ m: 0, fontSize: 0, color: 'fg.muted' }}>
        {SAVE_WORDS.where(draft.space)}
      </Text>
      <Text as="p" sx={{ m: 0, fontWeight: 'semibold' }}>
        {draft.title}
      </Text>
      <Box
        as="pre"
        m={0}
        mt={1}
        p={2}
        maxHeight={240}
        overflow="auto"
        whiteSpace="pre-wrap"
        fontFamily="inherit"
        fontSize={0}
        bg="canvas.subtle"
        borderRadius={2}
      >
        {draft.content}
      </Box>
    </Box>
  );
}

function Approvals({ app }: { app: AgentSpec }): JSX.Element {
  const query = useToolApprovalsQuery(PENDING);
  const approve = useApproveToolRequest();
  const reject = useRejectToolRequest();
  const waiting = useMemo(
    () => approvalsOfAgent(query.data?.approvals ?? [], app.id),
    [query.data, app.id],
  );
  return (
    <Box data-testid="app-approvals">
      <Heading as="h4" sx={{ fontSize: 1, mt: 3, mb: 1 }}>
        {AGENT_RULES_WORDS.waiting}
      </Heading>
      {approve.connectionState !== 'connected' ? (
        <Text as="p" sx={{ fontSize: 0, color: 'fg.muted', m: 0, mb: 1 }}>
          {AGENT_RULES_WORDS.offline}
        </Text>
      ) : null}
      {waiting.length === 0 ? (
        <Text as="p" sx={{ fontSize: 1, color: 'fg.muted', m: 0 }}>
          {AGENT_RULES_WORDS.nothingWaiting}
        </Text>
      ) : (
        <Box as="ul" listStyle="none" p={0} m={0}>
          {waiting.map(approval => {
            const draft = draftOfApproval(approval);
            return (
              <Box
                as="li"
                key={approval.uid}
                py={2}
                borderTop="1px solid"
                borderColor="border.muted"
                fontSize={1}
              >
                <Text sx={{ fontWeight: 'semibold' }}>
                  {approval.tool_name}
                </Text>
                {ruleOfApproval(approval) ? (
                  <Text as="p" sx={{ m: 0, color: 'fg.muted', fontSize: 0 }}>
                    {ruleOfApproval(approval)}
                  </Text>
                ) : null}
                {draft ? <DraftShown draft={draft} /> : null}
                <Box display="flex" gap={2} mt={1}>
                  <Button
                    size="small"
                    variant="primary"
                    disabled={approve.isPending}
                    onClick={() => approve.mutate({ id: approval.uid })}
                  >
                    {draft ? SAVE_WORDS.approve : AGENT_RULES_WORDS.approve}
                  </Button>
                  <Button
                    size="small"
                    disabled={reject.isPending}
                    onClick={() => reject.mutate({ id: approval.uid })}
                  >
                    {draft ? SAVE_WORDS.decline : AGENT_RULES_WORDS.reject}
                  </Button>
                </Box>
              </Box>
            );
          })}
        </Box>
      )}
    </Box>
  );
}

/**
 * The rules of the running session: what decides it now,
 * the rules the person added, and a rule to add — in force at once, gone with
 * the session, never below the organization's.
 */
export function SessionRules({
  agentServerUrl,
  agentUid,
  sessionUid,
  token,
  askEveryMs = 2000,
  askAtMost = 15,
}: {
  agentServerUrl: string;
  /** The agent's ULID, under which the session is addressed. */
  agentUid: string;
  sessionUid: string;
  token: string;
  /** How often a session not opened yet is asked for again, and how many times. */
  askEveryMs?: number;
  askAtMost?: number;
}): JSX.Element {
  const [inForce, setInForce] = useState<RulesInForce | null>(null);
  const [problem, setProblem] = useState('');
  const [name, setName] = useState('');
  const [decision, setDecision] = useState<string>('ask');
  const [kind, setKind] = useState<string>('send');
  const [busy, setBusy] = useState(false);
  const refresh = useCallback(() => {
    let cancelled = false;
    let again: ReturnType<typeof setTimeout> | undefined;
    const ask = (asked: number) => {
      readSessionRules(agentServerUrl, agentUid, token, sessionUid).then(
        value => !cancelled && setInForce(value),
        (error: unknown) => {
          if (cancelled) {
            return;
          }
          if (error instanceof SessionNotThereYet && asked < askAtMost) {
            again = setTimeout(() => ask(asked + 1), askEveryMs);
            return;
          }
          setProblem(error instanceof Error ? error.message : String(error));
        },
      );
    };
    ask(1);
    return () => {
      cancelled = true;
      clearTimeout(again);
    };
  }, [agentServerUrl, agentUid, token, sessionUid, askEveryMs, askAtMost]);
  useEffect(refresh, [refresh]);
  const act = async (work: () => Promise<RulesInForce>) => {
    setBusy(true);
    setProblem('');
    try {
      setInForce(await work());
    } catch (error) {
      setProblem(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  };
  const add = () => {
    const rule = sessionRuleOf({ name, decision, classes: [kind] });
    if (typeof rule === 'string') {
      setProblem(rule);
      return;
    }
    void act(() =>
      addSessionRule(agentServerUrl, agentUid, token, sessionUid, rule),
    ).then(() => setName(''));
  };
  return (
    <Box data-testid="session-rules" mt={3}>
      <Heading as="h4" sx={{ fontSize: 1, mb: 1 }}>
        {SESSION_RULES_WORDS.title}
      </Heading>
      {inForce?.unavailable ? (
        <Text as="p" role="alert" sx={{ fontSize: 0, m: 0, mb: 1 }}>
          {SESSION_RULES_WORDS.unavailable(inForce.unavailable)}
        </Text>
      ) : null}
      {inForce && inForce.session_rules.length === 0 ? (
        <Text as="p" sx={{ fontSize: 1, color: 'fg.muted', m: 0 }}>
          {SESSION_RULES_WORDS.none}
        </Text>
      ) : (
        <Box as="ul" listStyle="none" p={0} m={0}>
          {(inForce?.session_rules ?? []).map(rule => (
            <Box
              as="li"
              key={rule.name}
              py={1}
              fontSize={1}
              display="flex"
              gap={2}
              alignItems="center"
            >
              <Text sx={{ fontWeight: 'semibold' }}>{rule.name}</Text>
              <Text sx={{ color: 'fg.muted', fontSize: 0 }}>
                {sessionRuleInWords(rule)}
              </Text>
              <Button
                size="small"
                variant="invisible"
                disabled={busy}
                onClick={() =>
                  void act(() =>
                    removeSessionRule(
                      agentServerUrl,
                      agentUid,
                      token,
                      sessionUid,
                      rule.name,
                    ),
                  )
                }
              >
                {SESSION_RULES_WORDS.remove}
              </Button>
            </Box>
          ))}
        </Box>
      )}
      <Box display="flex" gap={1} mt={1} flexWrap="wrap" alignItems="center">
        <TextInput
          size="small"
          value={name}
          placeholder={SESSION_RULES_WORDS.namePlaceholder}
          aria-label="The rule's name"
          onChange={event => setName(event.target.value)}
        />
        <Select
          size="small"
          value={kind}
          aria-label="What it covers"
          onChange={event => setKind(event.target.value)}
        >
          {SESSION_RULE_CLASSES.map(item => (
            <Select.Option key={item} value={item}>
              {SESSION_RULES_WORDS.classes[item]}
            </Select.Option>
          ))}
        </Select>
        <Select
          size="small"
          value={decision}
          aria-label="What it says"
          onChange={event => setDecision(event.target.value)}
        >
          {SESSION_RULE_DECISIONS.map(item => (
            <Select.Option key={item} value={item}>
              {SESSION_RULES_WORDS.decisions[item]}
            </Select.Option>
          ))}
        </Select>
        <Button size="small" disabled={busy} onClick={add}>
          {SESSION_RULES_WORDS.add}
        </Button>
      </Box>
      <Box
        display="flex"
        gap={1}
        mt={1}
        flexWrap="wrap"
        data-testid="session-rules-file-and-shell"
      >
        {FILE_AND_SHELL_RULES.map(rule => (
          <Button
            key={rule.name}
            size="small"
            variant="invisible"
            disabled={busy}
            title={sessionRuleInWords(rule)}
            onClick={() =>
              void act(() =>
                addSessionRule(
                  agentServerUrl,
                  agentUid,
                  token,
                  sessionUid,
                  rule,
                ),
              )
            }
          >
            {rule.name}
          </Button>
        ))}
      </Box>
      {problem ? (
        <Text as="p" role="alert" sx={{ fontSize: 0, m: 0, mt: 1 }}>
          {problem}
        </Text>
      ) : null}
      <Text as="p" sx={{ fontSize: 0, color: 'fg.muted', mt: 1, mb: 0 }}>
        {SESSION_RULES_WORDS.goneWithSession}
      </Text>
    </Box>
  );
}

/**
 * The running session the card tightens: the conversation the host
 * continued, else the thread the chat sent on — an agent's thread is
 * its session on the runtime. None before a message is sent.
 */
export function sessionUidOf(
  workspace?: Pick<AgentWorkspaceContext, 'conversationId' | 'thread'>,
): string | undefined {
  return workspace?.conversationId || workspace?.thread || undefined;
}

export function AgentRulesCard({
  app,
  workspace,
}: {
  app: AgentSpec;
  /** The workspace the card sits in, when the slot gives it: names the session running. */
  workspace?: AgentWorkspaceContext;
}): JSX.Element {
  const token = useIAMStore(state => state.token) ?? '';
  const signedIn = Boolean(token);
  const agentServerUrl = workspace
    ? agentServerOf(workspace.sandbox, workspace.serverUrl)
    : undefined;
  const sessionUid = sessionUidOf(workspace);
  // The agent's ULID, under which its session is addressed.
  const agentUidFound = useAgentUid({
    url: agentServerUrl,
    agentId: workspace?.agentId,
    token,
  });
  const agentUid =
    agentUidFound && 'agentUid' in agentUidFound ? agentUidFound.agentUid : '';
  return (
    <Box data-testid="app-rules" mb={4}>
      <Heading as="h3" sx={{ fontSize: 2, mb: 2 }}>
        {AGENT_RULES_WORDS.title}
      </Heading>
      {app.rules.length === 0 ? (
        <Text as="p" sx={{ fontSize: 1, color: 'fg.muted', m: 0 }}>
          {AGENT_RULES_WORDS.none}
        </Text>
      ) : (
        <Box as="ul" listStyle="none" p={0} m={0}>
          {app.rules.map(ruleInWords).map((rule, index) => (
            <Box as="li" key={index} py={1} fontSize={1}>
              <Text>{rule.action}</Text>{' '}
              <Label title={rule.means}>{rule.says}</Label>
              <Text as="p" sx={{ m: 0, color: 'fg.muted', fontSize: 0 }}>
                {rule.covers}
              </Text>
            </Box>
          ))}
        </Box>
      )}
      <Text as="p" sx={{ fontSize: 0, color: 'fg.muted', mt: 1, mb: 0 }}>
        {AGENT_RULES_WORDS.byDefault}
      </Text>
      {signedIn ? (
        <Approvals app={app} />
      ) : (
        <Text as="p" sx={{ fontSize: 1, color: 'fg.muted', mt: 3, mb: 0 }}>
          {AGENT_RULES_WORDS.signedOut}
        </Text>
      )}
      {signedIn && agentServerUrl ? (
        sessionUid && agentUid ? (
          <SessionRules
            agentServerUrl={agentServerUrl}
            agentUid={agentUid}
            sessionUid={sessionUid}
            token={token}
          />
        ) : (
          <Text as="p" sx={{ fontSize: 0, color: 'fg.muted', mt: 3, mb: 0 }}>
            {SESSION_RULES_WORDS.noSession}
          </Text>
        )
      ) : null}
    </Box>
  );
}

export default AgentRulesCard;
