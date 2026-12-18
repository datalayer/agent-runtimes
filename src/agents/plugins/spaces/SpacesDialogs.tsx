/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The spaces, wide: a dialog over the page, the spaces on the left and the
 * artifacts of the chosen one in a table — name, type, last change, and the
 * application that opens it — or every space as a tree. And the sign-in
 * form, in a dialog of its own, for the panel's button.
 *
 * Both mount once, in the root slot, and show themselves when asked.
 *
 * @module agents/plugins/spaces/SpacesDialogs
 */

import type { JSX } from 'react';
import {
  ActionList,
  Dialog,
  Flash,
  IconButton,
  Spinner,
  Text,
} from '@primer/react';
import { SyncIcon } from '@primer/octicons-react';
import { Box } from '@datalayer/primer-addons';
import {
  dismissNotice,
  endBrowsing,
  endSignIn,
  loadSpaces,
  refreshSpaces,
  selectSpace,
  spacesSource,
  useSpacesState,
} from './store';
import {
  ArtifactTable,
  Failed,
  FilterInput,
  ListStates,
  Quiet,
  SortMenu,
  SpaceGlyph,
  SpacesTree,
  ViewToggle,
  useListedArtifacts,
} from './parts';
import { useOpenedTypes } from './SpacesSection';

/** The sign-in form, over the page. */
const SignInDialog = (): JSX.Element | null => {
  const { signingIn, session } = useSpacesState();
  if (!signingIn || session.signedIn) {
    return null;
  }
  const { SignIn } = spacesSource();
  return (
    <Dialog
      title={`Sign in to ${spacesSource().name}`}
      onClose={endSignIn}
      width="medium"
    >
      <SignIn onSignedIn={endSignIn} />
    </Dialog>
  );
};

const BrowserBody = (): JSX.Element => {
  const state = useSpacesState();
  const listed = useListedArtifacts();
  const { spaces, view, filter } = state;
  const chosen = spaces.data.find(space => space.id === state.selected);
  if (spaces.status === 'loading' && spaces.data.length === 0) {
    return <Quiet icon={<Spinner size="small" />}>Reading your spaces…</Quiet>;
  }
  if (spaces.status === 'failed') {
    return (
      <Failed
        text={`Your spaces could not be read: ${spaces.error}`}
        onRetry={() => void loadSpaces(true).catch(() => undefined)}
      />
    );
  }
  if (spaces.data.length === 0) {
    return (
      <Quiet>You have no space yet: make one in {spacesSource().name}.</Quiet>
    );
  }
  if (view === 'tree') {
    return (
      <Box sx={{ px: 1 }}>
        <SpacesTree spaces={spaces.data} />
      </Box>
    );
  }
  return (
    <Box sx={{ display: 'flex', gap: 3, minHeight: 0, height: '100%' }}>
      <Box
        as="nav"
        aria-label="Spaces"
        sx={{
          flex: '0 0 220px',
          minWidth: 0,
          overflowY: 'auto',
          borderRight: '1px solid',
          borderColor: 'border.default',
          pr: 2,
        }}
      >
        <ActionList
          selectionVariant="single"
          aria-label="Spaces"
          showDividers={false}
        >
          {spaces.data.map(space => {
            const loaded = state.artifacts[space.id];
            return (
              <ActionList.Item
                key={space.id}
                selected={space.id === state.selected}
                onSelect={() => selectSpace(space.id)}
                data-spaces-space={space.id}
              >
                <ActionList.LeadingVisual>
                  <SpaceGlyph space={space} />
                </ActionList.LeadingVisual>
                {space.name}
                {loaded?.status === 'ready' ? (
                  <ActionList.TrailingVisual>
                    {loaded.data.length}
                  </ActionList.TrailingVisual>
                ) : null}
              </ActionList.Item>
            );
          })}
        </ActionList>
      </Box>
      <Box sx={{ flex: '1 1 auto', minWidth: 0, overflowY: 'auto' }}>
        {chosen ? (
          <Box
            sx={{
              display: 'flex',
              alignItems: 'baseline',
              gap: 2,
              pb: 2,
              flexWrap: 'wrap',
            }}
          >
            <Text as="h3" sx={{ m: 0, fontSize: 2, fontWeight: 'semibold' }}>
              {chosen.name}
            </Text>
            <Text sx={{ fontSize: 0, color: 'fg.muted' }}>
              {chosen.public ? 'Public' : 'Private'}
              {listed.total
                ? ` · ${listed.total} artifact${listed.total === 1 ? '' : 's'}`
                : ''}
            </Text>
            {chosen.description ? (
              <Text
                as="p"
                sx={{ m: 0, flexBasis: '100%', fontSize: 1, color: 'fg.muted' }}
              >
                {chosen.description}
              </Text>
            ) : null}
          </Box>
        ) : null}
        <ListStates
          status={listed.status}
          error={listed.error}
          shown={listed.artifacts.length}
          total={listed.total}
          filter={filter}
          spaceId={state.selected}
        />
        {listed.artifacts.length > 0 ? (
          <ArtifactTable artifacts={listed.artifacts} />
        ) : null}
      </Box>
    </Box>
  );
};

