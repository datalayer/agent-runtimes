/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The Datalayer spaces of the person signed in, through `@datalayer/core`:
 * its IAM state says who that is and keeps the token (the same session the
 * page's AI agent signs in with), its configuration says where the services
 * are, and its Spacer client reads and writes. Nothing here names a host.
 *
 * Each artifact type is stored its own way, and the content an opener reads
 * is the one its type is stored in: a deck's specification, a document's or
 * a spreadsheet's model, a notebook's nbformat. Each is written back to the
 * route the platform's own editors save it through.
 *
 * @module agents/plugins/spaces/datalayer
 */

import type { JSX } from 'react';
import { useCallback, useState } from 'react';
import { Flash } from '@primer/react';
import { Box } from '@datalayer/primer-addons';
import { coreStore, iamStore } from '@datalayer/core/lib/state';
import {
  spacerRequest,
  spacerSegment,
  type SpacerClientOptions,
} from '@datalayer/core/lib/api/spacer';
import { RunResponseError } from '@datalayer/core/lib/api/DatalayerApi';
import {
  DECK_SPEC_CONTENT_TYPE,
  parseDeckSpec,
  stringifyDeckSpec,
} from '@datalayer/core/lib/hooks/deckSpec';
import { SignInSimple } from '@datalayer/core/lib/views/iam';
import type { ArtifactContent } from '@datalayer/reactor';
import { SPACES_WORDS } from './words';
import {
  SignedOutError,
  SpacesRefusal,
  type FetchedArtifact,
  type Space,
  type SpaceArtifact,
  type SpacesSession,
  type SpacesSignInProps,
  type SpacesSource,
} from './source';
import { records, toArtifact, toSpace } from './records';

/** Where an account is made and a password reset: the form stands on a page that has neither. */
const DATALAYER_SITE = 'https://datalayer.ai';

type Answer = { success?: boolean; message?: string };

const options = (): SpacerClientOptions => ({
  baseUrl: coreStore.getState().configuration?.spacerUrl ?? '',
  token: iamStore.getState().token,
});

/**
 * One call to Spacer. Signed out, or with no address for Spacer, it says so
 * in a sentence and calls nothing. A 401 is a session that has ended: it is
 * ended here too, so every part of the page that signs in asks again.
 */
const spacer = async <T extends Answer>(
  path: string,
  init?: Parameters<typeof spacerRequest>[2],
): Promise<T> => {
  if (!String(iamStore.getState().token ?? '').trim()) {
    throw new SignedOutError(SPACES_WORDS.signedOut);
  }
  if (!String(coreStore.getState().configuration?.spacerUrl ?? '').trim()) {
    throw new SpacesRefusal(SPACES_WORDS.noSpacer);
  }
  let answer: T;
  try {
    answer = await spacerRequest<T>(options(), path, init);
  } catch (error) {
    if (error instanceof RunResponseError && error.response.status === 401) {
      iamStore.getState().logout();
      throw new SignedOutError();
    }
    throw error;
  }
  if (answer && answer.success === false) {
    throw new Error(answer.message || 'Datalayer refused the request.');
  }
  return answer;
};

/** A model Spacer keeps as JSON text, parsed; none when it holds nothing yet. */
const parsed = (raw: unknown, what: string): unknown => {
  if (typeof raw !== 'string' || !raw.trim()) {
    return undefined;
  }
  try {
    return JSON.parse(raw);
  } catch {
    throw new Error(`The content of this ${what} is not readable.`);
  }
};

/** Where each type is read, and under which key the answer holds its record. */
const ROUTES: Record<string, { path: string; key: string }> = {
  deck: { path: 'decks', key: 'deck' },
  document: { path: 'lexicals', key: 'document' },
  spreadsheet: { path: 'lexicals', key: 'document' },
  notebook: { path: 'notebooks', key: 'notebook' },
};

/** An artifact read whole, by the route its own editor reads it through. */
export const fetchDatalayerArtifact = async (
  id: string,
  type: string,
): Promise<FetchedArtifact> => {
  const route = ROUTES[type];
  if (!route) {
    throw new SpacesRefusal(SPACES_WORDS.noType(type));
  }
  const answer = await spacer<Answer & Record<string, unknown>>(
    `/${route.path}/${spacerSegment(id)}`,
  );
  const raw = records(answer[route.key])[0];
  const artifact = raw ? toArtifact({ type_s: type, ...raw }) : undefined;
  if (!raw || !artifact) {
    throw new Error(`Datalayer holds no ${type} ${id}.`);
  }
  const content =
    type === 'deck'
      ? (parseDeckSpec(raw.model_s) ?? undefined)
      : parsed(raw.model_s, type);
  return { artifact, content };
};

/**
 * How each type is written back, by the route its own editor saves it
 * through: a deck's specification as YAML, a document's Lexical state as JSON text,
 * a spreadsheet's workbook, a notebook's nbformat.
 */
const writerOf = (
  artifact: SpaceArtifact,
): ((content: unknown) => Promise<void>) | undefined => {
  const id = spacerSegment(artifact.id);
  switch (artifact.type) {
    case 'deck':
      return async spec => {
        // YAML, as Spacer keeps a deck: it refuses any other type.
        await spacer(`/decks/${id}/model`, {
          method: 'PUT',
          body: stringifyDeckSpec(spec),
          headers: { 'Content-Type': DECK_SPEC_CONTENT_TYPE },
        });
      };
    case 'document':
      return async model => {
        await spacer(`/lexicals/${id}/model`, {
          method: 'PUT',
          body: {
            model: typeof model === 'string' ? model : JSON.stringify(model),
          },
        });
      };
    case 'spreadsheet':
      return async model => {
        await spacer(`/lexicals/${id}/model`, {
          method: 'PUT',
          body: { model },
        });
      };
    case 'notebook':
      return async nbformat => {
        await spacer(`/notebooks/${id}/model`, {
          method: 'PUT',
          body: {
            nbformat:
              typeof nbformat === 'string' ? JSON.parse(nbformat) : nbformat,
          },
        });
      };
    default:
      return undefined;
  }
};

/** An artifact's content, for an opener: read when it opens, written back on each save. */
export const datalayerContent = (artifact: SpaceArtifact): ArtifactContent => {
  const write = writerOf(artifact);
  return {
    read: async () => {
      const { content } = await fetchDatalayerArtifact(
        artifact.id,
        artifact.type,
      );
      if (content === undefined) {
        throw new Error(
          `Datalayer holds no content for this ${artifact.type}.`,
        );
      }
      return content;
    },
    ...(write ? { write } : {}),
  };
};

const session = (): SpacesSession => {
  const { token, user } = iamStore.getState();
  return {
    signedIn: Boolean(token && user),
    handle: (user as { handle?: string } | undefined)?.handle,
  };
};

/**
 * The sign-in form: a password or an API key, checked with IAM and kept by
 * its state — the same session the page's AI agent answers as.
 */
export const DatalayerSignIn = ({
  onSignedIn,
}: SpacesSignInProps): JSX.Element => {
  const [error, setError] = useState<string>();
  const signIn = useCallback(
    (token: string) => {
      setError(undefined);
      iamStore
        .getState()
        .login(token.trim())
        .then(onSignedIn)
        .catch((failure: unknown) =>
          setError(
            failure instanceof Error ? failure.message : String(failure),
          ),
        );
    },
    [onSignedIn],
  );
  return (
    <Box data-spaces-sign-in="">
      {error ? (
        <Flash variant="danger" sx={{ mb: 3 }}>
          Unable to sign in: {error}
        </Flash>
      ) : null}
      <SignInSimple
        name="Sign in to browse your spaces"
        description="Your spaces, and every deck, document, notebook and spreadsheet in them, one click from this page."
        loginUrl={`${iamStore.getState().iamUrl}/api/iam/v1/login`}
        onSignIn={signIn}
        onApiKeySignIn={signIn}
        apiKey
        fillHeight={false}
        signUpHref={`${DATALAYER_SITE}/signup`}
        forgotPasswordHref={`${DATALAYER_SITE}/password`}
      />
    </Box>
  );
};

/** The spaces of the person signed in to Datalayer. */
export const datalayerSpaces: SpacesSource = {
  id: 'datalayer',
  name: 'Datalayer',
  session,
  subscribe: listener => iamStore.subscribe(listener),
  signOut: () => iamStore.getState().logout(),
  SignIn: DatalayerSignIn,
  listSpaces: async () => {
    const answer = await spacer<Answer & { spaces?: unknown }>(
      '/spaces/users/me',
    );
    return records(answer.spaces)
      .map(toSpace)
      .filter((space): space is Space => Boolean(space));
  },
  listArtifacts: async spaceId => {
    const answer = await spacer<Answer & { items?: unknown }>(
      `/spaces/${spacerSegment(spaceId)}/items`,
    );
    return records(answer.items)
      .map(raw => toArtifact(raw, spaceId))
      .filter((artifact): artifact is SpaceArtifact => Boolean(artifact));
  },
  fetchArtifact: fetchDatalayerArtifact,
  content: datalayerContent,
};
