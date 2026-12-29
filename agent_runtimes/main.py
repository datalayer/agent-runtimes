#!/usr/bin/env python
# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Main entry point for agent-runtimes.

Light on purpose: `agent` draws its welcome before the command line (pydantic-ai,
the transports, every command group) is imported (`agent_runtimes.chat.welcome`).
"""

import os
import sys

from agent_runtimes.utils.logs import configure_cli_logging

# Set as the entry point is imported, as `agent_runtimes.__main__` sets it.
configure_cli_logging(sys.argv, os.environ)

#: Said by an `agent` that goes on with a pick as another `agent`: its welcome
#: is on the screen, and is not drawn a second time (`chat.welcome.draw_gone_on`).
WELCOMED = "--welcomed"
#: Said with it when the credits and the models were said under that welcome.
OFFERED = "--offered"

#: What `agent` may be given and still draw its welcome first: the options of
#: the interactive start that change nothing drawn before the panel. Anything
#: else (a command, a query, --help, --prompt, a preamble, …) goes the long way.
BANNER_FIRST_FLAGS = frozenset(
    {
        "--local",
        "--cloud",
        "--keep",
        "--continue",
        "-c",
        "--debug",
        "-d",
        "--no-codemode",
        "--eggs",
        "--voice",
        "--speak",
        WELCOMED,
        OFFERED,
    }
)
#: The same, for the options that take a value.
BANNER_FIRST_OPTIONS = frozenset(
    {
        "--env",
        "-e",
        "--minutes",
        "-m",
        "--runtime",
        "-r",
        "--port",
        "-p",
        "--suggestions",
        "-s",
        "--connect",
        "--resume",
        "--spec",
        "-a",
    }
)


def draws_banner_first(arguments: list[str]) -> bool:
    """Whether `agent` with these arguments opens the interactive start, whose
    first line is the welcome panel, with nothing said before it.
    """
    from agent_runtimes.agent.entrypoint import opens_workspace

    if not opens_workspace():
        return False
    words = iter(arguments)
    for word in words:
        name = word.split("=", 1)[0]
        if name in BANNER_FIRST_FLAGS and "=" not in word:
            continue
        if name in BANNER_FIRST_OPTIONS:
            if "=" not in word and next(words, None) is None:
                return False
            continue
        return False
    return True


def resume_alone(arguments: list[str]) -> list[str]:
    """`--resume` with no uid after it — the last word, or before another
    option — is given an empty one: it opens the picker.
    """
    said: list[str] = []
    for index, word in enumerate(arguments):
        said.append(word)
        following = arguments[index + 1] if index + 1 < len(arguments) else None
        if word == "--resume" and (following is None or following.startswith("-")):
            said.append("")
    return said


def main() -> None:
    """Entry point for the agent-runtimes CLI."""
    sys.argv[1:] = resume_alone(sys.argv[1:])
    if draws_banner_first(sys.argv[1:]):
        # The welcome first, then the seconds of imports behind it.
        from agent_runtimes.chat.welcome import draw_first

        draw_first(welcomed=WELCOMED in sys.argv[1:])

    from agent_runtimes.__main__ import app

    app()


#: The agentspec the `coder` program launches.
CODER_SPEC = "coder"


def coder() -> None:
    """Entry point for the `coder` program: `agent --spec coder --eggs`, with what else is given."""
    sys.argv[1:] = ["--spec", CODER_SPEC, "--eggs", *sys.argv[1:]]
    main()


def agents() -> None:
    """Entry point for the `agents` program: your sessions, to join one or start one."""
    from agent_runtimes.commands.agents import app as agents_app

    agents_app(prog_name="agents")


if __name__ == "__main__":
    main()
