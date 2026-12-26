/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * What the panel and the wide browser share: the icon of a type, opening an
 * artifact, the tree, the list and the controls above them.
 *
 * An artifact nothing here opens is drawn, never hidden: muted, with the
 * reason beside it, and choosing it says the reason rather than doing
 * nothing — somebody looking for a notebook in a decks application should
 * find it, and learn why it does not open here.
 *
 * @module agents/plugins/spaces/parts
 */

import type { JSX, ReactNode } from 'react';
import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useSyncExternalStore,
} from 'react';
import {
  ActionList,
  ActionMenu,
  Button,
  IconButton,
  SegmentedControl,
  Spinner,
  Text,
  TextInput,
  TreeView,
} from '@primer/react';
import {
  BookIcon,
  CircleSlashIcon,
  CodeIcon,
  DatabaseIcon,
  FileDirectoryIcon,
  FileIcon,
  GlobeIcon,
  type Icon,
  LockIcon,
  MortarBoardIcon,
  NoteIcon,
  ProjectRoadmapIcon,
  RowsIcon,
  SearchIcon,
  SortAscIcon,
  TableIcon,
  WorkflowIcon,
  XIcon,
} from '@primer/octicons-react';
import { Box } from '@datalayer/primer-addons';
import { artifactOpeners, openArtifact } from '@datalayer/reactor';
import { useOptionalReactorPlatform } from '@datalayer/reactor/react';
import {
  SPACES_PLUGIN_NAME,
  resolveSpacesOpening,
  type SpacesOpening,
} from './opening';
import type { SpaceItemType } from './openItems';
import type { Space, SpaceArtifact } from './source';
import {
  formatModified,
  groupByType,
  loadArtifacts,
  matchesFilter,
  openSpaceArtifact,
  selectSpace,
  setSpacesFilter,
  setSpacesSort,
  setSpacesView,
  sortArtifacts,
  toggleSpace,
  typeLabel,
  useSpacesState,
  type SpacesSort,
  type SpacesState,
} from './store';

const TYPE_ICONS: Record<string, Icon> = {
  deck: ProjectRoadmapIcon,
  document: NoteIcon,
  notebook: BookIcon,
  spreadsheet: TableIcon,
  cell: CodeIcon,
  dataset: DatabaseIcon,
  lesson: MortarBoardIcon,
  exercise: MortarBoardIcon,
  assignment: MortarBoardIcon,
};

/** The icon of an artifact type. */
export const TypeIcon = ({
  type,
  size = 16,
}: {
  type: string;
  size?: number;
}): JSX.Element => {
  const Glyph = TYPE_ICONS[type] ?? FileIcon;
  return <Glyph size={size} />;
};

/** The icon of a space: a globe when anybody may read it, a lock when it is private. */
export const SpaceGlyph = ({ space }: { space: Space }): JSX.Element =>
  space.public ? <GlobeIcon /> : <LockIcon />;

/**
 * How the Spaces panel beside a conversation opens a document or a notebook
 * in a tab of its own, when no plugin of the page opens its type. Unset in
 * the shell's sidebar: there is no such panel there.
 */
export type SpacesTabOpener = (
  artifact: SpaceArtifact & { type: SpaceItemType },
) => Promise<unknown>;

export const SpacesTabsContext = createContext<SpacesTabOpener | undefined>(
  undefined,
);

const NO_SUBSCRIPTION = () => () => undefined;

/** The openers of the platform this tree is mounted in, live; none outside one. */
export const useSpacesOpeners = () => {
  const platform = useOptionalReactorPlatform();
  const revision = useSyncExternalStore(
    platform?.subscribe ?? NO_SUBSCRIPTION,
    () => platform?.getRevision() ?? 0,
    () => platform?.getRevision() ?? 0,
  );

  const openers = useMemo(
    () => (platform ? artifactOpeners(platform) : []),
    [platform, revision],
  );
  return { platform, openers };
};

