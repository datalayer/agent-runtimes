/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * An agent's face, on the principle of a person's: the
 * avatar a profile chooses at `/settings/profile`, from the same set
 * of drawings, on the same tinted disc, drawn by core's
 * `PrincipalAvatar` — an agent is a principal, and is drawn as one.
 *
 * Unchosen, the avatar is the agent's `emoji` on that disc, and the
 * banner is the one its id seeds, as a person's is seeded by their handle.
 * An agent that kept the default face (the eyes) is drawn with the
 * agents icon instead, the mark the header and the sidebar give agents.
 *
 * @module agents/composer/AgentAvatar
 */

import type { JSX } from 'react';
import { AppsIcon } from '@primer/octicons-react';
import { EntityAvatar } from '@datalayer/primer-addons';
import { agentShapeVars } from '@datalayer/primer-addons/lib/theme';
import {
  PRINCIPAL_BANNERS,
  PrincipalAvatar,
  getPrincipalBannerForSeed,
  principalAvatarOf,
} from '@datalayer/core/lib/components/principal';
import { emojiAvatar } from '@datalayer/core/lib/components/avatars/avatarChoice';
import { DEFAULT_EMOJI } from '../agents/agentspec';
import type { AgentSpec } from '../../types/agentspecs';

export type AgentFace = {
  /** The agent's id: what seeds its banner. */
  id: string;
  name?: string;
  /** Its emoji: the avatar until one is chosen, and its face where only text goes. */
  emoji?: string;
  /**
   * The avatar chosen for it, as it is kept: `emoji:…` or
   * `@datalayer/icons-react:…` (core's `avatarChoice`).
   */
  avatar?: string;
  /** The banner chosen for it, by name, from the profile's set. */
  banner?: string;
};

/**
 * The three sizes of a face, and no other: the page, a header or
 * a card, a line of a list — read from the `agent` theme's tokens.
 */
export type FaceSize = 'large' | 'medium' | 'small';

export const FACE_SIZES: Record<FaceSize, number> = {
  large: parseInt(agentShapeVars['--agent-face-large'] ?? '72', 10),
  medium: parseInt(agentShapeVars['--agent-face-medium'] ?? '40', 10),
  small: parseInt(agentShapeVars['--agent-face-small'] ?? '20', 10),
};

/** The avatar chosen, when it is one (an emoji or a drawing of the set); otherwise none. */
export const avatarOf = (face: AgentFace): string | undefined =>
  principalAvatarOf(face.avatar) ? face.avatar : undefined;

/** The banner chosen, or the one its id seeds. */
export const bannerOf = (face: AgentFace): string =>
  face.banner && PRINCIPAL_BANNERS.some(option => option.name === face.banner)
    ? face.banner
    : getPrincipalBannerForSeed(face.id);

/** An agent's face, as its Agentspec gives it. */
export const faceOfAgentspec = (
  spec: Pick<AgentSpec, 'id' | 'name' | 'emoji' | 'avatar' | 'banner'>,
): AgentFace => ({
  id: spec.id || 'app',
  name: spec.name,
  emoji: spec.emoji || DEFAULT_EMOJI,
  avatar: spec.avatar,
  banner: spec.banner,
});

export function AgentAvatar({
  face,
  size = 'small',
  ring = false,
}: {
  face: AgentFace;
  size?: FaceSize;
  ring?: boolean;
}): JSX.Element {
  const avatar = avatarOf(face);
  const px = FACE_SIZES[size];
  if (!avatar && (!face.emoji || face.emoji === DEFAULT_EMOJI)) {
    return (
      <EntityAvatar
        alt={face.name}
        data-agent-icon
        size={px}
        // An agent is not a person: the theme's corner, not a circle.
        shape="rounded"
        ring={ring}
      >
        <AppsIcon size={Math.max(12, Math.round(px * 0.55))} />
      </EntityAvatar>
    );
  }
  return (
    <PrincipalAvatar
      kind="service"
      // Unchosen, the avatar is the agent's emoji.
      avatar={avatar ?? (face.emoji ? emojiAvatar(face.emoji) : undefined)}
      alt={face.name}
      size={px}
      // An agent's face takes the theme's corner, as an agent's does.
      square
      ring={ring}
    />
  );
}

export default AgentAvatar;
