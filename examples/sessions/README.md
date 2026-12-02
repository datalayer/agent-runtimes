# Sessions: open, swap, fork, export, delete, import

A session is one conversation of one person with one agent, kept by the
agent's `SessionsCapability` and addressed `<AGENT_ULID>:<SESSION_ULID>` — one
address a person lists, resumes, hands to another agent, forks, exports and
deletes. These examples do with the session API what a person does on the web
or with `agent sessions`.

**What they need.** A checkout of agent-runtimes with its Python environment
(`pip install -e .`). No key, no Datalayer account, nothing running: the
runtime's own routes run in the process, the agent's model answers what it was
told, and the sessions are kept in files under a folder of the run's own
(`AGENT_RUNTIMES_SESSIONS_PATH`). Run each from this folder. Each script is run
by `agent_runtimes/tests/test_the_sessions_examples.py`, which asserts what it
prints.

## A session's life, in process

`sessions_in_process.py` opens a session, has two turns with it, swaps its
agent in place — a framework agentspec of the library, so no key and no
organization's policy to pull as a harness would need; the new agent is told
in a sentence —, forks it at its second message (a new session sharing its
history), exports its conversation as JSON, deletes it for good (the delete
answers the export), imports the export back under the same session uid,
resumes it, and lists the agent's sessions.

```bash
python sessions_in_process.py
```

```text
opened     01M8TBJW…:01M8TBJW…: Claude: Plan the refactor
turn 2     Claude: Start with the tests
swapped    <an agentspec of the library> is told: "This conversation was with notes-claude until turn 2; from here it is with <its name>. What was said stays; what notes-claude kept for itself is gone. …"
turn 3     Second: Go on
forked     01M8TBJW…:01M8TBJW… (1 turn, from 01M8TBJW…)
exported   7 messages → 01M8TBJW….session.json
deleted    01M8TBJW…:01M8TBJW… (then 404)
imported   01M8TBJW…:01M8TBJW… (open, 3 turns)
resumed    01M8TBJW…:01M8TBJW…: 3 turns replayed
listed     …
```

On a real runtime the swap binds the other agent through
`configure-from-spec`; here, with no model, a stand-in registers the agent
again with a second answering model (`_rebind`), so what the swap itself does
— the refusals, the sentence, the record's `swapped` row — is the runtime's.

## The same from the terminal

The same verbs on a session's address, from the terminal: a local agent's
sessions in its files, a session on Datalayer through its runtime, or a runtime
named with `--server`:

```bash
agent sessions ls
agent sessions show <agent>:<session>
agent sessions fork <agent>:<session> --at 2 --title "Before the tests"
agent sessions export <agent>:<session> --to before.session.json
agent sessions delete <agent>:<session> --yes
agent sessions import <agent> before.session.json
```
