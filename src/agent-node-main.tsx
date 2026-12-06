/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

import { createRoot } from 'react-dom/client';
import { ScrollbarStyles } from '@datalayer/primer-addons';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { AgentNode } from './AgentNode';

const queryClient = new QueryClient();

const rootElement = document.getElementById('root');
if (rootElement) {
  createRoot(rootElement).render(
    <MemoryRouter initialEntries={['/']}>
      <ScrollbarStyles global />
      <QueryClientProvider client={queryClient}>
        <AgentNode />
      </QueryClientProvider>
    </MemoryRouter>,
  );
}
