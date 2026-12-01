/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The tools an agent keeps, depending on what is on screen.
 *
 * With an editor open, the agent has that editor's own tools — not every
 * editor's: the notebook and the document plugins mount together whenever a
 * workspace offers a choice of either (an `editorSelector`, or a fixed
 * `defaultEditor` with the other still reachable), and their contributions
 * used to reach the model together regardless of which one was actually on
 * screen — asking about a failure while the document was open ran the
 * notebook's cell tools instead of the document's block ones, because
 * nothing excluded the surface that was not showing (see
 * `isInactiveSurfaceContribution`).
 *
 * In the chat view — no editor on screen at all — the notebook and the
 * document are still mounted, out of sight, so every tool would still
 * *work*, but a cell inserted into a notebook nobody is looking at is a
 * change the person did not see happen. So there the agent keeps only the
 * ones that leave the editors as they are — `executeCodeInNotebook` and
 * `executeCodeInDocument`, whose outputs stream onto the conversation, and
 * the read and list tools, so it can still answer from what is there.
 *
 * Names are matched by their reference form, their raw `datalayer_` form and
 * their public form (`notebookReadAllCells`) alike, since the adapter
 * registers whichever the definition carries and the chat hands the model
 * the public one.
 *
 * @module agents/plugins/chat/chatViewTools
 */

/**
 * The reference name, with the adapter's prefix, the editor suffix and the
 * public name's editor prefix off (`notebookReadAllCells` reads as
 * `readAllCells`, `frontendToolNames`): for classification only, the tool
 * keeps its name.
 */
function bareName(name: string): string {
  const bare = name.replace(/^datalayer_/, '').replace(/_lexical$/, '');
  const unprefixed = bare.replace(/^(notebook|document)(?=[A-Z])/, '');
  return unprefixed === bare
    ? bare
    : `${unprefixed[0].toLowerCase()}${unprefixed.slice(1)}`;
}

/** Whether a tool changes nothing on an editor. */
export function isChatViewTool(name: string): boolean {
  const bare = bareName(name);
  return (
    /^executeCodeIn(Notebook|Document)$/.test(bare) ||
    /^(read|list)[A-Z]/.test(bare)
  );
}

/** The subset of `tools` an agent is handed while no editor is on screen. */
export function toolsForChatView<T extends { name: string }>(
  tools: T[],
  /** Names a contribution vouched for (`chatView: true`), kept regardless. */
  keep?: ReadonlySet<string>,
): T[] {
  return tools.filter(
    tool => keep?.has(tool.name) || isChatViewTool(tool.name),
  );
}

/**
 * The order tool contributions are merged in, by their contribution id.
 *
 * The notebook and the document used to ship an `executeCode` under one
 * reference name, and which contribution arrived first decided which won —
 * a race, and in the chat view the document's would answer "No active kernel
 * session" to a request the notebook's could serve. The names are specific
 * now (`executeCodeInNotebook`, `executeCodeInDocument`), so nothing is
 * shadowed; the order is kept deterministic all the same, because "first
 * wins" should never again depend on which lazy import landed first.
 *
 * The editor on screen goes first; with none on screen, the notebook does.
 * Everything else keeps its relative order.
 */
export function orderToolContributions<T extends { value: { id: string } }>(
  entries: readonly T[],
  activeSurfaceId: string | undefined,
): T[] {
  const rank = (entry: T): number => {
    if (activeSurfaceId && entry.value.id === `${activeSurfaceId}-tools`) {
      return 0;
    }
    return entry.value.id === 'notebook-tools' ? 1 : 2;
  };
  return entries
    .map((entry, index) => ({ entry, index, rank: rank(entry) }))
    .sort((a, b) => a.rank - b.rank || a.index - b.index)
    .map(item => item.entry);
}

