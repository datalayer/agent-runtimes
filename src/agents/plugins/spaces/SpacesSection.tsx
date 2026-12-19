/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The spaces, in the sidebar: a section of its own under the application's
 * list, with the tree or the list of the spaces' artifacts, a filter, and a
 * way to the wide browser.
 *
 * Signed out, it is an invitation rather than an error: what the section
 * would show, and the one button that gets there.
 *
 * @module agents/plugins/spaces/SpacesSection
 */

import type { JSX } from 'react';
import { useContext, useEffect, useId } from 'react';
import { Button, Flash, IconButton, Spinner, Text } from '@primer/react';
import {
  ScreenFullIcon,
  SignOutIcon,
  SpaceIcon,
  SyncIcon,
  XIcon,
} from '@primer/octicons-react';
import { Box, Card } from '@datalayer/primer-addons';
import {
  beginBrowsing,
  beginSignIn,
  dismissNotice,
  loadSpaces,
  refreshSpaces,
  signOutOfSpaces,
  spacesSource,
  typeLabel,
  useSpacesState,
} from './store';
import {
  ArtifactRows,
  Failed,
  FilterInput,
  ListStates,
  Quiet,
  SortMenu,
  SpacePicker,
  SpacesTree,
  SpacesTabsContext,
  ViewToggle,
  useListedArtifacts,
  useSpacesOpeners,
} from './parts';
import { SPACE_ITEM_TYPES } from './openItems';

/** `decks`, `decks and notebooks`, `decks, documents and notebooks`: what this application opens. */
export const useOpenedTypes = (): string => {
  const { openers } = useSpacesOpeners();
  const tabs = useContext(SpacesTabsContext);
  const opened = [
    ...openers.flatMap(entry => entry.value.types),
    ...(tabs ? SPACE_ITEM_TYPES : []),
  ];
  const types = [...new Set(opened)]
    .sort()
    .map(type => typeLabel(type, true).toLowerCase());
  if (types.length === 0) {
    return 'artifacts';
  }
  return types.length === 1
    ? types[0]
    : `${types.slice(0, -1).join(', ')} and ${types.at(-1)}`;
};

/** What somebody signed out is shown: what is there, and the way in. */
const SignedOut = ({ title }: { title: string }): JSX.Element => {
  const opened = useOpenedTypes();
  return (
    <Card variant="subtle" border p={3} gap={2} data-spaces-signed-out="">
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          gap: 2,
          color: 'accent.fg',
        }}
      >
        <SpaceIcon size={20} />
        <Text sx={{ fontWeight: 'semibold', color: 'fg.default' }}>
          {title}
        </Text>
      </Box>
      <Text sx={{ fontSize: 1, color: 'fg.muted' }}>
        Sign in to {spacesSource().name} to browse your spaces and open their{' '}
        {opened} here.
      </Text>
      <Box>
        <Button variant="primary" size="small" onClick={beginSignIn}>
          Sign in
        </Button>
      </Box>
    </Card>
  );
};

/** The sidebar section. */
export const SpacesSection = ({
  title = 'Spaces',
}: {
  title?: string;
}): JSX.Element => {
  const headingId = useId();
  const state = useSpacesState();
  const listed = useListedArtifacts();
  const { session, spaces, view, filter, notice } = state;

  useEffect(() => {
    if (session.signedIn) {
      void loadSpaces().catch(() => undefined);
    }
  }, [session.signedIn]);

  // A good word fades; a bad one stays until it is read.
  useEffect(() => {
    if (notice?.tone !== 'success') {
      return undefined;
    }
    const timer = setTimeout(dismissNotice, 4000);
    return () => clearTimeout(timer);
  }, [notice]);

  const heading = (
    <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, minHeight: 28 }}>
      <Text
        as="h2"
        id={headingId}
        sx={{
          m: 0,
          fontSize: 1,
          fontWeight: 'semibold',
          color: 'fg.default',
          flex: '1 1 auto',
        }}
      >
        {title}
      </Text>
      {session.signedIn ? (
        <>
          <ViewToggle view={view} />
          <IconButton
            icon={SyncIcon}
            aria-label="Read the spaces again"
            size="small"
            variant="invisible"
            onClick={() => void refreshSpaces()}
          />
          <IconButton
            icon={ScreenFullIcon}
            aria-label="Browse the spaces in a wide view"
            size="small"
            variant="invisible"
            onClick={beginBrowsing}
          />
        </>
      ) : null}
    </Box>
  );

  if (!session.signedIn) {
    return (
      <Box
        as="section"
        aria-labelledby={headingId}
        sx={{ display: 'flex', flexDirection: 'column', gap: 2, mt: 3 }}
      >
        {heading}
        <SignedOut title={`Your ${spacesSource().name} spaces`} />
      </Box>
    );
  }

  return (
    <Box
      as="section"
      aria-labelledby={headingId}
      data-spaces-panel={view}
      sx={{ display: 'flex', flexDirection: 'column', gap: 2, mt: 3 }}
    >
      {heading}
      {notice ? (
        <Flash
          variant={notice.tone}
          sx={{
            py: 2,
            px: 2,
            fontSize: 0,
            display: 'flex',
            alignItems: 'flex-start',
            gap: 1,
          }}
        >
          <Text sx={{ flex: '1 1 auto', fontSize: 0 }}>{notice.text}</Text>
          <IconButton
            icon={XIcon}
            aria-label="Dismiss"
            size="small"
            variant="invisible"
            onClick={dismissNotice}
          />
        </Flash>
      ) : null}
      <FilterInput filter={filter} />
      <Box sx={{ mx: -2 }}>
        {spaces.status === 'loading' && spaces.data.length === 0 ? (
          <Quiet icon={<Spinner size="small" />}>Reading your spaces…</Quiet>
        ) : null}
        {spaces.status === 'failed' ? (
          <Failed
            text={`Your spaces could not be read: ${spaces.error}`}
            onRetry={() => void loadSpaces(true).catch(() => undefined)}
          />
        ) : null}
        {spaces.status === 'ready' && spaces.data.length === 0 ? (
          <Quiet>
            You have no space yet: make one in {spacesSource().name}.
          </Quiet>
        ) : null}
        {spaces.data.length > 0 && view === 'tree' ? (
          <SpacesTree spaces={spaces.data} />
        ) : null}
        {spaces.data.length > 0 && view === 'list' ? (
          <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1 }}>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, px: 2 }}>
              <Box sx={{ flex: '1 1 auto', minWidth: 0 }}>
                <SpacePicker spaces={spaces.data} selected={state.selected} />
              </Box>
              <SortMenu sort={state.sort} />
            </Box>
            <ListStates
              status={listed.status}
              error={listed.error}
              shown={listed.artifacts.length}
              total={listed.total}
              filter={filter}
              spaceId={state.selected}
            />
            <ArtifactRows artifacts={listed.artifacts} />
          </Box>
        ) : null}
      </Box>
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          gap: 1,
          pt: 1,
          borderTop: '1px solid',
          borderColor: 'border.muted',
        }}
      >
        <Text
          sx={{
            fontSize: 0,
            color: 'fg.muted',
            flex: '1 1 auto',
            minWidth: 0,
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            whiteSpace: 'nowrap',
          }}
        >
          {session.handle ? `Signed in as ${session.handle}` : 'Signed in'}
        </Text>
        <Button
          size="small"
          variant="invisible"
          leadingVisual={SignOutIcon}
          onClick={signOutOfSpaces}
        >
          Sign out
        </Button>
      </Box>
    </Box>
  );
};

export default SpacesSection;
