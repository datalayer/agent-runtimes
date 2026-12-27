/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type ComponentType,
} from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { AiAgentIcon, AlienIcon } from '@datalayer/icons-react';
import {
  Box,
  DatalayerLogoText,
  DatalayerThemeProvider,
  collaboratorColor,
  getColorPalette,
  getLogoColors,
  setupPrimerPortals,
  themeConfigs,
} from '@datalayer/primer-addons';
import { AppearanceMenu } from '@datalayer/primer-addons/lib/components/appearance';
import {
  ActionList,
  ActionMenu,
  Button,
  Heading,
  Label,
  PageHeader,
  PageLayout,
  Spinner,
  Text,
} from '@primer/react';
import {
  CommentIcon,
  HomeIcon,
  KeyAsteriskIcon,
  LockIcon,
  MoonIcon,
  PeopleIcon,
  PersonIcon,
  GearIcon,
  SignOutIcon,
  type Icon as OcticonIcon,
} from '@primer/octicons-react';
import { SignInSimple } from '@datalayer/core/lib/views/iam';
import { UserAvatar } from '@datalayer/core/lib/components/avatars';
import { UserBadge } from '@datalayer/core/lib/views/profile';
import { useSimpleAuthStore } from '@datalayer/core/lib/views/otel';
import * as coreState from '@datalayer/core/lib/state';
import { useIAMStore } from '@datalayer/core/lib/state';
import {
  BillingEntitySelect,
  type BillingEntity,
} from '@datalayer/core/lib/components/billing';
import { ShareAccessComponent } from '@datalayer/core/lib/components/sharing';
import { useAgentNodeThemeStore } from './agent-node/themeStore';
import { AgentNodeGallery } from './agent-node/AgentNodeGallery';
import { runtimeAuthHeaders } from './hooks/ownRoutes';
import { useLatestRef } from './hooks/runtimeAuth';
import { Chat } from './chat';
import type { EphemeralRuntimeOverride } from './chat/notebook/EphemeralNotebook';
import type { Suggestion } from './types/chat';
import {
  createCollaborationProvider,
  datalayerRoom,
} from '@datalayer/jupyter-react';
import { useDocumentRoom } from './chat/document/useDocumentRoom';

import '../style/primer-primitives.css';

setupPrimerPortals();

const AGENT_RUNTIMES_BASE_URL = (
  import.meta.env.VITE_DATALAYER_AGENT_RUNTIMES_URL ||
  import.meta.env.VITE_BASE_URL ||
  window.location.origin
).replace(/\/$/, '');

/**
 * LOCAL Jupyter sandbox endpoint shared by the node's agent and the chat's
 * ephemeral notebook/document surfaces. When set (node-local dev, injected via
 * `VITE_JUPYTER_SANDBOX_URL`), the surfaces bind their kernel straight to this
 * Jupyter server — no proxy or tunnel — exactly like `NotebookAgentExample`.
 * Parsed once into a clean base URL + token for `ServerConnection`.
 */
const LOCAL_JUPYTER_SANDBOX = (() => {
  const raw = String(import.meta.env.VITE_JUPYTER_SANDBOX_URL || '').trim();
  if (!raw) {
    return undefined;
  }
  try {
    const url = new URL(raw);
    const token = url.searchParams.get('token') || undefined;
    url.searchParams.delete('token');
    const baseUrl = `${url.origin}${url.pathname}`.replace(/\/$/, '');
    return { baseUrl, token };
  } catch {
    return { baseUrl: raw.replace(/\/$/, ''), token: undefined };
  }
})();

const DEFAULT_DATALAYER_SERVICE_URL = 'https://core1.datalayer.run';

/**
 * localStorage key recording that the user explicitly signed out. When set, the
 * UI must not silently re-authenticate from the env-supplied DATALAYER_API_KEY
 * via /auth/bootstrap, so the sign-out survives a page refresh.
 */
/** The chat protocols a node-hosted agent may speak. */
type ChatProtocol = 'ag-ui' | 'vercel-ai';

/** The protocol a node reports for an agent, as the chat understands it. */
const normalizeChatProtocol = (value: unknown): ChatProtocol =>
  value === 'vercel-ai' || value === 'vercel-ai-jupyter'
    ? 'vercel-ai'
    : 'ag-ui';

/**
 * Whether a JWT's `exp` is in the past. A token that does not parse is not
 * called expired — that is IAM's verdict to give, and it gives it as a 401.
 */
const isJwtExpired = (token: string): boolean => {
  try {
    const payload = token.split('.')[1];
    const json = atob(payload.replace(/-/g, '+').replace(/_/g, '/'));
    const exp = Number(JSON.parse(json)?.exp);
    return Number.isFinite(exp) && exp * 1000 < Date.now();
  } catch {
    return false;
  }
};

const AUTO_BOOTSTRAP_DISABLED_KEY = 'agent-node-auto-bootstrap-disabled';

/** Persist (or clear) the signed-out intent in localStorage. */
function setAutoBootstrapDisabled(disabled: boolean): void {
  try {
    if (disabled) {
      window.localStorage.setItem(AUTO_BOOTSTRAP_DISABLED_KEY, 'true');
    } else {
      window.localStorage.removeItem(AUTO_BOOTSTRAP_DISABLED_KEY);
    }
  } catch {
    // Ignore storage failures (private mode, disabled storage, etc.).
  }
}

/**
 * Read a service URL from the server-injected `datalayer-config-data` script
 * tag. The agent-runtimes Python server injects this tag (populated from the
 * `DATALAYER_*_URL` environment variables, e.g. from `plane local`) when it
 * serves the built agent pages. Reading it at runtime lets the node target the
 * configured services (IAM, runtimes, ...) instead of the build-time-baked
 * `VITE_DATALAYER_*_URL`, which default to production because `make build` runs
 * without the local environment.
 */
const getConfigUrlFromDocument = (...keys: string[]): string | undefined => {
  if (typeof document === 'undefined') {
    return undefined;
  }
  const el = document.getElementById('datalayer-config-data');
  if (!el?.textContent) {
    return undefined;
  }
  try {
    const config = JSON.parse(el.textContent);
    for (const key of keys) {
      const value = config?.[key];
      if (typeof value === 'string' && value.trim()) {
        return value.replace(/\/$/, '');
      }
    }
  } catch {
    // Ignore malformed config; fall back to env / default.
  }
  return undefined;
};

/** Resolve the IAM URL: injected config → VITE env → production. */
const resolveIamUrl = (): string =>
  getConfigUrlFromDocument('iamUrl') ||
  (import.meta as any).env?.VITE_DATALAYER_IAM_URL ||
  DEFAULT_DATALAYER_SERVICE_URL;

/** Resolve the runtimes URL: injected config → VITE env → production. */
const resolveRuntimesUrl = (): string =>
  getConfigUrlFromDocument('runtimesUrl') ||
  (import.meta as any).env?.VITE_DATALAYER_RUNTIMES_URL ||
  DEFAULT_DATALAYER_SERVICE_URL;

/** Resolve the spacer URL: injected config → VITE env → production. */
const resolveSpacerUrl = (): string =>
  getConfigUrlFromDocument('spacerUrl') ||
  (import.meta as any).env?.VITE_DATALAYER_SPACER_URL ||
  DEFAULT_DATALAYER_SERVICE_URL;

type AgentNodeMode = 'private' | 'shared' | 'sleep';
type Step = 'auth' | 'config' | 'gallery' | 'chat' | 'profile';

type ModeCard = {
  mode: AgentNodeMode;
  name: string;
  description: string;
  Icon: OcticonIcon;
};

const MODE_CARDS: readonly ModeCard[] = [
  {
    mode: 'private',
    name: 'Private',
    description:
      'Only you can use this Agent Node. Chat can be done directly from this node or from any supported Datalayer platform such as SaaS, VS Code, JupyterLab, or CLI.',
    Icon: LockIcon,
  },
  {
    mode: 'shared',
    name: 'Shared',
    description:
      'Allowed users can consume chat from any supported Datalayer platform such as SaaS, VS Code, JupyterLab, or CLI.',
    Icon: PeopleIcon,
  },
  {
    mode: 'sleep',
    name: 'Sleep',
    description:
      'The Agent Node stays registered and visible but does not accept new chat sessions. Existing sessions are not resumed until you switch back to Private or Shared.',
    Icon: MoonIcon,
  },
];

