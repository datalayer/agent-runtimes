/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Who is in this session now, and from where: a slim strip under the
 * chat's header. A live dot, then each person's face — overlapping, the
 * agent's owner first and ringed — with a badge for the channel they are
 * connected from (a browser, a terminal, Slack, Discord, WhatsApp…), and a
 * quiet count. Hovering a face says who, their role, their channels and
 * since when (`presentPersonSaid`).
 *
 * Drawn only when somebody besides the viewer is there: alone in a
 * session, there is nobody to show. It says identity, role and channel,
 * never more (`portable/sessionPresence`).
 *
 * @module chat/base/SessionPresenceStrip
 */

import type { JSX } from 'react';
import { Text } from '@primer/react';
import { Box } from '@datalayer/primer-addons';
import {
  BrowserIcon,
  DeviceDesktopIcon,
  DeviceMobileIcon,
  PlugIcon,
  TerminalIcon,
  type Icon,
} from '@primer/octicons-react';
import {
  DiscordMarkBlueIcon,
  SlackIcon,
  VsCodeIcon,
  WhatsappIcon,
} from '@datalayer/icons-react';
import {
  channelSaid,
  emojiOf,
  presentPersonSaid,
  type PresentPerson,
} from '../../portable/sessionPresence';
import type { MessageAuthor } from '../../types/messages';
import { MessageAuthorAvatar } from '../messages/MessageAuthorFace';

/** How many faces are drawn before a `+n`. */
const FACES = 5;

/** Each face's size, and its channel badge's. */
const FACE = 24;
const BADGE = 14;

/** The theme's canvas and accent, as Primer's variables say them in light and dark. */
const CANVAS = 'var(--bgColor-default, var(--color-canvas-default, #fff))';
const ACCENT =
  'var(--borderColor-accent-emphasis, var(--color-accent-emphasis, #0969da))';

/** A channel's mark: octicons for the clients, the hosts' own marks. */
function ChannelMark({ channel }: { channel: string }): JSX.Element {
  const octicon: Record<string, Icon> = {
    web: BrowserIcon,
    cli: TerminalIcon,
    desktop: DeviceDesktopIcon,
    mobile: DeviceMobileIcon,
    api: PlugIcon,
  };
  switch (channel) {
    case 'slack':
      return <SlackIcon size={10} aria-hidden />;
    case 'discord':
      return <DiscordMarkBlueIcon size={10} aria-hidden />;
    case 'whatsapp':
      return <WhatsappIcon size={10} aria-hidden />;
    case 'vscode':
      return <VsCodeIcon size={10} aria-hidden />;
    default: {
      const Mark = octicon[channel] ?? PlugIcon;
      return <Mark size={10} aria-hidden />;
    }
  }
}

/** A present person as a message's author: their face is drawn the same way. */
function authorOf(person: PresentPerson): MessageAuthor {
  return {
    kind: person.uid.startsWith('channel:') ? 'channel' : 'person',
    uid: person.uid,
    name: person.name || person.handle || person.uid,
    handle: person.handle,
    // No avatar here: the profile's emoji, else a person's default one.
    emoji: emojiOf('user', person.emoji),
  };
}

