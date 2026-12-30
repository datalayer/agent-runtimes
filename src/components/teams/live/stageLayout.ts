/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Where a live stage's actors and props stand, in pixels of its box. Pure:
 * the actors in columns by their group, in the cast's order (the attackers,
 * then the defenders); each column's actors one under another; a prop
 * beside the member it is attached to, fanned out on the side away from the
 * middle (under a member of a middle column), so a link to it never crosses
 * its member's column.
 *
 * @module components/teams/live/stageLayout
 */

import type { StageCastMember, StageProp } from './stageLiveTypes';

export type StagePoint = { x: number; y: number };

export interface StageLayout {
  width: number;
  height: number;
  members: Readonly<Record<string, StagePoint>>;
  props: Readonly<Record<string, StagePoint>>;
  /** Each group's label, above its column. */
  groups: readonly { name: string; x: number }[];
}

/** The room the group labels take above the columns. */
const TOP = 44;
const BOTTOM = 36;
const SIDE = 64;
/** How far a prop stands from its member. */
export const PROP_RADIUS = 74;
/** Between two props of one member, in radians. */
const PROP_SPREAD = 0.62;

const clamp = (value: number, low: number, high: number): number =>
  Math.min(high, Math.max(low, value));

/** The groups, in the cast's order, each with its members. */
export function groupsOf(
  cast: readonly StageCastMember[],
): { name: string; members: StageCastMember[] }[] {
  const groups: { name: string; members: StageCastMember[] }[] = [];
  for (const member of cast) {
    const group = groups.find(one => one.name === member.group);
    if (group) {
      group.members.push(member);
    } else {
      groups.push({ name: member.group, members: [member] });
    }
  }
  return groups;
}

/** Where the scene says each actor and prop stands: fractions of the box (`stage.positions`). */
export type StagePositions = Readonly<Record<string, StagePoint>>;

/**
 * The stage laid out where its scene says (`stage.positions`): every actor
 * and every prop at its place, the box's margins kept; a group's label over
 * its members' middle, where it runs into no other label. A position missing for one of them is refused.
 */
function layoutAtPositions(
  cast: readonly StageCastMember[],
  props: readonly StageProp[],
  positions: StagePositions,
  width: number,
  height: number,
): StageLayout {
  const missing = [
    ...cast.map(one => one.id),
    ...props.map(one => one.id),
  ].filter(id => !positions[id]);
  if (missing.length) {
    throw new Error(
      `The stage places some of its actors and props but not ${missing.join(', ')}: place all of them, or none.`,
    );
  }
  const at = (id: string): StagePoint => ({
    x: SIDE / 2 + positions[id].x * (width - SIDE),
    y: TOP + positions[id].y * (height - TOP - BOTTOM),
  });
  const groups = groupsOf(cast).filter(group => group.name);
  return {
    width,
    height,
    members: Object.fromEntries(cast.map(one => [one.id, at(one.id)])),
    props: Object.fromEntries(props.map(one => [one.id, at(one.id)])),
    groups: labelsThatFit(
      groups.map(group => ({
        name: group.name,
        members: group.members.length,
        x:
          group.members.reduce((total, one) => total + at(one.id).x, 0) /
          group.members.length,
      })),
    ),
  };
}

/** A label's width, as it is drawn: ten-pixel capitals, spaced. */
const labelWidth = (name: string): number => name.length * 7.6;

/**
 * The labels that do not run into one another: the larger groups first, and
 * a label that would overlap one already kept is left out. Its members still
 * say who they are, each under its own picture.
 */
function labelsThatFit(
  labels: readonly { name: string; members: number; x: number }[],
): { name: string; x: number }[] {
  const kept: { name: string; x: number }[] = [];
  const GAP = 12;
  for (const label of [...labels].sort((a, b) => b.members - a.members)) {
    const clear = kept.every(
      one =>
        Math.abs(one.x - label.x) >=
        (labelWidth(one.name) + labelWidth(label.name)) / 2 + GAP,
    );
    if (clear) {
      kept.push({ name: label.name, x: label.x });
    }
  }
  // In the cast's order, as they were given.
  return labels
    .filter(label => kept.some(one => one.name === label.name))
    .map(({ name, x }) => ({ name, x }));
}

/**
 * Lay the stage out in a box of `width` by `height`: where its scene says
 * when it says (`positions`), else in columns by group, each prop fanned out
 * beside its member.
 */
export function layoutStage(
  cast: readonly StageCastMember[],
  props: readonly StageProp[],
  width: number,
  height: number,
  positions?: StagePositions,
): StageLayout {
  if (positions) {
    return layoutAtPositions(cast, props, positions, width, height);
  }
  const groups = groupsOf(cast);
  const columns = Math.max(1, groups.length);
  const span = (width - 2 * SIDE) / columns;
  const members: Record<string, StagePoint> = {};
  const direction: Record<string, number> = {};
  groups.forEach((group, column) => {
    const x = SIDE + (column + 0.5) * span;
    const rows = group.members.length;
    const tall = (height - TOP - BOTTOM) / rows;
    // Outward: left of the middle to the left, right of it to the right,
    // the middle column down.
    const middle = (columns - 1) / 2;
    const out = column < middle ? Math.PI : column > middle ? 0 : Math.PI / 2;
    group.members.forEach((member, row) => {
      members[member.id] = { x, y: TOP + (row + 0.5) * tall };
      direction[member.id] = out;
    });
  });
  const placed: Record<string, StagePoint> = {};
  const byMember = new Map<string, StageProp[]>();
  for (const prop of props) {
    if (!members[prop.attached_to]) {
      throw new Error(
        `The prop "${prop.id}" is attached to "${prop.attached_to}", who is not in the cast.`,
      );
    }
    byMember.set(prop.attached_to, [
      ...(byMember.get(prop.attached_to) ?? []),
      prop,
    ]);
  }
  for (const [member, attached] of byMember) {
    const at = members[member];
    const out = direction[member];
    attached.forEach((prop, index) => {
      const angle = out + (index - (attached.length - 1) / 2) * PROP_SPREAD;
      placed[prop.id] = {
        x: clamp(at.x + Math.cos(angle) * PROP_RADIUS, 24, width - 24),
        y: clamp(at.y + Math.sin(angle) * PROP_RADIUS, TOP, height - 24),
      };
    });
  }
  return {
    width,
    height,
    members,
    props: placed,
    groups: groups.map((group, column) => ({
      name: group.name,
      x: SIDE + (column + 0.5) * span,
    })),
  };
}
