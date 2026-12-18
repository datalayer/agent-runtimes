/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Where an artifact of a space opens.
 *
 * First in a plugin of the page that opens its type: Decks a deck, Docs a
 * document, Cells a spreadsheet, Notebooks a notebook — each contributes an
 * opener to the reactor's `ArtifactOpeners`. Else, when the Spaces panel is
 * placed beside the conversation, in a tab of it: a document in a Lexical
 * editor, a notebook in a notebook view. Else nowhere, and the reason says
 * so; an artifact is never hidden for it.
 *
 * The plugin records each platform it runs in (`attachSpacesPlatform`), so
 * the agent's tools, which are handed no platform, open through the same
 * openers the browser shows.
 *
 * @module agents/plugins/spaces/opening
 */

import {
  artifactOpeners,
  openArtifact,
  resolveArtifactOpener,
  type ArtifactOpener,
  type ReactorPlatformView,
} from '@datalayer/reactor';
import type { Contribution } from '@datalayer/reactor';
import { isSpaceItemType, type SpaceItemType } from './openItems';

type Platform = Pick<ReactorPlatformView, 'getContributions'>;

/** The plugin's name, the one every placement of it registers under. */
export const SPACES_PLUGIN_NAME = '@datalayer/agent-plugin-spaces';

/** Where an artifact opens, or why it does not. */
export type SpacesOpening =
  | { ok: true; label: string; where: 'opener'; opener: string }
  | { ok: true; label: string; where: 'tab'; type: SpaceItemType }
  | { ok: false; reason: string };

/** The label of an artifact opened in a tab of the Spaces panel. */
export const TAB_LABEL = 'Open in a tab';

const platforms = new Set<Platform>();

/** Open through `platform`'s openers from now on; the returned function stops. */
export function attachSpacesPlatform(platform: Platform): () => void {
  platforms.add(platform);
  return () => {
    platforms.delete(platform);
  };
}

/** Forget every platform (tests). */
export function resetSpacesPlatforms(): void {
  platforms.clear();
}

/** Every opener of the platforms the plugin runs in. */
export function spacesOpeners(): Contribution<ArtifactOpener>[] {
  return [...platforms].flatMap(platform => artifactOpeners(platform));
}

/**
 * Where an artifact of `type` opens, among `openers`: an opener first, else a
 * tab of the panel when `tabs` (the panel is placed) and the panel shows the
 * type, else the opener contract's own reason.
 */
export function resolveSpacesOpening(
  openers: readonly Contribution<ArtifactOpener>[],
  type: string,
  tabs: boolean,
): SpacesOpening {
  const resolution = resolveArtifactOpener(openers, { type });
  if (resolution.ok) {
    return {
      ok: true,
      label: resolution.opener.value.label,
      where: 'opener',
      opener: resolution.opener.id,
    };
  }
  if (tabs && isSpaceItemType(type)) {
    return { ok: true, label: TAB_LABEL, where: 'tab', type };
  }
  return { ok: false, reason: resolution.reason };
}

/** The platform whose openers take `type`, if one does. */
export function platformOpening(type: string): Platform | undefined {
  return [...platforms].find(
    platform => resolveArtifactOpener(artifactOpeners(platform), { type }).ok,
  );
}

export { openArtifact };