type AgentNodeConfiguration = {
  mode: AgentNodeMode;
  node_uid?: string;
  billing_entity_uid?: string;
  billing_entity_type?: string;
  billing_entity_handle?: string;
  sharing: Record<string, any>;
  active_agent_id?: string;
  collaboration_notebook_uid?: string;
  collaboration_document_uid?: string;
  deployment_target?: 'localhost' | 'aws' | 'other';
  chat_access_mode?: 'local_and_saas' | 'saas_only';
  aws_account_id?: string;
  aws_region?: string;
  aws_identity_arn?: string;
};

const DEFAULT_CONFIGURATION: AgentNodeConfiguration = {
  mode: 'sleep',
  sharing: {},
};

type InferenceProvider = 'local' | 'datalayer';

/** `/api/v1/configure/inference/models`: what the runtime's inference serves. */
type InferenceModelResponse = {
  provider?: string;
  /** Catalogue ids, as ai-inference answered the runtime at its start. */
  models?: string[];
  /** Who decided, and that in a sentence — why the list is empty when it is. */
  source?: string;
  note?: string;
};

/**
 * Profile view rendered inside AgentNode when the user picks "Profile" from
 * the header menu. Mirrors the shape of `ui/src/views/profile/UserProfileBase`
 * but assembled exclusively from core building blocks so agent-runtimes does
 * not pull in the `ui` package.
 */
function AgentNodeProfileView({
  token,
  onTokenExpired,
  avatarFallbackBackground,
  avatarFallbackForeground,
}: {
  token: string | null;
  onTokenExpired?: () => void;
  avatarFallbackBackground?: string;
  avatarFallbackForeground?: string;
}) {
  const user = useIAMStore(state => state.user);
  const hasRealAvatar = (url?: string): boolean => {
    if (!url) {
      return false;
    }
    if (url.startsWith('https://www.gravatar.com/avatar')) {
      return false;
    }
    return true;
  };

  const display = useMemo(() => {
    if (!user) return null;
    const u = user as any;
    const displayName =
      u.display_name ||
      u.displayName ||
      u.profile?.display_name ||
      u.profile?.displayName ||
      u.full_name ||
      u.fullName ||
      [u.first_name, u.last_name].filter(Boolean).join(' ').trim() ||
      '';
    const username =
      u.username || u.handle || (u.email ? String(u.email).split('@')[0] : '');
    const headingDisplayName =
      displayName || username || u.email || 'Datalayer user';
    const initials =
      u.initials ||
      String(headingDisplayName)
        .split(/\s+/)
        .filter(Boolean)
        .slice(0, 2)
        .map((part: string) => part[0]?.toUpperCase() || '')
        .join('');
    return {
      id: String(u.id || u.uid || ''),
      username,
      displayName,
      headingDisplayName,
      initials,
      origin: String(u.origin || 'datalayer'),
      handle: u.handle ? `@${u.handle}` : '',
      email: u.email || '',
      avatarUrl: u.avatar_url || u.profile?.avatar_url || '',
      roles: Array.isArray(u.roles) ? (u.roles as string[]) : [],
    };
  }, [user]);

  return (
    <Box
      border="1px solid"
      borderColor="border.default"
      borderRadius={2}
      p={4}
      display="flex"
      flexDirection="column"
      gap={3}
    >
      {!token ? (
        <Text sx={{ color: 'fg.muted' }}>Sign in to view your profile.</Text>
      ) : !display ? (
        <Text sx={{ color: 'fg.muted' }}>Loading profile…</Text>
      ) : (
        <>
          <Heading sx={{ fontSize: 2, mb: 2 }}>Profile</Heading>
          <Box
            display="grid"
            gridTemplateColumns={[
              '1fr',
              null,
              'minmax(280px, 1fr) minmax(320px, 2fr)',
            ]}
            gap={4}
            alignItems="start"
          >
            <Box
              border="1px solid"
              borderColor="border.default"
              borderRadius={2}
              p={3}
              display="flex"
              flexDirection="column"
              gap={3}
            >
              <Box textAlign="left">
                <UserBadge
                  token={token}
                  variant="small"
                  onTokenExpired={onTokenExpired}
                />
              </Box>
              <Box display="flex" alignItems="center" gap={3}>
                {hasRealAvatar(display.avatarUrl) ? (
                  <UserAvatar
                    avatarUrl={display.avatarUrl}
                    size={72}
                    square={false}
                  />
                ) : (
                  <Box
                    width={72}
                    height={72}
                    borderRadius="50%"
                    bg={avatarFallbackBackground || 'accent.subtle'}
                    display="flex"
                    alignItems="center"
                    justifyContent="center"
                    sx={{
                      '--datalayer-icon-fg':
                        avatarFallbackForeground || 'accent.fg',
                    }}
                  >
                    <AlienIcon size={34} themed colormode />
                  </Box>
                )}
                <Box display="flex" flexDirection="column">
                  <Heading sx={{ fontSize: 3, mb: 1 }}>
                    {display.headingDisplayName}
                  </Heading>
                  {display.handle && (
                    <Text sx={{ color: 'fg.muted' }}>{display.handle}</Text>
                  )}
                </Box>
              </Box>
              {display.id && (
                <Box>
                  <Label size="large" variant="secondary">
                    {display.id}
                  </Label>
                </Box>
              )}
            </Box>

            <Box
              border="1px solid"
              borderColor="border.default"
              borderRadius={2}
              p={3}
              display="grid"
              gridTemplateColumns="1fr 2fr"
              rowGap={2}
              columnGap={3}
            >
              <Text sx={{ fontWeight: 'bold' }}>Username</Text>
              <Text>{display.username || '-'}</Text>
              <Text sx={{ fontWeight: 'bold' }}>Display name</Text>
              <Text>{display.displayName || '-'}</Text>
              <Text sx={{ fontWeight: 'bold' }}>Email</Text>
              <Text>{display.email || '-'}</Text>
              <Text sx={{ fontWeight: 'bold' }}>Initials</Text>
              <Text>{display.initials || '-'}</Text>
              <Text sx={{ fontWeight: 'bold' }}>Origin</Text>
              <Text>{display.origin || '-'}</Text>
              <Text sx={{ fontWeight: 'bold' }}>Roles</Text>
              <Box display="flex" gap={1} flexWrap="wrap">
                {display.roles.length > 0 ? (
                  display.roles.map(role => (
                    <Label key={role} size="small" variant="secondary">
                      {role}
                    </Label>
                  ))
                ) : (
                  <Text>-</Text>
                )}
              </Box>
            </Box>
          </Box>
        </>
      )}
    </Box>
  );
}

