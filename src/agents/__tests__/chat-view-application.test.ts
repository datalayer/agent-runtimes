/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * An agent's conversation in the workspace's chat:
 * its face in the empty state at the page's size of the three, and no
 * session controls under its composer — an agent's chat keeps them.
 *
 * Read from the source, as the other `ChatView` pins are: the view needs a
 * whole workspace to render.
 */

import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { agentShapeVars } from '@datalayer/primer-addons';

const chat = readFileSync(
  join(__dirname, '..', 'plugins/chat/ChatView.tsx'),
  'utf8',
);
const presets = readFileSync(join(__dirname, '..', 'presets.ts'), 'utf8');

describe('an agent in the chat', () => {
  it('draws its face in the empty state at the page’s size', () => {
    expect(agentShapeVars['--agent-face-large']).toBe('72px');
    expect(chat).toContain(
      "const FACE_LARGE = parseInt(agentShapeVars['--agent-face-large'], 10);",
    );
    expect(chat).toMatch(/style=\{\{ fontSize: FACE_LARGE, lineHeight: 1 \}\}/);
    expect(chat).not.toContain('fontSize: 48');
  });

  it('keeps agent equipment in the footer and anonymous prompt indicators out of the input', () => {
    expect(chat).toContain('showAgentsMenu: !presence,');
    expect(chat).toMatch(
      /showToolsMenu:\s+config\?\.showToolsMenu \?\? \(anonymousConfig \? true : !presence\),/,
    );
    // MCP servers, skills and frontend tools stay available in the footer.
    expect(chat).toContain('showMcpMenu: config?.showMcpMenu ?? true,');
    expect(chat).toContain('showSkillsMenu: config?.showSkillsMenu ?? true,');
    expect(chat).toContain('config?.showInlineEquipmentMenus ?? false,');
    expect(presets).toContain('showMcpMenu?: boolean;');
    expect(presets).toContain('showSkillsMenu?: boolean;');
    expect(presets).toContain('showInlineEquipmentMenus?: boolean;');
    expect(presets).toContain('showToolsMenu?: boolean;');
    expect(presets).toContain('showMcpMenu,\n      showSkillsMenu,');
    expect(chat).toContain('showModelSelector: !presence && !ownRoutesOnly,');
  });

  /*
   * A deployment's runtime, and the visitors', answer only the agent's
   * own routes (OwnRoutesOnly, the release gates, round 19): the
   * chat says so to ChatBase, which then opens no monitoring stream and no
   * sandbox socket (ownRoutesOnly.test), Stop is the session's
   * (agentSessionStop.test), and the runtime-wide model is never switched.
   */
  it('on a deployment’s page, calls only the agent’s own routes', () => {
    expect(chat).toContain(
      'const ownRoutesOnly = Boolean(deploymentUid || visitors);',
    );
    expect(chat).toMatch(
      /if \(ownRoutesOnly && !runsAgent\) \{\s+throw new Error\(/,
    );
    expect(chat).toContain(
      'agentSessions: `${agentServerUrl}${sessionsPathOf(agentUid)}`,',
    );
    expect(chat).toContain(
      '...(ownRoutesOnly ? { ownRoutesOnly: true } : {}),',
    );
    // The model switch is runtime-wide: refused before anything is sent.
    expect(chat).toMatch(
      /const selectModel = useCallback\(\s+async \(model: string\) => \{\s+if \(ownRoutesOnly\) \{\s+\/\/[^\n]*\n\s+throw new Error\(/,
    );
  });

  it('is switched off, with the reason, when its host says there is nothing to talk to', () => {
    expect(chat).toContain('const ambient = useChatAvailability();');
    expect(chat).toMatch(
      /const chatDisabled =\s+anonymousValidating \|\|\s+Boolean\(anonymousRefused\) \|\|\s+gateBlocked \|\|\s+keyExpired \|\|\s+Boolean\(inPageRefusal\) \|\|\s+Boolean\(noRuntime\) \|\|\s+ambient\.disabled;/,
    );
    expect(chat).toContain(
      '(ambient.disabled ? ambient.disableReason : undefined)',
    );
  });

  it('says so, sends nothing and is not Ready while no runtime is assigned', () => {
    // The chat's server is the runtime's, with no stand-in: on a hosted page
    // the host's was the page's own origin, which answered a question 404.
    expect(chat).toContain(
      'const agentServerUrl = agentServerOf(workspace.sandbox, workspace.serverUrl);',
    );
    expect(chat).toContain('noRuntimeSaid(workspace.sandbox, chatText)');
    // No protocol, so no connection and no send.
    expect(chat).toContain('useMemo<ProtocolConfig | undefined>(');
    // …nor before the runtime has said the agent's ULID, under which its sessions are addressed.
    expect(chat).toMatch(
      /: agentServerUrl !== undefined && \(!runsAgent \|\| agentUid\)\s+\? \{/,
    );
    expect(chat).toMatch(/presence && !noRuntime \? \(\s+<PresenceLine/);
  });

  it('speaks to its session API whether or not its plugin is up', () => {
    // The host says it runs an agent: while its runtime does not hold
    // it, its page plugin stands down, and its chat is still never sent to
    // the runtime's bare agent route.
    expect(chat).toMatch(
      /const hostCreatePayload =\s+reactor\.getConfig<AgentsConfig>\(AGENTS_PLUGIN_NAME\)\?\.datalayerCreatePayload;/,
    );
    expect(chat).toMatch(
      /const runsAgent = Boolean\(\s+blueprintTurn\?\.createPayload\?\.agentspec \|\| hostCreatePayload\?\.agentspec,\s+\);/,
    );
  });
});
