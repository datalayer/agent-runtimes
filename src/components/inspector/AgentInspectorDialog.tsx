/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The Agent Inspector over the page: a dialog of nearly the whole window, the inspector loaded
 * only when it opens, drawing the spans the agent's chat or team records
 * into its tracer. Esc closes it.
 *
 * @module components/inspector/AgentInspectorDialog
 */

import type { JSX } from 'react';
import { Suspense, lazy } from 'react';
import { Dialog } from '@primer/react';
import { Text } from '@primer/react';
import type { OtelLiveTracer } from '@datalayer/core/lib/otel/live';

const AgentInspector = lazy(() => import('./AgentInspector'));

/**
 * Nearly the whole window, as the browser session's dialog: up to 1400px
 * wide and 90% of the window's height, past Primer's xlarge (960px) (the
 * user, 5 December 2026). `&&&` outweighs Primer's own width and height.
 */
export const AGENT_INSPECTOR_DIALOG_SX = {
  '&&&': {
    width: 'min(1400px, calc(100vw - 32px))',
    maxWidth: 'calc(100vw - 32px)',
    height: 'calc(90vh)',
    maxHeight: 'calc(100vh - 32px)',
  },
} as const;

export type AgentInspectorDialogProps = {
  tracer: OtelLiveTracer | null;
  /** The dialog's title. */
  title?: string;
  /** One agent's own spans (`AgentInspector`'s `agent`); all of them without. */
  agent?: string;
  onClose: () => void;
};

export function AgentInspectorDialog({
  tracer,
  title = 'Agent Inspector',
  agent,
  onClose,
}: AgentInspectorDialogProps): JSX.Element {
  return (
    <Dialog
      title={title}
      onClose={onClose}
      width="xlarge"
      height="large"
      sx={AGENT_INSPECTOR_DIALOG_SX}
      data-agent-inspector-dialog=""
    >
      <Suspense
        fallback={
          <Text sx={{ color: 'fg.muted' }}>Loading the Agent Inspector…</Text>
        }
      >
        <AgentInspector
          tracer={tracer}
          agent={agent}
          maxHeight="calc(90vh - 140px)"
          emptyText="Nothing recorded yet: what the agent does shows here as it does it."
        />
      </Suspense>
    </Dialog>
  );
}

export default AgentInspectorDialog;
