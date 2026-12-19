/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The person's Datalayer Spaces as frontend tools, run in their page with
 * their own sign-in.
 *
 * - `spacesList()`: the spaces the person belongs to;
 * - `spacesListItems({spaceUid})`: the artifacts of a space, each saying
 *   whether this page opens it;
 * - `spacesListItemsOfType({spaceUid, type})`: its decks, documents,
 *   notebooks or spreadsheets;
 * - `spacesOpenItem({uid, type})`: open an artifact in the plugin of the
 *   page that opens its type (Decks, Docs, Cells, Notebooks), else, when the
 *   Spaces panel is beside the conversation, a document or a notebook in a
 *   tab of it;
 * - `spacesSaveItem({uid?})`: write an artifact open in a tab back to its
 *   space. An artifact opened in another plugin is saved by that plugin.
 *
 * Everything goes through the plugin's source of spaces (`datalayerSpaces`,
 * on `@datalayer/core`'s sign-in and Spacer address, unless the plugin was
 * configured with another). Signed out, or when Spacer refuses, a tool
 * answers in a sentence and throws nothing.
 *
 * @module agents/plugins/spaces/tools
 */

import type { INotebookContent } from '@jupyterlab/nbformat';
import type { OpenArtifactRequest } from '@datalayer/reactor';
import { liveNotebookModel } from '../../../chat/notebook/liveNotebookModel';
import type { FrontendToolDefinition } from '../../../types/tools';
import { conversationOf } from '../../pageTools/conversationScope';
import { revealPanelFor } from '../../shell/sidePanelReveal';
import { datalayerSpaces } from './datalayer';
import {
  openArtifact,
  platformOpening,
  resolveSpacesOpening,
  spacesOpeners,
} from './opening';
import {
  isSpaceItemType,
  openSpaceItem,
  openSpaceItemOf,
  openSpaceItemsOf,
  spaceItemViewId,
  updateSpaceItemContent,
  type SpaceItemType,
} from './openItems';
import { SpacesRefusal, type SpacesSource } from './source';
import { configuredSpacesSource, spaceById } from './store';
import {
  SPACE_ARTIFACT_TYPES,
  SPACES_WORDS,
  isSpaceArtifactType,
} from './words';

export { SPACES_WORDS } from './words';

export const SPACES_LIST = 'spacesList';
export const SPACES_LIST_ITEMS = 'spacesListItems';
export const SPACES_LIST_ITEMS_OF_TYPE = 'spacesListItemsOfType';
export const SPACES_OPEN_ITEM = 'spacesOpenItem';
export const SPACES_SAVE_ITEM = 'spacesSaveItem';

export const SPACES_TOOL_NAMES = [
  SPACES_LIST,
  SPACES_LIST_ITEMS,
  SPACES_LIST_ITEMS_OF_TYPE,
  SPACES_OPEN_ITEM,
  SPACES_SAVE_ITEM,
] as const;

/** An empty notebook: what a notebook without content opens as in a tab. */
const EMPTY_NOTEBOOK: INotebookContent = {
  cells: [],
  metadata: {},
  nbformat: 4,
  nbformat_minor: 5,
};

/** The source the tools read: the plugin's, the Datalayer one by default. */
export const toolSource = (): SpacesSource =>
  configuredSpacesSource() ?? datalayerSpaces;

/** A tool's handler answering a sentence for any refusal or failure. */
function answering<A extends Record<string, unknown>>(
  what: string,
  handler: (args: A, conversation: string) => Promise<unknown>,
): FrontendToolDefinition['handler'] {
  return async (args, context) => {
    try {
      return await handler(args as A, conversationOf(context));
    } catch (error) {
      if (error instanceof SpacesRefusal) {
        return error.message;
      }
      const reason = error instanceof Error ? error.message : String(error);
      return SPACES_WORDS.refused(what, reason);
    }
  };
}

