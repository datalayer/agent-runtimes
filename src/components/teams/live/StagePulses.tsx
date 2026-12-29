/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The lights that travel on a live stage: a message's pulse along the edge
 * between two members, an action's spark from a member to its target. One
 * canvas over the stage and one `requestAnimationFrame` loop, running only
 * while a light travels; React draws nothing per frame. Under reduced
 * motion, nothing travels: the stage's links say the same, still.
 *
 * @module components/teams/live/StagePulses
 */

import type { JSX } from 'react';
import { memo, useEffect, useRef } from 'react';
import type { StagePoint } from './stageLayout';

/** A light to send: from a point to another, in a colour. */
export interface StagePulse {
  /** Its event's id: a light is sent once. */
  id: string;
  from: StagePoint;
  to: StagePoint;
  color: string;
  /** How long it travels, in milliseconds. */
  duration: number;
  /** Its radius, in pixels. */
  radius: number;
}

type Travelling = StagePulse & { start: number };

/** The most lights at once: an older one gives way. */
const MOST = 24;

const reducedMotion = (): boolean =>
  typeof window !== 'undefined' &&
  !!window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

/** The canvas the lights travel on; `pulse` a new light, sent when its id is new. */
export const StagePulses = memo(function StagePulses({
  width,
  height,
  pulse,
}: {
  width: number;
  height: number;
  pulse: StagePulse | null;
}): JSX.Element {
  const canvas = useRef<HTMLCanvasElement>(null);
  const travelling = useRef<Travelling[]>([]);
  const frame = useRef<number | null>(null);
  const sent = useRef<string>('');

  useEffect(() => {
    const element = canvas.current;
    if (!element) {
      return;
    }
    const ratio = window.devicePixelRatio || 1;
    element.width = Math.round(width * ratio);
    element.height = Math.round(height * ratio);
    element.getContext('2d')?.setTransform(ratio, 0, 0, ratio, 0, 0);
  }, [width, height]);

  useEffect(() => {
    if (!pulse || pulse.id === sent.current || reducedMotion()) {
      return;
    }
    sent.current = pulse.id;
    const list = travelling.current;
    list.push({ ...pulse, start: performance.now() });
    if (list.length > MOST) {
      list.splice(0, list.length - MOST);
    }
    if (frame.current !== null) {
      return;
    }
    const draw = (now: number) => {
      const context = canvas.current?.getContext('2d');
      if (!context) {
        frame.current = null;
        return;
      }
      context.clearRect(0, 0, width, height);
      travelling.current = travelling.current.filter(
        one => now - one.start < one.duration,
      );
      for (const one of travelling.current) {
        const t = (now - one.start) / one.duration;
        // Eased: it leaves gently and arrives gently.
        const e = t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
        const x = one.from.x + (one.to.x - one.from.x) * e;
        const y = one.from.y + (one.to.y - one.from.y) * e;
        // A short trail behind it.
        const back = Math.max(0, e - 0.12);
        const tx = one.from.x + (one.to.x - one.from.x) * back;
        const ty = one.from.y + (one.to.y - one.from.y) * back;
        const trail = context.createLinearGradient(tx, ty, x, y);
        trail.addColorStop(0, 'transparent');
        trail.addColorStop(1, one.color);
        context.strokeStyle = trail;
        context.lineWidth = one.radius * 0.9;
        context.lineCap = 'round';
        context.beginPath();
        context.moveTo(tx, ty);
        context.lineTo(x, y);
        context.stroke();
        const glow = context.createRadialGradient(
          x,
          y,
          0,
          x,
          y,
          one.radius * 4,
        );
        glow.addColorStop(0, '#ffffff');
        glow.addColorStop(0.18, one.color);
        glow.addColorStop(1, 'transparent');
        context.fillStyle = glow;
        context.beginPath();
        context.arc(x, y, one.radius * 4, 0, Math.PI * 2);
        context.fill();
      }
      frame.current = travelling.current.length
        ? requestAnimationFrame(draw)
        : null;
    };
    frame.current = requestAnimationFrame(draw);
  }, [pulse, width, height]);

  useEffect(
    () => () => {
      if (frame.current !== null) {
        cancelAnimationFrame(frame.current);
      }
    },
    [],
  );

  return (
    <canvas
      ref={canvas}
      aria-hidden="true"
      data-stage-pulses=""
      style={{
        position: 'absolute',
        inset: 0,
        width,
        height,
        pointerEvents: 'none',
      }}
    />
  );
});