/**
 * Whether a contribution's tools belong to a surface that is not the one on
 * screen.
 *
 * A contribution named `${surfaceId}-tools`, by the notebook and document
 * plugins' own convention, belongs to that one editor. With no editor active
 * (`activeSurfaceId` undefined — the chat view), nothing is excluded here:
 * every surface's tools are still candidates, narrowed instead by
 * `toolsForChatView`. A contribution whose id doesn't follow the
 * `-tools` convention, or whose surface isn't one of `surfaceIds` at all
 * (a host's own tools, say), is never excluded — this only ever withholds
 * another *editor's* tools, never a tool that was never tied to one.
 */
export function isInactiveSurfaceContribution(
  id: string,
  surfaceIds: ReadonlySet<string>,
  activeSurfaceId: string | undefined,
): boolean {
  if (!activeSurfaceId || !id.endsWith('-tools')) {
    return false;
  }
  const surfaceId = id.slice(0, -'-tools'.length);
  return surfaceIds.has(surfaceId) && surfaceId !== activeSurfaceId;
}

/** A tool contribution as the chat merges it: the plugin that gave it and what it gives. */
export type ToolContributionEntry<W, T extends { name: string }> = {
  plugin: string;
  value: {
    id: string;
    tools: (workspace: W) => T[];
    chatView?: boolean;
  };
};

/**
 * The agent's frontend tools, one per name: the editors' contributions and
 * the chat's extras (a side panel's document or notebook, a host page's own
 * tools).
 *
 * First name wins, so the order decides. The editor on screen goes first and
 * owns the shared names. With none on screen, the extras go first (the user,
 * 24 November 2026: "create a notebook and document fails"): a side panel's
 * document or notebook names its tools as the workspace's surfaces do, and
 * those surfaces, contributed first, shadowed them; the chat view's filter
 * then left the agent their read tools alone, on an editor nobody had
 * opened. With no editor on screen, the chat view keeps only what leaves the
 * editors alone, plus what a contribution vouched for and the extras.
 */
export function mergeFrontendTools<W, T extends { name: string }>(opts: {
  contributions: readonly ToolContributionEntry<W, T>[];
  workspace: W;
  extras: readonly T[];
  surfaceIds: ReadonlySet<string>;
  activeSurfaceId: string | undefined;
}): T[] {
  const { contributions, workspace, extras, surfaceIds, activeSurfaceId } =
    opts;
  const merged: T[] = [];
  const owners = new Map<string, string>();
  const keep = new Set<string>();
  const foldExtras = () => {
    for (const tool of extras) {
      if (owners.has(tool.name)) {
        continue;
      }
      owners.set(tool.name, 'chat-extras');
      merged.push(tool);
      keep.add(tool.name);
    }
  };
  const extrasFirst = !activeSurfaceId;
  if (extrasFirst) {
    foldExtras();
  }
  for (const entry of orderToolContributions(contributions, activeSurfaceId)) {
    if (
      isInactiveSurfaceContribution(entry.value.id, surfaceIds, activeSurfaceId)
    ) {
      continue;
    }
    let tools: T[];
    try {
      tools = entry.value.tools(workspace);
    } catch (error) {
      // One broken contributor must not cost the agent every tool.
      console.warn(
        `[agent] frontend tools from '${entry.plugin}' failed:`,
        error,
      );
      continue;
    }
    for (const tool of tools) {
      const owner = owners.get(tool.name);
      if (owner) {
        // The extras owning a name with no editor on screen is the rule, not a clash.
        if (owner !== 'chat-extras') {
          console.warn(
            `[agent] frontend tool '${tool.name}' from '${entry.plugin}' is shadowed by the one from '${owner}'.`,
          );
        }
        continue;
      }
      owners.set(tool.name, entry.plugin);
      merged.push(tool);
      if (entry.value.chatView) {
        keep.add(tool.name);
      }
    }
  }
  if (!extrasFirst) {
    foldExtras();
  }
  return activeSurfaceId ? merged : toolsForChatView(merged, keep);
}
