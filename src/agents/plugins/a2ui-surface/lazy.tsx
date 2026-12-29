/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A2UI's renderer, loaded when a surface is first drawn: the surface itself
 * (`InlineSurface`), a tool's surface (`SurfaceToolResult`) and what an
 * answer shows (`AnswerShowsView`). A conversation that draws no surface
 * never fetches A2UI's catalog, its markdown or its components, which weigh
 * as much as the rest of the chat's first load.
 *
 * Each is drawn as the module it stands for, once loaded; nothing is drawn
 * while it loads.
 *
 * @module agents/plugins/a2ui-surface/lazy
 */

import {
  lazy,
  Suspense,
  type ComponentProps,
  type ComponentType,
  type JSX,
} from 'react';
import type { InlineSurface as InlineSurfaceView } from './InlineSurface';
import type { SurfaceToolResultProps } from './SurfaceToolResult';
import type { AnswerShowsViewProps } from './AnswerShows';

/**
 * The catalogue a surface is rewritten to before it is drawn: A2UI's basic
 * catalog's id, which Datalayer's catalog keeps (`datalayerCatalog`). Held
 * equal to the renderer's by `a2ui-surface-lazy.test`.
 */
export const SURFACE_CATALOG_ID =
  'https://a2ui.org/specification/v0_9/catalogs/basic/catalog.json';

/** `Loaded`, drawn once its module is: nothing until then. */
function deferred<P extends object>(
  Loaded: ComponentType<P>,
): (props: P) => JSX.Element {
  return function Deferred(props: P): JSX.Element {
    return (
      <Suspense fallback={null}>
        <Loaded {...props} />
      </Suspense>
    );
  };
}

export const InlineSurface = deferred<ComponentProps<typeof InlineSurfaceView>>(
  lazy(() => import('./InlineSurface')),
);

export const SurfaceToolResult = deferred<SurfaceToolResultProps>(
  lazy(() => import('./SurfaceToolResult')),
);

export const AnswerShowsView = deferred<AnswerShowsViewProps>(
  lazy(() => import('./AnswerShows')),
);