const uidArg = (value: unknown): string =>
  typeof value === 'string' ? value.trim() : '';

/** A space, as the tools answer it. */
export type SpaceSummary = {
  uid: string;
  name: string;
  handle: string;
  variant: string;
  description: string;
};

/** An artifact of a space, as the tools answer it. */
export type SpaceItemSummary = {
  uid: string;
  type: string;
  name: string;
  description: string;
  /** Whether this page opens it: in a plugin of the page, or in a tab. */
  openable: boolean;
};

/** The person's spaces. */
export async function listSpaces(
  source: SpacesSource = toolSource(),
): Promise<SpaceSummary[]> {
  const spaces = await source.listSpaces();
  return spaces.map(space => ({
    uid: space.id,
    name: space.name ?? '',
    handle: space.handle ?? '',
    variant: space.variant ?? '',
    description: space.description ?? '',
  }));
}

/** A space's artifacts, or those of one type, each saying whether this page opens it. */
export async function listSpaceItems(
  spaceUid: string,
  type: string | undefined,
  tabs: boolean,
  source: SpacesSource = toolSource(),
): Promise<SpaceItemSummary[]> {
  const artifacts = await source.listArtifacts(spaceUid);
  const openers = spacesOpeners();
  return artifacts
    .filter(artifact => !type || artifact.type === type)
    .map(artifact => ({
      uid: artifact.id,
      type: artifact.type,
      name: artifact.name,
      description: artifact.description ?? '',
      openable: resolveSpacesOpening(openers, artifact.type, tabs).ok,
    }));
}

/** A document's content in a tab: its Lexical editor state, as JSON text. */
function documentContentOf(content: unknown): string {
  if (content === undefined || content === null || content === '') {
    return '';
  }
  return typeof content === 'string' ? content : JSON.stringify(content);
}

/** A notebook's content in a tab, as nbformat writes it. */
function notebookContentOf(content: unknown): INotebookContent {
  const parsed = typeof content === 'string' ? JSON.parse(content) : content;
  if (parsed && typeof parsed === 'object' && Array.isArray(parsed.cells)) {
    return parsed as INotebookContent;
  }
  return JSON.parse(JSON.stringify(EMPTY_NOTEBOOK)) as INotebookContent;
}

/** Load a document or a notebook from its space and open it in a tab of the conversation. */
export async function loadSpaceItem(
  uid: string,
  type: SpaceItemType,
  conversation = '',
  source: SpacesSource = toolSource(),
) {
  const { artifact, content } = await source.fetchArtifact(uid, type);
  const common = {
    uid,
    name: artifact.name,
    spaceUid: artifact.spaceId || undefined,
  };
  return openSpaceItem(
    type === 'document'
      ? { ...common, type, content: documentContentOf(content) }
      : { ...common, type, content: notebookContentOf(content) },
    conversation,
  );
}

/**
 * Open an artifact in the plugin of the page that opens its type: what the
 * plugin is handed reads the content read here and writes back to the space.
 */
async function openInPlugin(
  uid: string,
  type: string,
  source: SpacesSource,
): Promise<{ name: string; spaceUid: string }> {
  const platform = platformOpening(type);
  if (!platform) {
    throw new Error(`Nothing on this page opens a ${type}.`);
  }
  const { artifact, content } = await source.fetchArtifact(uid, type);
  const space = spaceById(artifact.spaceId);
  const { write } = source.content(artifact);
  const request: OpenArtifactRequest = {
    id: artifact.id,
    type: artifact.type,
    name: artifact.name,
    location: {
      id: artifact.spaceId,
      name: space?.name,
      handle: space?.handle,
    },
    source: source.id,
    content: {
      read: async () => {
        if (content === undefined) {
          throw new Error(`Datalayer holds no content for this ${type}.`);
        }
        return content;
      },
      ...(write ? { write } : {}),
    },
  };
  await openArtifact(platform, request);
  return { name: artifact.name, spaceUid: artifact.spaceId };
}