const WIDE = 'datalayer-spaces-browser';

/** The wide browser. */
const BrowserDialog = (): JSX.Element | null => {
  const state = useSpacesState();
  const opened = useOpenedTypes();
  if (!state.browsing || !state.session.signedIn) {
    return null;
  }
  return (
    <Dialog
      title="Your spaces"
      subtitle={`${state.session.handle ? `Signed in to ${spacesSource().name} as ${state.session.handle}. ` : ''}Open their ${opened} here.`}
      onClose={endBrowsing}
      width="xlarge"
      height="large"
      className={WIDE}
    >
      {/* A file manager wants the width: Primer's widest dialog is 640px. */}
      <style>{`.${WIDE}{width:min(1120px,calc(100vw - 48px))!important;max-width:none!important;height:min(760px,calc(100dvh - 48px))!important;max-height:none!important}`}</style>
      <Box
        data-spaces-browser={state.view}
        sx={{
          display: 'flex',
          flexDirection: 'column',
          gap: 3,
          height: '100%',
          minHeight: 0,
        }}
      >
        <Box
          sx={{
            display: 'flex',
            alignItems: 'center',
            gap: 2,
            flexWrap: 'wrap',
          }}
        >
          <Box sx={{ flex: '1 1 240px', maxWidth: 360 }}>
            <FilterInput filter={state.filter} />
          </Box>
          <Box sx={{ flex: '1 1 auto' }} />
          {state.view === 'list' ? <SortMenu sort={state.sort} /> : null}
          <IconButton
            icon={SyncIcon}
            aria-label="Read the spaces again"
            size="small"
            variant="invisible"
            onClick={() => void refreshSpaces()}
          />
          <ViewToggle view={state.view} />
        </Box>
        {state.notice?.tone === 'danger' ? (
          <Flash variant="danger" sx={{ py: 2 }}>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 2 }}>
              <Text sx={{ flex: '1 1 auto' }}>{state.notice.text}</Text>
              <Box
                as="button"
                type="button"
                onClick={dismissNotice}
                sx={{
                  border: 0,
                  bg: 'transparent',
                  color: 'inherit',
                  cursor: 'pointer',
                  font: 'inherit',
                  textDecoration: 'underline',
                }}
              >
                Dismiss
              </Box>
            </Box>
          </Flash>
        ) : null}
        <Box sx={{ flex: '1 1 auto', minHeight: 0, overflowY: 'auto' }}>
          <BrowserBody />
        </Box>
      </Box>
    </Dialog>
  );
};

/** What the plugin mounts at the root: the two dialogs, each shown when asked. */
export const SpacesDialogs = (): JSX.Element => (
  <>
    <SignInDialog />
    <BrowserDialog />
  </>
);

export default SpacesDialogs;