export function AgentNode() {
  const { token, setAuth, clearAuth } = useSimpleAuthStore();
  // The signed-in person's token, as the node's routes read it: sent with
  // what the page asks of the node, nothing before sign-in. Read through a
  // ref so that a call made later carries the token of that moment.
  const tokenRef = useLatestRef(token);
  const nodeAuthHeaders = useCallback(
    () => runtimeAuthHeaders(tokenRef.current),
    [],
  );
  const tokenForCore = token ?? undefined;
  const signInLoginUrl = `${resolveIamUrl()}/api/iam/v1/login`;
  const queryClient = useQueryClient();
  const iamUser = useIAMStore(state => state.user);
  const { colorMode, theme: themeVariant } = useAgentNodeThemeStore();
  const setColorMode = useAgentNodeThemeStore(state => state.setColorMode);
  const setTheme = useAgentNodeThemeStore(state => state.setTheme);

  const cfg = themeConfigs[themeVariant];
  const logoColors = getLogoColors(themeVariant, colorMode);
  const resolvedMode: 'light' | 'dark' =
    colorMode === 'auto'
      ? typeof window !== 'undefined' &&
        window.matchMedia('(prefers-color-scheme: dark)').matches
        ? 'dark'
        : 'light'
      : colorMode === 'dark'
        ? 'dark'
        : 'light';
  const avatarPalette = getColorPalette(themeVariant as any, resolvedMode);
  const authGradient = cfg.cardGradient[resolvedMode];

  const [step, setStep] = useState<Step>('auth');
  const [selectedAgentId, setSelectedAgentId] = useState<string>('default');
  // Persisted across refreshes: once the user explicitly signs out we must
  // not silently re-authenticate them from the env-supplied DATALAYER_API_KEY
  // via /auth/bootstrap. Initialise from localStorage so the intent survives a
  // page reload (React state alone resets to false on refresh).
  const [disableAutoBootstrap, setDisableAutoBootstrap] = useState<boolean>(
    () => {
      try {
        return (
          window.localStorage.getItem(AUTO_BOOTSTRAP_DISABLED_KEY) === 'true'
        );
      } catch {
        return false;
      }
    },
  );
  const [configuration, setConfiguration] = useState<AgentNodeConfiguration>(
    DEFAULT_CONFIGURATION,
  );
  const [, setSelectedBillingEntity] = useState<BillingEntity | undefined>(
    undefined,
  );
  const [isSaving, setIsSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // ── Ephemeral document, shared with the platform's page ─────────────────
  // The node provisions a spacer document on registration and stores its uid
  // as `collaboration_document_uid`. Both peers edit it in its `document`
  // room, behind the spacer's door: asked once here when the chat opens, and
  // by the room when its token has to be renewed.
  const collaborationDocumentUser = useIAMStore(state => state.user) as
    Record<string, any> | null | undefined;
  const collaborationDocumentUserUid: string | undefined =
    collaborationDocumentUser?.uid ?? collaborationDocumentUser?.id;
  // Who this person is in a room: known by their uid, the same everywhere.
  const collaborationUser = useMemo(() => {
    if (!collaborationDocumentUserUid) {
      return undefined;
    }
    const u = collaborationDocumentUser;
    return {
      id: collaborationDocumentUserUid,
      name: u?.displayName || u?.handle || 'Someone',
      color: collaboratorColor(
        collaborationDocumentUserUid,
        themeVariant,
        colorMode,
      ),
      ...(u?.avatarUrl ? { avatarUrl: String(u.avatarUrl) } : {}),
    };
  }, [
    collaborationDocumentUser,
    collaborationDocumentUserUid,
    themeVariant,
    colorMode,
  ]);
  const documentRoomRequest = useMemo(() => {
    const documentUid = configuration.collaboration_document_uid;
    if (!token || !documentUid || !collaborationUser) {
      return undefined;
    }
    return {
      doorUrl: `${String(resolveSpacerUrl()).replace(/\/+$/, '')}/api/spacer/v1/sync/document/${encodeURIComponent(documentUid)}`,
      id: documentUid,
      user: collaborationUser,
      bearer: () => tokenRef.current ?? undefined,
    };
  }, [configuration.collaboration_document_uid, token, collaborationUser]);
  const ephemeralDocumentCollaboration = useDocumentRoom(documentRoomRequest);

  // ── Ephemeral notebook, shared with the platform's page ─────────────────
  // The node provisions a spacer notebook on registration and stores its uid
  // as `collaboration_notebook_uid`. Both peers edit it in its `notebook`
  // room (Loro), behind the spacer's door: asked once when the notebook
  // joins, and by the room when it reconnects. Absent (before sign-in) the
  // ephemeral notebook stays in memory. The person is read when the room is
  // joined, not followed: a new theme rejoins nothing.
  const hasToken = Boolean(token);
  const ephemeralCollaborationDocumentId =
    hasToken && collaborationDocumentUserUid
      ? configuration.collaboration_notebook_uid || undefined
      : undefined;
  const collaborationUserRef = useLatestRef(collaborationUser);
  const ephemeralNotebookCollaborationProvider = useMemo(() => {
    const user = collaborationUserRef.current;
    if (!ephemeralCollaborationDocumentId || !user) {
      return undefined;
    }
    return createCollaborationProvider({
      backend: 'loro',
      room: datalayerRoom({
        runUrl: String(resolveSpacerUrl()),
        token: () => {
          const current = tokenRef.current;
          if (!current) {
            throw new Error('Sign in to open the notebook of this Agent Node.');
          }
          return current;
        },
      }),
      user,
    });
    // The room is this notebook's and this person's.
  }, [
    ephemeralCollaborationDocumentId,
    collaborationDocumentUserUid,
    collaborationUserRef,
    tokenRef,
  ]);

  const [inferenceProvider, setInferenceProvider] =
    useState<InferenceProvider>('datalayer');
  const [inferenceModels, setInferenceModels] = useState<string[]>([]);
  // The runtime's sentence about its models, or why it gave none.
  const [inferenceModelsNote, setInferenceModelsNote] = useState<string | null>(
    null,
  );
  const [configurationLoaded, setConfigurationLoaded] = useState(false);
  const [isActiveAgentRunning, setIsActiveAgentRunning] = useState(false);
  // The protocol the active agent actually speaks, as reported by the node.
  // The chat must speak the same one; a node hosts AG-UI and Vercel AI
  // agents alike.
  const [activeAgentProtocol, setActiveAgentProtocol] =
    useState<ChatProtocol>('ag-ui');
  const chatRestoreAttemptRef = useRef<string>('');
  const hasActiveAgent =
    Boolean(String(configuration.active_agent_id || '').trim()) &&
    isActiveAgentRunning;

  const isSaasOnlyChat =
    configuration.chat_access_mode === 'saas_only' ||
    configuration.deployment_target === 'aws';

  // ── Local sandbox runtime override for the ephemeral surfaces ─────────────
  // In the node-local webapp the agent's Jupyter sandbox is a LOCAL server, not
  // a Kubernetes pod resolvable by `runtime_name`, so the ephemeral notebook and
  // document surfaces cannot bind their kernel through the runtimes pod lookup.
  // Instead we read the live sandbox Jupyter endpoint from `/health/startup`
  // and pass it as an explicit override so the surfaces connect a service
  // manager straight to the sandbox kernel. This is what makes the surfaces
  // actually render and the chat header's kernel indicator reflect the sandbox
  // kernel (rather than the browser/Pyodide placeholder).
  const [sandboxRuntimeOverride, setSandboxRuntimeOverride] = useState<
    EphemeralRuntimeOverride | undefined
  >(undefined);
  // Environment name shown in the chat header's kernel indicator details, so
  // it reads e.g. "Local Agent Sandbox (python3)" instead of the indicator's
  // generic "browser-runtime" placeholder once the local sandbox is bound.
  const [sandboxEnvironmentName, setSandboxEnvironmentName] = useState<
    string | undefined
  >(undefined);
  useEffect(() => {
    const selected = String(selectedAgentId || '').trim();
    if (step !== 'chat' || !selected || selected === 'default') {
      setSandboxRuntimeOverride(undefined);
      setSandboxEnvironmentName(undefined);
      return;
    }

    // Fast path: in node-local dev the agent's Jupyter sandbox is a LOCAL
    // server whose URL/token are known up front (VITE_JUPYTER_SANDBOX_URL).
    // Bind the ephemeral surfaces straight to it — no /health/startup polling,
    // no proxy, no tunnel — mirroring NotebookAgentExample.
    if (LOCAL_JUPYTER_SANDBOX?.baseUrl) {
      setSandboxEnvironmentName('Local Agent Sandbox');
      setSandboxRuntimeOverride(prev => {
        if (
          prev?.baseUrl === LOCAL_JUPYTER_SANDBOX.baseUrl &&
          (prev?.token || '') === (LOCAL_JUPYTER_SANDBOX.token || '')
        ) {
          return prev;
        }
        return {
          baseUrl: LOCAL_JUPYTER_SANDBOX.baseUrl,
          token: LOCAL_JUPYTER_SANDBOX.token || undefined,
          runtimeName: 'agent-node-sandbox',
        };
      });
      return;
    }

    let cancelled = false;
    let intervalId: number | null = null;

    const stopPolling = () => {
      if (intervalId !== null) {
        window.clearInterval(intervalId);
        intervalId = null;
      }
    };

    const poll = async () => {
      try {
        // The node names its sandbox's Jupyter token to a caller it knows,
        // or to a page on its own machine: the surfaces bind without it
        // when it is not named.
        const resp = await fetch(`${AGENT_RUNTIMES_BASE_URL}/health/startup`, {
          headers: nodeAuthHeaders(),
        });
        if (!resp.ok) {
          return;
        }
        const payload = await resp.json();
        const sandbox = payload?.sandbox;
        const jupyterUrl = String(sandbox?.jupyter_url || '').trim();
        if (sandbox?.variant !== 'jupyter-server' || !jupyterUrl) {
          return;
        }
        const jupyterToken = String(sandbox?.jupyter_token || '').trim();
        if (cancelled) {
          return;
        }
        const kernelName = String(sandbox?.kernel_name || '').trim();
        setSandboxEnvironmentName(
          kernelName
            ? `Local Agent Sandbox (${kernelName})`
            : 'Local Agent Sandbox',
        );
        setSandboxRuntimeOverride(prev => {
          if (
            prev?.baseUrl === jupyterUrl &&
            (prev?.token || '') === jupyterToken
          ) {
            return prev;
          }
          return {
            baseUrl: jupyterUrl,
            token: jupyterToken || undefined,
            runtimeName: 'agent-node-sandbox',
          };
        });
        // Endpoint resolved — stop the fast poll.
        stopPolling();
      } catch {
        // Sandbox not ready yet; keep polling.
      }
    };

    void poll();
    intervalId = window.setInterval(() => {
      void poll();
    }, 2000);

    return () => {
      cancelled = true;
      stopPolling();
    };
  }, [step, selectedAgentId]);

  // ── Agent spec info for the chat header (title/description/suggestions) ──
  // Mirrors the `ui` runtime chat view: the chat header shows the agent spec's
  // display name and welcome message, and the empty state offers the spec's
  // suggested prompts. The node-local agent is launched from a library spec
  // whose id is used as the agent id (see AgentNodeGallery `launch`), so the
  // spec is looked up by that same id via `GET /api/v1/runtime-agents/library/{id}`.
  const [agentSpecInfo, setAgentSpecInfo] = useState<{
    name?: string;
    description?: string;
    welcomeMessage?: string;
    suggestions?: { text: string; summary?: string }[];
  } | null>(null);
  useEffect(() => {
    const agentId = String(selectedAgentId || '').trim();
    if (step !== 'chat' || !agentId || agentId === 'default') {
      setAgentSpecInfo(null);
      return;
    }
    let cancelled = false;
    (async () => {
      try {
        const resp = await fetch(
          `${AGENT_RUNTIMES_BASE_URL}/api/v1/runtime-agents/library/${encodeURIComponent(agentId)}`,
          {
            headers: token ? { Authorization: `Bearer ${token}` } : undefined,
          },
        );
        if (!resp.ok) {
          if (!cancelled) {
            setAgentSpecInfo(null);
          }
          return;
        }
        const spec = await resp.json().catch(() => null);
        if (cancelled || !spec) {
          return;
        }
        setAgentSpecInfo({
          name: typeof spec.name === 'string' ? spec.name : undefined,
          description:
            typeof spec.description === 'string' ? spec.description : undefined,
          welcomeMessage:
            typeof spec.welcomeMessage === 'string'
              ? spec.welcomeMessage
              : typeof spec.welcome_message === 'string'
                ? spec.welcome_message
                : undefined,
          /*
           * Either shape, because this reads a spec off a running node.
           *
           * A node may have been launched from an older catalogue, where a
           * suggestion was a bare string. Filtering to strings — which is what
           * this did — silently emptied the list the moment the catalogue
           * started sending the mapping form, and an empty state with no
           * openers looks like an agent with nothing to offer.
           */
          suggestions: Array.isArray(spec.suggestions)
            ? (spec.suggestions as unknown[])
                .map(item => {
                  if (typeof item === 'string') {
                    return { text: item };
                  }
                  const entry = item as { text?: unknown; summary?: unknown };
                  return {
                    text: typeof entry?.text === 'string' ? entry.text : '',
                    // The label, when the spec gave one shorter than the text.
                    summary:
                      typeof entry?.summary === 'string'
                        ? entry.summary
                        : undefined,
                  };
                })
                .filter(entry => !!entry.text)
            : undefined,
        });
      } catch {
        if (!cancelled) {
          setAgentSpecInfo(null);
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [step, selectedAgentId, token]);

  const chatTitle = agentSpecInfo?.name || 'Agent Node Chat';
  const chatDescription =
    agentSpecInfo?.welcomeMessage ||
    agentSpecInfo?.description ||
    'Node-local chat';
  const chatSuggestions: Suggestion[] | undefined =
    agentSpecInfo?.suggestions && agentSpecInfo.suggestions.length > 0
      ? agentSpecInfo.suggestions.map(s => ({
          title: s.summary ?? s.text,
          message: s.text,
        }))
      : undefined;

  type BannerKind = 'success' | 'info' | 'warning' | 'error';
  type BannerState = { id: number; kind: BannerKind; message: string };
  const [banner, setBanner] = useState<BannerState | null>(null);
  const bannerTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const showBanner = useCallback((kind: BannerKind, message: string) => {
    if (bannerTimerRef.current) {
      clearTimeout(bannerTimerRef.current);
      bannerTimerRef.current = null;
    }
    const id = Date.now();
    setBanner({ id, kind, message });
    const duration = kind === 'error' ? 6000 : 3500;
    bannerTimerRef.current = setTimeout(() => {
      setBanner(current => (current && current.id === id ? null : current));
      bannerTimerRef.current = null;
    }, duration);
  }, []);
  useEffect(() => {
    return () => {
      if (bannerTimerRef.current) {
        clearTimeout(bannerTimerRef.current);
      }
    };
  }, []);

  const pushCredentials = useCallback(
    (authToken: string | null, payloadToken: string | null = authToken) => {
      const runtimesUrl = resolveRuntimesUrl();

      const headers: Record<string, string> = {
        'Content-Type': 'application/json',
      };
      if (authToken) {
        headers.Authorization = `Bearer ${authToken}`;
      }

      return fetch(`${AGENT_RUNTIMES_BASE_URL}/api/v1/agent-node/credentials`, {
        method: 'POST',
        headers,
        body: JSON.stringify({
          token: payloadToken || null,
          runtimes_url: payloadToken ? runtimesUrl : null,
        }),
      });
    },
    [],
  );

  // A token that IAM no longer accepts ends the session, here and now.
  //
  // The billing entity selector reads the signed-in user from the core IAM
  // store, which this page fills by asking IAM `whoami` with the node's token.
  // When that call fails the core store logs its user out while the node's own
  // token stays. A token past its `exp` is signed out at once; one that IAM
  // rejects is retried briefly (a plane still starting), then signed out too.
  const [identityAttempt, setIdentityAttempt] = useState(0);
  const expireSession = useCallback(
    (why: string) => {
      showBanner('info', `${why} Please sign in again.`);
      setAutoBootstrapDisabled(true);
      setDisableAutoBootstrap(true);
      void pushCredentials(token, null).catch(() => {
        // Best-effort; local state is signed out regardless.
      });
      clearAuth();
      setStep('auth');
    },
    [token, showBanner, pushCredentials, clearAuth],
  );
  useEffect(() => {
    if (!token || iamUser) {
      return;
    }
    if (isJwtExpired(token)) {
      expireSession('Your session has expired.');
      return;
    }
    let cancelled = false;
    const attempt = identityAttempt;
    const timer = window.setTimeout(
      async () => {
        try {
          const api = coreState.iamStore.getState() as any;
          await api.refreshUserByToken(token);
        } catch {
          // Decided below, on whether a user arrived.
        }
        if (cancelled) {
          return;
        }
        if (coreState.iamStore.getState().user) {
          return;
        }
        if (attempt >= 2) {
          expireSession(`${resolveIamUrl()} did not recognise your session.`);
        } else {
          setIdentityAttempt(n => n + 1);
        }
      },
      attempt === 0 ? 1500 : 4000,
    );
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [token, iamUser, identityAttempt, expireSession]);

  // Refs kept in sync with state so the BillingEntitySelect callbacks
  // (passed via stable identities) can read the latest values without
  // being re-created on every render — re-created callbacks made
  // BillingEntitySelect re-fire onAccountsResolved and trigger an
  // infinite setState loop.
  const configurationRef = useRef(configuration);
  useEffect(() => {
    configurationRef.current = configuration;
  }, [configuration]);
  const iamUserRef = useRef(iamUser);
  useEffect(() => {
    iamUserRef.current = iamUser;
  }, [iamUser]);

  const handleBillingEntityChange = useCallback((uid: string) => {
    setConfiguration(prev => ({ ...prev, billing_entity_uid: uid }));
  }, []);

  const handleSelectedAccountChange = useCallback(
    (account: BillingEntity | undefined) => {
      setSelectedBillingEntity(account);
      setConfiguration(prev => ({
        ...prev,
        billing_entity_type: account?.accountType,
        billing_entity_handle: account?.accountHandle,
      }));
    },
    [],
  );

  const handleAccountsResolved = useCallback(
    (_state: {
      accounts: BillingEntity[];
      eligibleAccounts: BillingEntity[];
      isLoading: boolean;
      hasEligibleAccount: boolean;
    }) => {
      // BillingEntitySelect persists the chosen account in a cookie and
      // falls back to the personal account when none is stored, so the node
      // no longer needs to force an organization default here.
    },
    [],
  );

  const handleSharingInlineClose = useCallback(() => {
    // Inline mode has no close action, but the prop is required.
  }, []);

  // The node's configuration, read again whenever the caller changes (a
  // sign-in, a bootstrap, a sign-out). Loaded only once a read succeeded:
  // a refused or failed read leaves the defaults on screen but not loaded,
  // so nothing saves them over the configuration the node keeps. A read
  // made for an earlier caller is dropped when it answers late.
  useEffect(() => {
    const controller = new AbortController();
    setConfigurationLoaded(false);
    const load = async () => {
      try {
        const response = await fetch(
          `${AGENT_RUNTIMES_BASE_URL}/api/v1/agent-node/configuration`,
          { headers: nodeAuthHeaders(), signal: controller.signal },
        );
        if (!response.ok || controller.signal.aborted) {
          return;
        }
        const payload = await response.json();
        if (controller.signal.aborted) {
          return;
        }
        const loadedConfiguration = {
          ...DEFAULT_CONFIGURATION,
          ...(payload?.configuration || {}),
        };
        setConfiguration(loadedConfiguration);
        if (loadedConfiguration.active_agent_id) {
          setSelectedAgentId(loadedConfiguration.active_agent_id);
        }
        setConfigurationLoaded(true);
      } catch {
        // Not loaded: a later caller reads again.
      }
    };
    load();
    return () => controller.abort();
  }, [token, nodeAuthHeaders]);

  useEffect(() => {
    const controller = new AbortController();
    const loadInferenceProvider = async () => {
      try {
        const response = await fetch(
          `${AGENT_RUNTIMES_BASE_URL}/api/v1/configure/inference/provider`,
          { headers: nodeAuthHeaders(), signal: controller.signal },
        );
        if (!response.ok || controller.signal.aborted) {
          return;
        }
        const payload = await response.json();
        if (controller.signal.aborted) {
          return;
        }
        const provider = payload?.provider;
        if (provider === 'local' || provider === 'datalayer') {
          setInferenceProvider(provider);
        }
      } catch {
        // Ignore initial-load failures in local development.
      }
    };
    loadInferenceProvider();
    return () => controller.abort();
  }, [token, nodeAuthHeaders]);

  useEffect(() => {
    if (inferenceProvider !== 'datalayer') {
      setInferenceModels([]);
      setInferenceModelsNote(null);
      return;
    }
    // The runtime's answer, as it had it from ai-inference: no list of its
    // own when that answer is empty or did not come — the sentence says why.
    const controller = new AbortController();
    const loadInferenceModels = async () => {
      try {
        const response = await fetch(
          `${AGENT_RUNTIMES_BASE_URL}/api/v1/configure/inference/models`,
          { headers: nodeAuthHeaders(), signal: controller.signal },
        );
        if (controller.signal.aborted) {
          return;
        }
        if (!response.ok) {
          setInferenceModels([]);
          setInferenceModelsNote(
            `The runtime did not list its models (${response.status}).`,
          );
          return;
        }
        const payload: InferenceModelResponse = await response.json();
        if (controller.signal.aborted) {
          return;
        }
        setInferenceModels(
          Array.isArray(payload.models) ? payload.models.filter(Boolean) : [],
        );
        setInferenceModelsNote(payload.note ?? null);
      } catch (error) {
        if (controller.signal.aborted) {
          return;
        }
        setInferenceModels([]);
        setInferenceModelsNote(
          `The runtime did not list its models (${String(error)}).`,
        );
      }
    };
    loadInferenceModels();
    return () => controller.abort();
  }, [inferenceProvider, token, nodeAuthHeaders]);

  // If the container was started with DATALAYER_API_KEY, the backend exchanges
  // it for a session token via /auth/bootstrap so the UI can skip sign-in.
  useEffect(() => {
    if (token) {
      return;
    }
    if (disableAutoBootstrap) {
      return;
    }
    let cancelled = false;
    (async () => {
      try {
        const resp = await fetch(
          `${AGENT_RUNTIMES_BASE_URL}/api/v1/agent-node/auth/bootstrap`,
        );
        if (!resp.ok) {
          return;
        }
        const data = await resp.json().catch(() => ({}));
        if (cancelled) {
          return;
        }
        if (data?.has_key && data?.token) {
          setAuth(String(data.token), String(data.handle || 'api-key-user'));
          setStep('gallery');
        }
      } catch {
        // Best-effort; fall back to the sign-in screen.
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [token, setAuth, disableAutoBootstrap]);

  // Push the authenticated user's bearer token + runtimes base URL to the
  // local Agent Node backend so the background sync can register the node
  // and start sending heartbeats/health to the central runtimes service.
  useEffect(() => {
    if (!token) {
      return;
    }
    pushCredentials(token, token).catch(() => {
      // Best-effort; backend may not be reachable in some local setups.
    });
  }, [token, pushCredentials]);

  // Before paint, and before any child effect: children fetch runtimes and
  // the like in their own effects, and a parent's layout effect runs first.
  // Seeded in a plain effect behind a dynamic import, as this used to be,
  // the first round of requests went to the core store's *default* URLs —
  // production — and came back 401 against a local token before the local
  // plane was even named.
  useLayoutEffect(() => {
    Promise.resolve(coreState).then(({ iamStore, coreStore }) => {
      const iamUrl = resolveIamUrl();
      const runtimesUrl = resolveRuntimesUrl();
      const aiInferenceUrl =
        getConfigUrlFromDocument('aiInferenceUrl') ||
        (import.meta as any).env?.VITE_DATALAYER_AI_INFERENCE_URL ||
        'https://run1.datalayer.run';
      const aiAgentsUrl =
        getConfigUrlFromDocument('aiAgentsUrl') ||
        (import.meta as any).env?.VITE_DATALAYER_AI_AGENTS_URL ||
        'https://run1.datalayer.run';
      const datalayerMcpServerUrl =
        getConfigUrlFromDocument('datalayerMcpServerUrl') ||
        (import.meta as any).env?.VITE_DATALAYER_MCP_SERVER_URL ||
        'https://mcp.datalayer.run/mcp';
      // Seed all per-service URLs to match the main UI login behavior.
      const coreApi = coreStore.getState() as any;
      const prevCfg = coreApi.configuration ?? {};
      const urls = {
        iamUrl: iamUrl,
        runtimesUrl,
        spacerUrl: iamUrl,
        libraryUrl: iamUrl,
        aiAgentsUrl,
        aiInferenceUrl: aiInferenceUrl,
        datalayerMcpServerUrl,
        otelUrl: iamUrl,
        growthUrl: iamUrl,
        successUrl: iamUrl,
        supportUrl: iamUrl,
      };
      if (typeof coreApi.setConfiguration === 'function') {
        coreApi.setConfiguration({ ...prevCfg, ...urls });
      } else {
        coreStore.setState((s: any) => ({
          configuration: { ...(s.configuration || {}), ...urls },
        }));
      }

      const api = iamStore.getState() as any;
      iamStore.setState({ token: tokenForCore, iamUrl } as any);
      if (tokenForCore && typeof api.refreshUserByToken === 'function') {
        void Promise.resolve(api.refreshUserByToken(tokenForCore)).then(() => {
          queryClient.invalidateQueries({ queryKey: ['organizations'] });
          queryClient.invalidateQueries({ queryKey: ['subscription'] });
        });
      }
    });
  }, [tokenForCore, queryClient]);

  useEffect(() => {
    if (!token && step !== 'auth') {
      setStep('auth');
    }
  }, [token, step]);

  useEffect(() => {
    if (!token || !String(configuration.active_agent_id || '').trim()) {
      setIsActiveAgentRunning(false);
    }
  }, [token, configuration.active_agent_id]);

  useEffect(() => {
    if (!token || !configurationLoaded) {
      return;
    }
    const activeAgentId = (configuration.active_agent_id || '').trim();
    if (!activeAgentId) {
      return;
    }
    const restoreKey = `${activeAgentId}`;
    if (chatRestoreAttemptRef.current === restoreKey) {
      return;
    }
    chatRestoreAttemptRef.current = restoreKey;
    let cancelled = false;
    (async () => {
      try {
        const response = await fetch(
          `${AGENT_RUNTIMES_BASE_URL}/api/v1/runtime-agents`,
          {
            headers: {
              Authorization: `Bearer ${token}`,
            },
          },
        );
        if (!response.ok) {
          return;
        }
        const payload = await response.json().catch(() => null);
        if (cancelled) {
          return;
        }
        const agents: Array<Record<string, any>> = Array.isArray(payload)
          ? payload
          : payload?.agents || payload?.items || [];
        const running = agents.some(agent => {
          const id = String(agent?.agent_id || agent?.id || '').trim();
          return id === activeAgentId;
        });
        setIsActiveAgentRunning(running);
        if (running) {
          setSelectedAgentId(activeAgentId);
          setConfiguration(prev =>
            prev.mode === 'private' ? prev : { ...prev, mode: 'private' },
          );
          setStep('chat');
        } else if (selectedAgentId === activeAgentId) {
          setSelectedAgentId('default');
        }
      } catch {
        setIsActiveAgentRunning(false);
        // Best-effort restore only.
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [
    token,
    configurationLoaded,
    configuration.active_agent_id,
    selectedAgentId,
  ]);

  // Keep "is the active agent running" true to life.
  //
  // The restore effect above decides that once, when the page loads, so that
  // it can send the reader to the chat once and not on every tick. But the
  // answer changes: an agent launched later from the gallery, by another tab,
  // or through the API (the SaaS, say) enables the header's Chat, as the
  // gallery — which refetches — shows the agent as active.
  useEffect(() => {
    if (!token || !configurationLoaded) {
      return;
    }
    const activeAgentId = (configuration.active_agent_id || '').trim();
    if (!activeAgentId) {
      setIsActiveAgentRunning(false);
      return;
    }
    let cancelled = false;
    const check = async () => {
      try {
        const response = await fetch(
          `${AGENT_RUNTIMES_BASE_URL}/api/v1/runtime-agents`,
          { headers: { Authorization: `Bearer ${token}` } },
        );
        if (!response.ok || cancelled) {
          return;
        }
        const payload = await response.json().catch(() => null);
        if (cancelled) {
          return;
        }
        const agents: Array<Record<string, any>> = Array.isArray(payload)
          ? payload
          : payload?.agents || payload?.items || [];
        const active = agents.find(agent => {
          const id = String(agent?.agent_id || agent?.id || '').trim();
          return id === activeAgentId;
        });
        setIsActiveAgentRunning(Boolean(active));
        if (active) {
          setActiveAgentProtocol(normalizeChatProtocol(active.transport));
        }
      } catch {
        // Leave the last known answer; the next tick asks again.
      }
    };
    void check();
    const timer = window.setInterval(() => void check(), 10_000);
    const onFocus = () => void check();
    window.addEventListener('focus', onFocus);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
      window.removeEventListener('focus', onFocus);
    };
  }, [token, configurationLoaded, configuration.active_agent_id]);

  useEffect(() => {
    // If a persisted session is already authenticated on first load,
    // skip the auth screen and land on the agents gallery.
    if (token && step === 'auth') {
      setStep('gallery');
    }
  }, [token, step]);

  useEffect(() => {
    if (step === 'chat' && configuration.mode !== 'private') {
      setStep('config');
    }
  }, [step, configuration.mode]);

  useEffect(() => {
    if (step === 'chat' && !hasActiveAgent) {
      setStep('gallery');
    }
  }, [step, hasActiveAgent]);

  useEffect(() => {
    if (step === 'chat' && isSaasOnlyChat) {
      setStep('gallery');
    }
  }, [step, isSaasOnlyChat]);

  const handleSignIn = (newToken: string, handle: string) => {
    setAutoBootstrapDisabled(false);
    setDisableAutoBootstrap(false);
    setAuth(newToken, handle);
    setStep('gallery');
  };

  // API keys are exchanged for a session token before login so billing and
  // plans endpoints (/api/iam/v1/plans/*) resolve the correct paid plan.
  const handleApiKeySignIn = async (apiKey: string) => {
    const iamUrl = resolveIamUrl();
    try {
      const resp = await fetch(`${iamUrl}/api/iam/v1/login`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ token: apiKey }),
      });
      const data = await resp.json().catch(() => ({}));
      if (resp.ok && data?.success && data?.token) {
        const sessionToken = String(data.token);
        const userHandle =
          (data.user && (data.user.handle_s || data.user.handle)) ||
          'api-key-user';
        handleSignIn(sessionToken, String(userHandle));
      }
    } catch {
      // Keep the user on auth screen when key exchange fails.
    }
  };

  const handleSignOut = () => {
    // Persist the signed-out intent so a refresh does not re-bootstrap the
    // session from the env-supplied DATALAYER_API_KEY.
    setAutoBootstrapDisabled(true);
    setDisableAutoBootstrap(true);
    // Clear backend fallback credentials while still authenticated.
    void pushCredentials(token, null).catch(() => {
      // Best-effort; if this fails, local state is still signed out.
    });
    clearAuth();
    setStep('auth');
  };

  const saveConfiguration = async () => {
    // Nothing is saved before the node's own configuration was read: the
    // defaults on screen would replace it.
    if (!configurationLoaded) {
      const message =
        'The node configuration has not been read yet: sign in, then save.';
      setError(message);
      showBanner('error', message);
      return;
    }
    setIsSaving(true);
    setError(null);
    try {
      const inferenceResponse = await fetch(
        `${AGENT_RUNTIMES_BASE_URL}/api/v1/configure/inference/provider`,
        {
          method: 'PUT',
          headers: {
            'Content-Type': 'application/json',
            ...nodeAuthHeaders(),
          },
          body: JSON.stringify({ provider: inferenceProvider }),
        },
      );
      if (!inferenceResponse.ok) {
        throw new Error(
          `Failed to save inference provider (${inferenceResponse.status})`,
        );
      }

      const nextConfiguration = { ...configuration };
      const response = await fetch(
        `${AGENT_RUNTIMES_BASE_URL}/api/v1/agent-node/configuration`,
        {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            ...nodeAuthHeaders(),
          },
          body: JSON.stringify(nextConfiguration),
        },
      );
      if (!response.ok) {
        throw new Error(`Failed to save configuration (${response.status})`);
      }
      const payload = await response.json().catch(() => null);
      const saved = {
        ...nextConfiguration,
        ...(payload?.configuration || {}),
      };
      setConfiguration(saved);
      if (saved.active_agent_id) {
        setSelectedAgentId(saved.active_agent_id);
      }
      showBanner('success', 'Agent Node configuration saved.');
      if (saved.mode === 'private') {
        setStep('gallery');
      }
    } catch (reason: any) {
      const message = reason?.message || 'Unable to save configuration.';
      setError(message);
      showBanner('error', message);
    } finally {
      setIsSaving(false);
    }
  };

  const isStepEnabled = (nextStep: Step) => {
    if (nextStep === 'auth') return true;
    if (!token) return false;
    if (nextStep === 'gallery') return true;
    if (nextStep === 'chat') {
      return (
        configuration.mode === 'private' && hasActiveAgent && !isSaasOnlyChat
      );
    }
    return true;
  };

  const StepEntry = ({
    entryStep,
    label,
    leadingVisual,
  }: {
    entryStep: Step;
    label: string;
    leadingVisual?: ComponentType<any>;
  }) => {
    const enabled = isStepEnabled(entryStep);
    const active = step === entryStep;

    return (
      <Button
        size="small"
        variant="invisible"
        leadingVisual={leadingVisual}
        disabled={!enabled}
        sx={{
          fontWeight: active ? 'bold' : 'normal',
          textDecoration: 'none',
          opacity: enabled ? 1 : 0.5,
          color: 'fg.default',
        }}
        onClick={() => {
          if (enabled) {
            setStep(entryStep);
          }
        }}
      >
        {label}
      </Button>
    );
  };

  return (
    <DatalayerThemeProvider
      colorMode={colorMode}
      theme={cfg.primerTheme}
      themeStyles={cfg.themeStyles}
    >
      <Box minHeight="100vh" bg="canvas.default" color="fg.default">
        <PageLayout
          containerWidth="full"
          padding="normal"
          sx={{ bg: 'canvas.default', color: 'fg.default' }}
          style={{ minHeight: '100vh', overflow: 'visible' }}
        >
          <PageLayout.Header>
            <PageHeader>
              <PageHeader.TitleArea>
                <PageHeader.Title>
                  <Box
                    as="a"
                    href="https://datalayer.ai"
                    target="_blank"
                    rel="noopener noreferrer"
                    aria-label="Open Datalayer website"
                    display="inline-flex"
                    alignItems="center"
                  >
                    <DatalayerLogoText
                      size={24}
                      inverse
                      variant={themeVariant}
                      colorMode={colorMode}
                      primaryColor={logoColors.primary}
                      secondaryColor={logoColors.secondary}
                      textColor={logoColors.textColor}
                      primaryGradient={logoColors.primaryGradient}
                      secondaryGradient={logoColors.secondaryGradient}
                      gradient={true}
                    />
                  </Box>
                </PageHeader.Title>
              </PageHeader.TitleArea>
              <PageHeader.Actions>
                <Box
                  display="flex"
                  alignItems="center"
                  gap={2}
                  fontSize={2}
                  lineHeight="22px"
                >
                  {token && (
                    <>
                      <StepEntry
                        entryStep="chat"
                        label="Chat"
                        leadingVisual={CommentIcon}
                      />
                      <StepEntry
                        entryStep="gallery"
                        label="Agents"
                        leadingVisual={AiAgentIcon}
                      />
                      <StepEntry
                        entryStep="config"
                        label="Configuration"
                        leadingVisual={GearIcon}
                      />
                    </>
                  )}
                  {!token ? null : (
                    <>
                      <StepEntry
                        entryStep="profile"
                        label="Profile"
                        leadingVisual={PersonIcon}
                      />
                      <Button
                        size="small"
                        variant="invisible"
                        onClick={handleSignOut}
                        leadingVisual={SignOutIcon}
                        sx={{ color: 'fg.default' }}
                      >
                        Sign out
                      </Button>
                    </>
                  )}
                  <AppearanceMenu
                    colorMode={colorMode}
                    themeVariant={themeVariant}
                    onColorModeChange={setColorMode}
                    onThemeChange={nextTheme => setTheme(nextTheme, false)}
                    shape="circle"
                  />
                </Box>
              </PageHeader.Actions>
            </PageHeader>
          </PageLayout.Header>

          <PageLayout.Content>
            <Box
              aria-live="polite"
              position="fixed"
              top={0}
              left={0}
              right={0}
              zIndex={1000}
              pointerEvents="none"
              display="flex"
              justifyContent="stretch"
            >
              <Box
                role={banner?.kind === 'error' ? 'alert' : 'status'}
                pointerEvents={banner ? 'auto' : 'none'}
                width="100%"
                px={4}
                py={4}
                borderRadius={0}
                borderBottom="1px solid"
                borderColor={
                  banner?.kind === 'error'
                    ? 'danger.emphasis'
                    : banner?.kind === 'warning'
                      ? 'attention.emphasis'
                      : banner?.kind === 'success'
                        ? 'success.emphasis'
                        : 'accent.emphasis'
                }
                bg={
                  banner?.kind === 'error'
                    ? 'danger.subtle'
                    : banner?.kind === 'warning'
                      ? 'attention.subtle'
                      : banner?.kind === 'success'
                        ? 'success.subtle'
                        : 'accent.subtle'
                }
                color="fg.default"
                boxShadow={banner ? '0 4px 16px rgba(0, 0, 0, 0.12)' : 'none'}
                opacity={banner ? 1 : 0}
                transform={banner ? 'translateY(0)' : 'translateY(-100%)'}
                transition={
                  banner
                    ? 'opacity 600ms ease, transform 700ms cubic-bezier(0.16, 1, 0.3, 1)'
                    : 'opacity 250ms ease, transform 350ms cubic-bezier(0.16, 1, 0.3, 1)'
                }
                textAlign="center"
              >
                <Text sx={{ fontSize: 3, fontWeight: 'bold' }}>
                  {banner?.message ?? ''}
                </Text>
              </Box>
            </Box>
            {!token && (
              <Box mb={3}>
                <Box display="flex" alignItems="center" gap={2} mb={1}>
                  <Box color="fg.muted" display="inline-flex">
                    <KeyAsteriskIcon size={18} />
                  </Box>
                  <Heading sx={{ fontSize: 3, m: 0 }}>Agent Node</Heading>
                </Box>
                <Text sx={{ color: 'fg.muted' }}>
                  Authenticate, configure Private/Shared/Sleep mode, then chat
                  from this node.
                </Text>
              </Box>
            )}

            {step === 'auth' && (
              <Box
                border="1px solid"
                borderColor="border.default"
                borderTop="3px solid"
                borderTopColor={cfg.brandColor}
                borderRadius={2}
                p={4}
                backgroundImage={`linear-gradient(135deg, ${authGradient.from}1A 0%, ${authGradient.to}1A 100%)`}
              >
                <Box
                  maxWidth={640}
                  mx="auto"
                  sx={{
                    // SignInSimple renders a full-height shell; scope overrides
                    // here so the auth view inherits this page layout/theme.
                    '& > div': {
                      height: 'auto',
                      minHeight: 0,
                      bg: 'transparent',
                      py: 0,
                    },
                    '& > div > div': {
                      width: '100%',
                      bg: 'canvas.default',
                      border: '1px solid',
                      borderColor: `${cfg.brandColor}66`,
                      boxShadow: `0 0 0 1px ${cfg.brandColor}2B`,
                      borderRadius: 2,
                      px: [3, 4],
                      py: [3, 4],
                    },
                    '& h2, & h3': {
                      color: cfg.brandColor,
                    },
                  }}
                >
                  <SignInSimple
                    loginUrl={signInLoginUrl}
                    onSignIn={handleSignIn}
                    onApiKeySignIn={handleApiKeySignIn}
                    title="Agent Node"
                    description="Sign in to configure node settings and run authenticated chat sessions."
                    leadingIcon={
                      <Box color={cfg.brandColor} display="inline-flex">
                        <HomeIcon size={24} />
                      </Box>
                    }
                  />
                </Box>
              </Box>
            )}

            {step === 'config' && (
              <Box
                border="1px solid"
                borderColor="border.default"
                borderRadius={2}
                p={3}
                display="flex"
                flexDirection="column"
                gap={3}
              >
                <Box
                  display="grid"
                  gridTemplateColumns={['1fr', null, '1fr 1fr']}
                  gap={4}
                  alignItems="start"
                >
                  <Box display="flex" flexDirection="column" gap={3}>
                    <Box
                      border="1px solid"
                      borderColor="border.default"
                      borderRadius={2}
                      p={3}
                    >
                      <Heading sx={{ fontSize: 2, m: 0, mb: 2 }}>Mode</Heading>
                      <Box
                        display="grid"
                        gridTemplateColumns="repeat(3, 1fr)"
                        gap={3}
                      >
                        {MODE_CARDS.map(card => {
                          const isSelected = configuration.mode === card.mode;
                          const Icon = card.Icon;
                          return (
                            <Box
                              key={card.mode}
                              as="button"
                              type="button"
                              onClick={() =>
                                setConfiguration(prev => ({
                                  ...prev,
                                  mode: card.mode,
                                }))
                              }
                              aria-pressed={isSelected}
                              textAlign="left"
                              cursor="pointer"
                              display="flex"
                              flexDirection="column"
                              gap={2}
                              p={3}
                              borderRadius={2}
                              border="1px solid"
                              borderColor={
                                isSelected ? cfg.brandColor : 'border.default'
                              }
                              bg={
                                isSelected ? 'canvas.subtle' : 'canvas.default'
                              }
                              color="fg.default"
                              boxShadow={
                                isSelected
                                  ? `0 0 0 1px ${cfg.brandColor}`
                                  : 'none'
                              }
                              hover={{ borderColor: cfg.brandColor }}
                            >
                              <Box
                                display="flex"
                                alignItems="center"
                                gap={2}
                                color={
                                  isSelected ? cfg.brandColor : 'fg.default'
                                }
                              >
                                <Icon size={20} />
                                <Text sx={{ fontWeight: 'bold' }}>
                                  {card.name}
                                </Text>
                              </Box>
                              <Text sx={{ color: 'fg.muted', fontSize: 1 }}>
                                {card.description}
                              </Text>
                            </Box>
                          );
                        })}
                      </Box>
                    </Box>

                    <Box
                      border="1px solid"
                      borderColor="border.default"
                      borderRadius={2}
                      p={3}
                    >
                      <Heading sx={{ fontSize: 2, m: 0, mb: 2 }}>
                        Inference
                      </Heading>
                      <Text sx={{ color: 'fg.muted', fontSize: 1, mb: 2 }}>
                        Used inference provider for newly launched agent
                        sessions.
                      </Text>
                      <Box
                        display="flex"
                        gap={2}
                        flexWrap="wrap"
                        mb={inferenceProvider === 'datalayer' ? 2 : 0}
                      >
                        <Button
                          size="small"
                          variant={
                            inferenceProvider === 'local'
                              ? 'primary'
                              : 'default'
                          }
                          onClick={() => setInferenceProvider('local')}
                        >
                          local
                        </Button>
                        <Button
                          size="small"
                          variant={
                            inferenceProvider === 'datalayer'
                              ? 'primary'
                              : 'default'
                          }
                          onClick={() => setInferenceProvider('datalayer')}
                        >
                          datalayer
                        </Button>
                      </Box>
                      {inferenceProvider === 'datalayer' && (
                        <Box
                          border="1px solid"
                          borderColor="border.default"
                          borderRadius={2}
                          p={2}
                          bg="canvas.subtle"
                          display="flex"
                          flexDirection="column"
                          gap={1}
                        >
                          <Text sx={{ fontSize: 1, color: 'fg.muted' }}>
                            Models ai-inference serves
                          </Text>
                          {inferenceModels.length === 0 ? (
                            <Text sx={{ fontSize: 1, color: 'fg.muted' }}>
                              {inferenceModelsNote ??
                                'The runtime has not said which models ai-inference serves.'}
                            </Text>
                          ) : (
                            <ActionMenu>
                              <ActionMenu.Button>
                                {inferenceModels.length === 1
                                  ? inferenceModels[0]
                                  : `${inferenceModels.length} models`}
                              </ActionMenu.Button>
                              <ActionMenu.Overlay width="large">
                                <ActionList>
                                  {inferenceModels.map(model => (
                                    <ActionList.Item
                                      key={model}
                                      inactiveText="Selection is locked"
                                    >
                                      {model}
                                    </ActionList.Item>
                                  ))}
                                </ActionList>
                              </ActionMenu.Overlay>
                            </ActionMenu>
                          )}
                        </Box>
                      )}
                    </Box>

                    {iamUser ? (
                      <Box
                        border="1px solid"
                        borderColor="border.default"
                        borderRadius={2}
                        p={3}
                      >
                        <Heading sx={{ fontSize: 2, m: 0, mb: 2 }}>
                          Billing Entity
                        </Heading>
                        <BillingEntitySelect
                          value={configuration.billing_entity_uid || ''}
                          onChange={handleBillingEntityChange}
                          onSelectedAccountChange={handleSelectedAccountChange}
                          onAccountsResolved={handleAccountsResolved}
                        />
                      </Box>
                    ) : (
                      <Box
                        border="1px solid"
                        borderColor="border.default"
                        borderRadius={2}
                        p={3}
                      >
                        <Heading sx={{ fontSize: 2, m: 0, mb: 2 }}>
                          Billing Entity
                        </Heading>
                        <Box display="flex" alignItems="center" gap={2}>
                          <Spinner size="small" />
                          <Text sx={{ color: 'fg.muted', fontSize: 1 }}>
                            Loading billing entities...
                          </Text>
                        </Box>
                      </Box>
                    )}
                  </Box>

                  <Box display="flex" flexDirection="column" gap={2}>
                    <Box
                      border="1px solid"
                      borderColor="border.default"
                      borderRadius={2}
                      p={3}
                    >
                      <Heading sx={{ fontSize: 2, m: 0, mb: 2 }}>Share</Heading>
                      <ShareAccessComponent
                        isOpen
                        displayMode="inline"
                        requestUrl={`${AGENT_RUNTIMES_BASE_URL}/api/v1/agent-node/sharing`}
                        resourceLabel="Agent Node"
                        resourceName="this Agent Node"
                        onClose={handleSharingInlineClose}
                      />
                    </Box>
                  </Box>
                </Box>

                {error && <Text sx={{ color: 'danger.fg' }}>{error}</Text>}

                <Box display="flex" justifyContent="flex-end">
                  <Button
                    variant="primary"
                    onClick={saveConfiguration}
                    disabled={isSaving || !configurationLoaded}
                  >
                    {isSaving ? 'Saving...' : 'Save'}
                  </Button>
                </Box>
              </Box>
            )}

            {step === 'profile' && (
              <AgentNodeProfileView
                token={token}
                onTokenExpired={handleSignOut}
                avatarFallbackBackground={avatarPalette.bgAlt}
                avatarFallbackForeground={avatarPalette.primary}
              />
            )}

            {step === 'gallery' && (
              <AgentNodeGallery
                baseUrl={AGENT_RUNTIMES_BASE_URL}
                token={token}
                activeAgentId={configuration.active_agent_id}
                onLaunchError={message => {
                  showBanner('error', message);
                }}
                onLaunched={(agentId, protocol) => {
                  setSelectedAgentId(agentId);
                  setIsActiveAgentRunning(true);
                  setActiveAgentProtocol(normalizeChatProtocol(protocol));
                  const nextConfiguration = {
                    ...configuration,
                    active_agent_id: agentId,
                    mode: 'private' as const,
                  };
                  setConfiguration(nextConfiguration);
                  // Persist mode=private so Chat stays enabled and the node
                  // advertises the active agent state to the sync loop: only
                  // over a configuration read from the node, never defaults.
                  if (configurationLoaded) {
                    void fetch(
                      `${AGENT_RUNTIMES_BASE_URL}/api/v1/agent-node/configuration`,
                      {
                        method: 'POST',
                        headers: {
                          'Content-Type': 'application/json',
                          ...nodeAuthHeaders(),
                        },
                        body: JSON.stringify(nextConfiguration),
                      },
                    ).catch(() => {
                      // Best-effort persistence; local state already switched.
                    });
                  }
                  if (isSaasOnlyChat) {
                    showBanner(
                      'info',
                      'This node is configured for SaaS chat. Open Agent Nodes in Datalayer to chat with it.',
                    );
                    setStep('gallery');
                  } else {
                    setStep('chat');
                  }
                }}
                onTerminated={() => {
                  setSelectedAgentId('default');
                  setIsActiveAgentRunning(false);
                  setConfiguration(prev => ({
                    ...prev,
                    active_agent_id: undefined,
                  }));
                  setStep('gallery');
                }}
              />
            )}

            {step === 'chat' && (
              <Box
                border="1px solid"
                borderColor="border.default"
                borderRadius={2}
                overflow="hidden"
              >
                {isSaasOnlyChat ? (
                  <Box p={4}>
                    <Heading sx={{ fontSize: 2, mb: 2 }}>
                      Chat From SaaS
                    </Heading>
                    <Text sx={{ color: 'fg.muted' }}>
                      This Agent Node deployment is configured for SaaS-only
                      chat. Use the Datalayer Agent Nodes view to open chat
                      sessions over the runtimes tunnel.
                    </Text>
                  </Box>
                ) : (
                  <Chat
                    protocol={activeAgentProtocol}
                    baseUrl={AGENT_RUNTIMES_BASE_URL}
                    agentId={selectedAgentId}
                    title={chatTitle}
                    placeholder="Send a message..."
                    description={chatDescription}
                    suggestions={chatSuggestions}
                    submitOnSuggestionClick
                    showHeader={true}
                    height={'70vh'}
                    showModelSelector={true}
                    showToolsMenu={true}
                    showSkillsMenu={true}
                    showTokenUsage={true}
                    showInformation={true}
                    autoFocus
                    enableEphemeralNotebook
                    enableEphemeralDocument
                    initialEphemeralSurfaceMode="notebook"
                    runtimeId={selectedAgentId}
                    ephemeralRuntimeOverride={sandboxRuntimeOverride}
                    kernelEnvironmentName={sandboxEnvironmentName}
                    themeVariant={themeVariant}
                    colorMode={colorMode}
                    ephemeralNotebookCollaborationProvider={
                      ephemeralNotebookCollaborationProvider
                    }
                    ephemeralNotebookCollaborationDocumentId={
                      ephemeralCollaborationDocumentId
                    }
                    ephemeralDocumentCollaboration={
                      ephemeralDocumentCollaboration
                    }
                    historyEndpoint={`${AGENT_RUNTIMES_BASE_URL}/api/v1/history`}
                  />
                )}
              </Box>
            )}
          </PageLayout.Content>
        </PageLayout>
      </Box>
    </DatalayerThemeProvider>
  );
}

export default AgentNode;
