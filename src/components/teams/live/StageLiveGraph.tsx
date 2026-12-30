/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A live stage, drawn on the `minimal` backdrop's dark ground: each actor a
 * glowing disc in its own colour with its icon, the actors in columns by
 * their group (the attackers, the defenders); each prop a small tile beside
 * the member that guards it, its state on its badge (ok, probed, breached,
 * protected, isolated). A message sends a light along the edge between two
 * members; an action sparks from its member to its target and leaves a
 * trace in its outcome's colour, the latest one per pair. Hovered or
 * focused, an actor, a prop or a trace shows its details; a click keeps
 * them, a second click or Escape closes them.
 *
 * Fast by construction: the layout is worked out once per size and cast,
 * each node is memoized on what it draws, and the lights travel on one
 * canvas (`StagePulses`), never through React.
 *
 * @module components/teams/live/StageLiveGraph
 */

import type { CSSProperties, JSX, KeyboardEvent } from 'react';
import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Box } from '@datalayer/primer-addons';
import type {
  StageActionEvent,
  StageCastMember,
  StageProp,
} from './stageLiveTypes';
import type { StageLiveState } from './stageLiveReducer';
import { layoutStage, type StagePoint } from './stageLayout';
import { StageIcon } from './stageIcons';
import { StagePulses, type StagePulse } from './StagePulses';
import { mix, useCastTones } from './useCastTones';
import {
  OUTCOME_COLORS,
  PROP_STATE_COLORS,
  PROTOCOL_WORDS,
  STAGE_GROUND,
} from './stageColors';

/** Two ends the page asks the graph to show: a line of the feed, clicked. */
export type StageHighlight = { from: string; to: string } | null;

export interface StageLiveGraphProps {
  state: StageLiveState;
  /** The market's colour: the main actor's ring, the group labels. */
  accent: string;
  /** Its height, in pixels. */
  height?: number;
  /** The ends of the line chosen in the feed: drawn with a halo. */
  highlight?: StageHighlight;
  /** What a screen reader hears the stage is. */
  label: string;
}

const MEMBER_SIZE = 54;
const PROP_SIZE = 34;

/** What a details' card is about. */
type Target =
  | { kind: 'member'; id: string }
  | { kind: 'prop'; id: string }
  | { kind: 'trace'; id: string };

const sameTarget = (a: Target | null, b: Target | null): boolean =>
  !!a && !!b && a.kind === b.kind && a.id === b.id;

const CSS = `
[data-stage-live-graph] [data-stage-member] { transition: transform 200ms ease-out; }
[data-stage-live-graph] [data-stage-member]:hover, [data-stage-live-graph] [data-stage-member]:focus-visible { transform: translate(-50%, -50%) scale(1.08) !important; }
[data-stage-live-graph] button { font: inherit; }
[data-stage-live-graph] button:focus-visible { outline: 2px solid ${STAGE_GROUND.fg}; outline-offset: 3px; }
@keyframes stageLiveBreathe { 0%, 100% { opacity: .35; transform: scale(1); } 50% { opacity: .9; transform: scale(1.22); } }
@keyframes stageLiveAlarm { 0%, 100% { box-shadow: 0 0 0 0 rgba(251,113,133,.65); } 50% { box-shadow: 0 0 0 7px rgba(251,113,133,0); } }
@keyframes stageLiveFlash { 0% { stroke-opacity: 1; stroke-width: 3.2; } 100% { stroke-opacity: .5; stroke-width: 1.4; } }
[data-stage-working="true"] [data-stage-ring] { animation: stageLiveBreathe 1.8s ease-in-out infinite; }
[data-stage-prop-state="breached"] [data-stage-prop-tile] { animation: stageLiveAlarm 1.4s ease-out infinite; }
[data-stage-trace-new] { animation: stageLiveFlash 1.6s ease-out forwards; }
@media (prefers-reduced-motion: reduce) {
  [data-stage-live-graph] *, [data-stage-live-graph] [data-stage-member] { animation: none !important; transition: none !important; }
}
`;

