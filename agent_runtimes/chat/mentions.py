# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""``@`` at the prompt: the agents a person may mention in a session.

A person writes ``@researcher review this`` in a session, and that agent
answers into it (`agent_teams.mentions.contract`). Which agents they may name, the runtime
says in one read (``GET …/sessions/{uid}/mentionable``,
`agent_teams.mentions.contract.MENTIONABLE_PATH`): read once when the prompt opens on the
session, never per keystroke, and filtered here as the person types.

- `read_mentionable` makes that one call; a reader who may only read the
  session (403) mentions nobody, and any other refusal is its sentence.
- `MentionCompleter` completes the word under the cursor that starts with
  ``@``: each agent's mention, its emoji, and the account it runs as; an
  agent of another account is said to get the mention's text only.
- `mention_prompt` asks a line with it (``agent sessions join``), what the
  others say printed above it.
"""

from __future__ import annotations

import re
from typing import (
    Any,
    Callable,
    Dict,
    Iterable,
    List,
    Mapping,
    Optional,
    Sequence,
    Set,
    cast,
)

from agent_teams.mentions.contract import MENTIONABLE_ROWS, Mentionable
from agent_teams.mentions.names import mention_key
from prompt_toolkit.completion import CompleteEvent, Completer, Completion
from prompt_toolkit.document import Document

__all__ = [
    "MentionCompleter",
    "MentionsRefused",
    "mention_of",
    "mention_prompt",
    "mentionable_url",
    "read_mentionable",
]

#: The ``@word`` being typed at the end of the text before the cursor.
_TYPED = re.compile(r"(?:^|\s)(@[\w.\-]*)$")


class MentionsRefused(RuntimeError):
    """The runtime did not say who may be mentioned, in a sentence."""


def mentionable_url(sessions_url: str, session_uid: str) -> str:
    """The route of the agents a poster may mention in a session.

    Parameters
    ----------
    sessions_url : str
        Where the runtime keeps the agent's sessions,
        ``…/api/v1/agents/<agent_uid>/sessions``.
    session_uid : str
        The session's ULID.

    Returns
    -------
    str
        ``…/sessions/<session_uid>/mentionable``.
    """
    return f"{sessions_url.rstrip('/')}/{session_uid}/mentionable"


class Mentionables(List[Mentionable]):
    """The agents a poster may mention in a session, with the names the same
    read says no message is sent to.

    Attributes
    ----------
    own : set of str
        What the session's own agent is typed as (`mention_key`): it names
        no other agent.
    invited : dict
        The native agents invited that have not joined, by what each is
        typed as: why no message reaches it, in the server's sentence.
    """

    def __init__(self, agents: Iterable[Mentionable] = ()) -> None:
        super().__init__(agents)
        self.own: Set[str] = set()
        self.invited: Dict[str, str] = {}


def read_mentionable(
    url: str,
    headers: Mapping[str, str],
    *,
    client: Optional[Any] = None,
    timeout: float = 10.0,
) -> List[Mentionable]:
    """The agents a poster may mention in a session, in one call.

    Parameters
    ----------
    url : str
        The route (`mentionable_url`).
    headers : Mapping
        What the call is signed with.
    client : httpx.Client, optional
        The client to call with (a test's); a new one otherwise.
    timeout : float
        How long the runtime is waited for, in seconds.

    Returns
    -------
    Mentionables
        At most `MENTIONABLE_ROWS`, with the session's own agent's names and
        the invited ones (`Mentionables`); none for a reader who may only
        read it.

    Raises
    ------
    MentionsRefused
        The runtime refused otherwise (a 403 that is not the reader's is the
        sentence it carries: what the Datalayer MCP server refused), or did
        not answer.
    """
    import httpx

    try:
        if client is not None:
            response = client.get(url, headers=dict(headers), timeout=timeout)
        else:
            response = httpx.get(url, headers=dict(headers), timeout=timeout)
    except httpx.HTTPError as error:
        raise MentionsRefused(
            f"Who may be mentioned was not read: {type(error).__name__}."
        ) from None
    if response.status_code == 403:
        from agent_runtimes.sessions.shared import SHARED_TO_READ

        try:
            body = response.json()
        except ValueError:
            body = None
        detail = body.get("detail") if isinstance(body, dict) else None
        sentence = " ".join(detail.split()) if isinstance(detail, str) else ""
        if not sentence or sentence == SHARED_TO_READ:
            # Shared to read: nobody is mentioned from here.
            return Mentionables()
        # Any other refusal says why: the members were not read.
        raise MentionsRefused(sentence)
    if response.status_code >= 300:
        raise MentionsRefused(
            f"Who may be mentioned was not read: the runtime answered {response.status_code}."
        )
    said = response.json()
    agents = said.get("agents")
    if not isinstance(agents, list):
        raise MentionsRefused("Who may be mentioned was not read: no agents said.")
    read = Mentionables(
        [cast(Mentionable, row) for row in agents if isinstance(row, dict)][
            :MENTIONABLE_ROWS
        ]
    )
    read.own = {
        mention_key(name) for name in said.get("own") or [] if isinstance(name, str)
    }
    read.invited = {
        mention_key(str(row.get("mention") or "")): str(row.get("why") or "")
        for row in said.get("invited") or []
        if isinstance(row, dict) and row.get("mention")
    }
    return read


def mention_of(agent: Mapping[str, Any]) -> str:
    """How an agent is mentioned: ``@researcher``.

    Parameters
    ----------
    agent : Mapping
        One of the mentionable agents.

    Returns
    -------
    str
        Its mention, with its ``@``.
    """
    said = str(agent.get("mention") or agent.get("name") or "").strip()
    return f"@{said.lstrip('@')}"


def _runs_as_said(agent: Mapping[str, Any]) -> str:
    """The account an agent runs as, and what a mention sends it."""
    runs_as = agent.get("runs_as") or {}
    handle = str(runs_as.get("handle") or "") if isinstance(runs_as, Mapping) else ""
    said = f"runs as {handle}" if handle else ""
    if agent.get("reach") == "attached":
        # An agent attached to the session reads all of it itself.
        whole = "reads the whole session (agent attached)"
        return f"{said} · {whole}" if said else whole
    if not agent.get("same_account"):
        # Another account's agent: the mention's text only, not the session.
        said = f"{said} · gets the mention only" if said else "gets the mention only"
    return said


class MentionCompleter(Completer):
    """Complete ``@`` with the agents a person may mention in the session.

    Fed once (`feed`) when the prompt opens on a session; empty until then
    and on a session one may only read.

    Parameters
    ----------
    agents : sequence of Mentionable
        The agents, as `read_mentionable` says them.
    """

    def __init__(self, agents: Sequence[Mentionable] = ()) -> None:
        self.agents: List[Mentionable] = list(agents)

    def feed(self, agents: Iterable[Mentionable]) -> None:
        """Hold the agents the runtime said, in place of the last ones.

        Parameters
        ----------
        agents : iterable of Mentionable
            The agents.
        """
        self.agents = list(agents)

    def matching(self, typed: str) -> List[Mentionable]:
        """The agents a typed ``@word`` may be: its mention or its name starts with it.

        Parameters
        ----------
        typed : str
            What is typed, its ``@`` first.

        Returns
        -------
        list of Mentionable
            The agents, in the runtime's order.
        """
        word = typed.lstrip("@").lower()
        return [
            agent
            for agent in self.agents
            if mention_of(agent)[1:].lower().startswith(word)
            or str(agent.get("name") or "").lower().startswith(word)
        ]

    def get_completions(
        self, document: Document, complete_event: CompleteEvent
    ) -> Iterable[Completion]:
        """Each agent the ``@word`` under the cursor may be.

        Parameters
        ----------
        document : Document
            The prompt's text and cursor.
        complete_event : CompleteEvent
            What asked for completions.

        Yields
        ------
        Completion
            The agent's mention and a space, shown with its emoji and its account.
        """
        found = _TYPED.search(document.text_before_cursor)
        if found is None:
            return
        typed = found.group(1)
        for agent in self.matching(typed):
            mention = mention_of(agent)
            emoji = str(agent.get("emoji") or "").strip()
            yield Completion(
                f"{mention} ",
                start_position=-len(typed),
                display=f"{emoji} {mention}" if emoji else mention,
                display_meta=" · ".join(
                    part
                    for part in (str(agent.get("name") or ""), _runs_as_said(agent))
                    if part
                ),
            )


def mention_prompt(completer: MentionCompleter) -> Callable[[str], str]:
    """Ask a line with ``@`` completed, what other threads print drawn above it.

    Parameters
    ----------
    completer : MentionCompleter
        The agents the person may mention.

    Returns
    -------
    callable
        ``ask(message) -> line``; ``""`` on Ctrl-C or Ctrl-D (leave).
    """
    from prompt_toolkit import PromptSession
    from prompt_toolkit.patch_stdout import patch_stdout

    session: PromptSession[str] = PromptSession(
        completer=completer, complete_while_typing=True
    )

    def ask(message: str) -> str:
        try:
            with patch_stdout(raw=True):
                return str(session.prompt(message))
        except (EOFError, KeyboardInterrupt):
            return ""

    return ask
