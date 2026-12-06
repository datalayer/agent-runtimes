/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

import { createRoot } from 'react-dom/client';
import { ScrollbarStyles } from '@datalayer/primer-addons';
import { AgentWebPage, readAgentView } from './addresses/AgentWebPage';

const rootElement = document.getElementById('root');
if (rootElement) {
  createRoot(rootElement).render(
    <>
      <ScrollbarStyles global />
      <AgentWebPage view={readAgentView()} />
    </>,
  );
}