/**
 * Write an artifact open in a tab back to its space, as its tab holds it now.
 *
 * A notebook's view says its changes every half second, so the model of the
 * notebook drawn in its tab is read at the moment of the save; what it last
 * said is written only when its tab is not drawn. A document's editor says
 * each change as it is made, so what it last said is what it holds.
 */
export async function saveSpaceItem(
  uid: string,
  conversation = '',
  source: SpacesSource = toolSource(),
) {
  const item = openSpaceItemOf(uid, conversation);
  if (!item) {
    throw new SpacesRefusal(SPACES_WORDS.notOpen(uid));
  }
  const artifact = {
    id: uid,
    type: item.type,
    name: item.name,
    spaceId: item.spaceUid ?? '',
  };
  const { write } = source.content(artifact);
  if (!write) {
    throw new SpacesRefusal(
      `${item.name || 'This artifact'} cannot be written back to its space.`,
    );
  }
  if (item.type === 'document') {
    await write(item.current as string);
  } else {
    const live = liveNotebookModel(spaceItemViewId(uid, conversation));
    if (live) {
      updateSpaceItemContent(uid, live, conversation, item.loaded);
    }
    await write(live ?? item.current);
  }
  return item;
}

const SPACE_UID = {
  type: 'string',
  description: 'The uid of the space, as spacesList answers it.',
};

const ARTIFACT_TYPE = {
  type: 'string',
  enum: [...SPACE_ARTIFACT_TYPES],
  description:
    'deck (a slide deck), document (a Lexical rich-text document), notebook (a Jupyter notebook) or spreadsheet (a workbook of sheets).',
};

/**
 * The five tools, run in the page with the person's sign-in. `tabs`: the
 * Spaces panel is placed beside the conversation, so a document or a notebook
 * no plugin of the page opens is opened in a tab of it.
 */