/** One actor: its disc, its icon, its name under it. */
const MemberNode = memo(function MemberNode({
  member,
  tone,
  at,
  working,
  main,
  accent,
  lit,
  onPeek,
  onToggle,
  expanded,
  detailsId,
}: {
  member: StageCastMember;
  /** Its colour, as the theme draws its palette name. */
  tone: string;
  at: StagePoint;
  working: boolean;
  main: boolean;
  accent: string;
  lit: boolean;
  onPeek: (target: Target | null) => void;
  onToggle: (target: Target) => void;
  expanded: boolean;
  detailsId: string;
}): JSX.Element {
  const target = useMemo<Target>(
    () => ({ kind: 'member', id: member.id }),
    [member.id],
  );
  const ring = main ? accent : tone;
  return (
    <button
      type="button"
      data-stage-member={member.id}
      data-stage-working={working ? 'true' : 'false'}
      aria-label={`${member.name}, ${member.group}`}
      aria-expanded={expanded}
      aria-describedby={expanded ? detailsId : undefined}
      onPointerEnter={() => onPeek(target)}
      onPointerLeave={() => onPeek(null)}
      onFocus={() => onPeek(target)}
      onBlur={() => onPeek(null)}
      onClick={() => onToggle(target)}
      style={{
        position: 'absolute',
        left: at.x,
        top: at.y,
        transform: 'translate(-50%, -50%)',
        width: MEMBER_SIZE,
        height: MEMBER_SIZE,
        padding: 0,
        border: 0,
        borderRadius: '50%',
        background: 'transparent',
        cursor: 'pointer',
        zIndex: 3,
      }}
    >
      <span
        data-stage-ring=""
        aria-hidden="true"
        style={{
          position: 'absolute',
          inset: -8,
          borderRadius: '50%',
          background: `radial-gradient(circle, ${mix(tone, 33)} 0%, transparent 70%)`,
          opacity: 0.45,
        }}
      />
      <span
        aria-hidden="true"
        style={{
          position: 'absolute',
          inset: 0,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          borderRadius: '50%',
          background: `radial-gradient(circle at 40% 35%, #1b2540 0%, ${STAGE_GROUND.card} 70%)`,
          border: `${main ? 2 : 1.5}px solid ${ring}`,
          boxShadow: [
            `0 0 14px ${mix(tone, 40)}`,
            lit
              ? `0 0 0 4px ${STAGE_GROUND.bg}, 0 0 0 6px ${STAGE_GROUND.fg}`
              : '',
          ]
            .filter(Boolean)
            .join(', '),
        }}
      >
        <StageIcon name={member.icon} size={28} />
      </span>
      <span
        aria-hidden="true"
        style={{
          position: 'absolute',
          top: MEMBER_SIZE + 6,
          left: '50%',
          transform: 'translateX(-50%)',
          whiteSpace: 'nowrap',
          fontFamily: 'var(--fontStack-monospace, ui-monospace, monospace)',
          fontSize: 11,
          letterSpacing: '0.02em',
          color: main ? STAGE_GROUND.fg : STAGE_GROUND.muted,
        }}
      >
        {member.name}
      </span>
    </button>
  );
});

