/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The Spaces side panel: a tab browsing the person's spaces (as a tree or a
 * list, with a filter and a wide view; a sign-in card when they are signed
 * out), then a tab for each document or notebook open in the conversation,
 * opened by the person from the browser or by the agent (`spacesOpenItem`).
 * An artifact a plugin of the page opens (a deck in Decks…) opens there
 * instead. An artifact's tab saves it back to its space and closes.
 *
 * The tabs are a tablist as primer-addons' `ViewTabs` draws one (which has no close
 * button on a tab): the shown tab alone in the Tab order, Left and Right
 * moving to the tab before or after and showing it, Home and End to the
 * first and the last; each tab controls the one tab panel, labelled by the
 * tab shown.
 *
 * @module agents/plugins/spaces/SpacesPanel
 */

import {
  lazy,
  Suspense,
  useCallback,
  useId,
  useRef,
  useState,
  useSyncExternalStore,
  type JSX,
  type KeyboardEvent,
} from 'react';
import { FileIcon, RepoIcon, RowsIcon, XIcon } from '@primer/octicons-react';
import { Button, IconButton, Text } from '@primer/react';
import { Box } from '@datalayer/primer-addons';
import {
  closeSpaceItem,
  openSpaceItemsOf,
  selectSpaceItem,
  subscribeSpaceItems,
  type OpenSpaceItem,
  type SpaceItemType,
} from './openItems';
import { SPACES_WORDS, loadSpaceItem, saveSpaceItem } from './tools';
import { SpacesTabsContext, type SpacesTabOpener } from './parts';
import { SpacesSection } from './SpacesSection';
import { SpacesDialogs } from './SpacesDialogs';

const SpaceItemView = lazy(() => import('./SpaceItemView'));

const reasonOf = (error: unknown): string =>
  error instanceof Error ? error.message : String(error);

/** The conversation's open items, kept current. */
export function useOpenSpaceItems(conversation: string) {
  return useSyncExternalStore(
    subscribeSpaceItems,
    () => openSpaceItemsOf(conversation),
    () => openSpaceItemsOf(conversation),
  );
}

const iconOf = (type: SpaceItemType) =>
  type === 'document' ? FileIcon : RowsIcon;

/**
 * The browser of the person's spaces, as the shell's sidebar draws it, with
 * a document or a notebook no plugin of the page opens opened in a tab here.
 */
function SpacesBrowser({
  conversation,
}: {
  conversation: string;
}): JSX.Element {
  const openInTab = useCallback<SpacesTabOpener>(
    artifact => loadSpaceItem(artifact.id, artifact.type, conversation),
    [conversation],
  );
  return (
    <SpacesTabsContext.Provider value={openInTab}>
      <Box px={3} pb={3} data-spaces-browser="" sx={{ overflow: 'auto' }}>
        <SpacesSection title="Your spaces" />
      </Box>
      <SpacesDialogs />
    </SpacesTabsContext.Provider>
  );
}

/** An open item's tab: its name, Save, and its editor. */
function ItemTab({
  item,
  conversation,
}: {
  item: OpenSpaceItem;
  conversation: string;
}): JSX.Element {
  const [saving, setSaving] = useState(false);
  const [said, setSaid] = useState<string>();
  const save = () => {
    setSaving(true);
    setSaid(undefined);
    saveSpaceItem(item.uid, conversation).then(
      () => {
        setSaving(false);
        setSaid(SPACES_WORDS.saved(item.name));
      },
      error => {
        setSaving(false);
        setSaid(reasonOf(error));
      },
    );
  };
  return (
    <Box display="flex" flexDirection="column" flex={1} minHeight={0}>
      <Box
        display="flex"
        alignItems="center"
        px={2}
        py={1}
        sx={{ gap: 2, borderBottom: '1px solid', borderColor: 'border.muted' }}
      >
        <Text
          sx={{
            fontSize: 1,
            flex: 1,
            minWidth: 0,
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            whiteSpace: 'nowrap',
          }}
        >
          {said ?? item.name}
        </Text>
        <Button
          size="small"
          onClick={save}
          disabled={saving}
          data-spaces-save={item.uid}
        >
          {saving ? 'Saving…' : 'Save'}
        </Button>
      </Box>
      <Box flex={1} minHeight={0} sx={{ overflow: 'auto' }}>
        <Suspense fallback={<Box minHeight={240} aria-busy="true" />}>
          <SpaceItemView
            key={`${item.uid}:${item.loaded}`}
            item={item}
            conversation={conversation}
          />
        </Suspense>
      </Box>
    </Box>
  );
}

