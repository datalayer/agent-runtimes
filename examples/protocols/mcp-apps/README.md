# MCP Apps

An MCP server can ship an interface with a tool: the tool's
`_meta.ui.resourceUri` names a `ui://` page, and a host draws that page in a
sandboxed frame where the tool call is. This is the MCP Apps extension
(`io.modelcontextprotocol/ui`). These examples are small servers of ours,
modelled on the examples of
[modelcontextprotocol/ext-apps](https://github.com/modelcontextprotocol/ext-apps)
(Apache-2.0 / MIT), and the sandbox proxy an agent's page needs to draw them.

## The servers

Each server speaks stdio, which is how an agent's runtime starts it. Each page
is one HTML file with no build: its script imports the MCP Apps SDK as a
module from a pinned address
(`https://unpkg.com/@modelcontextprotocol/ext-apps@2.2.0/app-with-deps`), and
the page declares that origin in its `_meta.ui.csp.resourceDomains`. Every
tool answers in words too, which is what a host without apps shows.

| Server                     | Page                      | What it shows                                                                                                                                           |
| -------------------------- | ------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `basic_server.py`          | `basic_app.html`          | A tool that tells the server time. The app calls the tool again, says something in the conversation and opens a link, each through its host.            |
| `qr_server.py`             | `qr_app.html`             | A QR code from a text. The server draws it when the `qrcode` package is installed; else the page draws it.                                              |
| `system_monitor_server.py` | `system_monitor_app.html` | A tool for the model (the machine) and a tool for the app alone (`visibility=["app"]`), which the app polls. Reads `psutil` when installed, else /proc. |
| `map_server.py`            | `map_app.html`            | A place on a map. The page loads Leaflet and OpenStreetMap tiles from origins it declares; its search goes through the server's `geocode` tool.         |
| `budget_server.ts`         | `budget_app.html`         | A TypeScript server (`@modelcontextprotocol/server`, `@modelcontextprotocol/ext-apps/server`): a budget allocated with sliders against benchmarks.      |

```bash
python examples/protocols/mcp-apps/basic_server.py
npx tsx examples/protocols/mcp-apps/budget_server.ts
```

## The sandbox proxy

A web host draws an app in two frames: its sandbox proxy, served from another
origin than the host's page, and inside it the app's page. The proxy's origin
is what keeps the page away from the host's cookies, storage and DOM.

```bash
python examples/protocols/mcp-apps/sandbox_server.py --port 8770
# or: npm run server:mcp-apps-sandbox
```

It serves `sandbox.html`, the proxy page of the reference host, at
`http://127.0.0.1:8770/sandbox.html`, with the `Content-Security-Policy`
header built from the `csp` query parameter (the `_meta.ui.csp` of the app's
page). The page accepts to be embedded by a page of `localhost` or
`127.0.0.1` alone. A host is told where it is once:

```ts
import { configureMcpAppsSandbox } from '@datalayer/agent-runtimes/lib/agents/plugins/mcp-apps';

configureMcpAppsSandbox('http://127.0.0.1:8770/sandbox.html');
```

## In the examples

`npm run examples` starts the sandbox proxy with the runtime, and the examples
have a group **MCP Apps**:

- **MCP Apps Host** lists the apps of an agent that has every server, calls
  the tool picked with the input typed and draws its app. No model is
  involved.
- **MCP Apps Basic**, **QR**, **System Monitor**, **Map** and **Budget** are
  each a chat with an agent that has one server: the model calls the tool and
  the app is drawn in the conversation.

An example's agent gets its server from the spec its create request forwards:
`mcpServers` names the server's id and the command that starts it, relative
to where the runtime was started (the repository's root). The id is the
toolset's, and the `serverId` of the server's apps.

| Variable                     | Default                              |
| ---------------------------- | ------------------------------------ |
| `VITE_MCP_APPS_SANDBOX_URL`  | `http://127.0.0.1:8770/sandbox.html` |
| `VITE_MCP_APPS_EXAMPLES_DIR` | `examples/protocols/mcp-apps`        |
| `VITE_MCP_APPS_PYTHON`       | `python`                             |

## Tests

```bash
pytest agent_runtimes/tests/test_mcp_apps_examples.py
```