/** Opening, and where each artifact opens: one hook for every place an artifact is drawn. */
export const useArtifactOpening = (): {
  resolve: (artifact: Pick<SpaceArtifact, 'type'>) => SpacesOpening;
  open: (artifact: SpaceArtifact) => void;
} => {
  const { platform, openers } = useSpacesOpeners();
  const tabs = useContext(SpacesTabsContext);
  const resolve = useCallback(
    (artifact: Pick<SpaceArtifact, 'type'>) =>
      resolveSpacesOpening(openers, artifact.type, Boolean(tabs)),
    [openers, tabs],
  );
  const open = useCallback(
    (artifact: SpaceArtifact) => {
      const opening = resolve(artifact);
      void openSpaceArtifact(artifact, async request => {
        if (opening.ok && opening.where === 'tab' && tabs) {
          await tabs({ ...artifact, type: opening.type });
          return { plugin: SPACES_PLUGIN_NAME };
        }
        if (!opening.ok || !platform) {
          throw new Error(
            opening.ok
              ? 'This page has no plugins to open it with.'
              : opening.reason,
          );
        }
        return openArtifact(platform, request);
      });
    },
    [platform, resolve, tabs],
  );
  return { resolve, open };
};

/** What opens an artifact, said on its row: `Open in Decks`, or why nothing does. */
const openerLine = (resolution: SpacesOpening): string =>
  resolution.ok ? resolution.label : resolution.reason;

/** The types this application opens first, then the others, by name. */
const byOpenable = (
  groups: [string, SpaceArtifact[]][],
  resolve: (artifact: Pick<SpaceArtifact, 'type'>) => SpacesOpening,
): [string, SpaceArtifact[]][] =>
  [...groups].sort(
    ([a], [b]) =>
      Number(!resolve({ type: a }).ok) - Number(!resolve({ type: b }).ok),
  );

// ---------------------------------------------------------------------------
// The controls above the content.
// ---------------------------------------------------------------------------

/** Tree or list, as a file manager offers them. */
export const ViewToggle = ({
  view,
}: {
  view: SpacesState['view'];
}): JSX.Element => (
  <SegmentedControl
    aria-label="Show the spaces as"
    size="small"
    onChange={index => setSpacesView(index === 0 ? 'tree' : 'list')}
  >
    <SegmentedControl.IconButton
      icon={WorkflowIcon}
      aria-label="Tree"
      selected={view === 'tree'}
    />
    <SegmentedControl.IconButton
      icon={RowsIcon}
      aria-label="List"
      selected={view === 'list'}
    />
  </SegmentedControl>
);

/** The box that narrows the artifacts down. */
export const FilterInput = ({
  filter,
  block = true,
}: {
  filter: string;
  block?: boolean;
}): JSX.Element => (
  <TextInput
    aria-label="Filter the artifacts"
    placeholder="Filter by name or type"
    leadingVisual={SearchIcon}
    size="small"
    block={block}
    value={filter}
    onChange={event => setSpacesFilter(event.target.value)}
    onKeyDown={event => {
      if (event.key === 'Escape' && filter) {
        event.stopPropagation();
        setSpacesFilter('');
      }
    }}
    trailingAction={
      filter ? (
        <TextInput.Action
          onClick={() => setSpacesFilter('')}
          icon={XIcon}
          aria-label="Clear the filter"
        />
      ) : undefined
    }
  />
);

const SORTS: { sort: SpacesSort; label: string }[] = [
  { sort: 'name', label: 'Name' },
  { sort: 'modified', label: 'Last modified' },
  { sort: 'type', label: 'Type' },
];

/** What the list is sorted by. */
export const SortMenu = ({ sort }: { sort: SpacesSort }): JSX.Element => (
  <ActionMenu>
    <ActionMenu.Anchor>
      <IconButton
        icon={SortAscIcon}
        aria-label={`Sorted by ${sort}: change`}
        size="small"
        variant="invisible"
      />
    </ActionMenu.Anchor>
    <ActionMenu.Overlay width="small">
      <ActionList selectionVariant="single" aria-label="Sort by">
        {SORTS.map(entry => (
          <ActionList.Item
            key={entry.sort}
            selected={sort === entry.sort}
            onSelect={() => setSpacesSort(entry.sort)}
          >
            {entry.label}
          </ActionList.Item>
        ))}
      </ActionList>
    </ActionMenu.Overlay>
  </ActionMenu>
);