/** One prop: a tile with its icon, its state on its badge. */
const PropNode = memo(function PropNode({
  prop,
  at,
  lit,
  onPeek,
  onToggle,
  expanded,
  detailsId,
}: {
  prop: StageProp;
  at: StagePoint;
  lit: boolean;
  onPeek: (target: Target | null) => void;
  onToggle: (target: Target) => void;
  expanded: boolean;
  detailsId: string;
}): JSX.Element {
  const target = useMemo<Target>(
    () => ({ kind: 'prop', id: prop.id }),
    [prop.id],
  );
  const tone = PROP_STATE_COLORS[prop.state];
  return (
    <button
      type="button"
      data-stage-prop={prop.id}
      data-stage-prop-state={prop.state}
      aria-label={`${prop.label}, ${prop.state}`}
      aria-expanded={expanded}
      aria-describedby={expanded ? detailsId : undefined}
      onPointerEnter={() => onPeek(target)}
      onPointerLeave={() => onPeek(null)}
      onFocus={() => onPeek(target)}
      onBlur={() => onPeek(null)}
      onClick={() => onToggle(target)}
      style={{
        position: 'absolute',
        left: at.x,
        top: at.y,
        transform: 'translate(-50%, -50%)',
        width: PROP_SIZE,
        height: PROP_SIZE,
        padding: 0,
        border: 0,
        background: 'transparent',
        cursor: 'pointer',
        zIndex: 2,
      }}
    >
      <span
        data-stage-prop-tile=""
        aria-hidden="true"
        style={{
          position: 'absolute',
          inset: 0,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          borderRadius: 'var(--borderRadius-medium)',
          background: STAGE_GROUND.card,
          border: `1.5px solid ${tone}`,
          boxShadow: lit
            ? `0 0 0 3px ${STAGE_GROUND.bg}, 0 0 0 5px ${STAGE_GROUND.fg}`
            : `0 0 10px ${mix(tone, 27)}`,
          opacity: prop.state === 'isolated' ? 0.6 : 1,
        }}
      >
        <StageIcon name={prop.icon} size={20} />
      </span>
      {/* The badge: the state's colour, and its word when it is not ok. */}
      <span
        aria-hidden="true"
        style={{
          position: 'absolute',
          top: -4,
          right: -4,
          width: 10,
          height: 10,
          borderRadius: '50%',
          background: tone,
          border: `2px solid ${STAGE_GROUND.bg}`,
        }}
      />
      {prop.state !== 'ok' ? (
        <span
          aria-hidden="true"
          data-stage-prop-badge={prop.state}
          style={{
            position: 'absolute',
            top: PROP_SIZE + 3,
            left: '50%',
            transform: 'translateX(-50%)',
            padding: '0 5px',
            borderRadius: 'var(--borderRadius-small)',
            background: mix(tone, 15),
            color: tone,
            fontFamily: 'var(--fontStack-monospace, ui-monospace, monospace)',
            fontSize: 9,
            lineHeight: '14px',
            textTransform: 'uppercase',
            letterSpacing: '0.06em',
            whiteSpace: 'nowrap',
          }}
        >
          {prop.state}
        </span>
      ) : null}
    </button>
  );
});

/** What a card says of its target, line by line. */
function detailsOf(
  target: Target,
  state: StageLiveState,
  tones: Readonly<Record<string, string>>,
): { title: string; lines: [string, string][]; tone: string } | null {
  if (target.kind === 'member') {
    const member = state.castById[target.id];
    if (!member) {
      return null;
    }
    const guards = state.propIds
      .map(id => state.props[id])
      .filter(prop => prop.attached_to === member.id)
      .map(prop => prop.label);
    return {
      title: `${member.face} ${member.name}`,
      tone: tones[member.id],
      lines: [
        ['role', member.group],
        ['who', member.line],
        ...(guards.length
          ? [['guards', guards.join(', ')] as [string, string]]
          : []),
        ['now', state.working[member.id] ? 'working' : 'waiting for a message'],
      ],
    };
  }
  if (target.kind === 'prop') {
    const prop = state.props[target.id];
    if (!prop) {
      return null;
    }
    return {
      title: prop.label,
      tone: PROP_STATE_COLORS[prop.state],
      lines: [
        ['state', prop.state],
        ['kind', prop.kind],
        [
          'guarded by',
          state.castById[prop.attached_to]?.name ?? prop.attached_to,
        ],
        ...Object.entries(prop.details),
      ],
    };
  }
  const action = state.traces[target.id];
  if (!action) {
    return null;
  }
  return actionDetails(action, state);
}