/** One face, ringed for the owner, its channel's badge at its foot. */
function PresentFace({
  person,
  index,
  you,
}: {
  person: PresentPerson;
  index: number;
  you: boolean;
}): JSX.Element {
  const said = `${presentPersonSaid(person)}${you ? ' (you)' : ''}`;
  // The first channel is the badge; the tooltip says them all.
  const channel = person.channels[0] ?? 'api';
  return (
    <Box
      as="li"
      title={said}
      aria-label={said}
      data-present={person.uid}
      data-present-role={person.role}
      data-present-channels={person.channels.join(' ')}
      sx={{
        position: 'relative',
        listStyle: 'none',
        width: FACE,
        height: FACE,
        ml: index === 0 ? 0 : '-6px',
        zIndex: FACES - index,
        borderRadius: '50%',
        // A ring of the canvas between faces; the owner's in the accent.
        boxShadow:
          person.role === 'owner'
            ? `0 0 0 2px ${CANVAS}, 0 0 0 3.5px ${ACCENT}`
            : `0 0 0 2px ${CANVAS}`,
        transition: 'transform 120ms ease-out',
        '&:hover': { transform: 'translateY(-2px)', zIndex: FACES + 1 },
        '@media (prefers-reduced-motion: reduce)': {
          transition: 'none',
          '&:hover': { transform: 'none' },
        },
      }}
    >
      <MessageAuthorAvatar author={authorOf(person)} size={FACE} />
      <Box
        aria-hidden
        title={channelSaid(channel)}
        sx={{
          position: 'absolute',
          right: '-4px',
          bottom: '-4px',
          width: BADGE,
          height: BADGE,
          borderRadius: '50%',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          bg: 'canvas.default',
          color: 'fg.muted',
          border: '1px solid',
          borderColor: 'border.default',
        }}
      >
        <ChannelMark channel={channel} />
      </Box>
    </Box>
  );
}

/** Who is in this session now, and from where. */
export function SessionPresenceStrip({
  people,
  viewerUid,
}: {
  /** Who is there, the owner first (`presentPeopleOf`). */
  people: PresentPerson[];
  /** The viewer's uid: said `you`, and alone they see no strip. */
  viewerUid?: string;
}): JSX.Element | null {
  const others = people.filter(person => person.uid !== viewerUid);
  if (others.length === 0) return null;
  const shown = people.slice(0, FACES);
  const more = people.length - shown.length;
  const channels = Array.from(
    new Set(people.flatMap(person => person.channels)),
  ).map(channelSaid);
  const count = `${people.length} here`;
  return (
    <Box
      role="group"
      aria-label={`${count}: ${people.map(person => presentPersonSaid(person)).join('; ')}`}
      data-session-presence={people.length}
      sx={{
        display: 'flex',
        alignItems: 'center',
        gap: 2,
        px: 3,
        py: 1,
        minHeight: 34,
        borderBottom: '1px solid',
        borderColor: 'border.muted',
        bg: 'canvas.subtle',
      }}
    >
      {/* Live: a dot that breathes while anybody is here. */}
      <Box
        aria-hidden
        sx={{
          width: 8,
          height: 8,
          flexShrink: 0,
          borderRadius: '50%',
          bg: 'success.emphasis',
          '@keyframes sessionPresenceBreath': {
            '0%': { opacity: 1, transform: 'scale(1)' },
            '50%': { opacity: 0.45, transform: 'scale(0.8)' },
            '100%': { opacity: 1, transform: 'scale(1)' },
          },
          animation: 'sessionPresenceBreath 2.4s ease-out infinite',
          '@media (prefers-reduced-motion: reduce)': { animation: 'none' },
        }}
      />
      <Box
        as="ul"
        sx={{ display: 'flex', alignItems: 'center', m: 0, p: 0, pl: '2px' }}
      >
        {shown.map((person, index) => (
          <PresentFace
            key={person.uid}
            person={person}
            index={index}
            you={person.uid === viewerUid}
          />
        ))}
      </Box>
      {more > 0 ? (
        <Text sx={{ fontSize: 0, color: 'fg.muted', fontWeight: 'semibold' }}>
          +{more}
        </Text>
      ) : null}
      <Text
        sx={{
          fontSize: 0,
          color: 'fg.muted',
          ml: 1,
          whiteSpace: 'nowrap',
          overflow: 'hidden',
          textOverflow: 'ellipsis',
        }}
      >
        <Text sx={{ color: 'fg.default', fontWeight: 'semibold' }}>
          {count}
        </Text>
        {channels.length ? ` · ${channels.join(', ')}` : ''}
      </Text>
    </Box>
  );
}
