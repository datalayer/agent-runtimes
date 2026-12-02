# Plugins: a harness from a package of its own

The session is extended through the reactor and nothing else: a harness,
what a swap carries, what runs before each operation, where an agent runs
and the tokens it acts with are each a named contribution point of the
`agent-runtimes` reactor extension (`harness`, `session.carry`,
`session.hook`, `runtime.target`, `identity.provider`). A third party
contributes to them from a pip package, by the same route the catalogue
does. One package here shows it.

**What it needs.** A checkout of agent-runtimes with its Python environment
(`pip install -e .`); no key, nothing running. Run `show_contributed.py` from
this folder; the package itself is installed with `pip install
./aider-harness` beside agent-runtimes, which is what
`agent_runtimes/tests/test_harness_plugin_package.py` does in a folder of
its own.

## `aider-harness`: a harness as a pip package

`aider-harness/` declares `aider = "aider_harness:extension"` under
`datalayer.reactor.extensions`; its plugin contributes the harness read from
`aider.yaml` — the catalogue's schema: `acp.command`, `requires`, `terms`,
`capabilities` — with the ACP adapter every ACP harness is driven by. Once
installed, `agent harnesses` lists _Aider_ with its terms and capabilities,
and an agent spec may say `harness: aider`. The yaml launches the ACP SDK's
fake agent of the tests, so the example needs no key.

A yaml missing `terms` is refused at the seam, naming the plugin — _a
harness whose terms are unknown is not served_ — and a second package
contributing `aider` is refused by name. Nothing in agent-runtimes is edited.

## See it contributed

```bash
python show_contributed.py
```

```text
harnesses  claude-code, codex, custom, fast-agent, gemini-cli, goose, opencode, openhands, pi, aider
carry      default
hooks      audit, otel
targets    agentcore
identity   datalayer, agentcore
plugins    aider-harness 0.0.1 — Aider as a harness of agent-runtimes, from a package of its own.
plugins      aider-harness: harness (aider)
refused    aider-harness: harness 'aider' refused — aider-harness contributes harness 'aider' without terms: a harness whose terms are unknown is not served.
```