function actionDetails(
  action: StageActionEvent,
  state: StageLiveState,
): { title: string; lines: [string, string][]; tone: string } {
  const to =
    state.castById[action.to]?.name ??
    state.props[action.to]?.label ??
    action.to;
  return {
    title: `${state.castById[action.from]?.name ?? action.from} → ${to}`,
    tone: OUTCOME_COLORS[action.outcome],
    lines: [
      ['outcome', action.outcome],
      ['over', PROTOCOL_WORDS[action.over]],
      ['call', `${action.method} ${action.target}`],
      ['status', String(action.status)],
      ['took', `${action.duration_ms} ms`],
      ...(action.skill ? [['skill', action.skill] as [string, string]] : []),
    ],
  };
}

/** Undirected key of an edge between two members. */
const edgeKey = (a: string, b: string): string =>
  a < b ? `${a}|${b}` : `${b}|${a}`;

/** The live stage, drawn. */
export function StageLiveGraph({
  state,
  accent,
  height = 460,
  highlight = null,
  label,
}: StageLiveGraphProps): JSX.Element {
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const element = box.current;
    if (!element) {
      return undefined;
    }
    setWidth(element.clientWidth);
    if (typeof ResizeObserver === 'undefined') {
      return undefined;
    }
    const observer = new ResizeObserver(() => setWidth(element.clientWidth));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const props = useMemo(
    () => state.propIds.map(id => state.props[id]),
    [state.propIds, state.props],
  );
  // The places change with the size and the cast, not with a prop's state.
  const propPlaces = useMemo(
    () => props.map(prop => ({ id: prop.id, attached_to: prop.attached_to })),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [state.propIds],
  );
  const layout = useMemo(
    () =>
      width
        ? layoutStage(
            state.cast,
            propPlaces as StageProp[],
            width,
            height,
            state.positions ?? undefined,
          )
        : null,
    [state.cast, state.positions, propPlaces, width, height],
  );
  const placeOf = useCallback(
    (id: string): StagePoint | undefined =>
      layout?.members[id] ?? layout?.props[id],
    [layout],
  );

  // Each actor's palette name, as the theme draws it.
  const tones = useCastTones(state.cast);

  // The edges: who talks to whom (the audience, which says the cues, has none).
  const edges = useMemo(() => {
    const keys = new Map<string, [string, string]>();
    for (const member of state.cast) {
      for (const to of member.talks_to) {
        if (state.castById[to]) {
          keys.set(edgeKey(member.id, to), [member.id, to]);
        }
      }
    }
    return [...keys.entries()];
  }, [state.cast, state.castById]);

  // The light to send now: the newest message or action, whichever is newer.
  const pulse = useMemo<StagePulse | null>(() => {
    const message = state.lastMessage;
    const action = state.lastAction;
    const newest =
      message && (!action || message.seq > action.seq) ? message : action;
    if (!newest) {
      return null;
    }
    const from = placeOf(newest.from);
    const to = placeOf(newest.to);
    if (!from || !to) {
      return null;
    }
    return newest.type === 'message'
      ? {
          id: newest.id,
          from,
          to,
          color: tones[newest.from] ?? STAGE_GROUND.fg,
          duration: 1800,
          radius: 3,
        }
      : {
          id: newest.id,
          from,
          to,
          color: OUTCOME_COLORS[newest.outcome],
          duration: 1100,
          radius: 2.4,
        };
  }, [state.lastMessage, state.lastAction, tones, placeOf]);

  // The details: peeked on hover or focus, kept by a click, closed by Escape.
  const [peek, setPeek] = useState<Target | null>(null);
  const [kept, setKept] = useState<Target | null>(null);
  const onToggle = useCallback((target: Target) => {
    setKept(current => (sameTarget(current, target) ? null : target));
    setPeek(null);
  }, []);
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === 'Escape' && (kept || peek)) {
      event.stopPropagation();
      setKept(null);
      setPeek(null);
    }
  };
  const shown = peek ?? kept;
  const details = shown ? detailsOf(shown, state, tones) : null;
  const detailsId = `stage-live-details-${label.replace(/\W+/g, '-')}`;
  const shownAt = shown
    ? shown.kind === 'trace'
      ? (() => {
          const trace = state.traces[shown.id];
          const a = trace && placeOf(trace.from);
          const b = trace && placeOf(trace.to);
          return a && b
            ? { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 }
            : undefined;
        })()
      : placeOf(shown.id)
    : undefined;

  const lit = (id: string): boolean =>
    !!highlight && (highlight.from === id || highlight.to === id);
  const mainId = state.cast.find(member => member.main)?.id;
  const traces = Object.entries(state.traces);

  return (
    <Box
      ref={box}
      data-stage-live-graph=""
      role="group"
      aria-label={label}
      onKeyDown={onKeyDown}
      position="relative"
      width="100%"
      height={height}
      overflow="hidden"
      style={{
        background: `radial-gradient(ellipse at 50% 45%, ${mix(accent, 8)}, transparent 65%), ${STAGE_GROUND.bg}`,
        color: STAGE_GROUND.fg,
        borderRadius: 'inherit',
      }}
    >
      <style>{CSS}</style>
      {layout ? (
        <>
          {layout.groups
            .filter(group => group.name)
            .map(group => (
              <span
                key={group.name}
                data-stage-group={group.name}
                style={{
                  position: 'absolute',
                  top: 14,
                  left: group.x,
                  transform: 'translateX(-50%)',
                  fontFamily:
                    'var(--fontStack-monospace, ui-monospace, monospace)',
                  fontSize: 10,
                  letterSpacing: '0.16em',
                  textTransform: 'uppercase',
                  color: accent,
                  opacity: 0.85,
                  whiteSpace: 'nowrap',
                }}
              >
                {group.name}
              </span>
            ))}
          <svg
            width={layout.width}
            height={layout.height}
            aria-hidden="true"
            style={{ position: 'absolute', inset: 0 }}
          >
            {/* Who talks to whom: thin lines; the chosen one with a halo. */}
            {edges.map(([key, [a, b]]) => {
              const from = layout.members[a];
              const to = layout.members[b];
              const chosen =
                !!highlight && edgeKey(highlight.from, highlight.to) === key;
              return (
                <line
                  key={key}
                  data-stage-edge={key}
                  x1={from.x}
                  y1={from.y}
                  x2={to.x}
                  y2={to.y}
                  stroke={chosen ? STAGE_GROUND.fg : STAGE_GROUND.line}
                  strokeWidth={chosen ? 2 : 1}
                />
              );
            })}
            {/* A prop's tether to its member. */}
            {props.map(prop => {
              const from = layout.members[prop.attached_to];
              const to = layout.props[prop.id];
              return (
                <line
                  key={`tether-${prop.id}`}
                  x1={from.x}
                  y1={from.y}
                  x2={to.x}
                  y2={to.y}
                  stroke={STAGE_GROUND.line}
                  strokeDasharray="2 4"
                />
              );
            })}
            {/* The latest action between two ends, in its outcome's colour. */}
            {traces.map(([key, action]) => {
              const from = placeOf(action.from);
              const to = placeOf(action.to);
              if (!from || !to) {
                return null;
              }
              const chosen =
                !!highlight &&
                highlight.from === action.from &&
                highlight.to === action.to;
              const fresh = state.lastAction?.id === action.id;
              const target: Target = { kind: 'trace', id: key };
              return (
                <g
                  key={key}
                  data-stage-trace={key}
                  data-stage-outcome={action.outcome}
                >
                  <line
                    // A new one flashes, then stays as a trace.
                    key={action.id}
                    {...(fresh ? { 'data-stage-trace-new': '' } : {})}
                    x1={from.x}
                    y1={from.y}
                    x2={to.x}
                    y2={to.y}
                    stroke={OUTCOME_COLORS[action.outcome]}
                    strokeOpacity={chosen ? 1 : 0.5}
                    strokeWidth={chosen ? 3 : 1.4}
                    strokeDasharray={
                      action.outcome === 'refused' || action.outcome === 'held'
                        ? '5 4'
                        : undefined
                    }
                  />
                  {/* What the pointer finds: wider than the line. */}
                  <line
                    x1={from.x}
                    y1={from.y}
                    x2={to.x}
                    y2={to.y}
                    stroke="transparent"
                    strokeWidth={12}
                    style={{ pointerEvents: 'stroke', cursor: 'pointer' }}
                    onPointerEnter={() => setPeek(target)}
                    onPointerLeave={() => setPeek(null)}
                    onClick={() => onToggle(target)}
                  />
                </g>
              );
            })}
          </svg>
          <StagePulses
            width={layout.width}
            height={layout.height}
            pulse={pulse}
          />
          {props.map(prop => (
            <PropNode
              key={prop.id}
              prop={prop}
              at={layout.props[prop.id]}
              lit={lit(prop.id)}
              onPeek={setPeek}
              onToggle={onToggle}
              expanded={sameTarget(kept, { kind: 'prop', id: prop.id })}
              detailsId={detailsId}
            />
          ))}
          {state.cast.map(member => (
            <MemberNode
              key={member.id}
              member={member}
              tone={tones[member.id]}
              at={layout.members[member.id]}
              working={!!state.working[member.id]}
              main={member.id === mainId}
              accent={accent}
              lit={lit(member.id)}
              onPeek={setPeek}
              onToggle={onToggle}
              expanded={sameTarget(kept, { kind: 'member', id: member.id })}
              detailsId={detailsId}
            />
          ))}
          {details && shownAt ? (
            <DetailsCard
              id={detailsId}
              at={shownAt}
              width={layout.width}
              height={layout.height}
              details={details}
            />
          ) : null}
        </>
      ) : null}
    </Box>
  );
}

