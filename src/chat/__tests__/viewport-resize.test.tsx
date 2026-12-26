/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Resizing a fixed box by its borders and corners: the chat's "Floating
 * draggable" window. The opposite side stays put, the box keeps a least size
 * and stays inside the viewport.
 */

import React, { act, useRef } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, describe, expect, it } from 'vitest';
import {
  RESIZE_EDGES,
  resizedRect,
  useViewportResize,
  type ResizeEdge,
  type ResizeRect,
} from '../useViewportResize';
import { anchoredResizeEdges, resizeHandleSx } from '../ChatFloating';

const VIEWPORT = { width: 1000, height: 800 };
const MIN = { width: 320, height: 320 };
const START: ResizeRect = { left: 300, top: 200, width: 400, height: 500 };

const mounted: Array<() => void> = [];

afterEach(() => {
  mounted.splice(0).forEach(unmount => unmount());
  document.body.innerHTML = '';
});

describe('resizedRect', () => {
  it('moves the right border, the left one stays', () => {
    expect(resizedRect(START, 'e', 50, 999, VIEWPORT, MIN)).toEqual({
      left: 300,
      top: 200,
      width: 450,
      height: 500,
    });
  });

  it('moves the left border and the box with it, the right one stays', () => {
    const rect = resizedRect(START, 'w', -100, 0, VIEWPORT, MIN);
    expect(rect).toEqual({ left: 200, top: 200, width: 500, height: 500 });
    expect(rect.left + rect.width).toBe(START.left + START.width);
  });

  it('moves two borders from a corner', () => {
    expect(resizedRect(START, 'nw', -50, -20, VIEWPORT, MIN)).toEqual({
      left: 250,
      top: 180,
      width: 450,
      height: 520,
    });
    expect(resizedRect(START, 'se', 30, 40, VIEWPORT, MIN)).toEqual({
      left: 300,
      top: 200,
      width: 430,
      height: 540,
    });
  });

  it('never gets smaller than its least size, from either side', () => {
    expect(resizedRect(START, 'e', -5000, 0, VIEWPORT, MIN).width).toBe(320);
    const fromLeft = resizedRect(START, 'w', 5000, 0, VIEWPORT, MIN);
    expect(fromLeft.width).toBe(320);
    expect(fromLeft.left).toBe(START.left + START.width - 320);
    const fromTop = resizedRect(START, 'n', 0, 5000, VIEWPORT, MIN);
    expect(fromTop.height).toBe(320);
    expect(fromTop.top).toBe(START.top + START.height - 320);
  });

  it('stops at the viewport on every side', () => {
    const grown = resizedRect(START, 'se', 5000, 5000, VIEWPORT, MIN);
    expect(grown.left + grown.width).toBe(VIEWPORT.width);
    expect(grown.top + grown.height).toBe(VIEWPORT.height);
    const back = resizedRect(START, 'nw', -5000, -5000, VIEWPORT, MIN);
    expect(back.left).toBe(0);
    expect(back.top).toBe(0);
  });

  it('does not pull back a box dragged partly off screen', () => {
    const off: ResizeRect = { left: -100, top: 200, width: 400, height: 500 };
    expect(resizedRect(off, 'w', -50, 0, VIEWPORT, MIN).left).toBe(-100);
    expect(resizedRect(off, 's', 0, 10, VIEWPORT, MIN)).toEqual({
      ...off,
      height: 510,
    });
  });
});

describe('useViewportResize', () => {
  /** Pulls `edge` of the box by (dx, dy); answers its size and where it was said to be. */
  async function pull(edge: ResizeEdge, dx: number, dy: number) {
    let size: { width: number; height: number } | null = null;
    let resizing = false;
    const told: ResizeRect[] = [];
    function Box() {
      const ref = useRef<HTMLDivElement>(null);
      const resize = useViewportResize(ref, {
        onResize: rect => told.push(rect),
      });
      size = resize.size;
      resizing = resize.resizing;
      return (
        <div ref={ref}>
          <span onPointerDown={resize.onEdgePointerDown(edge)} />
        </div>
      );
    }
    const container = document.createElement('div');
    document.body.appendChild(container);
    const root = createRoot(container);
    await act(async () => root.render(<Box />));
    mounted.push(() => act(() => root.unmount()));
    const box = container.firstElementChild as HTMLDivElement;
    box.getBoundingClientRect = () =>
      ({ left: 100, top: 100, width: 400, height: 400 }) as DOMRect;
    const grip = box.firstElementChild as HTMLSpanElement;
    const at = (type: string, clientX: number, clientY: number) =>
      new MouseEvent(type, { bubbles: true, clientX, clientY });
    await act(async () => {
      grip.dispatchEvent(at('pointerdown', 10, 10));
    });
    const held = resizing;
    await act(async () => {
      grip.dispatchEvent(at('pointermove', 10 + dx, 10 + dy));
      grip.dispatchEvent(at('pointerup', 10 + dx, 10 + dy));
    });
    return { size, told, held, resizing };
  }

  it('gives the box the size its border was pulled to, and says where it is', async () => {
    const pulled = await pull('sw', -40, 30);
    expect(pulled.size).toEqual({ width: 440, height: 430 });
    expect(pulled.told.at(-1)).toEqual({
      left: 60,
      top: 100,
      width: 440,
      height: 430,
    });
  });

  it('says it is resizing while the border is held, and not after', async () => {
    const pulled = await pull('e', 20, 0);
    expect(pulled.held).toBe(true);
    expect(pulled.resizing).toBe(false);
  });
});

describe('the grips of the draggable chat', () => {
  it('lays a grip on every border and corner, each with its cursor', () => {
    expect(RESIZE_EDGES).toHaveLength(8);
    expect(resizeHandleSx('n')).toMatchObject({
      top: 0,
      left: 0,
      right: 0,
      cursor: 'ns-resize',
    });
    expect(resizeHandleSx('e')).toMatchObject({
      right: 0,
      top: 0,
      bottom: 0,
      cursor: 'ew-resize',
    });
    expect(resizeHandleSx('se')).toMatchObject({
      right: 0,
      bottom: 0,
      cursor: 'nwse-resize',
    });
    expect(resizeHandleSx('ne')).toMatchObject({ cursor: 'nesw-resize' });
    // A corner lies over the borders it joins.
    expect(Number(resizeHandleSx('se').zIndex)).toBeGreaterThan(
      Number(resizeHandleSx('e').zIndex),
    );
  });
});

describe('the grips of the small popup', () => {
  it('are the two borders away from its corner, and the corner between them', () => {
    expect(anchoredResizeEdges('bottom-right')).toEqual(['n', 'w', 'nw']);
    expect(anchoredResizeEdges('bottom-left')).toEqual(['n', 'e', 'ne']);
    expect(anchoredResizeEdges('top-right')).toEqual(['s', 'w', 'sw']);
    expect(anchoredResizeEdges('top-left')).toEqual(['s', 'e', 'se']);
    // A popup with no position said sits at the bottom right.
    expect(anchoredResizeEdges(undefined)).toEqual(['n', 'w', 'nw']);
  });
});