/** The space the list shows, chosen among the person's spaces. */
export const SpacePicker = ({
  spaces,
  selected,
}: {
  spaces: Space[];
  selected?: string;
}): JSX.Element => {
  const chosen = spaces.find(space => space.id === selected);
  return (
    <ActionMenu>
      <ActionMenu.Button
        size="small"
        leadingVisual={FileDirectoryIcon}
        sx={{
          width: '100%',
          '[data-component=buttonContent]': { justifyContent: 'flex-start' },
        }}
        aria-label={chosen ? `Space: ${chosen.name}` : 'Choose a space'}
      >
        <Text
          sx={{
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            whiteSpace: 'nowrap',
          }}
        >
          {chosen?.name ?? 'Choose a space'}
        </Text>
      </ActionMenu.Button>
      <ActionMenu.Overlay width="medium">
        <ActionList selectionVariant="single" aria-label="Spaces">
          {spaces.map(space => (
            <ActionList.Item
              key={space.id}
              selected={space.id === selected}
              onSelect={() => selectSpace(space.id)}
            >
              <ActionList.LeadingVisual>
                <SpaceGlyph space={space} />
              </ActionList.LeadingVisual>
              {space.name}
              {space.description ? (
                <ActionList.Description variant="block">
                  {space.description}
                </ActionList.Description>
              ) : null}
            </ActionList.Item>
          ))}
        </ActionList>
      </ActionMenu.Overlay>
    </ActionMenu>
  );
};

// ---------------------------------------------------------------------------
// States: loading, failed, empty.
// ---------------------------------------------------------------------------

export const Quiet = ({
  children,
  icon,
}: {
  children: ReactNode;
  icon?: ReactNode;
}): JSX.Element => (
  <Box
    sx={{
      display: 'flex',
      alignItems: 'center',
      gap: 2,
      px: 2,
      py: 2,
      color: 'fg.muted',
      fontSize: 0,
    }}
  >
    {icon}
    <Text sx={{ fontSize: 0 }}>{children}</Text>
  </Box>
);

export const Failed = ({
  text,
  onRetry,
}: {
  text: string;
  onRetry: () => void;
}): JSX.Element => (
  <Box
    sx={{
      display: 'flex',
      alignItems: 'center',
      gap: 2,
      px: 2,
      py: 1,
      flexWrap: 'wrap',
    }}
  >
    <Text sx={{ color: 'danger.fg', fontSize: 0, flex: '1 1 160px' }}>
      {text}
    </Text>
    <Button size="small" variant="invisible" onClick={onRetry}>
      Try again
    </Button>
  </Box>
);

// ---------------------------------------------------------------------------
// The tree: spaces, the types in each, the artifacts of each type.
// ---------------------------------------------------------------------------

const ArtifactLeaf = ({
  artifact,
  resolution,
  opening,
  onOpen,
  current,
}: {
  artifact: SpaceArtifact;
  resolution: SpacesOpening;
  opening: boolean;
  onOpen: (artifact: SpaceArtifact) => void;
  current: boolean;
}): JSX.Element => {
  const modified = formatModified(artifact.modified);
  return (
    <TreeView.Item
      id={`artifact-${artifact.spaceId}-${artifact.id}`}
      current={current}
      aria-label={`${artifact.name}, ${typeLabel(artifact.type)}${modified ? `, changed ${modified}` : ''}. ${openerLine(resolution)}`}
      onSelect={() => onOpen(artifact)}
    >
      <TreeView.LeadingVisual>
        <Box
          sx={{
            display: 'flex',
            color: resolution.ok ? 'fg.default' : 'fg.subtle',
          }}
        >
          <TypeIcon type={artifact.type} />
        </Box>
      </TreeView.LeadingVisual>
      <Box
        as="span"
        data-spaces-artifact={artifact.id}
        data-openable={resolution.ok ? 'true' : 'false'}
        title={`${artifact.name} — ${openerLine(resolution)}`}
        sx={{ color: resolution.ok ? 'fg.default' : 'fg.muted' }}
      >
        {artifact.name}
      </Box>
      <TreeView.TrailingVisual
        label={
          opening ? 'Opening' : resolution.ok ? modified : resolution.reason
        }
      >
        {opening ? (
          <Spinner size="small" />
        ) : resolution.ok ? (
          <Text sx={{ fontSize: 0, color: 'fg.muted', whiteSpace: 'nowrap' }}>
            {modified}
          </Text>
        ) : (
          <Box sx={{ display: 'flex', color: 'fg.subtle' }}>
            <CircleSlashIcon size={12} />
          </Box>
        )}
      </TreeView.TrailingVisual>
    </TreeView.Item>
  );
};