/** The card of what is hovered or kept: beside it, inside the stage. */
function DetailsCard({
  id,
  at,
  width,
  height,
  details,
}: {
  id: string;
  at: StagePoint;
  width: number;
  height: number;
  details: { title: string; lines: [string, string][]; tone: string };
}): JSX.Element {
  const CARD = 248;
  const right = at.x + 40 + CARD < width;
  const style: CSSProperties = {
    position: 'absolute',
    top: Math.min(Math.max(8, at.y - 30), height - 150),
    left: right ? at.x + 40 : Math.max(8, at.x - 40 - CARD),
    width: CARD,
    zIndex: 5,
    padding: '10px 12px',
    borderRadius: 'var(--theme-radius-overlay)',
    border: `1px solid ${mix(details.tone, 55)}`,
    background: `color-mix(in srgb, ${STAGE_GROUND.card} 94%, #ffffff)`,
    boxShadow: `0 0 22px ${mix(details.tone, 20)}`,
    fontFamily: 'var(--fontStack-monospace, ui-monospace, monospace)',
    fontSize: 11,
    lineHeight: 1.5,
    color: STAGE_GROUND.fg,
    pointerEvents: 'none',
  };
  return (
    <div id={id} role="tooltip" data-stage-details="" style={style}>
      <div style={{ fontWeight: 600, marginBottom: 6, color: details.tone }}>
        {details.title}
      </div>
      {details.lines.map(([key, value]) => (
        <div key={key} style={{ display: 'flex', gap: 8 }}>
          <span style={{ color: STAGE_GROUND.muted, minWidth: 72 }}>{key}</span>
          <span style={{ overflowWrap: 'anywhere' }}>{value}</span>
        </div>
      ))}
    </div>
  );
}

export default StageLiveGraph;
