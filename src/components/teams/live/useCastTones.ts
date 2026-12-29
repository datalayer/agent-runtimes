/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Each actor's colour as the current theme and mode draw it: its spec's
 * palette name (`persona.color`, `red`, `violet`) through primer-addons'
 * `usePaletteColor`, as `A2ATeamGraph` draws its members. A name the
 * palette does not have is refused.
 *
 * @module components/teams/live/useCastTones
 */

import { useMemo } from 'react';
import { usePaletteColor } from '@datalayer/primer-addons';
import type { StageCastMember } from './stageLiveTypes';

/** `color-mix` of a colour with transparency: any CSS colour, never an alpha appended to a hex. */
export const mix = (color: string, percent: number): string =>
  `color-mix(in srgb, ${color} ${percent}%, transparent)`;

/** The cast's colours, by member id. */
export function useCastTones(
  cast: readonly StageCastMember[],
): Readonly<Record<string, string>> {
  const paletteColor = usePaletteColor();
  return useMemo(
    () =>
      Object.fromEntries(
        cast.map(member => {
          const tone = paletteColor(member.color);
          if (!tone) {
            throw new Error(
              `${member.name}'s colour "${member.color}" is no colour of the palette.`,
            );
          }
          return [member.id, tone];
        }),
      ),
    [cast, paletteColor],
  );
}
