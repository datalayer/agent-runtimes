/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

import { useJupyter, JupyterReactTheme } from '@datalayer/jupyter-react';
import { CellExample } from './examples/CellExample';
import { JupyterNotebookExample } from './examples/NotebookExample';

import './App.css';

/**
 * The Jupyter server this page runs code on: a local one, or a cloud
 * runtime's. None is hosted for it, so the address is asked for.
 */
const JUPYTER_SERVER_URL = import.meta.env.VITE_JUPYTER_SERVER_URL;
const JUPYTER_SERVER_TOKEN = import.meta.env.VITE_JUPYTER_SERVER_TOKEN;

export function App() {
  if (!JUPYTER_SERVER_URL) {
    throw new Error(
      'No Jupyter server to run code on: set VITE_JUPYTER_SERVER_URL (and VITE_JUPYTER_SERVER_TOKEN) to a local Jupyter server or to a cloud runtime.',
    );
  }
  const { serviceManager } = useJupyter({
    jupyterServerUrl: JUPYTER_SERVER_URL,
    jupyterServerToken: JUPYTER_SERVER_TOKEN,
    startDefaultKernel: true,
  });
  return (
    <JupyterReactTheme>
      {serviceManager && <CellExample serviceManager={serviceManager} />}
      {serviceManager && (
        <JupyterNotebookExample serviceManager={serviceManager} />
      )}
    </JupyterReactTheme>
  );
}

export default App;
