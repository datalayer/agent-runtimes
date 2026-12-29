/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The icons a live stage draws, by their icons-react export name
 * (`AwsAmazonSimpleStorageServiceIcon`). Each is its own module, imported
 * the first time it is drawn and never before: the stage loads the dozen
 * it shows, not the five hundred of the package. The loaders are generated
 * by `make specs` from the scenes' icons (`stageIconLoaders.generated.ts`);
 * a name with none is refused.
 *
 * @module components/teams/live/stageIcons
 */

import type { JSX } from 'react';
import { useEffect, useState } from 'react';
import {
  STAGE_ICON_LOADERS,
  type StageIconComponent,
} from './stageIconLoaders.generated';

export { STAGE_ICON_LOADERS, type StageIconComponent };

const loaded = new Map<string, StageIconComponent>();
const loading = new Map<string, Promise<StageIconComponent>>();

/** Import an icon, once; a name with no loader is refused. */
export function loadStageIcon(name: string): Promise<StageIconComponent> {
  const pending = loading.get(name);
  if (pending) {
    return pending;
  }
  const loader = STAGE_ICON_LOADERS[name];
  if (!loader) {
    throw new Error(
      `The stage names the icon "${name}", which it has no loader for: name it in a scene, or add it to icons-react first, then run make specs.`,
    );
  }
  const next = loader().then(module => {
    loaded.set(name, module.default);
    return module.default;
  });
  loading.set(name, next);
  return next;
}

/** The icon a name gives, `undefined` while it loads. */
export function useStageIcon(name: string): StageIconComponent | undefined {
  const ready = loaded.get(name);
  const [, setReady] = useState(0);
  const [failure, setFailure] = useState<Error | null>(null);
  useEffect(() => {
    if (ready) {
      return undefined;
    }
    let live = true;
    loadStageIcon(name).then(
      () => live && setReady(n => n + 1),
      error => live && setFailure(error as Error),
    );
    return () => {
      live = false;
    };
  }, [name, ready]);
  if (failure) {
    throw failure;
  }
  return ready;
}

export interface StageIconProps {
  /** Its icons-react export name. */
  name: string;
  size: number;
  /** Drawn in this colour; unsaid, in its own colours (a brand's, AWS's). */
  color?: string;
}

/** An icon of the stage; a blank of its size while it loads, so nothing moves when it arrives. */
export function StageIcon({ name, size, color }: StageIconProps): JSX.Element {
  const Icon = useStageIcon(name);
  return Icon ? (
    <Icon
      size={size}
      aria-hidden="true"
      data-stage-icon={name}
      {...(color ? { color } : { colored: true })}
    />
  ) : (
    <span
      aria-hidden="true"
      data-stage-icon-loading={name}
      style={{ display: 'inline-block', width: size, height: size }}
    />
  );
}