export function spacesTools({
  tabs,
}: {
  tabs: boolean;
}): FrontendToolDefinition[] {
  return [
    {
      name: SPACES_LIST,
      description:
        "Lists the person's Datalayer Spaces (uid, name, handle, variant, description), read with their own sign-in. It reads and changes nothing else. Call it first to find the uid of the space whose artifacts to list.",
      parameters: {
        type: 'object',
        properties: {},
        additionalProperties: false,
      },
      handler: answering('list your spaces', async () => {
        const spaces = await listSpaces();
        return { spaces, total: spaces.length };
      }),
      summaryOf: () => 'Listed the Spaces',
    },
    {
      name: SPACES_LIST_ITEMS,
      description:
        "Lists the artifacts of one of the person's Datalayer Spaces — its decks, documents, notebooks, spreadsheets and the rest — each with its uid, type, name, description and whether this page opens it (openable), given the space's uid from spacesList. It reads and changes nothing. Open one with spacesOpenItem.",
      parameters: {
        type: 'object',
        properties: { spaceUid: SPACE_UID },
        required: ['spaceUid'],
        additionalProperties: false,
      },
      handler: answering('list the artifacts of this space', async args => {
        const spaceUid = uidArg(args.spaceUid);
        if (!spaceUid) {
          throw new SpacesRefusal(SPACES_WORDS.noSpace);
        }
        const items = await listSpaceItems(spaceUid, undefined, tabs);
        return { spaceUid, items, total: items.length };
      }),
      summaryOf: () => 'Listed the artifacts of a space',
    },
    {
      name: SPACES_LIST_ITEMS_OF_TYPE,
      description:
        "Lists the artifacts of one type of one of the person's Datalayer Spaces: its decks, documents, notebooks or spreadsheets, each with its uid, name, description and whether this page opens it (openable). It reads and changes nothing. Open one with spacesOpenItem.",
      parameters: {
        type: 'object',
        properties: { spaceUid: SPACE_UID, type: ARTIFACT_TYPE },
        required: ['spaceUid', 'type'],
        additionalProperties: false,
      },
      handler: answering('list the artifacts of this space', async args => {
        const spaceUid = uidArg(args.spaceUid);
        if (!spaceUid) {
          throw new SpacesRefusal(SPACES_WORDS.noSpace);
        }
        if (!isSpaceArtifactType(args.type)) {
          throw new SpacesRefusal(SPACES_WORDS.noType(args.type));
        }
        const items = await listSpaceItems(spaceUid, args.type, tabs);
        return { spaceUid, type: args.type, items, total: items.length };
      }),
      summaryOf: () => 'Listed the artifacts of a space',
    },
    {
      name: SPACES_OPEN_ITEM,
      description:
        "Opens an artifact of the person's Datalayer Spaces on this page: in the application of the page that opens its type (a deck in Decks, a document in Docs, a spreadsheet in Cells, a notebook in Notebooks), which saves the person's edits back to the space; else, when the Spaces panel is beside the conversation, a document in a Lexical editor or a notebook in a notebook view, in a tab of its own, written back only by spacesSaveItem. Opening an artifact already open loads it again from its space. It answers where it opened (openedIn), or why nothing here opens it.",
      parameters: {
        type: 'object',
        properties: {
          uid: {
            type: 'string',
            description:
              'The uid of the artifact, as spacesListItems answers it.',
          },
          type: ARTIFACT_TYPE,
        },
        required: ['uid', 'type'],
        additionalProperties: false,
      },
      handler: answering('open this artifact', async (args, conversation) => {
        const uid = uidArg(args.uid);
        if (!uid) {
          throw new SpacesRefusal(SPACES_WORDS.noItem);
        }
        if (!isSpaceArtifactType(args.type)) {
          throw new SpacesRefusal(SPACES_WORDS.noType(args.type));
        }
        const opening = resolveSpacesOpening(spacesOpeners(), args.type, tabs);
        if (!opening.ok) {
          throw new SpacesRefusal(opening.reason);
        }
        if (opening.where === 'opener') {
          const opened = await openInPlugin(uid, args.type, toolSource());
          return {
            uid,
            type: args.type,
            name: opened.name,
            spaceUid: opened.spaceUid,
            opened: true,
            // `Open in Decks`: where, in the words of the application's opener.
            openedIn: opening.label.replace(/^Open in /, ''),
          };
        }
        const item = await loadSpaceItem(uid, opening.type, conversation);
        revealPanelFor(SPACES_OPEN_ITEM);
        return {
          uid: item.uid,
          type: item.type,
          name: item.name,
          spaceUid: item.spaceUid ?? '',
          opened: true,
          openedIn: 'a tab of the Spaces panel',
        };
      }),
      summaryOf: () => 'Opened an artifact of a space',
    },
    {
      name: SPACES_SAVE_ITEM,
      description:
        "Saves a document or a notebook open in a tab of the Spaces panel back to its Datalayer Space, as its tab holds it now, the person's edits included: its content replaces the one the space held. Without a uid it saves the artifact whose tab is shown. An artifact opened in another application of the page is saved by that application, not by this tool. Save only when the person asks for it or agreed to it.",
      parameters: {
        type: 'object',
        properties: {
          uid: {
            type: 'string',
            description:
              'The uid of the open artifact to save; the one whose tab is shown when unsaid.',
          },
        },
        additionalProperties: false,
      },
      handler: answering('save this artifact', async (args, conversation) => {
        const held = openSpaceItemsOf(conversation);
        const uid = uidArg(args.uid) || held.selected || '';
        if (!uid) {
          throw new SpacesRefusal(SPACES_WORDS.nothingOpen);
        }
        const item = await saveSpaceItem(uid, conversation);
        return { uid: item.uid, type: item.type, name: item.name, saved: true };
      }),
      summaryOf: () => 'Saved an artifact of a space',
    },
  ];
}

export { isSpaceItemType };