export default function SpacesPanel({
  conversation = '',
}: {
  conversation?: string;
}): JSX.Element {
  const { items, selected } = useOpenSpaceItems(conversation);
  const shown = items.find(item => item.uid === selected);
  const ids = useId();
  // The list of spaces is the tab keyed '', an item's tab its uid.
  const tabId = (key: string) => `${ids}-tab-${key || 'spaces'}`;
  const panelId = `${ids}-panel`;
  const shownKey = shown?.uid ?? '';
  const tabs = useRef(new Map<string, HTMLElement | null>());
  const keys = ['', ...items.map(item => item.uid)];
  const onTabKeyDown = (event: KeyboardEvent<HTMLElement>, at: string) => {
    const index = keys.indexOf(at);
    const next =
      event.key === 'ArrowRight'
        ? keys[(index + 1) % keys.length]
        : event.key === 'ArrowLeft'
          ? keys[(index - 1 + keys.length) % keys.length]
          : event.key === 'Home'
            ? keys[0]
            : event.key === 'End'
              ? keys[keys.length - 1]
              : undefined;
    if (index < 0 || next === undefined) {
      return;
    }
    event.preventDefault();
    selectSpaceItem(next || undefined, conversation);
    tabs.current.get(next)?.focus();
  };
  const tabProps = (key: string) => ({
    as: 'button' as const,
    type: 'button' as const,
    role: 'tab',
    id: tabId(key),
    'aria-selected': key === shownKey,
    'aria-controls': panelId,
    tabIndex: key === shownKey ? 0 : -1,
    ref: (node: HTMLElement | null) => {
      tabs.current.set(key, node);
    },
    onKeyDown: (event: KeyboardEvent<HTMLElement>) => onTabKeyDown(event, key),
  });
  const tabSx = (active: boolean) => ({
    display: 'inline-flex',
    alignItems: 'center',
    gap: 1,
    px: 2,
    py: 1,
    fontSize: 1,
    bg: 'transparent',
    border: 0,
    borderBottom: '2px solid',
    borderColor: active ? 'accent.emphasis' : 'transparent',
    color: active ? 'fg.default' : 'fg.muted',
    fontWeight: active ? 'semibold' : 'normal',
    cursor: 'pointer',
    whiteSpace: 'nowrap' as const,
  });
  return (
    <Box
      display="flex"
      flexDirection="column"
      height="100%"
      minHeight={0}
      data-spaces-panel=""
    >
      <Box
        role="tablist"
        aria-label="Spaces and open artifacts"
        display="flex"
        alignItems="center"
        sx={{
          overflowX: 'auto',
          borderBottom: '1px solid',
          borderColor: 'border.default',
        }}
      >
        <Box
          {...tabProps('')}
          onClick={() => selectSpaceItem(undefined, conversation)}
          sx={tabSx(!shown)}
        >
          <RepoIcon size={14} />
          Spaces
        </Box>
        {items.map(item => {
          const Glyph = iconOf(item.type);
          const active = item.uid === shown?.uid;
          return (
            <Box key={item.uid} display="inline-flex" alignItems="center">
              <Box
                {...tabProps(item.uid)}
                data-spaces-tab={item.uid}
                onClick={() => selectSpaceItem(item.uid, conversation)}
                sx={tabSx(active)}
              >
                <Glyph size={14} />
                {item.name || 'Untitled'}
              </Box>
              <IconButton
                icon={XIcon}
                aria-label={`Close ${item.name || 'the artifact'}`}
                size="small"
                variant="invisible"
                onClick={() => closeSpaceItem(item.uid, conversation)}
              />
            </Box>
          );
        })}
      </Box>
      <Box
        role="tabpanel"
        id={panelId}
        aria-labelledby={tabId(shownKey)}
        display="flex"
        flexDirection="column"
        flex={1}
        minHeight={0}
      >
        {shown ? (
          <ItemTab key={shown.uid} item={shown} conversation={conversation} />
        ) : (
          <SpacesBrowser conversation={conversation} />
        )}
      </Box>
    </Box>
  );
}
