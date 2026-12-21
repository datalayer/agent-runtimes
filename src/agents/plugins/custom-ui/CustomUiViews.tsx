/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * How a custom UI is drawn, from its definition and a result: the message
 * card, the button and the indicator. Pure of any chat: each takes
 * `{ definition, result?, onSend? }`, so that the Studio draws a definition
 * with a sample result, and the generic plugins (`agents/plugins/custom-ui`)
 * with the tool's.
 *
 * Every value is React text: no HTML, no link, no image. A click sends one
 * visible turn in the person's name — `onSend`, else the chat's — and
 * nothing else: no tool call, no request of its own.
 *
 * @module agents/plugins/custom-ui/CustomUiViews
 */

import { useState, type ComponentType, type JSX } from 'react';
import { Box } from '@datalayer/primer-addons';
import { Button, Text } from '@primer/react';
import {
  AlertIcon,
  BellIcon,
  BriefcaseIcon,
  CalendarIcon,
  CheckCircleIcon,
  CheckIcon,
  ClockIcon,
  CommentIcon,
  CreditCardIcon,
  DatabaseIcon,
  FileIcon,
  GlobeIcon,
  GraphIcon,
  HeartIcon,
  InboxIcon,
  InfoIcon,
  ListUnorderedIcon,
  LocationIcon,
  PackageIcon,
  PaperAirplaneIcon,
  PeopleIcon,
  PersonIcon,
  RocketIcon,
  SearchIcon,
  ShieldCheckIcon,
  StarIcon,
  SyncIcon,
  TagIcon,
  TasklistIcon,
  TrophyIcon,
  XCircleIcon,
  ZapIcon,
  type IconProps,
} from '@primer/octicons-react';
import { Chip } from '../../toolCards/chrome';
import {
  CardFrame,
  useToolCardBusy,
  useToolCardSend,
  type ToolCardSend,
} from '../../toolCards/kit';
import {
  fillCustomUiTurn,
  formatCustomUiValue,
  readCustomUiPath,
  type CustomUi,
  type CustomUiIcon,
} from './customUi';

/** Each icon of `CUSTOM_UI_ICONS`, by its octicon name. */
export const CUSTOM_UI_ICON_COMPONENTS: Readonly<
  Record<CustomUiIcon, ComponentType<IconProps>>
> = {
  alert: AlertIcon,
  bell: BellIcon,
  briefcase: BriefcaseIcon,
  calendar: CalendarIcon,
  check: CheckIcon,
  'check-circle': CheckCircleIcon,
  clock: ClockIcon,
  comment: CommentIcon,
  'credit-card': CreditCardIcon,
  database: DatabaseIcon,
  file: FileIcon,
  globe: GlobeIcon,
  graph: GraphIcon,
  heart: HeartIcon,
  inbox: InboxIcon,
  info: InfoIcon,
  'list-unordered': ListUnorderedIcon,
  location: LocationIcon,
  package: PackageIcon,
  'paper-airplane': PaperAirplaneIcon,
  people: PeopleIcon,
  person: PersonIcon,
  rocket: RocketIcon,
  search: SearchIcon,
  'shield-check': ShieldCheckIcon,
  star: StarIcon,
  sync: SyncIcon,
  tag: TagIcon,
  tasklist: TasklistIcon,
  trophy: TrophyIcon,
  'x-circle': XCircleIcon,
  zap: ZapIcon,
};

export const CUSTOM_UI_WORDS = {
  /** Under a card's action once it was sent. */
  sent: 'Sent as your turn',
  /** A field with nothing at its path. */
  empty: '—',
  /** A button's or an action's title. */
  sends: (turn: string) => `Sends as your turn: ${turn}`,
} as const;

export type CustomUiViewProps = {
  /** The definition, as the agent's spec says it. */
  definition: CustomUi;
  /** The tool's result it reads (a message card, an indicator); a sample in the Studio. */
  result?: unknown;
  /**
   * Sends a turn in the person's name; the chat's when unsaid. Without
   * either, its buttons are drawn and take no press.
   */
  onSend?: ToolCardSend;
};

const iconOf = (definition: CustomUi): ComponentType<IconProps> | undefined =>
  definition.icon
    ? CUSTOM_UI_ICON_COMPONENTS[definition.icon as CustomUiIcon]
    : undefined;

/** The send a view uses: its own, else the chat's. */
function useSend(onSend: ToolCardSend | undefined): ToolCardSend | undefined {
  const chat = useToolCardSend();
  return onSend ?? chat;
}

/**
 * A message card: the definition's name, its fields as a labelled list,
 * each value at its path of the result, formatted; its actions as buttons,
 * each sending its turn filled from the result.
 */