const SpaceBranch = ({
  space,
  state,
}: {
  space: Space;
  state: SpacesState;
}): JSX.Element => {
  const { resolve, open } = useArtifactOpening();
  const loaded = state.artifacts[space.id];
  const expanded = state.expanded.includes(space.id);
  const shown = useMemo(
    () =>
      (loaded?.data ?? []).filter(artifact =>
        matchesFilter(artifact, state.filter),
      ),
    [loaded?.data, state.filter],
  );
  const groups = useMemo(
    () => byOpenable(groupByType(shown), resolve),
    [shown, resolve],
  );
  const subtreeState =
    !loaded || loaded.status === 'idle'
      ? 'initial'
      : loaded.status === 'loading'
        ? 'loading'
        : 'done';
  return (
    <TreeView.Item
      id={`space-${space.id}`}
      expanded={expanded}
      onExpandedChange={next => toggleSpace(space.id, next)}
      aria-label={`${space.name}, ${space.public ? 'public' : 'private'} space`}
    >
      <TreeView.LeadingVisual>
        <Box sx={{ display: 'flex', color: 'accent.fg' }}>
          <SpaceGlyph space={space} />
        </Box>
      </TreeView.LeadingVisual>
      <Box as="span" sx={{ fontWeight: 'semibold' }}>
        {space.name}
      </Box>
      {loaded?.status === 'ready' ? (
        <TreeView.TrailingVisual label={`${loaded.data.length} artifacts`}>
          <Text sx={{ fontSize: 0, color: 'fg.muted' }}>
            {loaded.data.length}
          </Text>
        </TreeView.TrailingVisual>
      ) : null}
      <TreeView.SubTree
        state={subtreeState}
        count={
          subtreeState === 'loading' && !loaded?.data.length ? 3 : undefined
        }
      >
        {loaded?.status === 'failed' ? (
          <TreeView.Item
            id={`space-${space.id}-failed`}
            onSelect={() =>
              void loadArtifacts(space.id, true).catch(() => undefined)
            }
          >
            <TreeView.LeadingVisual>
              <Box sx={{ display: 'flex', color: 'danger.fg' }}>
                <CircleSlashIcon />
              </Box>
            </TreeView.LeadingVisual>
            <Box as="span" sx={{ color: 'danger.fg' }}>
              Unreadable: {loaded.error}. Choose to try again.
            </Box>
          </TreeView.Item>
        ) : null}
        {loaded?.status === 'ready' && groups.length === 0 ? (
          <TreeView.Item id={`space-${space.id}-empty`}>
            <Box as="span" sx={{ color: 'fg.muted', fontStyle: 'italic' }}>
              {state.filter
                ? 'Nothing here matches the filter'
                : 'No artifact in this space yet'}
            </Box>
          </TreeView.Item>
        ) : null}
        {groups.map(([type, artifacts]) => {
          const resolution = resolve({ type });
          return (
            <TreeView.Item
              key={type}
              id={`space-${space.id}-type-${type}`}
              // The types this application opens are open; the others wait to be asked.
              defaultExpanded={resolution.ok || Boolean(state.filter)}
            >
              <TreeView.LeadingVisual>
                <Box
                  sx={{
                    display: 'flex',
                    color: resolution.ok ? 'fg.muted' : 'fg.subtle',
                  }}
                >
                  <TypeIcon type={type} />
                </Box>
              </TreeView.LeadingVisual>
              <Box
                as="span"
                sx={{ color: resolution.ok ? 'fg.default' : 'fg.muted' }}
              >
                {typeLabel(type, true)}
              </Box>
              <TreeView.TrailingVisual label={`${artifacts.length}`}>
                <Text sx={{ fontSize: 0, color: 'fg.muted' }}>
                  {artifacts.length}
                </Text>
              </TreeView.TrailingVisual>
              <TreeView.SubTree>
                {artifacts.map(artifact => (
                  <ArtifactLeaf
                    key={artifact.id}
                    artifact={artifact}
                    resolution={resolution}
                    opening={state.opening === artifact.id}
                    current={false}
                    onOpen={open}
                  />
                ))}
              </TreeView.SubTree>
            </TreeView.Item>
          );
        })}
      </TreeView.SubTree>
    </TreeView.Item>
  );
};

/** Every space, each opening onto its artifacts grouped by type. */
export const SpacesTree = ({ spaces }: { spaces: Space[] }): JSX.Element => {
  const state = useSpacesState();
  return (
    <Box data-spaces-tree="" sx={{ minWidth: 0 }}>
      <TreeView aria-label="Your spaces" truncate>
        {spaces.map(space => (
          <SpaceBranch key={space.id} space={space} state={state} />
        ))}
      </TreeView>
    </Box>
  );
};

