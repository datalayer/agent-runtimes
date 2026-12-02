# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Commands, modes and profiles in the composer.

An agent declares slash commands (``interface.commands``) and mode
switches (``interface.modes``). The page lists the commands when ``/`` is
typed and sends the prompt of the one picked; it sends the options of the
modes with every run (``forwardedProps.agent.modes``), and the runtime tells
the agent the instructions of the options chosen and runs the model one of
them names — for that run only. A profile (``interface.profiles``) is
picked before the conversation starts and kept to its end: its instructions
are told before the modes', and its model run unless a mode names one.

The rules are agentspecs' (``AgentInterface.mode_choice``, ``mode_effect``,
``profile_choice``, ``command_prompt``), said again here on the runtime's types.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Mapping, Optional, Tuple

from agent_runtimes.types import (
    AgentCommandSpec,
    AgentModeSpec,
    AgentProfileSpec,
    AgentSpec,
)

#: Where a command's prompt takes the words typed after it.
COMMAND_INPUT = "{input}"


def command_prompt(command: AgentCommandSpec, words: str = "") -> str:
    """What a command sends: its prompt, the words typed after it in place of ``{input}``."""
    words = words.strip()
    if COMMAND_INPUT in command.prompt:
        return command.prompt.replace(COMMAND_INPUT, words).strip()
    return f"{command.prompt}\n\n{words}" if words else command.prompt


@dataclass(frozen=True)
class ReactorCommandRun:
    """What answers a command of the composer that runs a Reactor command:
    ``app.command(name, description, run=<command id>)``.

    Called as any command its code answers, ``(session, words)``: the
    command runs on the session's platform with the words typed after it,
    and what it returns, said, is the answer.
    """

    command: str
    """The Reactor command's id."""

    async def __call__(self, session: Any, words: str) -> None:
        said = await session.execute_command(self.command, words)
        if said is not None:
            await session.send(str(said))


def command_called(app: AgentSpec, text: str) -> Optional[Tuple[AgentCommandSpec, str]]:
    """The agent's command a message calls, ``/<name> words``, and its words; or None."""
    said = text.lstrip()
    if not said.startswith("/"):
        return None
    head = said[1:].split(None, 1)
    if not head:
        return None
    words = head[1] if len(head) > 1 else ""
    for command in app.interface.commands:
        if command.name == head[0]:
            return command, words.strip()
    return None


def _option_ids(mode: AgentModeSpec) -> list[str]:
    return [option.id for option in mode.options]


def mode_choice(
    app: AgentSpec, chosen: Optional[Mapping[str, Any]] = None
) -> Dict[str, str]:
    """The option of every mode a run is in: what was chosen, else where each starts.

    Raises
    ------
    ValueError
        When a mode or an option chosen is not the agent's, in a sentence.
    """
    chosen = dict(chosen or {})
    modes = {mode.id: mode for mode in app.interface.modes}
    for mode_id, option_id in chosen.items():
        mode = modes.get(mode_id)
        if mode is None:
            raise ValueError(f"{app.name} has no mode {mode_id!r}.")
        if not isinstance(option_id, str) or option_id not in _option_ids(mode):
            raise ValueError(f"The mode {mode.label} has no option {option_id!r}.")
    return {
        mode.id: str(chosen.get(mode.id) or mode.default or mode.options[0].id)
        for mode in app.interface.modes
    }


@dataclass(frozen=True)
class ModeEffect:
    """What a run in the modes chosen is told, and the model it runs on."""

    instructions: str = ""
    """The instructions of the options chosen, in the order of the modes."""

    model: Optional[str] = None
    """The model an option chosen names; the agent's when None."""


def mode_effect(
    app: AgentSpec, chosen: Optional[Mapping[str, Any]] = None
) -> ModeEffect:
    """What a run in the modes chosen is told, and the model it runs on.

    Raises
    ------
    ValueError
        When a mode or an option chosen is not the agent's.
    """
    choice = mode_choice(app, chosen)
    options = [
        next(option for option in mode.options if option.id == choice[mode.id])
        for mode in app.interface.modes
    ]
    instructions = "\n\n".join(
        option.instructions.strip() for option in options if option.instructions.strip()
    )
    model = next((option.model for option in options if option.model), None)
    return ModeEffect(instructions=instructions, model=model)


def profile_choice(
    app: AgentSpec, chosen: Optional[str] = None
) -> Optional[AgentProfileSpec]:
    """The profile a conversation is with: the one chosen, else the
    first; None for an agent without profiles.

    Raises
    ------
    ValueError
        When the profile chosen is not the agent's, in a sentence.
    """
    if chosen:
        for profile in app.interface.profiles:
            if profile.id == chosen:
                return profile
        if not app.interface.profiles:
            raise ValueError(
                f"{app.name} has no profiles: {chosen!r} cannot be chosen."
            )
        raise ValueError(f"{app.name} has no profile {chosen!r}.")
    return app.interface.profiles[0] if app.interface.profiles else None


def run_effect(
    app: AgentSpec,
    profile: Optional[str] = None,
    modes: Optional[Mapping[str, Any]] = None,
) -> ModeEffect:
    """What a run with this profile, in these modes, is told, and the model it runs on.

    The profile's instructions come first, then the modes'; a mode's model
    wins over the profile's, and the agent's is run when neither names one.

    Raises
    ------
    ValueError
        When the profile, a mode or an option is not the agent's.
    """
    chosen = profile_choice(app, profile)
    effect = mode_effect(app, modes)
    if chosen is None:
        return effect
    instructions = "\n\n".join(
        part for part in (chosen.instructions.strip(), effect.instructions) if part
    )
    return ModeEffect(instructions=instructions, model=effect.model or chosen.model)


__all__ = [
    "COMMAND_INPUT",
    "ModeEffect",
    "command_called",
    "command_prompt",
    "mode_choice",
    "mode_effect",
    "profile_choice",
    "run_effect",
]