export function CustomUiMessageCard({
  definition,
  result,
  onSend,
}: CustomUiViewProps): JSX.Element {
  const send = useSend(onSend);
  const busy = useToolCardBusy();
  const [sent, setSent] = useState<number | undefined>(undefined);
  const fields = definition.fields ?? [];
  const actions = definition.actions ?? [];
  return (
    <CardFrame title={definition.name}>
      <Box data-custom-ui={definition.id}>
        {fields.length > 0 ? (
          <Box
            as="dl"
            sx={{
              display: 'grid',
              gridTemplateColumns: 'minmax(96px, max-content) 1fr',
              columnGap: 3,
              rowGap: 1,
              m: 0,
              fontSize: 1,
            }}
          >
            {fields.map((field, index) => {
              const shown = formatCustomUiValue(
                readCustomUiPath(result, field.path),
                field.format,
              );
              return (
                <Box
                  key={`${field.path}-${index}`}
                  sx={{ display: 'contents' }}
                >
                  <Box as="dt" sx={{ color: 'fg.muted' }}>
                    {field.label}
                  </Box>
                  <Box as="dd" sx={{ m: 0, overflowWrap: 'anywhere' }}>
                    {shown || CUSTOM_UI_WORDS.empty}
                  </Box>
                </Box>
              );
            })}
          </Box>
        ) : null}
        {actions.length > 0 ? (
          <Box
            sx={{
              display: 'flex',
              flexWrap: 'wrap',
              alignItems: 'center',
              gap: 2,
              mt: fields.length > 0 ? 3 : 0,
            }}
          >
            {actions.map((action, index) => {
              const turn = fillCustomUiTurn(action.send, result);
              const unavailable = !send || busy || sent !== undefined;
              return (
                <Button
                  key={`${action.label}-${index}`}
                  size="small"
                  variant={index === 0 ? 'primary' : 'default'}
                  title={CUSTOM_UI_WORDS.sends(turn)}
                  // Not `disabled`, which would drop the keyboard's focus.
                  aria-disabled={unavailable || undefined}
                  sx={{
                    '&[aria-disabled="true"]': {
                      opacity: 0.5,
                      cursor: 'default',
                    },
                  }}
                  onClick={() => {
                    if (!unavailable && send(turn)) {
                      setSent(index);
                    }
                  }}
                >
                  {action.label}
                </Button>
              );
            })}
            {sent !== undefined ? (
              <Box
                display="inline-flex"
                alignItems="center"
                sx={{ gap: 1, color: 'fg.muted', fontSize: 0 }}
                data-custom-ui-sent=""
              >
                <PaperAirplaneIcon size={12} />
                <Text>{CUSTOM_UI_WORDS.sent}</Text>
              </Box>
            ) : null}
          </Box>
        ) : null}
      </Box>
    </CardFrame>
  );
}

/**
 * A button: its name, its icon, and the turn it sends in the person's name
 * on a press; none while the agent answers.
 */
export function CustomUiButton({
  definition,
  onSend,
}: CustomUiViewProps): JSX.Element {
  const send = useSend(onSend);
  const busy = useToolCardBusy();
  const turn = definition.send ?? '';
  const unavailable = !send || busy;
  return (
    <Button
      size="small"
      leadingVisual={iconOf(definition)}
      title={CUSTOM_UI_WORDS.sends(turn)}
      aria-disabled={unavailable || undefined}
      data-custom-ui={definition.id}
      sx={{
        whiteSpace: 'nowrap',
        '&[aria-disabled="true"]': { opacity: 0.5, cursor: 'default' },
      }}
      onClick={() => {
        if (!unavailable) {
          send(turn);
        }
      }}
    >
      {definition.name}
    </Button>
  );
}

/**
 * An indicator: a chip with its name and the value at its path of the
 * result, formatted; nothing before a result, nor where it holds nothing
 * at that path.
 */
export function CustomUiIndicator({
  definition,
  result,
}: CustomUiViewProps): JSX.Element | null {
  if (result === undefined || !definition.path) {
    return null;
  }
  const shown = formatCustomUiValue(
    readCustomUiPath(result, definition.path),
    definition.format,
  );
  if (!shown) {
    return null;
  }
  const Icon = iconOf(definition);
  return (
    <Chip title={`${definition.name}: ${shown}`} data={definition.id}>
      <Box
        as="span"
        sx={{ display: 'inline-flex', alignItems: 'center', gap: 1 }}
      >
        {Icon ? <Icon size={12} /> : null}
        <span>{`${definition.name}: ${shown}`}</span>
      </Box>
    </Chip>
  );
}