// ---------------------------------------------------------------------------
// The list: the artifacts of one space, as rows or as a table.
// ---------------------------------------------------------------------------

/** The artifacts of the space the list shows, filtered and sorted. */
export const useListedArtifacts = (): {
  artifacts: SpaceArtifact[];
  total: number;
  status: 'idle' | 'loading' | 'ready' | 'failed';
  error?: string;
} => {
  const state = useSpacesState();
  const loaded = state.selected ? state.artifacts[state.selected] : undefined;
  const artifacts = useMemo(
    () =>
      sortArtifacts(
        (loaded?.data ?? []).filter(artifact =>
          matchesFilter(artifact, state.filter),
        ),
        state.sort,
      ),
    [loaded?.data, state.filter, state.sort],
  );
  return {
    artifacts,
    total: loaded?.data.length ?? 0,
    status: loaded?.status ?? 'idle',
    error: loaded?.error,
  };
};

/** One artifact as a row of the narrow list: its icon, name, type and age. */
const ArtifactRow = ({
  artifact,
}: {
  artifact: SpaceArtifact;
}): JSX.Element => {
  const { resolve, open } = useArtifactOpening();
  const { opening } = useSpacesState();
  const resolution = resolve(artifact);
  const modified = formatModified(artifact.modified);
  return (
    <ActionList.Item
      onSelect={() => open(artifact)}
      aria-disabled={resolution.ok ? undefined : true}
      data-spaces-artifact={artifact.id}
      data-openable={resolution.ok ? 'true' : 'false'}
      title={`${artifact.name} — ${openerLine(resolution)}`}
      sx={{ opacity: resolution.ok ? 1 : 0.7 }}
    >
      <ActionList.LeadingVisual>
        <TypeIcon type={artifact.type} />
      </ActionList.LeadingVisual>
      {artifact.name}
      <ActionList.Description variant="block">
        {typeLabel(artifact.type)}
        {modified ? ` · ${modified}` : ''}
        {resolution.ok ? '' : ' · not opened here'}
      </ActionList.Description>
      <ActionList.TrailingVisual>
        {opening === artifact.id ? (
          <Spinner size="small" />
        ) : resolution.ok ? null : (
          <CircleSlashIcon size={12} />
        )}
      </ActionList.TrailingVisual>
    </ActionList.Item>
  );
};

/** The narrow list, for the sidebar. */
export const ArtifactRows = ({
  artifacts,
}: {
  artifacts: SpaceArtifact[];
}): JSX.Element => (
  <ActionList
    variant="full"
    showDividers={false}
    aria-label="The artifacts of this space"
    sx={{ py: 0 }}
  >
    {artifacts.map(artifact => (
      <ArtifactRow key={artifact.id} artifact={artifact} />
    ))}
  </ActionList>
);

const headerCell = {
  px: 3,
  py: 2,
  fontSize: 0,
  fontWeight: 'semibold',
  color: 'fg.muted',
  textAlign: 'left',
  borderBottom: '1px solid',
  borderColor: 'border.default',
  bg: 'canvas.subtle',
  position: 'sticky',
  top: 0,
  zIndex: 1,
} as const;

const bodyCell = {
  px: 3,
  py: 2,
  fontSize: 1,
  borderBottom: '1px solid',
  borderColor: 'border.muted',
  verticalAlign: 'middle',
} as const;

