/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Resizing a fixed-position box by its borders and corners.
 *
 * The other half of the chat's "Floating draggable" mode: `useViewportDrag`
 * moves the window, this gives it its size. A border moves one side, a corner
 * two; the opposite side stays where it is, so pulling the left or the top
 * border moves the box's corner as well as its size. The box never gets
 * smaller than its least size and never leaves the viewport while it is
 * resized.
 *
 * @module chat/useViewportResize
 */

import { useCallback, useRef, useState } from 'react';

/** The border or corner a resize is taken by, as compass points. */
export type ResizeEdge = 'n' | 's' | 'e' | 'w' | 'ne' | 'nw' | 'se' | 'sw';

/** Every border and corner, in the order they are drawn. */
export const RESIZE_EDGES: readonly ResizeEdge[] = [
  'n',
  's',
  'e',
  'w',
  'ne',
  'nw',
  'se',
  'sw',
];

/** Where the box is and how large, in viewport pixels. */
export type ResizeRect = {
  left: number;
  top: number;
  width: number;
  height: number;
};

export interface ViewportResizeOptions {
  /** The least width, in pixels. */
  minWidth?: number;
  /** The least height, in pixels. */
  minHeight?: number;
  /** Told where the box now is, at each move: its place is its host's. */
  onResize?: (rect: ResizeRect) => void;
}

/** The least size a chat stays usable at. */
export const MIN_RESIZE_WIDTH = 320;
export const MIN_RESIZE_HEIGHT = 320;

/**
 * The box after its `edge` followed the pointer by (`dx`, `dy`) from `start`,
 * kept above its least size and inside a viewport of the given size.
 */
export function resizedRect(
  start: ResizeRect,
  edge: ResizeEdge,
  dx: number,
  dy: number,
  viewport: { width: number; height: number },
  min: { width: number; height: number },
): ResizeRect {
  let { left, top } = start;
  let right = start.left + start.width;
  let bottom = start.top + start.height;
  // A box already wider than the viewport allows keeps its size as its least.
  const minWidth = Math.min(min.width, start.width);
  const minHeight = Math.min(min.height, start.height);
  if (edge.includes('e')) {
    right = Math.min(
      Math.max(right + dx, left + minWidth),
      Math.max(viewport.width, left + minWidth),
    );
  }
  if (edge.includes('w')) {
    left = Math.max(Math.min(left + dx, right - minWidth), Math.min(0, left));
  }
  if (edge.includes('s')) {
    bottom = Math.min(
      Math.max(bottom + dy, top + minHeight),
      Math.max(viewport.height, top + minHeight),
    );
  }
  if (edge.includes('n')) {
    top = Math.max(Math.min(top + dy, bottom - minHeight), Math.min(0, top));
  }
  return { left, top, width: right - left, height: bottom - top };
}

export function useViewportResize(
  boxRef: React.RefObject<HTMLElement | null>,
  {
    minWidth = MIN_RESIZE_WIDTH,
    minHeight = MIN_RESIZE_HEIGHT,
    onResize,
  }: ViewportResizeOptions = {},
) {
  const [size, setSize] = useState<{ width: number; height: number } | null>(
    null,
  );
  const [resizing, setResizing] = useState(false);
  const told = useRef(onResize);
  told.current = onResize;

  const onEdgePointerDown = useCallback(
    (edge: ResizeEdge) => (event: React.PointerEvent<HTMLElement>) => {
      const box = boxRef.current;
      if (!box) {
        return;
      }
      const measured = box.getBoundingClientRect();
      const start: ResizeRect = {
        left: measured.left,
        top: measured.top,
        width: measured.width,
        height: measured.height,
      };
      const from = { x: event.clientX, y: event.clientY };
      const handle = event.currentTarget;
      // Absent in test DOMs; the move listeners below still work there.
      handle.setPointerCapture?.(event.pointerId);
      setResizing(true);

      const move = (moved: PointerEvent) => {
        const rect = resizedRect(
          start,
          edge,
          moved.clientX - from.x,
          moved.clientY - from.y,
          { width: window.innerWidth, height: window.innerHeight },
          { width: minWidth, height: minHeight },
        );
        setSize({ width: rect.width, height: rect.height });
        told.current?.(rect);
      };
      const up = () => {
        setResizing(false);
        handle.removeEventListener('pointermove', move);
        handle.removeEventListener('pointerup', up);
        handle.removeEventListener('pointercancel', up);
      };
      handle.addEventListener('pointermove', move);
      handle.addEventListener('pointerup', up);
      handle.addEventListener('pointercancel', up);
      event.preventDefault();
      event.stopPropagation();
    },
    [boxRef, minWidth, minHeight],
  );

  /** Back to the size the box starts with: called when the mode changes. */
  const reset = useCallback(() => setSize(null), []);

  return { size, resizing, onEdgePointerDown, reset };
}

export default useViewportResize;