/** The wide list: name, type, last change and what opens it, a row each. */
export const ArtifactTable = ({
  artifacts,
}: {
  artifacts: SpaceArtifact[];
}): JSX.Element => {
  const { resolve, open } = useArtifactOpening();
  const { opening } = useSpacesState();
  return (
    <Box
      as="table"
      data-spaces-table=""
      sx={{
        width: '100%',
        borderCollapse: 'separate',
        borderSpacing: 0,
        tableLayout: 'fixed',
      }}
    >
      <Box as="thead">
        <Box as="tr">
          <Box as="th" scope="col" sx={headerCell}>
            Name
          </Box>
          <Box as="th" scope="col" sx={{ ...headerCell, width: 130 }}>
            Type
          </Box>
          <Box as="th" scope="col" sx={{ ...headerCell, width: 120 }}>
            Modified
          </Box>
          <Box
            as="th"
            scope="col"
            sx={{ ...headerCell, width: 220, textAlign: 'right' }}
          >
            <Box
              as="span"
              sx={{
                position: 'absolute',
                width: 1,
                height: 1,
                overflow: 'hidden',
                clip: 'rect(0 0 0 0)',
              }}
            >
              Open
            </Box>
          </Box>
        </Box>
      </Box>
      <Box as="tbody">
        {artifacts.map(artifact => {
          const resolution = resolve(artifact);
          return (
            <Box
              as="tr"
              key={artifact.id}
              data-spaces-artifact={artifact.id}
              data-openable={resolution.ok ? 'true' : 'false'}
              onDoubleClick={() => resolution.ok && open(artifact)}
              sx={{ '&:hover td': { bg: 'canvas.subtle' } }}
            >
              <Box as="td" sx={bodyCell}>
                <Box
                  sx={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: 2,
                    minWidth: 0,
                  }}
                >
                  <Box
                    sx={{
                      display: 'flex',
                      color: resolution.ok ? 'accent.fg' : 'fg.subtle',
                      flex: '0 0 auto',
                    }}
                  >
                    <TypeIcon type={artifact.type} />
                  </Box>
                  <Box sx={{ minWidth: 0 }}>
                    <Text
                      as="div"
                      sx={{
                        fontWeight: 'semibold',
                        color: resolution.ok ? 'fg.default' : 'fg.muted',
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                        whiteSpace: 'nowrap',
                      }}
                    >
                      {artifact.name}
                    </Text>
                    {artifact.description ? (
                      <Text
                        as="div"
                        sx={{
                          fontSize: 0,
                          color: 'fg.muted',
                          overflow: 'hidden',
                          textOverflow: 'ellipsis',
                          whiteSpace: 'nowrap',
                        }}
                      >
                        {artifact.description}
                      </Text>
                    ) : null}
                  </Box>
                </Box>
              </Box>
              <Box
                as="td"
                sx={{ ...bodyCell, color: 'fg.muted', whiteSpace: 'nowrap' }}
              >
                {typeLabel(artifact.type)}
              </Box>
              <Box
                as="td"
                sx={{
                  ...bodyCell,
                  color: 'fg.muted',
                  fontSize: 0,
                  whiteSpace: 'nowrap',
                }}
              >
                {formatModified(artifact.modified) || '—'}
              </Box>
              <Box as="td" sx={{ ...bodyCell, textAlign: 'right' }}>
                {resolution.ok ? (
                  <Box sx={{ display: 'flex', justifyContent: 'flex-end' }}>
                    <Button
                      size="small"
                      onClick={() => open(artifact)}
                      disabled={opening === artifact.id}
                      aria-label={`${resolution.label}: ${artifact.name}`}
                    >
                      {opening === artifact.id ? 'Opening…' : resolution.label}
                    </Button>
                  </Box>
                ) : (
                  <Box
                    as="span"
                    aria-label={`${artifact.name}: ${resolution.reason}`}
                    sx={{
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: 1,
                      fontSize: 0,
                      color: 'fg.subtle',
                    }}
                  >
                    <CircleSlashIcon size={12} />
                    {resolution.reason}
                  </Box>
                )}
              </Box>
            </Box>
          );
        })}
      </Box>
    </Box>
  );
};

/** Loading, failed or empty, for the list of one space; nothing when there are rows to show. */
export const ListStates = ({
  status,
  error,
  shown,
  total,
  filter,
  spaceId,
}: {
  status: 'idle' | 'loading' | 'ready' | 'failed';
  error?: string;
  shown: number;
  total: number;
  filter: string;
  spaceId?: string;
}): JSX.Element | null => {
  if (!spaceId) {
    return <Quiet>Choose a space to see what it holds.</Quiet>;
  }
  if (status === 'loading' && total === 0) {
    return <Quiet icon={<Spinner size="small" />}>Reading the space…</Quiet>;
  }
  if (status === 'failed') {
    return (
      <Failed
        text={`This space could not be read: ${error}`}
        onRetry={() => void loadArtifacts(spaceId, true).catch(() => undefined)}
      />
    );
  }
  if (status === 'ready' && total === 0) {
    return <Quiet>No artifact in this space yet.</Quiet>;
  }
  if (status === 'ready' && shown === 0) {
    return <Quiet>Nothing in this space matches “{filter}”.</Quiet>;
  }
  return null;
};
